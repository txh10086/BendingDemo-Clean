"""Publish the recorded v2.5 assembly review, preserving failed earlier runs."""
import hashlib,json,zipfile
from pathlib import Path

APP=Path(__file__).resolve().parent
ROOT=APP.parent
RUNS=ROOT/'benchmark_runs/assembly_20260923'

def read(path):return json.loads(path.read_text(encoding='utf-8'))

def record(path):
    r=read(path/'record.json');result=read(path/'result.json');task=read(path/'task.json')
    return {**r,'run_id':path.relative_to(RUNS).as_posix(),'name':task['name'],'task':task,
            'termination':result['termination'],'failures':result['failures'],
            'best_fittings':next(iter(result['solutions']),{}).get('fittings',[])}

def main():
    selected=[]
    for name in ('assembly1','assembly2','real1','real2','real3','complex1','complex2','complex3'):
        folder=RUNS/'coordination'/name
        if not folder.exists():folder=RUNS/'final'/name
        selected.append({**record(folder),'id':name})
    before=record(RUNS/'fixed-before');after=record(RUNS/'final/fixed-after')
    assert before['requested_task_sha256']==after['requested_task_sha256']
    a=read(RUNS/'fixed-before/result.json')['solutions'][0]
    b=read(RUNS/'final/fixed-after/result.json')['solutions'][0]
    shape=lambda s:sorted((t['connection'],t['vertices'],t['rows']) for t in s['tubes'])
    assert shape(a)==shape(b),'fixed-layout comparison changed geometry/YBC'
    folders=[p for scope in ('final','coordination') for p in (RUNS/scope).iterdir() if p.is_dir() and (p/'record.json').exists()]
    files=list(APP.glob('*.py'))+list(APP.glob('*.json'))+list((APP/'web').glob('*.js'))+[APP/'native/worker.cpp',APP/'native/bin/planner_worker.exe']
    manifest={p.relative_to(APP).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    test_log=(RUNS/'regression-release.log').read_text(encoding='utf-8-sig')
    import re
    count=int(re.search(r'Ran (\d+) tests',test_log)[1]);assert '\nOK' in test_log
    data={'version':'2.5','date':'2026-09-23','tests':count,'cases':selected,
          'speed':[{**before,'label':'冻结 v2.4'},{**after,'label':'v2.5 几何提速'}],
          'records':[record(p) for p in folders],
          'protocol':{'geometry':'diameter 8 / wall 1 / bend radius 5 / min straight 2 / clearance 2 mm; socket requirements separately enforced',
              'budgets':'60 s network; 24 layouts, except assembly2 16; seed 17; continue after first complete result',
              'algorithms':'assembly1/2: templates, neat; real1/2/3 and complex1/2/3: RRT-Connect, balanced',
              'record_selection':'coordination reruns supersede final only for affected multi-group cases; earlier failures preserved',
              'timing':'Functional runs are not controlled timing benchmarks. Fixed-layout before/after runs were serial; reported search time excludes independent verification/export.',
              'comparison':'fixed-before and final/fixed-after have identical raw input and every tube centreline/YBC; single-group queue unchanged by later independent-circuit scheduling correction',
              'tests':count,'source_sha256':manifest,'machine_ready':False}}
    (APP/'web/assembly-review.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    with zipfile.ZipFile(APP/'web/assembly-results.zip','w',zipfile.ZIP_DEFLATED) as z:
        for folder in folders+[RUNS/'fixed-before']:
            for path in folder.glob('*.json'):z.write(path,'runs/'+path.relative_to(RUNS).as_posix())
        z.write(APP/'web/assembly-review.json','summary.json')
        z.write(RUNS/'before-source.zip','frozen-v2.4-source.zip')
        z.write(RUNS/'regression-release.log','regression-release.log')
        for path in files:z.write(path,'release-source/'+path.relative_to(APP).as_posix())
        for path in (APP/'assets/actuator').glob('*.json'):z.write(path,'release-source/assets/actuator/'+path.name)
        z.write(ROOT/'docs/执行器贴装接法与模板提速_20260923.md','README.md')
        qa=ROOT/'output/playwright/QA_assembly_v2_5_20260923.md'
        if qa.exists():z.write(qa,'browser-QA.md')
    with zipfile.ZipFile(APP/'web/assembly-results.zip') as z:assert z.testzip() is None
    print(json.dumps({'passed':sum(r['status']=='NETWORK_GEOMETRY_VALID' for r in selected),'cases':len(selected),'tests':count,
                     'before_s':before['wall_s'],'after_s':after['wall_s'],'zip_bytes':(APP/'web/assembly-results.zip').stat().st_size}))

if __name__=='__main__':main()
