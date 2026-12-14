# coding: utf-8
"""Persistent local training jobs, run in independent Python processes."""
import base64
import csv
import io
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from app_config import ROOT, default_model, training_jobs

if (ROOT / '.training_dependencies').is_dir():
    sys.path.insert(0, str(ROOT / '.training_dependencies'))
JOBS = training_jobs()
LOCK = threading.RLock()
PROCESSES = {}
ARTIFACTS = {'best.pt', 'last.pt', 'results.csv', 'results.png', 'confusion_matrix.png',
             'confusion_matrix_normalized.png', 'BoxPR_curve.png', 'BoxF1_curve.png',
             'BoxP_curve.png', 'BoxR_curve.png', 'val_batch0_pred.jpg', 'val_batch0_labels.jpg',
             'train_batch0.jpg', 'args.yaml'}


def pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x00100000, False, pid)
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 0x102
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def atomic_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    os.replace(temporary, path)


def job_directory(job_id):
    if not isinstance(job_id, str) or not re.fullmatch(r'[0-9a-f]{32}', job_id):
        raise ValueError('训练任务 ID 无效')
    directory = JOBS / job_id
    if not (directory / 'job.json').is_file():
        raise ValueError('未找到训练任务')
    return directory


def numeric(payload, name, default, lo, hi, integer=True):
    value = payload.get(name, default)
    try:
        number = float(value)
    except (ValueError, TypeError):
        raise ValueError(name + ' 必须为数字')
    if not math.isfinite(number) or not lo <= number <= hi or integer and not number.is_integer():
        raise ValueError(f'{name} 必须在 {lo}～{hi} 范围内' + ('且为整数' if integer else ''))
    return int(number) if integer else number


def prepare_dataset(payload, directory):
    import yaml
    mode = payload.get('dataset_mode', 'path')
    if mode == 'path':
        path = Path(str(payload.get('data_path', '')).strip().strip('"')).expanduser()
        if not path.is_absolute() or not path.is_file() or path.suffix.lower() not in {'.yaml', '.yml'}:
            raise ValueError('请填写存在的 data.yaml 完整路径')
        config = yaml.safe_load(path.read_text(encoding='utf-8-sig'))
        root = Path(str(config.get('path', '.'))) if isinstance(config, dict) else path.parent
        root = (path.parent / root).resolve() if not root.is_absolute() else root.resolve()
    elif mode == 'upload':
        files = payload.get('files')
        if not isinstance(files, list) or not files:
            raise ValueError('请先在数据集页或训练页选择数据集目录')
        root = directory / 'dataset'
        seen = set()
        total = 0
        for entry in files:
            relative = PurePosixPath(str(entry.get('path', '')))
            name = str(relative)
            if relative.is_absolute() or '..' in relative.parts or '\\' in name or ':' in name or name in {'', '.'} or name.casefold() in seen:
                raise ValueError('数据集含无效或重复路径：' + name)
            seen.add(name.casefold())
            if relative.suffix.lower() not in {'.jpg', '.jpeg', '.png', '.bmp', '.webp', '.tif', '.tiff', '.txt', '.yaml', '.yml'}:
                continue
            content = base64.b64decode(entry.get('data', ''), validate=True)
            total += len(content)
            if total > 500 * 1024**2:
                raise ValueError('目录上传超过 500 MB，请改用 data.yaml 本机路径')
            target = root.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        yaml_name = str(payload.get('yaml_path', 'data.yaml'))
        relative = PurePosixPath(yaml_name)
        if relative.is_absolute() or '..' in relative.parts or ':' in yaml_name or '\\' in yaml_name:
            raise ValueError('data.yaml 路径无效')
        path = root.joinpath(*relative.parts)
        if not path.is_file():
            raise ValueError('所选目录缺少 data.yaml，请上传已划分的 YOLO 数据集')
        config = yaml.safe_load(path.read_text(encoding='utf-8-sig'))
        root = path.parent
    else:
        raise ValueError('数据集输入方式无效')
    if not isinstance(config, dict) or not config.get('names') or not config.get('train') or not config.get('val'):
        raise ValueError('data.yaml 必须包含 names、train、val')
    names = config['names']
    if isinstance(names, dict):
        try:
            names = {int(k): str(v) for k, v in names.items()}
        except (ValueError, TypeError):
            raise ValueError('names 的类别编号必须是整数')
        if sorted(names) != list(range(len(names))):
            raise ValueError('names 的编号必须从 0 连续排列')
    elif not isinstance(names, list):
        raise ValueError('names 必须是类别列表或编号字典')
    result = {'path': str(root), 'names': names}
    for split in ('train', 'val', 'test'):
        if not config.get(split):
            continue
        source = config[split]
        resolved = []
        for value in source if isinstance(source, list) else [source]:
            candidate = Path(str(value))
            if mode == 'upload':
                # Uploaded datasets must stay inside the uploaded tree. Old absolute paths
                # are rebound only to a standard images/train or train/images directory.
                candidate = root / candidate if not candidate.is_absolute() and '..' not in candidate.parts else root / 'images' / split
                if not candidate.exists():
                    candidate = next((p for p in (root / 'images' / split, root / split / 'images') if p.is_dir()), candidate)
                if not candidate.resolve().is_relative_to((directory / 'dataset').resolve()):
                    raise ValueError('数据集划分路径超出上传目录')
                if candidate.suffix.lower() == '.txt':
                    raise ValueError('上传目录模式请将 train/val 指向图片目录；图片清单请使用本机路径模式')
            else:
                candidate = root / candidate if not candidate.is_absolute() else candidate
            if not candidate.exists():
                raise ValueError(f'{split} 路径不存在：{candidate}')
            resolved.append(str(candidate.resolve()))
        result[split] = resolved if isinstance(source, list) else resolved[0]
    # A fresh normalized config also avoids executing YAML download scripts.
    target = directory / 'data.yaml'
    target.write_text(yaml.safe_dump(result, allow_unicode=True, sort_keys=False), encoding='utf-8')
    return target


def start_job(payload, continuation=None):
    with LOCK:
        for process in PROCESSES.values():
            if process.poll() is None:
                raise ValueError('已有训练任务正在运行，请先等待完成或停止')
        for path in JOBS.glob('*/status.json') if JOBS.exists() else []:
            try:
                state = json.loads(path.read_text(encoding='utf-8'))
                if state.get('state') in {'starting', 'running', 'validating'} and pid_alive(state.get('pid')):
                    raise ValueError('服务重启前的训练任务仍在运行，请等待其结束；任务目录：' + str(path.parent))
            except (json.JSONDecodeError, OSError):
                continue
        job_id = uuid.uuid4().hex
        directory = JOBS / job_id
        directory.mkdir(parents=True)
        data = prepare_dataset(payload, directory)
        model = Path(str(payload.get('model') or default_model()).strip().strip('"'))
        weights = payload.get('weights_base64')
        if weights:
            content = base64.b64decode(weights, validate=True)
            if len(content) < 1024:
                raise ValueError('初始权重文件内容无效')
            model = directory / 'initial.pt'
            model.write_bytes(content)
        if not model.is_absolute():
            model = ROOT / model
        if not model.is_file() or model.suffix.lower() not in {'.pt', '.yaml', '.yml'}:
            raise ValueError('初始模型不存在，请选择本机 .pt 权重或模型 YAML 文件；当前默认：' + str(default_model()))
        device = str(payload.get('device', 'auto'))
        if device not in {'auto', 'cpu', '0'}:
            raise ValueError('训练设备请选择 auto、0 或 cpu（单进程训练）')
        config = {'data': str(data), 'model': str(model.resolve()), 'epochs': numeric(payload, 'epochs', 100, 1, 10000),
                  'imgsz': numeric(payload, 'imgsz', 640, 32, 4096), 'batch': numeric(payload, 'batch', 8, 1, 512),
                  'patience': numeric(payload, 'patience', 50, 0, 10000), 'device': device,
                  'lr0': numeric(payload, 'lr0', .01, 1e-8, 1, False), 'seed': numeric(payload, 'seed', 42, 0, 2**31-1)}
        if config['imgsz'] % 32:
            raise ValueError('imgsz 应为 32 的倍数')
        job = {'id': job_id, 'created_at': time.time(), 'config': config}
        if continuation:
            job['continuation'] = continuation
        atomic_json(directory / 'job.json', job)
        atomic_json(directory / 'status.json', {'state': 'starting', 'epoch': 0, 'epochs': config['epochs'], 'graceful_stop': True})
        env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
        if (ROOT / '.training_dependencies').is_dir():
            env['PYTHONPATH'] = str(ROOT / '.training_dependencies') + os.pathsep + env.get('PYTHONPATH', '')
        if (ROOT / 'vendor').is_dir():
            env['PYTHONPATH'] = str(ROOT / 'vendor') + os.pathsep + env.get('PYTHONPATH', '')
        try:
            with (directory / 'training.log').open('w', encoding='utf-8') as log:
                process = subprocess.Popen([sys.executable, '-u', str(Path(__file__).with_name('training_worker.py')), str(directory)],
                                           cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
        except Exception as exc:
            atomic_json(directory / 'status.json', {'state': 'failed', 'error': str(exc)})
            raise
        PROCESSES[job_id] = process
        job['pid'] = process.pid
        atomic_json(directory / 'job.json', job)
        return job_status(job_id)


def continuation_plan(payload):
    """Plan weight-only training in a new directory; never modify completed jobs."""
    job_directory(payload.get('id'))
    parent = job_status(payload.get('id'))['job']
    if parent['state'] not in {'completed', 'failed', 'cancelled'}:
        raise ValueError('原训练任务仍在运行，不能同时继续训练')
    checkpoint = payload.get('checkpoint', 'last.pt')
    if checkpoint not in {'last.pt', 'best.pt'}:
        raise ValueError('继续训练的权重请选择 last.pt 或 best.pt')
    path = available_artifacts(job_directory(parent['id'])).get(checkpoint)
    if path is None:
        raise ValueError('原任务尚未生成 ' + checkpoint + '，无法从该权重继续')
    previous = parent['config']
    completed = parent['completed_epochs']
    extra = numeric(payload, 'additional_epochs', max(1, previous['epochs'] - completed), 1, 10000)
    patience = numeric(payload, 'patience', 0, 0, 10000)
    lr0 = numeric(payload, 'lr0', min(previous.get('lr0', .01), .001), 1e-8, 1, False)
    options = {key: previous[key] for key in ('imgsz', 'batch', 'device', 'seed')}
    options.update(dataset_mode='path', data_path=previous['data'], model=str(path), epochs=extra, patience=patience, lr0=lr0)
    metadata = {'parent_id': parent['id'], 'checkpoint': checkpoint, 'mode': 'weights_only_new_stage',
                'parent_completed_epochs': completed,
                'prior_total_epochs': parent.get('continuation', {}).get('prior_total_epochs', 0) + completed,
                'source_checkpoint': str(path), 'note': '加载已有权重继续一个新训练阶段；重新初始化优化器和学习率调度，原训练目录保留。'}
    return options, metadata


def continue_job(payload):
    with LOCK:
        options, metadata = continuation_plan(payload)
        return start_job(options, continuation=metadata)


def list_jobs():
    result = []
    for path in sorted(JOBS.glob('*/job.json'), key=lambda p: p.stat().st_mtime, reverse=True) if JOBS.exists() else []:
        if not (path.parent / 'status.json').is_file():
            continue
        try:
            job = job_status(path.parent.name)['job']
            result.append({'id': job['id'], 'state': job['state'], 'completed_epochs': job['completed_epochs'],
                           'epochs': job['config']['epochs'], 'early_stopped': job['early_stopped'],
                           'created_at': job.get('created_at')})
        except (ValueError, OSError, KeyError):
            continue
    return {'ok': True, 'jobs': result}


def job_status(job_id=None):
    with LOCK:
        if not job_id:
            jobs = sorted(JOBS.glob('*/job.json'), key=lambda p: p.stat().st_mtime, reverse=True) if JOBS.exists() else []
            if not jobs:
                return {'ok': True, 'job': None}
            job_id = jobs[0].parent.name
        directory = job_directory(job_id)
        job = json.loads((directory / 'job.json').read_text(encoding='utf-8'))
        state = json.loads((directory / 'status.json').read_text(encoding='utf-8'))
        process = PROCESSES.get(job_id)
        if state['state'] in {'starting', 'running', 'validating'} and (process and process.poll() is not None or not process and not pid_alive(state.get('pid', job.get('pid')))):
            state.update(state='failed', error='训练进程已退出，请查看日志')
        if (directory / 'cancelled').exists():
            state['state'] = 'cancelled'
        output = directory / 'output'
        csv_path = output / 'results.csv'
        rows, headers = [], []
        if csv_path.is_file():
            with csv_path.open(encoding='utf-8-sig', errors='replace', newline='') as stream:
                reader = csv.DictReader(stream)
                headers = [h.strip() for h in reader.fieldnames or []]
                for row in reader:
                    if None in row or any(v is None for v in row.values()):
                        continue
                    rows.append({k.strip(): v.strip() for k, v in row.items()})
        log_path = directory / 'training.log'
        log = ''
        if log_path.is_file():
            with log_path.open('rb') as stream:
                stream.seek(max(0, log_path.stat().st_size - 16000))
                log = stream.read().decode('utf-8', errors='replace').replace('\r', '\n')
        log = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', log)
        early = re.search(r'Training stopped early as no improvement observed in last (\d+) epochs\. Best results observed at epoch (\d+)', log)
        early_stopped = state['state'] == 'completed' and early is not None
        finish_reason = ('连续 ' + early.group(1) + ' 轮未提升，触发正常早停；最佳轮次为 ' + early.group(2) + '。') if early_stopped else ''
        files = available_artifacts(directory)
        return {'ok': True, 'job': {**job, **state, 'output': str(output), 'rows': rows, 'headers': headers,
                                    'completed_epochs': len(rows), 'log': log, 'artifacts': list(files),
                                    'early_stopped': early_stopped, 'finish_reason': finish_reason,
                                    'stop_requested': (directory / 'stop_requested').exists() and state['state'] not in {'completed', 'failed', 'cancelled'},
                                    'best_epoch': int(early.group(2)) if early_stopped else None,
                                    'best_available': 'best.pt' in files, 'last_available': 'last.pt' in files}}


def available_artifacts(directory):
    output = directory / 'output'
    result = {}
    for name in ARTIFACTS:
        path = output / 'weights' / name if name.endswith('.pt') else output / name
        if path.is_file():
            result[name] = path
    return result


def cancel_job(job_id):
    with LOCK:
        directory = job_directory(job_id)
        process = PROCESSES.get(job_id)
        if process is None or process.poll() is not None:
            raise ValueError('该任务已结束或不由当前服务进程管理')
        state = json.loads((directory / 'status.json').read_text(encoding='utf-8'))
        if state.get('graceful_stop'):
            (directory / 'stop_requested').write_text('user requested graceful stop', encoding='utf-8')
            return job_status(job_id)
        (directory / 'cancelled').write_text('user requested stop', encoding='utf-8')
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        return job_status(job_id)


def artifact(payload):
    directory = job_directory(payload.get('id'))
    name = payload.get('name')
    if name == 'results.zip':
        if job_status(payload['id'])['job']['state'] not in {'completed', 'failed', 'cancelled'}:
            raise ValueError('请等待训练结束后下载结果包')
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
            for entry, path in available_artifacts(directory).items():
                z.write(path, 'weights/' + entry if entry.endswith('.pt') else entry)
            for entry in ('job.json', 'status.json', 'training.log', 'data.yaml'):
                if (directory / entry).is_file():
                    z.write(directory / entry, entry)
        content = buffer.getvalue()
    else:
        path = available_artifacts(directory).get(name)
        if path is None:
            raise ValueError('所选训练产物不存在')
        content = path.read_bytes()
    return {'ok': True, 'name': name, 'data_base64': base64.b64encode(content).decode('ascii')}
