"""Serial, resumable experiment CLI. Human-dependent choices are explicit gates."""
from __future__ import annotations
import argparse,copy,hashlib,json,os,random,sys,time,traceback,zipfile
from pathlib import Path
for _thread_variable in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ.setdefault(_thread_variable,'1')
from review_store import Store,DEFAULT_ROOT,GateError,Conflict,canonical,digest,renderer_hash
from experiment_protocol import PROTOCOL,C0,Q0,scenes,matrix,cost_layers

def source_snapshot(store):
    import runtime_build
    identity=runtime_build.identity();path=store.root/'builds'/(identity['build_id']+'.zip')
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
            for name in runtime_build.HASHES:z.write(runtime_build.ROOT/name,name)
            z.writestr('BUILD_MANIFEST.json',canonical(runtime_build.HASHES))
    return {**identity,'hashes':runtime_build.HASHES,'source_archive':path.name,
        'python':sys.version,'platform':sys.platform,'host':os.environ.get('COMPUTERNAME',os.uname().nodename if hasattr(os,'uname') else ''),
        'logical_cpus':os.cpu_count(),'threads':{k:os.environ.get(k) for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS')}}

def initialize(store):
    existing=store.gate('protocol')
    if existing:return existing
    protocol=store.register_protocol(PROTOCOL);scene_list,witnesses=scenes()
    for scene in scene_list:store.register_scene(scene)
    out=dict(protocol=protocol,scene_manifest=digest(scene_list),scene_ids=[s['scene_id'] for s in scene_list],
        constructive_witnesses={key:store.put(value) for key,value in witnesses.items()},
        holdout_opened=False)
    store.freeze_gate('protocol',out)
    (store.root/'protocol.json').write_bytes(canonical(PROTOCOL))
    (store.root/'scene_manifest.json').write_bytes(canonical(scene_list))
    return out

def import_calibration(store):
    if store.queue('calibration'):return dict(existing=len(store.queue('calibration')))
    protocol=initialize(store)['protocol'];root=Path(__file__).resolve().parent.parent
    from network_planner import normalize,verify_solution
    directories=('fitting_alignment_20260929','template_orthogonal_20260929','placement_v26_20260923','success_optimization_20260929')
    pools={};skipped=[]
    for directory in directories:
        paths=sorted((root/'benchmark_runs'/directory).rglob('result.json'))
        paths+=sorted((root/'benchmark_runs'/directory).glob('*job.json'))
        for path in paths:
            if 'source' in path.parts:continue
            try:
                obj=json.loads(path.read_text('utf-8-sig'));result=obj.get('result',obj)
                if not isinstance(result,dict) or 'input' not in result or 'solutions' not in result:continue
                p,_=normalize(result['input']);p['routing_style']='equipment_axes_90deg'
                candidates=result.get('solutions',[])
                if not candidates:candidates=[result.get('partial') or {}]
                group=digest([p.get('scene'),p['ports']]);pools.setdefault(group,[])
                for solution in candidates[:6]:pools[group].append((path,result,p,solution))
            except (ValueError,KeyError,TypeError) as ex:skipped.append(dict(path=str(path),reason=str(ex)))
    # Round-robin across task geometry; deduplicate exact immutable objects.
    items=[];sources=[];seen=set();groups=sorted(pools);rng=random.Random(20261013);rng.shuffle(groups)
    counts={True:0,False:0}
    while len(items)<24 and any(pools.values()):
        for group in groups:
            if not pools[group] or len(items)>=24:continue
            path,result,p,s= pools[group].pop(0);s=copy.deepcopy(s);eligible=True;reason=None
            try:verify_solution(s,p)
            except Exception as ex:eligible=False;reason='历史诊断样本：'+str(ex)
            # Calibration deliberately includes old rejected and incomplete objects;
            # its ratings never count as a new algorithm comparison.
            if not s.get('tubes'):eligible=False;reason='未交付完整方案；仅确认诊断与显示'
            if counts[eligible]>=(18 if eligible else 6):continue
            key=digest([p['ports'],p.get('scene'),s.get('tubes',[]),s.get('fittings',[])])
            if key in seen:continue
            seen.add(key)
            run=store.begin_run('calibration','historical-'+group[:12],dict(source=str(path.relative_to(root)),
                source_hash=hashlib.sha256(path.read_bytes()).hexdigest(),historical_execution=result.get('execution'),
                current_revalidation=True,comparison_eligible=False))
            rid=store.archive(run,p,s,protocol,eligible,reason)
            store.recommend(run,rid);store.finish_run(run,result)
            if rid not in items:
                items.append(rid);counts[eligible]+=1;sources.append(dict(review_id=rid,path=str(path.relative_to(root)),eligible=eligible))
    if len(items)!=24:raise GateError(f'仅找到{len(items)}份不同历史样本，不能填造24项校准')
    rng.shuffle(items)
    # Begin with a complete object so the first screen exercises the score form.
    eligible_ids={s['review_id'] for s in sources if s['eligible']}
    first=next(i for i,rid in enumerate(items) if rid in eligible_ids);items[0],items[first]=items[first],items[0]
    store.make_queue('calibration',items)
    # Optional same-scene A/B practice is separate from the 24-item gate.
    pairs=[]
    for i,left in enumerate(items):
        a=store.review_body(left)['input']
        for right in items[i+1:]:
            b=store.review_body(right)['input']
            fields=('ports','obstacles','capsules','radius_mm','diameter_mm','min_straight_mm','clearance_mm')
            if (digest({k:a.get(k) for k in fields})==digest({k:b.get(k) for k in fields})
                    and a.get('pipe_clearance_mm',a.get('clearance_mm'))==b.get('pipe_clearance_mm',b.get('clearance_mm'))):
                pairs.append([left,right]);break
        if len(pairs)==4:break
    if pairs:store.make_queue('calibration-ab',pairs)
    receipt=dict(count=24,eligible=counts[True],diagnostics=counts[False],pairs=len(pairs),sources=sources,skipped=skipped,ranking_allowed=False)
    (store.root/'calibration_import_receipt.json').write_bytes(canonical(receipt));return receipt

def stage_specs(store,stage):
    initialize(store)
    with store.connect() as c:scene_list=[json.loads(r[0]) for r in c.execute('SELECT body FROM scenes ORDER BY id')]
    selection=store.gate('selection:'+stage) or {}
    return matrix(stage,scene_list,selection)

def assert_stage_ready(store,stage):
    if not store.gate('calibration'):raise GateError('24项试评及小改边界尚未由用户确认')
    if stage=='B11':
        if not store.gate('completed:G00'):raise GateError('先完成全部负控预检')
    elif stage!='G00' and not store.gate('selection:'+stage):raise GateError('缺少用户冻结的阶段选择')
    if stage.startswith('B5') and not store.gate('final_freeze'):raise GateError('验收配置及分析规则尚未冻结')
    if stage.startswith('B5'):
        from runtime_build import identity
        if store.gate('final_freeze')['build_id']!=identity()['build_id']:raise GateError('代码与最终冻结版本不同；不得打开留出集')

def completed_runs(store,stage):
    with store.connect() as c:rows=c.execute('SELECT * FROM runs WHERE stage=? ORDER BY created',(stage,)).fetchall()
    result={}
    for row in rows:
        meta=json.loads(row['metadata'])
        if row['state'] in ('completed','failed') and meta.get('spec_id'):result[meta['spec_id']]=dict(row)
    return result

def run_stage(store,stage,limit=None):
    assert_stage_ready(store,stage);specs=stage_specs(store,stage)
    import runtime_build
    if runtime_build.changed_files():raise Conflict('源码在运行期间发生改变，请重新启动实验运行器')
    provenance=source_snapshot(store);protocol=initialize(store)['protocol']
    existing=completed_runs(store,stage)
    if any(json.loads(r['metadata']).get('build_id')!=provenance['build_id'] for r in existing.values()):raise Conflict('本阶段已有其他构建结果，请另建研究目录，不能混合统计')
    manifest=dict(stage=stage,build=provenance,specs=specs)
    path=store.root/(stage+'-manifest.json')
    if path.exists() and path.read_bytes()!=canonical(manifest):raise Conflict('阶段矩阵已经冻结')
    path.write_bytes(canonical(manifest))
    if stage.startswith('B5'):store.freeze_gate('holdout_opened',dict(build_id=provenance['build_id'],final_freeze=store.gate('final_freeze')))
    # OS file lock excludes two runners; a process crash releases it automatically.
    lock=open(store.root/'runner.lock','a+b');lock.seek(0);lock.write(b'1');lock.flush();lock.seek(0)
    try:
        if os.name=='nt':
            import msvcrt
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:raise Conflict('另一个串行实验运行器正在工作')
        else:
            import fcntl;fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with store.connect() as c:c.execute("UPDATE runs SET state='interrupted',error='runner stopped before completion',ended=? WHERE state='running' AND stage!='calibration'",(time.time(),))
        from network_planner import solve_network,normalize
        count=0
        for spec in specs:
            if spec['spec_id'] in existing:continue
            if limit is not None and count>=limit:break
            if runtime_build.changed_files():raise Conflict('运行中检测到源码变化；后续任务未启动')
            rid=store.begin_run(stage,spec['scene'],{**spec,**provenance,'archive_cap':None,'streaming_before_128':True})
            started=time.monotonic();accepted=[]
            def sink(solution,p):accepted.append(store.archive(rid,p,solution,protocol))
            try:
                result=solve_network(spec['input'],candidate_sink=sink)
                if result['solutions']:
                    recommended=store.archive(rid,result['input'],result['solutions'][0],protocol);store.recommend(rid,recommended)
                else:
                    p=result['input'];diagnostic=store.archive(rid,p,result.get('partial'),protocol,False,'未交付完整方案；预算内未找到不等于无解')
                    store.recommend(rid,diagnostic)
                result['archive_receipt']=dict(streamed=len(accepted),cap=None,total_wall_ms=round((time.monotonic()-started)*1000,2))
                store.finish_run(rid,result,state='cancelled' if result['termination']=='cancelled' else 'completed')
                receipt=dict(run=rid,spec_id=spec['spec_id'],wall_through_archive_ms=round((time.monotonic()-started)*1000,2),
                    solver_elapsed_ms=result['elapsed_ms'],streamed_candidates=len(accepted),machine_ready=False)
                receipt_dir=store.root/'run_receipts';receipt_dir.mkdir(exist_ok=True)
                (receipt_dir/(rid+'.json')).write_bytes(canonical(receipt))
            except KeyboardInterrupt:
                store.finish_run(rid,error='用户中断，原记录保留；下次重新启动独立运行',state='interrupted');raise
            except Exception as ex:
                expected_negative=False
                if stage=='G00' and spec['scene']=='N03':
                    try:normalize(spec['input'])
                    except ValueError as validation_error:expected_negative='串接不同气路' in str(validation_error)
                store.finish_run(rid,error=str(ex)+'\n'+traceback.format_exc(),
                    state='completed' if expected_negative else 'failed')
            count+=1;print(json.dumps(dict(stage=stage,run=rid,done=len(existing)+count,total=len(specs)),ensure_ascii=False),flush=True)
        complete=len(completed_runs(store,stage))==len(specs)
        if complete:
            if stage=='G00':
                with store.connect() as c:wrong=c.execute("SELECT COUNT(*) FROM runs r JOIN run_solutions rs ON rs.run=r.id JOIN solutions s ON s.review_id=rs.review WHERE r.stage='G00' AND s.eligible=1").fetchone()[0]
                if wrong:raise GateError('负控出现错误接受，后续阶段已阻止')
                if any(r['state']=='failed' for r in completed_runs(store,stage).values()):raise GateError('负控出现意外执行错误，不能当作正确拒绝')
            store.freeze_gate('completed:'+stage,dict(manifest=digest(manifest),runs=len(specs),build_id=provenance['build_id']))
        enqueue_stage(store,stage)
        return dict(stage=stage,complete=complete,completed=len(completed_runs(store,stage)),total=len(specs))
    finally:lock.close()

def enqueue_stage(store,stage):
    if store.queue(stage):return
    if not store.gate('completed:'+stage) or stage=='G00':return
    runs=completed_runs(store,stage);items=[]
    with store.connect() as c:
        for row in runs.values():
            if not json.loads(row['metadata']).get('review_required'):continue
            r=c.execute('SELECT review FROM run_solutions WHERE run=? AND recommended=1',(row['id'],)).fetchone()
            if r:items.append(r[0])
    if items:store.make_queue(stage,items,repeats=True)

def require_reviewed(store,stage):
    if not store.gate('completed:'+stage):raise GateError(stage+'尚未完成计算')
    pending=[q for q in store.queue(stage) if q['status']!='submitted']
    if pending:raise GateError(stage+'尚有未完成或待复核的评分')

def refresh_display(store,batch):
    """New review IDs and empty queue; prior objects/ratings remain immutable."""
    from network_planner import verify_solution
    old=store.queue(batch)
    if not old:raise ValueError('批次不存在')
    if not any(q['status']=='stale' for q in old):raise ValueError('显示版本未变化，无需重新建队列')
    if store.gate('final_freeze'):raise GateError('最终配置已冻结；显示改动需要新的研究协议')
    backup=store.backup();mapping={};items=[]
    with store.connect() as c:rows=[dict(c.execute('SELECT * FROM queue WHERE id=?',(q['id'],)).fetchone()) for q in old]
    for row in rows:
        sides=[]
        for rid in (row['left_id'],row['right_id']):
            if not rid:continue
            if rid not in mapping:
                b=store.review_body(rid);s=b['solution'];s['model']=b['model']
                with store.connect() as c:meta=c.execute('SELECT * FROM solutions WHERE review_id=?',(rid,)).fetchone()
                eligible=bool(meta['eligible']);reason=b.get('diagnosis')
                try:verify_solution(s,b['input'])
                except Exception as ex:eligible=False;reason=str(ex)
                run=store.begin_run('display_revision','preserved_geometry',dict(previous_review=rid,comparison_eligible=False))
                new=store.archive(run,b['input'],s,meta['protocol'],eligible,reason);store.finish_run(run,dict(previous_review=rid,new_review=new))
                mapping[rid]=new
                with store.connect() as c:
                    links=c.execute('SELECT * FROM run_solutions WHERE review=?',(rid,)).fetchall()
                    for link in links:
                        n=c.execute('SELECT COUNT(*) FROM run_solutions WHERE run=?',(link['run'],)).fetchone()[0]
                        c.execute('INSERT OR IGNORE INTO run_solutions VALUES(?,?,?,?,?)',(link['run'],new,n,link['recommended'],link['candidate_hash']))
                        if link['recommended']:c.execute('UPDATE run_solutions SET recommended=0 WHERE run=? AND review=?',(link['run'],rid))
            sides.append(mapping[rid])
        items.append(sides)
    new_batch=batch+'@'+str(time.time_ns());store.make_queue(new_batch,items)
    with store.connect() as c:
        new_rows=c.execute('SELECT * FROM queue WHERE batch=? ORDER BY ordinal',(new_batch,)).fetchall()
        qmap={old['id']:new['id'] for old,new in zip(rows,new_rows)}
        for row,new in zip(rows,new_rows):
            c.execute('UPDATE queue SET active=0 WHERE id=?',(row['id'],))
            c.execute('UPDATE queue SET base_batch=?,repeat_of=? WHERE id=?',(batch,qmap.get(row['repeat_of']),new['id']))
    return dict(batch=batch,count=len(items),backup=str(backup),ratings_copied=0,review_mapping=mapping)

def freeze_selection(store,stage,selection):
    requirements={'B12':'B11','B30':'B12','B40':'B30','B41':'B40','B42':'B41','B51':'B42','B52':'B51'}
    if stage not in requirements:raise ValueError('阶段不接受选择配置')
    require_reviewed(store,requirements[stage])
    if stage=='B30':
        if not store.gate('pool:B20') or any(q['status']!='submitted' for q in store.queue('B20')):raise GateError('代价候选池尚未评完')
        from evaluation import config
        if not any(config(cost)==config(C0) for cost in selection.get('costs',[])):raise ValueError('重新规划对比必须保留C0基线')
    if stage=='B51':
        configs=selection.get('final_configs',[])
        if not configs or configs[0]!={'name':'baseline','algorithm':'templates','cost':C0,'params':Q0}:raise ValueError('第一个验收配置必须为模板+C0+Q0基线')
        if not selection.get('analysis_rules') or not selection.get('selection_reason'):raise ValueError('请填写冻结的分析规则和人工选择理由')
    if stage=='B52':
        frozen=store.gate('final_freeze')
        if not frozen or selection.get('final_configs')!=frozen['selection']['final_configs']:
            raise GateError('预算曲线必须沿用留出验收前冻结的全部配置，不能看过留出结果后换方案')
    # Validate before persisting an immutable gate.
    with store.connect() as c:scene_list=[json.loads(r[0]) for r in c.execute('SELECT body FROM scenes ORDER BY id')]
    specs=matrix(stage,scene_list,selection)
    from network_planner import normalize
    for spec in specs:normalize(spec['input'])
    if stage=='B40' and not selection.get('fixed_layout_source'):raise ValueError('请记录固定布局的独立来源')
    if not selection.get('selection_reason'):raise ValueError('请记录用户选择理由')
    store.freeze_gate('selection:'+stage,selection)
    if stage=='B51':
        from runtime_build import identity
        store.freeze_gate('final_freeze',dict(selection=selection,renderer=renderer_hash(),manifest=digest(specs),protocol=initialize(store)['protocol'],**identity()))
    return dict(frozen=True,stage=stage,runs=len(specs))

def make_pair_queue(store,batch,pairs):
    """Explicit analyst-defined comparisons; never choose by human scores."""
    if not isinstance(batch,str) or not batch.endswith('-ab') or batch.startswith('calibration'):
        raise ValueError('正式A/B批次名需以-ab结尾，且不能使用校准批次名')
    if not isinstance(pairs,list) or not pairs or any(not isinstance(p,list) or len(p)!=2 or p[0]==p[1] for p in pairs):
        raise ValueError('比较文件需为非空的两两评审ID列表，每对包含两个不同方案')
    if not store.gate('calibration'):raise GateError('请先完成24项校准')
    with store.connect() as c:
        for pair in pairs:
            for rid in pair:
                row=c.execute('SELECT s.eligible,s.renderer_hash,r.stage,r.scene FROM solutions s JOIN run_solutions rs ON rs.review=s.review_id JOIN runs r ON r.id=rs.run WHERE s.review_id=? AND r.stage NOT IN (\'calibration\',\'display_revision\') LIMIT 1',(rid,)).fetchone()
                if not row or not row['eligible'] or row['renderer_hash']!=renderer_hash():raise ValueError('正式A/B只接受当前版本、完整且来自正式运行的方案')
                if not store.gate('completed:'+row['stage']):raise GateError('比较来源批次尚未完成')
    count=store.make_queue(batch,pairs,repeats=True)
    return dict(batch=batch,initial_pairs=len(pairs),presentations=count,selection_rule='explicit pair file; randomized sides; no automatic quality choice')

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--root',default=str(DEFAULT_ROOT))
    subs=ap.add_subparsers(dest='action',required=True)
    for name in ('init','calibration','status','pool','analyze','backup'):subs.add_parser(name)
    for name in ('plan','run'):
        sub=subs.add_parser(name);sub.add_argument('stage');sub.add_argument('--limit',type=int)
    sub=subs.add_parser('freeze-selection');sub.add_argument('stage');sub.add_argument('file')
    sub=subs.add_parser('restore');sub.add_argument('backup');sub.add_argument('destination')
    sub=subs.add_parser('refresh-display');sub.add_argument('batch')
    sub=subs.add_parser('pair-queue');sub.add_argument('batch');sub.add_argument('file')
    args=ap.parse_args();store=Store(args.root)
    if args.action=='init':out=initialize(store)
    elif args.action=='calibration':out=import_calibration(store)
    elif args.action=='status':
        with store.connect() as c:out=dict(runs=[dict(x) for x in c.execute('SELECT stage,state,COUNT(*) n FROM runs GROUP BY stage,state')],gates=[x[0] for x in c.execute('SELECT name FROM gates')],queue=store.queue())
    elif args.action=='plan':
        specs=stage_specs(store,args.stage);out=dict(stage=args.stage,count=len(specs),budget_hours=sum(s['budget'] for s in specs)/3600,manifest_hash=digest(specs),execution_started=False)
        (store.root/(args.stage+'-planned.json')).write_bytes(canonical(specs))
    elif args.action=='run':out=run_stage(store,args.stage,args.limit)
    elif args.action=='freeze-selection':out=freeze_selection(store,args.stage,json.loads(Path(args.file).read_text('utf-8-sig')))
    elif args.action=='backup':out=dict(path=str(store.backup()))
    elif args.action=='restore':out=dict(path=str(Store.restore(args.backup,args.destination).root))
    elif args.action=='refresh-display':out=refresh_display(store,args.batch)
    elif args.action=='pair-queue':out=make_pair_queue(store,args.batch,json.loads(Path(args.file).read_text('utf-8-sig')))
    elif args.action=='pool':
        from experiment_analysis import build_pool
        out=build_pool(store)
    else:
        from experiment_analysis import report
        out=report(store);(store.root/'analysis.json').write_bytes(canonical(out))
    print(json.dumps(out,ensure_ascii=False,indent=2))

if __name__=='__main__':
    try:main()
    except (ValueError,KeyError) as ex:print(str(ex),file=sys.stderr);sys.exit(2)
