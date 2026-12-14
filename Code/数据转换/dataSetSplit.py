# coding: utf-8
"""按原图分组划分 YOLO 检测数据集，增强版本仅用于训练。"""

import argparse
import json
import math
import random
import re
import shutil
from pathlib import Path


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
AUGMENTED_NAME = re.compile(r"^(.*)_aug_\d+$")
SPLITS = ("train", "val", "test")


def split_dataset(dataset, output, ratios=(0.8, 0.1, 0.1), seed=42):
    """识别 data-augmentation.py 的 *_aug_001 文件名；复制文件，不移动源文件。"""
    dataset, output = Path(dataset).resolve(), Path(output).resolve()
    if len(ratios) != 3 or any(not math.isfinite(r) or r < 0 for r in ratios):
        raise ValueError("需要三个非负、有限的划分比例")
    if not math.isclose(sum(ratios), 1.0, abs_tol=1e-9):
        raise ValueError("train、val、test 比例之和必须为 1")
    if ratios[0] <= 0 or ratios[1] <= 0:
        raise ValueError("训练集、验证集比例必须大于 0；测试集可设为 0")
    if output == dataset or dataset in output.parents or output in dataset.parents:
        raise ValueError("输出目录必须与源数据目录分离，不能互相包含")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise FileExistsError(f"输出目录已存在且非空，请指定新的 --output：{output}")

    images_dir, labels_dir = dataset / "JPEGImages", dataset / "Annotations"
    if not images_dir.is_dir() or not labels_dir.is_dir():
        raise FileNotFoundError("源目录必须包含 JPEGImages 和 Annotations")
    classes_path = labels_dir / "classes.txt"
    if not classes_path.is_file():
        classes_path = dataset / "labels.txt"
    names = [line.strip() for line in classes_path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if not names:
        raise ValueError(f"类别清单为空：{classes_path}")

    images = sorted(p for p in images_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS)
    if not images:
        raise ValueError(f"未找到图片：{images_dir}")
    groups, stems = {}, set()
    # 先检查全部输入，再创建输出目录，避免缺失标注导致不完整划分。
    for image in images:
        if image.stem in stems:
            raise ValueError(f"存在同名不同后缀图片，无法唯一匹配标注：{image.stem}")
        stems.add(image.stem)
        label = labels_dir / f"{image.stem}.txt"
        if not label.is_file():
            raise FileNotFoundError(f"缺少标注（背景图也应有空 txt）：{label}")
        for line_no, line in enumerate(label.read_text(encoding="utf-8-sig").splitlines(), 1):
            if not line.strip():
                continue
            try:
                values = line.split()
                if len(values) != 5:
                    raise ValueError("应为 class x_center y_center width height 五列")
                class_id = int(values[0])
                box = [float(v) for v in values[1:]]
                if not 0 <= class_id < len(names):
                    raise ValueError("类别编号不在类别清单范围内")
                if any(not math.isfinite(v) or not 0 <= v <= 1 for v in box) or min(box[2:]) <= 0:
                    raise ValueError("框坐标必须归一化到 [0,1]，宽高必须大于 0")
            except ValueError as exc:
                raise ValueError(f"{label}:{line_no}: {exc}") from exc
        match = AUGMENTED_NAME.fullmatch(image.stem)
        group_id = match.group(1) if match else image.stem
        groups.setdefault(group_id, []).append(image)
    orphans = sorted(p.name for p in labels_dir.glob("*.txt") if p.name != "classes.txt" and p.stem not in stems)
    if orphans:
        raise ValueError(f"有标注但无对应图片：{orphans[:5]}")
    for group_id, members in groups.items():
        if not any(p.stem == group_id for p in members):
            raise ValueError(f"增强分组缺少原图：{group_id}")

    group_ids = sorted(groups)
    random.Random(seed).shuffle(group_ids)
    train_count = int(len(group_ids) * ratios[0])
    val_count = int(len(group_ids) * ratios[1])
    counts = (train_count, val_count, len(group_ids) - train_count - val_count)
    # test=0 时，把取整余数分配给最后一个启用的子集。
    if ratios[2] == 0:
        counts = (train_count, len(group_ids) - train_count, 0) if ratios[1] else (len(group_ids), 0, 0)
    if any(ratio > 0 and count == 0 for ratio, count in zip(ratios, counts)):
        raise ValueError("当前分组数不足以按该比例划分非空子集，请调整比例")

    manifest = {"source": str(dataset), "seed": seed, "ratios": list(ratios), "splits": {}, "excluded_eval_augmentations": []}
    offset = 0
    for split, count in zip(SPLITS, counts):
        selected = group_ids[offset:offset + count]
        offset += count
        destination_images, destination_labels = output / "images" / split, output / "labels" / split
        destination_images.mkdir(parents=True, exist_ok=True)
        destination_labels.mkdir(parents=True, exist_ok=True)
        copied = []
        for group_id in selected:
            for image in groups[group_id]:
                if split != "train" and image.stem != group_id:
                    manifest["excluded_eval_augmentations"].append(image.name)
                    continue
                shutil.copy2(image, destination_images / image.name)
                label = labels_dir / f"{image.stem}.txt"
                shutil.copy2(label, destination_labels / label.name)
                copied.append(image.name)
        manifest["splits"][split] = {"groups": selected, "images": copied}

    # JSON 引号也是合法 YAML 引号，无需额外安装 PyYAML。
    yaml_lines = [f"path: {json.dumps(output.as_posix(), ensure_ascii=False)}", "train: images/train", "val: images/val"]
    if counts[2]:
        yaml_lines.append("test: images/test")
    yaml_lines.append("names:")
    yaml_lines.extend(f"  {index}: {json.dumps(name, ensure_ascii=False)}" for index, name in enumerate(names))
    (output / "data.yaml").write_text("\n".join(yaml_lines) + "\n", encoding="utf-8")
    (output / "classes.txt").write_text("\n".join(names) + "\n", encoding="utf-8")
    (output / "split_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path(__file__).resolve().parent.parent / "YOLODateSet_augmented")
    parser.add_argument("--output", type=Path, help="默认：<dataset>_split；必须为空目录或新目录")
    parser.add_argument("--ratios", type=float, nargs=3, default=(0.8, 0.1, 0.1), metavar=("TRAIN", "VAL", "TEST"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    dataset = args.dataset.resolve()
    output = args.output or dataset.with_name(f"{dataset.name}_split")
    try:
        manifest = split_dataset(dataset, output, args.ratios, args.seed)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    for split, info in manifest["splits"].items():
        print(f"{split}: {len(info['groups'])} original groups, {len(info['images'])} images")
    print(f"Excluded evaluation augmentations: {len(manifest['excluded_eval_augmentations'])}")
    print(f"Dataset config: {output.resolve() / 'data.yaml'}")


if __name__ == "__main__":
    main()
