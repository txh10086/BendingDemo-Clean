"""Local, bounded background jobs and reproducible per-piece exports."""
import copy,csv,io,json,threading,time,uuid,zipfile
import os,traceback,logging
from storage_io import atomic_write,STORAGE_ERRORS,storage_message
from pathlib import Path
from runtime_build import identity
from data_transfer import pack,unpack
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from evaluation import config,rank,tube_metrics,aggregate,frontier
from network_planner import normalize,solve_network,network_metrics

class JobManager:
    def __init__(self,workers=2,storage=None,cache_limit=24):
        self.cache_limit=max(1,int(cache_limit))
        self.pool=ThreadPoolExecutor(max_workers=workers,thread_name_prefix='tube-network')
        self.lock=threading.RLock();self.jobs=OrderedDict()
        self.storage=Path(storage) if storage else None
        if self.storage:self.storage.mkdir(parents=True,exist_ok=True)
    def _encode(self,j):
        value={k:v for k,v in j.items() if k not in ('event','future','result','preview')}
        value['storage_version']='network-job-storage/2.0'
        value['data']=pack({k:j[k] for k in ('result','preview') if k in j})
        value.pop('persistence_error',None);value['persisted']=True
        return json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf-8')
    def _save(self,j):
        if not self.storage:return
        atomic_write(self.storage/(j['id']+'.json'),self._encode(j))
        j['persisted']=True;j.pop('persistence_error',None)
    def _persist_bytes(self,id_,raw):
        # Disk writes stay outside the job lock. Memory status is updated after the write.
        if not self.storage:return
        path=self.storage/(id_+'.json')
        try:atomic_write(path,raw)
        except STORAGE_ERRORS as ex:
            with self.lock:
                job=self.jobs.get(id_)
                if job is not None:job.update(persisted=False,persistence_error=storage_message(ex)+' 本次计算结果仅在当前服务内存中，请先导出，暂勿停止服务。')
            logging.exception('Could not persist network job %s',id_);return
        with self.lock:
            job=self.jobs.get(id_)
            if job is not None:job.update(persisted=True);job.pop('persistence_error',None)
    def _save_finished(self,j):
        try:self._save(j)
        except STORAGE_ERRORS as ex:
            j.update(persisted=False,persistence_error=storage_message(ex)+' 本次计算结果仅在当前服务内存中，请先导出，暂勿停止服务。')
            logging.exception('Could not persist network job %s',j['id'])
    def _load(self,id_):
        if id_ not in self.jobs and self.storage and len(id_)==32 and all(c in '0123456789abcdef' for c in id_):
            path=self.storage/(id_+'.json')
            if path.is_file():
                j=json.loads(path.read_text(encoding='utf-8'))
                if j.pop('storage_version',None)=='network-job-storage/2.0':
                    j.update(unpack(j.pop('data')))
                j['event']=threading.Event()
                if j['state'] in ('queued','running'):
                    j.update(state='interrupted',error='服务重启前任务未完成；已保留原始输入，可重新导入。')
                self.jobs[id_]=j
        return self.jobs[id_]
    def _prune(self):
        if not self.storage:return
        files=sorted(self.storage.glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)
        for index,path in enumerate(files):
            live=self.jobs.get(path.stem,{})
            if live.get('persisted') is False or live.get('persistence_error'):continue
            if (index>=128 or time.time()-path.stat().st_mtime>7*86400) and live.get('state') not in ('queued','running'):
                path.unlink()
    def create(self,raw,before_submit=None,*,kind='network'):
        # Fail invalid input synchronously, before reserving a worker.
        if kind=='single':
            from planner import validate
            from algorithms import options
            validate(raw);options(raw)
        elif kind=='network':normalize(raw)
        else:raise ValueError('未知任务类型')
        with self.lock:
            if sum(j['state'] in ('queued','running') for j in self.jobs.values())>=8:raise ValueError('已有8个网络任务，请等待或取消')
            for key,j in list(self.jobs.items()):
                pending=j.get('persisted') is False or bool(j.get('persistence_error'))
                if j['state'] not in ('queued','running') and not pending and (time.time()-j['updated']>3600 or len(self.jobs)>=self.cache_limit):del self.jobs[key]
            id_=uuid.uuid4().hex
            j=dict(id=id_,kind=kind,state='queued',progress={'phase':'queued'},result=None,error=None,event=threading.Event(),created=time.time(),updated=time.time(),request=copy.deepcopy(raw),runtime=identity())
            self.jobs[id_]=j
            try:
                self._save(j)
                if before_submit:before_submit(self.get(id_,False))
            except Exception:
                del self.jobs[id_]
                if self.storage:
                    try:(self.storage/(id_+'.json')).unlink(missing_ok=True)
                    except OSError:pass
                raise
            try:self._prune()
            except OSError:logging.exception('Could not prune expired temporary jobs')
            j['future']=self.pool.submit(self._run,id_,copy.deepcopy(raw))
            return self.get(id_,False)
    def _run(self,id_,raw):
        with self.lock:
            j=self.jobs[id_];j['state']='running';j['started']=time.time()
        def progress(p):
            with self.lock:
                p=dict(p)
                if 'verified_preview' in p:
                    j['preview']=copy.deepcopy(p.pop('verified_preview'))
                    j['preview_version']=j.get('preview_version',0)+1
                j.update(progress=p,updated=time.time())
        try:
            if j.get('kind')=='single':
                from planner import solve
                from planning_control import scope,check,SearchStopped
                progress({'phase':'search','elapsed_ms':0})
                try:
                    with scope(cancel=j['event']):check();r=solve(raw)
                    r['termination']='completed'
                except SearchStopped as stopped:
                    if stopped.reason!='cancelled':raise
                    r=cancelled_single_result(raw)
                progress({'phase':'finished','elapsed_ms':(time.time()-j['started'])*1000})
            else:r=solve_network(raw,j['event'],progress)
            finished=dict(state='cancelled' if r['termination']=='cancelled' else 'completed',result=r,updated=time.time())
        except Exception as ex:
            finished=dict(state='failed',error=str(ex),traceback=traceback.format_exc(),updated=time.time())
        # Pollers see a terminal result only after its persistence status is known.
        with self.lock:
            j.update(finished);self._save_finished(j)
    def get(self,id_,include_result=True,include_request=False):
        with self.lock:
            j=self._load(id_)
            return copy.deepcopy({k:v for k,v in j.items() if k not in ('event','result','request','future')}|({'result':j['result']} if include_result else {})|({'request':j['request']} if include_request else {}))
    def status(self,id_):
        # Poll cost must not grow with preview/result geometry.
        with self.lock:
            j=self._load(id_)
            fields=('id','kind','state','progress','error','updated','runtime','persisted','persistence_error','archive_error','cancel_requested')
            value={k:j[k] for k in fields if k in j}
            value['preview_version']=j.get('preview_version',int(bool(j.get('preview'))))
            value['result_available']=j.get('result') is not None
            value['solution_count']=len((j.get('result') or {}).get('candidates' if j.get('kind')=='single' else 'solutions',[]))
            end=time.time() if j['state'] in ('queued','running') else j['updated']
            value['elapsed_ms']=max(0,(end-j.get('started',j.get('created',j['updated'])))*1000)
            return copy.deepcopy(value)
    def preview(self,id_):
        with self.lock:
            j=self._load(id_)
            return dict(preview=copy.deepcopy(j.get('preview')),
                        preview_version=j.get('preview_version',int(bool(j.get('preview')))))
    def result(self,id_):
        with self.lock:
            j=self._load(id_)
            if j.get('result') is None:raise ValueError('任务尚未结束或没有完整结果')
            return copy.deepcopy(j['result'])
    def cancel(self,id_):
        encoded=None
        with self.lock:
            j=self._load(id_);j['event'].set()
            if j['state'] in ('queued','running'):j['cancel_requested']=True
            future=j.get('future')
            if j['state']=='queued' and future is not None and future.cancel():
                # A job that has not started does not enter solve_network.
                # Disk IO stays outside this lock. With storage, persisted stays false
                # until that file matches memory, so health can block a stop.
                j.update(state='cancelled',result=(cancelled_single_result if j.get('kind')=='single' else cancelled_job_result)(j['request']),updated=time.time())
                if self.storage:
                    j.update(persisted=False)
                    j.pop('persistence_error',None)
                    encoded=self._encode(j)
        if encoded is not None:self._persist_bytes(id_,encoded)
        return self.get(id_,False)
    def unsaved_count(self):
        with self.lock:
            return sum(j.get('persisted') is False or bool(j.get('persistence_error')) for j in self.jobs.values())
    def when_done(self,id_,callback):
        """Local observer; routing remains owned by this manager."""
        with self.lock:future=self._load(id_).get('future')
        def observe(_):
            try:callback(self.get(id_,include_request=True))
            except STORAGE_ERRORS as ex:
                with self.lock:self.jobs[id_]['archive_error']=storage_message(ex)
                logging.exception('Could not archive completed network job %s',id_)
        if future:future.add_done_callback(observe)
        else:callback(self.get(id_,include_request=True))
    def rerank(self,id_,cfg):
        cfg=config(cfg)
        with self.lock:
            job=self._load(id_);result=copy.deepcopy(job['result'])
            if result is not None and job.get('persistence_error'):result['storage_warning']=job['persistence_error']
        if result is None:raise ValueError('任务尚未结束')
        return rerank_result(result,cfg)

def cancelled_single_result(request):
    return dict(schema_version='bending-demo/2.2',status='CANCELLED',termination='cancelled',
                input=copy.deepcopy(request),input_sha256=None,candidates=[],candidate_archive=[],
                candidate_count=0,valid_candidate_count=0,rejections={},execution={},elapsed_ms=0,
                machine_ready=False)

def cancelled_job_result(request):
    """Shape compatible with the workbench, without layout search or tube solving."""
    options=request.get('planner_options') if isinstance(request.get('planner_options'),dict) else {}
    network=request.get('network_options') if isinstance(request.get('network_options'),dict) else {}
    ports=request.get('ports') if isinstance(request.get('ports'),list) else []
    return {'schema_version':'tube-network/1.0','status':'CANCELLED','machine_ready':False,'input':request,
        'input_sha256':None,'solutions':[],'solution_count':0,'initial_solution':None,'partial':None,
        'unconnected_ports':[p.get('id') for p in ports if isinstance(p,dict) and p.get('id')],
        'failures':{},'termination':'cancelled','elapsed_ms':0.,'base_model':{'parts':[],'ports':ports},
        'search_coverage':None,'evaluation_reference':None,
        'execution':{'algorithm':request.get('algorithm'),'layout_strategy':network.get('layout_strategy'),
            'source_versions':{},'seed':options.get('seed'),'attempts':[],
            'profile':{'stages':{},'counters':{},'timing_note':'排队任务在进入求解前取消，没有布局或单管耗时。'},
            'cancelled_before_start':True},
        'limits':['排队任务在开始前取消，没有运行布局或单管搜索。','几何成品检查，不代表材料、机头、逐步成形或气动性能验收。']}

def rerank_tube_result(result,cfg):
    """Re-score a stored single-tube archive with the shared quality function."""
    from planner import InputError
    cfg=config(cfg)
    if not isinstance(result,dict):raise InputError('需要单管结果')
    archive=result.get('candidate_archive')
    if not isinstance(archive,list) or not archive:raise InputError('重新生成以保存完整的多指标候选集合')
    geometry=result.get('input');ref=result.get('evaluation_reference')
    if not isinstance(geometry,dict) or not isinstance(ref,dict):raise InputError('结果缺少输入或评价基准')
    out=copy.deepcopy(result)
    for candidate in out['candidate_archive']:
        previous=candidate.get('metrics') or {}
        candidate['metrics']=tube_metrics(candidate,geometry,cfg,clearance=False)
        if 'min_clearance_mm' in previous:candidate['metrics']['min_clearance_mm']=previous['min_clearance_mm']
    ranked=rank(list(out['candidate_archive']),cfg,ref)
    out['candidates']=ranked[:8]
    out['display_evaluation']=cfg
    return out

def rerank_result(result,cfg):
    cfg=config(cfg);p=result['input']
    initial=result.get('initial_solution');all_solutions=list(result['solutions'])
    if initial and not any(s is initial for s in all_solutions):all_solutions.append(initial)
    # JSON archive restoration loses FrozenGeometry ownership. Restore it once
    # before scoring so each unchanged solid owns one BVH for all comparisons.
    # Coordinates and serialized input remain identical; moving a solid still
    # creates a new immutable geometry, with no cross-job mesh cache.
    from solid_geometry import freeze
    obstacles=list(p.get('obstacles',[]))+list((p.get('equipment_reference') or {}).get('boxes',[]))
    for s in all_solutions:
        for f in s['fittings']:
            obstacles.extend(f['obstacles'])
            if f.get('mount_body_obstacle'):obstacles.append(f['mount_body_obstacle'])
    for obstacle in obstacles:
        if obstacle.get('geometry'):obstacle['geometry']=freeze(obstacle['geometry'])
    for s in all_solutions:
        for t in s['tubes']:
            old=t['metrics']
            t['metrics']=tube_metrics(t,{**p,**t['geometry_context']},cfg)
            t['metrics']['min_clearance_mm']=old['min_clearance_mm']
        s['metrics']=network_metrics(s['tubes'],s['fittings'],p)
    frontier(result['solutions'])
    result['solutions']=rank(result['solutions'],cfg,result['evaluation_reference'])
    if initial:rank([initial],cfg,result['evaluation_reference'])
    from layout_search import placement_comparison
    result['layout_comparison']=placement_comparison(initial,next(iter(result['solutions']),None))
    # The original input/hash remain reproducible. Display preference is separate.
    result['display_evaluation']=cfg
    return result

def csv_bytes(rows,columns):
    stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=columns,extrasaction='ignore')
    writer.writeheader();writer.writerows(rows)
    return ('\ufeff'+stream.getvalue()).encode('utf-8')

def export_zip(result,solution_id=None):
    solutions=result['solutions']
    if result.get('initial_solution'):solutions=solutions+[result['initial_solution']]
    solution=next((s for s in solutions if s['id']==solution_id),None) if solution_id else next(iter(solutions),None)
    if solution_id and solution is None:raise ValueError('候选网络不存在')
    from fitting_catalog import VERSION as CURRENT_CATALOGUE,STEP_VERSION
    if solution is not None and result['input'].get('fitting_catalog') in (CURRENT_CATALOGUE,STEP_VERSION):
        from network_planner import normalize,verify_solution
        solution=copy.deepcopy(solution)
        verify_solution(solution,normalize(result['input'])[0])
        result={**result,'solutions':[solution if s['id']==solution['id'] else s for s in result['solutions']]}
        if (result.get('initial_solution') or {}).get('id')==solution['id']:result['initial_solution']=solution
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as z:
        def js(name,value):z.writestr(name,json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False))
        js('task.json',result['input']);js('result.json',result)
        js('layout_trace.json',result['execution'].get('attempts',[]))
        js('search_coverage.json',result.get('search_coverage',{}))
        js('equipment_reference.json',result['input'].get('equipment_reference'))
        from layout_search import placement_comparison
        js('placement_comparison.json',placement_comparison(result.get('initial_solution'),solution))
        js('profile.json',result['execution'].get('profile',{}))
        js('provenance.json',dict(input_sha256=result['input_sha256'],execution=result['execution'],
            evaluation_reference=result['evaluation_reference'],display_evaluation=result.get('display_evaluation',result['input']['evaluation']),
            selected_solution=solution['id'] if solution else None,machine_ready=False))
        js('model.json',solution['model'] if solution else result['base_model'])
        if result['input'].get('point_cloud'):
            from point_cloud import export_assets
            export_assets(z,result['input']['point_cloud'])
        if solution:
            js('mounted_connections.json',solution.get('mount_connections',[]))
            z.writestr('fittings_BOM.csv',csv_bytes(solution['bom'],['id','kind','name','group','quantity','part_number','manufacturer','material','tube_od_mm','equipment_thread','thread_engagement_mm','dimension_status','model_sha256']))
            numbers=sorted({f['part_number'] for f in solution['fittings'] if f.get('part_number')})
            if numbers:
                from fitting_catalog import model_bytes,step_bytes,display_bytes,validation_bytes,step_instances,registry
                version=result['input']['fitting_catalog']
                models=[x for x in registry(version)['models'] if x['part_number'] in numbers]
                hashes={x['part_number']:x['mesh_sha256'] for x in models}
                if any(f['spec'].get('fitting_catalog')!=version or f['spec'].get('model_sha256')!=hashes.get(f['part_number'])
                       for f in solution['fittings'] if f.get('part_number')):
                    raise ValueError('方案与导出模型的目录版本或哈希不一致')
                js('fittings_manifest.json',dict(catalogue=version,models=models,machine_ready=False))
                if version in (CURRENT_CATALOGUE,STEP_VERSION):
                    js('fitting_instances.json',step_instances(solution['fittings']))
                    js('geometry_validation.json',solution['geometry_validation'])
                for row in models:
                    z.writestr('manufacturer_models/'+row['mesh_file'],model_bytes(row['part_number'],version))
                    if row.get('step_file'):
                        z.writestr('manufacturer_models/'+row['step_file'],step_bytes(row['part_number'],version))
                    if row.get('display_file'):
                        z.writestr('manufacturer_models/'+row['display_file'],display_bytes(row['part_number'],version))
                    if row.get('validation_file'):
                        z.writestr('manufacturer_models/'+row['validation_file'],validation_bytes(row['part_number'],version))
            rows=[dict(id=t['id'],group=t['group'],start=t['connection'][0],end=t['connection'][1],**t['metrics']) for t in solution['tubes']]
            columns=['id','group','start','end']+list(solution['tubes'][0]['metrics'])
            z.writestr('tubes.csv',csv_bytes(rows,columns))
            z.writestr('connections.csv',csv_bytes([dict(tube=t['id'],group=t['group'],start=t['connection'][0],end=t['connection'][1]) for t in solution['tubes']],['tube','group','start','end']))
            js('evaluation.json',dict(network_metrics=solution['metrics'],evaluation=solution['evaluation'],tubes=rows))
            js('connection_lengths.json',{k:solution['metrics'].get(k) for k in
                ('tube_length_mm','fitting_length_mm','connection_length_mm','fitting_length_breakdown','length_basis')})
            for t in solution['tubes']:
                z.writestr('YBC/'+t['id']+'.csv',csv_bytes(t['rows'],['step','kind','Y_mm','B_deg','C_deg','R_mm','bend_dir']))
        else:js('incomplete_diagnostics.json',dict(partial=result['partial'],failures=result['failures'],termination=result['termination']))
        from fitting_catalog import is_manufacturer,VERSION
        version=result['input'].get('fitting_catalog')
        catalogue_note=(('厂家STEP实体，原生毫米尺度，离线生成细化网格。厂家原始STEP及使用的网格随包提供。' if version in (VERSION,STEP_VERSION) else 'Swagelok厂家公开VRML网格，按型号目录尺寸恢复毫米尺度，使用的网格随包提供。')+
            '螺母位置为手紧参考；旋入深度为可编辑参考值，未验证现场安装。型号、来源和模型哈希见fittings_manifest.json。'
            if is_manufacturer(version) else '接头为可编辑示意规格。')
        step_note=('\n规划使用较粗闭合网格；完整方案与导出前使用精细网格复核。碰撞网格及精模均由同一厂家STEP离线生成，保留0.2 mm模型误差余量。复核记录见geometry_validation.json。manufacturer_models/*.stp为厂家原始单件STEP，未改写为三角面；fitting_instances.json提供每个接头从原始STEP坐标到当前装配坐标的4×4变换矩阵（列向量、毫米）。这是单件STEP和装配位姿包，不是已合并的整机STEP；管路按YBC及result.json中的中心线交接。' if version in (VERSION,STEP_VERSION) else '')
        z.writestr('README.txt','单位 mm / degree。'+catalogue_note+'YBC 每根管独立；插入段已包含在展开长度中。\n连接总长用于网络长度评分，等于管材展开长度加接头剩余中心线；设备口接法采用相同插入座基准，分支共用通道只计一次。length_mm仍为管材长度，不增加YBC下料长度。明细见connection_lengths.json。'+step_note+'\n几何验证，machine_ready=false。task.json 可重新导入；同条件复测不保证墙钟截断或随机搜索结果逐位相同。')
    return buffer.getvalue()

JOBS=JobManager(storage=os.environ.get('BENDING_JOB_ROOT') or Path(__file__).parent/'runtime/jobs',
                cache_limit=os.environ.get('BENDING_JOB_CACHE_LIMIT','24'))
