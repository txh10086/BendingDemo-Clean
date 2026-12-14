"""Short-first physical endpoint construction, before an obstacle-search backend.

Scan outlets also support bounded spatial bends. Failure is not an
infeasibility proof: the existing backend still owns general obstacle routing.
"""
import itertools
import math
import time

from planner import EPS, GeometryError, add, angle, dist, dot, mul, sub, unit
from planning_control import SearchStopped, check, remaining, scope


def enabled(p):
    return ('centerline' not in p and p.get('routing_style')!='equipment_axes_90deg'
            and p.get('algorithm') not in ('templates','astar','state_lattice'))


def extensions(radius):
    """Small extensions first; both ends can grow independently."""
    ladder=[radius*v for v in (0,1/16,1/8,1/4,1/2,1,2,4,6)]
    return sorted(itertools.product(ladder,repeat=2),key=lambda pair:(sum(pair),max(pair),pair))


def ray_path(p,minimum,details):
    """Increase theoretical ray lengths only enough to pay the actual arc trim.

    The desired straight lengths are measured AFTER the fixed-radius fillets.
    This finite monotone construction is not a global length optimizer.
    """
    start,end=p['start'],p['end'];ds,de=p['start_direction'],p['end_direction']
    lengths=list(minimum)
    for _ in range(40):
        check();details['trim_steps']+=1
        a=add(start,mul(ds,lengths[0]));b=sub(end,mul(de,lengths[1]))
        if dist(a,b)<EPS:return None
        middle=unit(sub(b,a));turns=[angle(ds,middle),angle(middle,de)]
        if max(turns)>math.pi-1e-5:return None
        trims=[p['radius_mm']*math.tan(turn/2) for turn in turns]
        required=[minimum[i]+trims[i]+1e-5 for i in range(2)]
        if all(required[i]<=lengths[i]+1e-7 for i in range(2)):
            return [start,a,b,end]
        lengths=[max(lengths[i],required[i]) for i in range(2)]
        if max(lengths)>1e6:return None
    return None


def candidates(p,details):
    """Physical corners from endpoint rays, independent of a synthetic core."""
    start,end=p['start'],p['end'];ds,de=p['start_direction'],p['end_direction']
    minimum=[max(p['min_straight_mm'],v) for v in p.get('end_straight_mm',[0,0])]
    details['minimum_straights_mm']=minimum
    # A single bend has a unique ray intersection, so it does not have a free
    # lead-length variable. Retain that inexpensive exact construction first.
    cosine=dot(ds,de);den=1-cosine*cosine;delta=sub(end,start)
    if den>1e-10:
        u=(dot(delta,ds)-cosine*dot(delta,de))/den
        v=(dot(delta,de)-cosine*dot(delta,ds))/den
        a=add(start,mul(ds,u));b=sub(end,mul(de,v))
        if u>0 and v>0 and dist(a,b)<1e-7:
            yield [start,a,end],dict(family='one_bend_ray_intersection',extra_straights_mm=[0.,0.])
    ladder=extensions(p['radius_mm'])
    if p['min_straight_mm']==0:
        # A zero minimum allows turns at the seat and beyond the end of the
        # socket contact. Try its outer boundary without requiring that lead.
        contacts=[c for c in p.get('_contacts',[]) if c.get('scan_contact_region') and c.get('socket')]
        spans=tuple(max((max(0.,c['contact_length']-minimum[i]) for c in contacts
                         if dist(c['seat'],seat)<1.e-6),default=0.) for i,seat in enumerate((start,end)))
        if any(spans):
            ladder=list(dict.fromkeys([spans,(0.,0.),(spans[0],0.),(0.,spans[1]),*ladder]))
    for extra in ladder:
        check()
        path=ray_path(p,[minimum[i]+extra[i] for i in range(2)],details)
        if path is None:
            details['unconstructed']+=1
            continue
        yield path,dict(family='two_bend_endpoint_rays',extra_straights_mm=list(extra))


def short_lead_search(p,*,budget_s=.12,max_checks=64):
    """Accept the first collision/manufacturing-valid short endpoint proposal."""
    from planner import fillet
    from collision import prepared
    started=time.monotonic()
    receipt=dict(policy='short_initial_endpoints/1.0',checks=0,trim_steps=0,unconstructed=0,
                 attempts=[],rejections={},termination='not_applicable',
                 basis='physical socket seats; original arc radius and straight constraints',
                 searched_before_long_anchors=True,post_solution_retraction=False)
    if not enabled(p) or budget_s<=0 or max_checks<=0:return None,receipt
    budget=min(budget_s,remaining(budget_s));receipt['allocated_ms']=round(budget*1000,3)
    result=None
    try:
        with scope(deadline=started+budget):
            geometry=p if '_prepared_collision' in p else prepared(p)
            receipt['termination']='bounded_family_exhausted'
            from installed_routes import applicable, proposals
            options=candidates(p,receipt)
            if applicable(p):
                receipt['policy']='installed_outlet_geometry/1.0'
                receipt['minimum_straights_mm']=[0.,0.]
                # Leave a portion of the check count for the original ladder.
                options=itertools.chain(itertools.islice(proposals(geometry,receipt),
                    max_checks-min(32,max_checks//4)),options)
            for path,proposal in options:
                check()
                if receipt['checks']>=max_checks:
                    receipt['termination']='iteration_limit';break
                receipt['checks']+=1
                proposal['ray_lengths_mm']=[dist(path[0],path[1]),dist(path[-2],path[-1])]
                receipt['attempts'].append(proposal)
                try:trial=fillet(path,geometry)
                except GeometryError as error:
                    proposal['outcome']=error.code
                    rejects=receipt['rejections'];rejects[error.code]=rejects.get(error.code,0)+1
                    continue
                proposal['outcome']='PASS';receipt['termination']='short_candidate_found'
                receipt['selected_end_straights_mm']=[trial['rows'][0]['Y_mm'],trial['rows'][-1]['Y_mm']]
                result=trial;break
    except SearchStopped as stopped:
        if stopped.reason=='cancelled':raise
        receipt['termination']='time_limit'
    finally:receipt['elapsed_ms']=round((time.monotonic()-started)*1000,3)
    return result,receipt
