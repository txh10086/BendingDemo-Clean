"""Serial, resumable paired-scene assessment with independent geometry checks."""
from __future__ import annotations
import argparse, copy, csv, datetime, hashlib, io, json, os, platform, subprocess, sys, time, traceback, zipfile
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parent
SOURCE_FILES=['planner.py','algorithms.py','grid_planners.py','tube_lattice.py','tube_astar.py','graph_search.py','search_cost.py','tube_optimization.py',
              'network_planner.py','layout_search.py','fittings.py','collision.py','evaluation.py','planning_control.py',
              'scenes.py','actuator_networks.py','complex_scenes.py','network_examples.py',
              'native/planner_worker.exe','native/bin/planner_worker.exe','native/worker.cpp','sources.lock.json',
              'run_complex_benchmarks.py']
def stamp(): return datetime.datetime.now().astimezone().isoformat()
def digest(obj): return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def write(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.writing')
    temp.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    temp.replace(path)
def source_identity():
    return {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in SOURCE_FILES if (ROOT/name).is_file()}
def geometric_identity(p):
    obj={k:v for k,v in p.items() if k not in ('name','algorithm','planner_options','evaluation','network_options','search_reference')}
    if 'network_options' in p:
        obj['layout_geometry']={k:v for k,v in p['network_options'].items()
              if k not in ('time_limit_s','max_layouts','beam_width','stop_after_first_solution','layout_strategy','effort_policy')}
    return digest(obj)
def failure_summary(result,mode):
    if mode=='single':
        reasons={k:v.get('count',0) for k,v in result.get('rejections',{}).items()}
        attempts=result.get('execution',{}).get('attempts',[])
    else:
        reasons=result.get('failures',{})
        attempts=[a for l in result.get('execution',{}).get('attempts',[])
                  for f in l.get('failed_connections',[]) for a in f.get('backend_attempts',[])]
    backend=Counter(a.get('termination',a.get('planner_status','')) for a in attempts)
    return dict(geometry=reasons,backend=dict(backend))

def worker(folder):
    from planner import solve,validate,fillet,csv_program
    from network_planner import solve_network,normalize,verify_solution
    from network_jobs import export_zip
    from evaluation import config,reference,rank
    request=json.loads((folder/'request.json').read_text(encoding='utf-8'))
    task=request['task'];mode=request['mode']
    row={k:v for k,v in request.items() if k!='task'}
    row.update(started_at=stamp(),requested_algorithm=task['algorithm'],success=False,
               budget_s=task['network_options']['time_limit_s'] if mode=='network' else task['planner_options']['time_limit_s'],
               pipe_search_s=task['planner_options']['time_limit_s'],seed=task['planner_options']['seed'],
               metrics=None,validation='NOT_RUN',result_file=str(folder.name)+'/result.json')
    began=time.perf_counter();last_progress=0.
    def progress(data):
        nonlocal last_progress
        now=time.perf_counter()
        if now-last_progress>.7:
            write(folder/'progress.json',data);last_progress=now
    try:
        # Warm only the common imports/validation. Solver elapsed excludes export and recheck.
        p=validate(task) if mode=='single' else normalize(task)[0]
        row['geometry_sha256']=geometric_identity(p)
        result=solve(task) if mode=='single' else solve_network(task,progress=progress)
        row.update(status=result['status'],termination=result.get('termination','finished'),
                   elapsed_s=result['elapsed_ms']/1000,
                   candidate_count=result.get('valid_candidate_count',result.get('solution_count',0)),
                   input_sha256=result['input_sha256'],
                   evaluation_reference=result['evaluation_reference'],
                   diagnostics=failure_summary(result,mode))
        candidates=result['candidates'] if mode=='single' else result['solutions']
        row['success']=bool(candidates)
        verify_start=time.perf_counter()
        if mode=='single':
            for c in candidates:
                checked=fillet(c['vertices'],validate(result['input']))
                assert len(checked['rows'])==len(c['rows'])
                assert all(abs(a[k]-b[k])<1e-6 for a,b in zip(checked['rows'],c['rows'])
                           for k in ('Y_mm','B_deg','C_deg','R_mm'))
            row['actual_algorithms']={result['execution']['actual_algorithm']:1}
            row['fallback_used']=result['execution'].get('fallback_used',False)
            row['completed_tubes']=1 if candidates else 0;row['required_tubes']=1
            if candidates:(folder/'YBC.csv').write_text(csv_program(candidates[0]),encoding='utf-8-sig')
        else:
            normalized=normalize(result['input'])[0]
            for s in candidates:
                assert verify_solution(copy.deepcopy(s),normalized)
                assert abs(sum(t['developed_length_mm'] for t in s['tubes'])-s['metrics']['length_mm'])<1e-5
                assert len(s['bom'])==s['metrics']['fitting_count']
            partial=result.get('partial') or {}
            tubes=candidates[0]['tubes'] if candidates else partial.get('tubes',[])
            row['actual_algorithms']=dict(Counter(t['execution']['actual_algorithm'] for t in tubes))
            row['fallback_used']=any(t['execution'].get('fallback_used',False) for t in tubes)
            row['completed_tubes']=len(tubes)
            row['required_tubes']=len(candidates[0]['connections']) if candidates else len(partial.get('connections',[]))
            row['unconnected_ports']=result.get('unconnected_ports',[])
            row['missing_connections']=partial.get('missing_connections',[])
            if candidates:
                data=export_zip(result)
                with zipfile.ZipFile(io.BytesIO(data)) as z:assert z.testzip() is None
                (folder/'network.zip').write_bytes(data)
        row['validation']='PASS' if candidates else 'NO_VALID_RESULT'
        row['verification_s']=round(time.perf_counter()-verify_start,4)
        if candidates:
            c=candidates[0]
            row['metrics']=c['metrics'];row['score']=c.get('evaluation',{}).get('score')
            row['preferences']={}
            for profile in ('balanced','material','bends','fittings','angles'):
                selected=rank(copy.deepcopy(candidates),config({'profile':profile}),result['evaluation_reference'])[0]
                row['preferences'][profile]={'candidate':selected['id'],'metrics':selected['metrics'],'score':selected['evaluation']['score']}
            tubes=[c] if mode=='single' else c['tubes']
            row['max_ybc_error_mm']=max(t['roundtrip_position_error_mm'] for t in tubes)
            row['preview']=[dict(group=t.get('group','single'),points=t['points']) for t in tubes]
        write(folder/'result.json',result)
    except Exception as ex:
        row.update(status='EXECUTION_ERROR',termination='exception',success=False,
                   error=type(ex).__name__+': '+str(ex),elapsed_s=round(time.perf_counter()-began,4))
        write(folder/'error.json',dict(error=row['error'],traceback=traceback.format_exc()))
    row['worker_total_s']=round(time.perf_counter()-began,4);row['finished_at']=stamp()
    write(folder/'record.json',row)
    print(json.dumps({k:row.get(k) for k in ('run_id','status','termination','elapsed_s','success','error')},ensure_ascii=False),flush=True)

def build_protocol(out,args):
    from algorithms import catalog
    from complex_scenes import single_examples,network_examples
    import importlib.metadata
    cases=[]
    for mode,tasks in [('single',single_examples()),('network',network_examples())]:
        for i,t in enumerate(tasks,1):
            cases.append(dict(mode=mode,scene=i,name=t['name'],task=t,fixture_sha256=digest(t)))
    versions={k:importlib.metadata.version(k) for k in ('numpy','scipy','networkx','pathfinding3d')}
    return dict(schema='complex-benchmark/1.0',created_at=stamp(),state='running',
        scope='Single-seed scenario coverage, not a random-trial success probability or a global optimum claim',
        modes=['single','network'],scene_count=3,seed=args.seed,
        process_parameters=dict(diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2),
        endpoint_parameters='Device insertion 12 mm and minimum connection straight 25 mm remain fitting constraints',
        baseline=dict(single_search_s=10,network_wall_s=300,network_pipe_search_s=2,
                      max_iterations=100000,grid_step_mm=25,attempts=4,max_layouts=12,beam_width=3),
        retry=dict(single_search_s=20,network_wall_s=600,network_pipe_search_s=5,
                   geometry_and_seed_unchanged=True),
        stopping='Network: first independently geometry-checked complete solution. Single: backend budget, then common ranking.',
        concurrency='One benchmark solver process at a time; common libraries warmed per worker. No cross-request roadmap cache.',
        timing='elapsed_s includes solver adaptation and checks; independent recheck/export is reported separately. Wall-clock and PRM internal scheduling can change results.',
        warmup='Common module imports and input normalization precede timed solver call; backend-specific initialization is included.',
        algorithms=catalog(),cases=cases,source_sha256=source_identity(),
        environment=dict(platform=platform.platform(),python=sys.version,cpu=platform.processor(),logical_cpus=os.cpu_count(),
                         versions=versions,native_threads={'OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1','MKL_NUM_THREADS':'1'}),
        geometry_scope='Finished-tube geometry / network assembly verification only',machine_ready=False)

def report(out,protocol,rows,state,current=None):
    from benchmark_report import generate_report
    record=dict(protocol=protocol,state=state,current=current,updated_at=stamp(),runs=rows)
    write(out/'summary.json',record)
    fields=['run_id','phase','mode','scene','algorithm_label','requested_algorithm','success','status','termination',
            'elapsed_s','budget_s','pipe_search_s','seed','candidate_count','completed_tubes','required_tubes',
            'length_mm','bend_count','large_c_count','large_c_excess_deg','max_c_deg','large_b_count',
            'large_b_excess_deg','total_b_deg','max_b_deg','fitting_count','connection_count','tube_count',
            'min_clearance_mm','straight_margin_mm','score','max_ybc_error_mm','validation','input_sha256','geometry_sha256']
    with (out/'summary.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fields,extrasaction='ignore');writer.writeheader()
        for row in rows:writer.writerow({**row,**(row.get('metrics') or {})})
    generate_report(record,out,ROOT/'web'/'benchmark.html')

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--worker',type=Path)
    ap.add_argument('--output',type=Path,default=ROOT.parent/'benchmark_runs'/'complex_20260917')
    ap.add_argument('--seed',type=int,default=17)
    ap.add_argument('--resume',action='store_true')
    ap.add_argument('--no-retry',action='store_true')
    ap.add_argument('--report-only',action='store_true')
    ap.add_argument('--algorithms',default='all')
    ap.add_argument('--modes',default='single,network')
    ap.add_argument('--scenes',default='1,2,3')
    args=ap.parse_args()
    if args.worker:return worker(args.worker)
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    protocol_path=out/'protocol.json'
    if protocol_path.exists():
        if not(args.resume or args.report_only):ap.error('Existing run: use --resume or a new --output')
        protocol=json.loads(protocol_path.read_text(encoding='utf-8'))
        if not args.report_only and protocol['source_sha256']!=source_identity():
            ap.error('Frozen solver sources changed; use a new output folder for a different experiment.')
    else:
        protocol=build_protocol(out,args);write(protocol_path,protocol)
        frozen=out/'frozen_source'
        for name in protocol['source_sha256']:
            dest=frozen/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes((ROOT/name).read_bytes())
        for case in protocol['cases']:write(out/'fixtures'/f"{case['mode']}_{case['scene']}.json",case['task'])
    rows=[json.loads(p.read_text(encoding='utf-8')) for p in sorted((out/'runs').glob('*/record.json'))]
    if args.report_only:return report(out,protocol,rows,'completed')
    chosen={a['id'] for a in protocol['algorithms']} if args.algorithms=='all' else set(args.algorithms.split(','))
    cases=[c for c in protocol['cases'] if c['mode'] in args.modes.split(',') and str(c['scene']) in args.scenes.split(',')]
    env={**os.environ,'PYTHONUTF8':'1','OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1','MKL_NUM_THREADS':'1'}
    report(out,protocol,rows,'running')
    for phase in ('baseline','retry'):
        if phase=='retry' and args.no_retry:break
        for case in cases:
            for algorithm in protocol['algorithms']:
                if algorithm['id'] not in chosen:continue
                run_id=f"{phase}_{case['mode']}_{case['scene']}_{algorithm['id']}"
                if any(r['run_id']==run_id for r in rows):continue
                previous=next((r for r in rows if r['mode']==case['mode'] and r['scene']==case['scene']
                               and r['requested_algorithm']==algorithm['id'] and r['phase']=='baseline'),None)
                if phase=='retry':
                    if not previous or previous['success']:continue
                    # Exhausted deterministic template enumeration cannot use extra seconds.
                    if algorithm['id']=='templates' and previous.get('termination')=='finished':continue
                task=copy.deepcopy(case['task']);task['algorithm']=algorithm['id'];task['planner_options']['seed']=protocol['seed']
                if phase=='retry':
                    task['planner_options']['time_limit_s']=20 if case['mode']=='single' else 5
                    if case['mode']=='network':task['network_options']['time_limit_s']=600
                request=dict(run_id=run_id,phase=phase,mode=case['mode'],scene=case['scene'],scene_name=case['name'],
                             algorithm_label=algorithm['label'],task=task)
                folder=out/'runs'/run_id;write(folder/'request.json',request);write(folder/'task.json',task)
                report(out,protocol,rows,'running',dict(run_id=run_id,started_at=stamp()))
                print('START '+run_id,flush=True)
                started=time.monotonic()
                with (folder/'worker.log').open('w',encoding='utf-8') as log:
                    proc=subprocess.Popen([sys.executable,'-X','utf8',str(Path(__file__).resolve()),'--worker',str(folder)],
                                          stdout=log,stderr=subprocess.STDOUT,env=env,
                                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    timeout=(task['network_options']['time_limit_s']+90) if case['mode']=='network' else 150
                    try:proc.wait(timeout=timeout)
                    except subprocess.TimeoutExpired:
                        if os.name=='nt':
                            subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],capture_output=True)
                        else:proc.kill()
                        proc.wait()
                if not (folder/'record.json').exists():
                    row={k:v for k,v in request.items() if k!='task'}
                    row.update(requested_algorithm=algorithm['id'],success=False,status='WORKER_ERROR',
                               termination='worker_timeout_or_crash',elapsed_s=time.monotonic()-started,
                               seed=protocol['seed'],metrics=None,validation='NOT_RUN',
                               budget_s=task.get('network_options',task['planner_options'])['time_limit_s'],
                               error='See worker.log',returncode=proc.returncode)
                    write(folder/'record.json',row)
                row=json.loads((folder/'record.json').read_text(encoding='utf-8'))
                # Across algorithms and budget stages, geometric inputs/reference must match.
                for old in rows:
                    if old['mode']==row['mode'] and old['scene']==row['scene'] and row.get('geometry_sha256') and old.get('geometry_sha256'):
                        assert row['geometry_sha256']==old['geometry_sha256'],'Geometry changed between algorithms'
                        if row.get('evaluation_reference') and old.get('evaluation_reference'):
                            assert row['evaluation_reference']==old['evaluation_reference'],'Evaluation baseline changed'
                rows.append(row);report(out,protocol,rows,'running')
                print('DONE '+json.dumps({k:row.get(k) for k in ('run_id','success','status','elapsed_s','completed_tubes','required_tubes')},ensure_ascii=False),flush=True)
    report(out,protocol,rows,'completed')
    print('COMPLETE '+str(out),flush=True)

if __name__=='__main__':main()
