# coding: utf-8
"""Loopback-only Ultralytics inference API used by the local workflow viewer.

Run from the Python environment that has Ultralytics and the training dependencies:
    python inference_service.py --host 127.0.0.1 --port 8766
The service accepts only local browser requests, keeps the selected checkpoint in
memory, and never uploads images or weights outside this computer.
"""

import argparse
import base64
import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import re
import subprocess
import zipfile
import mimetypes
import training_service
import camera_service
import stitch_service
from app_config import ROOT, CONFIG, public_settings, halcon_root, service_revision
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, unquote, parse_qs

MODEL_LOCK = threading.Lock()
MODEL = None
MODEL_INFO = None
MODEL_CACHE_DIR = None
MAX_BODY = 768 * 1024 * 1024
SERVICE_REVISION = service_revision()


def get_model_cache_dir():
    global MODEL_CACHE_DIR
    if MODEL_CACHE_DIR is None:
        MODEL_CACHE_DIR = Path(tempfile.mkdtemp(prefix="yolo26-viewer-weights-"))
    return MODEL_CACHE_DIR


def load_model(payload):
    global MODEL, MODEL_INFO
    name = Path(str(payload.get("name", "best.pt"))).name
    if Path(name).suffix.lower() != ".pt":
        raise ValueError("请选择 Ultralytics .pt 权重文件")
    encoded = payload.get("weights_base64")
    if not isinstance(encoded, str) or not encoded:
        raise ValueError("权重文件内容为空")
    try:
        weights = base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise ValueError("权重数据编码无效") from exc
    if len(weights) < 1024:
        raise ValueError("权重文件过小，不像有效的 PyTorch checkpoint")
    digest = hashlib.sha256(weights).hexdigest()
    if MODEL is not None and MODEL_INFO and MODEL_INFO["sha256"] == digest:
        return MODEL_INFO

    from ultralytics import YOLO

    checkpoint = get_model_cache_dir() / (digest + ".pt")
    if not checkpoint.is_file():
        checkpoint.write_bytes(weights)
    # Load before swapping the active model so a bad checkpoint doesn't discard a working one.
    model = YOLO(str(checkpoint))
    info = {
        "name": name,
        "task": model.task,
        "classes": {str(k): str(v) for k, v in model.names.items()},
        "sha256": digest,
        "bytes": len(weights),
    }
    with MODEL_LOCK:
        MODEL, MODEL_INFO = model, info
    return info


class Handler(BaseHTTPRequestHandler):
    server_version = "YOLO26LocalViewer/1.0"

    def log_message(self, format_string, *args):
        print("[viewer-api] " + format_string % args, flush=True)

    def send_headers(self, status, content_type="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Cache-Control", "no-store")

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_headers(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_BODY:
            raise ValueError("请求体为空或超出大小限制（768 MB）")
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("请求 JSON 无效") from exc

    def do_OPTIONS(self):
        self.send_headers(204)
        self.end_headers()

    def do_GET(self):
        route = urlparse(self.path).path
        if route.startswith('/api/stitch/files/'):
            try:
                parts = route.split('/')
                if len(parts) != 6:
                    raise ValueError('无效的拼接文件路径')
                target = stitch_service.artifact_path(parts[4], parts[5])
                self.send_headers(200, mimetypes.guess_type(target.name)[0] or 'application/octet-stream')
                self.send_header('Content-Length', str(target.stat().st_size))
                if target.suffix != '.png' or parse_qs(urlparse(self.path).query).get('download'):
                    self.send_header('Content-Disposition', 'attachment; filename="' + target.name + '"')
                self.end_headers()
                with target.open('rb') as source:
                    import shutil
                    shutil.copyfileobj(source, self.wfile)
            except ValueError as exc:
                self.send_json(400, {'error': str(exc)})
            return
        if route.startswith('/api/camera/files/'):
            parts = route.split('/')
            try:
                if len(parts) != 6:
                    raise ValueError('无效的采集文件路径')
                target = camera_service.artifact_path(parts[4], parts[5])
                if not target.is_file():
                    self.send_json(404, {'error': '采集文件不存在'})
                    return
                self.send_headers(200, mimetypes.guess_type(target.name)[0] or 'application/octet-stream')
                self.send_header('Content-Length', str(target.stat().st_size))
                requested_name = parse_qs(urlparse(self.path).query).get('filename', [''])[0]
                download_name = requested_name if re.fullmatch(r'(?:rgb_image_|depth_image_|point_cloud_)\d+\.(?:jpg|png|ply|tiff)', requested_name) else target.name
                if requested_name or target.suffix in {'.tiff', '.ply'}:
                    self.send_header('Content-Disposition', 'attachment; filename="' + download_name + '"')
                self.end_headers()
                with target.open('rb') as source:
                    import shutil
                    shutil.copyfileobj(source, self.wfile)
            except ValueError as exc:
                self.send_json(400, {'error': str(exc)})
            return
        if route in {'/', '/ui', '/ui/'}:
            self.send_headers(302)
            self.send_header('Location', '/ui/registration_viewer.html')
            self.end_headers()
            return
        if route.startswith('/ui/'):
            frontend = (ROOT / 'HTML界面').resolve()
            target = (frontend / unquote(route[4:])).resolve()
            if not target.is_relative_to(frontend) or target.suffix.lower() not in {'.html', '.css', '.js'} or not target.is_file():
                self.send_json(404, {'error': 'Frontend resource not found'})
                return
            body = target.read_bytes()
            content_type = mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
            self.send_headers(200, content_type + '; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if route == "/api/health":
            try:
                import ultralytics
                import torch
                info = {"ok": True, "ultralytics": ultralytics.__version__, "cuda": bool(torch.cuda.is_available()),
                        "device": "CUDA" if torch.cuda.is_available() else "CPU",
                        "capabilities": ["predict", "crop", "register", "train", "train_continue", "camera", "folder_picker", "stitch"], "api_version": 9, "model": MODEL_INFO,
                        "service_revision": SERVICE_REVISION, "pid": os.getpid(),
                        "application": "pointcloud-vision", "app_root": str(ROOT), "settings": public_settings()}
                self.send_json(200, info)
            except Exception as exc:
                self.send_json(500, {"ok": False, "error": str(exc)})
            return
        self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        route = urlparse(self.path).path
        try:
            payload = self.read_json()
            if route.startswith('/api/stitch/'):
                self.send_json(200, stitch_service.dispatch(route.removeprefix('/api/stitch/'), payload))
                return
            if route.startswith('/api/camera/'):
                self.send_json(200, camera_service.CAMERA.dispatch(route.removeprefix('/api/camera/'), payload))
                return
            if route == "/api/model":
                self.send_json(200, {"ok": True, "model": load_model(payload)})
                return
            if route == "/api/train/start":
                self.send_json(200, training_service.start_job(payload))
                return
            if route == "/api/train/continue":
                self.send_json(200, training_service.continue_job(payload))
                return
            if route == "/api/train/status":
                self.send_json(200, training_service.job_status(payload.get('id')))
                return
            if route == "/api/train/list":
                self.send_json(200, training_service.list_jobs())
                return
            if route == "/api/train/cancel":
                self.send_json(200, training_service.cancel_job(payload.get('id')))
                return
            if route == "/api/train/artifact":
                self.send_json(200, training_service.artifact(payload))
                return
            if route == "/api/train/use":
                job = training_service.job_status(payload.get('id'))['job']
                if job['state'] != 'completed' or not job['best_available']:
                    raise ValueError('请等待训练完成并生成 best.pt 后再用于检测')
                weights = training_service.artifact({'id': payload.get('id'), 'name': 'best.pt'})
                self.send_json(200, {'ok': True, 'model': load_model({'name': 'trained_best.pt', 'weights_base64': weights['data_base64']})})
                return
            if route == "/api/predict":
                self.predict(payload)
                return
            if route == "/api/crop":
                self.crop_by_detections(payload)
                return
            if route == "/api/register":
                self.register_crops(payload)
                return
            self.send_json(404, {"error": "Not found"})
        except ValueError as exc:
            self.send_json(400, {"error": str(exc)})
        except Exception as exc:
            self.send_json(500, {"error": str(exc), "type": type(exc).__name__})

    def predict(self, payload):
        if MODEL is None:
            raise ValueError("请先加载 best.pt 权重")
        if MODEL.task != "detect":
            raise ValueError("当前只支持目标检测权重，模型任务为 " + str(MODEL.task))
        name = Path(str(payload.get("name", "image.jpg"))).name
        suffix = Path(name).suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}:
            raise ValueError("图片格式不支持")
        encoded = payload.get("image_base64")
        if not isinstance(encoded, str) or not encoded:
            raise ValueError("图片内容为空")
        try:
            image_bytes = base64.b64decode(encoded, validate=True)
        except (ValueError, base64.binascii.Error) as exc:
            raise ValueError("图片数据编码无效") from exc
        if not image_bytes or len(image_bytes) > 128 * 1024 * 1024:
            raise ValueError("图片为空或大于 128 MB")
        conf = float(payload.get("conf", 0.25))
        imgsz = int(payload.get("imgsz", 640))
        if not 0 <= conf <= 1 or not 32 <= imgsz <= 4096:
            raise ValueError("conf 需在 0–1 且 imgsz 需在 32–4096")

        import cv2

        fd, temp_name = tempfile.mkstemp(suffix=suffix, prefix="viewer-image-")
        os.close(fd)
        try:
            Path(temp_name).write_bytes(image_bytes)
            with MODEL_LOCK:
                results = MODEL.predict(source=temp_name, conf=conf, imgsz=imgsz, verbose=False, save=False)
            if not results:
                raise RuntimeError("模型未返回推理结果")
            result = results[0]
            height, width = result.orig_shape
            detections = []
            for box in result.boxes.cpu():
                class_id = int(box.cls.item())
                x1, y1, x2, y2 = [float(v) for v in box.xyxy[0].tolist()]
                detections.append({"class_id": class_id, "class_name": str(result.names[class_id]),
                                   "confidence": float(box.conf.item()), "xyxy": [x1, y1, x2, y2],
                                   "xywh": [x1, y1, x2 - x1, y2 - y1]})
            ok, jpeg = cv2.imencode(".jpg", result.plot())
            if not ok:
                raise RuntimeError("检测结果图编码失败")
            self.send_json(200, {"ok": True, "name": name, "width": int(width), "height": int(height),
                                 "confidence_threshold": conf, "model": MODEL_INFO["name"],
                                 "detections": detections,
                                 "annotated_jpeg_base64": base64.b64encode(jpeg.tobytes()).decode("ascii")})
        finally:
            try:
                os.unlink(temp_name)
            except OSError:
                pass

    def crop_by_detections(self, payload):
        """Crop a supplied stitched PLY using the active detection boxes and XY mapping."""
        cloud_bytes = base64.b64decode(payload.get("ply_base64", ""), validate=True)
        image_bytes = base64.b64decode(payload.get("image_base64", ""), validate=True)
        if not cloud_bytes or len(cloud_bytes) > 512 * 1024 * 1024:
            raise ValueError("PLY 为空或大于 512 MB")
        if not image_bytes or len(image_bytes) > 128 * 1024 * 1024:
            raise ValueError("图片为空或大于 128 MB")
        detections = payload.get("detections")
        if not isinstance(detections, list):
            raise ValueError("检测框列表无效；请先在 2D 检测页运行模型")
        mapping = payload.get("registration_report")
        if not isinstance(mapping, dict) or not isinstance(mapping.get("preview"), dict):
            raise ValueError("registration_report.json 缺少 preview 投影映射")
        width, height = int(payload.get("width", 0)), int(payload.get("height", 0))
        preview = mapping["preview"]
        if (preview.get("width"), preview.get("height")) != (width, height):
            raise ValueError("检测预览图片尺寸与 registration_report.json 的预览网格不一致；必须用原始 fused_preview.png 推理")
        if not detections:
            raise ValueError("当前检测结果没有 2D 框，无点云可裁剪")

        repo_scripts = Path(__file__).resolve().parent.parent / "点云脚本"
        if str(repo_scripts) not in sys.path:
            sys.path.insert(0, str(repo_scripts))
        from crop_cloud_by_boxes import crop_cloud
        from PIL import Image
        import io

        image_name = Path(str(payload.get("image_name", "preview.png"))).name
        ply_name = Path(str(payload.get("ply_name", "fused_cloud.ply"))).name
        with tempfile.TemporaryDirectory(prefix="yolo26-cloud-crop-") as temp_dir:
            temp = Path(temp_dir)
            ply_path, image_path = temp / ply_name, temp / image_name
            boxes_path, report_path = temp / "boxes.json", temp / "registration_report.json"
            output_dir = temp / "output"
            ply_path.write_bytes(cloud_bytes)
            image_path.write_bytes(image_bytes)
            mapping_text = json.dumps(mapping, ensure_ascii=False, allow_nan=False)
            report_path.write_text(mapping_text, encoding="utf-8")
            boxes = {"image_path": str(image_path.resolve()), "width": width, "height": height, "detections": detections}
            boxes_path.write_text(json.dumps({"images": [boxes]}, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            with Image.open(io.BytesIO(image_bytes)) as image:
                if image.size != (width, height):
                    raise ValueError("图片实际尺寸与检测结果尺寸不一致")
                image.verify()
            crop_report = crop_cloud(ply_path, boxes_path, image_path, output_dir,
                                     padding=float(payload.get("padding_pixels", 0)),
                                     registration_report=report_path,
                                     surface_only=bool(payload.get("surface_only", False)),
                                     surface_tolerance=float(payload.get("surface_tolerance_m", 0.001)))
            outputs = []
            for crop in crop_report["crops"]:
                output_path = output_dir / crop["ply"]
                outputs.append({**crop, "ply_base64": base64.b64encode(output_path.read_bytes()).decode("ascii")})
            self.send_json(200, {"ok": True, "mapping_mode": crop_report["mapping_mode"],
                                 "total_points": crop_report["total_points"],
                                 "projected_in_image": crop_report["projected_in_image"],
                                 "padding_pixels": crop_report["padding_pixels"],
                                 "surface_only": crop_report["surface_only"],
                                 "surface_tolerance_m": crop_report["surface_tolerance_m"], "crops": outputs})

    def register_crops(self, payload):
        """Match crop PLYs to same-named templates using the installed HALCON script."""
        scripts_dir = Path(__file__).resolve().parent.parent / "点云脚本"
        register_script = scripts_dir / "register_clouds_halcon.py"
        worker = scripts_dir / "halcon_surface_worker.ps1"
        if not register_script.is_file() or not worker.is_file():
            raise ValueError("未找到 HALCON 配准脚本或 PowerShell worker")
        crops, templates = payload.get("crops"), payload.get("templates")
        if not isinstance(crops, list) or not crops:
            raise ValueError("没有裁剪点云；请先完成 2D 框裁剪")
        if not isinstance(templates, list) or not templates:
            raise ValueError("没有加载模板；请在模板目录中选择类别对应的 PLY 和 geo_center.json")
        crop_categories = {}
        for crop in crops:
            filename = Path(str(crop.get("ply", ""))).name
            match = re.fullmatch(r"\d+_(.+)\.ply", filename, flags=re.IGNORECASE)
            if not match:
                raise ValueError("裁剪 PLY 文件名必须是 序号_类别.ply：" + filename)
            if re.fullmatch(r"[\w.-]+", match.group(1)) is None or match.group(1) in {".", ".."}:
                raise ValueError("类别名称只能包含字母、数字、下划线、横线和点")
            crop_categories.setdefault(match.group(1), []).append(crop)
        template_map = {}
        template_source_categories = {}
        for template in templates:
            category = str(template.get("category", ""))
            if not category or category in template_map:
                raise ValueError("模板类别为空或重复：" + category)
            if re.fullmatch(r"[\w.-]+", category) is None or category in {".", ".."}:
                raise ValueError("模板类别名称无效：" + category)
            ply_data = base64.b64decode(template.get("ply_base64", ""), validate=True)
            geo_value = template.get("geo_center")
            if not ply_data or not isinstance(geo_value, list):
                raise ValueError("模板 PLY 或 geo_center.json 内容缺失：" + category)
            if not all(Path(str(name)).name == str(name) for name in (template.get("ply_name", ""),)):
                raise ValueError("模板文件名无效")
            template_map[category] = (ply_data, geo_value)
            template_source_categories[category] = str(template.get("source_category", category))
        template_mode = payload.get("template_mode", "category")
        if template_mode not in {"category", "shared"}:
            raise ValueError("模板使用方式无效；应为 category 或 shared")
        template_sources = {category: template_source_categories.get(category, category) for category in crop_categories}
        if template_mode == "shared":
            shared_category = str(payload.get("shared_template_category", ""))
            if shared_category not in template_map:
                raise ValueError("指定的共用模板未加载：" + shared_category)
            source_category = template_source_categories.get(shared_category, shared_category)
            template_sources = {category: source_category for category in crop_categories}
            template_map = {category: template_map[shared_category] for category in crop_categories}
        missing = sorted(set(crop_categories) - set(template_map))
        if missing:
            raise ValueError("缺少类别模板及 geo_center.json：" + ", ".join(missing))

        halcon_path = halcon_root()
        if not halcon_path or not (halcon_path / "bin" / "dotnet35" / "halcondotnet.dll").is_file():
            raise ValueError("未找到 HALCON .NET 接口；请安装兼容 HALCON 25.11 的运行库并配置有效授权，在 portable_config.json 设置 halcon_root 或设置 HALCONROOT")
        with tempfile.TemporaryDirectory(prefix="yolo26-halcon-register-") as temp_name:
            temp = Path(temp_name)
            input_dir, templates_dir, output_dir = temp / "input", temp / "templates", temp / "output"
            input_dir.mkdir()
            (input_dir / "mapping.json").write_text(json.dumps({"coordinate_frame": str(payload.get("coordinate_frame", "input_cloud_coordinates"))}), encoding="utf-8")
            (input_dir / "crop_report.json").write_text(json.dumps({"mapping": str(input_dir / "mapping.json")}), encoding="utf-8")
            for category, category_crops in crop_categories.items():
                template_dir = templates_dir / category
                template_dir.mkdir(parents=True)
                ply_data, geo_value = template_map[category]
                (template_dir / (category + ".ply")).write_bytes(ply_data)
                (template_dir / "geo_center.json").write_text(json.dumps(geo_value, allow_nan=False), encoding="utf-8")
                for crop in category_crops:
                    crop_data = base64.b64decode(crop.get("ply_base64", ""), validate=True)
                    if not crop_data or len(crop_data) > 128 * 1024 * 1024:
                        raise ValueError("裁剪 PLY 为空或超出 128 MB：" + crop["ply"])
                    (input_dir / Path(crop["ply"]).name).write_bytes(crop_data)
            command = [sys.executable, str(register_script), "--input", str(input_dir),
                       "--templates", str(templates_dir), "--output", str(output_dir),
                       "--halcon-root", str(halcon_path)]
            try:
                process = subprocess.run(command, cwd=str(scripts_dir), stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                         errors="replace", timeout=600)
            except subprocess.TimeoutExpired as exc:
                tail = (exc.stdout or "")[-4000:] if isinstance(exc.stdout, str) else ""
                raise ValueError("HALCON 配准超过 10 分钟超时。\n" + tail) from exc
            if process.returncode != 0:
                if not (output_dir / "poses.json").is_file():
                    raise ValueError("HALCON 配准失败：\n" + process.stdout[-12000:])
            poses_path = output_dir / "poses.json"
            if not poses_path.is_file():
                raise ValueError("HALCON 配准未生成 poses.json。\n" + process.stdout[-4000:])
            poses = json.loads(poses_path.read_text(encoding="utf-8-sig"))
            poses["template_strategy"] = template_mode
            for item in poses.get("items", []):
                item["template_category_used"] = template_sources.get(item.get("category"), item.get("category"))
            poses_path.write_text(json.dumps(poses, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
            viewer_data = {"halcon": poses.get("halcon_version"), "frame": poses.get("scene_coordinate_frame"),
                           "parts": [], "center": [0, 0, 0], "extent": [1, 1, 1], "axis_length": .025}
            if any(item.get("candidates") for item in poses.get("items", [])):
                if str(scripts_dir) not in sys.path:
                    sys.path.insert(0, str(scripts_dir))
                from build_registration_viewer import build
                viewer_path, _, _ = build(output_dir, output_dir / "3d_viewer.html", 30000)
                data_match = re.search(r'<script id="viewer-data" type="application/json">(.*?)</script>',
                                       viewer_path.read_text(encoding="utf-8"), flags=re.DOTALL)
                if data_match is None:
                    raise ValueError("配准完成但未能生成 3D 显示数据")
                viewer_data = json.loads(data_match.group(1))
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for path in output_dir.rglob("*"):
                    if path.is_file():
                        archive.write(path, path.relative_to(output_dir).as_posix())
            self.send_json(200, {"ok": True, "halcon_version": poses.get("halcon_version"),
                                 "coordinate_frame": poses.get("scene_coordinate_frame"),
                                 "items": poses.get("items", []),
                                 "viewer_data": viewer_data,
                                 "result_zip_name": "halcon_registration_results.zip",
                                 "result_zip_base64": base64.b64encode(buffer.getvalue()).decode("ascii")})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="仅监听本机回环接口")
    parser.add_argument("--port", type=int, default=CONFIG['port'])
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "localhost"}:
        parser.error("为避免向局域网开放推理接口，host 必须是 127.0.0.1 或 localhost")
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print("Local YOLO inference API: http://%s:%d" % (args.host, args.port), flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("Stopping local inference API", flush=True)
    finally:
        server.server_close()
        camera_service.CAMERA.close()
        if MODEL_CACHE_DIR:
            import shutil
            shutil.rmtree(MODEL_CACHE_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
