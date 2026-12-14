# coding: utf-8
"""预测图片并保存带框图片与原图像素坐标 JSON。"""

import argparse
import json
from pathlib import Path

from ultralytics import YOLO


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}


def main():
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="单张图片或包含图片的文件夹（不递归）")
    parser.add_argument("--model", type=Path, default=root / "ultralytics-main/runs/detect/train/weights/best.pt")
    parser.add_argument("--output", type=Path, default=root / "检测结果/boxes", help="已有同名目录时自动编号")
    parser.add_argument("--conf", type=float, default=0.25, help="置信度阈值，范围 0–1")
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--device", default=None, help="例如 0 或 cpu；默认自动选择")
    args = parser.parse_args()
    source, model_path, output = args.source.resolve(), args.model.resolve(), args.output.resolve()
    if not 0 <= args.conf <= 1 or args.imgsz <= 0:
        parser.error("--conf 必须在 0–1 之间，--imgsz 必须大于 0")
    if not model_path.is_file():
        parser.error(f"模型文件不存在：{model_path}")
    if source.is_dir():
        if not any(p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS for p in source.iterdir()):
            parser.error(f"文件夹内未找到支持的图片：{source}")
    elif not source.is_file() or source.suffix.lower() not in IMAGE_EXTENSIONS:
        parser.error(f"请指定存在的图片或图片文件夹：{source}")
    if output == source or (source.is_dir() and source in output.parents):
        parser.error("输出目录请放在输入图片文件夹之外")

    model = YOLO(str(model_path))
    if model.task != "detect":
        parser.error("此脚本用于目标检测模型")
    predictions = model.predict(
        source=str(source), conf=args.conf, imgsz=args.imgsz, device=args.device,
        stream=True, save=True, project=str(output.parent), name=output.name, exist_ok=False,
    )
    records = []
    save_dir = None
    for result in predictions:
        save_dir = Path(result.save_dir)
        height, width = result.orig_shape
        detections = []
        # Ultralytics 已把框坐标映射回原始图片尺寸，无需再按 imgsz 缩放。
        for box in result.boxes.cpu():
            class_id = int(box.cls.item())
            x1, y1, x2, y2 = box.xyxy[0].tolist()
            detections.append({
                "class_id": class_id,
                "class_name": result.names[class_id],
                "confidence": float(box.conf.item()),
                "xyxy": [x1, y1, x2, y2],
                "xywh": [x1, y1, x2 - x1, y2 - y1],
            })
        records.append({
            "image_path": str(Path(result.path).resolve()),
            "width": width, "height": height,
            "detections": detections,
        })
    if save_dir is None:
        parser.exit(1, "Error: 没有成功处理的图片\n")
    report = {
        "model": str(model_path), "confidence_threshold": args.conf,
        "coordinates": {"units": "pixels", "origin": "top-left", "xyxy": "[left, top, right, bottom]",
                        "xywh": "[left, top, width, height]"},
        "images": records,
    }
    json_path = save_dir / "boxes.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"Images: {len(records)}; boxes: {sum(len(r['detections']) for r in records)}")
    print(f"Output: {save_dir}")
    print(f"Box coordinates: {json_path}")


if __name__ == "__main__":
    main()
