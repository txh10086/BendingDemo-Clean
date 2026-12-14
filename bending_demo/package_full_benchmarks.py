"""Package the completed catalogue assessment and verify every ZIP entry."""
import argparse,datetime,hashlib,json,shutil,zipfile
from pathlib import Path
from audit_full_benchmarks import audit
from run_full_benchmarks import DEFAULT,ROOT,BASE
from package_complex_benchmarks import export_tubes,entry,write,sha
def package(out):
    checked=audit(out);assert checked['status']=='PASS'
    ui=json.loads((out/'ui_qa/verification.json').read_text(encoding='utf-8'));assert ui['status']=='PASS'
    log=(out/'tests.log').read_text(encoding='utf-8');assert 'Ran 117 tests' in log and '\nOK' in log
    tubes=export_tubes(out)
    (out/'exports/README.txt').write_text('每个通过项的首选方案，每根管一份 YBC CSV；统一参数对比按均衡评价选取，原始预设沿用原排序。tube_metrics.csv 为逐管指标索引。\n编码 UTF-8 BOM，标准 CRLF；原始 runs 未修改。单位 mm / degree。仍为算法中间格式，machine_ready=false。\n',encoding='utf-8')
    shutil.copyfile(BASE/'docs/全目录算法评测说明_20260917.md',out/'METHODS.md')
    support=out/'support_source';support.mkdir(exist_ok=True)
    names=['run_full_benchmarks.py','full_benchmark_report.py','full_benchmark_view.py','full_report_template.html','full_report.js',
           'audit_full_benchmarks.py','package_full_benchmarks.py','test_full_benchmark.py','benchmark_report.py',
           'audit_complex_benchmarks.py','package_complex_benchmarks.py','network_jobs.py',
           'requirements-algorithms.txt','requirements-algorithms.lock.txt']
    for name in names:shutil.copyfile(ROOT/name,support/name)
    for name in ('third_party/licenses','third_party/lazy_theta'):
        shutil.copytree(ROOT/name,support/name,dirs_exist_ok=True)
    allowed={'protocol.json','summary.json','summary.csv','report_data.json','report.html','report.md','acceptance.json','METHODS.md','tests.log','execution_notes.json'}
    files=[x for x in out.iterdir() if x.is_file() and x.name in allowed]
    for folder in ('fixtures','frozen_source','runs','ui_qa','support_source','exports'):
        files.extend(x for x in (out/folder).rglob('*') if x.is_file() and '__pycache__' not in x.parts and not x.name.endswith('.writing'))
    files=sorted(set(files));manifest=out/'artifacts.sha256.json'
    write(manifest,dict(generated_at=datetime.datetime.now().astimezone().isoformat(),
                        scope='All UI presets; uniform R5 and native presets separate; sealed complex results preserved.',
                        files=[entry(x,out) for x in files]))
    files.append(manifest);archive=out.with_name(out.name+'_完整评测包.zip')
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for x in files:z.write(x,x.relative_to(out).as_posix())
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for e in json.loads(z.read('artifacts.sha256.json'))['files']:
            b=z.read(e['path']);assert len(b)==e['bytes'] and hashlib.sha256(b).hexdigest()==e['sha256']
    delivery=dict(status='PASS',created_at=datetime.datetime.now().astimezone().isoformat(),archive=archive.name,
                  bytes=archive.stat().st_size,sha256=sha(archive),entries=len(files),
                  uniform_baseline=377,native_presets=39,old_complex_retries=22,total_records=438,
                  negative_cases=28,zip_crc='PASS',per_entry_hashes='PASS',regression_tests=117,ui_checks='PASS',**tubes,machine_ready=False)
    output=out.with_name(out.name+'_delivery.json');write(output,delivery)
    root_manifest=BASE/'manifest.sha256.json';old=json.loads(root_manifest.read_text(encoding='utf-8'))
    tracked={BASE/r['path'] for r in old['files']}
    tracked.update(files+[output,archive,BASE/'docs/全目录算法评测说明_20260917.md']+[ROOT/n for n in names])
    assert all(x.is_file() for x in tracked)
    old.update(generated_at=datetime.datetime.now().astimezone().isoformat(),latest_benchmark='benchmark_runs/'+out.name,
               files=[entry(x,BASE) for x in sorted(tracked)])
    write(root_manifest,old);print(json.dumps(delivery,ensure_ascii=False,indent=2))
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,default=DEFAULT);args=ap.parse_args();package(args.output.resolve())
