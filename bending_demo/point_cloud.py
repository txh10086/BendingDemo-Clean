"""Immutable PLY imports, explicit pose conventions and conservative occupancy.

The original PLY is retained. Display sampling never deletes collision samples.
No camera visibility, registration, device identification or free-space claim is
inferred from an unorganized single cloud. Coordinates stay in the input frame.
"""
from __future__ import annotations
import csv
import hashlib
import io
import json
import math
import os
import re
import threading
from pathlib import Path
import numpy as np
from scipy.spatial import ConvexHull, QhullError
from scipy.spatial.transform import Rotation
from storage_io import atomic_write

SCHEMA = 'point-cloud-scene/1.0'
ROOT = Path(os.environ.get('BENDING_POINT_CLOUD_ROOT') or Path(__file__).parent/'runtime/point_clouds')
MAX_BYTES = 144 * 1024 * 1024  # Five million XYZ, normal and curvature float32 records plus header.
PLY_SIZE_ERROR = f'PLY文件需为1字节至{MAX_BYTES // (1024 * 1024)} MiB'
MAX_POINTS = 5_000_000
MAX_CELLS = 200_000
_lock = threading.RLock()
TYPES = {'char':'i1','int8':'i1','uchar':'u1','uint8':'u1','short':'i2','int16':'i2',
         'ushort':'u2','uint16':'u2','int':'i4','int32':'i4','uint':'u4','uint32':'u4',
         'float':'f4','float32':'f4','double':'f8','float64':'f8'}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',',':')).encode('utf-8')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def read_ply(data, units='m'):
    """Read scalar vertex properties by their names, not a fixed byte layout."""
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
        raise ValueError(PLY_SIZE_ERROR)
    if units not in ('m','mm'):
        raise ValueError('点云单位必须明确选择m或mm')
    stream = io.BytesIO(data)
    if stream.readline().strip() != b'ply':
        raise ValueError('文件不是PLY格式')
    fmt = None; count = None; props = []; element = None; prior = 0
    for _ in range(512):
        line = stream.readline()
        if not line or stream.tell() > 65536:
            raise ValueError('PLY头部缺失或过长')
        try: words = line.decode('ascii').strip().split()
        except UnicodeDecodeError as ex: raise ValueError('PLY头部必须为ASCII文本') from ex
        if not words or words[0] in ('comment','obj_info'): continue
        if words[0] == 'end_header': break
        if words[0] == 'format':
            if len(words) != 3 or words[2] != '1.0' or words[1] not in ('ascii','binary_little_endian','binary_big_endian'):
                raise ValueError('支持PLY 1.0的ASCII、小端和大端格式')
            fmt = words[1]
        elif words[0] == 'element':
            if len(words) != 3 or not words[2].isdigit(): raise ValueError('PLY元素数量无效')
            element = words[1]; n = int(words[2])
            if element == 'vertex':
                if count is not None or prior: raise ValueError('PLY的vertex需为第一个非空元素，且只能出现一次')
                count = n
            elif count is None: prior += n
        elif words[0] == 'property' and element == 'vertex':
            if len(words) != 3 or words[1] not in TYPES:
                raise ValueError('PLY顶点属性需为标量，暂不支持顶点list属性')
            if words[2] in [p[0] for p in props]: raise ValueError('PLY顶点属性名称重复')
            props.append((words[2], TYPES[words[1]]))
    else: raise ValueError('PLY头部过长')
    if not fmt or count is None or not 1 <= count <= MAX_POINTS:
        raise ValueError('PLY需包含1至5000000个顶点')
    names = [p[0] for p in props]
    if not {'x','y','z'} <= set(names) or len(props) > 64:
        raise ValueError('PLY顶点需含x、y、z，最多64个属性')
    if fmt == 'ascii':
        try: arr = np.loadtxt(stream, dtype=np.float64, max_rows=count, ndmin=2)
        except (ValueError, UnicodeDecodeError) as ex: raise ValueError('PLY文本顶点数据不完整或含非法数值') from ex
        if arr.shape != (count,len(props)): raise ValueError('PLY顶点数或每行属性数量与头部不符')
        columns = {name:arr[:,i] for i,name in enumerate(names)}
    else:
        order = '<' if fmt == 'binary_little_endian' else '>'
        dtype = np.dtype([(name,order+kind) for name,kind in props])
        if len(data)-stream.tell() < count*dtype.itemsize: raise ValueError('PLY二进制顶点数据被截断')
        arr = np.frombuffer(data, dtype=dtype, count=count, offset=stream.tell())
        columns = {name:arr[name] for name in names}
    xyz = np.column_stack([columns[k] for k in ('x','y','z')]).astype(np.float64)
    valid = np.isfinite(xyz).all(axis=1); xyz = xyz[valid]
    if not len(xyz): raise ValueError('PLY没有有限的XYZ坐标')
    if units == 'm': xyz *= 1000.
    if np.max(np.abs(xyz)) > 9900: raise ValueError('点云超出±9900 mm工作范围，请核对m/mm单位或预先变换坐标')
    colors = None
    if {'red','green','blue'} <= set(names):
        colors = np.column_stack([columns[k][valid] for k in ('red','green','blue')]).astype(float)
        if not np.isfinite(colors).all(): colors = None
        else: colors = np.clip(colors/255.,0,1)
    return xyz,colors,dict(format=fmt,input_points=count,finite_points=len(xyz),
                          removed_nonfinite_points=int(count-len(xyz)),properties=names,input_units=units,
                          planning_units='mm',scale_to_mm=1000 if units=='m' else 1,
                          bounds_mm=[xyz.min(axis=0).tolist(),xyz.max(axis=0).tolist()])


def occupied_grid(xyz, size, padding):
    from solid_geometry import freeze
    origin = np.floor(xyz.min(axis=0)/size)*size
    cells = np.unique(np.floor((xyz-origin)/size).astype(np.int32), axis=0)
    if len(cells) > MAX_CELLS:
        raise ValueError(f'占用体素有{len(cells)}个，超过200000；请增大体素边长后重新导入')
    return freeze(dict(type='voxel_grid',origin=origin.tolist(),size=float(size),
                       cells=cells.tolist(),error_mm=float(padding)))


def outlet_settings(value, size, mode):
    from planner import number, vector, unit
    if mode != 'surface_voxels' or not isinstance(value,dict):
        raise ValueError('气口局部细化需使用观测表面体素')
    fine=number(value.get('voxel_mm'),'气口局部体素边长',.5,30)
    if fine>=size or abs(size/fine-round(size/fine))>1e-8:
        raise ValueError('局部体素必须小于整体体素，且能够整分整体体素')
    regions=value.get('regions')
    if not isinstance(regions,list) or not 1<=len(regions)<=64:
        raise ValueError('局部细化需提供1至64个气口位姿')
    outlets=set()
    for row in regions:
        if not isinstance(row,dict):raise ValueError('气口细化区域格式无效')
        pos=vector(row.get('center_mm'),'局部细化中心')
        axis=vector(row.get('axis'),'局部细化朝向')
        if abs(math.dist(axis,(0,0,0))-1)>1e-10:axis=unit(axis)
        outlets.add((tuple(pos),tuple(round(v,12) for v in axis)))
    return dict(voxel_mm=fine,radius_mm=number(value.get('radius_mm',40.),'细化半径',.5,1000),
                length_mm=number(value.get('length_mm',60.),'细化轴向长度',0,1000),
                regions=[dict(center_mm=list(p),axis=list(a)) for p,a in sorted(outlets)])


def outlet_grids(xyz, size, padding, settings):
    """Assign whole parent cells to exactly one level, including ROI boundary cells."""
    from solid_geometry import freeze
    origin=np.floor(xyz.min(axis=0)/size)*size
    ijk=np.floor((xyz-origin)/size).astype(np.int32)
    cells,inverse=np.unique(ijk,axis=0,return_inverse=True)
    centers=origin+(cells+.5)*size
    selected=np.zeros(len(cells),dtype=bool)
    limit=settings['radius_mm']+math.sqrt(3)*size/2
    for outlet in settings['regions']:
        axis=np.asarray(outlet['axis'])
        delta=centers-outlet['center_mm']
        z=np.clip(delta@axis,0,settings['length_mm'])
        residual=delta-z[:,None]*axis
        selected |= np.einsum('ij,ij->i',residual,residual)<=limit**2
    if not selected.any():raise ValueError('所有气口细化区均未覆盖实测点，请核对位姿和单位')
    near=selected[inverse.ravel()]
    fine=settings['voxel_mm']
    detail=np.unique(np.floor((xyz[near]-origin)/fine).astype(np.int32),axis=0)
    far=cells[~selected]
    if len(detail)+len(far)>MAX_CELLS:
        raise ValueError(f'局部与外围合计{len(detail)+len(far)}个体素，超过{MAX_CELLS}，请增大局部或整体体素')
    def geometry(c,edge):
        return freeze(dict(type='voxel_grid',origin=origin.tolist(),size=edge,cells=c.tolist(),error_mm=padding))
    return geometry(detail,fine),geometry(far,size) if len(far) else None,int(near.sum())


def closed_envelope(xyz, padding):
    """Hull from ALL measured coordinates. No sampled hull may omit an extreme."""
    from solid_geometry import freeze
    try:
        hull = ConvexHull(xyz)
        selected = hull.vertices; inverse = {int(v):i for i,v in enumerate(selected)}
        vertices = xyz[selected]; faces = []
        for face, equation in zip(hull.simplices, hull.equations):
            a,b,c = (inverse[int(i)] for i in face)
            if np.dot(np.cross(vertices[b]-vertices[a],vertices[c]-vertices[a]),equation[:3]) < 0: b,c=c,b
            faces.append([a,b,c])
        if len(vertices)>100000 or len(faces)>200000: raise ValueError('点云凸包过于复杂，请裁剪输入区域')
        return freeze(dict(type='mesh',vertices=vertices.tolist(),triangles=faces,error_mm=float(padding)))
    except QhullError:
        # A planar/linear scan still has occupied thickness; do not silently
        # perturb input points or pretend that it defines a closed solid.
        lo=xyz.min(axis=0);hi=xyz.max(axis=0);thin=hi-lo<.1
        lo[thin]-=.05;hi[thin]+=.05
        return freeze(dict(type='box',min=lo.tolist(),max=hi.tolist(),error_mm=float(padding)))


def import_ply(data, *, filename='cloud.ply', units='m', voxel_mm=4., padding_mm=1., mode='convex_hull', root=None, outlet_refinement=None):
    from planner import number
    from solid_geometry import geometry_bounds
    size=number(voxel_mm,'体素边长',.5,30);padding=number(padding_mm,'点云附加余量',0,20)
    if mode not in ('convex_hull','surface_voxels'): raise ValueError('点云碰撞模式无效')
    source_hash=hashlib.sha256(data).hexdigest()
    settings=dict(schema=SCHEMA,source_sha256=source_hash,input_units=units,voxel_mm=size,padding_mm=padding,mode=mode)
    if outlet_refinement is not None:
        settings['outlet_refinement']=outlet_settings(outlet_refinement,size,mode)
    asset_id=digest(settings);base=Path(root or ROOT)/asset_id
    if (base/'metadata.json').is_file(): return reference(asset_id,root=root)
    xyz,colors,metadata=read_ply(data,units)
    far=None
    if outlet_refinement is None:
        grid=occupied_grid(xyz,size,padding)
    else:
        grid,far,near_count=outlet_grids(xyz,size,padding,settings['outlet_refinement'])
        metadata.update(outlet_points=near_count,surrounding_points=len(xyz)-near_count,outlet_cells=len(grid['cells']),
                        surrounding_cells=len(far['cells']) if far else 0)
    geometry=closed_envelope(xyz,padding) if mode=='convex_hull' else grid
    # Display-only 1 mm voxel representatives preserve the visible detail;
    # every input point still contributes to the collision representation.
    _,indices=np.unique(np.floor(xyz/1.).astype(np.int32),axis=0,return_index=True)
    if len(indices)>180000: indices=indices[np.linspace(0,len(indices)-1,180000,dtype=int)]
    view=xyz[indices]
    display=dict(schema='point-cloud-display/1.0',units='mm',positions=np.round(view,5).ravel().tolist(),
                 bounds=metadata['bounds_mm'],point_count=len(view))
    if colors is not None: display['colors']=np.round(colors[indices],4).ravel().tolist()
    bounds=geometry_bounds(geometry)
    obstacle=dict(id='point-cloud/body',min=bounds[0],max=bounds[1],geometry=geometry)
    if far:
        far_bounds=geometry_bounds(far)
        obstacle['surroundings']=dict(id='point-cloud/surroundings',min=far_bounds[0],max=far_bounds[1],geometry=far)
    metadata.update(settings,asset_id=asset_id,filename=Path(str(filename).replace('\\','/')).name[:120],
        source_bytes=len(data),collision_points=len(xyz),occupied_voxels=len(grid['cells'])+metadata.get('surrounding_cells',0),
        display_points=len(view),collision_sha256=digest(obstacle),display_sha256=digest(display),
        transform_to_mm=[[metadata['scale_to_mm'] if i==j and i<3 else 1 if i==j else 0 for j in range(4)] for i in range(4)],
        coordinate_frame='PLY original frame; no axis snap or recentering',
        occupancy_semantics=('convex envelope of all measured points; unobserved concavities inside envelope remain occupied'
                             if mode=='convex_hull' else 'full observed occupied cubes; unobserved space remains UNKNOWN'),
        unknown_space='not reconstructed; collision result is limited to this imported representation',
        padding_basis='user selected extra margin; not a measured sensor accuracy',machine_ready=False)
    with _lock:
        base.mkdir(parents=True,exist_ok=True)
        atomic_write(base/'source.ply',data)
        atomic_write(base/'collision.json',canonical(obstacle))
        atomic_write(base/'display.json',canonical(display))
        # Commit marker last. Interrupted imports never appear as complete.
        atomic_write(base/'metadata.json',canonical(metadata))
    return reference(asset_id,root=root)


def asset_path(asset_id, name, root=None):
    if not isinstance(asset_id,str) or not re.fullmatch(r'[a-f0-9]{64}',asset_id): raise ValueError('点云资源ID无效')
    if name not in ('metadata.json','collision.json','display.json','source.ply'): raise ValueError('点云资源类型无效')
    path=Path(root or ROOT)/asset_id/name
    if not path.is_file(): raise ValueError('点云资源不存在；请先重新导入原PLY及相同设置')
    return path


def reference(asset_id,root=None):
    meta=json.loads(asset_path(asset_id,'metadata.json',root).read_bytes())
    settings={key:meta[key] for key in ('schema','source_sha256','input_units','voxel_mm','padding_mm','mode')}
    if 'outlet_refinement' in meta:settings['outlet_refinement']=meta['outlet_refinement']
    if meta.get('asset_id')!=asset_id or digest(settings)!=asset_id:raise ValueError('点云元数据与资源ID不一致')
    return dict(schema=SCHEMA,asset_id=asset_id,source_sha256=meta['source_sha256'],collision_sha256=meta['collision_sha256'],
                metadata_sha256=digest(meta),metadata=meta)


def resolve(ref):
    if not isinstance(ref,dict) or ref.get('schema')!=SCHEMA: raise ValueError('点云场景引用格式无效')
    current=reference(ref.get('asset_id'))
    if any(ref.get(k)!=current[k] for k in ('source_sha256','collision_sha256','metadata_sha256')):
        raise ValueError('点云资源哈希与任务不一致，请重新导入')
    obstacle=json.loads(asset_path(ref['asset_id'],'collision.json').read_bytes())
    if digest(obstacle)!=current['collision_sha256']: raise ValueError('点云碰撞资源校验失败')
    from solid_geometry import validate_geometry
    obstacle['geometry']=validate_geometry(obstacle['geometry'])
    if 'surroundings' in obstacle:
        far=obstacle['surroundings']
        far['geometry']=validate_geometry(far['geometry'])
    return current,obstacle


def asset_bytes(asset_id,name):
    ref=reference(asset_id);data=asset_path(asset_id,name).read_bytes()
    expected={'source.ply':ref['source_sha256'],'collision.json':ref['collision_sha256'],
              'display.json':ref['metadata']['display_sha256'],'metadata.json':ref['metadata_sha256']}[name]
    if hashlib.sha256(data).hexdigest()!=expected:raise ValueError('点云资源内容校验失败：'+name)
    return data


def mounting_diagnostics(p,fittings):
    from solid_geometry import pair_distance
    from fittings import fitting_layout_valid
    if not p.get('point_cloud'):return None
    cloud=p['obstacles'][0];rows=[]
    surroundings=next((o for o in p['obstacles'] if o['id']=='point-cloud/surroundings'),None)
    for f in fittings:
        if not f.get('mount'):continue
        body=f.get('mount_body_obstacle') or f['obstacles'][0]
        from point_cloud_contact import fitting_check,fitting_outside_gap
        contact=fitting_check(f,cloud,p)
        if contact and contact['reason']=='associated_existing_fitting':
            contact['outside_gap_mm']=fitting_outside_gap(f,cloud,p)
            if surroundings:
                far_gap=pair_distance(body,surroundings)
                gap=contact['outside_gap_mm']
                contact['outside_gap_mm']=far_gap if gap is None else min(gap,far_gap)
            contact['outside_gap_exact']=True
        body_gap=pair_distance(body,cloud)
        if surroundings:body_gap=min(body_gap,pair_distance(body,surroundings))
        rows.append(dict(device_port=f['mount']['device_port'],part_number=f.get('part_number'),
                         non_mating_body_gap_mm=body_gap,
                         required_gap_mm=p['clearance_mm']+f.get('spec',{}).get('maintenance_mm',0),
                         scan_contact=contact,
                         valid=fitting_layout_valid([f],p)))
    from point_cloud_contact import is_installed_outlet, outlet_lead_check, socket_contacts
    outlets=[outlet_lead_check(port,p,socket_contacts([port],p,[],[])) for port in p['ports'] if is_installed_outlet(port)]
    return dict(checked=bool(rows or outlets),valid=bool(rows or outlets) and all(row['valid'] for row in rows+outlets),ports=rows,
                **({'outlets':outlets} if outlets else {}),
                mode=p['point_cloud']['metadata']['mode'],unknown_space_verified=False)


def display_part(ref):
    meta=ref['metadata'];lo,hi=meta['bounds_mm']
    return dict(id='point-cloud',label=meta['filename'],shape='point_cloud',category='point_cloud',
                url='/api/point-cloud/assets/'+ref['asset_id']+'/display.json',
                center=[(a+b)/2 for a,b in zip(lo,hi)],bounds=[lo,hi],
                color='#708899',collision=False,point_count=meta['display_points'],
                source_sha256=ref['source_sha256'])


def registration_csv(text):
    """Read the named columns of a field template-to-scene registration export."""
    fields = ('X_mm', 'Y_mm', 'Z_mm', 'qw', 'qx', 'qy', 'qz')
    metadata_fields = ('工件名称', '场景坐标系', '位姿方向', '质量状态', 'quality_passed', 'manual_adjusted',
                       'roll_deg', 'pitch_deg', 'yaw_deg', 'HALCON分数', '场景覆盖率_0到1', '模板支持率_0到1', '匹配点RMSE_mm')
    reader = csv.DictReader(io.StringIO(text), strict=True)
    if not reader.fieldnames or not set(fields).issubset(reader.fieldnames) or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError('识别 CSV 需包含 X_mm,Y_mm,Z_mm,qw,qx,qy,qz 各一列')
    rows, sources = [], []
    for record in reader:
        if None in record or any(record.get(k) is None for k in reader.fieldnames):
            raise ValueError(f'CSV 第 {reader.line_num} 行列数不匹配')
        if record.get('位姿方向') not in (None, '', '几何中心→场景'):
            raise ValueError('识别 CSV 需要从接头几何中心到场景的位姿')
        try:
            rows.append([float(record[k]) for k in fields])
        except ValueError as exc:
            raise ValueError(f'CSV 第 {reader.line_num} 行含有无效的位姿数值') from exc
        sources.append({k: record[k] for k in metadata_fields if k in record})
    if len({s.get('场景坐标系', '') for s in sources}) > 1:
        raise ValueError('同一次导入的接头位姿必须使用同一场景坐标系')
    return rows, sources


def parse_poses(value, *, units='m', order='wxyz', outward='+Z', diameter_mm=8., group='G1',
                position_reference='device_thread_mouth', socket_contact_mm=None, min_straight_mm=25.):
    """Accept PoseList: Size:n [...] or JSON; retain the supplied frame and roll."""
    from planner import number
    from network_planner import identifier
    if units not in ('m','mm') or order not in ('wxyz','xyzw') or outward not in ('+X','-X','+Y','-Y','+Z','-Z'):
        raise ValueError('请明确位姿单位、四元数顺序和朝外轴')
    if position_reference not in ('device_thread_mouth','installed_fitting_center'):
        raise ValueError('未知气口位置基准')
    straight=number(min_straight_mm,'气口端部净直段',0,1000)
    installed=position_reference=='installed_fitting_center'
    if installed and outward!='+Z':
        raise ValueError('已装接头使用局部 +Z 作为管路朝外方向')
    sources=None
    declared=None
    if isinstance(value,str):
        if len(value)>100000: raise ValueError('位姿文本过长')
        text=value.strip().lstrip('\ufeff')
        if text.startswith('PoseList'):
            found=re.fullmatch(r'PoseList\s*:\s*(?:Size\s*:\s*(\d+)\s*)?(\[.*\])\s*',text,re.S)
            if not found: raise ValueError('PoseList格式需为 PoseList: Size:n [ [x,y,z,q...], ... ]')
            declared=int(found[1]) if found[1] else None;text=found[2]
        if text.startswith(('[','{')):
            try: value=json.loads(text,parse_constant=lambda v: (_ for _ in ()).throw(ValueError('位姿不能含NaN或Infinity')))
            except json.JSONDecodeError as ex: raise ValueError('位姿需为有效的JSON数组或PoseList文本') from ex
        elif installed:
            try: value,sources=registration_csv(text)
            except csv.Error as ex: raise ValueError('识别 CSV 格式无效') from ex
            units,order='mm','wxyz'
        else:
            raise ValueError('螺纹孔口位姿使用 JSON 或 PoseList；识别 CSV 请选择已装接头中心')
    if isinstance(value,dict):
        declared=value.get('Size',value.get('size',declared));value=value.get('PoseList',value.get('poses'))
    if not isinstance(value,list) or not 2<=len(value)<=64: raise ValueError('请输入2至64个气口位姿')
    if declared is not None and (isinstance(declared,bool) or declared!=len(value)): raise ValueError('Size与位姿数量不一致')
    group=identifier(group,'气路组');diameter=number(diameter_mm,'管径',.1,1000)
    axis_local=np.eye(3)['XYZ'.index(outward[1])] * (1 if outward[0]=='+' else -1)
    ports=[];scale=1000 if units=='m' else 1
    for i,row in enumerate(value):
        if not isinstance(row,list) or len(row)!=7: raise ValueError(f'第{i+1}个位姿必须恰好包含7个数值')
        row=[number(x,f'第{i+1}个位姿') for x in row]
        pos=np.array(row[:3])*scale
        # 与 planner.vector 的既有 ±10000 mm 坐标范围一致。原点平移和小数毫米都合法，这里不另设阈值。
        if float(np.max(np.abs(pos)))>10000:
            raise ValueError('气口位置超出±10000 mm。这是现有坐标范围，请修改数值或单位，程序不会自动换算。')
        q=np.array(row[3:]);norm=float(np.linalg.norm(q))
        if norm<1e-8 or abs(norm-1)>.05: raise ValueError(f'第{i+1}个四元数模长{norm:g}，请核对四元数格式')
        q/=norm
        xyzw=np.r_[q[1:],q[:1]] if order=='wxyz' else q
        rotation=Rotation.from_quat(xyzw);axis=rotation.apply(axis_local)
        wxyz=np.r_[xyzw[3],xyzw[:3]].tolist()
        ports.append(dict(id=f'P{i+1}',label=f'现场气口 {i+1}',group=group,position=pos.tolist(),axis=axis.tolist(),
            diameter_mm=diameter,connection_spec=f'tube-{diameter:g}',insertion_mm=0.,min_straight_mm=straight,
            owner='point-cloud',adapter='direct',pose_quaternion_wxyz=wxyz,
            pose_source=dict(values=row,position_units=units,quaternion_order=order,outward_axis=outward,
                             quaternion_norm=norm,position_reference=position_reference)))
        if installed:
            port=ports[-1]
            port['scan_contact_mode']='installed_outlet'
            port['socket_contact_mm']=number(2.5*diameter if socket_contact_mm is None else socket_contact_mm,'接头轴向接触长度',0,1000)
            if sources is not None:
                port['pose_source']['registration']=sources[i]
                port['label']=(sources[i].get('工件名称') or port['label'])[:80]
    if any(np.linalg.norm(np.array(a['position'])-b['position'])<1e-6 for i,a in enumerate(ports) for b in ports[i+1:]):
        raise ValueError('气口位置不能重合')
    return ports


def export_assets(z,ref):
    resolve(ref)
    for name in ('metadata.json','collision.json','display.json','source.ply'):
        data=asset_bytes(ref['asset_id'],name)
        if name=='source.ply' and hashlib.sha256(data).hexdigest()!=ref['source_sha256']:
            raise ValueError('原始PLY哈希不一致，停止导出')
        z.writestr('point_cloud/'+name,data)

