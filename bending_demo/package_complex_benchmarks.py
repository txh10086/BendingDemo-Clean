"""Package an audited completed experiment, with file hashes and ZIP CRC checks."""
from __future__ import annotations
import argparse, csv, datetime, hashlib, json, re, shutil, zipfile
from pathlib import Path
from audit_complex_benchmarks import audit,check_csv

ROOT=Path(__file__).resolve().parent
BASE=ROOT.parent
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()
def entry(path,root):return dict(path=path.relative_to(root).as_posix(),bytes=path.stat().st_size,sha256=sha(path))
def write(path,obj):path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def export_tubes(out):
    from planner import csv_program
    rows=json.loads((out/'summary.json').read_text(encoding='utf-8'))['runs']
    target=out/'exports';target.mkdir(exist_ok=True);index=[];max_error=0
    for run in rows:
        if not run['success']:continue
        raw=json.loads((out/'runs'/run['run_id']/'result.json').read_text(encoding='utf-8'))
        selected=(raw['candidates'] if run['mode']=='single' else raw['solutions'])[0]
        tubes=[selected] if run['mode']=='single' else selected['tubes']
        folder=target/run['run_id'];folder.mkdir(exist_ok=True)
        for i,tube in enumerate(tubes,1):
            identifier=tube.get('id','T01')
            path=folder/(f'{i:02d}_'+re.sub(r'[^A-Za-z0-9_-]','_',identifier)+'.csv')
            # Byte writes preserve the CSV library's CRLF on Windows, avoiding
            # text-mode double CR conversion. Raw runs remain unchanged.
            body=csv_program(tube);path.write_bytes(body.encode('utf-8-sig'))
            max_error=max(max_error,check_csv(body,tube))
            index.append(dict(run_id=run['run_id'],phase=run['phase'],mode=run['mode'],scene=run['scene'],
                requested_algorithm=run['requested_algorithm'],
                actual_algorithm=tube.get('execution',raw.get('execution',{})).get('actual_algorithm',run['requested_algorithm']),
                tube_id=identifier,group=tube.get('group','single'),
                connection=' -> '.join(tube.get('connection',['S','E'])),**tube['metrics'],
                csv_file=path.relative_to(target).as_posix()))
    columns=list(dict.fromkeys(k for row in index for k in row))
    with (target/'tube_metrics.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,columns);w.writeheader();w.writerows(index)
    (target/'README.txt').write_text('每个通过项的均衡推荐方案，每根管一份 YBC CSV；tube_metrics.csv 为逐管指标索引。\n编码 UTF-8 BOM，标准 CRLF；原始 runs 未修改。单位 mm / degree。仍为算法中间格式，machine_ready=false。\n',encoding='utf-8')
    return dict(tube_csv_count=len(index),max_export_reconstruction_error_mm=max_error)

def package(out):
    out=out.resolve();out.relative_to(BASE)
    acceptance=audit(out)
    assert 'Ran 111 tests' in (out/'tests.log').read_text(encoding='utf-8')
    ui=json.loads((out/'ui_qa/verification.json').read_text(encoding='utf-8'))
    assert ui['status']=='PASS'
    export_info=export_tubes(out)
    shutil.copyfile(BASE/'docs/复杂场景多算法评测说明_20260917.md',out/'METHODS.md')
    support=out/'support_source';support.mkdir(exist_ok=True)
    for name in ('benchmark_report.py','audit_complex_benchmarks.py','package_complex_benchmarks.py',
                 'network_jobs.py','requirements-algorithms.lock.txt','requirements-algorithms.txt'):
        if (ROOT/name).is_file():shutil.copyfile(ROOT/name,support/name)
    for name in ('third_party/licenses','third_party/lazy_theta'):
        shutil.copytree(ROOT/name,support/name,dirs_exist_ok=True)
    allowed={'protocol.json','summary.json','summary.csv','report.md','report.html','conclusions.md',
             'analysis.json','acceptance.json','tests.log','METHODS.md'}
    files=[p for p in out.iterdir() if p.is_file() and p.name in allowed]
    for name in ('fixtures','frozen_source','runs','ui_qa','support_source','exports'):
        files.extend(p for p in (out/name).rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.writing')
    files=sorted(set(files))
    manifest=out/'artifacts.sha256.json'
    write(manifest,dict(note='Formal results and delivery files only; preflight files excluded. Support files copied at packaging; timed solver snapshot is frozen_source.',
                        generated_at=datetime.datetime.now().astimezone().isoformat(),files=[entry(p,out) for p in files]))
    files.append(manifest)
    archive=out.with_name(out.name+'_评测包.zip')
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in files:z.write(p,p.relative_to(out).as_posix())
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        saved=json.loads(z.read('artifacts.sha256.json'))
        for r in saved['files']:
            payload=z.read(r['path']);assert len(payload)==r['bytes']
            assert hashlib.sha256(payload).hexdigest()==r['sha256']
    delivery=dict(status='PASS',created_at=datetime.datetime.now().astimezone().isoformat(),
                  archive=archive.name,archive_sha256=sha(archive),archive_bytes=archive.stat().st_size,
                  archive_entries=len(files),baseline=acceptance['baseline_count'],baseline_pass=acceptance['baseline_pass'],
                  retries=acceptance['retry_count'],recovered=acceptance['recovered'],unique_pass=acceptance['unique_pass'],
                  regression_tests=111,zip_crc='PASS',per_entry_hashes='PASS',browser_checks='PASS',**export_info,machine_ready=False)
    delivery_path=out.with_name(out.name+'_delivery.json');write(delivery_path,delivery)
    root_manifest=BASE/'manifest.sha256.json'
    old=json.loads(root_manifest.read_text(encoding='utf-8'))
    tracked={BASE/r['path'] for r in old['files']}
    additions=[ROOT/n for n in ('complex_scenes.py','run_complex_benchmarks.py','benchmark_report.py',
                                'audit_complex_benchmarks.py','package_complex_benchmarks.py','test_complex_benchmark.py','web/benchmark.html')]
    tracked.update(additions+files+[archive,delivery_path,BASE/'docs/复杂场景多算法评测说明_20260917.md'])
    missing=[str(p) for p in tracked if not p.is_file()]
    assert not missing,'Tracked delivery files missing: '+str(missing)
    old.update(generated_at=datetime.datetime.now().astimezone().isoformat(),
               latest_benchmark='benchmark_runs/'+out.name,
               files=[entry(p,BASE) for p in sorted(tracked)])
    write(root_manifest,old)
    print(json.dumps(delivery,ensure_ascii=False,indent=2))

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,default=BASE/'benchmark_runs/complex_20260917')
    package(ap.parse_args().output)
