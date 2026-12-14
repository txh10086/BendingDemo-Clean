"""Frozen same-input, same-seed regression for the template geometry contract."""
import copy,datetime,hashlib,json,os,platform,shutil,subprocess,sys
from pathlib import Path
from run_search_review import freeze,write,sha

ROOT=Path(__file__).resolve().parent
OUT=ROOT.parent/'benchmark_runs/template_orthogonal_20260929'
RUN=OUT/'release_verified'
BASE=ROOT.parent/'benchmark_runs/success_optimization_20260929/delivery_verified/source'

def audit(result):
    candidates=result.get('solutions',result.get('candidates',[]))
    tubes=[t for s in candidates for t in s['tubes']] if 'solutions' in result else candidates
    diagonal=nonright=0
    for tube in tubes:
        for a,b in zip(tube['vertices'],tube['vertices'][1:]):
            diagonal+=sum(abs(x-y)>1e-7 for x,y in zip(a,b))>1
        nonright+=sum(abs(abs(row['C_deg'])-90)>1e-6 for row in tube['rows'] if row['kind']=='BEND')
    best=candidates[0] if candidates else None
    return dict(checked_solutions=len(candidates),checked_tubes=len(tubes),
        diagonal_straights=diagonal,nonright_bends=nonright,
        best_length_mm=best['metrics']['length_mm'] if best else None,
        best_bend_count=best['metrics']['bend_count'] if best else None)

def requests():
    from planner import EXAMPLES
    from test_short_branch import offset_task
    original=json.loads((ROOT.parent/'benchmark_runs/success_audit_20260929/user_page_task.json').read_text(encoding='utf-8'))
    cases=[]
    for seed in (7,17):
        task=copy.deepcopy(original);task['network_options']['time_limit_s']=20
        task['planner_options']['seed']=seed
        cases.append((f'user_network_20s_{seed}','network',task))
    offset=offset_task()
    planar=copy.deepcopy(offset);planar['end'][2]=planar['start'][2]
    for name,task,algorithm in [('spatial_offset',offset,'templates'),('planar_offset',planar,'templates'),
        ('obstacle',EXAMPLES[3],'auto'),('obstacle',EXAMPLES[3],'slsqp'),('spatial_offset',offset,'slsqp')]:
        task=copy.deepcopy(task);task.pop('centerline',None);task['algorithm']=algorithm
        task['planner_options']=dict(time_limit_s=.6,seed=17,attempts=1,max_iterations=12000)
        cases.append((name+'_'+algorithm,'single',task))
    for group,mode,task in cases:
        for variant in ('before','after'):
            yield dict(id=group+'_'+variant,group=group,mode=mode,variant=variant,task=copy.deepcopy(task),
                request_sha256=hashlib.sha256(json.dumps(task,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest())

def main():
    source=RUN/'source';freeze(source)
    for src in list((ROOT/'web').glob('*'))+list(ROOT.glob('*.ps1')):
        if src.is_file() and src.suffix in ('.js','.css','.html','.ps1'):
            dst=source/src.relative_to(ROOT);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst)
    reqs=list(requests())
    write(RUN/'protocol.json',dict(created=datetime.datetime.now().astimezone().isoformat(),
        requests=reqs,baseline=str(BASE),source_hashes={str(p.relative_to(source)):sha(p) for p in source.rglob('*') if p.is_file()},
        baseline_hashes={str(p.relative_to(BASE)):sha(p) for p in BASE.rglob('*') if p.is_file() and '__pycache__' not in p.parts},
        environment=dict(python=sys.version,platform=platform.platform(),parallel_runs=1),machine_ready=False))
    env=os.environ.copy();env.update(PYTHONIOENCODING='utf-8',PYTHONDONTWRITEBYTECODE='1',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    rows=[]
    for req in reqs:
        folder=RUN/'runs'/req['id'];write(folder/'request.json',req)
        print('START '+req['id'],flush=True)
        proc=subprocess.run([sys.executable,str(ROOT/'run_search_review.py'),'--worker',str(folder),'--source',str(BASE if req['variant']=='before' else source)],
            cwd=ROOT.parent,env=env,capture_output=True,text=True,timeout=65)
        (folder/'worker.log').write_text(proc.stdout+'\n'+proc.stderr,encoding='utf-8')
        if proc.returncode:raise RuntimeError(proc.stderr[-2000:])
        row=json.loads((folder/'record.json').read_text(encoding='utf-8'))
        if row['status']=='EXECUTION_ERROR':raise RuntimeError(row['error'])
        result=json.loads((folder/'result.json').read_text(encoding='utf-8'))
        row['orthogonal_audit']=audit(result);write(folder/'record.json',row)
        rows.append(row);write(RUN/'summary.json',dict(complete=len(rows)==len(reqs),runs=rows,machine_ready=False))
        print('DONE '+json.dumps({k:row[k] for k in ('id','status','elapsed_s','first_complete_ms','orthogonal_audit')},ensure_ascii=True),flush=True)
        if req['variant']=='after' and req['task']['algorithm']=='templates':
            assert row['orthogonal_audit']['diagonal_straights']==0 and row['orthogonal_audit']['nonright_bends']==0
    print('COMPLETE '+str(RUN),flush=True)

if __name__=='__main__':main()
