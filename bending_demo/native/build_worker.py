"""Rebuild the native worker from SHA-256 pinned upstream release archives.

Requires Windows x64, Visual Studio 2022 C++ Build Tools, CMake, Python 3.12.
Pinned upstream fixes and the dependency-discovery CMake patch are recorded in sources.lock.json.
"""
import argparse,hashlib,json,os,pathlib,shutil,subprocess,tarfile,tempfile,urllib.request

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--build-dir',type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parents[2]/'.build/ompl-2.0.1')
    args=parser.parse_args();build=args.build_dir.resolve();build.mkdir(parents=True,exist_ok=True)
    native=pathlib.Path(__file__).resolve().parent;root=native.parent
    lock=json.loads((root/'sources.lock.json').read_text(encoding='utf-8'))
    cmake=shutil.which('cmake')
    if not cmake:raise SystemExit('CMake is required on PATH')
    for source in lock['archives']:
        archive=build/source['file']
        if not archive.exists():
            print('Downloading',source['url'],flush=True)
            with urllib.request.urlopen(source['url'],timeout=120) as r,archive.open('wb') as f:shutil.copyfileobj(r,f)
        if hashlib.sha256(archive.read_bytes()).hexdigest()!=source['sha256']:raise SystemExit('Archive SHA-256 mismatch: '+str(archive))
        with tarfile.open(archive) as t:t.extractall(build,filter='data')
    for patch in lock.get('patches',[]):
        patch_file=root/patch['path'];target=build/'ompl-2.0.1'/patch['target']
        if hashlib.sha256(patch_file.read_bytes()).hexdigest()!=patch['sha256']:raise SystemExit('Patch hash mismatch')
        if hashlib.sha256(target.read_bytes()).hexdigest()!=patch['before_sha256']:raise SystemExit('Patch input mismatch')
        eol=patch['line_endings']
        if eol not in ('lf','crlf'):raise SystemExit('Unsupported patch line endings')
        git=['git','-c','core.autocrlf='+('false' if eol=='lf' else 'true'),'-c','core.eol='+eol]
        subprocess.run([*git,'apply','--check',str(patch_file)],cwd=build/'ompl-2.0.1',check=True)
        subprocess.run([*git,'apply',str(patch_file)],cwd=build/'ompl-2.0.1',check=True)
        if hashlib.sha256(target.read_bytes()).hexdigest()!=patch['after_sha256']:raise SystemExit('Patch output mismatch')
    (build/'json/nlohmann').mkdir(parents=True,exist_ok=True)
    shutil.copy2(root/'third_party/json-3.12.0/json.hpp',build/'json/nlohmann/json.hpp')
    dependency=build/'ompl-2.0.1/CMakeModules/OMPLDependencies.cmake'
    text=dependency.read_text(encoding='utf-8')
    original='find_package(Boost 1.68 REQUIRED COMPONENTS serialization program_options)'
    assert original in text
    dependency.write_text(text.replace(original,'if(NOT TARGET Boost::serialization)\n'+original+'\nendif()'),encoding='utf-8')
    def run(*argv):
        print(' '.join(map(str,argv)),flush=True)
        subprocess.run([str(x) for x in argv],check=True)
    run(cmake,'-S',build/'eigen-3.4.0','-B',build/'eigen-build','-G','Visual Studio 17 2022','-A','x64',
        '-DBUILD_TESTING=OFF','-DEIGEN_BUILD_DOC=OFF','-DCMAKE_INSTALL_PREFIX='+str(build/'eigen-install'))
    run(cmake,'--install',build/'eigen-build','--config','Release')
    from build_solid import build as build_solid
    collision_prefix=build_solid(upstream_root=build)
    run(cmake,'-S',native,'-B',build/'native-build','-G','Visual Studio 17 2022','-A','x64',
        '-DUPSTREAM_ROOT='+str(build),'-DEigen3_DIR='+str(build/'eigen-install/share/eigen3/cmake'),
        '-DCMAKE_PREFIX_PATH='+str(collision_prefix))
    os.environ['_CL_']='/MP4'
    run(cmake,'--build',build/'native-build','--config','Release','--target','planner_worker','--parallel','4')
    (native/'bin').mkdir(exist_ok=True)
    shutil.copy2(build/'native-build/Release/planner_worker.exe',native/'bin/planner_worker.exe')
    print('Worker built:',native/'bin/planner_worker.exe')
    print('Binary hashes may differ across compiler versions; preserve the build environment in any benchmark report.')
if __name__=='__main__':main()
