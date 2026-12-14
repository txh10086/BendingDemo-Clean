"""Immutable clean-scene candidates and append-only human pose edits.

Geometry and route search stay in network_planner. This module binds an edit to
its original task, prevents locked-layout constraint bypass, and archives intent
separately from verified routes and explicit human adoption.
"""
from __future__ import annotations
from fitting_catalog import is_manufacturer
import copy
import time,uuid
from pathlib import Path
from fittings import instance, locked_instance, plug_for, mounting_edges, fitting_layout_valid, mounted_elbows, check_topology
from network_planner import normalize, model_for, verify_solution, network_metrics
from review_store import Store, Conflict, canonical, digest

DEFAULT_ROOT=Path(__file__).resolve().parent.parent/'experiment_data'/'clean_fitting_edit_20261013'


def poses(solution):
    return {f['id']:dict(center=list(f['center']),orientation=f['orientation'])
            for f in solution['fittings'] if f['kind']!='plug'}


def movable(source):
    locked={f['id'] for f in source['input'].get('locked_fittings',[])}
    return [f['id'] for f in source['solution']['fittings']
            if f['kind']!='plug' and not f.get('mount') and f['id'] not in locked and not f.get('locked')]


def original_adapters(source):
    return {f['mount']['device_port']:f['orientation'] for f in source['solution']['fittings'] if f.get('mount') and f['kind'] in ('elbow','tee')}


def edit_layout(source,port_adapters=None):
    """Rebuild only device-mouth adapters; tube topology comes from the source."""
    p,catalogue=normalize(source['input'])
    original=source['solution']
    mounted={f['mount']['device_port']:f for f in original['fittings'] if f.get('mount')}
    selected=copy.deepcopy(original_adapters(source) if port_adapters is None else port_adapters)
    ports={x['id']:x for x in p['ports']}
    if not isinstance(selected,dict) or set(selected)-set(ports):raise ValueError('设备口弯头引用了未知气口')
    locked={f['id'] for f in source['input'].get('locked_fittings',[])}
    fits=[copy.deepcopy(f) for f in original['fittings'] if f['kind']!='plug' and not f.get('mount')]
    for port in p['ports']:
        identifier=port['id'];old=mounted.get(identifier)
        if port.get('scan_contact_mode')=='installed_outlet':
            if identifier in selected:raise ValueError('现场已装接头不能追加设备口转接')
            continue
        orientation=selected.get(identifier)
        if identifier in selected and (isinstance(orientation,bool) or not isinstance(orientation,int)):
            raise ValueError('弯头出管方向无效')
        if old and old['id'] in locked and orientation!=(old['orientation'] if old['kind'] in ('elbow','tee') else None):
            raise ValueError('原锁定设备口弯头不能改变')
        if old and old['kind']=='tee':
            if orientation is None:raise ValueError('直装三通有两路管连接，不能换成单出口接头；请重新自动规划接法')
            from fitting_catalog import mounted as manufacturer_mounted
            adapter=next((f for f in manufacturer_mounted(port,catalogue,'tee',old['id']) if f['orientation']==orientation),None)
            if adapter is None:raise ValueError('直装三通方向无效')
            adapter['locked']=True;fits.append(adapter)
            continue
        if orientation is None:
            if port.get('adapter')=='required':raise ValueError('此气口要求90°弯头，不能移除')
            if is_manufacturer(p.get('fitting_catalog')):
                from fitting_catalog import mounted as manufacturer_mounted
                adapter=next(manufacturer_mounted(port,catalogue,'union',old['id'] if old else None))
                adapter['locked']=True;fits.append(adapter)
            continue
        adapter=next((f for f in mounted_elbows(port,catalogue) if f['orientation']==orientation),None)
        if adapter is None:raise ValueError('弯头出管方向必须与设备气口垂直')
        identifier=old['id'] if old else adapter['id']
        mount=copy.deepcopy(adapter['mount'])
        adapter=instance('elbow',identifier,adapter['center'],orientation,adapter['spec'],port['group'],True,rotation_matrix=adapter.get('rotation_matrix'))
        adapter['mount']={**mount,'socket':adapter['ports'][0]['id']}
        if not adapter.get('part_number'):adapter['name']='设备口90°弯头（示意转接）'
        fits.append(adapter);port['adapter']='required'
    # Remove the old physical outlet indirection, then apply the chosen one.
    old_outlets={next(x['id'] for x in f['ports'] if x['id']!=f['mount']['socket']):port for port,f in mounted.items() if f['kind']!='tee'}
    outlets={f['mount']['device_port']:f['ports'][1]['id'] for f in fits if f.get('mount') and f['kind']!='tee'}
    edges=[[outlets.get(old_outlets.get(v,v),old_outlets.get(v,v)) for v in e] for e in original['connections']]
    if selected and 'elbow' not in p['network_options']['allow_kinds']:p['network_options']['allow_kinds'].append('elbow')
    return p,catalogue,fits,edges,selected


def prepare(source,changes,strict=False,port_adapters=None):
    """Rebuild geometry from the authoritative catalogue, never browser meshes."""
    if not isinstance(changes,dict):raise ValueError('接头位置需为对象')
    p,catalogue,layout,edges,selected=edit_layout(source,port_adapters)
    before=poses({'fittings':layout});allowed=set(movable(source))
    if set(changes)!=set(before):raise ValueError('接头列表必须与原方案一致')
    fixed=[];fittings=[]
    for f in layout:
        change=changes[f['id']]
        if not isinstance(change,dict) or set(change)!={'center','orientation'}:raise ValueError('只允许编辑位置和姿态')
        from fitting_catalog import spec_for_pose
        obj=instance(f['kind'],f['id'],change['center'],change['orientation'],spec_for_pose(f,catalogue),f['group'],True,rotation_matrix=f.get('rotation_matrix'))
        if f['id'] not in allowed and poses({'fittings':[obj]})[f['id']]!=before[f['id']]:
            raise ValueError('设备口弯头和原锁定接头不能移动')
        if f.get('mount'):obj['mount']=copy.deepcopy(f['mount'])
        if strict and f['id'] in allowed:
            zones=[z for z in p['network_options'].get('mounting_zones',[]) if z['group'] in ('*',f['group'])]
            if zones and not any(all(z['min'][k]<=obj['center'][k]<=z['max'][k] for k in range(3)) for z in zones):
                raise ValueError(f['id']+' 不在原接头安装区内；调整意图已保留')
        row={k:obj[k] for k in ('id','kind','center','orientation','group')}
        if obj.get('part_number'):row['part_number']=obj['part_number']
        if obj.get('rotation_matrix'):row['rotation_matrix']=obj['rotation_matrix']
        if obj.get('mount'):row['mount']=obj['mount']
        fixed.append(row);fittings.append(obj)
    used={v for e in edges+mounting_edges(p,fittings) for v in e}
    fittings += [plug_for(f,s) for f in list(fittings) for s in f['ports'] if s['id'] not in used]
    p.update(locked_fittings=fixed,connections=edges)
    p.pop('initial_tubes',None)
    # Fixed geometry changes what is searched, not the user's compute budget.
    # Automatic and manual routing share the network's bounded timeout retry.
    p['network_options'].update(stop_after_first_solution=True,joint_pose_search=False)
    p,_=normalize(p)
    check_topology(p,fittings,edges)
    if strict and not fitting_layout_valid(fittings,p):raise ValueError('接头与设备、接头或安装范围冲突；调整意图已保留')
    return p,fittings


class FittingEditor:
    def __init__(self,root=DEFAULT_ROOT):
        self.archive=Store(root)
        with self.archive.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS fe_cases(id TEXT PRIMARY KEY,body TEXT NOT NULL,created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS fe_edits(case_id TEXT NOT NULL,revision INTEGER NOT NULL,
              request_id TEXT NOT NULL UNIQUE,request_hash TEXT NOT NULL,body TEXT NOT NULL,
              created REAL NOT NULL,PRIMARY KEY(case_id,revision));
            CREATE TABLE IF NOT EXISTS fe_rounds(body TEXT NOT NULL,created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS fe_attempts(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,revision INTEGER NOT NULL,body TEXT NOT NULL,created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS fe_jobs(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,revision INTEGER NOT NULL,input_hash TEXT NOT NULL,created REAL NOT NULL);
            CREATE TRIGGER IF NOT EXISTS fe_edits_immutable_update BEFORE UPDATE ON fe_edits
              BEGIN SELECT RAISE(ABORT,'edits are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fe_edits_immutable_delete BEFORE DELETE ON fe_edits
              BEGIN SELECT RAISE(ABORT,'edits are append-only'); END;
            ''')

    def freeze_model(self,model):
        model=copy.deepcopy(model)
        for part in model['parts']:
            if part.get('shape')!='mesh':continue
            if part.get('positions') and part.get('indices'):continue
            url=part['url'];prefix='/assets/actuator/'
            if url.startswith('/api/fitting-edit/assets/'):
                self.archive.get(url.rsplit('/',1)[1]);continue
            if part.get('display_sha256') and part.get('part_number'):
                from fitting_catalog import display_bytes
                import hashlib,json
                blob=display_bytes(part['part_number'],part['fitting_catalog'])
                if hashlib.sha256(blob).hexdigest()!=part['display_sha256']:raise ValueError('显示网格与保存方案哈希不符')
                part['url']='/api/fitting-edit/assets/'+self.archive.put(json.loads(blob))
                continue
            name=url.removeprefix(prefix)
            if not url.startswith(prefix) or '/' in name or '\\' in name:raise ValueError('模型资源路径错误')
            import json
            body=json.loads((Path(__file__).parent/'assets'/'actuator'/name).read_text('utf-8'))
            part['url']='/api/fitting-edit/assets/'+self.archive.put(body)
        return model

    def register(self,p,solution,metadata):
        p,_=normalize(p);solution=copy.deepcopy(solution)
        verify_solution(solution,p);solution['metrics']=network_metrics(solution['tubes'],solution['fittings'],p)
        solution['model']=self.freeze_model(solution.get('model') or model_for(p,solution['fittings']))
        body=dict(input=p,solution=solution,metadata=metadata,machine_ready=False)
        key=digest(body)[:24];blob=self.archive.put(body)
        with self.archive.connect() as db:
            db.execute('INSERT OR IGNORE INTO fe_cases VALUES(?,?,?)',(key,blob,time.time()))
        return key

    def source(self,key):
        with self.archive.connect() as db:row=db.execute('SELECT body FROM fe_cases WHERE id=?',(key,)).fetchone()
        if not row:raise KeyError(key)
        return self.archive.get(row['body'])

    def register_job(self,job,solution_id,evaluation=None):
        """Bind the selected main-workbench result without accepting browser geometry."""
        if job.get('state') not in ('completed','cancelled') or not job.get('result'):
            raise ValueError('请等待生成结束，再编辑已通过检查的完整方案')
        from network_jobs import rerank_result
        result=copy.deepcopy(job['result'])
        if evaluation is not None:result=rerank_result(result,evaluation)
        solutions=result['solutions']+([result['initial_solution']] if result.get('initial_solution') else [])
        solution=next((s for s in solutions if s['id']==solution_id),None)
        if solution is None:raise ValueError('当前任务中没有选中的完整方案')
        p=copy.deepcopy(result['input'])
        p['evaluation']=result.get('display_evaluation',p['evaluation'])
        metadata=dict(origin='main_workbench',label=p['name']+' · '+solution_id,scene=p.get('scene',{}).get('id',p['name']),
            style=p.get('routing_style','algorithm_default'),tags=['主工作台选中方案'],
            source_job_id=job['id'],source_solution_id=solution_id,result_hash=self.archive.put(result))
        return self.item(self.register(p,solution,metadata))

    def workbench_result(self,key,original=False,revision=None):
        """Restore a verified result from the edit archive after job-cache expiry."""
        source=self.source(key);latest,state=self.latest(key)
        if revision is None:revision=latest
        if isinstance(revision,bool) or not isinstance(revision,int) or revision<0:raise ValueError('编辑版本号无效')
        if revision!=latest:
            if revision==0:state=None
            else:
                with self.archive.connect() as db:
                    row=db.execute('SELECT body FROM fe_edits WHERE case_id=? AND revision=?',(key,revision)).fetchone()
                if not row:raise ValueError('编辑版本不存在')
                state=self.archive.get(row['body'])
        state=state or dict(solution=source['solution'])
        solution=source['solution'] if original else state.get('solution')
        if solution is None:raise ValueError('当前只有待验证草稿，不能作为完整管路使用')
        ref=(None if original else state.get('result_hash')) or source['metadata'].get('result_hash')
        if not ref:raise ValueError('该历史记录请在原接头编辑页继续处理')
        result=copy.deepcopy(self.archive.get(ref));solution=copy.deepcopy(solution)
        changed=not original and bool(state.get('result_hash'))
        if not changed:result['input']=copy.deepcopy(source['input'])
        result['input_sha256']=digest(result['input'])
        initial=copy.deepcopy(source['solution']);initial['id']='R00'
        solution['id']='M01' if changed else 'R00'
        result.update(solutions=[solution],solution_count=1,initial_solution=initial,machine_ready=False,
            manual_edit=dict(case_id=key,revision=revision,original=original,changed=changed,
                source_job_id=source['metadata'].get('source_job_id'),source_solution_id=source['solution']['id']))
        # Reconstruct the comparison in memory; immutable saved results and
        # human edits retain their original metrics and score provenance.
        from network_jobs import rerank_result
        return rerank_result(result,result.get('display_evaluation',result['input']['evaluation']))

    def latest(self,key):
        with self.archive.connect() as db:
            row=db.execute('SELECT revision,body FROM fe_edits WHERE case_id=? ORDER BY revision DESC LIMIT 1',(key,)).fetchone()
        return (row['revision'],self.archive.get(row['body'])) if row else (0,None)

    def item(self,key):
        source=self.source(key);revision,state=self.latest(key)
        state=state or dict(action='original',poses=poses(source['solution']),solution=source['solution'],note='',snap=[])
        p,fits=prepare(source,state['poses'],port_adapters=state.get('port_adapters'))
        solution=state.get('solution')
        from fittings import connection_length_metrics
        for s in [source['solution']]+([solution] if solution is not None else []):
            s['metrics']={**s['metrics'],**connection_length_metrics(s['metrics']['length_mm'],s['fittings'],source['input']['ports'],s['connections'])}
        model=solution['model'] if solution else self.freeze_model(model_for(p,fits))
        applied_revision,_=self.applied_state(key)
        return dict(id=key,revision=revision,applied_revision=applied_revision,source=source,state=state,movable_ids=movable(source),
                    port_adapters=copy.deepcopy(state.get('port_adapters',original_adapters(source))),
                    port_adapter_choices=self.adapter_choices(source),connections=p['connections'],
                    model=model,fittings=solution['fittings'] if solution else fits,
                    quality=solution['metrics'] if solution else None,attempt=self.last_attempt(key,revision),machine_ready=False)

    def listing(self,include_qa=False):
        with self.archive.connect() as db:keys=[r['id'] for r in db.execute('SELECT id FROM fe_cases ORDER BY created,id')]
        out=[]
        for key in keys:
            source=self.source(key);meta=source['metadata']
            if meta.get('actor')=='qa' and not include_qa:continue
            revision,state=self.latest(key)
            out.append(dict(id=key,metadata=meta,revision=revision,status=state['action'] if state else 'original',
                            metrics=source['solution']['metrics'],movable_count=len(movable(source))))
        return out

    def _write(self,key,request,state):
        request_id=request.get('request_id')
        if not isinstance(request_id,str) or not 8<=len(request_id)<=100:raise ValueError('请求需包含唯一request_id')
        expected=request.get('expected_revision')
        if isinstance(expected,bool) or not isinstance(expected,int):raise ValueError('请求需包含版本号')
        request_hash=digest(request);blob=self.archive.put(state)
        with self.archive.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            previous=db.execute('SELECT case_id,request_hash FROM fe_edits WHERE request_id=?',(request_id,)).fetchone()
            if previous:
                if previous['case_id']!=key or previous['request_hash']!=request_hash:raise Conflict('请求ID已用于其他修改')
            else:
                revision=db.execute('SELECT COALESCE(MAX(revision),0) FROM fe_edits WHERE case_id=?',(key,)).fetchone()[0]
                if expected!=revision:raise Conflict('方案已在其他页面修改，请重新载入后再编辑')
                db.execute('INSERT INTO fe_edits VALUES(?,?,?,?,?,?)',(key,revision+1,request_id,request_hash,blob,time.time()))
        return self.item(key)

    def draft(self,key,request,*,write_request=None):
        source=self.source(key);_,latest=self.latest(key)
        adapters=request.get('port_adapters',(latest or {}).get('port_adapters'))
        p,fits=prepare(source,request.get('poses'),port_adapters=adapters)
        note=request.get('note','');snap=request.get('snap',[])
        if not isinstance(note,str) or len(note)>5000:raise ValueError('备注最多5000字')
        if not isinstance(snap,list) or len(canonical(snap))>100000:raise ValueError('吸附记录过大')
        state=dict(action='draft',event='draft',poses=poses({'fittings':fits}),solution=None,note=note,snap=snap,
                   port_adapters=copy.deepcopy(original_adapters(source) if adapters is None else adapters),
                   reason=str(request.get('reason','move'))[:80])
        return self._write(key,request if write_request is None else write_request,state)

    def adapter_choices(self,source):
        p,catalogue=normalize(source['input'])
        locked={f['id'] for f in source['input'].get('locked_fittings',[])}
        mounted={f['mount']['device_port']:f for f in source['solution']['fittings'] if f.get('mount')}
        output=[]
        for port in p['ports']:
            if port.get('scan_contact_mode')=='installed_outlet':continue
            choices=[]
            current=mounted.get(port['id'],{});direct_tee=current.get('kind')=='tee'
            from fitting_catalog import mounted as manufacturer_mounted
            options=manufacturer_mounted(port,catalogue,'tee',current['id']) if direct_tee else mounted_elbows(port,catalogue)
            for f in options:
                axis=f['ports'][1]['axis'];k=max(range(3),key=lambda i:abs(axis[i]))
                label=(('+' if axis[k]>0 else '−')+'XYZ'[k] if max(abs(v) for v in axis)>1-1e-8 else ', '.join(f'{v:+.3f}' for v in axis))
                choices.append(dict(orientation=f['orientation'],direction=axis,label=('出口1 '+label+' / 出口2 反向') if direct_tee else label))
            output.append(dict(device_port=port['id'],group=port['group'],required=direct_tee or port.get('adapter')=='required',mounted_kind='tee' if direct_tee else 'adapter',
                               manufacturer_catalogue=is_manufacturer(p.get('fitting_catalog')),port_thread=port.get('port_thread'),
                               locked=mounted.get(port['id'],{}).get('id') in locked,orientations=choices))
        return output

    def set_adapter(self,key,request):
        source=self.source(key);revision,state=self.latest(key)
        state=state or dict(poses=poses(source['solution']))
        port=request.get('device_port');selected=copy.deepcopy(state.get('port_adapters',original_adapters(source)))
        if port not in {x['id'] for x in source['input']['ports']}:raise ValueError('设备气口不存在')
        orientation=request.get('orientation')
        if orientation is None:selected.pop(port,None)
        else:selected[port]=orientation
        _,_,fits,_,_=edit_layout(source,selected)
        changes={f['id']:(poses({'fittings':[f]})[f['id']] if f.get('mount') else state['poses'][f['id']]) for f in fits}
        return self.draft(key,{**request,'poses':changes,'port_adapters':selected,'snap':[],
                              'note':request.get('note',state.get('note','')),'reason':'device_port_adapter'},write_request=request)

    def planning_input(self,key,revision,evaluation=None):
        source=self.source(key);current,state=self.latest(key)
        if current!=revision:raise Conflict('方案版本已更新，请重新载入')
        task=prepare(source,state['poses'] if state else poses(source['solution']),strict=True,
                     port_adapters=(state or {}).get('port_adapters'))[0]
        if evaluation is not None:
            task['evaluation']=evaluation
        task['initial_tubes']=self._initial_tubes(key,revision,source,task['connections'])
        task,_=normalize(task)
        return task

    def _initial_tubes(self,key,revision,source,connections=None):
        prior=None
        with self.archive.connect() as db:
            rows=db.execute('SELECT body FROM fe_edits WHERE case_id=? AND revision<=? ORDER BY revision DESC',(key,revision)).fetchall()
        for row in rows:
            prior=self.archive.get(row['body']).get('solution')
            if prior is not None:break
        prior=prior or source['solution']
        allowed=None if connections is None else {tuple(sorted(e)) for e in connections}
        return [{k:copy.deepcopy(t[k]) for k in ('connection','vertices','execution')} for t in prior['tubes']
                if allowed is None or tuple(sorted(t['connection'])) in allowed]

    def validate(self,key,request,job):
        revision,state=self.latest(key)
        if request.get('expected_revision')!=revision:raise Conflict('重算结果对应旧版本；当前草稿已保留')
        if job.get('state')!='completed' or not job.get('result',{}).get('solutions'):raise ValueError('重算未得到完整方案；草稿已保留')
        with self.archive.connect() as db:binding=db.execute('SELECT * FROM fe_jobs WHERE id=?',(job['id'],)).fetchone()
        if binding and (binding['case_id']!=key or binding['revision']!=revision):raise ValueError('任务绑定的姿态版本不一致')
        evaluation=self.archive.get(binding['input_hash'])['evaluation'] if binding else None
        p=self.planning_input(key,revision,evaluation);result=job['result']
        if binding and 'initial_tubes' not in self.archive.get(binding['input_hash']):p.pop('initial_tubes',None)
        if digest(p)!=digest(result['input']):raise ValueError('重算任务与当前固定布局不一致')
        solution=copy.deepcopy(result['solutions'][0])
        source=self.source(key);wanted=state['poses'] if state else poses(source['solution'])
        if poses(solution)!=wanted or solution['connections']!=p['connections']:
            raise ValueError('求解器改变了固定位置或连接关系')
        verify_solution(solution,p);solution['metrics']=network_metrics(solution['tubes'],solution['fittings'],p)
        solution['model']=self.freeze_model(model_for(p,solution['fittings']))
        state=copy.deepcopy(state or dict(poses=wanted,note='',snap=[]))
        state.update(action='validated',event='validate',solution=solution,result_hash=self.archive.put(result),job_id=job['id'])
        return self._write(key,request,state)

    def adopt(self,key,request):
        source=self.source(key);revision,state=self.latest(key)
        state=copy.deepcopy(state or dict(poses=poses(source['solution']),solution=source['solution'],snap=[],note=''))
        if not state.get('solution'):raise ValueError('仅可采纳通过检查的完整方案；当前只有调整意图')
        state.update(action='adopted',event='adopt',note=str(request.get('note',state.get('note','')))[:5000])
        return self._write(key,request,state)

    def applied_state(self,key):
        """Return the last explicit adoption, never a note or a later draft."""
        with self.archive.connect() as db:
            rows=db.execute('SELECT revision,body FROM fe_edits WHERE case_id=? ORDER BY revision DESC',(key,)).fetchall()
        for row in rows:
            state=self.archive.get(row['body'])
            if state.get('event')=='adopt' or ('event' not in state and state.get('action')=='adopted'):
                return row['revision'],state
        return None,None

    def discard(self,key,request):
        """Append a restoration; preserve every draft and adoption in history."""
        source=self.source(key);applied_revision,state=self.applied_state(key)
        state=copy.deepcopy(state or dict(action='original',poses=poses(source['solution']),
            solution=source['solution'],port_adapters=original_adapters(source),note='',snap=[]))
        state.update(event='discard',reason='discard_draft',restored_revision=applied_revision or 0)
        return self._write(key,request,state)

    def note(self,key,request):
        source=self.source(key);revision,state=self.latest(key)
        state=copy.deepcopy(state or dict(action='original',poses=poses(source['solution']),solution=source['solution'],snap=[]))
        note=request.get('note','')
        if not isinstance(note,str) or len(note)>5000:raise ValueError('备注最多5000字')
        state.update(note=note,reason='note',event='note')
        return self._write(key,request,state)

    def _at_revision(self,key,revision):
        source=self.source(key)
        if isinstance(revision,bool) or not isinstance(revision,int) or revision<0:raise ValueError('版本号无效')
        if revision==0:return source,poses(source['solution']),None
        with self.archive.connect() as db:
            row=db.execute('SELECT body FROM fe_edits WHERE case_id=? AND revision=?',(key,revision)).fetchone()
        if not row:raise ValueError('姿态版本不存在')
        state=self.archive.get(row['body'])
        return source,state['poses'],state.get('port_adapters')

    def _attempt(self,key,revision,identifier,body):
        blob=self.archive.put(body)
        with self.archive.connect() as db:
            previous=db.execute('SELECT case_id,revision,body FROM fe_attempts WHERE id=?',(identifier,)).fetchone()
            if previous and (previous['case_id']!=key or previous['revision']!=revision or previous['body']!=blob):
                raise Conflict('该任务结果已绑定其他编辑记录')
            db.execute('INSERT OR IGNORE INTO fe_attempts VALUES(?,?,?,?,?)',(identifier,key,revision,blob,time.time()))
        return dict(saved=True,state=body['state'],revision=revision)

    def record_attempt(self,key,revision,job):
        if job.get('state') not in ('completed','cancelled','failed','interrupted'):raise ValueError('任务尚未结束')
        with self.archive.connect() as db:binding=db.execute('SELECT * FROM fe_jobs WHERE id=?',(job['id'],)).fetchone()
        if binding:
            if binding['case_id']!=key or binding['revision']!=revision:raise ValueError('任务绑定的姿态版本不一致')
            expected=self.archive.get(binding['input_hash'])
        else:
            source,changes,adapters=self._at_revision(key,revision);expected=prepare(source,changes,strict=True,port_adapters=adapters)[0]
        actual=job.get('request') or (job.get('result') or {}).get('input')
        if not binding and actual and 'initial_tubes' in actual:
            expected['initial_tubes']=self._initial_tubes(key,revision,source,expected['connections'])
        if not actual or digest(actual if binding else normalize(actual)[0])!=digest(expected):raise ValueError('重算尝试与对应姿态版本不一致')
        body=copy.deepcopy(job);body['base_revision']=revision
        return self._attempt(key,revision,job['id'],body)

    def start_job(self,key,revision,jobs,evaluation=None):
        try:task=self.planning_input(key,revision,evaluation)
        except Conflict:raise
        except ValueError as ex:
            self.record_rejection(key,revision,ex)
            raise
        def register(job):
            with self.archive.connect() as db:
                db.execute('INSERT INTO fe_jobs VALUES(?,?,?,?,?)',(job['id'],key,revision,self.archive.put(task),time.time()))
        job=jobs.create(task,before_submit=register)
        jobs.when_done(job['id'],lambda finished:self.record_attempt(key,revision,finished))
        return job

    def synchronize(self,jobs):
        """Recover after server restart without requiring the original browser."""
        with self.archive.connect() as db:
            pending=[dict(r) for r in db.execute('SELECT j.* FROM fe_jobs j LEFT JOIN fe_attempts a ON j.id=a.id WHERE a.id IS NULL')]
        for row in pending:
            try:job=jobs.get(row['id'],include_request=True)
            except KeyError:
                job=dict(id=row['id'],state='interrupted',result=None,request=self.archive.get(row['input_hash']),
                         error='临时任务文件缺失；当时输入与姿态已保留，无法恢复该次重算结果')
            if job['state'] in ('completed','cancelled','failed','interrupted'):
                self.record_attempt(row['case_id'],row['revision'],job)

    def record_rejection(self,key,revision,error):
        source,changes,adapters=self._at_revision(key,revision)
        return self._attempt(key,revision,uuid.uuid4().hex,dict(state='rejected',base_revision=revision,error=str(error),poses=changes,port_adapters=adapters,result=None))

    def last_attempt(self,key,revision):
        with self.archive.connect() as db:
            row=db.execute('SELECT body FROM fe_attempts WHERE case_id=? AND revision=? ORDER BY created DESC LIMIT 1',(key,revision)).fetchone()
        if not row:return None
        body=self.archive.get(row['body'])
        return dict(state=body['state'],error=body.get('error'),termination=(body.get('result') or {}).get('termination'))

    def export(self):
        with self.archive.connect() as db:
            keys=[r['id'] for r in db.execute('SELECT id FROM fe_cases ORDER BY created,id')]
            rows=[dict(r) for r in db.execute('SELECT * FROM fe_edits ORDER BY created,case_id,revision')]
            rounds=[self.archive.get(r['body']) for r in db.execute('SELECT body FROM fe_rounds ORDER BY created')]
            attempts=[dict(r) for r in db.execute('SELECT * FROM fe_attempts ORDER BY created')]
            jobs=[dict(r) for r in db.execute('SELECT * FROM fe_jobs ORDER BY created')]
        edits=[]
        for row in rows:
            body=self.archive.get(row.pop('body'))
            if body.get('result_hash'):body['result']=self.archive.get(body['result_hash'])
            edits.append({**row,**body})
        return dict(schema='clean-fitting-edit/1',cases=[dict(id=k,**self.source(k)) for k in keys],
                    edits=edits,rounds=rounds,attempts=[{**r,'body':self.archive.get(r['body'])} for r in attempts],
                    jobs=[{**r,'input':self.archive.get(r['input_hash'])} for r in jobs],machine_ready=False,
                    interpretation='Only explicit non-QA adopted edits are human preferences; drafts remain unverified intent.')

    def complete(self):
        adopted=[x for x in self.listing() if x['status']=='adopted']
        body=dict(created=time.time(),adopted=[dict(id=x['id'],revision=x['revision']) for x in adopted])
        with self.archive.connect() as db:db.execute('INSERT INTO fe_rounds VALUES(?,?)',(self.archive.put(body),time.time()))
        return dict(saved=True,adopted=len(adopted),message='本轮保存完成；可导出并在聊天中通知分析。')
