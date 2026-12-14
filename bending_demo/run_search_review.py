"""Serial frozen-source ablations; retains every input, result and failed run."""
import argparse,copy,csv,datetime,hashlib,json,os,platform,shutil,subprocess,sys,time,traceback
from pathlib import Path

ROOT=Path(__file__).resolve().parent

def write(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def freeze(dest):
    dest.mkdir(parents=True)
    paths=list(ROOT.glob('*.py'))+list((ROOT/'assets/actuator').glob('*.json'))+[ROOT/'sources.lock.json',ROOT/'native/worker.cpp',ROOT/'native/bin/planner_worker.exe']
    for src in paths:
        target=dest/src.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,target)
    return {str(p.relative_to(dest)):sha(p) for p in dest.rglob('*') if p.is_file()}

def requests():
    from planner import EXAMPLES
    from test_network import simple
    from test_layout_feedback import placement_fixture
    from actuator_networks import clean_examples
    for seed in (7,17):
        for index in (0,2,3,5):
            for algorithm in ('astar','state_lattice'):
                base=copy.deepcopy(EXAMPLES[index]);base.pop('centerline',None)
                base.update(algorithm=algorithm,evaluation={'profile':'balanced'},
                    planner_options=dict(seed=seed,time_limit_s=2,max_iterations=6000,attempts=1))
                for variant in ('legacy','aligned','pruned'):
                    task=copy.deepcopy(base)
                    if variant!='legacy':task['planner_options'].update(search_pruning=variant=='pruned',max_search_work=10000000)
                    yield dict(id=f'single_{index}_{algorithm}_{seed}_{variant}',group=f'single_{index}_{algorithm}_{seed}',
                        case=base['name'],mode='single',variant=variant,seed=seed,task=task)
        tasks=[('fixed',simple()),('placement',placement_fixture()),('clean3',clean_examples()[0]),('clean7',clean_examples()[1])]
        for case,base in tasks:
            base=copy.deepcopy(base);base['algorithm']='astar' if case=='fixed' else 'templates'
            base['planner_options']=dict(seed=seed,time_limit_s=1,max_iterations=6000,attempts=1)
            base['network_options'].update(layout_strategy='feedback',time_limit_s=8,max_layouts=12,beam_width=1,stop_after_first_solution=False)
            for variant in ('legacy','fixed','adaptive'):
                task=copy.deepcopy(base)
                if variant!='legacy':task['network_options']['effort_policy']=variant
                yield dict(id=f'network_{case}_{seed}_{variant}',group=f'network_{case}_{seed}',
                    case=base.get('name',case),mode='network',variant=variant,seed=seed,task=task)

def worker(folder,source):
    sys.path.insert(0,str(source))
    from planner import solve,validate,fillet,csv_program
    from network_planner import solve_network,normalize,verify_solution
    req=json.loads((folder/'request.json').read_text(encoding='utf-8'))
    row={k:v for k,v in req.items() if k!='task'};start=time.perf_counter()
    try:
        # Warm imports/normalization consistently; solve's elapsed excludes export.
        normalize(req['task']) if req['mode']=='network' else validate(req['task'])
        r=solve_network(req['task']) if req['mode']=='network' else solve(req['task'])
        write(folder/'result.json',r)
        candidates=r.get('solutions',r.get('candidates',[]))
        p=normalize(r['input'])[0] if req['mode']=='network' else validate(r['input'])
        for c in candidates:
            if req['mode']=='network':verify_solution(copy.deepcopy(c),p)
            else:
                check=fillet(c['vertices'],p)
                assert len(check['rows'])==len(c['rows'])
                assert all(abs(a[k]-b[k])<1e-6 for a,b in zip(check['rows'],c['rows']) for k in ('Y_mm','B_deg','C_deg','R_mm'))
        best=candidates[0] if candidates else None
        if best:
            for i,c in enumerate(best['tubes'] if req['mode']=='network' else [best]):
                (folder/f'pipe_{i+1:02d}_YBC.csv').write_text(csv_program(c),encoding='utf-8-sig')
        attempts=r['execution'].get('attempts',[])
        row.update(status=r['status'],success=bool(best),validation='PASS' if best else 'NO_COMPLETE_RESULT',
            elapsed_s=r['elapsed_ms']/1000,first_complete_ms=r['execution'].get('first_complete_ms',attempts[0].get('first_solution_ms') if attempts else None),
            score=best.get('evaluation',{}).get('score',best['score'] if 'score' in best else None) if best else None,
            metrics=best['metrics'] if best else None,profile=r['execution'].get('profile',{}),
            search=attempts if req['mode']=='single' else [],
            reduced_layouts=sum(a.get('effort_factor',1)<1 for a in attempts) if req['mode']=='network' else 0,
            attempted_layouts=len(attempts) if req['mode']=='network' else None,
            termination=r.get('termination',(attempts[0].get('termination') if attempts else None)),
            failure=r.get('failures',r.get('rejections',{})),machine_ready=r['machine_ready'])
    except Exception:
        row.update(status='EXECUTION_ERROR',success=False,error=traceback.format_exc(),elapsed_s=time.perf_counter()-start)
        write(folder/'error.json',row)
    write(folder/'record.json',row)

def report(out,protocol):
    rows=[json.loads(p.read_text(encoding='utf-8')) for p in sorted((out/'runs').glob('*/record.json'))]
    summary=[]
    for mode in ('single','network'):
        variants=('legacy','aligned','pruned') if mode=='single' else ('legacy','fixed','adaptive')
        for variant in variants:
            values=[r for r in rows if r['mode']==mode and r['variant']==variant]
            summary.append(dict(mode=mode,variant=variant,runs=len(values),success=sum(r.get('success',False) for r in values),
                total_s=sum(r['elapsed_s'] for r in values),errors=sum(r['status']=='EXECUTION_ERROR' for r in values)))
    pairs=[]
    for group in sorted({r['group'] for r in rows}):
        entries={r['variant']:r for r in rows if r['group']==group}
        comparisons=(('legacy','aligned'),('aligned','pruned')) if group.startswith('single') else (('legacy','fixed'),('fixed','adaptive'))
        for a,b in comparisons:
            if a not in entries or b not in entries:continue
            x,y=entries[a],entries[b];both=x['success'] and y['success']
            pairs.append(dict(group=group,before=a,after=b,before_success=x['success'],after_success=y['success'],
                before_s=x['elapsed_s'],after_s=y['elapsed_s'],score_change=y['score']-x['score'] if both else None))
    complete=len(rows)==len(protocol['requests'])
    write(out/'summary.json',dict(complete=complete,summary=summary,pairs=pairs,runs=rows,machine_ready=False))
    fields=['id','mode','variant','status','success','elapsed_s','first_complete_ms','score','termination','reduced_layouts']
    with (out/'summary.csv').open('w',encoding='utf-8-sig',newline='') as file:
        writer=csv.DictWriter(file,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    lines=['# 搜索代价、剪枝与预算控制对照','',f'完成 {len(rows)}/{len(protocol["requests"])} 项。所有有效结果重新经过公共几何校验，逐管 YBC 已导出。','',
        '同组使用相同几何、评价、种子及墙钟预算。单管为 2 秒、6000 次展开；整网为 8 秒、12 个布局、beam=1。种子为 7、17，串行运行。',
        'legacy 是本轮改动前冻结源码；aligned 使用统一计价、平面状态、新搜索内核和转弯下界，但关闭上界剪枝；pruned 只打开上界剪枝。legacy→aligned 是组合改动对照，不能单独归因于计价或启发式。单管阶段提高工作量上限避免与剪枝实验混杂。',
        '整网 fixed 使用统一计价/归一化和固定预算份额；adaptive 只增加无改善工作量反馈。网络 legacy 对照包含计价与候选排序口径变化，不能归因于某一个剪枝。',
        '失败不代表无解。两个种子不足以建立普遍算法排名；墙钟截断会受负载影响。C-HD 仅提供思路参考，本实现没有继承其复杂度或形式证明。','',
        '| 模式 | 版本 | 完整解 / 项数 | 累计求解秒数 | 执行错误 |','|---|---|---:|---:|---:|']
    for s in summary:lines.append(f'| {s["mode"]} | {s["variant"]} | {s["success"]}/{s["runs"]} | {s["total_s"]:.3f} | {s["errors"]} |')
    lines+=['','## 逐项结果','','| 记录 | 状态 | 秒数 | 得分 | 预算缩减布局数 |','|---|---|---:|---:|---:|']
    for r in rows:
        score='—' if r.get('score') is None else f'{r["score"]:.6f}'
        lines.append(f'| {r["id"]} | {r["status"]} | {r["elapsed_s"]:.3f} | {score} | {r.get("reduced_layouts",0)} |')
    lines+=['','协议、输入、源码快照、逐项结果和失败保存在本目录。统计中的几何通过仍为 machine_ready=false。']
    (out/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return rows

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path);parser.add_argument('--baseline',type=Path)
    parser.add_argument('--worker',type=Path);parser.add_argument('--source',type=Path);args=parser.parse_args()
    if args.worker:return worker(args.worker.resolve(),args.source.resolve())
    out=args.output.resolve()
    if out.exists():raise SystemExit('Choose a new output directory; prior results are immutable')
    out.mkdir(parents=True);hashes=freeze(out/'source')
    reqs=list(requests());protocol=dict(created=datetime.datetime.now().astimezone().isoformat(),requests=reqs,
        source_hashes=hashes,baseline=str(args.baseline.resolve()),
        baseline_hashes={str(p.relative_to(args.baseline)):sha(p) for p in args.baseline.rglob('*') if p.is_file() and p.suffix in ('.py','.json','.cpp','.exe')},
        environment=dict(python=sys.version,platform=platform.platform(),parallel_runs=1),machine_ready=False)
    write(out/'protocol.json',protocol)
    env=os.environ.copy();env.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',PYTHONDONTWRITEBYTECODE='1')
    for req in reqs:
        folder=out/'runs'/req['id'];write(folder/'request.json',req)
        source=args.baseline.resolve() if req['variant']=='legacy' else out/'source'
        print('START '+req['id'],flush=True)
        started=time.perf_counter()
        try:
            completed=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--worker',str(folder),'--source',str(source)],
                cwd=ROOT.parent,env=env,capture_output=True,text=True,timeout=45)
            (folder/'worker.log').write_text(completed.stdout+'\n'+completed.stderr,encoding='utf-8')
            if completed.returncode:raise RuntimeError(completed.stderr[-1500:])
        except Exception:
            write(folder/'record.json',{k:v for k,v in req.items() if k!='task'}|dict(status='EXECUTION_ERROR',success=False,elapsed_s=time.perf_counter()-started,error=traceback.format_exc()))
        row=json.loads((folder/'record.json').read_text(encoding='utf-8'))
        print('DONE '+json.dumps({k:row.get(k) for k in ('id','status','elapsed_s','score')},ensure_ascii=True),flush=True)
        if row['status']=='EXECUTION_ERROR':
            report(out,protocol)
            raise SystemExit('Execution error retained; repair before starting a fresh run')
    report(out,protocol)
    print('COMPLETE '+str(out),flush=True)

if __name__=='__main__':main()
