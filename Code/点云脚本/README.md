# 根据 YOLO 的 2D 框裁剪点云

可视化前端位于同级 `HTML界面`，入口为 [registration_viewer.html](../HTML界面/registration_viewer.html)，独立样式为 [registration_viewer.css](../HTML界面/css/registration_viewer.css)。完整便携版从软件根目录的 `启动程序.bat` 打开，迁移部署见 [部署说明](../deployment/部署说明.md)。本目录保留点云处理脚本和离线页面生成器。

裁剪后的 HALCON 模板配准见 [HALCON配准使用说明.md](HALCON配准使用说明.md)。入口 `register_clouds_halcon.py` 可自动匹配类别模板，并导出配准结果和几何中心位姿。

`crop_cloud_by_boxes.py` 读取 `predict_boxes.py` 输出的 `boxes.json`，每个检测框导出一个点云 PLY，并保存原始顶点索引。依赖 NumPy、Pillow，当前 `yolo26` 环境已安装，无需 Open3D。

## 当前 DN50_1 的使用方法

在 Anaconda Prompt 中激活环境：

```cmd
conda activate yolo26
```

先预测原始拼接预览图（新图不需要标注）：

```cmd
python "E:\Code\数据转换\predict_boxes.py" --source "D:\Desktop\点云拼接\scripts\DN50_1\rail_result\fused_preview.png" --output "E:\Code\检测结果\DN50_1_fused_boxes"
```

已有同名目录时，预测脚本自动编号为 `DN50_1_fused_boxes2` 等。以下裁剪命令的 `--boxes` 应使用终端实际打印的 JSON 路径：

```cmd
python "E:\Code\点云脚本\crop_cloud_by_boxes.py" --boxes "E:\Code\检测结果\DN50_1_fused_boxes\boxes.json" --registration-report "D:\Desktop\点云拼接\scripts\DN50_1\rail_result\registration_report.json" --output "E:\Code\点云裁剪结果\DN50_1_new"
```

指定原拼接报告后，脚本默认使用**报告同目录**的 `fused_cloud.ply` 和 `fused_preview.png`。也可显式添加 `--ply "点云完整路径" --image "图片完整路径"`。`--image` 路径必须与 `boxes.json` 中的图片记录一致；移动图片后请重新预测。

每次运行请指定新目录或空目录，裁剪脚本不会覆盖非空目录。当前已经实际生成的结果在 `E:\Code\点云裁剪结果\DN50_1_fused`。

## 映射原理与裁剪范围

拼接脚本 `stitch_rail_rgbd_mechvision.py` 的 `make_preview()` 生成的是 **XY 正交投影**。脚本直接读取 `registration_report.json` 的 `preview` 字段：

```text
u = floor((X - min_x) / resolution)
v = floor((Y - min_y) / resolution)
```

DN50_1 的分辨率为 `0.0005 米/像素`，图片大小为 `2416 × 932`。这里不使用原始采集相机的透视内参。图片不能额外缩放、裁剪或旋转，点云也不能改变坐标系和单位后仍沿用该映射。

默认保留投影落在框内的**所有深度**的点，相当于沿 Z 方向截取矩形柱。因此框后面的结构也可能被包含，不能等同于实例分割。投影坐标采用原图像素，左/上边界包含，右/下边界不包含。重叠的框可以包含相同点。

可选参数：

| 参数 | 作用 |
|---|---|
| `--padding 5` | 检测框向四周扩展 5 像素，默认 0 |
| `--surface-only` | 只保留正交预览可见表面：同像素最小 Z 后方 1mm 内的点 |
| `--surface-tolerance 0.002` | 配合 surface-only，将可见表面厚度改为 2mm；单位米 |

`--surface-only` 与原拼接预览的可见点规则一致，但会舍弃物体背面。它在当前提供的 PLY 上重新计算最近表面；若 PLY 已经过滤，可能与生成预览时的原始可见集合略有不同。

## 输出内容

```text
DN50_1_new/
├── 001_8M04RT90.ply
├── 001_8M04RT90_indices.npy
├── ...
└── crop_report.json
```

- `.ply`：每个检测框的点云，保留 XYZ、法线以及输入存在的其他标量顶点属性。保持原坐标、单位和顶点顺序，不保存网格面。可使用 CloudCompare 或 MeshLab 打开。
- `*_indices.npy`：对应点在原 PLY 中的 0 起始索引，顺序与输出 PLY 一致。
- `crop_report.json`：每个框的类别、置信度、原框、扩展后的框、点数和输出文件路径。
- 空框输出 0 点 PLY；未检测到任何框时只生成报告。检测是否正确应结合预测保存的带框图片检查。

原拼接报告记录 `point_count=672353`，但当前 PLY 头部为 `549770` 个点，且已不含曲率字段。裁剪以当前 PLY 实际顶点数为准；坐标映射使用报告的 `preview` 网格，不要求点数相同。若点云曾平移、缩放或旋转，应先恢复坐标或重新生成映射。

## 其他数据与映射

其他拼接项目使用各自的 `registration_report.json` 即可。`DN50_1_mapping.json` 是当前项目的网格参数快照，附带原 PNG/PLY 的 SHA256；如需使用该快照，应显式传入原始 PLY 和 PNG 路径，脚本会校验文件哈希。

脚本也支持以下映射替代项，三者只能选一项：

- `--pixel-map points_uv.npy`：N×2 数值数组，每行 `[u,v]` 与原始 PLY 顶点一一同序，无映射的点用 NaN 或负值标记。
- `--camera camera.json`：无畸变针孔相机。JSON 含 `image_size: [宽,高]`、3×3 内参 `K`、4×4 点云到相机变换 `world_to_camera` 和 `distortion_model: "none"`。相机 x 向右、y 向下、z 向前。此方式不适用于本项目的正交拼接预览。

用 `python "E:\Code\点云脚本\crop_cloud_by_boxes.py" --help` 查看所有参数。
