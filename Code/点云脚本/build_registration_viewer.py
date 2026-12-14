# coding: utf-8
"""Build an offline WebGL viewer for all HALCON registration results."""

import argparse
import base64
import json
import re
import struct
from pathlib import Path

from crop_cloud_by_boxes import read_ply


def pack_points(vertices, max_points, stride_seed):
    xyz = [[float(vertices[name][i]) for name in ("x", "y", "z")] for i in range(len(vertices))]
    if len(xyz) > max_points:
        # Deterministic uniform sampling over vertex order retains global spread.
        indices = [round(i * (len(xyz) - 1) / (max_points - 1)) for i in range(max_points)]
        xyz = [xyz[i] for i in indices]
    flat = (value for row in xyz for value in row)
    raw = struct.pack("<%sf" % (len(xyz) * 3), *flat)
    return base64.b64encode(raw).decode("ascii"), xyz


def build(results_dir, output, max_points):
    results_dir = Path(results_dir).resolve()
    poses = json.loads((results_dir / "poses.json").read_text(encoding="utf-8-sig"))
    parts, all_xyz = [], []
    for item in poses["items"]:
        if not item.get("candidates"):
            continue
        best = item["candidates"][0]
        folder = results_dir / item["name"]
        scene, _ = read_ply(Path(item["scene"]))
        model, _ = read_ply(folder / "aligned_template.ply")
        scene_data, scene_xyz = pack_points(scene, max_points, item["name"])
        model_data, model_xyz = pack_points(model, max_points, item["name"])
        transform = best["geo_center_to_scene"]["matrix_4x4"]
        part = {
            "name": item["name"], "scene_data": scene_data, "model_data": model_data,
            "scene_count": len(scene_xyz), "model_count": len(model_xyz),
            "geo_matrix": [v for row in transform for v in row],
            "score": best["halcon_score"], "fit": best["validation"]["scene_fit_ratio"],
            "support": best["validation"]["template_support_ratio"],
            "rmse": best["validation"]["scene_inlier_rmse_mm"],
            "tmm": best["geo_center_to_scene"]["translation_mm"],
            "q": best["geo_center_to_scene"]["quaternion_wxyz"],
            "rpy": best["geo_center_to_scene"]["rpy_deg"],
            "geo_pose": best["geo_center_to_scene"],
            "quality_passed": best["quality_passed"],
            "scene_ply_base64": base64.b64encode(Path(item["scene"]).read_bytes()).decode("ascii"),
            "model_ply_base64": base64.b64encode((folder / "aligned_template.ply").read_bytes()).decode("ascii"),
        }
        parts.append(part)
        all_xyz.extend(scene_xyz)
        all_xyz.extend(model_xyz)
    if not parts:
        raise ValueError("没有可视化的配准候选")
    lows = [min(row[k] for row in all_xyz) for k in range(3)]
    highs = [max(row[k] for row in all_xyz) for k in range(3)]
    center = [(a + b) / 2 for a, b in zip(lows, highs)]
    extent = [max(b - a, 1e-3) for a, b in zip(lows, highs)]
    data = {"halcon": poses["halcon_version"], "frame": poses["scene_coordinate_frame"],
            "axis_length": 0.025, "center": center, "extent": extent, "parts": parts,
            "registration_items": poses["items"],
            "unmatched_crops": [{"ply": Path(item["scene"]).name,
                                  "ply_base64": base64.b64encode(Path(item["scene"]).read_bytes()).decode("ascii")}
                                 for item in poses["items"] if not item.get("candidates")]}
    frontend_dir = Path(__file__).resolve().parent.parent / "HTML界面"
    template = (frontend_dir / "registration_viewer.html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    html = re.sub(r'(<script id="viewer-data" type="application/json">).*?(</script>)',
                  lambda match: match[1] + payload + match[2], template, flags=re.DOTALL)
    stylesheet = (frontend_dir / "css" / "registration_viewer.css").read_text(encoding="utf-8")
    html = html.replace('<link rel="stylesheet" href="css/registration_viewer.css">',
                        '<style>' + stylesheet + '</style>')
    for name in ("pose_editing.js", "registration_viewer.js", "sidebar_layout.js", "camera_capture.js", "stitch_workflow.js", "workflow.js",
                 "project_archive.js", "registration_project.js", "training_workflow.js"):
        content = (frontend_dir / "js" / name).read_text(encoding="utf-8")
        html = html.replace(f'<script src="js/{name}"></script>', '<script>' + content + '</script>')
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")
    return output, len(parts), sum(p["scene_count"] + p["model_count"] for p in parts)


def main():
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=root / "配准结果/DN50_1_fused")
    parser.add_argument("--output", type=Path, help="默认写入配准结果目录/3d_viewer.html")
    parser.add_argument("--max-points", type=int, default=50000, help="每组点云显示的最大点数")
    args = parser.parse_args()
    if args.max_points < 100:
        parser.error("--max-points 至少为 100")
    output = args.output or args.results / "3d_viewer.html"
    try:
        path, count, points = build(args.results, output, args.max_points)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    print(f"Viewer: {path}\nParts: {count}; rendered point records: {points}")


if __name__ == "__main__":
    main()
