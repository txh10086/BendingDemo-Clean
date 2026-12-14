"""Bounded relief of separate short bend groups within an equipment-axis tube."""

def enabled(p):
    return p.get('routing_style')=='equipment_axes_90deg' and p.get('local_spatial_bends',False)


def span_limit(p):
    return 6*p['radius_mm']+2*p['min_straight_mm']


def inspect(points,p):
    from planner import EPS,GeometryError,axis_aligned_path,dist
    diagonal=[i for i,(a,b) in enumerate(zip(points,points[1:])) if not axis_aligned_path([a,b])]
    if not diagonal:return None
    limit=span_limit(p)
    endpoint_indices=set()
    if not axis_aligned_path([[0,0,0],p['start_direction']]):endpoint_indices.add(0)
    if not axis_aligned_path([[0,0,0],p['end_direction']]):endpoint_indices.add(len(points)-2)
    if (len(diagonal)==len(points)-1 or
            any(i in (0,len(points)-2) and i not in endpoint_indices for i in diagonal) or
            any(b==a+1 for a,b in zip(diagonal,diagonal[1:])) or
            any(abs(b-a)>limit+EPS for i in diagonal for a,b in zip(points[i],points[i+1])) or
            any(dist(points[i],points[i+1])>limit+EPS for i in diagonal if i in endpoint_indices)):
        raise GeometryError('LOCAL_SPATIAL_LIMIT','局部转接须短且由轴向直段隔开；倾斜气口仅允许端部短转接，主体仍沿场景X/Y/Z轴')
    transitions=[dict(segment_index=i,span_mm=[abs(b-a) for a,b in zip(points[i],points[i+1])],
                      max_axis_span_mm=limit,actual_bends_at_transition=1 if i in endpoint_indices else 2,
                      kind='inclined_port' if i in endpoint_indices else 'internal_short_bends') for i in diagonal]
    return dict(**transitions[0],transition_count=len(transitions),transitions=transitions)


def priority(candidate):
    return (candidate['bend_count'],candidate['developed_length_mm'],
            sum(abs(row['C_deg']) for row in candidate['rows']))


def variants(points,p):
    """One edit per candidate; round-robin windows keep later groups visible."""
    from itertools import product
    import math
    from planner import add,sub,mul,unit,dist,dot,angle,EPS,axis_aligned_path,simplify
    from planning_control import check
    if not enabled(p):return
    ps=simplify(points);limit=span_limit(p);seen={tuple(ps)};windows=[]
    arms=(0.,p['radius_mm']+p['min_straight_mm'],2*p['radius_mm']+p['min_straight_mm'],
          3*p['radius_mm']+p['min_straight_mm'])
    def shape(path):
        turns=[angle(sub(b,a),sub(c,b)) for a,b,c in zip(path,path[1:],path[2:])]
        if any(t>math.pi-1e-5 for t in turns):return (len(path),float('inf'),float('inf'))
        length=sum(dist(a,b) for a,b in zip(path,path[1:]))
        return (len(path),length+p['radius_mm']*sum(t-2*math.tan(t/2) for t in turns),sum(turns))
    for i in range(1,len(ps)-2):
        incoming=unit(sub(ps[i],ps[i-1]))
        for j in range(i+1,min(i+3,len(ps)-1)):
            check()
            if not axis_aligned_path(ps[i-1:j+2]):continue
            if any(max(q[k] for q in ps[i:j+1])-min(q[k] for q in ps[i:j+1])>limit+EPS for k in range(3)):continue
            outgoing=unit(sub(ps[j+1],ps[j]));paths=[]
            # Coplanar perpendicular outer tangents can meet at one axial corner.
            ia=max(range(3),key=lambda k:abs(incoming[k]));oa=max(range(3),key=lambda k:abs(outgoing[k]))
            if ia!=oa:
                corner=list(ps[i]);corner[ia]=ps[j][ia];corner=tuple(corner)
                if (axis_aligned_path([ps[i-1],corner,ps[j+1]]) and
                        dot(sub(corner,ps[i-1]),incoming)>EPS and dot(sub(ps[j+1],corner),outgoing)>EPS and
                        all(max(q[k] for q in ps[i:j+1]+[corner])-min(q[k] for q in ps[i:j+1]+[corner])<=limit+EPS for k in range(3))):
                    paths.append(simplify(ps[:i]+[corner]+ps[j+1:]))
            for before,after in product(arms,repeat=2):
                if before>=dist(ps[i-1],ps[i])-EPS or after>=dist(ps[j],ps[j+1])-EPS:continue
                a=sub(ps[i],mul(incoming,before));b=add(ps[j],mul(outgoing,after))
                if dist(a,b)<EPS:continue
                paths.append(simplify(ps[:i]+[a,b]+ps[j+1:]))
            choices=[]
            for path in paths:
                key=tuple(path)
                if key in seen:continue
                seen.add(key)
                try:inspect(path,p)
                except ValueError:continue
                choices.append(path)
            if choices:windows.append(sorted(choices,key=lambda path:(shape(path),tuple(path))))
    emitted=0
    for n in range(max(map(len,windows),default=0)):
        for choices in windows:
            if n>=len(choices):continue
            check();yield choices[n]
            emitted+=1
            if emitted>=24:return


def improves(original,candidate):
    from planner import EPS
    old,new=original['bend_count'],candidate['bend_count']
    turn=lambda c:sum(abs(row['C_deg']) for row in c['rows'])
    return (candidate['developed_length_mm']<=original['developed_length_mm']+EPS and
            (new<old or new==old and turn(candidate)<turn(original)-1e-6))
