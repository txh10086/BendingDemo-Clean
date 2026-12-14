# coding: utf-8
"""Build a fresh Windows distribution without copying datasets or training history."""
import argparse
import hashlib
import importlib.metadata
import json
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / '数据转换'))
from app_config import default_model


def copy_file(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def validate_runtime(path):
    with zipfile.ZipFile(path) as archive:
        names = {name.replace('\\', '/').lower() for name in archive.namelist()}
    if not {'python.exe', 'scripts/conda-unpack-script.py'} <= names:
        raise ValueError('runtime.zip must be a Windows conda-pack environment with conda-unpack')
    if names & {'etc/aau_token', '.condarc'}:
        raise ValueError('Runtime contains machine-specific Conda credentials/config; repack with the documented exclusions')


def finalize(target, trained_weights=False, create_zip=True):
    """Refresh checksums and the outer archive after staging all release files."""
    manifest = {'application': 'pointcloud-vision', 'created': datetime.now().astimezone().isoformat(),
                'python': sys.version, 'runtime_included': (target / 'runtime.zip').is_file(),
                'halcon_included': False, 'halcon_license_required': True,
                'trained_weights_included': trained_weights, 'files': {}}
    for path in sorted(target.rglob('*')):
        if path.is_file() and path.name != 'release_manifest.json':
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                for chunk in iter(lambda: stream.read(4 * 1024**2), b''):
                    digest.update(chunk)
            manifest['files'][path.relative_to(target).as_posix()] = digest.hexdigest()
    (target / 'release_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Distribution: ' + str(target), flush=True)
    if create_zip:
        archive = target.with_suffix('.zip')
        with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1) as output:
            for path in sorted(target.rglob('*')):
                if path.is_file():
                    output.write(path, Path(target.name) / path.relative_to(target),
                                 compress_type=zipfile.ZIP_STORED if path.name == 'runtime.zip' else zipfile.ZIP_DEFLATED)
        print('ZIP: ' + str(archive), flush=True)
    print('Runtime included: ' + str(manifest['runtime_included']), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    parser.add_argument('--name', default='PointCloudVision-' + datetime.now().strftime('%Y%m%d-%H%M%S'))
    parser.add_argument('--weights', type=Path, help='Optional trained best.pt included in models/')
    parser.add_argument('--templates', type=Path, default=ROOT / '3d_matching')
    parser.add_argument('--runtime-prefix', type=Path, help='Conda prefix to pack with conda-pack')
    parser.add_argument('--conda-pack', default='conda-pack')
    parser.add_argument('--runtime-archive', type=Path, help='Reuse an existing conda-pack ZIP')
    parser.add_argument('--no-zip', action='store_true')
    args = parser.parse_args()
    if Path(args.name).name != args.name or args.name in {'.', '..'}:
        parser.error('--name must be a single folder name')
    target = args.output.resolve() / args.name
    if target.exists() or target.with_suffix('.zip').exists():
        parser.error('Output already exists; choose a new --name')
    if args.runtime_prefix and args.runtime_archive:
        parser.error('Choose --runtime-prefix or --runtime-archive')
    if args.weights and not args.weights.is_file():
        parser.error('--weights file does not exist')
    if not default_model().is_file():
        parser.error('Default YOLO model not found; set default_model in portable_config.json')
    target.mkdir(parents=True)
    for path in (ROOT / 'HTML界面').rglob('*'):
        if path.is_file() and path.suffix.lower() in {'.html', '.css', '.js', '.md'}:
            copy_file(path, target / path.relative_to(ROOT))
    for name in ('inference_service.py', 'camera_service.py', 'stitch_service.py', 'stitch_worker.py', 'training_service.py', 'training_worker.py', 'app_config.py', 'dataSetSplit.py'):
        path = ROOT / '数据转换' / name
        if path.is_file():
            copy_file(path, target / '数据转换' / name)
    for name in ('crop_cloud_by_boxes.py', 'register_clouds_halcon.py', 'halcon_surface_worker.ps1', 'build_registration_viewer.py', 'stitch_rail_rgbd_mechvision.py', 'rigid_rgbd_registration.py'):
        copy_file(ROOT / '点云脚本' / name, target / '点云脚本' / name)
    for name in ('start.ps1', 'launch_app.py', '部署说明.md'):
        copy_file(ROOT / 'deployment' / name, target / 'deployment' / name)
    copy_file(ROOT / '启动程序.bat', target / '启动程序.bat')
    copy_file(default_model(), target / 'models/yolo26n.pt')
    if args.weights:
        copy_file(args.weights, target / 'models/best.pt')
    if args.templates.is_dir():
        for path in args.templates.rglob('*'):
            if path.is_file() and path.suffix.lower() in {'.ply', '.json'}:
                copy_file(path, target / 'templates' / path.relative_to(args.templates))
    vendor = ROOT / '.training_dependencies'
    if vendor.is_dir():
        shutil.copytree(vendor, target / 'vendor', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    config = {'port': 8766, 'python_path': '', 'default_model': 'models/yolo26n.pt',
              'output_dir': 'outputs', 'halcon_root': '', 'open_browser': True}
    (target / 'portable_config.json').write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    # Record package versions from the environment used by the builder, including vendor.
    distributions = sorted(importlib.metadata.distributions(), key=lambda item: item.metadata.get('Name', '').lower())
    versions = {}
    for item in distributions:
        if item.metadata.get('Name'):
            versions.setdefault(item.metadata['Name'], item.version)
    (target / 'environment-lock.txt').write_text('\n'.join(name + '==' + version for name, version in versions.items()) + '\n', encoding='utf-8')
    if args.runtime_prefix:
        command = [args.conda_pack, '--prefix', str(args.runtime_prefix.resolve()), '--output', str(target / 'runtime.zip'), '--format', 'zip',
                   '--exclude', 'etc/aau_token', '--exclude', '.condarc']
        print('Packing Conda environment; this can take several minutes...', flush=True)
        subprocess.run(command, check=True)
    elif args.runtime_archive:
        if not args.runtime_archive.is_file() or not zipfile.is_zipfile(args.runtime_archive):
            raise ValueError('--runtime-archive must be an existing conda-pack ZIP')
        copy_file(args.runtime_archive, target / 'runtime.zip')
    if (target / 'runtime.zip').is_file():
        validate_runtime(target / 'runtime.zip')
    finalize(target, bool(args.weights), not args.no_zip)


if __name__ == '__main__':
    main()
