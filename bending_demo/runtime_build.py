"""Immutable process identity; disk changes never rewrite execution provenance."""
import hashlib
import json
from pathlib import Path

VERSION = '3.24.1'
ROOT = Path(__file__).resolve().parent

def snapshot(root=ROOT):
    paths = [p for p in root.glob('*.py') if not p.name.startswith(('test_', 'run_'))]
    paths += [p for p in (root/'web').glob('*') if p.suffix in ('.js', '.css', '.html')]
    paths += list(root.glob('*.ps1'))
    paths += list(root.glob('requirements*.txt'))
    paths += list((root/'assets/actuator').glob('*.json'))
    paths += list((root/'assets/fittings/swagelok').glob('*.json'))
    paths += list((root/'assets/fittings/swagelok-step').glob('*.json'))
    paths += list((root/'assets/fittings/swagelok-step').glob('*.stp'))
    paths += list((root/'assets/fittings/instrumentation-step').glob('*.json'))
    paths += list((root/'assets/fittings/instrumentation-step').glob('*.stp'))
    paths += list((root/'experiment_fixtures').glob('*.json'))
    paths += [root/'sources.lock.json', root/'native/worker.cpp', root/'native/bin/planner_worker.exe']
    paths += [root/'native/CMakeLists.txt',root/'native/build_worker.py']
    paths += list((root/'native/patches').glob('*.patch'))
    paths += list((root/'native/graph_collision').glob('*'))
    paths += [root/'native/bin/graph_collision.dll']
    paths += list((root/'native/solid_collision').glob('*'))
    paths += [root/'native/bin/solid_collision.dll',root/'native/build_solid.py',root/'third_party/fcl/sources.json']
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(paths) if p.is_file()}

HASHES = snapshot()
BUILD_ID = hashlib.sha256(json.dumps(HASHES, sort_keys=True).encode()).hexdigest()

def identity():
    return dict(version=VERSION, build_id=BUILD_ID)

def provenance(names):
    return {name: HASHES.get(name) for name in names}

def changed_files():
    current = snapshot()
    return sorted(k for k in HASHES.keys() | current.keys() if HASHES.get(k) != current.get(k))

if __name__ == '__main__':
    print(json.dumps(identity()))
