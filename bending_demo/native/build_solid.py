"""Build the pinned FCL/libccd adapter with Windows x64 MSVC and double precision.

Reuse the project's pinned Eigen 3.4.0 and nlohmann-json dependencies. No Python
package, persistent geometry service, CUDA or camera driver is required.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import urllib.request


def build(build_dir=None, upstream_root=None):
    native=Path(__file__).resolve().parent
    root=native.parent.parent
    destination=Path(build_dir or root/'.build/geometry-collision').resolve()
    upstream=Path(upstream_root or root/'.build/ompl-2.0.1').resolve()
    vendor=native.parent/'third_party/fcl'
    prefix=destination/'install'
    destination.mkdir(parents=True,exist_ok=True)
    cmake=shutil.which('cmake')
    if not cmake:raise RuntimeError('CMake and Visual Studio C++ Build Tools are required')
    sources=json.loads((vendor/'sources.json').read_text('utf-8'))
    for item in sources:
        archive=vendor/(item['name']+'.tar.gz')
        if not archive.exists():
            with urllib.request.urlopen(item['url'],timeout=60) as response:archive.write_bytes(response.read())
        if hashlib.sha256(archive.read_bytes()).hexdigest()!=item['sha256']:
            raise RuntimeError('Upstream source hash mismatch: '+item['name'])
        # Always recover the pinned unmodified upstream sources before building.
        with tarfile.open(archive) as stream:stream.extractall(vendor,filter='data')
    def run(*args):
        subprocess.run([cmake,*map(str,args)],cwd=root,check=True)
    common=['-G','Visual Studio 17 2022','-A','x64','-DBUILD_TESTING=OFF',
            '-DCMAKE_INSTALL_PREFIX='+str(prefix)]
    run('-S',vendor/'libccd-2.1','-B',destination/'ccd-build',*common,
        '-DBUILD_SHARED_LIBS=OFF','-DENABLE_DOUBLE_PRECISION=ON','-DCCD_HIDE_ALL_SYMBOLS=ON')
    run('--build',destination/'ccd-build','--config','Release','--target','install','--parallel','2')
    run('-S',vendor/'fcl-0.7.0','-B',destination/'fcl-build',*common,
        '-DFCL_STATIC_LIBRARY=ON','-DFCL_WITH_OCTOMAP=OFF',
        '-DCMAKE_CXX_FLAGS=/DCCD_STATIC_DEFINE /utf-8',
        '-DEigen3_DIR='+str(upstream/'eigen-install/share/eigen3/cmake'),'-Dccd_DIR='+str(prefix/'lib/ccd'))
    run('--build',destination/'fcl-build','--config','Release','--target','install','--parallel','2')
    run('-S',native/'solid_collision','-B',destination/'adapter-build','-G','Visual Studio 17 2022','-A','x64',
        '-DCMAKE_PREFIX_PATH='+str(prefix)+';'+str(upstream/'eigen-install'),'-DJSON_INCLUDE_DIR='+str(upstream/'json'))
    run('--build',destination/'adapter-build','--config','Release','--parallel','2')
    shutil.copy2(destination/'adapter-build/Release/solid_collision.dll',native/'bin/solid_collision.dll')
    return prefix


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--build-dir',type=Path)
    parser.add_argument('--upstream-root',type=Path)
    args=parser.parse_args()
    print(build(args.build_dir,args.upstream_root))
