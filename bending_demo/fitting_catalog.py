"""Versioned official CAD models for metric 316 SS / ISO tapered fittings.

Static manufacturer assets are keyed by SKU and their manifest SHA-256. The
small immutable catalogue cache lasts for this build; moving an instance always
creates fresh world geometry. Legacy illustrative tasks opt out explicitly or
by omitting fitting_catalog, so old task dimensions are never silently changed.
"""
from __future__ import annotations
import copy
import hashlib
import itertools
import json
import math
from functools import lru_cache
from pathlib import Path

VERSION='instrumentation-316-rt/3.0'
STEP_VERSION='swagelok-316-rt/2.0'
PREVIEW_VERSION='swagelok-316-rt/1.0'
LEGACY='illustrative-fittings/1.0'
ROOT=Path(__file__).resolve().parent/'assets/fittings'
ROOTS={VERSION:ROOT/'instrumentation-step',STEP_VERSION:ROOT/'swagelok-step',PREVIEW_VERSION:ROOT/'swagelok'}
THREADS={'Rc1/4':'4','Rc3/8':'6','Rc1/2':'8'}
NAMES={'tee':'Swagelok 等径卡套三通','union':'Swagelok 设备口直通','elbow':'Swagelok 设备口90°弯头'}


def is_manufacturer(version):
    return isinstance(version,str) and version in ROOTS


@lru_cache(maxsize=3)
def registry(version=VERSION):
    from planner import InputError
    if not is_manufacturer(version):raise InputError('未知厂家接头目录版本')
    value=json.loads((ROOTS[version]/'catalogue.json').read_text('utf-8'))
    if value['version']!=version:raise ValueError('厂家接头目录版本不符')
    return value



def transform_geometry(g,world):
    from solid_geometry import freeze
    if g['type']=='compound':return freeze({**g,'children':[transform_geometry(c,world) for c in g['children']]})
    return freeze({**g,'vertices':[world(v) for v in g['vertices']]})


def flatten_geometry(g):
    if g['type']=='mesh':return g['vertices'],g['triangles']
    vertices=[];triangles=[]
    for child in g['children']:
        vv,ff=flatten_geometry(child);offset=len(vertices)
        vertices.extend(vv);triangles.extend([[i+offset for i in face] for face in ff])
    return vertices,triangles


def model_bytes(number,version=VERSION):
    from planner import InputError
    row=next((x for x in registry(version)['models'] if x['part_number']==number),None)
    if row is None:raise InputError('未知厂家接头型号：'+str(number))
    blob=(ROOTS[row.get('resource_catalogue',version)]/row['mesh_file']).read_bytes()
    if hashlib.sha256(blob).hexdigest()!=row['mesh_sha256']:raise InputError('厂家接头模型校验失败：'+number)
    return blob


def step_bytes(number,version=VERSION):
    from planner import InputError
    row=next((x for x in registry(version)['models'] if x['part_number']==number),None)
    if not row or not row.get('step_file'):raise InputError('此目录版本没有厂家STEP源文件')
    blob=(ROOTS[row.get('resource_catalogue',version)]/row['step_file']).read_bytes()
    if hashlib.sha256(blob).hexdigest()!=row['step_sha256']:raise InputError('厂家STEP源文件校验失败：'+number)
    return blob


def display_bytes(number,version=VERSION,*,mesh='fine'):
    from planner import InputError
    if mesh not in ('fine','planning'):raise InputError('未知显示网格')
    if mesh=='planning':
        blob=model_bytes(number,version)
        geometry=json.loads(blob)['geometry']
        vertices,triangles=flatten_geometry(geometry)
        return json.dumps(dict(positions=[v for p in vertices for v in p],
            indices=[v for p in triangles for v in p],
            metadata=dict(schema='manufacturer-fitting-display/1.0',part_number=number,
                catalogue=version,source_mesh_sha256=hashlib.sha256(blob).hexdigest(),
                representation='planning',units='mm')),separators=(',',':')).encode('utf-8')
    row=next((x for x in registry(version)['models'] if x['part_number']==number),None)
    if not row or not row.get('display_file'):raise InputError('此目录版本没有独立显示网格')
    blob=(ROOTS[row.get('resource_catalogue',version)]/row['display_file']).read_bytes()
    if hashlib.sha256(blob).hexdigest()!=row['display_sha256']:raise InputError('厂家显示网格校验失败：'+number)
    return blob


def validation_bytes(number,version=VERSION):
    from planner import InputError
    row=next((x for x in registry(version)['models'] if x['part_number']==number),None)
    if not row or not row.get('validation_file'):raise InputError('此目录版本没有精细复核网格')
    blob=(ROOTS[row.get('resource_catalogue',version)]/row['validation_file']).read_bytes()
    if hashlib.sha256(blob).hexdigest()!=row['validation_sha256']:raise InputError('厂家精细复核网格校验失败：'+number)
    return blob


@lru_cache(maxsize=44)
def validation_model(number,version=VERSION):
    from solid_geometry import validate_geometry,freeze,native
    item=json.loads(validation_bytes(number,version))
    for key in ('geometry','mount_body_geometry'):
        if key in item:
            item[key]=validate_geometry(item[key]);native(item[key])
    return freeze(item)


def validation_fittings(fittings):
    """Final checks share the route validator, replacing only STEP mesh detail.

    The fine world mesh is temporary. Search/storage continue to hold compact
    geometry; rendered parts use the same compact STEP geometry as search.
    """
    from fittings import ROTATIONS,mv
    from planner import add
    from planning_control import check
    from solid_geometry import freeze,geometry_bounds
    output=[]
    for f in fittings:
        check();spec=f.get('spec',{});version=spec.get('fitting_catalog')
        if version not in (VERSION,STEP_VERSION):
            output.append(f);continue
        row=next(x for x in registry(version)['models'] if x['part_number']==f['part_number'])
        if spec.get('model_sha256')!=row['mesh_sha256']:raise ValueError('精细复核模型哈希与方案不一致')
        item=validation_model(f['part_number'],version);rot=f.get('rotation_matrix',ROTATIONS[f['orientation']])
        def obstacle(key,identifier):
            g=item[key]
            world=transform_geometry(g,lambda v:list(add(f['center'],mv(rot,v))))
            lo,hi=geometry_bounds(world)
            return dict(id=identifier,owner=f['id'],min=lo,max=hi,geometry=world)
        verified={**f,'obstacles':[obstacle('geometry',f['id']+'/body')]}
        if 'mount_body_geometry' in item:
            verified['mount_body_obstacle']=obstacle('mount_body_geometry',f['id']+'/non_mating_body')
        output.append(verified)
    return output


def step_instances(fittings):
    """Unambiguous rigid placement of original native-mm STEP source files."""
    from fittings import ROTATIONS
    instances=[]
    for f in fittings:
        spec=f.get('spec',{});version=spec.get('fitting_catalog')
        if version not in (VERSION,STEP_VERSION):continue
        item=model(f['part_number'],version);t=item['transform'];r=f.get('rotation_matrix',ROTATIONS[f['orientation']])
        rotation=[[sum(r[i][k]*t['rotation'][k][j] for k in range(3)) for j in range(3)] for i in range(3)]
        offset=[f['center'][i]-sum(rotation[i][j]*t['origin'][j] for j in range(3)) for i in range(3)]
        instances.append(dict(id=f['id'],part_number=f['part_number'],catalogue=version,
            source_file='manufacturer_models/'+item['source']['file'],source_sha256=item['source']['sha256'],
            native_to_world=[rotation[i]+[offset[i]] for i in range(3)]+[[0,0,0,1]],
            units='mm',convention='column vector; world = native_to_world @ [STEP_x, STEP_y, STEP_z, 1]'))
    return instances


@lru_cache(maxsize=65)
def model(number,version=VERSION):
    from solid_geometry import validate_geometry,freeze,native
    blob=model_bytes(number,version)
    item=json.loads(blob)
    item['geometry']=validate_geometry(item['geometry'])
    native(item['geometry'])
    if 'mount_body_geometry' in item:
        item['mount_body_geometry']=validate_geometry(item['mount_body_geometry'])
        native(item['mount_body_geometry'])
    return freeze(item)


def default_thread(diameter,version=VERSION):
    from planner import InputError
    value=registry(version)['default_threads'].get(f'{diameter:g}')
    if value is None:raise InputError('厂家接头库支持管外径8、10、12 mm')
    return value


def part_number(kind,diameter,thread=None,version=VERSION):
    from planner import InputError
    default_thread(diameter,version)
    if kind=='tee':
        if thread is not None:
            if version!=VERSION or diameter!=8 or thread!='Rc1/4':
                raise InputError('直装三通当前仅支持8 mm管与Rc1/4气口，需使用组合厂家目录3.0')
            return 'CBTM8M-4R-S316'
        return f'SS-{diameter:g}M0-3'
    if kind not in ('union','elbow') or (thread or default_thread(diameter,version)) not in THREADS:
        raise InputError('厂家接头类型或设备Rc螺纹不在当前目录内')
    return f'SS-{diameter:g}M0-{1 if kind=="union" else 2}-{THREADS[thread or default_thread(diameter,version)]}RT'


def spec_for(kind,diameter,thread=None,overrides=None,*,version=VERSION):
    from planner import InputError,number
    number_=part_number(kind,diameter,thread,version)
    row=next(x for x in registry(version)['models'] if x['part_number']==number_)
    dims=row['catalogue_dimensions_mm']
    spec=dict(kind=kind,name=row.get('name',NAMES[kind]),diameter_mm=diameter,connection_spec=f'tube-{diameter:g}',
        manufacturer=row.get('manufacturer','Swagelok'),material='316 stainless steel',part_number=number_,
        fitting_catalog=version,model_sha256=row['mesh_sha256'],
        body_radius_mm=dims['nut_G']/math.sqrt(3),arm_mm=max(math.dist(x['position'],[0,0,0]) for x in row['ports']),
        insertion_mm=dims['D'],min_straight_mm=max(25*diameter/8,dims['D']+5),maintenance_mm=0.,pitch_mm=70*diameter/8,
        dimension_status=row['dimension_status'],catalogue_dimensions_mm=copy.deepcopy(dims),
        source_url=row['source_url'],source_format=row['source_format'],dimension_source=copy.deepcopy(row['dimension_source']))
    if row.get('thread'):spec['thread']=copy.deepcopy(row['thread'])
    custom=overrides or {}
    if not isinstance(custom,dict) or set(custom)-{'min_straight_mm','maintenance_mm'}:
        raise InputError('厂家尺寸由型号确定；仅可覆盖min_straight_mm和maintenance_mm')
    for key,value in custom.items():spec[key]=number(value,key,0 if key=='maintenance_mm' else dims['D'],1000)
    return spec


def specs(diameter,overrides=None,version=VERSION):
    from planner import InputError
    overrides=overrides or {}
    if not isinstance(overrides,dict) or set(overrides)-set(NAMES):raise InputError('厂家目录仅含直通、设备口弯头和等径三通')
    return {kind:spec_for(kind,diameter,overrides=overrides.get(kind),version=version) for kind in NAMES}


def normalize_port(source,port,diameter,version=VERSION):
    from planner import InputError,number
    thread=source.get('port_thread',default_thread(diameter,version))
    if thread not in THREADS:raise InputError('设备气口螺纹需为Rc1/4、Rc3/8或Rc1/2')
    rows=[spec_for(kind,diameter,thread,version=version)['thread'] for kind in ('union','elbow')]
    maximum=min(row['max_model_engagement_mm'] for row in rows)
    engagement=number(source.get('thread_engagement_mm',rows[0]['gauge_length_mm']),'螺纹旋入参考深度',0,maximum)
    port.update(port_thread=thread,thread_engagement_mm=engagement,
        thread_engagement_basis='editable_basic_gauge_reference_not_verified_installation',
        port_thread_basis=source.get('port_thread_basis','explicit' if 'port_thread' in source else 'project_default_pair'))


def spec_for_pose(f,catalogue):
    spec=catalogue[f['kind']]
    if not is_manufacturer(spec.get('fitting_catalog')) or not f.get('part_number'):return spec
    version=spec['fitting_catalog']
    row=next((x for x in registry(version)['models'] if x['part_number']==f['part_number']),None)
    from planner import InputError
    if not row or row['kind']!=f['kind'] or row['diameter_mm']!=spec['diameter_mm']:
        raise InputError('锁定接头型号与类型或管径不匹配')
    return spec_for(f['kind'],spec['diameter_mm'],row.get('thread',{}).get('equipment_thread'),
                    {k:spec[k] for k in ('min_straight_mm','maintenance_mm')},version=version)


def pose_quaternion(value):
    import numpy as np
    from planner import InputError,number
    if not isinstance(value,(list,tuple)) or len(value)!=4: raise InputError('气口四元数需为[w,x,y,z]')
    q=np.array([number(v,'气口四元数') for v in value]);length=float(np.linalg.norm(q))
    if length<1e-8 or abs(length-1)>.05: raise InputError('气口四元数模长需接近1')
    return (q/length).tolist()


def rigid_rotation(value):
    import numpy as np
    from planner import InputError,vector
    if not isinstance(value,(list,tuple)) or len(value)!=3: raise InputError('接头旋转矩阵需为3×3')
    r=np.array([vector(row,'旋转矩阵') for row in value])
    if not np.allclose(r.T@r,np.eye(3),atol=1e-7,rtol=0) or abs(float(np.linalg.det(r))-1)>1e-7:
        raise InputError('接头姿态必须为正交且行列式为+1的刚体旋转')
    return r.tolist()


def instance(kind,id_,center,orientation,spec,group,locked,*,rotation_matrix=None):
    from planner import add,sub,mul
    from fittings import ROTATIONS,mv
    from solid_geometry import freeze,geometry_bounds
    version=spec['fitting_catalog']
    item=model(spec['part_number'],version);rot=rigid_rotation(rotation_matrix) if rotation_matrix is not None else ROTATIONS[orientation]
    if item['kind']!=kind or spec['model_sha256']!=next(x['mesh_sha256'] for x in registry(version)['models'] if x['part_number']==spec['part_number']):
        raise ValueError('接头型号与受校验模型不符')
    def world(v):return list(add(center,mv(rot,v)))
    def transform(g):return transform_geometry(g,world)
    geometry=transform(item['geometry']);lo,hi=geometry_bounds(geometry)
    obstacle=dict(id=id_+'/body',owner=id_,min=lo,max=hi,geometry=geometry)
    if item.get('display_mesh'):
        from urllib.parse import quote
        # Share the immutable local display asset. Search candidates transform
        # only the controlled collision mesh; the existing viewer places the
        # selected display mesh by the same rigid pose when a candidate is shown.
        parts=[dict(id=id_+'/body',label=id_+' · '+spec['part_number'],shape='mesh',
            url='/api/fittings/'+spec['part_number']+'/display.json?catalogue='+quote(version,safe=''),
            source_center=[0,0,0],center=list(center),rotation_matrix=rot,
            display_sha256=item['display_mesh']['sha256'],fitting_catalog=version,
            color='#aeb6bd',category='fitting',collision=True,part_number=spec['part_number'])]
    else:
        parts=[dict(id=id_+'/body',label=id_+' · '+spec['part_number'],shape='mesh',
            positions=[x for v in geometry['vertices'] for x in v],indices=[x for f in geometry['triangles'] for x in f],
            center=list(center),color='#aeb6bd',category='fitting',collision=True,part_number=spec['part_number'])]
    ports=[]
    for p in item['ports']:
        axis=mv(rot,p['axis']);position=world(p['position']);insertion=p['insertion_mm']
        ports.append(dict(id=id_+'/'+str(p['index']),position=position,seat=list(sub(position,mul(axis,insertion))),axis=axis,
            owner=id_,group=group,diameter_mm=spec['diameter_mm'],connection_spec=spec['connection_spec'],
            interface_kind=p['kind'],insertion_mm=insertion,min_straight_mm=spec['min_straight_mm']))
    obj=dict(id=id_,kind=kind,name=spec['name'],part_number=spec['part_number'],manufacturer=spec['manufacturer'],
        material=spec['material'],center=list(center),orientation=orientation,group=group,locked=locked,
        spec=copy.deepcopy(spec),ports=ports,parts=parts,obstacles=[obstacle])
    if rotation_matrix is not None: obj['rotation_matrix']=rot
    if item.get('mount_body_geometry'):
        body=transform(item['mount_body_geometry']);bl,bh=geometry_bounds(body)
        obj['mount_body_obstacle']=dict(id=id_+'/non_mating_body',owner=id_,min=bl,max=bh,geometry=body)
    return obj


def mounted(port,catalogue,kind='elbow',id_=None):
    from fittings import ROTATIONS,mv,instance as make_instance
    from planner import add,sub,mul,dist
    base=catalogue[kind]
    version=base['fitting_catalog']
    spec=spec_for(kind,base['diameter_mm'],port['port_thread'],{k:base[k] for k in ('min_straight_mm','maintenance_mm')},version=version)
    item=model(spec['part_number'],version);tip=item['ports'][0]['position'];seen=set()
    if port['thread_engagement_mm']>spec['thread']['max_model_engagement_mm']+1e-6:return
    continuous=max(abs(v) for v in port['axis'])<1-1e-8 or 'pose_quaternion_wxyz' in port
    rotations=list(enumerate(ROTATIONS))
    if continuous:
        import numpy as np
        from scipy.spatial.transform import Rotation
        from planner import initial_normal
        x=-np.asarray(port['axis'],dtype=float)
        q=port.get('pose_quaternion_wxyz')
        y=(Rotation.from_quat(q[1:]+q[:1]).apply([1,0,0]) if q else np.asarray(initial_normal(x)))
        y=y-x*float(x@y)
        if np.linalg.norm(y)<1e-8:y=np.asarray(initial_normal(x))
        y/=np.linalg.norm(y);z=np.cross(x,y)
        rotations=[]
        for i in range(1 if kind=='union' else 4):
            a=i*math.pi/2;yy=y*math.cos(a)+z*math.sin(a)
            rotations.append((i,np.column_stack((x,yy,np.cross(x,yy))).tolist()))
    for i,rotation in rotations:
        if dist(mv(rotation,[1,0,0]),mul(port['axis'],-1))>1e-7:continue
        target=sub(port['position'],mul(port['axis'],port['thread_engagement_mm']))
        center=sub(target,mv(rotation,tip))
        f=make_instance(kind,id_ or port['id']+'-E',center,i,spec,port['group'],rotation_matrix=rotation if continuous else None)
        direction=tuple(f['ports'][1]['axis'])
        if direction in seen:continue
        seen.add(direction)
        f['mount']=dict(device_port=port['id'],socket=f['ports'][0]['id'],
            engagement_mm=port['thread_engagement_mm'],equipment_thread=port['port_thread'],male_thread=spec['thread']['male_thread'])
        yield f


def mount_valid(f,port,socket):
    from planner import dist,dot,sub,mul
    if not port or port.get('scan_contact_mode')=='installed_outlet' or not socket or f['kind'] not in ('union','elbow','tee') or f['group']!=port['group']:return False
    try:expected=part_number(f['kind'],port['diameter_mm'],port['port_thread'],f['spec']['fitting_catalog'])
    except ValueError:return False
    if f.get('part_number')!=expected or not f.get('spec',{}).get('thread'):return False
    if f['kind']=='tee' and port.get('scan_contact_mode')=='existing_fitting':return False
    maximum=f['spec']['thread']['max_model_engagement_mm']
    if port['thread_engagement_mm']>maximum+1e-6:return False
    target=sub(port['position'],mul(port['axis'],port['thread_engagement_mm']))
    return (f.get('part_number')==expected and socket.get('interface_kind')=='male_thread'
        and dist(socket['position'],target)<1e-6 and dot(socket['axis'],port['axis'])<-.999999
        and abs(f['mount'].get('engagement_mm',-1)-port['thread_engagement_mm'])<1e-6
        and f['mount'].get('equipment_thread')==port['port_thread'])


def mounting_contact(f,solid,obstacle,p):
    """Only the neck may enter its named device, and only behind the mouth plane."""
    from fittings import box_overlap
    from planner import dot,sub
    if solid['id']!=f['id']+'/body' or not f.get('mount_body_obstacle'):return False
    port=next((x for x in p['ports'] if x['id']==f['mount']['device_port']),None)
    if not port or not port['owner'] or not str(obstacle.get('id','')).startswith(port['owner']+'/'):return False
    if p.get('point_cloud') and obstacle.get('id')=='point-cloud/body':
        from point_cloud_contact import fitting_check
        shared = fitting_check(f,obstacle,p)
        if shared is not None:return shared['valid']
        # The male thread may mate with this imported device. Every vertex of
        # the non-mating body is still checked against the entire point cloud;
        # no cloud samples or a forward cylinder are deleted to force a fit.
        return not box_overlap(f['mount_body_obstacle'],obstacle,p['clearance_mm']+f['spec'].get('maintenance_mm',0))
    farthest=[obstacle['max'][k] if port['axis'][k]>=0 else obstacle['min'][k] for k in range(3)]
    if dot(sub(farthest,port['position']),port['axis'])>.001:return False
    return not box_overlap(f['mount_body_obstacle'],obstacle,p['clearance_mm']+f['spec'].get('maintenance_mm',0))


def _adapter_layouts(layout,ports,p,catalogue):
    """Existing layout queue, with a physical connector at every threaded port."""
    from fittings import fitting_layout_valid,endpoint_map,check_topology
    from layout_search import _cost
    from planning_control import check
    if p['connections']:return []
    em=endpoint_map(p,layout['fittings']);choices=[]
    occupied={f['mount']['device_port'] for f in layout['fittings'] if f.get('mount')}
    from point_cloud_contact import is_installed_outlet
    pending=[port for port in ports if port['id'] not in occupied and not is_installed_outlet(port)]
    for port in pending:
        edge=next((e for e in layout['edges'] if port['id'] in e),None)
        if edge is None:continue
        target=em[edge[1] if edge[0]==port['id'] else edge[0]]
        options=[]
        kinds=(['union'] if port.get('adapter')!='required' else [])+(['elbow'] if port.get('adapter') in ('auto','required') and 'elbow' in p['network_options']['allow_kinds'] else [])
        for kind in kinds:
            for f in mounted(port,catalogue,kind):
                check()
                if fitting_layout_valid(layout['fittings']+[f],p):
                    options.append((_cost(f['ports'][1],target,p)+_cost(target,f['ports'][1],p),f))
        if not options:return []
        # Start with straight outlets unless explicitly required; all elbow
        # directions still enter the same bounded proposal pool below.
        options.sort(key=lambda x:(x[1]['kind']!='union',x[0],x[1]['orientation']))
        choices.append([f for _,f in options])
    if len(choices)!=len(pending):return []
    base=tuple(fs[0] for fs in choices);variants=[base]
    for direction in range(1,5):
        for k,fs in enumerate(choices):
            if direction<len(fs):variants.append(base[:k]+(fs[direction],)+base[k+1:])
    for offset in range(1,5):
        variants.append(tuple(fs[(offset+i)%len(fs)] for i,fs in enumerate(choices)))
    # Two physical outlets have at most 5 x 5 choices. Enumerate that finite
    # pair, including both changed ends; fixed offset cycles miss valid pairs.
    if len(choices)==2:variants.extend(itertools.product(*choices))
    out=[];seen=set()
    for adapters in variants:
        key=tuple((f['part_number'],f['orientation']) for f in adapters)
        if key in seen:continue
        seen.add(key);check()
        mapping={f['mount']['device_port']:f['ports'][1]['id'] for f in adapters}
        fits=layout['fittings']+list(adapters);edges=[[mapping.get(v,v) for v in e] for e in layout['edges']]
        if not fitting_layout_valid(fits,p):continue
        group=ports[0]['group'];check_topology({**p,'ports':ports,'groups':{group:[x['id'] for x in ports]}},fits,edges)
        out.append({**layout,'fittings':fits,'edges':edges,'layout_method':layout['layout_method']+' + manufacturer ports'})
    return out


def adapter_layouts(layout,ports,p,catalogue,seen_direct=None):
    """Interleave direct-mounted tee topology with the existing adapter pool."""
    original=_adapter_layouts(layout,ports,p,catalogue)
    from mounted_tees import collapsed_layouts
    from layout_search import proxy,signature,pose_estimate
    direct=[]
    for item in collapsed_layouts(layout,ports,p,catalogue):
        # Collapsing a sampled free tee often yields the very same fixed mount.
        # Deduplicate before preparing terminal variants, within this group only.
        key=signature((item,))
        if seen_direct is not None:
            if key in seen_direct:continue
            seen_direct.add(key)
        options=_adapter_layouts(item,ports,p,catalogue)
        # Keep representative pairs for every physical mounted-tee pose; later
        # local comparisons retain the other directions under the same budget.
        options.sort(key=lambda x:(pose_estimate((x,),p),signature((x,))))
        direct.extend(options[:4])
    direct.sort(key=lambda item:(pose_estimate((item,),p),signature((item,))))
    if direct:
        # Resolve the immutable verification assets during layout preparation,
        # inside the original whole-network deadline. A cold STEP mesh load
        # must not consume a short per-layout routing slice after both tubes
        # have already been solved. The existing model cache is reused.
        from planning_control import check
        for number in sorted({f['part_number'] for item in direct for f in item['fittings']}):
            check();validation_model(number,p['fitting_catalog']);check()
    output=[]
    for old,new in itertools.zip_longest(original,direct):
        if old is not None:output.append(old)
        if new is not None:output.append(new)
    return output


def info(version=VERSION):
    data=copy.deepcopy(registry(version))
    data.update(label=('Swagelok + Hy-Lok 316 / Rc气口' if version==VERSION else 'Swagelok 316 / Rc气口'),supported_routing_kinds=['tee'],
        supported_mounted_kinds=['union','elbow']+(['tee'] if version==VERSION else []),thread_engagement_editable=True,
        notes=('厂家STEP实体，原生毫米尺度；界面统一使用规划网格，完整方案保留几何复核，导出保留原始STEP；' if version in (VERSION,STEP_VERSION) else '历史VRML网格，按每个型号目录尺寸恢复毫米尺度；')+
              '螺母为手紧参考位置。设备口Rc与接头R同规格配对；旋入深度为可编辑参考值。')
    return data


def examples(existing):
    """New inputs only. Historical presets and saved tasks retain their catalogue."""
    output=[]
    output.append(dict(name='直装三通 · 8 mm / Rc1/4 · 安装示例',example_category='厂家接头',
        description='合成安装示例：S口旋入参考4 mm，其余6 mm，R25弯模，间隙以工艺参数为准。该4 mm仅为此例输入，未验证现场螺纹安装；原现场任务不改。自动比较双出口直装三通与原分离接法。',
        fitting_catalog=VERSION,ports=[
            dict(id='S',position=[0,0,0],axis=[1,0,0],group='G1',owner='device-S',port_thread='Rc1/4',thread_engagement_mm=4,adapter='direct'),
            dict(id='U1',position=[20.5,300,0],axis=[0,-1,0],group='G1',owner='device-U1',port_thread='Rc1/4',thread_engagement_mm=6,adapter='direct'),
            dict(id='U2',position=[20.5,-300,0],axis=[0,1,0],group='G1',owner='device-U2',port_thread='Rc1/4',thread_engagement_mm=6,adapter='direct')],
        diameter_mm=8,wall_mm=1,radius_mm=25,min_straight_mm=2,clearance_mm=2,
        algorithm='templates',routing_style='equipment_axes_90deg',local_spatial_bends=False,
        obstacles=[dict(id='device-S/body',min=[-40,-30,-30],max=[0,30,30]),
                   dict(id='device-U1/body',min=[-5,300,-25],max=[46,340,25]),
                   dict(id='device-U2/body',min=[-5,-340,-25],max=[46,-300,25])],
        planner_options=dict(seed=7,time_limit_s=1.5,max_iterations=24000,attempts=1),
        network_options=dict(time_limit_s=60,max_layouts=32,beam_width=2,allow_kinds=['tee','union','elbow'],layout_strategy='feedback',direct_mount_tees=True)))
    for diameter in (8,10,12):
        thread=default_thread(diameter)
        ports=[dict(id='S',position=[-240,0,0],axis=[1,0,0],group='G1',owner='device-S'),
               dict(id='U1',position=[240,0,0],axis=[-1,0,0],group='G1',owner='device-U1'),
               dict(id='U2',position=[0,240,0],axis=[0,-1,0],group='G1',owner='device-U2')]
        for p in ports:p.update(port_thread=thread,adapter='direct',port_thread_basis='project_default_pair')
        output.append(dict(name=f'厂家接头 · {diameter} mm / {thread} · 等径三通',example_category='厂家接头',
            description='真实厂家网格与目录尺寸的三口示例；设备方块仅用于验证安装关系。Rc规格为项目默认，可逐口修改。',
            fitting_catalog=VERSION,ports=ports,diameter_mm=diameter,wall_mm=1,radius_mm=25,min_straight_mm=20,clearance_mm=4,
            algorithm='network_baseline',routing_style='equipment_axes_90deg',local_spatial_bends=False,
            obstacles=[dict(id='device-S/body',min=[-280,-25,-25],max=[-240,25,25]),
                       dict(id='device-U1/body',min=[240,-25,-25],max=[280,25,25]),
                       dict(id='device-U2/body',min=[-25,240,-25],max=[25,280,25])],
            locked_fittings=[dict(id='T',kind='tee',center=[0,0,0],orientation=0,group='G1')],
            network_options=dict(time_limit_s=15,max_layouts=8,beam_width=2,allow_kinds=['tee','union','elbow'],stop_after_first_solution=True)))
    for task in existing:
        if task.get('example_category')!='干净执行器场景':continue
        p=copy.deepcopy(task)
        p['name']+=' · Swagelok + Hy-Lok';p['example_category']='厂家接头';p['fitting_catalog']=VERSION
        p['description']=p.get('description','')+' 已启用Swagelok与Hy-Lok实物接头；各气口Rc规格先用项目默认，按设备图纸逐口修改。'
        p['network_options']['allow_kinds']=['tee','union','elbow'];p.pop('fitting_specs',None)
        p.pop('fitting_catalog_sha256',None)
        for port in p['ports']:port.update(port_thread=default_thread(p['diameter_mm']),port_thread_basis='project_default_pair')
        output.append(p)
    return output
