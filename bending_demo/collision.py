"""Shared conservative collision geometry for single tubes and tube networks.

Capsule.radius includes the occupied tube radius and its curve-chord error.
Search adapters add the moving tube radius/clearance, plus their own margin.
"""
import math
import contextlib,contextvars
from collections import Counter
_blockers=contextvars.ContextVar('collision_blockers',default=None)
@contextlib.contextmanager
def track_blockers():
    hits=Counter();token=_blockers.set(hits)
    try:yield hits
    finally:_blockers.reset(token)

def blocked(id_):
    hits=_blockers.get()
    if hits is not None and id_:hits[id_]+=1
from planning_control import timed,count,charge_search_work
class CollisionList(list):
    def __init__(self,boxes=(),capsules=()):super().__init__(boxes);self.capsules=list(capsules)
def bounds(a,b,r=0):
    return ([min(a[k],b[k])-r for k in range(3)],[max(a[k],b[k])+r for k in range(3)])
def bbox_distance(lo,hi,other_lo,other_hi):
    return math.sqrt(sum(max(0,lo[k]-other_hi[k],other_lo[k]-hi[k])**2 for k in range(3)))
def capsule(a,b,r,id_='tube'):
    lo,hi=bounds(a,b,r);return {'a':list(a),'b':list(b),'radius':r,'id':id_,'min':lo,'max':hi}
def inflate_capsules(items,pad):
    return [capsule(c['a'],c['b'],c['radius']+pad,c.get('id','tube')) for c in items]
def environment(p,pad):
    from planner import expanded
    pipe_pad=pad
    if 'pipe_clearance_mm' in p:
        pipe_pad=pad-p['clearance_mm']+p['pipe_clearance_mm']
    return CollisionList([{**expanded(o,pad),'id':o.get('id','')} for o in p['obstacles']],inflate_capsules(p.get('capsules',[]),pipe_pad))

def prepared(p):
    """Private immutable environment owned by this solve/route, never exported.

    Call again when obstacles, occupancy, diameter or clearance change. Copies
    the expanded geometry so subsequent source-list mutations cannot alter it.
    """
    count('collision_environment_builds')
    return {**p,'_prepared_collision':environment(p,p['diameter_mm']/2+p['clearance_mm']+.01)}
@timed('segment_collision')
def clear_segment(a,b,env):
    from planner import segment_hits_box,segment_distance
    from planning_control import check
    check()
    charge_search_work();count('segment_collision_queries')
    for o in env:
        if segment_hits_box(a,b,o):
            blocked(o.get('id'));count('segment_collision_rejections');return False
    lo,hi=bounds(a,b)
    for c in getattr(env,'capsules',[]):
        # Broad phase needs only overlap, not millions of square roots/distances.
        cl,ch=c['min'],c['max']
        if (lo[0]>ch[0]+1e-8 or cl[0]>hi[0]+1e-8 or lo[1]>ch[1]+1e-8 or
            cl[1]>hi[1]+1e-8 or lo[2]>ch[2]+1e-8 or cl[2]>hi[2]+1e-8):continue
        if segment_distance(a,b,c['a'],c['b'])<=c['radius']+1e-8:
            blocked(c.get('id'))
            count('segment_collision_rejections');return False
    return True
def segment_box_distance(a,b,box):
    if box.get('geometry'):
        from solid_geometry import segment_distance as solid_distance
        return max(0.,solid_distance(a,b,box['geometry'])-box.get('_padding_mm',0))
    # Squared distance to an AABB is a piecewise quadratic in segment parameter t.
    d=[b[k]-a[k] for k in range(3)];cuts={0.,1.}
    for k in range(3):
        if abs(d[k])>1e-14:
            for v in (box['min'][k],box['max'][k]):
                t=(v-a[k])/d[k]
                if 0<t<1:cuts.add(t)
    cuts=sorted(cuts);best=float('inf')
    def f(t):return sum(max(box['min'][k]-a[k]-t*d[k],0,a[k]+t*d[k]-box['max'][k])**2 for k in range(3))
    for lo,hi in zip(cuts,cuts[1:]):
        mid=(lo+hi)/2;terms=[]
        for k in range(3):
            v=a[k]+mid*d[k]
            if v<box['min'][k]:terms.append((a[k]-box['min'][k],d[k]))
            elif v>box['max'][k]:terms.append((a[k]-box['max'][k],d[k]))
        aa=sum(v*v for u,v in terms);ab=sum(u*v for u,v in terms)
        t=max(lo,min(hi,-ab/aa)) if aa>0 else lo
        best=min(best,f(t),f(lo),f(hi))
    return math.sqrt(max(0,best))
def tube_capsules(candidate,radius,id_='tube'):
    from planner import simplify
    errors=candidate.get('chord_error_bounds_mm')
    if errors is not None:
        points=candidate['points']
        return [capsule(a,b,radius+err,id_) for a,b,err in zip(points[:-1],points[1:],errors,strict=True)]
    pts=simplify(candidate['points'])
    return [capsule(a,b,radius+.01,id_) for a,b in zip(pts,pts[1:])]
@timed("clearance_metrics")
def pipe_clearance(candidate, p):
    """Batch lower bounds, retain original order and exact narrow-phase calls."""
    import numpy as np
    from planner import expanded, segment_distance, segment_hits_box
    from planning_control import check
    check()
    best = float("inf")
    errors=candidate.get('chord_error_bounds_mm')
    radius = p["diameter_mm"] / 2 + (.01 if errors is None else 0.)
    boxes = p["obstacles"]
    capsules = p.get("capsules", [])
    obstacles = list(boxes) + list(capsules)
    points = candidate["points"]
    if len(points) < 2 or not obstacles:
        return None
    contacts = p.get("_contacts", [])
    from point_cloud_contact import terminal_scan_contacts
    scan_sockets = terminal_scan_contacts(points,contacts,candidate.get('bends',[])) if contacts else {}
    expanded_boxes = [
        {**expanded(o, radius + p["clearance_mm"]), "id": o["id"]}
        for o in boxes
    ] if contacts else []
    pts = np.asarray(points, dtype=float)
    lows = np.minimum(pts[:-1], pts[1:])
    highs = np.maximum(pts[:-1], pts[1:])
    olo = np.asarray([o["min"] for o in obstacles], dtype=float)
    ohi = np.asarray([o["max"] for o in obstacles], dtype=float)
    # Bounded blocks keep cancellation responsive and memory independent of
    # long sample count; all construction is charged to this call.
    for first in range(0, len(lows), 32):
        check()
        delta = np.maximum(
            np.maximum(lows[first:first + 32, None, :] - ohi[None, :, :],
                       olo[None, :, :] - highs[first:first + 32, None, :]), 0.)
        lower = np.sqrt(np.sum(delta * delta, axis=2))
        for offset, bounds in enumerate(lower):
            check()
            i = first + offset
            a, b = points[i], points[i + 1]
            error=errors[i] if errors is not None else 0.
            bounds=bounds-error
            # Positive valid clearances and the baseline's negative-best branch
            # both preserve their original evaluation order here.
            for j in np.flatnonzero(bounds < best):
                if bounds[j] >= best:
                    continue
                o = obstacles[j]
                if j < len(boxes):
                    if (o.get('id')=='point-cloud/body' and o.get('geometry',{}).get('type')=='voxel_grid'
                            and any(x.get('scan_contact_region') for x in contacts)):
                        from point_cloud_contact import segment_outside_distance
                        distance=segment_outside_distance(a,b,o,scan_sockets.get(i,()))
                        if distance is not None:best=min(best,distance-error)
                        continue
                    if contacts:
                        ex = expanded_boxes[j]
                        if (segment_hits_box(a, b, ex)
                                and contact_allows(a, b, ex, contacts)):
                            continue
                    best = min(best, segment_box_distance(a, b, o)-error)
                else:
                    best = min(best, segment_distance(a, b, o["a"], o["b"]) - o["radius"]-error)
    return None if not math.isfinite(best) else best - radius


def paint_capsules(matrix,low,step,items):
    import numpy as np
    for c in items:
        r=c['radius']+math.sqrt(3)*step/2
        lo,hi=bounds(c['a'],c['b'],r)
        starts=[max(0,math.ceil((lo[k]-low[k])/step)) for k in range(3)]
        ends=[min(matrix.shape[k],math.floor((hi[k]-low[k])/step)+1) for k in range(3)]
        if any(a>=b for a,b in zip(starts,ends)):continue
        grid=np.meshgrid(*[low[k]+np.arange(starts[k],ends[k])*step for k in range(3)],indexing='ij')
        a=np.asarray(c['a']);delta=np.asarray(c['b'])-a;den=float(delta@delta)
        t=sum((grid[k]-a[k])*delta[k] for k in range(3))/den if den else np.zeros_like(grid[0])
        t=np.clip(t,0,1);ds=sum((grid[k]-a[k]-t*delta[k])**2 for k in range(3))
        view=matrix[tuple(slice(starts[k],ends[k]) for k in range(3))];view[ds<=r*r]=0

def paint_solid(matrix,low,step,obstacle):
    """Conservative full-voxel occupancy from the same physical solid distance.

    The voxel's circumsphere covers its whole cube. AABB cells are only the
    query range; a cylindrical body's corner cells are not blindly occupied.
    """
    import numpy as np
    from solid_geometry import points_distance
    from planning_control import check
    pad=obstacle.get('_padding_mm',0)+math.sqrt(3)*step/2
    starts=[max(0,math.ceil((obstacle['min'][k]-step/2-low[k])/step)) for k in range(3)]
    ends=[min(matrix.shape[k],math.floor((obstacle['max'][k]+step/2-low[k])/step)+1) for k in range(3)]
    if any(a>=b for a,b in zip(starts,ends)):return
    # One X slab at a time keeps cancellation and temporary memory bounded.
    yz=np.array(np.meshgrid(np.arange(starts[1],ends[1]),np.arange(starts[2],ends[2]),indexing='ij')).reshape(2,-1).T
    for x in range(starts[0],ends[0]):
        check()
        indices=np.column_stack((np.full(len(yz),x),yz))
        points=np.asarray(low)+indices*step
        occupied=points_distance(points,obstacle['geometry'])<=pad+1e-8
        indices=indices[occupied]
        if len(indices):matrix[tuple(indices.T)]=0

def contact_allows(a,b,box,contacts):
    """Only the intersecting part of this segment may lie on its assigned socket axis."""
    if box.get('id')=='point-cloud/body' and any(x.get('scan_contact_region') for x in contacts):
        from point_cloud_contact import segment_contact_allows
        return segment_contact_allows(a,b,box,contacts)
    from planner import add,sub,mul,dot,norm
    low,high=0.,1.;delta=sub(b,a)
    for k in range(3):
        if abs(delta[k])<1e-12:
            if a[k]<box['min'][k] or a[k]>box['max'][k]:return True
        else:
            x=(box['min'][k]-a[k])/delta[k];y=(box['max'][k]-a[k])/delta[k]
            low=max(low,min(x,y));high=min(high,max(x,y))
    if low>high:return True
    for port in contacts:
        if port.get('scan_contact_region') or not str(box.get('id','')).startswith(port['owner']+'/'):continue
        ok=True
        for t in (low,high):
            v=sub(add(a,mul(delta,t)),port['seat']);axial=dot(v,port['axis'])
            if axial<-.02 or axial>port['contact_length']+.02 or norm(sub(v,mul(port['axis'],axial)))>.02:
                ok=False;break
        if ok:return True
    return False
