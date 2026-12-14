# coding: utf-8
"""用 predict_boxes.py 的 boxes.json 按像素投影裁剪点云。"""

import argparse
import hashlib
import json
import re
from pathlib import Path

import numpy as np
from PIL import Image


PLY_TYPES = {
    "char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1",
    "short": "i2", "int16": "i2", "ushort": "u2", "uint16": "u2",
    "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4",
    "float": "f4", "float32": "f4", "double": "f8", "float64": "f8",
}


def read_ply(path):
    """读取首元素为 vertex 的 ASCII/二进制 PLY，保留全部标量顶点字段。"""
    with Path(path).open("rb") as f:
        if f.readline().strip() != b"ply":
            raise ValueError("不是 PLY 文件")
        fmt, count, element, first_element, properties = None, None, None, None, []
        for _ in range(10000):
            line = f.readline()
            if not line:
                raise ValueError("PLY 头部不完整")
            parts = line.decode("ascii").split()
            if not parts:
                continue
            if parts[0] == "format":
                fmt = parts[1]
            elif parts[0] == "element":
                element = parts[1]
                if first_element is None:
                    first_element = element
                if element == "vertex":
                    count = int(parts[2])
            elif parts[0] == "property" and element == "vertex":
                if len(parts) != 3 or parts[1] not in PLY_TYPES:
                    raise ValueError("顶点仅支持标量字段，不支持 list 属性")
                properties.append((parts[1], parts[2]))
            elif parts[0] == "end_header":
                break
        else:
            raise ValueError("PLY 头部过长")
        if first_element != "vertex" or count is None or count < 0:
            raise ValueError("PLY 的第一个元素必须是 vertex")
        if not {"x", "y", "z"}.issubset(name for _, name in properties):
            raise ValueError("PLY 缺少 x/y/z 字段")
        if fmt not in ("ascii", "binary_little_endian", "binary_big_endian"):
            raise ValueError(f"不支持的 PLY 编码：{fmt}")
        endian = ">" if fmt == "binary_big_endian" else "<"
        dtype = np.dtype([(name, endian + PLY_TYPES[kind]) for kind, name in properties])
        if fmt == "ascii":
            vertices = np.empty(count, dtype=dtype)
            for i in range(count):
                values = f.readline().decode("ascii").split()
                if len(values) != len(properties):
                    raise ValueError(f"PLY 顶点行 {i} 不完整")
                vertices[i] = tuple(values)
        else:
            vertices = np.fromfile(f, dtype=dtype, count=count)
            if len(vertices) != count:
                raise ValueError("PLY 顶点数据不完整")
    return vertices, properties


def write_ply(path, vertices, properties):
    """只导出顶点点云；输入网格的面不会被保留。"""
    dtype = np.dtype([(name, "<" + PLY_TYPES[kind]) for kind, name in properties])
    header = ["ply", "format binary_little_endian 1.0", f"element vertex {len(vertices)}"]
    header.extend(f"property {kind} {name}" for kind, name in properties)
    header.append("end_header")
    with Path(path).open("wb") as f:
        f.write(("\n".join(header) + "\n").encode("ascii"))
        vertices.astype(dtype).tofile(f)


def matrix(value, shape, name):
    result = np.asarray(value, dtype=np.float64)
    if result.shape != shape or not np.isfinite(result).all():
        raise ValueError(f"{name} 必须是有限数值的 {shape} 矩阵")
    return result


def pixel_coordinates(vertices, width, height, pixel_map=None, camera=None, registration_report=None):
    xyz = np.column_stack([vertices[k] for k in ("x", "y", "z")]).astype(np.float64)
    valid = np.isfinite(xyz).all(axis=1)
    if registration_report is not None:
        config = json.loads(Path(registration_report).read_text(encoding="utf-8-sig"))
        grid = config["preview"]
        if (grid["width"], grid["height"]) != (width, height):
            raise ValueError("拼接报告的预览尺寸与检测图片不一致；不要缩放或裁剪原图")
        origin = matrix(grid["pixel_0_0_min_xy_m"], (2,), "pixel_0_0_min_xy_m")
        resolution = float(grid["resolution_m"])
        if not np.isfinite(resolution) or resolution <= 0:
            raise ValueError("拼接报告中的分辨率必须为正数")
        # 与 make_preview 完全相同：floor，不使用像素中心坐标或针孔投影。
        uv = np.floor((xyz[:, :2] - origin) / resolution)
    elif pixel_map is not None:
        uv = np.load(pixel_map, allow_pickle=False)
        if uv.shape != (len(vertices), 2) or uv.dtype.kind not in "fiu":
            raise ValueError("像素表必须为 N×2 数值 .npy，与原始 PLY 顶点顺序完全一致")
        uv = uv.astype(np.float64)
        # 无映射的点应以 NaN/负数标记；不应在生成像素表前删除 PLY 中的点。
    else:
        config = json.loads(Path(camera).read_text(encoding="utf-8-sig"))
        if config.get("image_size") != [width, height]:
            raise ValueError("camera.image_size 必须与检测图片的 [宽, 高] 一致")
        k = matrix(config.get("K"), (3, 3), "K")
        transform = matrix(config.get("world_to_camera"), (4, 4), "world_to_camera")
        if not np.allclose(k[2], [0, 0, 1]) or k[0, 0] <= 0 or k[1, 1] <= 0:
            raise ValueError("K 必须使用正焦距和末行 [0,0,1] 的针孔模型")
        if not np.allclose(transform[3], [0, 0, 0, 1]):
            raise ValueError("world_to_camera 末行必须为 [0,0,0,1]")
        # 坐标系：相机 x 向右、y 向下、z 向前。只支持无畸变图片。
        if config.get("distortion_model") != "none":
            raise ValueError("目前仅支持 distortion_model=none；畸变图片请提供像素对应表")
        camera_xyz = xyz @ transform[:3, :3].T + transform[:3, 3]
        projected = camera_xyz @ k.T
        valid &= camera_xyz[:, 2] > 0
        uv = np.full((len(vertices), 2), np.nan)
        np.divide(projected[:, :2], projected[:, 2:3], out=uv, where=valid[:, None])
    valid &= np.isfinite(uv).all(axis=1)
    valid &= (uv[:, 0] >= 0) & (uv[:, 0] < width) & (uv[:, 1] >= 0) & (uv[:, 1] < height)
    return uv, valid


def crop_cloud(ply, boxes, image, output, pixel_map=None, camera=None, padding=0,
               registration_report=None, surface_only=False, surface_tolerance=0.001):
    ply, boxes, image, output = [Path(p).resolve() for p in (ply, boxes, image, output)]
    if sum(p is not None for p in (pixel_map, camera, registration_report)) != 1:
        raise ValueError("必须提供 --registration-report、--pixel-map、--camera 中的一项")
    if not np.isfinite(padding) or padding < 0:
        raise ValueError("padding 必须为非负有限像素数")
    if not np.isfinite(surface_tolerance) or surface_tolerance < 0:
        raise ValueError("surface_tolerance 必须非负且有限")
    if surface_only and registration_report is None:
        raise ValueError("--surface-only 仅适用于拼接报告的 XY 正交预览")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise FileExistsError(f"输出目录非空，请指定新目录：{output}")
    report = json.loads(boxes.read_text(encoding="utf-8-sig"))
    matches = [r for r in report["images"] if Path(r["image_path"]).resolve() == image]
    if len(matches) != 1:
        raise ValueError("boxes.json 中必须有且仅有一条与 --image 完整路径匹配的记录；图片移动后请重新预测")
    record = matches[0]
    with Image.open(image) as img:
        width, height = img.size
    if (record["width"], record["height"]) != (width, height):
        raise ValueError("检测记录尺寸与当前图片不符，请重新预测")
    detections = record["detections"]
    for detection in detections:
        box = np.asarray(detection["xyxy"], dtype=float)
        if box.shape != (4,) or not np.isfinite(box).all() or box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError("检测框必须是有效的 [x1,y1,x2,y2]")
    vertices, properties = read_ply(ply)
    if registration_report is not None:
        config = json.loads(Path(registration_report).read_text(encoding="utf-8-sig"))
        for key, path in (("source_ply_sha256", ply), ("source_image_sha256", image)):
            if key in config and hashlib.sha256(path.read_bytes()).hexdigest() != config[key]:
                raise ValueError(f"映射快照与输入文件不匹配：{path}")
    uv, valid = pixel_coordinates(vertices, width, height, pixel_map, camera, registration_report)
    mapped_count = int(valid.sum())
    if not mapped_count:
        raise ValueError("没有点能映射到图片内，请检查映射和点云坐标系/单位")
    if surface_only:
        # 对每个像素取最小 Z，和 make_preview 的 nearest Z + 0.001m 规则一致。
        indices = np.flatnonzero(valid)
        pixel = uv[indices, 1].astype(np.int64) * width + uv[indices, 0].astype(np.int64)
        nearest = np.full(width * height, np.inf)
        np.minimum.at(nearest, pixel, vertices["z"][indices])
        valid[indices] &= vertices["z"][indices] <= nearest[pixel] + surface_tolerance
    output.mkdir(parents=True, exist_ok=True)
    summary = {
        "ply": str(ply), "image": str(image), "boxes": str(boxes),
        "mapping": str(Path(pixel_map or camera or registration_report).resolve()),
        "mapping_mode": "xy_orthographic" if registration_report else ("pixel_map" if pixel_map else "pinhole_camera"),
        "total_points": len(vertices), "projected_in_image": mapped_count,
        "eligible_points": int(valid.sum()), "surface_only": surface_only,
        "surface_tolerance_m": surface_tolerance if surface_only else None,
        "padding_pixels": padding, "crops": [],
    }
    for index, detection in enumerate(detections, 1):
        x1, y1, x2, y2 = detection["xyxy"]
        bounds = [max(0, x1-padding), max(0, y1-padding), min(width, x2+padding), min(height, y2+padding)]
        mask = valid & (uv[:, 0] >= bounds[0]) & (uv[:, 0] < bounds[2])
        mask &= (uv[:, 1] >= bounds[1]) & (uv[:, 1] < bounds[3])
        indices = np.flatnonzero(mask)
        class_name = re.sub(r"[^\w.-]", "_", str(detection.get("class_name", "object")))[:60]
        stem = f"{index:03d}_{class_name}"
        # 保存原始索引，便于检查、追踪；空框也保留记录，避免静默丢失。
        np.save(output / f"{stem}_indices.npy", indices)
        write_ply(output / f"{stem}.ply", vertices[mask], properties)
        summary["crops"].append({
            "detection_index": index-1, "detection": detection, "crop_xyxy": bounds,
            "point_count": len(indices), "ply": f"{stem}.ply", "indices": f"{stem}_indices.npy",
        })
    (output / "crop_report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return summary


def main():
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ply", type=Path, help="默认读取拼接报告同目录的 fused_cloud.ply")
    parser.add_argument("--image", type=Path, help="默认读取拼接报告同目录的 fused_preview.png")
    parser.add_argument("--boxes", type=Path, required=True, help="predict_boxes.py 输出的 boxes.json")
    parser.add_argument("--output", type=Path, default=root / "点云裁剪结果/DN50_1")
    mapping = parser.add_mutually_exclusive_group(required=True)
    mapping.add_argument("--registration-report", type=Path, help="stitch_rail_rgbd_mechvision.py 的 registration_report.json")
    mapping.add_argument("--pixel-map", type=Path, help="N×2 .npy，每个原始点对应的 [u,v]")
    mapping.add_argument("--camera", type=Path, help="无畸变针孔相机参数 JSON")
    parser.add_argument("--padding", type=float, default=0, help="向框外扩展的像素数")
    parser.add_argument("--surface-only", action="store_true", help="只取正交预览可见表面，默认保留框内所有深度")
    parser.add_argument("--surface-tolerance", type=float, default=0.001, help="可见表面厚度，单位米，默认 1mm")
    args = parser.parse_args()
    if args.registration_report:
        args.ply = args.ply or args.registration_report.parent / "fused_cloud.ply"
        args.image = args.image or args.registration_report.parent / "fused_preview.png"
    if args.ply is None or args.image is None:
        parser.error("请提供 --ply 和 --image，或使用原始拼接目录下的 --registration-report")
    try:
        report = crop_cloud(args.ply, args.boxes, args.image, args.output, args.pixel_map, args.camera, args.padding,
                            args.registration_report, args.surface_only, args.surface_tolerance)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    print(f"Input points: {report['total_points']}; mapped inside image: {report['projected_in_image']}")
    for crop in report["crops"]:
        print(f"{crop['ply']}: {crop['point_count']} points")
    if not report["crops"]:
        print("No detected boxes; no crop PLY files generated.")
    print(f"Output: {args.output.resolve()}")


if __name__ == "__main__":
    main()
