"""Serial, immutable stage snapshots and same-task success-rate comparisons."""
import argparse,copy,json,os,shutil,subprocess,sys,time
from pathlib import Path
from run_search_review import freeze,write,sha

ROOT=Path(__file__).resolve().parent
OUT=ROOT.parent/'benchmark_runs/success_optimization_20260929'
BASE=ROOT.parent/'benchmark_runs/success_audit_20260929'

def requests(suite):
    task=json.loads((BASE/'user_task.json').read_text(encoding='utf-8'))
    if suite=='robustness':
        for budget in (5,10):
            for seed in (17,7):
                p=copy.deepcopy(task);p['algorithm']='auto';p['planner_options']['seed']=seed
                p['network_options']['time_limit_s']=budget
                yield dict(id=f'curve_auto_{budget}_{seed}',mode='network',seed=seed,task=p)
        from network_examples import EXAMPLES as NETS
        for seed in (17,7):
            p=copy.deepcopy(NETS[9]);p['algorithm']='auto';p['planner_options']['seed']=seed
            p['network_options'].update(time_limit_s=12,max_layouts=24)
            yield dict(id=f'retrofit_{seed}',mode='network',seed=seed,task=p)
        return
    from algorithms import catalog
    algorithms=[a['id'] for a in catalog()] if suite=='full' else ['templates']
    for algorithm in algorithms:
        for seed in ((17,7) if suite=='full' else (17,)):
            p=copy.deepcopy(task);p['algorithm']=algorithm;p['planner_options']['seed']=seed
            p['network_options']['time_limit_s']=20
            yield dict(id=f'network_{algorithm}_{seed}',mode='network',seed=seed,task=p)
    if suite=='full':
        from planner import EXAMPLES
        from actuator_networks import clean_examples
        from network_examples import EXAMPLES as NETS
        for i in (0,2,3,5):
            for algorithm in algorithms:
                p=copy.deepcopy(EXAMPLES[i]);p['algorithm']=algorithm
                p['planner_options']=dict(seed=17,time_limit_s=1,max_iterations=12000,attempts=1,grid_step_mm=20)
                yield dict(id=f'single_{i}_{algorithm}',mode='single',seed=17,expected_blocked=i==5,task=p)
        for i in (0,1):
            for seed in (7,17):
                p=copy.deepcopy(clean_examples()[i]);p['algorithm']='auto'
                p['planner_options']=dict(seed=seed,time_limit_s=.6,max_iterations=12000,attempts=1,grid_step_mm=20)
                p['network_options'].update(time_limit_s=12,max_layouts=24,beam_width=2)
                yield dict(id=f'clean_{i}_{seed}',mode='network',seed=seed,task=p)
        for i in (8,11):
            p=copy.deepcopy(NETS[i]);p['algorithm']='auto'
            p['planner_options']=dict(seed=17,time_limit_s=.6,max_iterations=12000,attempts=1,grid_step_mm=20)
            p['network_options'].update(time_limit_s=12,max_layouts=24,beam_width=2)
            yield dict(id=f'complex_{i}_17',mode='network',seed=17,task=p)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('stage');ap.add_argument('--suite',choices=['freeze','smoke','full','robustness'],default='smoke')
    ap.add_argument('--baseline',action='store_true');ap.add_argument('--only',nargs='+');args=ap.parse_args()
    dest=OUT/args.stage
    if dest.exists():raise SystemExit('Stage already exists: use a new name')
    source=BASE/'source' if args.baseline else dest/'source'
    if not args.baseline:
        freeze(source)
        (source/'web').mkdir(exist_ok=True)
        for f in (ROOT/'web').iterdir():
            if f.suffix in ('.js','.css','.html'):shutil.copy2(f,source/'web'/f.name)
        for f in ROOT.glob('*.ps1'):shutil.copy2(f,source/f.name)
    reqs=list(requests(args.suite)) if args.suite!='freeze' else []
    if args.only:reqs=[r for r in reqs if any(r['id'].startswith(prefix) for prefix in args.only)]
    write(dest/'protocol.json',dict(stage=args.stage,source=str(source),requests=reqs,parallel_runs=1,
        hashes={p.relative_to(source).as_posix():sha(p) for p in source.rglob('*') if p.is_file()},machine_ready=False))
    env=os.environ.copy();env.update(PYTHONIOENCODING='utf-8',PYTHONDONTWRITEBYTECODE='1',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    rows=[]
    for req in reqs:
        folder=dest/'runs'/req['id'];write(folder/'request.json',req)
        proc=subprocess.run([sys.executable,str(ROOT/'run_search_review.py'),'--worker',str(folder),'--source',str(source)],cwd=ROOT.parent,env=env,capture_output=True,text=True,timeout=180)
        (folder/'worker.log').write_text(proc.stdout+'\n'+proc.stderr,encoding='utf-8')
        if proc.returncode:raise RuntimeError(proc.stderr)
        row=json.loads((folder/'record.json').read_text(encoding='utf-8'));rows.append(row)
        write(dest/'records.json',rows)
        print(json.dumps({k:row.get(k) for k in ('id','status','elapsed_s','first_complete_ms','score')},ensure_ascii=True),flush=True)
        if row['status']=='EXECUTION_ERROR':raise RuntimeError(row['error'])

if __name__=='__main__':main()
