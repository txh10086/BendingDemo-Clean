# coding: utf-8
"""Create a YOLO detection dataset with label-aware augmentations."""

import argparse
import random
import shutil
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def parse_yolo_label(label_path):
    """Read YOLO detection rows and reject malformed boxes before augmenting."""
    rows = []
    for line_number, line in enumerate(label_path.read_text(encoding="utf-8-sig").splitlines(), 1):
        parts = line.split()
        if not parts:
            continue
        if len(parts) != 5:
            raise ValueError(f"{label_path}:{line_number}: expected class x_center y_center width height")
        try:
            class_id = int(parts[0])
            box = [float(value) for value in parts[1:]]
        except ValueError as exc:
            raise ValueError(f"{label_path}:{line_number}: invalid YOLO values") from exc
        if class_id < 0 or any(value < 0 or value > 1 for value in box):
            raise ValueError(f"{label_path}:{line_number}: class and normalized box values must be non-negative and at most 1")
        rows.append((class_id, box))
    return rows


def write_yolo_label(label_path, rows):
    with label_path.open("w", encoding="utf-8", newline="\n") as output:
        for class_id, box in rows:
            output.write(f"{class_id} " + " ".join(f"{value:.6f}" for value in box) + "\n")


def augment_image(image, rows, rng):
    """Apply label-safe color changes and an optional exact horizontal flip."""
    result = image.copy()
    if rng.random() < 0.5:
        result = ImageOps.mirror(result)
        rows = [(class_id, [1.0 - box[0], *box[1:]]) for class_id, box in rows]

    result = ImageEnhance.Brightness(result).enhance(rng.uniform(0.75, 1.25))
    result = ImageEnhance.Contrast(result).enhance(rng.uniform(0.8, 1.2))
    if result.mode in ("RGB", "RGBA"):
        result = ImageEnhance.Color(result).enhance(rng.uniform(0.75, 1.25))
    return result, rows


def build_dataset(dataset_dir, output_dir, augmentations_per_image=3, seed=None):
    images_dir = dataset_dir / "JPEGImages"
    labels_dir = dataset_dir / "Annotations"
    if not images_dir.is_dir() or not labels_dir.is_dir():
        raise FileNotFoundError("Expected dataset folders: JPEGImages and Annotations")

    images = sorted(path for path in images_dir.iterdir() if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS)
    if not images:
        raise ValueError(f"No supported images found in {images_dir}")
    if output_dir.resolve() == dataset_dir.resolve() or dataset_dir.resolve() in output_dir.resolve().parents:
        raise ValueError("Output must be separate from the source dataset")
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(f"Output directory is not empty: {output_dir}")

    output_images = output_dir / "JPEGImages"
    output_labels = output_dir / "Annotations"
    output_images.mkdir(parents=True, exist_ok=True)
    output_labels.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)

    for image_path in images:
        label_path = labels_dir / f"{image_path.stem}.txt"
        if not label_path.is_file():
            raise FileNotFoundError(f"Missing YOLO label file: {label_path}")
        rows = parse_yolo_label(label_path)

        shutil.copy2(image_path, output_images / image_path.name)
        shutil.copy2(label_path, output_labels / label_path.name)
        with Image.open(image_path) as source:
            source.load()
            for index in range(1, augmentations_per_image + 1):
                augmented, augmented_rows = augment_image(source, rows, rng)
                output_name = f"{image_path.stem}_aug_{index:03d}{image_path.suffix.lower()}"
                augmented.save(output_images / output_name)
                write_yolo_label(output_labels / f"{Path(output_name).stem}.txt", augmented_rows)

    for metadata_name in ("classes.txt",):
        metadata = labels_dir / metadata_name
        if metadata.is_file():
            shutil.copy2(metadata, output_labels / metadata.name)
    for metadata_name in ("labels.txt", "readme.txt"):
        metadata = dataset_dir / metadata_name
        if metadata.is_file():
            shutil.copy2(metadata, output_dir / metadata.name)

    return len(images), len(images) * augmentations_per_image


def main():
    script_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Augment a YOLO detection dataset while keeping labels aligned.")
    parser.add_argument("--dataset", type=Path, default=script_dir.parent / "YOLODateSet", help="source dataset root")
    parser.add_argument("--output", type=Path, help="output dataset root (default: <dataset>_augmented)")
    parser.add_argument("--num-aug", type=int, default=3, help="augmented images generated per source image")
    parser.add_argument("--seed", type=int, default=42, help="random seed for reproducible augmentations")
    args = parser.parse_args()
    if args.num_aug < 0:
        parser.error("--num-aug must be zero or greater")

    dataset_dir = args.dataset.resolve()
    output_dir = args.output.resolve() if args.output else dataset_dir.with_name(f"{dataset_dir.name}_augmented")
    original_count, augmented_count = build_dataset(dataset_dir, output_dir, args.num_aug, args.seed)
    print(f"Source images: {original_count}")
    print(f"Augmented images: {augmented_count}")
    print(f"Output dataset: {output_dir}")


if __name__ == "__main__":
    main()
