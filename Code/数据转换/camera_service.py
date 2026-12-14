# coding: utf-8
"""Serialized Mech-Eye acquisition; SDK imports stay optional for other workflows."""
import importlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app_config import output_dir

FILES = {'image.png', 'image.jpg', 'depth.png', 'depth.tiff', 'depth_preview.png', 'cloud_normals.ply'}
EXPORT_NAMES = {'image': ('color', 'rgb_image_', '.jpg'), 'depth': ('depth', 'depth_image_', '.png'),
                'cloud': ('ply', 'point_cloud_', '.ply')}

FOLDER_DIALOG_SCRIPT = r'''
import json
import sys
import tkinter as tk
from tkinter import filedialog

options = json.loads(sys.stdin.read())
root = tk.Tk()
root.withdraw()
root.attributes('-topmost', True)
try:
    directory = filedialog.askdirectory(
        parent=root, title='选择采集数据保存文件夹',
        initialdir=options['initial_directory'], mustexist=True,
    )
    print(json.dumps({'directory': directory or ''}, ensure_ascii=True), flush=True)
finally:
    root.destroy()
'''


def choose_save_directory(initial):
    if os.name != 'nt':
        raise ValueError('文件夹选择窗口仅支持 Windows，请在保存目录中直接输入完整路径')
    directory = save_directory(initial)
    while not directory.is_dir() and directory.parent != directory:
        directory = directory.parent
    try:
        process = subprocess.run(
            [sys.executable, '-X', 'utf8', '-c', FOLDER_DIALOG_SCRIPT],
            input=json.dumps({'initial_directory': str(directory)}, ensure_ascii=False),
            capture_output=True, encoding='utf-8', creationflags=subprocess.CREATE_NO_WINDOW, timeout=300,
        )
        if process.returncode:
            raise ValueError('无法打开文件夹选择窗口，请直接输入保存目录。详情：' + process.stderr.strip())
        selected = json.loads(process.stdout).get('directory', '')
        if selected and not save_directory(selected).is_dir():
            raise ValueError('所选文件夹不存在，请重新选择')
        return {'ok': True, 'cancelled': not bool(selected), 'directory': selected}
    except subprocess.TimeoutExpired as exc:
        raise ValueError('文件夹选择超时，窗口已关闭，请重新点击选择文件夹') from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError('无法打开文件夹选择窗口，请直接输入保存目录。详情：' + str(exc)) from exc


def default_save_directory():
    day = datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d')
    return output_dir() / 'captures' / day


def save_directory(value):
    if value is None or value == '':
        return default_save_directory()
    if not isinstance(value, str) or not value.strip():
        raise ValueError('保存目录必须是有效的绝对路径')
    path = Path(value.strip()).expanduser()
    if not path.is_absolute():
        raise ValueError('保存目录请填写绝对路径，例如 E:\\MechImage\\DN300\\2026-12-03')
    return path.resolve()


def depth_png(depth):
    """16-bit PNG: one integer unit is one mm; invalid pixels are zero."""
    import numpy as np
    valid = np.isfinite(depth) & (depth > 0)
    if np.any(depth[valid] > 65535):
        raise ValueError('深度超过 16 位 PNG 的 65535 mm 范围，原始数据仍保留在 TIFF 中')
    result = np.zeros(depth.shape, dtype=np.uint16)
    result[valid] = np.maximum(1, np.rint(depth[valid])).astype(np.uint16)
    return result


def publish(source, target):
    # Exclusive creation protects existing data even if another process writes here.
    with target.open('xb') as destination, source.open('rb') as data:
        shutil.copyfileobj(data, destination)


def check(status, action):
    if not status.is_ok():
        description = getattr(status, 'error_description', None)
        detail = description() if callable(description) else description or str(status)
        raise ValueError(action + '失败：' + str(detail))


def cloud_preview(data, limit=60000):
    import numpy as np
    array = np.asarray(data)
    if array.dtype.names:
        names = array.dtype.names
        if 'point' in names and 'normal' in names:
            array = np.stack([array[group][axis] for group in ('point', 'normal') for axis in ('x', 'y', 'z')], axis=-1)
        else:
            normals = ('normal_x', 'normal_y', 'normal_z') if 'normal_x' in names else ('nx', 'ny', 'nz') if 'nx' in names else ('normalX', 'normalY', 'normalZ')
            array = np.stack([array[n] for n in ('x', 'y', 'z') + normals], axis=-1)
    if array.ndim < 2 or array.shape[-1] not in (6, 7):
        raise ValueError('SDK 返回的带法向量点云格式无效（应为 XYZ + 三维法向量）')
    # NormalVector also carries curvature in SDK versions exposing seven channels.
    array = array.reshape(-1, array.shape[-1])[:, :6].astype(np.float64, copy=False)
    valid = np.isfinite(array[:, :3]).all(axis=1) & (array[:, 2] > 0)
    array = array[valid]
    total = len(array)
    if not total:
        raise ValueError('点云没有有效三维点，请检查曝光、工作距离和被测物体')
    array = array[np.linspace(0, total - 1, min(total, limit), dtype=int)].copy()
    normals = array[:, 3:]
    lengths = np.linalg.norm(normals, axis=1)
    good = np.isfinite(normals).all(axis=1) & (lengths > 1e-8)
    normals[~good] = 0
    normals[good] /= lengths[good, None]
    return {'points': array[:, :3].tolist(), 'normals': normals.tolist(),
            'total_points': total, 'preview_points': len(array),
            'valid_preview_normals': int(good.sum()), 'unit': 'mm'}


def depth_preview(depth):
    import cv2
    import numpy as np
    valid = np.isfinite(depth) & (depth > 0)
    if not valid.any():
        raise ValueError('深度图没有有效数据，请检查曝光和工作距离')
    lo, hi = float(depth[valid].min()), float(depth[valid].max())
    scaled = np.zeros(depth.shape, dtype=np.uint8)
    scaled[valid] = np.clip((depth[valid] - lo) / max(hi - lo, 1e-6) * 255, 0, 255).astype(np.uint8)
    preview = cv2.applyColorMap(scaled, cv2.COLORMAP_JET)
    preview[~valid] = 0
    return preview, {'min_mm': lo, 'max_mm': hi, 'valid_pixels': int(valid.sum())}


def write_image(path, data):
    # imwrite cannot reliably handle Chinese Windows paths; imencode + tofile can.
    import cv2
    ok, encoded = cv2.imencode(path.suffix, data)
    if not ok:
        raise ValueError('保存图像失败：' + path.name)
    encoded.tofile(str(path))


class CameraService:
    def __init__(self):
        self.lock = threading.Lock()
        self.sdk = None
        self.camera = None
        self.info = None
        self.devices = []
        self.next_indices = {}
        self.folder_dialog_lock = threading.Lock()

    def reserve_export(self, directory):
        highest = -1
        for folder, prefix, suffix in EXPORT_NAMES.values():
            subdir = directory / folder
            subdir.mkdir(parents=True, exist_ok=True)
            pattern = re.compile(re.escape(prefix) + r'(\d+)' + re.escape(suffix), re.IGNORECASE)
            for path in subdir.iterdir():
                match = pattern.fullmatch(path.name)
                if match:
                    highest = max(highest, int(match[1]))
        key = str(directory).casefold()
        index = max(highest + 1, self.next_indices.get(key, 0))
        self.next_indices[key] = index + 1
        return index, {kind: directory / folder / (prefix + f'{index:05d}' + suffix)
                       for kind, (folder, prefix, suffix) in EXPORT_NAMES.items()}

    def load_sdk(self):
        if self.sdk is None:
            try:
                self.sdk = importlib.import_module('mecheye.area_scan_3d_camera')
            except (ImportError, OSError) as exc:
                raise ValueError('当前 Python 环境无法加载 Mech-Eye SDK。请安装 Mech-Eye SDK 和 MechEyeAPI，然后重启本机服务。详情：' + str(exc)) from exc
        return self.sdk

    def state(self):
        connected = self.camera is not None
        if connected:
            connected = self.camera.get_camera_status(self.sdk.CameraStatus()).is_ok()
            if not connected:
                self.camera.disconnect()
                self.camera = None
                self.info = None
        return {'connected': connected, 'camera': self.info if connected else None,
                'default_save_directory': str(default_save_directory()), 'capture_layout_version': 2}

    @staticmethod
    def describe(info):
        return {key: str(getattr(info, key, '')) for key in ('model', 'serial_number', 'ip_address')}

    def dispatch(self, action, payload):
        if action == 'choose-directory':
            if not self.folder_dialog_lock.acquire(blocking=False):
                raise ValueError('文件夹选择窗口已打开，请先完成选择或取消')
            try:
                return choose_save_directory(payload.get('initial_directory'))
            finally:
                self.folder_dialog_lock.release()
        # Reject overlapping captures instead of queuing stale hardware requests.
        if not self.lock.acquire(blocking=False):
            raise ValueError('相机正在处理其他请求，请稍后重试')
        try:
            if action == 'status':
                return {'ok': True, **self.state()}
            if action == 'discover':
                sdk = self.load_sdk()
                self.devices = list(sdk.Camera.discover_cameras())
                return {'ok': True, **self.state(), 'devices': [self.describe(d) for d in self.devices]}
            if action == 'disconnect':
                if self.camera is not None:
                    self.camera.disconnect()
                    self.camera = None
                    self.info = None
                return {'ok': True, **self.state()}
            if action == 'connect':
                if self.state()['connected']:
                    raise ValueError('请先断开当前相机，再连接其他相机')
                address = str(payload.get('ip', '')).strip()
                try:
                    ipaddress.IPv4Address(address)
                except ipaddress.AddressValueError as exc:
                    raise ValueError('请输入或选择有效的相机 IPv4 地址') from exc
                camera = self.load_sdk().Camera()
                try:
                    check(camera.connect(address), '连接相机')
                except Exception:
                    camera.disconnect()
                    raise
                self.camera = camera
                self.info = next((self.describe(d) for d in self.devices if str(d.ip_address) == address),
                                 {'ip_address': address, 'model': '', 'serial_number': ''})
                return {'ok': True, **self.state()}
            if action == 'capture':
                return self.capture(payload)
            raise ValueError('未知相机操作')
        finally:
            self.lock.release()

    def capture(self, payload):
        kind = payload.get('kind')
        if kind not in {'all', 'image', 'depth', 'cloud'}:
            raise ValueError('采集类型必须为 all、image、depth 或 cloud')
        if not self.state()['connected']:
            raise ValueError('相机未连接，请先连接相机')
        sdk = self.load_sdk()
        directory = save_directory(payload.get('save_directory'))
        index, export_paths = self.reserve_export(directory)
        capture_id = uuid.uuid4().hex
        cache = output_dir() / 'captures' / '.cache' / capture_id
        cache.mkdir(parents=True, exist_ok=False)
        result = {'ok': True, 'id': capture_id, 'time': datetime.now().astimezone().isoformat(),
                  'camera': dict(self.info), 'directory': str(directory), 'index': index,
                  'products': {}, 'errors': []}

        def artifact(name):
            return '/api/camera/files/' + capture_id + '/' + name

        if kind in {'all', 'image'}:
            try:
                frame = sdk.Frame2D()
                check(self.camera.capture_2d(frame), '采集 2D 图')
                image = (frame.get_gray_scale_image() if frame.color_type() == sdk.ColorTypeOf2DCamera_Monochrome else frame.get_color_image()).data()
                write_image(cache / 'image.jpg', image)
                publish(cache / 'image.jpg', export_paths['image'])
                result['products']['image'] = {'url': artifact('image.jpg'), 'width': image.shape[1], 'height': image.shape[0],
                                               'filename': export_paths['image'].name, 'path': str(export_paths['image'])}
            except Exception as exc:
                result['errors'].append('2D 图：' + str(exc))
        if kind in {'all', 'depth', 'cloud'}:
            frame = sdk.Frame3D()
            try:
                # The SDK computes normals locally from capture_3d, as in its sample;
                # this also supports cameras without on-device normal calculation.
                check(self.camera.capture_3d(frame), '采集 3D 数据')
            except Exception as exc:
                result['errors'].append('3D 数据：' + str(exc))
                frame = None
            if frame is not None and kind in {'all', 'depth'}:
                try:
                    import numpy as np
                    depth = np.asarray(frame.get_depth_map().data(), dtype=np.float32)
                    write_image(cache / 'depth.tiff', depth)
                    write_image(cache / 'depth.png', depth_png(depth))
                    publish(cache / 'depth.png', export_paths['depth'])
                    preview, stats = depth_preview(depth)
                    write_image(cache / 'depth_preview.png', preview)
                    result['products']['depth'] = {'url': artifact('depth_preview.png'), 'raw_url': artifact('depth.png'),
                                                   'float_url': artifact('depth.tiff'), 'width': depth.shape[1], 'height': depth.shape[0],
                                                   'filename': export_paths['depth'].name, 'path': str(export_paths['depth']),
                                                   'encoding': 'uint16_mm', **stats}
                except Exception as exc:
                    result['errors'].append('深度图：' + str(exc))
            if frame is not None and kind in {'all', 'cloud'}:
                try:
                    preview = cloud_preview(frame.get_untextured_point_cloud_with_normals().data())
                    check(frame.save_untextured_point_cloud_with_normals(sdk.FileFormat_PLY, str(cache / 'cloud_normals.ply')), '保存带法向量点云')
                    publish(cache / 'cloud_normals.ply', export_paths['cloud'])
                    result['products']['cloud'] = {'url': artifact('cloud_normals.ply'), 'filename': export_paths['cloud'].name,
                                                   'path': str(export_paths['cloud']), **preview}
                except Exception as exc:
                    result['errors'].append('带法向量点云：' + str(exc))
        result.update(self.state())
        result['ok'] = not result['errors']
        return result

    def close(self):
        with self.lock:
            if self.camera is not None:
                self.camera.disconnect()
                self.camera = None
                self.info = None


CAMERA = CameraService()


def artifact_path(capture_id, name):
    if not isinstance(capture_id, str) or len(capture_id) != 32 or any(c not in '0123456789abcdef' for c in capture_id) or name not in FILES:
        raise ValueError('无效的采集文件路径')
    path = output_dir() / 'captures' / '.cache' / capture_id / name
    return path if path.is_file() else output_dir() / 'captures' / capture_id / name
