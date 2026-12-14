# coding: utf-8
"""Portable Windows launcher; the bootstrap selects Python and relocates Conda."""
import argparse
import importlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / '数据转换'))
from app_config import CONFIG, default_model, output_dir, public_settings, service_revision


def diagnostics():
    packages = {}
    for name in ('numpy', 'scipy', 'PIL', 'yaml', 'matplotlib', 'cv2', 'tqdm', 'torch', 'torchvision', 'ultralytics'):
        try:
            module = importlib.import_module(name)
            packages[name] = {'ok': True, 'version': str(getattr(module, '__version__', 'unknown'))}
        except Exception as exc:
            packages[name] = {'ok': False, 'error': str(exc)}
    cuda = False
    if packages['torch']['ok']:
        import torch
        cuda = torch.cuda.is_available()
    return {'python': sys.version, 'python_executable': sys.executable, 'platform': platform.platform(),
            'app_root': str(ROOT), 'packages': packages, 'cuda': cuda,
            'powershell': bool(shutil.which('powershell.exe')),
            'default_model_exists': default_model().is_file(), 'settings': public_settings()}


def read_health(base):
    # Loopback traffic must not be sent through a system HTTP proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(base + '/api/health', timeout=3) as response:
        return json.load(response)


def service_is_current(info):
    return (info.get('application') == 'pointcloud-vision' and info.get('app_root') == str(ROOT)
            and info.get('service_revision') == service_revision())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--diagnose-only', action='store_true')
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    logs = output_dir() / 'logs'
    logs.mkdir(parents=True, exist_ok=True)
    report = diagnostics()
    (logs / 'diagnostics.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    for name, item in report['packages'].items():
        print(name + ': ' + (item.get('version', '') if item['ok'] else 'FAILED ' + item['error']), flush=True)
    print('CUDA: ' + str(report['cuda']) + '; HALCON files found: ' + str(report['settings']['halcon']['installed']), flush=True)
    print('HALCON needs a valid license on this computer; it is checked when matching.', flush=True)
    if not report['default_model_exists']:
        print('Default model not found. Select a local .pt file in the interface.', flush=True)
    if any(not item['ok'] for item in report['packages'].values()):
        print('Required Python dependencies failed. See ' + str(logs / 'diagnostics.json'), flush=True)
        return 1
    if args.diagnose_only:
        return 0
    base = 'http://127.0.0.1:' + str(CONFIG['port'])
    try:
        existing = read_health(base)
    except Exception:
        existing = None
    if existing:
        if existing.get('application') != 'pointcloud-vision' or existing.get('app_root') != str(ROOT):
            print('Port is occupied by a different or older service. Stop it or change port in portable_config.json.', flush=True)
            return 1
        if not service_is_current(existing):
            print('An older service is still running at ' + base + '. It cannot use the updated camera/folder selection code.', flush=True)
            print('Close the terminal running inference_service.py, or stop its Python process, then run the launcher again.', flush=True)
            print('旧版服务仍在运行：请先关闭原 Python 服务，再重新启动；仅刷新网页不会更新服务。', flush=True)
            return 1
    else:
        with socket.socket() as probe:
            try:
                probe.bind(('127.0.0.1', CONFIG['port']))
            except OSError:
                print('Port is occupied. Stop the other service or change port in portable_config.json.', flush=True)
                return 1
        env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1', PYTHONNOUSERSITE='1')
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        with (logs / 'service.log').open('a', encoding='utf-8') as log:
            child = subprocess.Popen([sys.executable, '-u', str(ROOT / '数据转换' / 'inference_service.py'),
                                      '--port', str(CONFIG['port'])], cwd=str(ROOT), env=env,
                                     stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if child.poll() is not None:
                print('Service exited. See ' + str(logs / 'service.log'), flush=True)
                return 1
            try:
                health = read_health(base)
                if service_is_current(health):
                    break
            except Exception:
                pass
            time.sleep(.5)
        else:
            print('Service is still starting. See ' + str(logs / 'service.log') + ' and open ' + base, flush=True)
            return 1
    url = base + '/ui/registration_viewer.html'
    print('Ready: ' + url, flush=True)
    if CONFIG.get('open_browser', True) and not args.no_browser:
        webbrowser.open(url)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        print('Startup failed: ' + str(exc), flush=True)
        raise SystemExit(1)
