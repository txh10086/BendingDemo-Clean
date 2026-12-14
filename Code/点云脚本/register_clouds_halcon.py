# coding: utf-8
"""按裁剪点云名称选择模板，调用本机 HALCON 表面匹配，导出点云和位姿。"""

import argparse
import csv
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from crop_cloud_by_boxes import read_ply, write_ply


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def points(vertices):
    xyz = np.column_stack([vertices[k] for k in ("x", "y", "z")]).astype(np.float64)
    if len(xyz) < 30 or not np.isfinite(xyz).all():
        raise ValueError("输入必须包含至少 30 个有限 XYZ 点")
    return xyz


def voxel_centroids(xyz, size):
    keys = np.floor((xyz - xyz.min(axis=0)) / size).astype(np.int64)
    _, inverse, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    return np.column_stack([np.bincount(inverse, weights=xyz[:, k]) / counts for k in range(3)])


def pose_fields(transform):
    """列向量约定 p_target = R @ p_source + t。"""
    rotation = Rotation.from_matrix(transform[:3, :3])
    qx, qy, qz, qw = rotation.as_quat()
    if qw < 0:
        qw, qx, qy, qz = -qw, -qx, -qy, -qz
    # 固定轴 xyz 欧拉角：R = Rz(yaw) @ Ry(pitch) @ Rx(roll)。
    roll, pitch, yaw = rotation.as_euler("xyz", degrees=True)
    translation = transform[:3, 3].tolist()
    return {
        "matrix_4x4": transform.tolist(),
        "translation_m": translation,
        "translation_mm": (transform[:3, 3] * 1000).tolist(),
        "quaternion_wxyz": [float(qw), float(qx), float(qy), float(qz)],
        "xyz_quaternion_wxyz": translation + [float(qw), float(qx), float(qy), float(qz)],
        "rpy_deg": [float(roll), float(pitch), float(yaw)],
    }


def geo_transform(path):
    value = np.asarray(json.loads(path.read_text(encoding="utf-8-sig")), dtype=float)
    if value.shape != (1, 7) or not np.isfinite(value).all():
        raise ValueError(f"{path} 必须为 [[x,y,z,qw,qx,qy,qz]]")
    x, y, z, qw, qx, qy, qz = value[0]
    if np.linalg.norm([qw, qx, qy, qz]) < 1e-12:
        raise ValueError(f"{path} 四元数无效")
    transform = np.eye(4)
    transform[:3, :3] = Rotation.from_quat([qx, qy, qz, qw]).as_matrix()
    transform[:3, 3] = [x, y, z]
    return transform


def validate_transform(raw):
    raw = np.asarray(raw, dtype=float)
    if raw.size != 12 or not np.isfinite(raw).all():
        raise ValueError("HALCON 返回的 HomMat3D 不是有限 3×4 刚体矩阵")
    transform = np.eye(4)
    transform[:3] = raw.reshape(3, 4)
    rotation = transform[:3, :3]
    if not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-6) or not math.isclose(np.linalg.det(rotation), 1, abs_tol=1e-6):
        raise ValueError("HALCON 返回的变换不是刚体旋转")
    return transform


def metrics(model, scene, transform, distance, voxel):
    # 使用不同于 HALCON 内部分数的独立检查，不以密集点数量掩盖稀疏区域。
    sampled_model = voxel_centroids(model, voxel)
    sampled_scene = voxel_centroids(scene, voxel)
    aligned = sampled_model @ transform[:3, :3].T + transform[:3, 3]
    scene_distance = cKDTree(aligned).query(sampled_scene)[0]
    model_distance = cKDTree(sampled_scene).query(aligned)[0]
    inliers = scene_distance <= distance
    return {
        "distance_threshold_mm": distance * 1000,
        "validation_voxel_mm": voxel * 1000,
        "scene_validation_points": len(sampled_scene),
        "template_validation_points": len(sampled_model),
        "scene_fit_ratio": float(np.mean(inliers)),
        "template_support_ratio": float(np.mean(model_distance <= distance)),
        "scene_inlier_rmse_mm": float(np.sqrt(np.mean(scene_distance[inliers] ** 2)) * 1000) if inliers.any() else None,
        "scene_distance_p50_p90_p95_mm": (np.percentile(scene_distance, [50, 90, 95]) * 1000).tolist(),
    }


def transformed_vertices(vertices, transform):
    result = vertices.copy()
    xyz = points(vertices) @ transform[:3, :3].T + transform[:3, 3]
    for k, name in enumerate(("x", "y", "z")):
        result[name] = xyz[:, k]
    for names in (("nx", "ny", "nz"), ("normal_x", "normal_y", "normal_z")):
        if set(names).issubset(vertices.dtype.names):
            normals = np.column_stack([vertices[k] for k in names]) @ transform[:3, :3].T
            for k, name in enumerate(names):
                result[name] = normals[:, k]
    return result


def write_overlay(path, model, scene):
    xyz = np.vstack([scene, model])
    colors = np.vstack([np.tile([40, 160, 255], (len(scene), 1)), np.tile([255, 145, 35], (len(model), 1))])
    properties = [("float", name) for name in ("x", "y", "z")] + [("uchar", name) for name in ("red", "green", "blue")]
    out = np.empty(len(xyz), dtype=[(name, "<f4") for name in ("x", "y", "z")] + [(name, "u1") for name in ("red", "green", "blue")])
    for k, name in enumerate(("x", "y", "z")):
        out[name] = xyz[:, k]
    for k, name in enumerate(("red", "green", "blue")):
        out[name] = colors[:, k]
    write_ply(path, out, properties)


def coordinate_frame(input_dir):
    report_path = input_dir / "crop_report.json"
    if report_path.is_file():
        crop = json.loads(report_path.read_text(encoding="utf-8-sig"))
        mapping = Path(crop.get("mapping", ""))
        if mapping.is_file():
            return json.loads(mapping.read_text(encoding="utf-8-sig")).get("coordinate_frame", "input_cloud_coordinates")
    return "input_cloud_coordinates"


def run(args):
    source, templates, output = args.input.resolve(), args.templates.resolve(), args.output.resolve()
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise FileExistsError(f"输出目录非空，请指定新的 --output：{output}")
    input_dir = source if source.is_dir() else source.parent
    files = sorted(source.glob("*.ply")) if source.is_dir() else [source]
    if not files:
        raise ValueError("没有找到需要配准的 PLY")
    if args.halcon_root is None:
        raise ValueError('未找到 HALCON，请在 portable_config.json 配置 halcon_root 或设置 HALCONROOT')
    assembly = args.halcon_root / "bin/dotnet35/halcondotnet.dll"
    if not assembly.is_file():
        raise FileNotFoundError(f"未找到 HALCON .NET 接口：{assembly}")
    worker = Path(__file__).with_name("halcon_surface_worker.ps1")
    if not worker.is_file():
        raise FileNotFoundError(worker)

    template_data, items, scene_data = {}, [], {}
    for path in files:
        match = re.fullmatch(r"\d+_(.+)", path.stem)
        if not match:
            raise ValueError(f"裁剪文件名应为 序号_类别.ply：{path.name}")
        category = match[1]
        template = templates / category / f"{category}.ply"
        geo_path = templates / category / "geo_center.json"
        if category not in template_data:
            vertices, properties = read_ply(template)
            template_data[category] = (vertices, properties, points(vertices), geo_transform(geo_path))
        vertices, properties = read_ply(path)
        scene_data[path.stem] = (vertices, properties, points(vertices), category)
        items.append({"name": path.stem, "template": str(template), "scene": str(path), "geo_center": str(geo_path)})
    output.mkdir(parents=True, exist_ok=True)
    job = {
        "halcon_root": str(args.halcon_root.resolve()), "sample_distance_m": args.sample_mm / 1000,
        "relative_distance": args.rel_sampling, "key_fraction": 0.5,
        "min_score": args.min_score, "num_matches": args.num_matches,
        "scoring_distance_m": args.scoring_mm / 1000, "refinement_distance_m": args.refine_mm / 1000,
        "result_path": str(output / "halcon_raw_results.json"), "items": items,
    }
    save_json(output / "halcon_job.json", job)
    process = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(worker), "-JobFile", str(output / "halcon_job.json")],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", timeout=600,
    )
    (output / "halcon_run.log").write_text(process.stdout, encoding="utf-8")
    print(process.stdout, flush=True)
    if process.returncode != 0 or not Path(job["result_path"]).is_file():
        raise RuntimeError(f"HALCON 调用失败，请查看 {output / 'halcon_run.log'}")
    raw = json.loads(Path(job["result_path"]).read_text(encoding="utf-8-sig"))
    if len(raw["items"]) != len(items):
        raise ValueError("HALCON 返回条目数量与输入不符")
    thresholds = {"min_halcon_score": args.quality_score, "min_scene_fit": args.min_scene_fit,
                  "min_template_support": args.min_template_support, "max_rmse_mm": args.max_rmse_mm}
    summary = {
        "engine": "HALCON surface-based matching via official .NET interface", "halcon_version": raw["halcon_version"],
        "input": str(source), "templates": str(templates), "units": "meters", "scene_coordinate_frame": coordinate_frame(input_dir),
        "transform_convention": "p_scene = R_template_to_scene @ p_template + t_template_to_scene",
        "geo_center_convention": "T_geo_to_scene = T_template_to_scene @ T_geo_to_template; geo_center.json = [[x,y,z,qw,qx,qy,qz]]",
        "rpy_convention": "fixed-axis xyz in degrees; R = Rz(yaw) @ Ry(pitch) @ Rx(roll)",
        "selection": "highest HALCON score, independent quality validation reported separately",
        "quality_thresholds": thresholds, "items": [],
    }
    csv_rows = []
    for item, found in zip(items, raw["items"]):
        if found["name"] != item["name"]:
            raise ValueError("HALCON 返回文件名与输入不符")
        scene_vertices, scene_props, scene_xyz, category = scene_data[item["name"]]
        template_vertices, template_props, template_xyz, geo = template_data[category]
        result = {"name": item["name"], "category": category, "scene": item["scene"], "template": item["template"],
                  "scene_points": len(scene_xyz), "template_points": len(template_xyz), "candidates": []}
        directory = output / item["name"]
        directory.mkdir()
        candidates = sorted(found["candidates"] or [], key=lambda c: c["Score"], reverse=True)
        for rank, candidate in enumerate(candidates, 1):
            transform = validate_transform(candidate["HomMat3d"])
            checked = metrics(template_xyz, scene_xyz, transform, args.distance_mm / 1000, args.validation_voxel_mm / 1000)
            reasons = []
            if candidate["Score"] < args.quality_score:
                reasons.append("halcon_score_below_threshold")
            if checked["scene_fit_ratio"] < args.min_scene_fit:
                reasons.append("scene_fit_below_threshold")
            if checked["template_support_ratio"] < args.min_template_support:
                reasons.append("template_support_below_threshold")
            if checked["scene_inlier_rmse_mm"] is None or checked["scene_inlier_rmse_mm"] > args.max_rmse_mm:
                reasons.append("rmse_above_threshold_or_no_inliers")
            pose = [float(v) for v in candidate["Pose"]]
            pose[-1] = int(pose[-1])
            result["candidates"].append({
                "rank": rank, "halcon_score": candidate["Score"], "inverted_model_normals": candidate["InvertedModelNormals"],
                "halcon_pose_xyz_m_angles_deg_type": pose, "quality_passed": not reasons, "quality_reasons": reasons,
                "validation": checked, "template_to_scene": pose_fields(transform),
                "scene_to_template": pose_fields(np.linalg.inv(transform)), "geo_center_to_scene": pose_fields(transform @ geo),
            })
        result["status"] = "error" if found["error"] else ("no_match" if not candidates else "candidate_needs_review")
        result["error"] = found["error"]
        row = {"name": item["name"], "category": category, "status": result["status"]}
        if candidates:
            best = result["candidates"][0]
            result["best_candidate_rank"] = 1
            result["status"] = "quality_passed" if best["quality_passed"] else "candidate_needs_review"
            transform = np.array(best["template_to_scene"]["matrix_4x4"])
            aligned = transformed_vertices(template_vertices, transform)
            write_ply(directory / "aligned_template.ply", aligned, template_props)
            write_ply(directory / "scene_in_template.ply", transformed_vertices(scene_vertices, np.linalg.inv(transform)), scene_props)
            write_overlay(directory / "registration_overlay.ply", points(aligned), scene_xyz)
            save_json(directory / "best_pose.json", {"status": result["status"], "scene_coordinate_frame": summary["scene_coordinate_frame"], **best})
            row.update({"status": result["status"], "halcon_score": best["halcon_score"], **best["validation"]})
            for prefix in ("template", "geo_center"):
                pose_data = best[prefix + "_to_scene"]
                row.update({f"{prefix}_{name}_m": v for name, v in zip(("x", "y", "z"), pose_data["translation_m"])})
                row.update({f"{prefix}_{name}": v for name, v in zip(("qw", "qx", "qy", "qz"), pose_data["quaternion_wxyz"])})
                row.update({f"{prefix}_{name}_deg": v for name, v in zip(("roll", "pitch", "yaw"), pose_data["rpy_deg"])})
            print(f"{item['name']}: score={best['halcon_score']:.3f}, scene fit={best['validation']['scene_fit_ratio']:.1%}, {result['status']}", flush=True)
        else:
            print(f"{item['name']}: {result['status']}", flush=True)
        save_json(directory / "registration.json", result)
        summary["items"].append(result)
        csv_rows.append(row)
    save_json(output / "poses.json", summary)
    columns = list(dict.fromkeys(k for row in csv_rows for k in row))
    with (output / "poses.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(csv_rows)
    return summary


def main():
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / '数据转换'))
    from app_config import halcon_root, output_dir
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=root / "点云裁剪结果/DN50_1_fused", help="裁剪点云文件夹或单个 序号_类别.ply")
    parser.add_argument("--templates", type=Path, default=root / ('templates' if (root / 'templates').is_dir() else '3d_matching'))
    parser.add_argument("--output", type=Path, default=output_dir() / 'registration/DN50_1_fused', help="必须为新目录或空目录")
    parser.add_argument("--halcon-root", type=Path, default=halcon_root())
    parser.add_argument("--sample-mm", type=float, default=0.4)
    parser.add_argument("--rel-sampling", type=float, default=0.02)
    parser.add_argument("--min-score", type=float, default=0.05, help="HALCON 候选搜索下限，不等于质量通过阈值")
    parser.add_argument("--num-matches", type=int, default=3, help="每种法线方向最多返回的候选数")
    parser.add_argument("--scoring-mm", type=float, default=1, help="HALCON 稠密精修评分距离阈值")
    parser.add_argument("--refine-mm", type=float, default=3, help="HALCON 稠密精修对应距离阈值")
    parser.add_argument("--distance-mm", type=float, default=3, help="独立验证的匹配距离阈值")
    parser.add_argument("--validation-voxel-mm", type=float, default=0.5)
    parser.add_argument("--quality-score", type=float, default=0.15)
    parser.add_argument("--min-scene-fit", type=float, default=0.8)
    parser.add_argument("--min-template-support", type=float, default=0.2)
    parser.add_argument("--max-rmse-mm", type=float, default=2)
    args = parser.parse_args()
    positive = (args.sample_mm, args.rel_sampling, args.scoring_mm, args.refine_mm, args.distance_mm, args.validation_voxel_mm, args.max_rmse_mm)
    ratios = (args.min_score, args.quality_score, args.min_scene_fit, args.min_template_support)
    if any(not math.isfinite(v) or v <= 0 for v in positive) or any(not math.isfinite(v) or not 0 <= v <= 1 for v in ratios) or args.num_matches <= 0:
        parser.error("距离和候选数必须为正；分数和比例必须在 [0,1] 内")
    try:
        result = run(args)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"Error: {exc}\n")
    passed = sum(item["status"] == "quality_passed" for item in result["items"])
    matched = sum(bool(item["candidates"]) for item in result["items"])
    print(f"Candidates found: {matched}/{len(result['items'])}; quality passed: {passed}")
    print(f"Output: {args.output.resolve()}")
    if any(item["status"] == "error" for item in result["items"]):
        sys.exit(1)


if __name__ == "__main__":
    main()
