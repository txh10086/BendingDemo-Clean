"""Planner registry and adapters. Search results always pass planner.fillet.

OMPL source and the pinned AORRTC upstream fix are recorded in sources.lock.json.
This module owns tube-specific endpoint
anchors, conservative obstacle margins and the common polyline postprocessor.
"""
from __future__ import annotations
import hashlib
import importlib.util
import itertools
import json
import math
from pathlib import Path
import subprocess
import time
from planning_control import timed,count,observe_ms
from runtime_build import HASHES

ROOT = Path(__file__).resolve().parent
WORKER = ROOT / 'native' / 'bin' / 'planner_worker.exe'
OMPL_IDS = ('rrt_connect','aorrtc','rrt_star','informed_rrt_star','bit_star','eit_star','prm_star','lazy_prm_star')
_SPECS = [
 ('auto','自动：模板 / A* / RRT-Connect','本地组合调度','1.3','local','同一单管预算内先试模板，再按端点方向与剩余时间调用 A* 或 RRT-Connect；实际执行链单独记录。'),
 ('templates','仅模板枚举','本地原有实现','1.4','local','默认沿设备 X/Y/Z 轴和90°圆弧枚举直连、偏置、轴序及绕行；轴向要求明确允许局部空间转接时，共享处理会合并局部小弯。'),
 ('astar','有界 A*（六方向）','本地弯管状态搜索','2.1','local','非负圆弧计价、弯曲平面状态及有依据的剪枝；端点切向需沿坐标轴。'),
 ('rrt_connect','RRT-Connect','OMPL','2.0.1','BSD-3-Clause','两端生长搜索树，优先找到空间连通路线。'),
 ('aorrtc','AORRTC','OMPL','2.0.1 + PR1471 + guards1','BSD-3-Clause','先用双向树找到路线，再在代价约束下改善长度；采用上游 PR1471 与数值边界补丁，共用弯管检查。'),
 ('rrt_star','RRT*','OMPL','2.0.1','BSD-3-Clause','通过重连逐步降低折线路径长度。'),
 ('informed_rrt_star','Informed RRT*','OMPL','2.0.1','BSD-3-Clause','获得初解后在可能改善长度的区域继续采样。'),
 ('bit_star','BIT*','OMPL','2.0.1','BSD-3-Clause','批量采样与启发式搜索相结合。'),
 ('eit_star','EIT*','OMPL','2.0.1 + continuous1','BSD-3-Clause','非对称双向搜索，同时估计路径代价与碰撞检查工作量；全分辨率边检查接入公共连续碰撞校验，补丁来源单独记录。'),
 ('prm_star','PRM*','OMPL','2.0.1','BSD-3-Clause','构建概率路网。本版每次请求重新建网，未跨请求复用。'),
 ('lazy_prm_star','Lazy PRM*','OMPL','2.0.1','BSD-3-Clause','延迟检查路网边。本版每次请求重新建网。'),
 ('theta_star','Theta*（三维）','pathfinding3d','0.7.2','MIT','复用开源 Theta*；网格寻路后做精确线段检查和弯管适配。'),
 ('lazy_theta_star','Lazy Theta*（三维移植）','ChanJoon/3D-Astar-Path-Planners','dbe4d65010bf','MIT','从开源 C++ 版本移植：移除 ROS，替换几何查询，并修正无可见父节点时的处理。'),
 ('state_lattice','弯管基元搜索（90°）','本地有界 A* + 弯管基元','2.1','local','直段和 R 半径的 90° 圆弧基元；统一工艺计价与搜索统计，NetworkX Dijkstra 用作独立测试基准。'),
 ('slsqp','模板初值 + SLSQP','SciPy','1.16.2','BSD-3-Clause','从模板初值调整理论折点，优化固定 R 下的展开长度；属于局部优化。'),
]

def catalog():
    rows=[]
    for key,label,source,version,license_,description in _SPECS:
        available=True
        if key in OMPL_IDS: available=WORKER.is_file()
        if key=='theta_star':available=importlib.util.find_spec('pathfinding3d') is not None
        if key=='state_lattice':available=importlib.util.find_spec('networkx') is not None
        if key=='slsqp':available=importlib.util.find_spec('scipy') is not None
        url=('https://github.com/ompl/ompl/tree/2.0.1' if source=='OMPL' else
             'https://github.com/harisankar95/pathfinding3D' if key=='theta_star' else
             'https://github.com/ChanJoon/3D-Astar-Path-Planners/tree/dbe4d65010bff51fc090187f1fbf2705dbb3a208' if key=='lazy_theta_star' else
             'https://github.com/scipy/scipy/tree/v1.16.2' if key=='slsqp' else '')
        rows.append(dict(id=key,label=label,source=source,version=version,license=license_,description=description,
                         source_url=url,available=available))
    return rows

def options(raw):
    from planner import InputError, number
    algorithm=raw.get('algorithm','auto')
    if not isinstance(algorithm,str) or algorithm not in {x[0] for x in _SPECS}:
        raise InputError('未知算法，请从指定算法列表选择')
    if raw.get('centerline') is not None and algorithm not in ('auto',):
        raise InputError('指定中心线是直接校验模式；请清除 centerline 后运行指定算法')
    q=raw.get('planner_options',{})
    if not isinstance(q,dict):raise InputError('planner_options 必须为对象')
    defaults={'seed':7,'time_limit_s':3.,'max_iterations':6000,'grid_step_mm':20.,'attempts':3}
    bounds={'seed':(1,2147483647),'time_limit_s':(.1,20),'max_iterations':(10,100000),'grid_step_mm':(5,100),'attempts':(1,6)}
    extra={'search_method','search_pruning','max_search_work'}
    if set(q)-set(defaults)-extra:raise InputError('未知 planner_options 字段：'+', '.join(sorted(set(q)-set(defaults)-extra)))
    for k,value in defaults.items():
        v=number(q.get(k,value),k,*bounds[k])
        if k in ('seed','max_iterations','attempts'):
            if int(v)!=v:raise InputError(k+' 必须为整数')
            v=int(v)
        defaults[k]=v
    method=q.get('search_method','astar')
    if method not in ('astar','dijkstra'):raise InputError('search_method 必须为 astar 或 dijkstra')
    pruning=q.get('search_pruning',True)
    if not isinstance(pruning,bool):raise InputError('search_pruning 必须为布尔值')
    work=number(q.get('max_search_work',0),'max_search_work',0,10000000)
    if int(work)!=work:raise InputError('max_search_work 必须为整数')
    defaults.update(search_method=method,search_pruning=pruning,max_search_work=int(work))
    return algorithm,defaults

@timed('search_space')
def setup_space(p):
    from planner import add,sub,mul,expanded
    arm=2*p['radius_mm']+p['min_straight_mm']
    a=add(p['start'],mul(p['start_direction'],arm))
    b=sub(p['end'],mul(p['end_direction'],arm))
    margin=max(3*arm,100.)
    pad=p['diameter_mm']/2+p['clearance_mm']+p['radius_mm']+1.
    from collision import environment
    boxes=environment(p,pad)
    physical=environment(p,p['diameter_mm']/2+p['clearance_mm']+.02)
    # Nearby sockets may cover an otherwise valid straight lead with the extra
    # search-only bend-radius padding. Extend along the assigned axis until the
    # point is outside that padding; never tunnel through a physical obstacle.
    anchors=[]
    for point,direction in ((p['start'],p['start_direction']),(p['end'],mul(p['end_direction'],-1))):
        anchor=add(point,mul(direction,arm))
        for extra in (0,1,2,3,4,6):
            candidate=add(point,mul(direction,arm+extra*p['radius_mm']))
            if visible(candidate,candidate,boxes) and visible(point,candidate,physical):
                anchor=candidate;break
        anchors.append(anchor)
    a,b=anchors
    pts=[p['start'],p['end'],a,b]+[v for box in p['obstacles'] for v in (box['min'],box['max'])]
    bounds=[[min(v[k] for v in pts)-margin for k in range(3)],
            [max(v[k] for v in pts)+margin for k in range(3)]]
    return a,b,bounds,boxes

def visible(a,b,boxes):
    from collision import clear_segment
    return clear_segment(a,b,boxes)

def shortcut(path,boxes):
    """Common, deterministic visibility shortcut. Does not claim manufacturability."""
    if len(path)<3:return path
    out=[path[0]];i=0
    while i<len(path)-1:
        j=len(path)-1
        while j>i+1 and not visible(path[i],path[j],boxes):j-=1
        out.append(path[j]);i=j
    return out

def bend_shortcuts(mid,p,boxes):
    """Bounded search on this backend's ordered vertices with trim-aware edges.

    This does not sample another roadmap or call another planner. End anchors
    stay fixed; common fillet remains the final authority including self-contact.
    """
    import heapq
    from planner import simplify,dist,sub,unit,dot
    from planning_control import check
    nodes=simplify(mid)
    if len(nodes)>28:nodes=[nodes[round(i*(len(nodes)-1)/27)] for i in range(28)]
    nodes=[p['start']]+nodes+[p['end']]
    if len(nodes)<4:return
    r=p['radius_mm'];lm=p['min_straight_mm'];last=len(nodes)-1
    start_length=dist(nodes[0],nodes[1])
    if start_length<1e-7:return
    queue=[(start_length,0,[0,1],0.)];serial=itertools.count(1);seen={};visibility={};emitted=0;expanded=0
    deadline=time.perf_counter()+.04
    while queue and expanded<192 and time.perf_counter()<deadline:
        check();value,_,path,paid_trim=heapq.heappop(queue);prev,current=path[-2:];expanded+=1
        incoming=unit(sub(nodes[current],nodes[prev]));length=dist(nodes[prev],nodes[current])
        targets=[last] if current==last-1 else range(current+1,last)
        for nxt in targets:
            following=dist(nodes[current],nodes[nxt])
            if following<1e-7:continue
            outgoing=unit(sub(nodes[nxt],nodes[current]));cos=max(-1.,min(1.,dot(incoming,outgoing)))
            if cos<-1+1e-8:continue
            trim=r*math.sqrt(max(0.,(1-cos)/(1+cos)))
            required=max(lm,p.get('end_straight_mm',[0,0])[0]) if prev==0 else lm
            if length-paid_trim-trim<required-1e-7:continue
            if nxt==last and following-trim<max(lm,p.get('end_straight_mm',[0,0])[1])-1e-7:continue
            key=(current,nxt)
            if key not in visibility:visibility[key]=visible(nodes[current],nodes[nxt],boxes)
            if not visibility[key]:continue
            cost=value+following+30*int(cos<1-1e-8)
            state=(current,nxt,round(trim,5))
            if cost>=seen.get(state,float('inf')):continue
            seen[state]=cost
            if nxt==last:
                yield [nodes[i] for i in path+[nxt]];emitted+=1
                if emitted>=4:return
            else:heapq.heappush(queue,(cost,next(serial),path+[nxt],trim))

def adapt_paths(raw_paths,p,boxes,*,details=None):
    from planner import simplify,dist,segment_hits_box,segment_distance
    from collision import environment
    a,b,_,_=setup_space(p)
    # The bend-radius padding is an anchor/search heuristic, not a physical
    # collision constraint. Every emitted path still passes the shared fillet.
    boxes=environment(p,p['diameter_mm']/2+p['clearance_mm']+.01)
    if details is not None:
        details.update(envelope='tube_radius + clearance + 0.01 mm',raw_paths=len(raw_paths),
                       rejected_raw_paths=0,rejection_examples=[])
    seen=set()
    selected=raw_paths if len(raw_paths)<=12 else [raw_paths[0]]+raw_paths[-11:]
    for middle in selected:
        if not middle:continue
        mid=[tuple(x) for x in middle]
        if dist(mid[-1],a)<dist(mid[0],a):mid.reverse()
        if dist(mid[0],a)>1e-6:mid.insert(0,a)
        if dist(mid[-1],b)>1e-6:mid.append(b)
        obstruction=next(((x,y) for x,y in zip(mid,mid[1:]) if not visible(x,y,boxes)),None)
        if obstruction is not None:
            if details is not None:
                details['rejected_raw_paths']+=1
                if len(details['rejection_examples'])<3:
                    x,y=obstruction
                    ids=[o.get('id','') for o in boxes if segment_hits_box(x,y,o)]
                    ids += [c.get('id','') for c in boxes.capsules if segment_distance(x,y,c['a'],c['b'])<=c['radius']+1e-8]
                    details['rejection_examples'].append(dict(code='ADAPTER_PHYSICAL_COLLISION',
                        segment=[list(x),list(y)],obstacles=ids))
            continue
        variants=[shortcut(mid,boxes),list(reversed(shortcut(list(reversed(mid)),boxes))),mid]
        # Submit cheap candidates before any more expensive repair. A valid
        # shortcut must survive even if later adaptation exhausts the deadline.
        for v in variants[:2]:
            path=simplify([p['start']]+v+[p['end']])
            key=tuple(tuple(round(x,6) for x in q) for q in path)
            if key not in seen and len(path)<=40:seen.add(key);yield path
        guided=list(bend_shortcuts(mid,p,boxes))
        for path in guided:
            key=tuple(tuple(round(x,6) for x in q) for q in path)
            if key not in seen:seen.add(key);yield path
        # Bounded post-processing of THIS backend's route; originals remain.
        orthogonal=[]
        for order in itertools.permutations(range(3)):
            routed=[variants[1][0]];clear=True
            for target in variants[1][1:]:
                for axis in order:
                    q=list(routed[-1]);q[axis]=target[axis]
                    if dist(q,routed[-1])<1e-7:continue
                    if not visible(routed[-1],q,boxes):clear=False;break
                    routed.append(tuple(q))
                if not clear:break
            if clear:orthogonal.append(routed)
        variants=variants[:2]+orthogonal+variants[2:]
        # Retain a few alternative visibility shortcuts rather than only one greedy route.
        for i in range(1,len(mid)-1):
            variants.append(shortcut(mid[:i+1],boxes)+shortcut(mid[i:],boxes)[1:])
            if len(variants)>=12:break
        for v in variants:
            path=simplify([p['start']]+v+[p['end']])
            key=tuple(tuple(round(x,6) for x in q) for q in path)
            if key not in seen and len(path)<=40:
                seen.add(key);yield path
                if len(seen)>=36:return

def run(algorithm,p,q,examine,*,execution=None):
    from planner import InputError
    info=next(x for x in catalog() if x['id']==algorithm)
    if not info['available']:
        raise InputError('算法依赖不可用，请运行 bending_demo/setup_algorithms.ps1：'+info['label'])
    meta={'requested_algorithm':algorithm,'actual_algorithm':algorithm,'source':info,
          'options':q,'attempts':[],'postprocess':'none','fallback_used':False}
    if execution is not None:execution.update(meta);meta=execution
    if algorithm in OMPL_IDS:
        a,b,bounds,boxes=setup_space(p)
        from collision import environment
        boxes=environment(p,p['diameter_mm']/2+p['clearance_mm']+.01)
        meta['postprocess']='endpoint_anchors + trim_aware_shortcuts + bounded_orthogonal_variants + fixed_radius_fillet'
        meta['worker_sha256']=HASHES.get('native/bin/planner_worker.exe')
        meta['search_space']={'start_anchor':a,'end_anchor':b,'bounds':bounds,'obstacle_extra_margin_mm':.01,
            'collision_envelope':'tube_radius + original clearance + 0.01 mm; bend radius checked on finished fillet',
            'collision_geometry':p.get('collision_geometry'),
            'anchor_rule':'2R + minimum straight; extend axially by up to 6R past search-only padding if the physical lead is clear'}
        for attempt in range(q['attempts']):
            request={'algorithm':algorithm,'start':a,'end':b,'bounds':bounds,'boxes':boxes,
                     'capsules':getattr(boxes,'capsules',[]),
                     'seed':q['seed']+attempt,'time_limit_s':q['time_limit_s']/q['attempts'],
                     'max_iterations':q['max_iterations']//q['attempts']+int(attempt<q['max_iterations']%q['attempts']),
                     'range_mm':2*p['radius_mm']+p['min_straight_mm']}
            try:
                from planning_control import process
                process_started=time.perf_counter();count('native_processes')
                proc=process([str(WORKER)],json.dumps(request),request['time_limit_s']+5)
            except subprocess.TimeoutExpired:
                meta['attempts'].append({'seed':request['seed'],'planner_status':'WORKER_TIMEOUT'});continue
            if proc.returncode:raise InputError(f'OMPL 执行失败（{proc.returncode:#x}）：'+proc.stderr[-500:])
            response=json.loads(proc.stdout);raw_paths=response.pop('paths')
            wall_ms=(time.perf_counter()-process_started)*1000
            observe_ms('native_backend',response.get('backend_elapsed_s',0)*1000)
            observe_ms('native_search',response.get('search_elapsed_s',0)*1000)
            observe_ms('native_collision',response.get('collision_elapsed_s',0)*1000)
            observe_ms('native_ipc_residual',wall_ms-response.get('backend_elapsed_s',0)*1000)
            count('native_motion_checks',response.get('motion_checks',0))
            response['raw_paths']=raw_paths
            meta['attempts'].append(response)
            # Approximate paths must never be accepted as exact endpoint solutions.
            if not response['exact_solution']:continue
            response['adaptation']={}
            for path in adapt_paths(raw_paths,p,boxes,details=response['adaptation']):examine(info['label']+' + 弯管适配',path)
    elif algorithm in ('theta_star','lazy_theta_star'):
        from grid_planners import grid_search
        a,b,bounds,boxes=setup_space(p)
        meta['postprocess']='grid_endpoint_connectors + shared_visibility_shortcut + fixed_radius_fillet'
        paths,details=grid_search(algorithm,a,b,bounds,boxes,q)
        meta['attempts'].append(details)
        details['adaptation']={}
        for path in adapt_paths(paths,p,boxes,details=details['adaptation']):examine(info['label']+' + 弯管适配',path)
    elif algorithm=='state_lattice':
        from tube_lattice import lattice_search
        path,details=lattice_search(p,q);meta['attempts'].append(details)
        if path:examine(info['label'],path)
    elif algorithm=='slsqp':
        from tube_optimization import optimize
        details=optimize(p,q,examine);meta['attempts'].append(details)
    if p.get('evaluation',{}).get('regularity_weight',0)>0 and (algorithm in OMPL_IDS or algorithm in ('theta_star','lazy_theta_star')):
        meta['postprocess']+=' + bounded_orthogonal_variants (original retained)'
    return meta
