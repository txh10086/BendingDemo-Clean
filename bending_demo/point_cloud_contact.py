"""Pair-specific association of a scanned, already-installed port connector.

The original occupied grid is never changed. Only its named mounted fitting,
and that fitting's straight socket lead, can share the declared local cells.
All other fittings, pipe segments and obstacles still see the complete cloud.
"""
import math
from collections import OrderedDict
import numpy as np


def is_installed_outlet(port):
    return port.get('scan_contact_mode') == 'installed_outlet'


def normalize_port(source, port, base, version):
    from planner import InputError
    from fitting_catalog import is_manufacturer, spec_for, model
    if is_installed_outlet(source):
        from planner import number
        if not base.get('point_cloud') or port['owner'] != 'point-cloud':
            raise InputError('已装接头中心需要所属点云')
        if base['point_cloud']['metadata']['mode'] != 'surface_voxels':
            raise InputError('已装接头中心请采用观测表面体素')
        if port['insertion_mm'] != 0 or port.get('adapter', 'direct') != 'direct':
            raise InputError('已装接头以中心直接出管，插入偏移为零')
        if 'pose_quaternion_wxyz' in port:
            from scipy.spatial.transform import Rotation
            w,x,y,z=port['pose_quaternion_wxyz']
            if not np.allclose(Rotation.from_quat([x,y,z,w]).apply([0,0,1]),port['axis'],atol=1e-6,rtol=0):
                raise InputError('出管方向必须与接头位姿的局部 +Z 一致')
        reach=number(source.get('socket_contact_mm',2.5*port['diameter_mm']), '接头轴向接触长度',0,1000)
        meta=base['point_cloud']['metadata']
        # Account for whole padded cells. Contact is separately limited to the
        # actual axial segment [0, reach] and never applies to a passing tube.
        extent=math.sqrt(3)*(meta['voxel_mm']/2+meta['padding_mm'])
        radius=port['diameter_mm']/2+base['clearance_mm']+.01
        margin=radius+2*extent
        port.update(scan_contact_mode='installed_outlet',socket_contact_mm=reach,adapter='direct',
                    scan_contact_region=dict(center=list(port['position']),axis=list(port['axis']),
                        radius_mm=margin,axial_min_mm=-margin,axial_max_mm=reach+margin,
                        device_port=port['id'],basis='declared_axial_socket_contact'))
        return
    mode = source.get('scan_contact_mode', 'thread_only')
    if mode not in ('thread_only', 'existing_fitting'):
        raise InputError('点云安装接触模式无效')
    if 'scan_contact_mode' not in source:
        return  # Historical tasks retain their original mating rule.
    if not base.get('point_cloud') or port['owner'] != 'point-cloud' or not is_manufacturer(version):
        raise InputError('已有接头点云重合设置仅用于点云所属的厂家设备气口')
    port['scan_contact_mode'] = mode
    if mode == 'thread_only':
        return
    # Fixed to the existing straight connector footprint, independently of a
    # subsequently proposed elbow direction. Never grow a mask to fit a route.
    spec = spec_for('union', port['diameter_mm'], port['port_thread'], version=version)
    item = model(spec['part_number'], version)
    vertices = np.asarray(item['geometry']['vertices'])
    tip = np.asarray(item['ports'][0]['position'])
    axial = tip[0] - vertices[:, 0] - port['thread_engagement_mm']
    radius = np.linalg.norm(vertices[:, 1:] - tip[1:], axis=1).max()
    meta = base['point_cloud']['metadata']
    cell_allowance = math.sqrt(3) * (meta['voxel_mm'] / 2 + meta['padding_mm'])
    # One cell extent reaches a cube touching the connector/clearance envelope;
    # the second bounds that cube's far side. assigned() still requires the
    # whole padded cube inside this published finite region.
    margin = base['clearance_mm'] + 2 * cell_allowance
    port['scan_contact_region'] = dict(
        schema='scanned-port-contact/1.0', device_port=port['id'], owner='point-cloud',
        center=list(port['position']), axis=list(port['axis']), radius_mm=float(radius + margin),
        axial_min_mm=float(axial.min() - margin), axial_max_mm=float(axial.max() + margin),
        reference_part_number=spec['part_number'], clearance_mm=base['clearance_mm'],
        cell_allowance_mm=cell_allowance,
        basis='user_declared_existing_connector; manufacturer_straight_envelope_plus_clearance_and_voxel_extent')


def region_for(fitting, p):
    port_id = fitting.get('mount', {}).get('device_port')
    return next((x.get('scan_contact_region') for x in p['ports'] if x['id'] == port_id), None)


def _immutable_array(values):
    # Immutable bytes also prevent callers from re-enabling NumPy write access.
    return np.frombuffer(values.tobytes(), dtype=values.dtype).reshape(values.shape)


class _GridQueries:
    """Bounded accelerators; no reference back to the owning geometry."""
    def __init__(self, geometry):
        cells, centers = _grid_arrays(geometry)
        self.arrays = _immutable_array(cells), _immutable_array(centers)
        self.masks = OrderedDict()
        self.views = OrderedDict()


def _grid_queries(geometry):
    from solid_geometry import FrozenGeometry
    if not isinstance(geometry, FrozenGeometry):
        return None  # Mutable legacy callers must recompute after every change.
    with geometry._query_lock:
        if geometry._point_cloud_queries is None:
            geometry._point_cloud_queries = _GridQueries(geometry)
        return geometry._point_cloud_queries


def _remember(cache, key, value):
    cache[key] = value
    cache.move_to_end(key)
    if len(cache) > 8:
        cache.popitem(last=False)
    return value


def _region_key(region):
    # Only numerical fields used by assigned(); mutable dictionaries are keyed
    # by their current contents, never identity, label or declared port owner.
    return (tuple(region['center']), tuple(region['axis']), region['radius_mm'],
            region['axial_min_mm'], region['axial_max_mm'])


def _grid_arrays(geometry):
    cells = np.asarray(geometry['cells'], dtype=np.int32)
    size = geometry['size']
    centers = np.asarray(geometry['origin']) + (cells + .5) * size
    return cells, centers


def grid_arrays(geometry):
    queries = _grid_queries(geometry)
    return queries.arrays if queries is not None else _grid_arrays(geometry)


def assigned(geometry, centers, region):
    """Require the ENTIRE padded cube to fit in the declared contact cylinder."""
    queries = _grid_queries(geometry)
    if queries is not None and centers is queries.arrays[1]:
        key = _region_key(region)
        with geometry._query_lock:
            if key in queries.masks:
                queries.masks.move_to_end(key)
                return queries.masks[key]
            return _remember(queries.masks, key, _immutable_array(_assigned(geometry, centers, region)))
    return _assigned(geometry, centers, region)


def _assigned(geometry, centers, region):
    half = geometry['size'] / 2 + geometry.get('error_mm', 0.)
    # A circumsphere bounds every padded corner for arbitrary port directions.
    extent = math.sqrt(3) * half
    delta = centers - region['center']
    axis = np.asarray(region['axis'])
    axial = delta @ axis
    radial = np.linalg.norm(delta - axial[:, None] * axis, axis=1)
    return ((radial + extent <= region['radius_mm'] + 1e-8)
            & (axial - extent >= region['axial_min_mm'] - 1e-8)
            & (axial + extent <= region['axial_max_mm'] + 1e-8))


def fitting_check(fitting, obstacle, p):
    """None means the original mating rule applies. This is not a global mask."""
    region = region_for(fitting, p)
    if not region or obstacle.get('id') != 'point-cloud/body':
        return None
    geometry = obstacle.get('geometry', {})
    if geometry.get('type') != 'voxel_grid':
        return dict(valid=False, reason='requires_surface_voxels', region=region,
                    associated_voxels=0, outside_gap_mm=None)
    from solid_geometry import freeze, pair_distance
    gap = p['clearance_mm'] + fitting['spec'].get('maintenance_mm', 0.)
    body = fitting['obstacles'][0]
    cells, centers = grid_arrays(geometry)
    contact = assigned(geometry, centers, region)
    extent = geometry['size'] / 2 + geometry.get('error_mm', 0.) + gap + body['geometry'].get('error_mm', 0.)
    near = np.all((centers >= np.asarray(body['min']) - extent)
                  & (centers <= np.asarray(body['max']) + extent), axis=1)
    remaining = cells[near & ~contact]
    # Far cells have a separation > gap by the broad phase. None is a proved
    # bound (> required gap), not an invented numerical minimum clearance.
    distance = None
    if len(remaining):
        other = freeze({**geometry, 'cells': remaining.tolist()})
        distance = pair_distance(body, {'geometry': other})
    valid = distance is None or distance > gap + 1e-8
    return dict(valid=valid,
                reason='associated_existing_fitting', region=region,
                associated_voxels=int(contact.sum()), outside_gap_mm=None if valid else distance,
                outside_gap_lower_bound_mm=gap if valid else distance,
                checked_nearby_voxels=len(remaining))


def socket_contacts(endpoints, p, fittings, arms):
    result = []
    for i, endpoint in enumerate(endpoints):
        if is_installed_outlet(endpoint):
            result.append(dict(owner='point-cloud', seat=endpoint['seat'], axis=endpoint['axis'],
                               contact_length=endpoint['socket_contact_mm'],socket=endpoint['id'],
                               scan_contact_region=endpoint['scan_contact_region']))
            continue
        fitting = next((f for f in fittings if f['id'] == endpoint['owner']), None)
        if not fitting:
            continue
        region = region_for(fitting, p)
        if region and endpoint.get('interface_kind') == 'tube_socket':
            result.append(dict(owner='point-cloud', seat=endpoint['seat'], axis=endpoint['axis'],
                               contact_length=arms[i]+p['diameter_mm']/2+p['clearance_mm']+1,
                               scan_contact_region=region, socket=endpoint['id']))
    return result


def outlet_lead_check(port, task, contacts):
    """Check the necessary axial straight with the same padded scan as fillet()."""
    from planner import add, mul, expanded, segment_hits_box
    from collision import contact_allows
    lead = max(task['min_straight_mm'], port['min_straight_mm'])
    if lead==0:
        return dict(device_port=port['id'],label=port['label'],straight_mm=0,
                    socket_contact_mm=port['socket_contact_mm'],valid=True,blocker=None)
    start = port['seat']
    end = add(start, mul(port['axis'], lead))
    cloud = next(o for o in task['obstacles'] if o['id'] == 'point-cloud/body')
    box = {**expanded(cloud, task['diameter_mm']/2 + task['clearance_mm'] + .01), 'id':cloud['id']}
    blocked = segment_hits_box(start, end, box) and not contact_allows(start, end, box, contacts)
    exact='pipe_clearance_mm' in task or task['min_straight_mm']==0
    if blocked and exact:
        own=[contact for contact in contacts if contact.get('socket')==port['id']]
        distance=segment_outside_distance(start,end,cloud,own)
        blocked=distance is not None and distance+1e-8<task['diameter_mm']/2+task['clearance_mm']
    blocker = cloud['id'] if blocked else None
    if not blocked:
        far=next((o for o in task['obstacles'] if o['id']=='point-cloud/surroundings'),None)
        if far and segment_hits_box(start,end,expanded(far,task['diameter_mm']/2+task['clearance_mm']+.01)):
            from collision import segment_box_distance
            if not exact or segment_box_distance(start,end,far)+1e-8<task['diameter_mm']/2+task['clearance_mm']:
                blocker=far['id']
    return dict(device_port=port['id'], label=port['label'], straight_mm=lead,
                socket_contact_mm=port['socket_contact_mm'], valid=blocker is None,blocker=blocker)


def outside_geometry(geometry, regions):
    """A temporary query view, never a persisted replacement for the cloud."""
    regions = tuple(regions)
    queries = _grid_queries(geometry)
    if queries is not None:
        # Region order and repeated declarations do not change their union.
        key = tuple(sorted(set(_region_key(region) for region in regions)))
        if not key:
            return geometry
        with geometry._query_lock:
            if key in queries.views:
                queries.views.move_to_end(key)
                return queries.views[key]
            view = _outside_geometry(geometry, regions)
            # An unchanged view is the owner: never retain a self-reference.
            if view is geometry:
                return view
            return _remember(queries.views, key, view)
    return _outside_geometry(geometry, regions)


def _outside_geometry(geometry, regions):
    from solid_geometry import freeze
    cells, centers = grid_arrays(geometry)
    keep = np.ones(len(cells), dtype=bool)
    for region in regions:
        keep &= ~assigned(geometry, centers, region)
    if keep.all():
        return freeze(geometry)
    return freeze({**geometry, 'cells': cells[keep].tolist()}) if keep.any() else None


def fitting_outside_gap(fitting, obstacle, p):
    from solid_geometry import pair_distance
    geometry = outside_geometry(obstacle['geometry'], [region_for(fitting,p)])
    return pair_distance(fitting['obstacles'][0], {'geometry':geometry}) if geometry is not None else None


def terminal_scan_contacts(points, contacts, bends=()):
    """A filleted tube has one chord per straight and multiple chords per arc.

    Only the two terminal straights can share the cells of their own socket.
    A straight tube has one chord shared by its two endpoints.
    """
    from math import dist
    result = {}
    for index, seat in ((0, points[0]), (len(points) - 2, points[-1])):
        if bends and ((index==0 and dist(seat,bends[0]['start'])<=1e-8)
                      or (index==len(points)-2 and dist(seat,bends[-1]['end'])<=1e-8)):
            continue
        for contact in contacts:
            if contact.get('scan_contact_region') and dist(seat, contact['seat']) <= 1e-6:
                result.setdefault(index, []).append(contact)
    return result


def segment_outside_distance(a, b, obstacle, contacts):
    """Physical centerline distance, including the cloud after each socket lead.

    Split a long straight at socket-contact boundaries so its far end cannot
    borrow an endpoint exemption when reporting clearance.
    """
    from solid_geometry import segment_distance
    a,b = np.asarray(a,dtype=float),np.asarray(b,dtype=float)
    delta=b-a;cuts={0.,1.};intervals=[]
    for contact in contacts:
        region=contact.get('scan_contact_region')
        if not region:continue
        axis=np.asarray(contact['axis']);v=np.asarray([a,b])-contact['seat'];axial=v@axis
        if np.any(np.linalg.norm(v-axial[:,None]*axis,axis=1)>.02):continue
        rate=axial[1]-axial[0]
        if abs(rate)<1e-12:
            if -.02<=axial[0]<=contact['contact_length']+.02:intervals.append((0.,1.,region))
            continue
        first,last=sorted((-axial[0]/rate,(contact['contact_length']-axial[0])/rate))
        lo,hi=max(0.,first),min(1.,last)
        if hi>lo:cuts.update((lo,hi));intervals.append((lo,hi,region))
    values=[];cuts=sorted(cuts)
    for lo,hi in zip(cuts,cuts[1:]):
        midpoint=(lo+hi)/2
        regions=[r for low,high,r in intervals if low<=midpoint<=high]
        geometry=outside_geometry(obstacle['geometry'],regions) if regions else obstacle['geometry']
        if geometry is not None:values.append(segment_distance(a+lo*delta,a+hi*delta,geometry))
    return min(values) if values else None


def segment_contact_allows(a, b, obstacle, contacts):
    """Every colliding cube must be assigned AND met only on its socket lead."""
    from collision import segment_box_distance
    geometry = obstacle.get('geometry', {})
    if geometry.get('type') != 'voxel_grid' or obstacle.get('id') != 'point-cloud/body':
        return False
    selected = [x for x in contacts if x.get('scan_contact_region')]
    if not selected:
        return False
    cells, centers = grid_arrays(geometry)
    half = geometry['size']/2 + geometry.get('error_mm', 0.)
    pad = obstacle.get('_padding_mm', 0.)
    a, b = np.asarray(a), np.asarray(b)
    near = np.all((centers+half+pad >= np.minimum(a,b)) & (centers-half-pad <= np.maximum(a,b)), axis=1)
    masks = [assigned(geometry, centers, x['scan_contact_region'])[near] for x in selected]
    centers = centers[near]
    for i, center in enumerate(centers):
        box = dict(min=(center-half).tolist(), max=(center+half).tolist())
        if segment_box_distance(a,b,box) > pad + 1e-8:
            continue
        low, high = 0., 1.
        delta = b-a
        for k in range(3):
            if abs(delta[k]) > 1e-12:
                ts = ((center[k]-half-pad-a[k])/delta[k], (center[k]+half+pad-a[k])/delta[k])
                low, high = max(low,min(ts)), min(high,max(ts))
        allowed = False
        for j, contact in enumerate(selected):
            if not masks[j][i]:
                continue
            axis = np.asarray(contact['axis'])
            v = np.asarray([a+low*delta, a+high*delta])-contact['seat']
            axial = v @ axis
            if (np.all(axial >= -.02) and np.all(axial <= contact['contact_length']+.02)
                    and np.all(np.linalg.norm(v-axial[:,None]*axis,axis=1) <= .02)):
                allowed = True
                break
        if not allowed:
            return False
    return True
