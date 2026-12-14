# coding: utf-8
"""将已划分的 YOLO 检测数据集复制并转换成 COCO detection 数据集。"""

import argparse
import json
import math
import shutil
from pathlib import Path

from PIL import Image


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def convert_split(images_dir, labels_dir, names):
    """返回 COCO 字典、图片相对路径和裁剪框数量；不修改输入。"""
    images_dir, labels_dir = Path(images_dir), Path(labels_dir)
    if not images_dir.is_dir() or not labels_dir.is_dir():
        raise FileNotFoundError(f"图片和标注目录必须同时存在：{images_dir}, {labels_dir}")
    paths = sorted(p for p in images_dir.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS)
    data = {
        "info": {"description": "YOLO to COCO detection dataset", "version": "1.0"},
        "licenses": [],
        "categories": [{"id": i + 1, "name": name, "supercategory": "object"} for i, name in enumerate(names)],
        "images": [],
        "annotations": [],
    }
    image_paths, matched_labels = [], set()
    clipped_count = 0
    for image_id, path in enumerate(paths, 1):
        relative = path.relative_to(images_dir)
        label_relative = relative.with_suffix(".txt")
        if label_relative in matched_labels:
            raise ValueError(f"同名不同后缀图片共用标注：{relative}")
        matched_labels.add(label_relative)
        label = labels_dir / label_relative
        if not label.is_file():
            raise FileNotFoundError(f"缺少标注（背景图片需有空 txt）：{label}")
        # Pillow 支持中文路径；不自动按 EXIF 旋转，以保持 YOLO 标注坐标系。
        with Image.open(path) as image:
            width, height = image.size
            image.verify()
        data["images"].append({"id": image_id, "file_name": relative.as_posix(), "width": width, "height": height})
        image_paths.append(relative)
        for line_number, line in enumerate(label.read_text(encoding="utf-8-sig").splitlines(), 1):
            if not line.strip():
                continue
            try:
                parts = line.split()
                if len(parts) != 5:
                    raise ValueError("仅支持五列检测框：class x_center y_center width height")
                class_id = int(parts[0])
                xc, yc, bw, bh = [float(v) for v in parts[1:]]
                if not 0 <= class_id < len(names):
                    raise ValueError("类别编号超出类别清单范围")
                if any(not math.isfinite(v) or not 0 <= v <= 1 for v in (xc, yc, bw, bh)) or min(bw, bh) <= 0:
                    raise ValueError("坐标必须归一化到 [0,1]，宽高必须大于 0")
                raw = ((xc - bw / 2) * width, (yc - bh / 2) * height,
                       (xc + bw / 2) * width, (yc + bh / 2) * height)
                x1, y1 = max(0.0, raw[0]), max(0.0, raw[1])
                x2, y2 = min(float(width), raw[2]), min(float(height), raw[3])
                if x2 <= x1 or y2 <= y1:
                    raise ValueError("检测框裁剪到图像后面积为 0")
            except ValueError as exc:
                raise ValueError(f"{label}:{line_number}: {exc}") from exc
            if any(not math.isclose(a, b, abs_tol=1e-9) for a, b in zip(raw, (x1, y1, x2, y2))):
                clipped_count += 1
            bbox = [x1, y1, x2 - x1, y2 - y1]
            data["annotations"].append({
                "id": len(data["annotations"]) + 1,
                "image_id": image_id,
                "category_id": class_id + 1,
                "bbox": bbox,
                "area": bbox[2] * bbox[3],
                "iscrowd": 0,
            })
    orphan_labels = sorted(p.relative_to(labels_dir).as_posix() for p in labels_dir.rglob("*.txt")
                           if p.relative_to(labels_dir) not in matched_labels and p.name != "classes.txt")
    if orphan_labels:
        raise ValueError(f"标注缺少对应图片：{orphan_labels[:5]}")
    return data, image_paths, clipped_count


def convert_dataset(dataset, output, classes=None):
    dataset, output = Path(dataset).resolve(), Path(output).resolve()
    if dataset == output or dataset in output.parents or output in dataset.parents:
        raise ValueError("输出目录必须与源数据目录分离，不能互相包含")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise FileExistsError(f"输出目录非空，请指定新的 --output：{output}")
    classes_path = Path(classes) if classes else dataset / "classes.txt"
    names = [line.strip() for line in classes_path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if not names:
        raise ValueError(f"类别清单为空：{classes_path}")
    if len(names) != len(set(names)):
        raise ValueError(f"类别清单含重复名称：{classes_path}")

    prepared = {}
    # 预先检查全部标注和图像，输入错误时不会生成半成品输出目录。
    for split in ("train", "val", "test"):
        images_dir, labels_dir = dataset / "images" / split, dataset / "labels" / split
        if split == "test" and not images_dir.exists() and not labels_dir.exists():
            continue
        data, paths, clipped = convert_split(images_dir, labels_dir, names)
        if split in ("train", "val") and not paths:
            raise ValueError(f"{split} 集没有图片")
        if split == "test" and not paths:
            continue
        prepared[split] = (data, paths, clipped)

    annotations_dir = output / "annotations"
    annotations_dir.mkdir(parents=True, exist_ok=True)
    report = {"source": str(dataset), "category_mapping": [
        {"yolo_id": i, "coco_id": i + 1, "name": name} for i, name in enumerate(names)
    ], "splits": {}}
    for split, (data, paths, clipped) in prepared.items():
        for relative in paths:
            destination = output / split / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dataset / "images" / split / relative, destination)
        json_path = annotations_dir / f"instances_{split}.json"
        json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        report["splits"][split] = {"images": len(paths), "annotations": len(data["annotations"]), "clipped_boxes": clipped}
    (output / "conversion_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path(__file__).resolve().parent.parent / "YOLODateSet_augmented_split")
    parser.add_argument("--output", type=Path, help="默认：<dataset>_coco，必须是新目录或空目录")
    parser.add_argument("--classes", type=Path, help="类别清单，每行一个类别，行号对应 YOLO 的 0 起始编号")
    args = parser.parse_args()
    dataset = args.dataset.resolve()
    output = args.output or dataset.with_name(f"{dataset.name}_coco")
    try:
        report = convert_dataset(dataset, output, args.classes)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    for split, counts in report["splits"].items():
        print(f"{split}: {counts['images']} images, {counts['annotations']} annotations, {counts['clipped_boxes']} clipped boxes")
    print(f"COCO dataset: {output.resolve()}")


if __name__ == "__main__":
    main()
