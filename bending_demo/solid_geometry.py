"""FCL-backed solid geometry shared by planning, fitting placement and validation.

Coordinates are world-frame millimetres. AABBs remain broad-phase bounds, never
replace a valid attached shape. Closed meshes use FCL's OBBRSS BVH plus solid
containment checks. Invalid/open meshes keep their complete declared AABB.
"""
from __future__ import annotations
import ctypes
import json
import math
import threading
from functools import lru_cache
from collections import Counter
from pathlib import Path

SCHEMA = 'collision-geometry/1.0'
BACKEND = 'FCL/0.7.0 + OBBRSS BVH'
DLL = Path(__file__).resolve().parent / 'native/bin/solid_collision.dll'
_library = None
_lock = threading.RLock()


class FrozenGeometry(dict):
    """JSON-compatible immutable value; the native object belongs to this value.

    No cross-job cache: changed coordinates produce a new value/BVH. A deepcopy
    can share it because all nested values are immutable. Native state is never
    included in JSON or in exported task hashes.
    """
    def __init__(self, values):
        dict.__init__(self, ((k, freeze(v)) for k, v in values.items()))
        self._handle = None
        # Query accelerators share this immutable owner's lifetime, never JSON.
        self._query_lock = threading.RLock()
        self._point_cloud_queries = None

    def _readonly(self, *args, **kwargs):
        raise TypeError('Collision geometry is immutable; create a new shape for changed coordinates')

    __setitem__ = __delitem__ = clear = pop = popitem = setdefault = update = __ior__ = _readonly

    def __deepcopy__(self, memo):
        return self


def freeze(value):
    if isinstance(value, FrozenGeometry):
        return value
    if isinstance(value, dict):
        return FrozenGeometry(value)
    if isinstance(value, (list, tuple)):
        return tuple(freeze(v) for v in value)
    return value


def translated_geometry(geometry, offset):
    """Translate every physical coordinate; a new value owns a fresh native BVH."""
    from planner import vector
    offset = vector(offset, '几何平移量')
    def point(p):
        return tuple(a+b for a,b in zip(p,offset))
    result = dict(geometry)
    kind = geometry['type']
    if kind == 'compound':
        result['children'] = tuple(translated_geometry(c,offset) for c in geometry['children'])
    elif kind in ('cylinder','capsule'):
        result.update(a=point(geometry['a']),b=point(geometry['b']))
    elif kind == 'sphere':
        result['center'] = point(geometry['center'])
    elif kind == 'box':
        result.update(min=point(geometry['min']),max=point(geometry['max']))
    elif kind == 'mesh':
        result['vertices'] = tuple(point(p) for p in geometry['vertices'])
    elif kind == 'voxel_grid':
        result['origin'] = point(geometry['origin'])
    else:
        raise ValueError('Unsupported geometry type: '+str(kind))
    return freeze(result)


def library():
    global _library
    with _lock:
        if _library is None:
            try:
                lib = ctypes.CDLL(str(DLL))
                lib.solid_geometry_abi.restype = ctypes.c_int
                if lib.solid_geometry_abi() != 1:
                    raise OSError('collision ABI mismatch')
                lib.solid_geometry_error.restype = ctypes.c_char_p
                lib.solid_geometry_create.argtypes = [ctypes.c_char_p]
                lib.solid_geometry_create.restype = ctypes.c_void_p
                lib.solid_geometry_destroy.argtypes = [ctypes.c_void_p]
                lib.solid_geometry_destroy.restype = None
                lib.solid_segment_distance.argtypes = [ctypes.c_void_p] + [ctypes.c_double] * 6
                lib.solid_segment_distance.restype = ctypes.c_double
                lib.solid_pair_distance.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
                lib.solid_pair_distance.restype = ctypes.c_double
                lib.solid_points_distance.argtypes = [ctypes.c_void_p, ctypes.c_int,
                    ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
                lib.solid_points_distance.restype = ctypes.c_int
            except OSError as error:
                from planner import InputError
                raise InputError('精细碰撞库不可用，请重新构建 native/solid_collision：' + str(error)) from error
            _library = lib
    return _library


class NativeSolid:
    def __init__(self, geometry):
        self.lib = library()
        self.pointer = self.lib.solid_geometry_create(json.dumps(geometry, allow_nan=False, separators=(',', ':')).encode())
        if not self.pointer:
            raise ValueError('FCL geometry: ' + self.lib.solid_geometry_error().decode('utf-8', 'replace'))

    def __del__(self):
        if getattr(self, 'pointer', None):
            self.lib.solid_geometry_destroy(self.pointer)
            self.pointer = None

    def checked(self, value):
        if not math.isfinite(value):
            raise RuntimeError('FCL distance: ' + self.lib.solid_geometry_error().decode('utf-8', 'replace'))
        return value


def native(geometry):
    if not isinstance(geometry, FrozenGeometry):
        # Public entry points normally freeze at import, not in a hot query.
        geometry = freeze(geometry)
    if geometry._handle is None:
        with _lock:
            if geometry._handle is None:
                from planning_control import count
                geometry._handle = NativeSolid(geometry)
                count('solid_geometry_builds')
    return geometry._handle


def segment_distance(a, b, geometry):
    handle = native(geometry)
    return handle.checked(handle.lib.solid_segment_distance(handle.pointer, *a, *b))


def points_distance(points, geometry):
    import numpy as np
    points = np.ascontiguousarray(points, dtype=np.float64).reshape(-1, 3)
    output = np.empty(len(points), dtype=np.float64)
    handle = native(geometry)
    if handle.lib.solid_points_distance(handle.pointer, len(points),
            points.ctypes.data_as(ctypes.POINTER(ctypes.c_double)), output.ctypes.data_as(ctypes.POINTER(ctypes.c_double))):
        raise RuntimeError('FCL distance: ' + handle.lib.solid_geometry_error().decode('utf-8', 'replace'))
    if not np.isfinite(output).all():
        raise RuntimeError('FCL returned a non-finite point distance')
    return output


def as_geometry(obstacle):
    return obstacle.get('geometry') or _box_geometry(tuple(obstacle['min']), tuple(obstacle['max']))


@lru_cache(maxsize=256)
def _box_geometry(lo, hi):
    # Only tiny primitive values: the exact min/max tuple is the invalidation
    # key. BVH meshes are never held in this bounded box cache.
    return freeze(dict(type='box', min=lo, max=hi))


def pair_distance(a, b):
    left, right = native(as_geometry(a)), native(as_geometry(b))
    return max(0.,left.checked(left.lib.solid_pair_distance(left.pointer, right.pointer))-
               a.get('_padding_mm',0)-b.get('_padding_mm',0))


class MeshTopologyError(ValueError):
    pass


def validate_geometry(raw, depth=0, topology=True):
    """Normalize explicit user geometry; never trust a claimed 'watertight' flag."""
    from planner import InputError, number, vector
    if not isinstance(raw, dict) or depth > 3:
        raise InputError('碰撞几何需为对象，组合层数不能超过4层')
    kind = raw.get('type')
    geometry = dict(type=kind)
    if kind == 'compound':
        children = raw.get('children')
        if not isinstance(children, (list, tuple)) or not 1 <= len(children) <= 4096:
            raise InputError('组合几何需含1至4096个实体')
        geometry['children'] = tuple(validate_geometry(child, depth+1, topology) for child in children)
    elif kind in ('cylinder', 'capsule'):
        a, b = vector(raw.get('a'), '实体轴端点'), vector(raw.get('b'), '实体轴端点')
        if kind == 'cylinder' and math.dist(a, b) < 1e-8:
            raise InputError('圆柱轴线长度必须大于零')
        geometry.update(a=a, b=b, radius=number(raw.get('radius'), '实体半径', .0001, 10000))
    elif kind == 'sphere':
        geometry.update(center=vector(raw.get('center'), '球心'), radius=number(raw.get('radius'), '球半径', .0001, 10000))
    elif kind == 'box':
        lo, hi = vector(raw.get('min'), '实体下界'), vector(raw.get('max'), '实体上界')
        if any(a >= b for a, b in zip(lo, hi)):
            raise InputError('实体包络min必须小于max')
        geometry.update(min=lo, max=hi)
    elif kind == 'voxel_grid':
        if depth:
            raise InputError('点云体素须为独立碰撞几何，不能嵌入组合体')
        origin = vector(raw.get('origin'), '体素原点')
        size = number(raw.get('size'), '体素边长', .1, 100)
        cells = raw.get('cells')
        if not isinstance(cells, (list, tuple)) or not 1 <= len(cells) <= 200000:
            raise InputError('点云占用体素需为1至200000个；请增大体素边长')
        checked = []
        for cell in cells:
            if not isinstance(cell, (list, tuple)) or len(cell) != 3 or any(
                    isinstance(x, bool) or not isinstance(x, int) or abs(x) > 200000 for x in cell):
                raise InputError('体素索引需为三个有限范围整数')
            checked.append(tuple(cell))
        geometry.update(origin=origin, size=size, cells=tuple(sorted(set(checked))))
        if any(abs(origin[k] + x[k]*size) > 10000 for x in geometry['cells'] for k in range(3)):
            raise InputError('体素坐标超出±10000 mm范围，请核对单位')
    elif kind == 'mesh':
        vertices, triangles = raw.get('vertices'), raw.get('triangles')
        if not isinstance(vertices, (list, tuple)) or not 4 <= len(vertices) <= 100000:
            raise InputError('网格需含4至100000个顶点')
        if not isinstance(triangles, (list, tuple)) or not 4 <= len(triangles) <= 200000:
            raise InputError('网格需含4至200000个三角形')
        # Exact-position welding supports exported meshes with per-face vertices;
        # no tolerance-based repair may close an unobserved physical opening.
        welded, indices, unique = [], [], {}
        for v in vertices:
            point = vector(v, '网格顶点')
            if point not in unique:
                unique[point] = len(welded)
                welded.append(point)
            indices.append(unique[point])
        faces, edges, seen = [], Counter(), set()
        from planner import cross, sub, norm, dot
        volume = 0.
        for tri in triangles:
            if not isinstance(tri, (list, tuple)) or len(tri) != 3 or any(
                    isinstance(i, bool) or not isinstance(i, int) or i < 0 or i >= len(indices) for i in tri):
                raise InputError('三角形索引错误')
            face = tuple(indices[i] for i in tri)
            key = tuple(sorted(face))
            a, b, c = (welded[i] for i in face)
            if topology and (key in seen or len(set(face)) != 3 or norm(cross(sub(b, a), sub(c, a))) <= 1e-10):
                raise MeshTopologyError('网格有重复或退化三角形，继续使用完整包围盒')
            seen.add(key)
            faces.append(face)
            volume += dot(a, cross(b, c)) / 6
            for i, j in zip(face, face[1:] + face[:1]):
                edges[(i, j)] += 1
        if topology and any(count != 1 or edges.get((b, a), 0) != 1 for (a, b), count in edges.items()):
            raise MeshTopologyError('网格未闭合、非流形或面方向不一致，继续使用完整包围盒')
        if topology and abs(volume) <= 1e-9:
            raise MeshTopologyError('网格未形成有效体积，继续使用完整包围盒')
        geometry.update(vertices=tuple(welded), triangles=tuple(faces))
    else:
        raise InputError('未知碰撞几何类型；支持box、cylinder、capsule、sphere、mesh、compound和voxel_grid')
    error = number(raw.get('error_mm', 0), '几何离散或测量误差', 0, 1000)
    if error:
        geometry['error_mm'] = error
    return freeze(geometry)


def geometry_bounds(geometry):
    kind = geometry['type']
    if kind == 'compound':
        bounds = [geometry_bounds(c) for c in geometry['children']]
        lo = [min(b[0][k] for b in bounds) for k in range(3)]
        hi = [max(b[1][k] for b in bounds) for k in range(3)]
    elif kind in ('cylinder', 'capsule'):
        a, b, r = geometry['a'], geometry['b'], geometry['radius']
        length = math.dist(a, b)
        extent = [r * math.sqrt(max(0., 1-((b[k]-a[k])/length)**2)) for k in range(3)] if kind == 'cylinder' else [r]*3
        lo, hi = [min(a[k], b[k])-extent[k] for k in range(3)], [max(a[k], b[k])+extent[k] for k in range(3)]
    elif kind == 'sphere':
        lo, hi = [x-geometry['radius'] for x in geometry['center']], [x+geometry['radius'] for x in geometry['center']]
    elif kind == 'box':
        lo, hi = list(geometry['min']), list(geometry['max'])
    elif kind == 'voxel_grid':
        lo = [geometry['origin'][k]+min(c[k] for c in geometry['cells'])*geometry['size'] for k in range(3)]
        hi = [geometry['origin'][k]+(max(c[k] for c in geometry['cells'])+1)*geometry['size'] for k in range(3)]
    else:
        lo = [min(v[k] for v in geometry['vertices']) for k in range(3)]
        hi = [max(v[k] for v in geometry['vertices']) for k in range(3)]
    error = geometry.get('error_mm', 0)
    return [v-error for v in lo], [v+error for v in hi]


def attach(obstacle, geometry):
    lo, hi = geometry_bounds(geometry)
    # Enclose the actual shape, including its declared error, even if a legacy
    # AABB rounded its coordinates to five decimal places.
    return {**obstacle, 'min': tuple(min(a, b) for a, b in zip(lo, obstacle['min'])),
            'max': tuple(max(a, b) for a, b in zip(hi, obstacle['max'])), 'geometry': geometry}


def explicit_obstacle(obstacle, raw):
    if 'geometry' not in raw:
        return {**obstacle,**({'geometry_fallback':str(raw['geometry_fallback'])[:240]} if raw.get('geometry_fallback') else {})}
    try:
        geometry = validate_geometry(raw['geometry'])
    except MeshTopologyError as error:
        # A bad mesh cannot make its declared solid disappear.
        lo,hi=geometry_bounds(validate_geometry(raw['geometry'],topology=False))
        if any(lo[k]<obstacle['min'][k]-1e-5 or hi[k]>obstacle['max'][k]+1e-5 for k in range(3)):
            from planner import InputError
            raise InputError('回退包围盒也必须包含完整网格及其error_mm')
        return {**obstacle, 'geometry_fallback': str(error)}
    lo, hi = geometry_bounds(geometry)
    if any(lo[k] < obstacle['min'][k]-1e-5 or hi[k] > obstacle['max'][k]+1e-5 for k in range(3)):
        from planner import InputError
        raise InputError('障碍包围盒必须包含完整实体及其error_mm')
    def has_mesh(g):
        return g['type']=='mesh' or g['type']=='compound' and any(has_mesh(c) for c in g['children'])
    if has_mesh(geometry):
        try:native(geometry)
        except ValueError as error:
            if 'self-intersecting mesh' in str(error):
                return {**obstacle,'geometry_fallback':'网格包含相交的非相邻三角形，继续使用完整包围盒'}
            raise
    return attach(obstacle, geometry)


def part_geometry(part):
    if part['shape'] == 'cylinder':
        return freeze(dict(type='cylinder', a=part['a'], b=part['b'], radius=part['radius']))
    return None


def scene_obstacles(boxes, model):
    """Use the scene's authored geometry, never an imported replacement shape."""
    parts = model['parts']
    by_id = {p['id']: p for p in parts}
    output = []
    for obstacle in boxes:
        owner = obstacle['id'].split(' · ', 1)[0].split('/', 1)[0]
        part = by_id.get(owner)
        geometry = part_geometry(part) if part else None
        if geometry:
            children = [geometry]
            # Fine details formerly covered by this cylinder's box (notably
            # tie rods outside a circular barrel) must remain collision solids.
            for detail in parts:
                if detail.get('category') != 'detail' or detail.get('collision'):
                    continue
                child = part_geometry(detail)
                if child:
                    lo, hi = geometry_bounds(child)
                    if all(lo[k] >= obstacle['min'][k]-1e-5 and hi[k] <= obstacle['max'][k]+1e-5 for k in range(3)):
                        children.append(child)
            if len(children) > 1:
                geometry = freeze(dict(type='compound', children=children))
        elif owner.startswith(('flange-fasteners', 'cap-fasteners', 'long-fasteners')):
            family, sign = owner.rsplit('fasteners', 1)
            prefix = {'flange-': 'flangebolt', 'cap-': 'capbolt', 'long-': 'longbolt'}[family] + sign
            children = [part_geometry(p) for p in parts if p['id'].startswith(prefix)]
            if len(children) == 8 and all(children):
                geometry = freeze(dict(type='compound', children=children))
        elif owner == 'coil-top-envelope':
            geometry = part_geometry(by_id['coil-cap'])
        elif owner.startswith('installed-tube-'):
            tube = by_id.get('installed-tube')
            if tube:
                points = tube['points']
                spans = [(0,1),(1,4),(4,7),(7,10),(10,11),(11,14),(14,17),(17,len(points)-1)]
                a, b = spans[int(owner.rsplit('-', 1)[1])]
                geometry = freeze(dict(type='compound', children=[dict(type='capsule', a=x, b=y,
                    radius=tube['radius']+.1) for x, y in zip(points[a:b], points[a+1:b+1])]))
        if geometry:
            output.append(attach(obstacle, geometry))
        elif part and part['shape'] == 'mesh':
            output.append({**obstacle, 'geometry_fallback': '厂家参考CAD为未闭合曲面；保留完整包围盒'})
        else:
            output.append(obstacle)
    return output


def summary(obstacles):
    types = Counter(o.get('geometry', {}).get('type', 'box') for o in obstacles)
    return dict(schema=SCHEMA, backend=BACKEND, units='mm', types=dict(types),
        shaped_obstacles=sum('geometry' in o for o in obstacles),
        fallbacks=[dict(id=o['id'], reason=o['geometry_fallback']) for o in obstacles if o.get('geometry_fallback')],
        mesh_semantics='closed solid; boundary BVH + interior winding', machine_ready=False)


def display_model(model):
    """Preserve the legacy authored-scene hash; identify collision data separately."""
    from fittings import digest
    obstacles=scene_obstacles(model['obstacles'],model)
    return {**model,'obstacles':obstacles,'collision_geometry':summary(obstacles),
            'source':{**model['source'],'collision':'圆柱、管段及合格网格按实体查询；盒体和未闭合CAD保留完整包络'},
            'collision_geometry_sha256':digest(obstacles)}


def render_parts(obstacle):
    out=[]
    def visit(g,id_):
        kind=g['type']
        if kind=='compound':
            for i,child in enumerate(g['children']):visit(child,id_+'/'+str(i))
            return
        part=dict(id=id_,label=obstacle['id'],color='#b59470',category='obstacle',collision=True)
        if kind=='box':
            part.update(shape='box',center=[(a+b)/2 for a,b in zip(g['min'],g['max'])],
                        size=[b-a for a,b in zip(g['min'],g['max'])])
        elif kind in ('cylinder','capsule'):
            part.update(shape=kind,a=g['a'],b=g['b'],radius=g['radius'])
        elif kind=='sphere':
            part.update(shape='sphere',center=g['center'],radius=g['radius'])
        elif kind=='voxel_grid':
            part.update(shape='voxel_grid',geometry=g,
                        center=[(a+b)/2 for a,b in zip(*geometry_bounds(g))])
        else:
            part.update(shape='mesh',positions=[x for v in g['vertices'] for x in v],
                        indices=[x for tri in g['triangles'] for x in tri],
                        center=[sum(v[k] for v in g['vertices'])/len(g['vertices']) for k in range(3)])
        out.append(part)
    visit(as_geometry(obstacle),obstacle['id'])
    return out
