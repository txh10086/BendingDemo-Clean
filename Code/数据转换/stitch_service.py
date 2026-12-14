# coding: utf-8
"""Local RGB-D stitching jobs and strictly scoped result artifacts."""
import importlib.util
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path

from app_config import ROOT, output_dir
from camera_service import save_directory

ARTIFACTS = {'estimated_poses.csv', 'fused_cloud.ply', 'fused_preview.png', 'mech_stitch.log', 'registration_report.json'}
LOCK = threading.Lock()
PROCESSES = {}
PREVIEW_LIMIT = 1000000
PREVIEW_LOCK = threading.Lock()


def jobs_root():
    return output_dir() / 'stitch_jobs'


def job_path(job_id):
    if not isinstance(job_id, str) or not re.fullmatch('[a-f0-9]{32}', job_id):
        raise ValueError('无效的拼接任务编号')
    return jobs_root() / job_id


def read_job(job_id):
    path = job_path(job_id) / 'job.json'
    if not path.is_file():
        raise ValueError('拼接任务不存在')
    return json.loads(path.read_text(encoding='utf-8'))


def write_job(directory, job):
    temporary = directory / 'job.json.tmp'
    temporary.write_text(json.dumps(job, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    temporary.replace(directory / 'job.json')


def load_engine():
    path = ROOT / '点云脚本' / 'stitch_rail_rgbd_mechvision.py'
    spec = importlib.util.spec_from_file_location('_viewer_stitch', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def inspect_input(payload):
    value = payload.get('input_directory', '')
    if not value:
        raise ValueError('请先选择包含 color 和 depth 的采集目录')
    directory = save_directory(value)
    if not directory.is_dir():
        raise ValueError('输入目录不存在')
    pairs = [(directory / 'color', directory / 'depth')]
    for color in sorted(directory.glob('*-color')):
        pairs.append((color, directory / (color.name[:-6] + '-depth')))
    complete = [(c, d) for c, d in pairs if c.is_dir() and d.is_dir()]
    if not complete:
        raise ValueError('目录中需要成对的 color/depth 或 相机序列号-color/相机序列号-depth 文件夹')
    if len(complete) > 1:
        raise ValueError('目录包含多组相机数据，请每次只提供一组 color/depth')
    color, depth = complete[0]
    files = list(color.glob('rgb_image_*.jpg'))
    if any(not re.fullmatch(r'\d+(?:_\d+)*', p.stem[10:]) for p in files):
        raise ValueError('RGB 文件编号需要为数字或下划线分隔的时间戳')
    files.sort(key=lambda p: int(p.stem[10:].replace('_', '')))
    missing = [p.stem[10:] for p in files if not (depth / ('depth_image_' + p.stem[10:] + '.png')).is_file()]
    candidates = sorted(directory.glob('intri_param.json')) + sorted(directory.glob('*/intri_param.json'))
    configured = str(payload.get('intrinsics_file', '')).strip()
    intrinsics = save_directory(configured) if configured else candidates[0] if len(candidates) == 1 else None
    return {'input_directory': str(directory), 'color_subdir': color.name, 'depth_subdir': depth.name,
            'frame_count': len(files), 'missing_depth': missing, 'intrinsics_file': str(intrinsics) if intrinsics else '',
            'intrinsics_candidates': [str(p) for p in candidates]}


def validated_config(payload):
    info = inspect_input(payload)
    if info['frame_count'] < 2:
        raise ValueError('至少需要两组成对的 RGB-D 图像')
    if info['missing_depth']:
        raise ValueError('缺少同编号深度图：' + ', '.join(info['missing_depth'][:10]))
    if not info['intrinsics_file'] or not Path(info['intrinsics_file']).is_file():
        raise ValueError('请选择有效的 intri_param.json 相机内参文件')
    limits = {'min_depth_m': (.001, 100, .45), 'max_depth_m': (.001, 100, 1.5),
              'voxel_mm': (.05, 20, .3), 'preview_resolution_mm': (.05, 20, .25),
              'normal_radius_mm': (.1, 100, 3), 'depth_scale': (.000001, 1, .001)}
    for key, (minimum, maximum, default) in limits.items():
        try:
            value = float(payload.get(key, default))
        except (TypeError, ValueError) as exc:
            raise ValueError('拼接参数无效：' + key) from exc
        if not math.isfinite(value) or not minimum <= value <= maximum:
            raise ValueError('拼接参数超出范围：' + key)
        info[key] = value
    if info['min_depth_m'] >= info['max_depth_m']:
        raise ValueError('最大深度必须大于最小深度')
    mode = payload.get('cleanup_mode', 'standard')
    if mode not in {'standard', 'enhanced'}:
        raise ValueError('清理模式必须为 standard 或 enhanced')
    info['cleanup_mode'] = mode
    return info


def configure_engine(engine, config, directory):
    engine.DATA_DIR = config['input_directory']
    engine.COLOR_SUBDIR = config['color_subdir']
    engine.DEPTH_SUBDIR = config['depth_subdir']
    engine.INTRINSICS_FILE = config['intrinsics_file']
    engine.OUTPUT_DIR = str(directory)
    engine.MIN_DEPTH_M = config['min_depth_m']
    engine.MAX_DEPTH_M = config['max_depth_m']
    engine.DEPTH_SCALE = config['depth_scale']
    engine.VOXEL_MM = config['voxel_mm']
    engine.PREVIEW_RESOLUTION_MM = config['preview_resolution_mm']
    engine.NORMAL_RADIUS_MM = config['normal_radius_mm']
    # The supplied script contains ROI bounds for a specific older acquisition.
    engine.ROI_MIN_MM = engine.ROI_MAX_MM = None
    # Remove the accidental dependency on fixed dataset cropping. Standard mode
    # preserves the old integration's thresholds; enhanced mode is explicit.
    if config.get('cleanup_mode') == 'enhanced':
        engine.COMPONENT_ATTACH_WITHOUT_ROI = True
        engine.COMPONENT_MIN_POINTS = 2000
        engine.COMPONENT_ANCHOR_POINTS = 20000
        engine.COMPONENT_ATTACH_MM = 3.0
        engine.OUTLIER_MIN_NEIGHBORS = 16
        engine.STATISTICAL_NEIGHBORS = 24
        engine.STATISTICAL_STD_RATIO = 2.0
        engine.DEPTH_EDGE_JUMP_MM = 5.0
        engine.DEPTH_SUPPORT_MM = 2.0
        engine.DEPTH_MIN_SUPPORT = 3
    engine._validate_parameters()
    engine._load_intrinsics()


def start(payload):
    with LOCK:
        if any(process.poll() is None for process in PROCESSES.values()):
            raise ValueError('已有拼接任务正在运行，请等待完成后再开始')
        config = validated_config(payload)
        engine = load_engine()
        directory_value = str(payload.get('output_directory', '')).strip()
        directory = save_directory(directory_value) if directory_value else output_dir() / 'stitching' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        if directory == Path(config['input_directory']):
            raise ValueError('输出目录请与输入采集目录分开')
        configure_engine(engine, config, directory)
        directory.mkdir(parents=True, exist_ok=True)
        if any((directory / name).exists() for name in ARTIFACTS) or (directory / '.mech_stitch.lock').exists():
            raise ValueError('输出目录已有拼接结果，请选择新文件夹，以免覆盖')
        job_id = uuid.uuid4().hex
        work = job_path(job_id)
        work.mkdir(parents=True)
        job = {'id': job_id, 'state': 'queued', 'config': config, 'output_directory': str(directory),
               'created_at': datetime.now().astimezone().isoformat(), 'error': ''}
        write_job(work, job)
        try:
            with (work / 'worker.log').open('w', encoding='utf-8') as stream:
                process = subprocess.Popen([sys.executable, '-u', str(ROOT / '数据转换' / 'stitch_worker.py'), job_id],
                                           cwd=str(ROOT), env=dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1'),
                                           stdout=stream, stderr=subprocess.STDOUT,
                                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            PROCESSES[job_id] = process
        except Exception as exc:
            job.update(state='failed', error=str(exc))
            write_job(work, job)
            raise
        return {'ok': True, 'job': job}


def status(payload):
    job_id = payload.get('id')
    job = read_job(job_id)
    process = PROCESSES.get(job_id)
    if process is not None and process.poll() is not None and job['state'] in {'queued', 'running'}:
        job.update(state='failed', error='拼接进程异常退出，请查看日志')
        write_job(job_path(job_id), job)
    directory = Path(job['output_directory'])
    log = directory / 'mech_stitch.log'
    job['log'] = log.read_text(encoding='utf-8', errors='replace')[-18000:] if log.is_file() else ''
    if job['state'] == 'failed':
        worker_log = job_path(job_id) / 'worker.log'
        if worker_log.is_file():
            job['log'] += '\n' + worker_log.read_text(encoding='utf-8', errors='replace')[-6000:]
    job['artifacts'] = sorted(name for name in ARTIFACTS if (directory / name).is_file())
    report_path = directory / 'registration_report.json'
    if job['state'] == 'completed' and report_path.is_file():
        report = json.loads(report_path.read_text(encoding='utf-8'))
        cleanup = report.get('cleanup', {})
        errors = [pair['overlap_rmse_m'] * 1000 for pair in report.get('accepted_pairs', []) if pair.get('overlap_rmse_m') is not None]
        job['quality'] = {'removed_points': cleanup.get('input_points', job.get('point_count', 0)) - job.get('point_count', 0),
                          'detached_fragment_points': cleanup.get('components', {}).get('detached_fragment_points', 0),
                          'kept_components': cleanup.get('components', {}).get('kept_components'),
                          'overlap_rmse_mm_min': min(errors) if errors else None,
                          'overlap_rmse_mm_max': max(errors) if errors else None,
                          'cleanup_mode': job['config'].get('cleanup_mode', 'standard')}
    return {'ok': True, 'job': job}


def artifact_path(job_id, name):
    if name not in ARTIFACTS:
        raise ValueError('无效的拼接结果文件')
    job = read_job(job_id)
    path = Path(job['output_directory']) / name
    if not path.is_file():
        raise ValueError('拼接结果文件尚未生成')
    return path


def preview_cloud(job, limit=500000):
    import numpy as np
    # Older jobs contain only 60k preview points. Rebuild from the saved PLY,
    # keeping the original geometry and normals untouched.
    path = job_path(job['id']) / 'preview_dense.npy'
    with PREVIEW_LOCK:
        if not path.is_file():
            legacy = job_path(job['id']) / 'preview.npy'
            cloud = np.load(legacy, allow_pickle=False)
            if len(cloud) < min(job['point_count'], PREVIEW_LIMIT):
                script_dir = str(ROOT / '点云脚本')
                if script_dir not in sys.path:
                    sys.path.insert(0, script_dir)
                from crop_cloud_by_boxes import read_ply
                vertices, _ = read_ply(Path(job['output_directory']) / 'fused_cloud.ply')
                indices = np.linspace(0, len(vertices) - 1, min(len(vertices), PREVIEW_LIMIT), dtype=int)
                cloud = np.column_stack([vertices[key][indices] for key in ('x', 'y', 'z', 'nx', 'ny', 'nz')])
            np.save(path, cloud[:, :6], allow_pickle=False)
        cloud = np.load(path, allow_pickle=False)
    if len(cloud) > limit:
        cloud = cloud[np.linspace(0, len(cloud) - 1, limit, dtype=int)]
    return {'points': cloud[:, :3].tolist(), 'normals': cloud[:, 3:6].tolist(),
            'total_points': job['point_count'], 'preview_points': len(cloud), 'unit': 'm'}


def dispatch(action, payload):
    if action == 'intrinsics':
        content = payload.get('content', '')
        if not isinstance(content, str) or len(content) > 128000:
            raise ValueError('内参 JSON 为空或过大')
        try:
            data = json.loads(content)
            if not isinstance(data, dict) or not all(key in data for key in ('intrinsic_2d_camera', 'intrinsic_3d_camera')):
                raise ValueError('需要包含 intrinsic_2d_camera 和 intrinsic_3d_camera 的相机内参 JSON')
        except json.JSONDecodeError as exc:
            raise ValueError('内参 JSON 无效') from exc
        directory = output_dir() / 'stitch_inputs'
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (hashlib.sha256(content.encode('utf-8')).hexdigest() + '.json')
        path.write_text(content, encoding='utf-8')
        return {'ok': True, 'intrinsics_file': str(path)}
    if action == 'inspect':
        return {'ok': True, **inspect_input(payload)}
    if action == 'start':
        return start(payload)
    if action == 'status':
        return status(payload)
    if action == 'preview':
        job = read_job(payload.get('id'))
        if job['state'] != 'completed':
            raise ValueError('请等待拼接完成后查看点云')
        limit = payload.get('limit', 500000)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= PREVIEW_LIMIT:
            raise ValueError('预览点数必须为 1 至 1000000 的整数')
        return {'ok': True, 'cloud': preview_cloud(job, limit)}
    raise ValueError('未知拼接操作')
