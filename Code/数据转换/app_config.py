# coding: utf-8
"""Paths shared by the service, workers and portable launcher."""
import json
import hashlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / 'portable_config.json'
DEFAULTS = {'port': 8766, 'python_path': '', 'default_model': 'models/yolo26n.pt',
            'output_dir': 'outputs', 'halcon_root': '', 'open_browser': True}


def load_config():
    config = dict(DEFAULTS)
    if CONFIG_FILE.is_file():
        value = json.loads(CONFIG_FILE.read_text(encoding='utf-8-sig'))
        if not isinstance(value, dict):
            raise ValueError('portable_config.json must contain a JSON object')
        config.update(value)
    port = config['port']
    if not isinstance(port, int) or isinstance(port, bool) or not 1024 <= port <= 65535:
        raise ValueError('port must be an integer between 1024 and 65535')
    return config


CONFIG = load_config()


def service_revision():
    """Identify backend code loaded at startup, independently of frontend files."""
    digest = hashlib.sha256()
    for name in ('app_config.py', 'inference_service.py', 'camera_service.py', 'training_service.py', 'training_worker.py', 'stitch_service.py', 'stitch_worker.py',
                 '../点云脚本/stitch_rail_rgbd_mechvision.py', '../点云脚本/rigid_rgbd_registration.py'):
        path = ROOT / '数据转换' / name
        digest.update(name.encode('utf-8'))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def resolve_path(value):
    path = Path(os.path.expandvars(str(value))).expanduser()
    return (ROOT / path).resolve() if not path.is_absolute() else path.resolve()


def default_model():
    configured = resolve_path(CONFIG['default_model'])
    # Keep existing development workspaces usable before building a release.
    legacy = ROOT / 'yolo26n.pt'
    return legacy if CONFIG['default_model'] == DEFAULTS['default_model'] and not configured.is_file() and legacy.is_file() else configured


def output_dir():
    return resolve_path(CONFIG['output_dir'])


def training_jobs():
    # Old tasks remain accessible in the development workspace.
    legacy = ROOT / '训练结果' / 'viewer_jobs'
    return legacy if not (ROOT / 'release_manifest.json').exists() and legacy.is_dir() else output_dir() / 'training' / 'viewer_jobs'


def halcon_root():
    specified = CONFIG.get('halcon_root') or os.environ.get('HALCONROOT')
    if specified:
        return resolve_path(specified)
    base = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'MVTec'
    candidates = sorted(base.glob('HALCON*'), reverse=True) if base.is_dir() else []
    return next((p for p in candidates if (p / 'bin/dotnet35/halcondotnet.dll').is_file()), None)


def initialize_environment():
    for path in (ROOT / 'vendor', ROOT / '.training_dependencies'):
        if path.is_dir() and str(path) not in sys.path:
            sys.path.insert(0, str(path))
    root = halcon_root()
    if root:
        os.environ['HALCONROOT'] = str(root)


def public_settings():
    root = halcon_root()
    return {'default_model': str(default_model()), 'training_jobs': str(training_jobs()),
            'output_dir': str(output_dir()),
            'halcon': {'root': str(root) if root else '',
                       'installed': bool(root and (root / 'bin/dotnet35/halcondotnet.dll').is_file()),
                       'license_note': 'HALCON 授权在实际配准时校验；运行库文件存在不代表授权有效。'}}


initialize_environment()
