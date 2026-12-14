```cd E:\Code\ultralytics-main
```
python -m pip install -e .
```
yolo detect train model=yolo26n.pt data="E:\Code\YOLODateSet_augmented_split\data.yaml" epochs=100 imgsz=640
```

```
yolo detect predict model="E:\Code\ultralytics-main\runs\detect\train\weights\best.pt" source="E:\Code\YOLODateSet_augmented_split\images\test" conf=0.25 save=True project="E:\Code\检测结果" name="test"
```