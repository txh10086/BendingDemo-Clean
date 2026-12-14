"""Bounded multi-port layout/route search using NetworkX and existing tube planners.

Topology candidates are heuristics, never proof of pneumatic function or
continuous-space optimality. Only complete, independently checked trees pass.
"""
from __future__ import annotations
from fitting_catalog import is_manufacturer
from point_cloud_contact import is_installed_outlet
import copy,itertools,json,math,re,time
from collections import Counter
from pathlib import Path
import networkx as nx
from scipy.optimize import linear_sum_assignment
from planner import validate,solve,fillet,InputError,GeometryError,dist,add,sub,mul,dot,unit,EPS,AXES
from fittings import specs,instance,locked_instance,plug_for,digest,ROTATIONS,box_overlap,fitting_layout_valid,endpoint_map,check_topology,mounting_edges
from collision import bounds,bbox_distance,tube_capsules,pipe_clearance,segment_box_distance
from evaluation import config,reference,tube_metrics,aggregate,rank,archive
from planning_control import scope,check,remaining,SearchStopped,profiled,timed,stage,count,counter_snapshot
VERSION='tube-network/1.0'

def identifier(value,label):
    if not isinstance(value,str) or not re.fullmatch(r'[\w\-]{1,40}',value):raise InputError(label+'需为1至40位文字、数字、下划线或短横线')
    return value

@timed('network_normalize')
def normalize(raw):
    from planner import vector,number
    from algorithms import options
    if not isinstance(raw,dict):raise InputError('网络任务必须是对象')
    from network_baseline import resolve
    raw=resolve(raw)
    ports=raw.get('ports')
    if not isinstance(ports,list) or not 2<=len(ports)<=64:raise InputError('网络需含2至64个气口，每组2至8个')
    dummy={**raw,'start':[0,0,0],'end':[100,0,0],'start_direction':[1,0,0],'end_direction':[1,0,0],
           'radius_mm':raw.get('radius_mm',25),'min_straight_mm':raw.get('min_straight_mm',20),'clearance_mm':raw.get('clearance_mm',1)}
    dummy.pop('centerline',None);base=validate(dummy)
    base.pop('start');base.pop('end');base.pop('start_direction');base.pop('end_direction')
    diameter=base['diameter_mm'];outports=[];seen=set();groups={}
    for p in ports:
        if not isinstance(p,dict):raise InputError('气口必须是对象')
        id_=identifier(p.get('id'),'气口ID');group=identifier(p.get('group','G1'),'气路组')
        if id_ in seen:raise InputError('气口ID重复')
        seen.add(id_);position=list(vector(p.get('position'),'气口位置'))
        try:axis=list(unit(vector(p.get('axis'),'朝外轴线')))
        except ValueError:raise InputError('气口朝外轴线不能为零')
        d=number(p.get('diameter_mm',diameter),'气口管径',.1,1000)
        connection=p.get('connection_spec',f'tube-{diameter:g}')
        if d!=diameter or connection!=f'tube-{diameter:g}':raise InputError('当前等径接头库与气口规格不兼容')
        insertion=number(p.get('insertion_mm',0),'设备气口插入深度',0,1000)
        straight=number(p.get('min_straight_mm',25),'气口端部净直段',0,1000)
        if straight<insertion:raise InputError('气口直段不得短于插入深度')
        q={'id':id_,'label':str(p.get('label',id_))[:80],'group':group,'position':position,'axis':axis,
           'seat':list(sub(position,mul(axis,insertion))),'insertion_mm':insertion,'min_straight_mm':straight,
           'diameter_mm':d,'connection_spec':connection,'owner':str(p.get('owner',''))}
        if 'pose_source' in p:
            if not isinstance(p['pose_source'],dict) or len(json.dumps(p['pose_source']))>3000: raise InputError('气口位姿来源无效')
            q['pose_source']=copy.deepcopy(p['pose_source'])
        if 'pose_quaternion_wxyz' in p:
            from fitting_catalog import pose_quaternion
            q['pose_quaternion_wxyz']=pose_quaternion(p['pose_quaternion_wxyz'])
        if base.get('scene',{}).get('id','').startswith(('network_front_','benchmark_')) and (id_=='TEST' or p.get('owner')=='port-TEST'):
            raise InputError('旧场景的压力表表盘TEST气口已删除，请重新载入当前场景；表盘不是管路接口')
        if 'adapter' in p:
            if p['adapter'] not in ('direct','auto','required'):raise InputError('设备口转接方式必须为direct、auto或required')
            q['adapter']=p['adapter']
        if is_manufacturer(raw.get('fitting_catalog')) and not is_installed_outlet(p):
            from fitting_catalog import normalize_port
            normalize_port(p,q,diameter,version=raw['fitting_catalog'])
        if 'scan_contact_mode' in p:
            from point_cloud_contact import normalize_port as normalize_scan_contact
            normalize_scan_contact(p,q,base,raw.get('fitting_catalog'))
        outports.append(q);groups.setdefault(group,[]).append(id_)
    if any(not 2<=len(v)<=8 for v in groups.values()):raise InputError('每组必须有2至8个气口')
    catalogue=specs(diameter,raw.get('fitting_specs'),raw.get('fitting_catalog'))
    if raw.get('fitting_catalog_sha256') and raw['fitting_catalog_sha256']!=digest(catalogue):raise InputError('接头库版本或尺寸已变更')
    opts=raw.get('network_options',{})
    if not isinstance(opts,dict) or set(opts)-{'time_limit_s','max_layouts','beam_width','layout_step_mm','bounds','allow_kinds','mounting_zones','port_escape_mm','stop_after_first_solution','layout_strategy','effort_policy','exact_alignment','conflict_reroute','joint_pose_search','direct_mount_tees'}:raise InputError('未知网络搜索参数')
    settings={}
    for key in ('exact_alignment','conflict_reroute','joint_pose_search','direct_mount_tees'):
        if key in opts:
            if not isinstance(opts[key],bool):raise InputError(key+'需为布尔值')
            settings[key]=opts[key]
    from fitting_catalog import VERSION as CURRENT_CATALOGUE
    if 'direct_mount_tees' not in settings and raw.get('fitting_catalog')==CURRENT_CATALOGUE:
        settings['direct_mount_tees']=True
    if settings.get('direct_mount_tees') and raw.get('fitting_catalog')!=CURRENT_CATALOGUE:
        raise InputError('直装三通需先选择Swagelok + Hy-Lok组合厂家目录')
    from layout_search import STRATEGIES
    settings['layout_strategy']=opts.get('layout_strategy','baseline')
    settings['effort_policy']=opts.get('effort_policy','adaptive')
    if settings['effort_policy'] not in ('fixed','adaptive'):raise InputError('effort_policy 必须为 fixed 或 adaptive')
    if not isinstance(settings['layout_strategy'],str) or settings['layout_strategy'] not in STRATEGIES:raise InputError('未知接头布局策略')
    for k,default,lo,hi in [('time_limit_s',60,.1,1800),('max_layouts',12,1,256),('beam_width',8,1,16),('layout_step_mm',20,5,100)]:
        settings[k]=number(opts.get(k,default),k,lo,hi)
        if k in ('max_layouts','beam_width'):
            if int(settings[k])!=settings[k]:raise InputError(k+'需为整数')
            settings[k]=int(settings[k])
    settings['allow_kinds']=opts.get('allow_kinds',list(catalogue) if is_manufacturer(raw.get('fitting_catalog')) else ['tee','cross','union','elbow','manifold2','manifold4','manifold6'])
    if 'stop_after_first_solution' in opts:
        if not isinstance(opts['stop_after_first_solution'],bool):raise InputError('首个完整解停止需为布尔值')
        settings['stop_after_first_solution']=opts['stop_after_first_solution']
    if not isinstance(settings['allow_kinds'],list) or not settings['allow_kinds'] or set(settings['allow_kinds'])-set(catalogue):raise InputError('接头允许列表错误')
    if any(x.get('adapter')=='required' for x in outports) and 'elbow' not in settings['allow_kinds']:raise InputError('设备口要求90°弯头，但接头库未允许elbow')
    pts=[p['position'] for p in outports]+[v for box in base['obstacles'] for v in (box['min'],box['max'])]
    settings['bounds']=opts.get('bounds',[[min(v[k] for v in pts)-150 for k in range(3)],[max(v[k] for v in pts)+150 for k in range(3)]])
    if not isinstance(settings['bounds'],list) or len(settings['bounds'])!=2:raise InputError('接头搜索范围需为两组三维坐标')
    settings['bounds']=[list(vector(v,'接头搜索范围')) for v in settings['bounds']]
    if len(settings['bounds'])!=2 or any(a>=b for a,b in zip(*settings['bounds'])):raise InputError('接头搜索范围错误')
    if 'port_escape_mm' in opts:settings['port_escape_mm']=number(opts['port_escape_mm'],'设备口出管预留',0,300)
    if 'mounting_zones' in opts:
        zones=opts['mounting_zones']
        if not isinstance(zones,list) or len(zones)>12:raise InputError('最多支持12个接头安装区')
        settings['mounting_zones']=[]
        for z in zones:
            if not isinstance(z,dict) or set(z)-{'name','group','min','max'}:raise InputError('接头安装区字段错误')
            lo=list(vector(z.get('min'),'安装区下界'));hi=list(vector(z.get('max'),'安装区上界'))
            if any(a>=b for a,b in zip(lo,hi)):raise InputError('安装区下界必须小于上界')
            group=z.get('group','*')
            if group!='*' and group not in groups:raise InputError('安装区所属气路不存在')
            settings['mounting_zones'].append(dict(name=str(z.get('name','安装区'))[:60],group=group,min=lo,max=hi))
    locked=[];fids=set()
    if not isinstance(raw.get('locked_fittings',[]),list):raise InputError('锁定接头需为列表')
    for f in raw.get('locked_fittings',[]):
        if not isinstance(f,dict):raise InputError('锁定接头需为对象')
        id_=identifier(f.get('id'),'接头ID')
        if id_ in seen or id_ in fids:raise InputError('接头ID重复')
        fids.add(id_);g=f.get('group','G1')
        if g not in groups:raise InputError('锁定接头所属气路不存在')
        kind=f.get('kind')
        if kind not in catalogue or kind=='plug':raise InputError('锁定接头类型错误')
        selected_spec=catalogue[kind]
        if is_manufacturer(raw.get('fitting_catalog')) and (kind in ('union','elbow') or (kind=='tee' and f.get('mount'))):
            from fitting_catalog import spec_for
            mount=f.get('mount',{})
            device=next((x for x in outports if x['id']==mount.get('device_port')),None)
            if device is None or is_installed_outlet(device):raise InputError('厂家RT接头需指定实际Rc设备气口安装关系')
            selected_spec=spec_for(kind,diameter,device['port_thread'],{k:catalogue[kind][k] for k in ('min_straight_mm','maintenance_mm')},version=raw['fitting_catalog'])
        if f.get('part_number') and f['part_number']!=selected_spec.get('part_number'):raise InputError('锁定接头型号与当前管径和气口螺纹不匹配')
        obj=instance(kind,id_,f.get('center'),f.get('orientation',0),selected_spec,g,True,rotation_matrix=f.get('rotation_matrix'))
        locked.append({'id':id_,'kind':kind,'center':obj['center'],'orientation':obj['orientation'],'group':g})
        if obj.get('part_number'):locked[-1]['part_number']=obj['part_number']
        if obj.get('rotation_matrix'):locked[-1]['rotation_matrix']=obj['rotation_matrix']
        if f.get('mount'):
            if not isinstance(f['mount'],dict):raise InputError('设备口安装关系需为对象')
            locked[-1]['mount']=copy.deepcopy(f['mount'])
    algorithm,planneropts=options({**raw,'algorithm':raw.get('algorithm','rrt_connect'),
        'planner_options':raw.get('planner_options',{'seed':7,'time_limit_s':1,'max_iterations':6000,'grid_step_mm':20,'attempts':2})})
    base.update(schema_version=VERSION,name=str(raw.get('name','多气口网络'))[:120],ports=outports,groups=groups,
        locked_fittings=locked,connections=copy.deepcopy(raw.get('connections',[])),
        fitting_specs=raw.get('fitting_specs',{}),fitting_catalog_sha256=digest(catalogue),
        algorithm=algorithm,planner_options=planneropts,network_options=settings,evaluation=config(raw.get('evaluation')))
    if raw.get('fitting_catalog'):base['fitting_catalog']=raw['fitting_catalog']
    # The same fixed network normalization is used while choosing each tube.
    # Recompute on replay rather than trusting an obsolete caller-supplied scale.
    base['search_reference']=reference([[x['position'] for x in outports if x['group']==g] for g in groups])
    if not isinstance(base['connections'],list):raise InputError('连接表需为列表')
    if base['connections']:
        nodes=[locked_instance(f,catalogue) for f in locked]
        check_topology(base,nodes,base['connections'])
    if 'initial_tubes' in raw:
        hints=raw['initial_tubes']
        if not base['connections'] or not isinstance(hints,list) or len(hints)>len(base['connections']):
            raise InputError('旧管路需对应明确连接表，数量不得超过连接数')
        known={tuple(sorted(e)) for e in base['connections']};seen_hints=set();initial=[]
        for hint in hints:
            if not isinstance(hint,dict):raise InputError('旧管路需为对象')
            edge=hint.get('connection');vertices=hint.get('vertices')
            if not isinstance(edge,list) or len(edge)!=2 or any(not isinstance(x,str) for x in edge):raise InputError('旧管路连接无效')
            key=tuple(sorted(edge))
            if key not in known or key in seen_hints:raise InputError('旧管路连接重复或不属于当前任务')
            if not isinstance(vertices,list) or not 2<=len(vertices)<=256:raise InputError('旧管路需含2至256个折点')
            execution=hint.get('execution',{})
            if not isinstance(execution,dict):raise InputError('旧管路来源无效')
            initial.append(dict(connection=list(edge),vertices=[list(vector(v,'旧管路折点')) for v in vertices],execution=copy.deepcopy(execution)))
            seen_hints.add(key)
        base['initial_tubes']=initial
    return base,catalogue

@timed('topology_seed')
def topology_seed(ports,p):
    from networkx.algorithms.approximation import steiner_tree
    step=p['network_options']['layout_step_mm'];points=[x['position'] for x in ports]
    center=[round(sum(v[k] for v in points)/len(points)/step)*step for k in range(3)]
    intersections=[]
    for a,b in itertools.combinations(ports,2):
        u,v=a['axis'],b['axis'];cosine=dot(u,v);den=1-cosine*cosine
        if den<1e-8:continue
        offset=sub(b['position'],a['position']);ru,rv=dot(offset,u),dot(offset,v)
        t=(ru-cosine*rv)/den;s=(cosine*ru-rv)/den
        qa=add(a['position'],mul(u,t));qb=add(b['position'],mul(v,s))
        if t>50 and s>50 and dist(qa,qb)<1e-5:
            intersections.append([round(x/step)*step for x in qa])
    positions=[center]+intersections
    for axis in range(3):
        for off in (-120,-80,-40,40,80,120):
            q=center.copy();q[axis]+=round(off/step)*step;positions.append(q)
    for pt in points:
        positions.append([round(x/step)*step for x in pt])
    for o in p['obstacles']:
        for axis in range(3):
            for value in (o['min'][axis]-80,o['max'][axis]+80):
                q=center.copy();q[axis]=round(value/step)*step;positions.append(q)
    low,high=p['network_options']['bounds']
    positions=[v for v in positions if all(low[k]+35<=v[k]<=high[k]-35 for k in range(3))]
    unique={tuple(v):v for v in positions};positions=list(unique.values())
    positions.sort(key=lambda v:(sum(dist(v,q) for q in points),v));positions=positions[:48]
    graph=nx.Graph();terminals=[x['id'] for x in ports];coords={x['id']:x['position'] for x in ports}
    coords.update({'junction-'+str(i):v for i,v in enumerate(positions)})
    for id_,pos in coords.items():graph.add_node(id_,position=pos)
    for (a,u),(b,v) in itertools.combinations(coords.items(),2):graph.add_edge(a,b,weight=dist(u,v))
    terminal_graph=graph.subgraph(terminals).copy();mst=nx.minimum_spanning_tree(terminal_graph,weight='weight')
    tree=steiner_tree(graph,terminals,method='mehlhorn',weight='weight')
    order=list(nx.dfs_preorder_nodes(mst,terminals[0]))
    junctions=[coords[k] for k in tree if k not in terminals]
    centers=[v for v in intersections if v in positions]+[center]+[v for v in junctions+positions if v!=center]
    centers=list({tuple(v):v for v in centers}.values())
    record={'source':'NetworkX','version':nx.__version__,'methods':['minimum_spanning_tree','steiner_tree(method=mehlhorn)'],
        'graph_model':'Finite Euclidean candidate graph; physical obstacle and fitting tests follow',
        'mst_edges':list(mst.edges()),'steiner_edges':list(tree.edges()),'junction_positions':junctions,
        'axis_intersection_positions':intersections}
    return order,centers or [center],record

@timed('socket_assignment')
def build_assigned(kinds,centers,ports,order,catalogue,group,locked=(),environment_task=None,plane_normal=None,orientations=None):
    """Connect fitting nodes as a chain, then assign individual sockets with scipy."""
    nodes=[];fixed={f['id']:f for f in locked}
    for i,kind in enumerate(kinds):
        id_=locked[i]['id'] if i<len(locked) else group+'-F'+str(i+1)
        if i<len(locked):
            f=locked[i];nodes.append(locked_instance(f,catalogue))
        else:nodes.append(instance(kind,id_,centers[i],0,catalogue[kind],group))
    if not nodes:
        return [],[[order[0],order[1]]]
    capacities=[len(f['ports'])-(int(i>0)+int(i<len(nodes)-1)) for i,f in enumerate(nodes)]
    if min(capacities)<0 or sum(capacities)<len(ports):return None
    node_edges=[(i,i+1) for i in range(len(nodes)-1)]
    assignment={i:[] for i in range(len(nodes))}
    for i,j in node_edges:assignment[i].append(('f',j));assignment[j].append(('f',i))
    portmap={p['id']:p for p in ports}
    # Place terminals into fitting leaf slots before choosing physical sockets.
    # Squared distance discourages crossing far-away branches in a tee chain.
    slots=[i for i,capacity in enumerate(capacities) for _ in range(capacity)]
    costs=[[dist(portmap[id_]['seat'],nodes[i]['center'])**2 for i in slots] for id_ in order]
    rows,cols=linear_sum_assignment(costs)
    for row,col in zip(rows,cols):assignment[slots[col]].append(('p',order[row]))
    choices={}
    for i,node in enumerate(nodes):
        check();targets=assignment[i]
        targets_pos=[nodes[t]['center'] if kind=='f' else portmap[t]['seat'] for kind,t in targets]
        best=None
        for orientation in ([node['orientation']] if node['locked'] else [orientations[i]] if orientations is not None else range(24)):
            if plane_normal is not None and not node['locked'] and abs(ROTATIONS[orientation][plane_normal][2])!=1:continue
            f=instance(node['kind'],node['id'],node['center'],orientation,catalogue[node['kind']],group,node['locked'])
            costs=[]
            for pos in targets_pos:
                row=[]
                for outlet in f['ports']:
                    delta=sub(pos,outlet['seat']);direction=unit(delta) if dist(pos,outlet['seat'])>EPS else outlet['axis']
                    penalty=0
                    if environment_task:
                        from planner import segment_hits_box,expanded
                        q=environment_task;pad=q['diameter_mm']/2+q['clearance_mm']
                        # Check the entire physical lead-in before preferring a
                        # socket pointing into the actuator or its support rail.
                        reach=outlet['min_straight_mm']+2*q['radius_mm']+q['min_straight_mm']
                        anchor=add(outlet['seat'],mul(outlet['axis'],reach))
                        if any(segment_hits_box(outlet['seat'],anchor,expanded(o,pad)) or
                               segment_hits_box(anchor,anchor,expanded(o,pad+q['radius_mm']+1)) for o in q['obstacles']):penalty=100000
                    row.append(dist(pos,outlet['seat'])+90*(1-dot(direction,outlet['axis']))+penalty)
                costs.append(row)
            ii,jj=linear_sum_assignment(costs)
            value=sum(costs[a][b] for a,b in zip(ii,jj))
            if best is None or value<best[0]-EPS:best=(value,f,{targets[a]:f['ports'][b]['id'] for a,b in zip(ii,jj)})
        nodes[i]=best[1];choices[i]=best[2]
    edges=[]
    for i,j in node_edges:edges.append([choices[i][('f',j)],choices[j][('f',i)]])
    for i,targets in assignment.items():
        edges.extend([[terminal,choices[i][('p',terminal)]] for kind,terminal in targets if kind=='p'])
    used={v for edge in edges for v in edge};plugs=[]
    for f in nodes:
        for outlet in f['ports']:
            if outlet['id'] not in used:plugs.append(plug_for(f,outlet))
    return nodes+plugs,edges

def group_layouts(ports,p,catalogue,group):
    order,centers,source=topology_seed(ports,p);n=len(ports)
    locked=[f for f in p['locked_fittings'] if f['group']==group]
    explicit=p['connections']
    if explicit:
        nodes=[locked_instance(f,catalogue) for f in locked]
        ids={x['id'] for x in ports}|{x['id'] for f in nodes for x in f['ports']}
        edges=[edge for edge in explicit if isinstance(edge,list) and len(edge)==2 and all(v in ids for v in edge)]
        used={v for e in edges+mounting_edges(p,nodes) for v in e}
        nodes+= [plug_for(f,o) for f in list(nodes) for o in f['ports'] if o['id'] not in used]
        yield {'fittings':nodes,'edges':edges,'layout_method':'locked_explicit','topology_source':source};return
    allowed=p['network_options']['allow_kinds'];variants=[]
    if locked:
        kinds=[f['kind'] for f in locked]
        while sum(len(instance(k,'X',[0,0,0],0,catalogue[k])['ports']) for k in kinds)-2*(len(kinds)-1)<n:
            if 'tee' not in allowed:return
            kinds.append('tee')
        variants=[kinds]
    elif n==2:
        variants=[[]]
        # When device-mouth elbows are explicitly enabled, explore their real
        # mounting interfaces first instead of also sprinkling floating elbows.
        if not is_manufacturer(p.get('fitting_catalog')):
            if 'elbow' in allowed and not any(x.get('adapter') in ('auto','required') for x in ports):variants.append(['elbow'])
            if 'union' in allowed:variants.append(['union'])
    else:
        if n==3 and 'tee' in allowed:variants.append(['tee'])
        if n==4 and 'cross' in allowed:variants.append(['cross'])
        for count in (2,4,6):
            kind='manifold'+str(count)
            if count+1>=n and kind in allowed:variants.append([kind]);break
        if 'tee' in allowed and n>3:variants.append(['tee']*(n-2))
    if p['network_options']['layout_strategy']=='feedback' or any(x.get('adapter')=='required' for x in ports) or is_manufacturer(p.get('fitting_catalog')):
        from layout_search import broad_layouts
        yield from broad_layouts(ports,p,catalogue,group,variants,locked,order,centers,source)
        return
    # Round-robin topology families ensures the geometric lower bound doesn't erase a family.
    spacing=max(140,2*(p['radius_mm']+p['min_straight_mm'])+64)
    zones=[z for z in p['network_options'].get('mounting_zones',[]) if z['group'] in ('*',group)]
    zone_names={}
    if zones and not locked:
        centers=[];step=p['network_options']['layout_step_mm']
        # Interleave installation regions before local refinements, so a budget
        # cannot consume every layout on nearly identical centroid offsets.
        for offset in ((0,0,0),(-40,0,0),(40,0,0),(0,-20,0),(0,20,0),(0,0,20)):
            for z in zones:
                center=[round(((z['min'][k]+z['max'][k])/2+offset[k])/step)*step for k in range(3)]
                if all(z['min'][k]<=center[k]<=z['max'][k] for k in range(3)) and center not in centers:
                    centers.append(center);zone_names[tuple(center)]=z['name']
    emitted=set();feedback=p['network_options']['layout_strategy']=='feedback'
    from layout_search import adapter_layouts,signature as physical_signature
    def family(kinds):
        count_centers=min(p['network_options']['max_layouts'],len(centers))
        # Explore each installation region before spending its quota on local
        # planes/adapters. This keeps a blocked front panel from starving above/below.
        regional=min(count_centers,max(1,len(zones)))
        trials=[(i,None,False) for i in range(regional)] if feedback else []
        planes=[None,1,2,0] if feedback and kinds and not locked else [None]
        trials += [(i,plane,feedback) for i in range(count_centers) for plane in planes]
        for index,plane,details in trials:
            center=centers[index]
            leaves=[x for x in ports if x['id']!=order[0]] if n>3 else ports
            axis=max(range(3),key=lambda k:max(x['position'][k] for x in leaves)-min(x['position'][k] for x in leaves))
            positions=[]
            compact_spacing=math.ceil((2*catalogue['tee']['arm_mm']+p['clearance_mm']+4)/p['network_options']['layout_step_mm'])*p['network_options']['layout_step_mm']
            chosen_spacing=compact_spacing if feedback and index%2==0 else spacing
            for j in range(len(kinds)):
                pos=list(center);pos[axis]+=(j-(len(kinds)-1)/2)*chosen_spacing
                step=p['network_options']['layout_step_mm'];positions.append([round(v/step)*step for v in pos])
            # Global best proxy plus both alternative physical planes. A single
            # proxy winner must not silently remove vertical tee/cross layouts.
            result=build_assigned(kinds,positions,ports,order,catalogue,group,locked,p if zones else None,plane)
            if result:
                fittings,edges=result
                if fitting_layout_valid(fittings,p):
                    layout={'fittings':fittings,'edges':edges,'layout_method':' + '.join(kinds) or 'direct','topology_source':source,
                           'mounting_zone':zone_names.get(tuple(center),'自动空间布局')}
                    key=physical_signature((layout,))
                    if key not in emitted:emitted.add(key);yield layout
                    if details:
                        for adapted in adapter_layouts(layout,ports,p,catalogue):
                            key=physical_signature((adapted,))
                            if key not in emitted:emitted.add(key);yield adapted
    generators=[iter(family(kinds)) for kinds in variants]
    while generators:
        remaining=[]
        for generator in generators:
            try:yield next(generator);remaining.append(generator)
            except StopIteration:pass
        generators=remaining

def subdivide_long_edges(layout,p,catalogue):
    """Unions split mandatory over-length connections; endpoints remain physical sockets."""
    if is_manufacturer(p.get('fitting_catalog')):return layout
    limit=p['machine_limits'].get('max_length_mm')
    if not limit or 'union' not in p['network_options']['allow_kinds']:return layout
    fittings=copy.deepcopy(layout['fittings']);em=endpoint_map(p,fittings);edges=[];count=0
    for edge in layout['edges']:
        a,b=map(em.get,edge);length=dist(a['seat'],b['seat'])
        splits=min(8,max(0,math.ceil(length/limit)-1))
        prior=edge[0]
        for i in range(splits):
            count+=1;center=list(add(a['seat'],mul(sub(b['seat'],a['seat']),(i+1)/(splits+1))))
            step=p['network_options']['layout_step_mm'];center=[round(v/step)*step for v in center]
            axis=max(range(3),key=lambda k:abs(b['seat'][k]-a['seat'][k]))
            direction=[0,0,0];direction[axis]=1 if b['seat'][axis]>=a['seat'][axis] else -1
            from fittings import mv
            ori=next(j for j,r in enumerate(ROTATIONS) if mv(r,[1,0,0])==direction)
            f=instance('union',a['group']+'-J'+str(count),center,ori,catalogue['union'],a['group'])
            fittings.append(f);edges.append([prior,f['ports'][0]['id']]);prior=f['ports'][1]['id']
        edges.append([prior,edge[1]])
    return {**layout,'fittings':fittings,'edges':edges,'layout_method':layout['layout_method']+(' + length unions' if count else '')}

def fitting_boxes(fittings):
    boxes=[]
    for f in fittings:
        margin=f.get('spec',{}).get('maintenance_mm',0)
        boxes.extend({**o,'min':[x-margin for x in o['min']],'max':[x+margin for x in o['max']],
                      **({'_padding_mm':o.get('_padding_mm',0)+margin} if o.get('geometry') else {})} for o in f['obstacles'])
    return boxes

def approaches(a,b,p,fittings):
    maintenance={f['id']:f.get('spec',{}).get('maintenance_mm',0) for f in fittings}
    radius=p['diameter_mm']/2;clearance=p['clearance_mm']
    arms=[max(x['min_straight_mm'],x['insertion_mm']+radius+clearance+maintenance.get(x['owner'],0)+.05) for x in (a,b)]
    contacts=[{**x,'contact_length':arms[i]+radius+clearance+1} for i,x in enumerate((a,b)) if x['owner'] and not is_installed_outlet(x)]
    if p.get('point_cloud'):
        from point_cloud_contact import socket_contacts
        contacts.extend(socket_contacts((a,b),p,fittings,arms))
    return arms,contacts

def refinement_context(candidate,p):
    """Exact local context inside the existing bounded per-run route cache."""
    keys=('start','end','start_direction','end_direction','end_straight_mm',
          'diameter_mm','wall_mm','radius_mm','min_straight_mm','clearance_mm','pipe_clearance_mm',
          'machine_limits','obstacles','capsules','_contacts','evaluation',
          'search_reference','equipment_reference','algorithm','routing_style','local_spatial_bends')
    return 'refine:'+digest(dict(vertices=candidate['vertices'],context={k:p.get(k) for k in keys}))


def refinement_targets(item,edges,endpoints,p,ref):
    """Select at most two costly parent tubes, then unmeasured long connections."""
    if p.get('_first_feasible'):return set()
    from evaluation import score
    parent={tuple(sorted(t['connection'])):t for t in item.get('reuse',())}
    def priority(edge):
        tube=parent.get(tuple(sorted(edge)))
        distance=dist(endpoints[edge[0]]['seat'],endpoints[edge[1]]['seat'])
        return (1,score(tube['metrics'],p['evaluation'],ref)['score'],distance) if tube and tube.get('metrics') else (0,0,distance)
    return {tuple(sorted(edge)) for edge in sorted(edges,key=priority,reverse=True)[:2]}


def time_truncated_success(record):
    """Count a cache hit as time-truncated only when the stored success says so."""
    if not isinstance(record,dict) or not record.get('candidates'):return False
    attempts=(record.get('execution') or {}).get('attempts')
    if not isinstance(attempts,list):return False
    for attempt in attempts:
        if not isinstance(attempt,dict):continue
        if attempt.get('budget_reason')=='time_limit' or attempt.get('termination')=='time_limit':return True
    return False

@timed('route_edge')
def route_edge(edge,p,fittings,occupied,cache,seed_offset,reuse=()):
    from axis_connector import route_edge as axis_precheck
    installed=[port for port in p['ports'] if port['id'] in edge and is_installed_outlet(port)]
    if installed:
        from point_cloud_contact import outlet_lead_check
        endpoints=endpoint_map(p,fittings)
        contacts=approaches(endpoints[edge[0]],endpoints[edge[1]],p,fittings)[1]
        blocked=[row for row in (outlet_lead_check(port,p,contacts) for port in installed) if not row['valid']]
        if blocked:
            return [],dict(code='OUTLET_LEAD_COLLISION',connection=edge,outlets=blocked)
    return axis_precheck(edge,p,fittings,occupied,cache,seed_offset,reuse,fallback=_route_edge_search)


def _route_edge_search(edge,p,fittings,occupied,cache,seed_offset,reuse=()):
    from algorithms import catalog
    edge_deadline=__import__('time').monotonic()+remaining(p['planner_options']['time_limit_s'])
    em=endpoint_map(p,fittings);a,b=map(em.get,edge)
    if dist(a['seat'],b['seat'])<EPS:return [],{'code':'COINCIDENT_SOCKETS','connection':edge}
    radius=p['diameter_mm']/2;clearance=p['clearance_mm']
    arms,contacts=approaches(a,b,p,fittings)
    sa=list(add(a['seat'],mul(a['axis'],arms[0])));eb=list(add(b['seat'],mul(b['axis'],arms[1])))
    # Separate endpoints already face each other: no outside-anchor inversion.
    direct=dot(unit(sub(b['seat'],a['seat'])),a['axis'])>.999999 and dot(a['axis'],b['axis'])<-.999999
    solid_boxes=fitting_boxes(fittings)
    obstacles=p['obstacles']+solid_boxes
    full={**p,'start':a['seat'],'end':b['seat'],'start_direction':a['axis'],'end_direction':mul(b['axis'],-1),
          'obstacles':obstacles,'capsules':p.get('capsules',[])+occupied,'end_straight_mm':[a['min_straight_mm'],b['min_straight_mm']], '_contacts':contacts}
    from collision import prepared
    full=prepared(full)
    spatial_refinement=p.get('_spatial_refinement',True) and not p.get('_first_feasible',False)
    results=[];record=None;seat_rejections={};initial_endpoints=None;axis_transition=None
    # Reuse only a successfully routed parent tube whose sockets did not move.
    # Every reused centreline is re-filleted against the NEW complete environment.
    for tube in reuse:
        if tuple(sorted(tube['connection']))!=tuple(sorted(edge)):continue
        vertices=tube['vertices'] if tube['connection']==edge else list(reversed(tube['vertices']))
        if dist(vertices[0],a['seat'])>1e-6 or dist(vertices[-1],b['seat'])>1e-6:continue
        count('tube_reuse_checks')
        try:
            c=fillet(vertices,full)
            c['execution']={'requested_algorithm':p['algorithm'],'actual_algorithm':'saved_centerline',
                **tube.get('execution',{}),'reused_verified':True,
                'reuse_note':'Parent centreline; same sockets; rechecked with current fitting bodies and occupied tubes'}
            results=[c];count('tube_reuse_hits')
            from tube_optimization import spatial_enabled,refine_spatial
            if spatial_enabled(full) and spatial_refinement:
                budget=min(.12,max(0.,edge_deadline-__import__('time').monotonic()))
                refine_key=refinement_context(c,full)
                if refine_key in cache:
                    improvements=[];meta=dict(version='spatial-vertex-refinement/1.0',checks=0,
                        accepted_steps=0,termination='unchanged_exhausted_context',elapsed_ms=0.,allocated_ms=0.)
                    count('reused_tube_refinement_exhausted_skips')
                else:
                    improvements,meta=refine_spatial(c,full,budget_s=budget)
                    if meta['termination']=='local_neighbourhood_exhausted':
                        final=improvements[-1] if improvements else c
                        if len(cache)>=128:cache.pop(next(iter(cache)))
                        cache[refinement_context(final,full)]={'spatial_refinement_exhausted':True}
                previous=tube.get('execution',{}).get('spatial_refinement',{})
                common={**meta,'context':'reused_route','reuse_passes':previous.get('reuse_passes',0)+1,
                    'total_checks':previous.get('total_checks',previous.get('checks',0))+meta['checks'],
                    'improved_candidates':len(improvements)}
                c['execution']['spatial_refinement']={**common,'selected_improvement':False}
                for improved in improvements:
                    improved['execution']={**c['execution'],
                        'spatial_refinement':{**common,'selected_improvement':True}}
                    results.append(improved)
                count('reused_tube_refinement_checks',meta['checks'])
                count('reused_tube_improvements',len(improvements))
            elif spatial_enabled(full):
                c['execution']['spatial_refinement_schedule']=dict(enabled=False,
                    reason='first_complete_pending' if p.get('_first_feasible') else 'not_selected')
            break
        except GeometryError:count('tube_reuse_rejected')
    # Exact direct connection is a shared endpoint precheck, explicitly recorded.
    if direct and not results:
        try:
            c=fillet([a['seat'],b['seat']],full)
            c['execution']={'requested_algorithm':p['algorithm'],'actual_algorithm':'analytic_straight',
                'source':{'source':'公共直连几何检查','version':'1.0'},'note':'端点共线且相向，直接检查；未调用搜索后端'}
            results=[c]
        except GeometryError:pass
    if not results:
        from axis_port_transition import needed as inclined_axes,search as axis_port_search
        if inclined_axes(full):
            if not p.get('local_spatial_bends',False):
                return [],dict(code='INCLINED_PORT_REQUIRES_LOCAL_TRANSITION',connection=edge,
                    message='气口方向不沿场景X/Y/Z轴；保持原气口位姿时需启用允许局部空间转接，严格全轴向模式不能连接该气口')
            from axis_connector import port_reservations
            reserved=port_reservations(edge,p,fittings)
            axis_geometry=prepared({**full,'capsules':full.get('capsules',[])+reserved}) if reserved else full
            with stage('axis_port_transition'):
                results,axis_transition=axis_port_search(axis_geometry,p['planner_options'],solve_core=solve)
            axis_transition['reserved_ports']=[c['id'] for c in reserved]
            if not results:
                return [],dict(code='NO_AXIS_PORT_TRANSITION',connection=edge,axis_port_transition=axis_transition,
                    message='在原半径、端部直段、间隙和预算内未找到倾斜气口到轴向主干的有效连接',
                    time_budget_exhausted=axis_transition['termination']=='time_limit',
                    backend_attempts=[dict(termination=axis_transition['termination'],
                        budget_reason='time_limit' if axis_transition['termination']=='time_limit' else None)])
    # Construct the first route from the physical socket constraints. No long
    # synthetic lead is made first, and a success needs no endpoint retraction.
    # Preserve the existing saved-route/direct policies above and the general
    # obstacle-search fallback below when this bounded family is insufficient.
    if not results:
        from endpoint_geometry import enabled as short_enabled,short_lead_search
        if short_enabled(full):
            from axis_connector import port_reservations
            reserved=port_reservations(edge,p,fittings)
            short_geometry=prepared({**full,'capsules':full.get('capsules',[])+reserved}) if reserved else full
            with stage('short_initial_endpoints'):
                from installed_routes import applicable
                # Take time and checks from the same edge budget as the backend.
                scan_pair=applicable(short_geometry)
                cap=.45 if full['min_straight_mm']==0 and any(is_installed_outlet(x) for x in (a,b)) else .12
                opts=p['planner_options']
                initial,initial_endpoints=short_lead_search(short_geometry,
                    budget_s=min(2.1 if scan_pair else cap,(.7 if scan_pair else .2)*opts['time_limit_s'],
                                 max(0.,edge_deadline-time.monotonic())),
                    max_checks=min(256 if scan_pair else 64,opts['max_iterations'],
                        opts.get('max_search_work',0) or opts['max_iterations']))
            initial_endpoints['reserved_ports']=[c['id'] for c in reserved]
            if initial is not None:
                initial['execution']=dict(requested_algorithm=p['algorithm'],actual_algorithm='analytic_short_endpoint_connector',
                    source=dict(source='shared physical endpoint construction',version=initial_endpoints['policy']),
                    initial_endpoint_search=initial_endpoints,postprocess='fixed_radius_fillet',
                    note=('Installed outlet proposals checked against the complete scene; no search backend needed'
                          if scan_pair else 'Short endpoint straight constraints first; extend only after a rejected candidate; no search backend needed'))
                results=[initial]
            else:
                left=min(edge_deadline-time.monotonic(),remaining(p['planner_options']['time_limit_s']))
                iterations=p['planner_options']['max_iterations']-initial_endpoints['checks']
                work=p['planner_options'].get('max_search_work',0)
                work_left=work-initial_endpoints['checks'] if work else None
                if left<.1 or iterations<10 or work_left is not None and work_left<=0:
                    reason='time_limit' if left<.1 else 'iteration_limit'
                    return [],dict(code='NO_VALID_PIPE',connection=edge,initial_endpoint_search=initial_endpoints,
                        time_budget_exhausted=reason=='time_limit',
                        backend_attempts=[dict(termination='budget_exhausted',budget_reason=reason)])
                p={**p,'planner_options':{**p['planner_options'],'time_limit_s':left,'max_iterations':iterations}}
                if work_left is not None:p['planner_options']['max_search_work']=work_left
                initial_endpoints['fallback_options']=dict(p['planner_options'])
    retained_count=len(results);fresh=False;fresh_receipt=None
    if results and p.get('_fresh_search'):
        from tube_optimization import spatial_enabled
        # A cached complete environment avoids another independent search. The
        # original verified route survives no-route, work/time exhaustion, or
        # a worse fresh candidate. This uses the existing bounded run cache.
        context={k:full.get(k) for k in ('start','end','start_direction','end_direction','end_straight_mm',
            'diameter_mm','wall_mm','radius_mm','min_straight_mm','clearance_mm','pipe_clearance_mm','machine_limits',
            'obstacles','capsules','_contacts','evaluation','search_reference','equipment_reference','algorithm','routing_style','local_spatial_bends')}
        fresh_key='fresh:'+digest(dict(context=context,seed=seed_offset,options=p['planner_options']))
        left=edge_deadline-time.monotonic()
        reason=('not_spatial_or_straight' if not spatial_enabled(full) or not results[0]['bend_count'] else
                'same_context_already_tried' if fresh_key in cache else 'remaining_budget' if left<.12 else None)
        fresh_receipt=dict(policy='preserve_then_compare/1.0',attempted=reason is None,search_called=False,reason=reason,
                           time_limit_s=p['planner_options']['time_limit_s'])
        if reason is None:
            if len(cache)>=128:cache.pop(next(iter(cache)))
            cache[fresh_key]={'fresh_search_attempted':True};fresh=True;count('fresh_route_comparisons')
    if not results or fresh:
        search_boxes=list(p['obstacles'])
        for f in fittings:
            obs=fitting_boxes([f])
            if f.get('part_number'):
                search_boxes.extend(obs);continue
            search_boxes.append({'id':f['id'],'min':[min(o['min'][k] for o in obs) for k in range(3)],
                                 'max':[max(o['max'][k] for o in obs) for k in range(3)]})
        core={k:p[k] for k in ('diameter_mm','wall_mm','radius_mm','min_straight_mm','clearance_mm')}
        if 'pipe_clearance_mm' in p:core['pipe_clearance_mm']=p['pipe_clearance_mm']
        from collision import capsule
        escape=p['network_options'].get('port_escape_mm',0)
        mounted={f['mount']['device_port']:f['ports'][1] for f in fittings if f.get('mount')}
        outlets=[mounted.get(x['id'],x) for x in p['ports']]
        reservations=[capsule(x['seat'],add(x['seat'],mul(x['axis'],max(escape,x['min_straight_mm']))),radius,
            'reserved-port/'+x['id']) for x in outlets if escape and x['id'] not in edge]
        core.update(start=sa,end=eb,start_direction=a['axis'],end_direction=mul(b['axis'],-1),
                    obstacles=search_boxes,capsules=p.get('capsules',[])+occupied+reservations,algorithm=p['algorithm'],evaluation=p['evaluation'],equipment_reference=p.get('equipment_reference'),
                    planner_options={**p['planner_options'],'seed':1+(p['planner_options']['seed']+seed_offset-1)%2147483641,
                                     'time_limit_s':max(.1,remaining(p['planner_options']['time_limit_s']))})
        core['search_reference']=p['search_reference']
        core['routing_style']=p.get('routing_style','algorithm_default')
        if 'local_spatial_bends' in p:core['local_spatial_bends']=p['local_spatial_bends']
        # Closely spaced actuator ports can have valid parallel straight leads
        # inside the search adapter's extra bend-radius padding. Move only the
        # synthetic search start beyond that padding; never ignore an obstacle.
        # The final seat-to-seat fillet still checks every extended lead.
        if p.get('scene') or p['network_options'].get('mounting_zones') or mounted or any(is_installed_outlet(x) for x in (a,b)):
            from algorithms import setup_space,visible
            selected_arms=list(arms)
            for index,endpoint in enumerate((a,b)):
                # The generic free-space backend cannot use the contact exemption
                # inside an installed socket. Seed it at the end of that contact
                # span. Seat-based candidates and final acceptance keep the true minimum.
                anchor_lead=arms[index]
                if p['min_straight_mm']==0 and is_installed_outlet(endpoint):
                    anchor_lead=max(anchor_lead,endpoint['socket_contact_mm'])
                for extra in (0,p['radius_mm'],2*p['radius_mm'],3*p['radius_mm'],4*p['radius_mm'],6*p['radius_mm']):
                    selected_arms[index]=anchor_lead+extra
                    core['start' if index==0 else 'end']=list(add(endpoint['seat'],mul(endpoint['axis'],selected_arms[index])))
                    search_a,search_b,_,environment=setup_space(core)
                    anchor=(search_a,search_b)[index]
                    if visible(anchor,anchor,environment):break
            sa=core['start'];eb=core['end']
        else:selected_arms=arms
        if dist(sa,eb)<1e-6:
            if not results:return [],{'code':'ANCHORS_OVERLAP'}
            fresh=False;fresh_receipt['reason']='anchors_overlap'
        # Only the remaining wall time is excluded. Geometry, occupied capsules,
        # backend, seed, iteration budget and process constraints remain in key.
        cache_input={**core,'first_feasible':p.get('_first_feasible',False),'spatial_refinement':spatial_refinement,
            'planner_options':{k:v for k,v in core['planner_options'].items() if k!='time_limit_s'}}
        key=digest(cache_input);record=cache.get(key)
        count('route_cache_hits' if record is not None else 'route_cache_misses')
        if record is not None and time_truncated_success(record):count('route_cache_hits_time_truncated')
        cache_hit=record is not None
        if fresh_receipt is not None:fresh_receipt['cache_hit']=cache_hit
        if record is None:
            # Intermediate candidates need exact feasibility, not all 128
            # expensive clearance reports. Final network verification computes it.
            left=min(edge_deadline-time.monotonic(),remaining(p['planner_options']['time_limit_s']))
            if fresh and left<.1 or retained_count and not fresh:
                record=dict(candidates=[],execution={},rejections={})
                fresh_receipt['reason']=fresh_receipt['reason'] or 'remaining_budget'
            else:
                if fresh:
                    core['planner_options']['time_limit_s']=left
                    fresh_receipt.update(search_called=True,search_time_limit_s=left)
                record=solve(core,detailed_metrics=False,first_feasible=p.get('_first_feasible',False),spatial_refinement=spatial_refinement)
            if record['candidates']:
                if len(cache)>=128:cache.pop(next(iter(cache)))
                cache[key]=record
        for candidate in record['candidates']:
            try:
                c=fillet([a['seat']]+candidate['vertices']+[b['seat']],full)
                c['execution']={**record['execution'],'network_end_leads_mm':selected_arms,
                    'route_cache_hit':cache_hit,
                    'network_lead_adaptation':'Extend axial leads past conservative search padding; complete physical tube rechecked'}
                results.append(c)
            except GeometryError as ex:
                failure=seat_rejections.setdefault(ex.code,{'count':0,'example':str(ex)})
                failure['count']+=1
        # Auto can have a feasible synthetic-core route but fail when socket
        # seats are restored. Spend only the ORIGINAL remaining tube budget on
        # a different backend, and record its actual identity explicitly.
        if not results and p['algorithm']=='auto':
            first_execution=record['execution']
            for alternate in ('astar','rrt_connect'):
                left=min(edge_deadline-__import__('time').monotonic(),remaining(p['planner_options']['time_limit_s']))
                if left<.12:break
                if alternate=='astar' and any(min(dist(core[k],d) for d in AXES)>EPS for k in ('start_direction','end_direction')):continue
                retry={**core,'algorithm':alternate,'planner_options':{**core['planner_options'],'time_limit_s':max(.1,left*.8)}}
                record=solve(retry,detailed_metrics=False,first_feasible=p.get('_first_feasible',False),spatial_refinement=spatial_refinement)
                for candidate in record['candidates']:
                    try:c=fillet([a['seat']]+candidate['vertices']+[b['seat']],full)
                    except GeometryError as ex:
                        failure=seat_rejections.setdefault(ex.code,{'count':0,'example':str(ex)});failure['count']+=1;continue
                    c['execution']={**record['execution'],'requested_algorithm':'auto','fallback_used':True,
                        'fallback_trigger':'full_seat_rejection','previous_attempts':first_execution['attempts'],
                        'network_end_leads_mm':selected_arms}
                    results.append(c)
                if results:break
    for c in results:
        # Feasibility already passed fillet. Clearance is a reporting/tie-break
        # metric, not a hard check or scalar objective. Compute it once after a
        # complete network survives, rather than on every temporary branch.
        c['metrics']=tube_metrics(c,full,p['evaluation'],clearance=False)
        c['geometry_context']={k:full[k] for k in ('start','end','start_direction','end_direction','end_straight_mm')}
        c['contacts']=contacts
        if initial_endpoints is not None:c['execution']['initial_endpoint_search']=initial_endpoints
    info={'code':'OK' if results else 'NO_VALID_PIPE','connection':edge}
    if initial_endpoints is not None:info['initial_endpoint_search']=initial_endpoints
    if axis_transition is not None:info['axis_port_transition']=axis_transition
    if fresh_receipt is not None:
        fresh_receipt.update(retained_candidates=retained_count,new_candidates=max(0,len(results)-retained_count))
        info['fresh_search']=fresh_receipt
        for index,c in enumerate(results):
            c['execution']['fresh_search_comparison']={**fresh_receipt,'origin':'retained' if index<retained_count else 'new_search'}
    if seat_rejections:info['full_seat_rejections']=seat_rejections
    if not results and record is not None:
        # A core route rejected after socket leads are restored is not a
        # reusable network tube, including when a later call gets more time.
        cache.pop(key,None)
        info.update(rejections=record.get('rejections',{}),actual_algorithm=record['execution']['actual_algorithm'],
            search_expansions=record.get('search_expansions',0),
            backend_attempts=[{k:a[k] for k in ('planner_status','termination','budget_reason','exact_solution','expanded_states','seed','adaptation') if k in a}
                              for a in record['execution'].get('attempts',[])])
        info['time_budget_exhausted']=any(a.get('budget_reason')=='time_limit' or a.get('termination')=='time_limit'
                                        for a in info['backend_attempts'])
    return results,info

@timed('network_validation')
def verify_solution(solution,p):
    from fitting_catalog import validation_fittings,VERSION as CURRENT_CATALOGUE,STEP_VERSION,registry as fitting_registry
    if p.get('fitting_catalog') in (CURRENT_CATALOGUE,STEP_VERSION):
        solution.pop('geometry_validation',None)
        if any(f.get('spec',{}).get('fitting_catalog')!=p['fitting_catalog'] for f in solution['fittings']):
            raise ValueError('精细复核接头目录版本与任务不一致')
    fittings=validation_fittings(solution['fittings']);em=check_topology(p,fittings,solution['connections'])
    if not fitting_layout_valid(fittings,p):raise GeometryError('FITTING_COLLISION','接头布局与设备或其它接头冲突')
    if len(solution['tubes'])!=len(solution['connections']):raise GeometryError('INCOMPLETE','存在尚未生成的管段')
    occupied=list(p.get('capsules',[]));seen=set();boxes=p['obstacles']+fitting_boxes(fittings)
    for tube in solution['tubes']:
        check();edge=tube['connection'];key=tuple(sorted(edge))
        if key in seen or key not in {tuple(sorted(e)) for e in solution['connections']}:raise GeometryError('CONNECTION','管件连接重复或缺失')
        seen.add(key);a,b=map(em.get,edge)
        if dist(tube['vertices'][0],a['seat'])>1e-6 or dist(tube['vertices'][-1],b['seat'])>1e-6:
            raise GeometryError('END_POSITION','管件没有连接到指定插接座点')
        local={**p,'start':a['seat'],'end':b['seat'],'start_direction':a['axis'],'end_direction':mul(b['axis'],-1),
            'end_straight_mm':[a['min_straight_mm'],b['min_straight_mm']],'obstacles':boxes,'capsules':occupied,
            '_contacts':approaches(a,b,p,fittings)[1]}
        candidate=fillet(tube['vertices'],local)
        if len(candidate['rows'])!=len(tube['rows']) or any(
            abs(expected[k]-actual[k])>1e-6 for expected,actual in zip(candidate['rows'],tube['rows']) for k in ('Y_mm','B_deg','C_deg','R_mm')):
            raise GeometryError('YBC_MISMATCH','保存的YBC与独立管件几何不一致')
        tube['metrics']=tube_metrics(candidate,local,p['evaluation'],clearance=True)
        gap=tube['metrics'].get('min_equipment_clearance_mm',tube['metrics']['min_clearance_mm'])
        if (is_installed_outlet(a) or is_installed_outlet(b)) and gap is not None and gap<p['clearance_mm']-1e-8:
            raise GeometryError('OBSTACLE_COLLISION','已装接头管段的外壁间隙复核未达到任务要求')
        pipe_gap=tube['metrics'].get('min_pipe_clearance_mm')
        if pipe_gap is not None and pipe_gap<p['pipe_clearance_mm']-1e-8:
            raise GeometryError('TUBE_COLLISION','相邻管路的外壁间隙未达到任务要求')
        occupied+=tube_capsules(candidate,p['diameter_mm']/2,tube['id'])
    if p.get('fitting_catalog') in (CURRENT_CATALOGUE,STEP_VERSION):
        numbers={f['part_number'] for f in fittings}
        solution['geometry_validation']=dict(policy='STEP_coarse_search_fine_accept/1.0',status='PASS',
            fitting_count=len(fittings),tube_count=len(solution['tubes']),
            collision_allowance_mm=.2,verification_geometry='closed mesh from original STEP; per-model tessellation in manifest',
            sources=[{k:row[k] for k in ('part_number','step_sha256','validation_sha256')} for row in fitting_registry(p['fitting_catalog'])['models'] if row['part_number'] in numbers])
        if 'checks' in solution:solution['checks']['step_fine_geometry']='PASS'
    return True

@timed('network_metrics')
def network_metrics(tubes,fittings,p):
    from fittings import mounting_edges,mounting_contact
    result=aggregate(tubes,fittings,2*len(tubes)+sum(f['kind']=='plug' for f in fittings)+len(mounting_edges(p,fittings)),
                     device_ports=p['ports'],edges=[t['connection'] for t in tubes])
    clearance=result['min_clearance_mm']
    for i,f in enumerate(fittings):
        for box in f['obstacles']:
            comparisons=list(p['obstacles'])
            for other in fittings[:i]:
                if other.get('parent')==f['id'] or f.get('parent')==other['id']:continue
                comparisons+=other['obstacles']
            from solid_geometry import pair_distance
            values=[]
            for o in comparisons:
                contact=mounting_contact(f,box,o,p)
                if contact and o.get('id')=='point-cloud/body' and o.get('geometry',{}).get('type')=='voxel_grid':
                    from point_cloud_contact import region_for,fitting_outside_gap
                    if region_for(f,p):
                        gap=fitting_outside_gap(f,o,p)
                        if gap is not None:values.append(gap)
                        continue
                if not contact:
                    values.append(pair_distance(box,o) if box.get('geometry') or o.get('geometry') else
                                  bbox_distance(box['min'],box['max'],o['min'],o['max']))
            values += [segment_box_distance(c['a'],c['b'],box)-c['radius'] for c in p.get('capsules',[])]
            for value in values:clearance=min(clearance,value) if clearance is not None else value
    result['min_clearance_mm']=clearance
    from evaluation import network_compactness
    network_compactness(result,fittings,p)
    return result

def model_for(p,fittings=()):
    parts=[]
    if p.get('point_cloud'):
        from point_cloud import display_part
        parts.append(display_part(p['point_cloud']))
    if p.get('scene'):
        from scenes import build_scene
        parts=copy.deepcopy(build_scene(p['scene'])['model']['parts'])
    for box in p.get('extra_obstacles',[]) if p.get('scene') or p.get('point_cloud') else p['obstacles']:
        from solid_geometry import render_parts
        parts.extend(render_parts(box))
    for f in fittings:parts.extend(f['parts'])
    for c in p.get('capsules',[]):
        parts.append({'id':c['id'],'label':'已装管路 '+c['id'],'shape':'tube','points':[c['a'],c['b']],
            'radius':c['radius'],'color':'#6e8299','category':'installed_tube','collision':True})
    for port in p['ports']:
        if any(x['id']=='port-'+port['id'] for x in parts):continue
        parts.append({'id':'port-'+port['id'],'label':port['label'],'shape':'cylinder',
            'a':list(sub(port['position'],mul(port['axis'],12))),'b':port['position'],'radius':6,
            'color':'#bb985c','category':'connection','collision':False})
    return {'parts':parts,'ports':p['ports'],'obstacles':p['obstacles']+[o for f in fittings for o in f['obstacles']],
        'geometry_sha256':digest([p.get('scene_geometry_sha256'),p['ports'],p['obstacles'],p.get('capsules',[]),fittings]),
        'view_key':digest([p.get('scene_geometry_sha256'),p['ports'],p['obstacles'],p.get('capsules',[])]),
        'preferred_view':'front' if p.get('scene',{}).get('id','').startswith('network_front_') else 'iso',
        'collision_geometry':p.get('collision_geometry'),
        'point_cloud':p.get('point_cloud'),
        'source':{'dimensions':('现场 PLY 坐标换算为毫米；端口按任务记录的位置基准与朝向' if p.get('point_cloud') else '设备按场景尺寸；Swagelok接头按厂家型号目录及CAD网格' if is_manufacturer(p.get('fitting_catalog')) else '示意尺寸'),
                  'collision':('点云凸包保守封闭' if p.get('point_cloud',{}).get('metadata',{}).get('mode')=='convex_hull' else '已观测点云的完整体素；未观测区域未知' if p.get('point_cloud') else '圆柱及封闭网格按实体查询；盒体、未闭合CAD保留包络；管路使用分段胶囊体')},
        'title':p['name'],'description':'多气口网络与独立管件'}

def preserved_edges(tubes,edges,p,fittings,endpoints):
    """Reserve still-valid old tubes before routing any moved/broken connection."""
    kept=[];occupied=list(p.get('capsules',[]))
    for edge in edges:
        check()
        tube=next((t for t in tubes if tuple(sorted(t['connection']))==tuple(sorted(edge))),None)
        if tube is None:continue
        a,b=map(endpoints.get,edge)
        vertices=tube['vertices'] if tube['connection']==edge else list(reversed(tube['vertices']))
        if dist(vertices[0],a['seat'])>1e-6 or dist(vertices[-1],b['seat'])>1e-6:continue
        full={**p,'start':a['seat'],'end':b['seat'],'start_direction':a['axis'],'end_direction':mul(b['axis'],-1),
            'end_straight_mm':[a['min_straight_mm'],b['min_straight_mm']],
            'obstacles':p['obstacles']+fitting_boxes(fittings),'capsules':occupied,'_contacts':approaches(a,b,p,fittings)[1]}
        try:candidate=fillet(vertices,full)
        except GeometryError:continue
        kept.append(edge);occupied+=tube_capsules(candidate,p['diameter_mm']/2,'prior/'+str(len(kept)))
    return kept


def solution_fingerprint(solution):
    return digest([[(f['id'],f.get('center'),f.get('orientation')) for f in solution['fittings']],
        sorted([(tuple(sorted(t['connection'])),t['vertices']) for t in solution['tubes']])])


def improve_preserved(solution,p,ref,cache,record,targets,accept):
    """At most two single-tube comparisons within this layout's existing budget.

    The complete incumbent is already archived. Each comparison keeps every
    other tube as an obstacle and replaces only on verified whole-network gain.
    """
    from tube_optimization import spatial_enabled
    from evaluation import score
    if not spatial_enabled(p):return solution
    best=solution;em=endpoint_map(p,solution['fittings'])
    if not targets:
        targets=refinement_targets({'reuse':solution['tubes']},solution['connections'],em,
                                   {**p,'_first_feasible':False},ref)
    selected=[t['connection'] for t in solution['tubes'] if tuple(sorted(t['connection'])) in targets
              and t['execution'].get('reused_verified') and t['bend_count']]
    for edge in selected[:2]:
        check()
        if remaining(p['planner_options']['time_limit_s'])<.15:break
        old=next(t for t in best['tubes'] if t['connection']==edge)
        occupied=[]
        for other in best['tubes']:
            if other is not old:occupied+=tube_capsules(other,p['diameter_mm']/2,other['id'])
        before=score(best['metrics'],p['evaluation'],ref)['score']
        row=dict(connection=edge,policy='single_tube_verified_gain/1.0',score_before=before,
                 length_before_mm=best['metrics']['length_mm'],outcome='interrupted')
        record.setdefault('route_comparisons',[]).append(row);started=time.monotonic()
        try:
            offset=int(digest([edge,[(v,em[v]['seat'],em[v]['axis']) for v in edge]])[:8],16)
            pipes,info=route_edge(edge,{**p,'_first_feasible':False,'_spatial_refinement':True,'_fresh_search':True},
                                  best['fittings'],occupied,cache,offset,[old])
            row['fresh_search']=info.get('fresh_search');choices=[]
            for candidate in pipes:
                tube={**candidate,'id':old['id'],'group':old['group'],'connection':edge}
                trial={**best,'tubes':[tube if t is old else t for t in best['tubes']]}
                trial['metrics']=network_metrics(trial['tubes'],trial['fittings'],p)
                value=score(trial['metrics'],p['evaluation'],ref)['score']
                if value<before-1e-9:choices.append((value,trial))
            row['outcome']='retained'
            for value,trial in sorted(choices,key=lambda x:x[0]):
                trial=copy.deepcopy(trial)
                try:verify_solution(trial,p)
                except GeometryError:continue
                trial['metrics']=network_metrics(trial['tubes'],trial['fittings'],p)
                after=score(trial['metrics'],p['evaluation'],ref)['score']
                if after>=before-1e-9:continue
                trial['fingerprint']=solution_fingerprint(trial)
                trial['route_improvement']=dict(connection=edge,source_fingerprint=best['fingerprint'],
                    score_before=before,score_after=after,unchanged_tubes=[t['id'] for t in best['tubes'] if t is not old])
                accept(trial);best=trial;row['outcome']='improved';count('preserved_route_improvements');break
            row.update(score_after=score(best['metrics'],p['evaluation'],ref)['score'],length_after_mm=best['metrics']['length_mm'])
        finally:row['elapsed_ms']=round((time.monotonic()-started)*1000,2)
    return best


def _route_layout(item,p,ref,cache,record,observation,failures,report,accept,retried=None):
    """Route the proposed layout. Budget and accepted archive belong to caller."""
    combo=item['combo'];layout_index=item['index'];scheduled_order=item['scheduled_order']
    available=remaining(p['network_options']['time_limit_s'])
    routing_deadline=__import__('time').monotonic()+available-min(.15,available*.05)
    fittings=[f for l in combo for f in l['fittings']];edges=[e for l in combo for e in l['edges']]
    observation.update(fittings=fittings,connections=edges)
    if not fitting_layout_valid(fittings,p):
        failures['FITTING_COLLISION']+=1;record['outcome']='invalid_fitting';return
    try:em=check_topology(p,fittings,edges)
    except InputError:
        failures['TOPOLOGY_INVALID']+=1;record['outcome']='invalid_topology';return
    targets=refinement_targets(item,edges,em,p,ref)
    record['spatial_refinement_schedule']=dict(policy='after_first_complete_top_two/1.0',
        first_complete_pending=bool(p.get('_first_feasible')),connections=[e for e in edges if tuple(sorted(e)) in targets])
    orders=[sorted(edges,key=lambda e:-dist(em[e[0]]['seat'],em[e[1]]['seat']))]
    orders.append(list(reversed(orders[0])))
    if p['network_options'].get('mounting_zones') and len(p['groups'])>1:
        grouped=sorted(edges,key=lambda e:(len(p['groups'][em[e[0]]['group']]),em[e[0]]['group'],
            -dist(em[e[0]]['seat'],em[e[1]]['seat'])))
        orders=[grouped,list(reversed(grouped)),orders[0]]
    if item.get('initial_tubes'):
        kept=preserved_edges(item['reuse'],edges,p,fittings,em)
        orders=[kept+[e for e in order if e not in kept] for order in orders]
        record['preserved_connections']=kept
        scheduled_order=None
    elif item.get('route_priority'):
        priority=item['route_priority'];kept=item.get('keep_edges',[])
        orders=[kept+priority+[e for e in edges if e not in kept+priority]]
        scheduled_order=None
    elif p['network_options']['layout_strategy']=='feedback':
        from collision import environment
        from algorithms import visible
        env=environment({**p,'obstacles':p['obstacles']+fitting_boxes(fittings)},p['diameter_mm']/2+p['clearance_mm']+.02)
        freedom={}
        for edge in edges:
            arms,_=approaches(em[edge[0]],em[edge[1]],p,fittings)
            for i,key in enumerate(edge):
                if key in freedom:continue
                endpoint=em[key];anchor=add(endpoint['seat'],mul(endpoint['axis'],arms[i]+p['radius_mm']))
                freedom[key]=sum(visible(anchor,add(anchor,mul(d,2*p['radius_mm']+p['min_straight_mm'])),env) for d in AXES)
        constrained=sorted(edges,key=lambda e:(min(freedom[x] for x in e),-dist(em[e[0]]['seat'],em[e[1]]['seat'])))
        if constrained!=orders[0]:orders.insert(1,constrained)
    def remember(tubes):
        if len(tubes)>observation.get('completed',0):
            observation.update(tubes=tubes,completed=len(tubes))
    # Baseline may schedule several orders of one layout in separate calls.
    if retried is None:retried=set()
    for order_index,order in enumerate(orders):
        if scheduled_order is not None and order_index!=scheduled_order:continue
        beams=[{'tubes':[],'capsules':[]}]
        for edge_index,edge in enumerate(order):
            edge_p={**p,'_spatial_refinement':tuple(sorted(edge)) in targets}
            report(phase='routing',layout=layout_index+1,layout_count=p['network_options']['max_layouts'],
                   tube=edge_index+1,tube_count=len(order),connection=edge,layout_action=item['action'],parent_layout=item['parent'])
            next_beams=[]
            for beam in beams:
                check();remember(beam['tubes'])
                # Seeds do not depend on successful timing or queue position.
                offset=int(digest([edge,[(v,em[v]['seat'],em[v]['axis']) for v in edge]])[:8],16)
                from collision import track_blockers
                with track_blockers() as hits:
                    with scope(deadline=routing_deadline):
                        pipes,info=route_edge(edge,edge_p,fittings,beam['capsules'],cache,offset,item.get('reuse',()))
                        if not pipes and info.get('time_budget_exhausted'):
                            # A timeout is not a rejection of this fitting pose.
                            # Retry immediately so layout dedup/priority cannot
                            # discard it; the enclosing layout/run clocks win.
                            context=(tuple(edge),tuple(sorted((tuple(t['connection']),tuple(map(tuple,t['vertices'])))
                                                             for t in beam['tubes'])))
                            initial=p['planner_options']['time_limit_s']
                            extended=remaining(min(20.,max(1.,1.5*initial)))
                            if context not in retried and extended>initial+1e-6:
                                retried.add(context);count('tube_timeout_retries')
                                row=dict(connection=edge,occupied_pipes=[t['id'] for t in beam['tubes']],
                                    initial_time_limit_s=initial,retry_time_limit_s=extended,
                                    reason='single_pipe_time_limit',initial_failure=copy.deepcopy(info),outcome='interrupted')
                                record.setdefault('tube_retries',[]).append(row)
                                started=time.monotonic()
                                try:
                                    retry={**edge_p,'planner_options':{**p['planner_options'],'time_limit_s':extended}}
                                    pipes,info=route_edge(edge,retry,fittings,beam['capsules'],cache,offset,item.get('reuse',()))
                                    row['outcome']='complete' if pipes else 'failed'
                                    if not pipes:row['failure']=copy.deepcopy(info)
                                finally:row['elapsed_ms']=round((time.monotonic()-started)*1000,2)
                                if pipes:count('tube_timeout_retry_successes')
                                for pipe in pipes:pipe['execution']={**pipe['execution'],'budget_retry':copy.deepcopy(row)}
                if not pipes:
                    blockers=[t for t in beam['tubes'] if hits[t['id']]]
                    blockers.sort(key=lambda t:-hits[t['id']])
                    info['blocking_tubes']=[{'id':t['id'],'connection':t['connection'],'rejected_queries':hits[t['id']]} for t in blockers[:2]]
                    if blockers and len(beam['tubes'])>=observation.get('completed',0):
                        observation['conflict_repair']={'failed_edge':edge,'blocker_edges':[t['connection'] for t in blockers[:2]],'tubes':beam['tubes']}
                    failures[info['code']]+=1
                    details=record.setdefault('failed_connections',[])
                    if len(details)<24:details.append(info)
                from route_candidates import diverse
                for candidate in diverse(pipes,3,2*p['radius_mm']+p['min_straight_mm']):
                    tube={**candidate,'id':'P'+str(edges.index(edge)+1).zfill(2),'group':em[edge[0]]['group'],'connection':edge}
                    next_beams.append({'tubes':beam['tubes']+[tube],
                        'capsules':beam['capsules']+tube_capsules(tube,p['diameter_mm']/2,tube['id'])})
            if not next_beams:
                observation['failed_edges'].append(edge);beams=[];break
            for beam in next_beams:
                beam['metrics']=aggregate(beam['tubes'],fittings,2*len(beam['tubes'])+sum(f['kind']=='plug' for f in fittings)+sum(bool(f.get('mount')) for f in fittings),
                                          device_ports=p['ports'],edges=edges)
            beams=rank(next_beams,p['evaluation'],ref)[:p['network_options']['beam_width']]
            remember(beams[0]['tubes'])
        for beam in beams:
            solution={'fittings':copy.deepcopy(fittings),'connections':edges,'tubes':beam['tubes'],'layout_index':layout_index+1,
                'layout_summary':[dict(group=l['fittings'][0]['group'] if l['fittings'] else em[l['edges'][0][0]]['group'],
                    family=l['layout_method'],zone=l.get('mounting_zone','锁定布局')) for l in combo],
                'layout_search':{k:item.get(k) for k in ('action','parent','change','reason')}}
            try:verify_solution(solution,p)
            except GeometryError as ex:failures[ex.code]+=1;continue
            solution['metrics']=network_metrics(solution['tubes'],fittings,p)
            from evaluation import score
            value=score(solution['metrics'],p['evaluation'],ref)['score']
            if observation.get('score') is None or value<observation['score']:
                observation.update(tubes=solution['tubes'],score=value,completed=len(edges),failed_edges=[])
            solution['fingerprint']=solution_fingerprint(solution)
            stop_layout=accept(solution)
            compare_initial=(item.get('initial_tubes') and p['network_options']['layout_strategy']=='baseline'
                             and not record.get('initial_routes_compared'))
            if stop_layout or compare_initial:
                if compare_initial:record['initial_routes_compared']=True
                if item.get('reuse'):
                    improved=improve_preserved(solution,p,ref,cache,record,targets,accept)
                    value=score(improved['metrics'],p['evaluation'],ref)['score']
                    if observation.get('score') is None or value<observation['score']:
                        observation.update(tubes=improved['tubes'],score=value,completed=len(edges),failed_edges=[])
                if stop_layout:
                    record['outcome']='complete';record['completed_orders']+=1;return
        record['completed_orders']+=1
    record['outcome']='complete' if observation.get('score') is not None else 'partial'


from mounted_tees import scoped as direct_tee_scope

@direct_tee_scope
@profiled
def solve_network(raw,cancel=None,progress=None,candidate_sink=None,layout_trace=None):
    """Single owner of layout proposals, route calls, budget, cancellation and archive."""
    from layout_search import LayoutSearch,compact,VERSION as STRATEGY_VERSION
    began=time.monotonic();p,catalogue=normalize(raw);deadline=began+p['network_options']['time_limit_s']
    ref=reference([[next(x for x in p['ports'] if x['id']==id_)['position'] for id_ in ids] for ids in p['groups'].values()])
    candidates=[];fingerprints=set();failures=Counter();partial=None;cache={};attempts=[];termination='finished';search=None
    retry_contexts={}
    def report(**kwargs):
        if progress:progress({'elapsed_ms':round((time.monotonic()-began)*1000,2),'valid_networks':len(candidates),**kwargs})
    def accept(solution):
        if solution['fingerprint'] in fingerprints:return False
        fingerprints.add(solution['fingerprint'])
        solution.update(id='N'+str(len(candidates)+1).zfill(2),found_at_ms=round((time.monotonic()-began)*1000,2),
            checks={k:'PASS' for k in ('connectivity','circuit_isolation','port_occupancy','fitting_clearance','tube_collision','socket_straights','ybc_roundtrip')},
            bom=[{'id':f['id'],'kind':f['kind'],'name':f['name'],'group':f['group'],'quantity':1,
                  **{k:f.get(k,'') for k in ('part_number','manufacturer','material')},
                  'tube_od_mm':f.get('spec',{}).get('diameter_mm'),
                  'equipment_thread':f.get('mount',{}).get('equipment_thread',''),
                  'thread_engagement_mm':f.get('mount',{}).get('engagement_mm'),
                  'dimension_status':f.get('spec',{}).get('dimension_status','illustrative'),
                  'model_sha256':f.get('spec',{}).get('model_sha256','')} for f in solution['fittings']],
            model=model_for(p,solution['fittings']))
        if solution.get('geometry_validation'):solution['checks']['step_fine_geometry']='PASS'
        candidates.append(solution)
        from fittings import mounting_edges
        solution['mount_connections']=mounting_edges(p,solution['fittings'])
        if p.get('routing_style')=='equipment_axes_90deg':
            key='equipment_axes_with_local_spatial_bends' if p.get('local_spatial_bends') else 'equipment_axes_90deg'
            solution['checks'][key]='PASS'
        # Called before ranking and the ordinary 128-item archive cap. I/O time
        # remains inside the same run budget; archival failures are never hidden.
        if candidate_sink:candidate_sink(copy.deepcopy(solution),p)
        if len(candidates)==1:report(phase='first_complete',verified_preview=solution)
        # Feedback spends further effort on other poses, preserving this verified
        # incumbent. Baseline retains the historical multi-order enumeration.
        return bool(p['network_options'].get('stop_after_first_solution') or p['network_options']['layout_strategy']=='feedback')
    with scope(cancel,deadline):
        try:
            lists=[]
            with stage('layout_generation'):
                for group,ids in p['groups'].items():
                    report(phase='layout',group=group)
                    ports=[x for x in p['ports'] if x['id'] in ids]
                    pool_limit=min(192,max(48,2*p['network_options']['max_layouts'])) if p['network_options']['layout_strategy']=='feedback' else p['network_options']['max_layouts']
                    layouts=[subdivide_long_edges(l,p,catalogue) for l in itertools.islice(group_layouts(ports,p,catalogue,group),pool_limit)]
                    if not layouts:
                        failures['NO_FITTING_LAYOUT']+=1
                        return finish(p,ref,[],None,failures,[],began,'no_layout')
                    lists.append(layouts)
                search=LayoutSearch(p,catalogue,lists,trace=layout_trace) if layout_trace is not None else LayoutSearch(p,catalogue,lists)
            while True:
                check();item=search.next()
                if item is None:
                    if any(a.get('outcome')=='layout_budget' for a in attempts):termination='layout_budgets_exhausted'
                    break
                if p.get('initial_tubes') and not item.get('reuse'):
                    item={**item,'reuse':p['initial_tubes'],'initial_tubes':True}
                combo=item['combo'];layout_index=item['index'];started=time.monotonic()
                if layout_trace is not None:
                    search.log('layout_start',item,remaining_s=remaining(p['network_options']['time_limit_s']),
                        reuse_context=[dict(connection=t['connection'],geometry=digest(t['vertices']),
                            bend_count=t.get('bend_count')) for t in item.get('reuse',[])])
                record=next((a for a in attempts if a['layout']==layout_index+1),None)
                if record is None:
                    record={'layout':layout_index+1,'families':[l['layout_method'] for l in combo],
                        'topology_sources':[l['topology_source'] for l in combo],'completed_orders':0,
                        'strategy':p['network_options']['layout_strategy'],'strategy_version':STRATEGY_VERSION,
                        'action':item['action'],'parent_layout':item['parent'],'change':item['change'],
                        'reason':item['reason'],'poses':compact(combo),'regions':__import__('layout_search').region_keys(combo),
                        'samples':[dict(method=l.get('sample_method','enumeration'),index=l.get('sample_index')) for l in combo],
                        'elapsed_ms':0.,'outcome':'routing'}
                    attempts.append(record)
                observation={'tubes':[],'completed':0,'score':None,'failed_edges':[],'reference':ref}
                before_work=counter_snapshot()
                # A layout may use a bounded share; the outer deadline always wins.
                layout_deadline=deadline
                if search.mode=='feedback':
                    slots=max(1,search.limit-search.issued+1)
                    # No first region may consume the full run. Reserve several
                    # chances for distant seeds, then spend spare time on refinement.
                    factor=search.effort_factor(item)
                    share=max(3.,p['network_options']['time_limit_s']/12)*factor
                    record['effort_factor']=factor
                    layout_deadline=min(deadline,started+min(share,remaining(p['network_options']['time_limit_s'])/min(3,slots)))
                record['allocated_ms']=round((layout_deadline-started)*1000,2)
                try:
                    with scope(cancel,layout_deadline):
                        _route_layout(item,{**p,'_first_feasible':not candidates},ref,cache,record,observation,failures,report,accept,
                                      retry_contexts.setdefault(layout_index,set()))
                except SearchStopped as ex:
                    record['outcome']=ex.reason
                    if ex.reason=='cancelled' or time.monotonic()>=deadline:raise
                    record['outcome']='layout_budget'
                    count('layout_budget_exhaustions')
                finally:
                    record['elapsed_ms']+=round((time.monotonic()-started)*1000,2)
                    record['completed_pipes']=observation['completed'];record['score']=observation['score']
                    record['failed_edges']=observation['failed_edges']
                    connected={tuple(sorted(t['connection'])) for t in observation['tubes']}
                    observation['repair_edges']=[e for e in observation.get('connections',[]) if tuple(sorted(e)) not in connected]
                    record['unfinished_connections']=observation['repair_edges']
                    observation['layout_budget_exhausted']=record['outcome']=='layout_budget'
                    unfinished={tuple(sorted(e)) for e in observation['repair_edges']}
                    observation['tube_budget_exhausted']=record['tube_budget_exhausted']=any(
                        failure.get('time_budget_exhausted') and tuple(sorted(failure.get('connection',[]))) in unfinished
                        for failure in record.get('failed_connections',[]))
                    after_work=counter_snapshot()
                    record['work']={k:after_work.get(k,0)-before_work.get(k,0) for k in
                        ('segment_collision_queries','segment_collision_rejections','manufacturing_checks',
                         'search_generated_edges','search_discovered_states','search_dominated_edges',
                         'search_bound_pruned_edges','search_rejected_edges','search_stale_pops','search_work_units','native_motion_checks')}
                    observation['work']=record['work']
                    observation['allocated_ms']=record['allocated_ms'];observation['elapsed_ms']=record['elapsed_ms']
                    if layout_trace is not None:
                        search.log('layout_end',item,score=observation['score'],completed=observation['completed'],outcome=record['outcome'],
                            tube_budget_exhausted=observation['tube_budget_exhausted'],
                            tube_context=[dict(connection=t['connection'],geometry=digest(t['vertices']),bend_count=t['bend_count'],
                                reused=t.get('execution',{}).get('reused_verified',False)) for t in observation.get('tubes',[])])
                    if observation.get('connections') and (partial is None or len(observation['tubes'])>len(partial['tubes'])):
                        tubes=observation['tubes'];connected={tuple(sorted(t['connection'])) for t in tubes}
                        partial={'fittings':observation['fittings'],'connections':observation['connections'],'tubes':tubes,
                            'missing_connections':[e for e in observation['connections'] if tuple(sorted(e)) not in connected]}
                if candidates and p['network_options'].get('stop_after_first_solution'):
                    termination='first_solution';break
                check();report(phase='refining',layout=layout_index+1,layout_action=item['action'])
                search.observe(item,observation)
        except SearchStopped as ex:termination=ex.reason
    if layout_trace is not None and search is not None:search.close_trace(termination)
    return finish(p,ref,candidates,partial,failures,attempts,began,termination,search)

def finish(p,ref,candidates,partial,failures,attempts,began,termination,search=None):
    from runtime_build import identity,provenance,HASHES
    root=Path(__file__).parent
    kept=archive(candidates,p['evaluation'],ref,128) if candidates else []
    from layout_search import placement_comparison
    initial=candidates[0] if candidates else None
    if initial:rank([initial],p['evaluation'],ref)
    linked={v for t in (partial or {}).get('tubes',[]) for v in t['connection']}
    for f in (partial or {}).get('fittings',[]):
        if f.get('mount') and any(x['id'] in linked for x in f['ports'] if x['id']!=f['mount']['socket']):linked.add(f['mount']['device_port'])
    return {'schema_version':VERSION,'status':'NETWORK_GEOMETRY_VALID' if kept else ('CANCELLED' if termination=='cancelled' else 'NO_COMPLETE_NETWORK'),
        'machine_ready':False,'input':p,'input_sha256':digest(p),'evaluation_reference':ref,
        'solutions':kept,'solution_count':len(candidates),'initial_solution':initial,
        'layout_comparison':placement_comparison(initial,kept[0] if kept else None),'partial':partial if not kept else None,
        'unconnected_ports':[] if kept else [x['id'] for x in p['ports'] if x['id'] not in linked],
        'base_model':model_for(p),'failures':dict(failures),'termination':termination,
        'search_coverage':__import__('layout_search').coverage(search,attempts,p),
        'elapsed_ms':round((time.monotonic()-began)*1000,2),
        'execution':{'algorithm':p['algorithm'],'topology':'NetworkX MST + Mehlhorn seed; physical fitting-chain/manifold alternatives',
            'layout_strategy':p['network_options']['layout_strategy'],'layout_strategy_version':__import__('layout_search').VERSION,
            'seed_schedule':'socket_geometry/1.0; same sockets and base seed receive the same search seed in both strategies',
            'first_complete_ms':min((c['found_at_ms'] for c in candidates),default=None),
            'preserved_route_policy':dict(version='preserve_then_compare/1.0',max_connections_per_layout=2,
                acceptance='strict whole-network score improvement after complete geometry validation',
                within='original tube call, layout and network time limits'),
            'tube_budget_policy':dict(version='single-timeout-retry/1.0',initial_time_limit_s=p['planner_options']['time_limit_s'],
                retry_time_limit_s=min(20.,max(1.,1.5*p['planner_options']['time_limit_s'])),
                retries_per_route_context=1,within='existing layout and network time limits'),
            'attempts':attempts,'source_versions':{'networkx':nx.__version__,'scipy':__import__('scipy').__version__},'seed':p['planner_options']['seed'],
            'budget':p['network_options'],'fitting_catalog_sha256':p['fitting_catalog_sha256'],
            'runtime':identity(),'source_lock_sha256':HASHES.get('sources.lock.json'),
            'adapter_sha256':provenance(
                ('network_planner.py','layout_search.py','fittings.py','evaluation.py','collision.py','planning_control.py','planner.py','algorithms.py','tube_astar.py','tube_lattice.py','graph_search.py','grid_planners.py','search_cost.py','native/worker.cpp',
                 'axis_connector.py','axis_geometry.py','local_connector.py','endpoint_geometry.py','axis_port_transition.py','bend_dies.py','local_spatial.py','tube_bound.py','graph_collision.py','native/bin/graph_collision.dll',
                 'scenes.py','actuator_networks.py','network_examples.py','complex_scenes.py'))},
        'limits':['示意接头尺寸与有限搜索；评价仅比较已找到的方案。','几何成品检查，不代表材料、机头、逐步成形或气动性能验收。']}
