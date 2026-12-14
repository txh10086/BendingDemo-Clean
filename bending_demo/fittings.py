"""Illustrative equal-bore fitting catalogue, with physical port seats in mm."""
from fitting_catalog import is_manufacturer
import copy,hashlib,itertools,json,math
NAMES={'tee':'等径三通','cross':'等径四通','union':'直通','elbow':'90°弯头',
       'manifold2':'一进二出分配块','manifold4':'一进四出分配块','manifold6':'一进六出分配块','plug':'堵头'}
def rotations():
    out=[]
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((-1,1),repeat=3):
            m=[[0]*3 for _ in range(3)]
            for j,k in enumerate(perm):m[k][j]=signs[j]
            det=sum(m[0][j]*(m[1][(j+1)%3]*m[2][(j+2)%3]-m[1][(j+2)%3]*m[2][(j+1)%3]) for j in range(3))
            if det==1:out.append(m)
    identity=[[1,0,0],[0,1,0],[0,0,1]]
    return [identity]+[m for m in out if m!=identity]
ROTATIONS=rotations()
def mv(matrix,v):return [sum(row[k]*v[k] for k in range(3)) for row in matrix]
def specs(diameter=8,overrides=None,profile=None):
    from planner import InputError,number
    from fitting_catalog import LEGACY,specs as manufacturer_specs
    if is_manufacturer(profile):return manufacturer_specs(diameter,overrides,version=profile)
    if profile not in (None,LEGACY):raise InputError('未知接头目录版本')
    overrides=overrides or {}
    if not isinstance(overrides,dict) or set(overrides)-set(NAMES):raise InputError('未知接头规格')
    output={}
    for kind,name in NAMES.items():
        d=diameter/8
        spec={'kind':kind,'name':name,'diameter_mm':diameter,'connection_spec':f'tube-{diameter:g}',
              'body_radius_mm':10*d,'arm_mm':32*d,'insertion_mm':12*d,
              'min_straight_mm':25*d,'maintenance_mm':0.,'pitch_mm':70*d,'dimension_status':'illustrative'}
        custom=overrides.get(kind,{})
        allowed={'body_radius_mm','arm_mm','insertion_mm','min_straight_mm','maintenance_mm','pitch_mm'}
        if not isinstance(custom,dict) or set(custom)-allowed:raise InputError('接头尺寸字段不合法')
        for k,v in custom.items():spec[k]=number(v,k,0 if k=='maintenance_mm' else .1,1000)
        if spec['body_radius_mm']<=diameter/2:raise InputError('接头本体必须大于管半径')
        if spec['arm_mm']-spec['insertion_mm']<spec['body_radius_mm']+diameter/2:raise InputError('插入深度使管端进入接头中心区域')
        if spec['min_straight_mm']<spec['insertion_mm']:raise InputError('接头端部直段不能小于插入深度')
        if spec['pitch_mm']<2*spec['body_radius_mm']+diameter:raise InputError('分配块孔距过小')
        output[kind]=spec
    return output
def catalogue():
    from fitting_catalog import info
    return {'version':'illustrative-fittings/1.0','units':'mm','specs':specs(),
            'orientations':ROTATIONS,'manufacturer_catalogue':info(),
            'notes':'旧任务保留示意尺寸；新建网络可选Swagelok与Hy-Lok组合厂家目录。孔口朝外轴线与气流方向分开。'}
def instance(kind,id_,center,orientation=0,spec=None,group='',locked=False,*,rotation_matrix=None):
    from planner import add,sub,mul,vector,number,InputError
    spec=copy.deepcopy(spec or specs()[kind])
    if kind not in NAMES:raise InputError('未知接头类型')
    if isinstance(orientation,bool) or not isinstance(orientation,int) or not 0<=orientation<24:raise InputError('接头姿态编号需为0至23')
    center=list(vector(center,'接头中心'));rot=ROTATIONS[orientation];r=spec['body_radius_mm'];arm=spec['arm_mm']
    if spec.get('part_number'):
        from fitting_catalog import instance as manufacturer_instance
        return manufacturer_instance(kind,id_,center,orientation,spec,group,locked,rotation_matrix=rotation_matrix)
    if rotation_matrix is not None: raise InputError('连续姿态矩阵目前仅用于厂家实体接头')
    parts=[];boxes=[];ports=[]
    def world(v):return list(add(center,mv(rot,v)))
    def envelope(pid,lo,hi):
        corners=[world(v) for v in itertools.product(*zip(lo,hi))]
        boxes.append({'id':id_+'/'+pid,'min':[min(v[k] for v in corners) for k in range(3)],
                      'max':[max(v[k] for v in corners) for k in range(3)],'owner':id_})
    def box(pid,c,size):
        cs=[world(v) for v in itertools.product(*[(c[k]-size[k]/2,c[k]+size[k]/2) for k in range(3)])]
        lo=[min(v[k] for v in cs) for k in range(3)];hi=[max(v[k] for v in cs) for k in range(3)]
        parts.append({'id':id_+'/'+pid,'label':id_+' '+NAMES[kind],'shape':'box','center':[(a+b)/2 for a,b in zip(lo,hi)],
            'size':[b-a for a,b in zip(lo,hi)],'color':'#b99558','category':'fitting','collision':True})
        boxes.append({'id':id_+'/'+pid,'min':lo,'max':hi,'owner':id_})
    def cylinder(pid,a,b,radius):
        wa,wb=world(a),world(b);axis=max(range(3),key=lambda k:abs(b[k]-a[k]))
        parts.append({'id':id_+'/'+pid,'label':id_+' '+NAMES[kind],'shape':'cylinder','a':wa,'b':wb,
            'radius':radius,'color':'#cba66a','category':'fitting','collision':True})
        envelope(pid,[min(a[k],b[k])-(radius if k!=axis else 0) for k in range(3)],
                      [max(a[k],b[k])+(radius if k!=axis else 0) for k in range(3)])
        from solid_geometry import freeze
        boxes[-1]['geometry']=freeze(dict(type='cylinder',a=wa,b=wb,radius=radius))
    if kind.startswith('manifold'):
        n=int(kind[-1]);length=(n-1)*spec['pitch_mm']+2*r
        box('body',[0,0,0],[length,2*r,2*r])
        locals_=[([0,-arm,0],[0,-1,0])]
        locals_ += [([(i-(n-1)/2)*spec['pitch_mm'],arm,0],[0,1,0]) for i in range(n)]
    else:
        dirs={'tee':[[-1,0,0],[1,0,0],[0,1,0]],'cross':[[-1,0,0],[1,0,0],[0,1,0],[0,-1,0]],
              'union':[[-1,0,0],[1,0,0]],'elbow':[[1,0,0],[0,1,0]],'plug':[[1,0,0]]}[kind]
        box('body',[0,0,0],[2*r]*3);locals_=[([arm*x for x in v],v) for v in dirs]
    for i,(mouth,axis) in enumerate(locals_):
        base=sub(mouth,mul(axis,arm));cylinder('socket'+str(i),base,mouth,r)
        wa=mv(rot,axis);wm=world(mouth);seat=list(sub(wm,mul(wa,spec['insertion_mm'])))
        ports.append({'id':id_+'/'+str(i),'position':wm,'seat':seat,'axis':wa,'owner':id_,'group':group,
                      'diameter_mm':spec['diameter_mm'],'connection_spec':spec['connection_spec'],
                      'insertion_mm':spec['insertion_mm'],'min_straight_mm':spec['min_straight_mm']})
    return {'id':id_,'kind':kind,'name':NAMES[kind],'center':center,'orientation':orientation,
            'group':group,'locked':locked,'spec':spec,'ports':ports,'parts':parts,'obstacles':boxes}
def plug_for(fitting,port):
    from planner import add,mul
    center=list(add(port['position'],mul(port['axis'],5)));r=fitting['spec']['body_radius_mm']
    axis=max(range(3),key=lambda k:abs(port['axis'][k]))
    size=[2*r]*3;size[axis]=10
    id_=port['id']+'/plug'
    lo=[center[k]-size[k]/2 for k in range(3)];hi=[center[k]+size[k]/2 for k in range(3)]
    return {'id':id_,'kind':'plug','name':'堵头','parent':fitting['id'],'group':fitting['group'],'ports':[],
        'sealed_port':port['id'],'parts':[{'id':id_,'label':id_,'shape':'box','center':center,'size':size,
            'color':'#8b7248','category':'fitting','collision':True}],
        'obstacles':[{'id':id_,'min':lo,'max':hi,'owner':id_}]}

def locked_instance(f,catalogue):
    """Restore a fixed pose without losing its physical device-mouth contact."""
    from fitting_catalog import spec_for_pose
    obj=instance(f['kind'],f['id'],f['center'],f['orientation'],spec_for_pose(f,catalogue),f['group'],True,rotation_matrix=f.get('rotation_matrix'))
    if f.get('mount'):
        from planner import InputError
        if not isinstance(f['mount'],dict):raise InputError('设备口安装关系需为对象')
        obj['mount']=copy.deepcopy(f['mount'])
    return obj
def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def mounted_elbows(port,catalogue):
    """Four orthogonal outlet directions; device interface dimensions are illustrative.

    Socket 0 mates directly to the specified device mouth. There is no zero-length
    tube at this joint. Socket 1 is the separate tube seat used by the tube planner.
    """
    from planner import add,mul,dist
    if catalogue['elbow'].get('part_number'):
        from fitting_catalog import mounted
        yield from mounted(port,catalogue,'elbow')
        return
    spec=catalogue['elbow'];seen=set()
    for i,rotation in enumerate(ROTATIONS):
        if dist(mv(rotation,[1,0,0]),mul(port['axis'],-1))>1e-7:continue
        center=add(port['position'],mul(port['axis'],spec['arm_mm']))
        f=instance('elbow',port['id']+'-E',center,i,spec,port['group'])
        direction=tuple(f['ports'][1]['axis'])
        if direction in seen:continue
        seen.add(direction);f['mount']={'device_port':port['id'],'socket':f['ports'][0]['id']}
        f['name']='设备口90°弯头（示意转接）'
        yield f

def mounting_edges(p,fittings):
    from planner import InputError,dist,dot
    devices={x['id']:x for x in p['ports']};edges=[]
    for f in fittings:
        if not f.get('mount'):continue
        m=f['mount'];port=devices.get(m.get('device_port'))
        socket=next((x for x in f['ports'] if x['id']==m.get('socket')),None)
        if f.get('part_number'):
            from fitting_catalog import mount_valid
            if not mount_valid(f,port,socket):raise InputError('厂家设备口接头的型号、螺纹、安装位置或朝向不匹配')
            edges.append([port['id'],socket['id']]);continue
        if (f['kind']!='elbow' or not port or not socket or f['group']!=port['group'] or
            dist(socket['position'],port['position'])>1e-6 or dot(socket['axis'],port['axis'])>-.999999):
            raise InputError('设备口弯头的安装位置、朝向或气路不匹配')
        edges.append([port['id'],socket['id']])
    return edges

def connection_length_metrics(tube_length,fittings,device_ports=(),edges=None):
    """Count the catalogue's connected centreline once, between tube seats.

    A tube already includes its socket insertion. Only the remaining fitting
    arms are added. Mounted inlets start at the original device seat, so direct
    and adapted routes have the same endpoints. The catalogue models drilled
    orthogonal passages, not a manufacturer-specified bend radius. Manifold
    branches share one trunk; sealed unused branches and plugs are excluded.
    """
    from planner import sub,mul,dist,dot
    devices={p['id']:p for p in device_ports}
    used=None if edges is None else {v for edge in edges for v in edge}
    sealed={f['sealed_port'] for f in fittings if f.get('sealed_port')}
    details=[]
    for f in fittings:
        if f['kind']=='plug':continue
        mount=f.get('mount') or {};inlet=mount.get('socket')
        ports=[p for p in f['ports'] if p['id'] not in sealed and
               (used is None or p['id'] in used or p['id']==inlet)]
        if not ports:continue
        legs=[];bases=[];extension=0.
        for port in ports:
            base=(sub(port['position'],mul(port['axis'],f['spec']['arm_mm']))
                  if f['kind'].startswith('manifold') else f['center'])
            endpoint=port['seat']
            if port['id']==inlet:
                device=devices.get(mount['device_port'])
                if device is None:raise ValueError('设备口弯头长度缺少原设备气口基准')
                endpoint=device.get('seat') or sub(device['position'],mul(device['axis'],device.get('insertion_mm',0)))
                extension=dist(endpoint,port['position'])
            legs.append(dict(port=port['id'],length_mm=dist(endpoint,base)))
            bases.append(base)
        trunk=0.
        if f['kind'].startswith('manifold') and len(bases)>1:
            axis=mv(f.get('rotation_matrix',ROTATIONS[f['orientation']]),[1,0,0])
            values=[dot(sub(b,f['center']),axis) for b in bases]
            trunk=max(values)-min(values)
        details.append(dict(id=f['id'],kind=f['kind'],device_port=mount.get('device_port'),
            length_mm=sum(x['length_mm'] for x in legs)+trunk,arms=legs,
            shared_trunk_mm=trunk,device_seat_extension_mm=extension,
            dimension_status=f['spec'].get('dimension_status','illustrative')))
    length=sum(x['length_mm'] for x in details)
    return dict(tube_length_mm=tube_length,fitting_length_mm=length,
        connection_length_mm=tube_length+length,fitting_length_breakdown=details,
        length_basis='tube_and_connected_fitting_centerlines/1.0')

def mounting_contact(f,solid,obstacle,p):
    """Exempt only the designated inlet's mating face, never its entire owner."""
    if f.get('mount') and f.get('part_number'):
        from fitting_catalog import mounting_contact as manufacturer_contact
        return manufacturer_contact(f,solid,obstacle,p)
    if not f.get('mount') or solid['id']!=f['id']+'/socket0':return False
    port=next((x for x in p['ports'] if x['id']==f['mount']['device_port']),None)
    if not port or not port['owner'] or not str(obstacle.get('id','')).startswith(port['owner']+'/'):return False
    axis=max(range(3),key=lambda k:abs(port['axis'][k]));face=port['position'][axis]
    # Device and inlet solid may meet at the mouth plane only. Even an overlap
    # of 1 mm deeper than that plane must be rejected by the usual body test.
    lo=max(solid['min'][axis],obstacle['min'][axis]);hi=min(solid['max'][axis],obstacle['max'][axis])
    return lo>=face-.001 and hi<=face+.001



# Shared physical layout checks; no dependency on the network orchestrator.
from planning_control import timed,check

def box_overlap(a,b,gap=0):
    shaped=a.get('geometry') or b.get('geometry')
    if shaped:
        broad=all(a['min'][k]-gap<=b['max'][k]+1e-8 and b['min'][k]-gap<=a['max'][k]+1e-8 for k in range(3))
    else:
        broad=all(a['min'][k]-gap<b['max'][k] and b['min'][k]-gap<a['max'][k] for k in range(3))
    if broad and shaped:
        from solid_geometry import pair_distance
        return pair_distance(a,b)<=gap+1e-8
    return broad

@timed('fitting_validation')
def fitting_layout_valid(fittings,p):
    from collision import segment_box_distance
    low,high=p['network_options']['bounds'];gap=p['clearance_mm']
    for f in fittings:
        check()
        zones=[z for z in p['network_options'].get('mounting_zones',[]) if z['group'] in ('*',f['group'])]
        if zones and not f.get('locked') and not f.get('mount') and f['kind']!='plug':
            if not any(all(z['min'][k]<=f['center'][k]<=z['max'][k] for k in range(3)) for z in zones):return False
        for o in f['obstacles']:
            if any(o['min'][k]<low[k] or o['max'][k]>high[k] for k in range(3)):return False
            if any(box_overlap(o,b,gap+f.get('spec',{}).get('maintenance_mm',0)) and not mounting_contact(f,o,b,p) for b in p['obstacles']):return False
            if any(segment_box_distance(c['a'],c['b'],o)<c['radius']+gap+f.get('spec',{}).get('maintenance_mm',0) for c in p.get('capsules',[])):return False
        for other in fittings:
            if other['id']>=f['id'] or other.get('parent')==f['id'] or f.get('parent')==other['id']:continue
            margin=max(f.get('spec',{}).get('maintenance_mm',0),other.get('spec',{}).get('maintenance_mm',0))
            if any(box_overlap(a,b,gap+margin) for a in f['obstacles'] for b in other['obstacles']):return False
    return True

def endpoint_map(p,fittings):
    return {x['id']:x for x in p['ports']}|{x['id']:x for f in fittings for x in f['ports']}

def check_topology(p,fittings,edges):
    from collections import Counter
    import networkx as nx
    from planner import InputError
    from point_cloud_contact import is_installed_outlet
    device_ids={x['id'] for x in p['ports']};fit_ids=[x['id'] for x in fittings]
    threaded_ids={x['id'] for x in p['ports'] if not is_installed_outlet(x)}
    if any(f.get('mount',{}).get('device_port') in device_ids-threaded_ids for f in fittings):
        raise InputError('已装接头中心不能重复安装设备口接头')
    mounted={f['mount']['device_port'] for f in fittings if f.get('mount') and f['kind']=='elbow'}
    if any(x.get('adapter')=='required' and x['id'] not in mounted for x in p['ports']):raise InputError('必须使用设备口90°弯头的气口未安装弯头')
    if is_manufacturer(p.get('fitting_catalog')):
        all_mounted={f['mount']['device_port'] for f in fittings if f.get('mount')}
        if not threaded_ids.issubset(all_mounted):raise InputError('Rc设备气口必须安装匹配的实物直通、弯头或直装三通')
        if any(f['kind'] in ('union','elbow') and not f.get('mount') for f in fittings):raise InputError('RT直通和弯头只能安装在Rc设备气口，不能作为双卡套接头使用')
        if any(v in threaded_ids or any(x['id']==v and x.get('interface_kind')=='male_thread' for f in fittings for x in f['ports']) for e in edges for v in e):
            raise InputError('管路必须连接卡套孔，不能直接连接Rc气口或R外螺纹')
    if len(set(fit_ids))!=len(fit_ids) or device_ids.intersection(fit_ids):raise InputError('接头与设备气口的实例编号冲突')
    em=endpoint_map(p,fittings);used=Counter();graph=nx.Graph()
    for port in p['ports']:graph.add_node(port['id'],group=port['group'])
    for f in fittings:
        if f['kind']!='plug':graph.add_node(f['id'],group=f['group'])
    for edge in list(edges)+mounting_edges(p,fittings):
        if not isinstance(edge,(list,tuple)) or len(edge)!=2 or any(v not in em for v in edge):raise InputError('连接引用未知孔位')
        a,b=map(em.get,edge)
        if a['id']==b['id'] or a['group']!=b['group']:raise InputError('连接重复端点或串接不同气路')
        used.update(edge);u=a['owner'] if a['id'] not in p['groups'][a['group']] else a['id'];v=b['owner'] if b['id'] not in p['groups'][b['group']] else b['id']
        if u==v or graph.has_edge(u,v):raise InputError('连接不能形成自环或重复连接')
        graph.add_edge(u,v)
    if any(v!=1 for v in used.values()) or any(used[t['id']]!=1 for t in p['ports']):raise InputError('设备气口未完整连接或孔位重复占用')
    for group,ids in p['groups'].items():
        ns=[n for n,d in graph.nodes(data=True) if d['group']==group];subgraph=graph.subgraph(ns)
        if not nx.is_tree(subgraph):raise InputError('同一气路必须形成完整连通树')
    return em
