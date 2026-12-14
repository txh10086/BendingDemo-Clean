# YOLO 数据集增强、划分与 COCO 转换

本目录包含三个脚本，可将已标注的 YOLO **目标检测**数据集依次增强、划分，并转换成 COCO detection 格式。命令在 PowerShell 中运行；路径含中文或空格时，请保留双引号。
```
labelimg ./JPEGImages labels.txt ./Annotations
```
## 环境与源数据

- Python 3.9 或更新版本。
- 安装图像依赖：

  ```powershell
  python -m pip install Pillow
  ```

- 输入 YOLO 数据集目录须有 `JPEGImages`、`Annotations` 两个文件夹。每张图片须有同名 `.txt` 标注；无目标的背景图片也须有空的 `.txt` 文件。标注每行格式为 `类别编号 x中心 y中心 宽 高`，坐标和宽高均相对于整张图片归一化到 0–1。
- 类别清单优先从 `Annotations/classes.txt` 读取；若不存在，则读取数据集根目录的 `labels.txt`。每行一个类别，行号从 0 开始，对应 YOLO 类别编号。

当前目录结构示例：

```text
E:\Code\
├── YOLODateSet\                  # 原始数据集
│   ├── JPEGImages\
│   ├── Annotations\
│   │   ├── classes.txt
│   │   └── rgb_image_00000.txt
│   └── labels.txt                 # 可选类别清单
└── 数据转换\
    ├── data-augmentation.py
    ├── dataSetSplit.py
    └── yoloTococo.py
```

## 一次完成完整流程

在 PowerShell 逐条执行以下命令。默认路径与上面的目录结构一致：

```powershell
python "E:\Code\数据转换\data-augmentation.py"
python "E:\Code\数据转换\dataSetSplit.py"
python "E:\Code\数据转换\yoloTococo.py"
```

三个步骤的默认输出依次为：

1. `E:\Code\YOLODateSet_augmented`：原图和增强图片、YOLO 标注。
2. `E:\Code\YOLODateSet_augmented_split`：分好的 YOLO 数据集及训练配置 `data.yaml`。
3. `E:\Code\YOLODateSet_augmented_split_coco`：COCO 图片和 JSON 标注。

脚本会在目标目录已有内容时停止，以免覆盖已有结果。需要重跑时，请先通过 `--output` 指定新的目录。

## 单独运行与自定义参数

### 1. 增强已标注的 YOLO 数据集

```powershell
python "E:\Code\数据增强\data-augmentation.py" `
  --dataset "E:\Code\YOLODateSet" `
  --output "E:\Code\YOLODateSet_augmented" `
  --num-aug 3 `
  --seed 42
```

`--num-aug` 指每张原图生成的增强版本数，默认 3。脚本在颜色亮度、对比度和饱和度上做轻微随机变化，并随机水平翻转；水平翻转会同步修改框的 x 中心坐标。原图与标注会一同复制，源数据不会被修改。固定 `--seed` 可复现生成顺序和增强参数。

### 2. 划分 YOLO 数据集

```powershell
python "E:\Code\数据增强\dataSetSplit.py" `
  --dataset "E:\Code\YOLODateSet_augmented" `
  --output "E:\Code\YOLODateSet_augmented_split" `
  --ratios 0.8 0.1 0.1 `
  --seed 42
```

`--ratios` 顺序是训练集、验证集、测试集，默认 8:1:1；若不需要测试集，可设为 `--ratios 0.8 0.2 0`。固定随机种子可复现划分。

脚本按文件名将 `rgb_image_00000.jpg` 与 `rgb_image_00000_aug_001.jpg` 等增强版本归为同一组，先按**原图组**划分，再把增强版本只放入训练集。验证集和测试集只包含原图，避免同一张图的相似版本同时出现在训练与评估数据中。输出的 `data.yaml` 可直接用于 Ultralytics YOLO 训练，例如：

```powershell
yolo detect train model=yolo11n.pt data="E:\Code\YOLODateSet_augmented_split\data.yaml" epochs=100 imgsz=640
```

### 3. 转换成 COCO detection

```powershell
python "E:\Code\数据增强\yoloTococo.py" `
  --dataset "E:\Code\YOLODateSet_augmented_split" `
  --output "E:\Code\YOLODateSet_augmented_split_coco"
```

`--classes` 可指定自定义类别清单；默认读取划分目录根部的 `classes.txt`。COCO 类别编号从 1 开始，因此脚本会将 YOLO 的 0 起始编号加 1。框会从 YOLO 归一化中心点格式转换为 COCO 像素格式 `[x左上, y左上, 宽, 高]`；超出图像边缘的部分会裁到边缘，转换报告会记录裁剪框数量。

输出结构：

```text
YOLODateSet_augmented_split_coco\
├── train\                        # COCO 图片
├── val\
├── test\                          # 若源数据集有测试集
├── annotations\
│   ├── instances_train.json
│   ├── instances_val.json
│   └── instances_test.json
└── conversion_report.json
```

COCO JSON 中图片的 `file_name` 是相对于对应集合图片目录的路径。使用 COCO API 时，将 `annotations/instances_train.json` 与 `train/` 配对，验证和测试集同理。此脚本转换的是**目标检测框**，不生成实例分割掩膜。

## 预测新图片并获取 2D 检测框

使用训练时的 `yolo26` 环境运行 `predict_boxes.py`。新图片不需要标注。脚本默认加载 `E:\Code\ultralytics-main\runs\detect\train\weights\best.pt`，通过 `--model` 可指定其他检测模型。

以下命令可在 Anaconda Prompt（CMD）或 PowerShell 中直接运行；请将 `--source` 替换为真实图片路径：

```cmd
python "E:\Code\数据转换\predict_boxes.py" --source "E:\待检测图片\test.jpg"
```

批量预测一个文件夹内的图片（不包含子文件夹）：

```cmd
python "E:\Code\数据转换\predict_boxes.py" --source "E:\待检测图片" --output "E:\Code\检测结果\my_boxes" --conf 0.25
```

输出目录包含带检测框的图片与 `boxes.json`，默认输出到 `E:\Code\检测结果\boxes`；已有同名目录时自动编号。JSON 按图片保存尺寸和 `detections` 数组，数组中每个目标包含：

| 字段 | 含义 |
|---|---|
| `class_id` | 模型类别编号，从 0 开始 |
| `class_name` | 模型类别名称 |
| `confidence` | 检测置信度 |
| `xyxy` | `[左边界x, 上边界y, 右边界x, 下边界y]` |
| `xywh` | `[左上角x, 左上角y, 宽, 高]`，前两项不是中心点 |

所有框坐标都是**原始图片上的浮点像素坐标**，左上角为原点，x 向右、y 向下。无需根据模型的 `--imgsz` 再缩放。未检出目标时，图片仍会记录，`detections` 为空数组。

可选参数：`--conf` 为置信度阈值（默认 0.25），`--imgsz` 为推理输入尺寸（默认 640），`--device cpu` 强制用 CPU，`--device 0` 指定第一张可用 NVIDIA 显卡。

在 Python 中读取 JSON：

```python
import json

with open(r"E:\Code\检测结果\boxes\boxes.json", encoding="utf-8") as f:
    report = json.load(f)

for image in report["images"]:
    for target in image["detections"]:
        x1, y1, x2, y2 = target["xyxy"]
        print(image["image_path"], target["class_name"], target["confidence"], x1, y1, x2, y2)
```

## 检查结果与常见问题

- 划分结果中图片和标签分别位于 `images/<集合>/`、`labels/<集合>/`，同名文件一一对应。
- 转换摘要和类别编号映射保存在 `conversion_report.json`。
- `FileExistsError` 表示目标目录非空。请用一个新的 `--output` 路径运行，或自行确认后清空目标目录再运行。
- 缺少 `.txt`、类别清单为空、框格式错误或类别编号超出范围时，脚本会停止并指出问题文件。先修正源数据再重新运行。
- 划分比例要求合计为 1，训练集和验证集比例都必须大于 0；测试集比例可以为 0。数据组数量太少，无法组成非空集合时，请减少划分集合或调整比例。
- 如果原图来自视频连续帧，随机按原图组划分仍可能把相邻帧分进不同集合。要评估对新场景的泛化能力，应先按视频、拍摄批次或时间段划分，再分别做增强。
