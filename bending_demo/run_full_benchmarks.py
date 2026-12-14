"""Catalogue-wide assessment; preserves the sealed complex-scene experiment."""
from __future__ import annotations
import argparse, copy, csv, importlib, json, os, shutil, subprocess, sys, time
from pathlib import Path
from run_complex_benchmarks import ROOT, stamp, digest, write, source_identity, geometric_identity, worker
from network_baseline import resolve as resolve_network_baseline

PROCESS=dict(diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2)
OPTIONS=dict(seed=17,time_limit_s=10,max_iterations=100000,grid_step_mm=25,attempts=4)
BASE=ROOT.parent
DEFAULT=BASE/'benchmark_runs'/('full_catalog_'+__import__('datetime').date.today().strftime('%Y%m%d'))
OLD=BASE/'benchmark_runs/complex_20260917'

def normalized(task,mode):
    from planner import validate
    from network_planner import normalize
    return validate(task) if mode=='single' else normalize(task)[0]

def common_task(raw,mode):
    task=copy.deepcopy(raw);task.update(PROCESS)
    task['algorithm']='auto';task['planner_options']=dict(OPTIONS)
    task['evaluation']=dict(profile='balanced',large_c_deg=90,large_b_deg=60)
    if mode=='network':
        task['planner_options']['time_limit_s']=2
        task.setdefault('network_options',{}).update(time_limit_s=300,max_layouts=12,beam_width=3,stop_after_first_solution=True)
    return task

def make_protocol():
    from algorithms import catalog,options
    from planner import EXAMPLES
    from network_examples import EXAMPLES as NETWORK
    old=json.loads((OLD/'protocol.json').read_text(encoding='utf-8')) if (OLD/'protocol.json').is_file() else None
    # A new software version creates a new cohort. Old records may only be
    # imported when their entire timed source fingerprint still matches.
    same_source=old is not None and old['source_sha256']==source_identity() and (OLD/'summary.json').is_file()
    cases=[];entries=[];by_geometry={}
    for mode,examples in [('single',EXAMPLES),('network',NETWORK)]:
        for index,raw in enumerate(examples):
            task=common_task(raw,mode);p=normalized(task,mode);key=(mode,geometric_identity(p))
            entry_id=f"{mode}_{index+1:02d}"
            if key not in by_geometry:
                cid=f"{'S' if mode=='single' else 'N'}{index+1:02d}"
                category=('复杂装配' if raw.get('scene',{}).get('id','').startswith('benchmark_') else
                          '执行器装配' if ((mode=='single' and index>=17) or (mode=='network' and index>=7)) else '基础场景')
                negative=(mode=='single' and index==5) or (mode=='network' and index==6)
                case=dict(id=cid,mode=mode,name=raw['name'],category=category,negative=negative,
                          expectation='blocked_safety_case' if negative else 'routing_case',
                          task=task,geometry_sha256=key[1],aliases=[])
                by_geometry[key]=case;cases.append(case)
            case=by_geometry[key];case['aliases'].append(entry_id)
            algorithm,opts=options(resolve_network_baseline(raw) if mode=='network' else raw)
            entries.append(dict(id=entry_id,mode=mode,index=index,name=raw['name'],case_id=case['id'],
                                native_algorithm=algorithm,native_task=copy.deepcopy(raw),
                                native_process={k:normalized(raw,mode)[k] for k in PROCESS},
                                native_seed=opts['seed']))
    return dict(schema='full-catalog-benchmark/1.0',created_at=stamp(),algorithms=catalog(),cases=cases,entries=entries,
                process_parameters=PROCESS,source_sha256=source_identity(),
                environment={'python':sys.version,'platform':__import__('platform').platform(),
                             'packages':{k:__import__('importlib.metadata',fromlist=['version']).version(k) for k in ('numpy','scipy','networkx','pathfinding3d')}},
                seed=17,baseline=dict(single_search_s=10,network_wall_s=300,network_pipe_search_s=2,
                    max_iterations=100000,grid_step_mm=25,attempts=4,max_layouts=12,beam_width=3),
                source_complex_batch=str(OLD) if old else None,source_complex_protocol_sha256=digest(old) if old else None,
                explanation='All current UI presets mapped to unique normalized geometries. Uniform R5 comparison and native-preset compatibility are separate cohorts. Negative cases do not enter routing coverage.',
                native_scope='One run with each UI preset as shipped; original parameters, algorithm and stopping rules. Not a same-budget ranking.',
                retry_scope='22 sealed retries from the original batch' if same_source else 'No compatible historical results to import.',
                can_import_complex=same_source,
                budget_semantics='Upper limits; backend iterations, finite layouts or candidate exhaustion can stop earlier. No automatic fallback for specified algorithms.',
                machine_ready=False)

def decorate(row,request):
    row.update({k:request[k] for k in ('cohort','case_id','entry_id','process_parameters','negative') if k in request})
    row['record_origin']='new_run'
    return row

def requests(protocol):
    for entry in protocol['entries']:
        task=copy.deepcopy(entry['native_task'])
        if entry['mode']=='network':task=resolve_network_baseline(task)
        from algorithms import options
        algorithm,opts=options(task)
        # Resolve implicit defaults without changing the preset's effective values.
        task['algorithm']=algorithm;task['planner_options']=opts
        if entry['mode']=='network':
            from network_planner import normalize
            normalized_task,_=normalize(task)
            task['network_options']=normalized_task['network_options']
        yield dict(run_id='native_'+entry['id'],cohort='native',phase='native',mode=entry['mode'],
                   scene=entry['id'],case_id=entry['case_id'],entry_id=entry['id'],scene_name=entry['name'],
                   algorithm_label=next(a['label'] for a in protocol['algorithms'] if a['id']==algorithm),
                   process_parameters=entry['native_process'],
                   negative=next(c['negative'] for c in protocol['cases'] if c['id']==entry['case_id']),task=task)
    for case in protocol['cases']:
        for algorithm in protocol['algorithms']:
            task=copy.deepcopy(case['task']);task['algorithm']=algorithm['id']
            yield dict(run_id='uniform_'+case['id']+'_'+algorithm['id'],cohort='uniform',phase='baseline',
                       mode=case['mode'],scene=case['id'],case_id=case['id'],scene_name=case['name'],
                       algorithm_label=algorithm['label'],negative=case['negative'],
                       process_parameters=PROCESS,task=task)

def import_complex(out,protocol):
    if not protocol.get('can_import_complex',False):return []
    old=json.loads((OLD/'summary.json').read_text(encoding='utf-8'))
    imported=[]
    for row0 in old['runs']:
        source=OLD/'runs'/row0['run_id'];raw_task=json.loads((source/'task.json').read_text(encoding='utf-8'))
        identity=geometric_identity(normalized(raw_task,row0['mode']))
        matches=[c for c in protocol['cases'] if c['mode']==row0['mode'] and c['geometry_sha256']==identity]
        assert len(matches)==1,(row0['run_id'],len(matches))
        case=matches[0];row=copy.deepcopy(row0)
        new_id=('uniform_' if row['phase']=='baseline' else 'retry_')+case['id']+'_'+row['requested_algorithm']
        dest=out/'runs'/new_id
        if not dest.exists():shutil.copytree(source,dest)
        row.update(run_id=new_id,cohort='uniform',case_id=case['id'],scene=case['id'],
                   process_parameters=PROCESS,negative=case['negative'],record_origin='sealed_complex_batch',
                   original_run_id=row0['run_id'],original_source=str(source),result_file=new_id+'/result.json')
        old_request=json.loads((source/'request.json').read_text(encoding='utf-8'))
        request={**old_request,**{k:row[k] for k in ('run_id','cohort','case_id','scene','process_parameters','negative')}}
        write(dest/'request.json',request);write(dest/'record.json',row);imported.append(row)
    return imported

_report_mtime=0
def publish(out,protocol,rows,state,current=None):
    global _report_mtime
    summary=dict(protocol=protocol,runs=rows,state=state,updated_at=stamp(),current=current)
    write(out/'summary.json',summary)
    import full_benchmark_report as reports
    modified=(ROOT/'full_benchmark_report.py').stat().st_mtime_ns
    if modified!=_report_mtime:
        importlib.reload(reports);_report_mtime=modified
    reports.generate(summary,out,ROOT/'web/benchmark.html')

def execute(out,request,env):
    folder=out/'runs'/request['run_id'];write(folder/'request.json',request);write(folder/'task.json',request['task'])
    began=time.monotonic()
    with (folder/'worker.log').open('w',encoding='utf-8') as log:
        proc=subprocess.Popen([sys.executable,'-X','utf8',str(Path(__file__).resolve()),'--worker',str(folder)],
                              stdout=log,stderr=subprocess.STDOUT,env=env,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        seconds=request['task'].get('network_options',{}).get('time_limit_s',60)+90 if request['mode']=='network' else 150
        try:proc.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],capture_output=True);proc.wait()
    if (folder/'record.json').exists():row=json.loads((folder/'record.json').read_text(encoding='utf-8'))
    else:
        row={k:v for k,v in request.items() if k!='task'}
        row.update(success=False,status='WORKER_ERROR',termination='worker_timeout_or_crash',elapsed_s=time.monotonic()-began,
                   metrics=None,validation='NOT_RUN',requested_algorithm=request['task']['algorithm'],error='See worker.log')
    decorate(row,request);write(folder/'record.json',row);return row

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--worker',type=Path);ap.add_argument('--output',type=Path,default=DEFAULT)
    ap.add_argument('--resume',action='store_true');ap.add_argument('--report-only',action='store_true');ap.add_argument('--init-only',action='store_true')
    args=ap.parse_args()
    if args.worker:return worker(args.worker)
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True);path=out/'protocol.json'
    if path.exists():
        assert args.resume or args.report_only,'Use --resume or --report-only'
        protocol=json.loads(path.read_text(encoding='utf-8'))
        if not args.report_only:assert protocol['source_sha256']==source_identity(),'Source changed; start a new output cohort.'
        rows=[json.loads(p.read_text(encoding='utf-8')) for p in sorted((out/'runs').glob('*/record.json'))]
    else:
        protocol=make_protocol();write(path,protocol)
        for name in list(protocol['source_sha256'])+['run_full_benchmarks.py']:
            dest=out/'frozen_source'/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,dest)
        for c in protocol['cases']:write(out/'fixtures'/(c['id']+'.json'),c['task'])
        rows=import_complex(out,protocol)
    planned=list(requests(protocol));done={r['run_id'] for r in rows}
    if args.report_only:
        complete=all(r['run_id'] in done for r in planned)
        return publish(out,protocol,rows,'completed' if complete else 'running')
    if args.init_only:return publish(out,protocol,rows,'running')
    env={**os.environ,'PYTHONUTF8':'1','OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1','MKL_NUM_THREADS':'1'}
    for request in planned:
        if request['run_id'] in done:continue
        # Exact input reuse is allowed, but counted separately from actual solver runs.
        effective=normalized(request['task'],request['mode'])
        exact=None
        for old in rows:
            if old.get('cohort')!='uniform' or old.get('phase')!='baseline' or old.get('case_id')!=request['case_id']:continue
            if old.get('requested_algorithm')!=request['task']['algorithm']:continue
            old_raw=json.loads((out/'runs'/old['run_id']/'task.json').read_text(encoding='utf-8'))
            if (digest(normalized(old_raw,old['mode']))==digest(effective)
                and digest(old_raw.get('planner_options'))==digest(request['task'].get('planner_options'))
                and digest(old_raw.get('evaluation'))==digest(request['task'].get('evaluation'))):
                exact=old;break
        if exact:
            folder=out/'runs'/request['run_id'];shutil.copytree(out/'runs'/exact['run_id'],folder)
            row=copy.deepcopy(exact);row.update({k:v for k,v in request.items() if k!='task'})
            row.update(record_origin='exact_input_reuse',reuse_of=exact['run_id'],result_file=folder.name+'/result.json')
            write(folder/'task.json',request['task']);write(folder/'request.json',request);write(folder/'record.json',row)
        else:
            publish(out,protocol,rows,'running',{k:v for k,v in request.items() if k!='task'})
            print('START '+request['run_id']+' '+request['scene_name'],flush=True)
            row=execute(out,request,env)
        rows.append(row);done.add(row['run_id'])
        print('DONE '+json.dumps({k:row.get(k) for k in ('run_id','status','success','elapsed_s','record_origin')},ensure_ascii=False),flush=True)
        publish(out,protocol,rows,'running')
    publish(out,protocol,rows,'completed');print('COMPLETE '+str(out),flush=True)
if __name__=='__main__':main()
