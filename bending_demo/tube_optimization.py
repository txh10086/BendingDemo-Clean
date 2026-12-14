"""Fixed-radius polyline parameter optimization using SciPy's original SLSQP.

The objective and constraints are tube-specific adapters; this is not TrajOpt.
Initialization is explicitly recorded and never attributed to SLSQP itself.
"""
import math
import time


def spatial_enabled(p):
    """The axial and prescribed-centreline contracts are never relaxed here."""
    return ('centerline' not in p and p.get('routing_style') != 'equipment_axes_90deg'
            and p.get('algorithm') != 'templates')


def refinement_key(candidate, p):
    """Use the caller's existing preference and fixed input reference."""
    from evaluation import config, reference, score, tube_metrics
    turns = sum(abs(row['C_deg']) for row in candidate['rows'])
    if 'evaluation' in p:
        cfg = config(p['evaluation'])
        ref = p.get('search_reference') or reference([[p['start'], p['end']]])
        value = score(tube_metrics(candidate, p, cfg), cfg, ref)['score']
    else:
        value = candidate['score']
    return (round(value, 10), candidate['bend_count'],
            round(candidate['developed_length_mm'], 7), round(turns, 7))


def refine_spatial(candidate, p, budget_s=.2, max_checks=320):
    """Move a verified tube's vertices, retaining only fully checked improvements.

    This is a bounded local search on the incumbent, not another route planner.
    End positions/directions, fillet radius and all collision rules stay fixed.
    The original dictionary is never modified; the caller keeps that candidate.
    """
    import itertools
    from collections import Counter
    from planner import fillet, GeometryError, sub, add, mul, dot, dist, angle, unit
    from planning_control import check, remaining, scope, SearchStopped
    from collision import prepared
    meta = dict(version='spatial-vertex-refinement/1.0', checks=0, accepted_steps=0,
                termination='not_applicable', rejections={}, initial_length_mm=candidate['developed_length_mm'],
                initial_bends=candidate['bend_count'], initial_total_c_deg=sum(abs(r['C_deg']) for r in candidate['rows']))
    if not spatial_enabled(p) or len(candidate['vertices']) < 4 or budget_s <= 0:
        return [], meta
    started = time.monotonic()
    budget_s = min(budget_s, remaining(budget_s))
    deadline = started + budget_s
    geometry = p if '_prepared_collision' in p else prepared(p)
    best = candidate
    best_key = refinement_key(best, p)
    improvements = []
    rejected = Counter()
    seen = {tuple(tuple(round(x, 7) for x in v) for v in best['vertices'])}
    directions = [v for v in itertools.product((-1, 0, 1), repeat=3) if any(v)]
    scale = 1.
    meta['termination'] = 'sweep_limit'
    try:
        with scope(deadline=deadline):
            for sweep in range(12):
                check()
                changed = False
                vertices = best['vertices']
                # Free spatial corners first; tangent-preserving endpoint leads
                # are also variables, but never move transversely to their axis.
                order = sorted(range(1, len(vertices)-1), key=lambda i: (
                    i in (1, len(vertices)-2), -angle(sub(vertices[i], vertices[i-1]), sub(vertices[i+1], vertices[i]))))
                for index in order:
                    if index >= len(best['vertices'])-1:
                        continue
                    vertices = best['vertices']
                    before, point, after = vertices[index-1:index+2]
                    step = max(p['radius_mm'], min(dist(before, point), dist(point, after))*.25)*scale
                    paths = []
                    if index not in (1, len(vertices)-2):
                        paths.append(vertices[:index] + vertices[index+1:])
                        chord = sub(after, before)
                        den = dot(chord, chord)
                        projection = add(before, mul(chord, max(0., min(1., dot(sub(point, before), chord)/den)))) if den else before
                        moves = [add(point, mul(sub(projection, point), fraction)) for fraction in (.25, .5, .75, 1.)]
                        grid = [add(point, mul(direction, step)) for direction in directions]
                        grid.sort(key=lambda v: dist(before, v)+dist(v, after))
                        moves += grid
                    else:
                        direction = p['start_direction'] if index == 1 else p['end_direction']
                        moves = [add(point, mul(direction, sign*step)) for sign in (-1, 1)]
                    paths.extend(vertices[:index] + [v] + vertices[index+1:] for v in moves)
                    count_before = len(vertices)
                    for path in paths:
                        check()
                        if meta['checks'] >= max_checks:
                            meta['termination'] = 'work_limit'
                            break
                        key = tuple(tuple(round(x, 7) for x in v) for v in path)
                        if key in seen:
                            continue
                        seen.add(key)
                        meta['checks'] += 1
                        try:
                            trial = fillet(path, geometry)
                        except GeometryError as ex:
                            rejected[ex.code] += 1
                            continue
                        trial_key = refinement_key(trial, p)
                        if trial_key < best_key:
                            best, best_key = trial, trial_key
                            improvements.append(trial)
                            meta['accepted_steps'] += 1
                            changed = True
                    if meta['checks'] >= max_checks or len(best['vertices']) != count_before:
                        break
                if meta['checks'] >= max_checks:
                    meta['termination'] = 'work_limit'
                    break
                if changed:
                    # Larger scales checked on the previous shape say nothing
                    # about this incumbent's remaining finite neighbourhood.
                    scale = 1.
                else:
                    scale *= .5
                    if scale < .0625:
                        meta['termination'] = 'local_neighbourhood_exhausted'
                        break
    except SearchStopped as ex:
        if ex.reason == 'cancelled':
            raise
        meta['termination'] = 'time_limit'
    meta.update(rejections=dict(rejected), elapsed_ms=round((time.monotonic()-started)*1000, 3),
                allocated_ms=round(budget_s*1000, 3), final_length_mm=best['developed_length_mm'],
                final_bends=best['bend_count'], final_total_c_deg=sum(abs(r['C_deg']) for r in best['rows']))
    # A few successive improvements preserve route alternatives without growing
    # the existing bounded tube portfolio on every reused layout.
    return improvements[-4:], meta

def optimize(p,q,examine):
    from planning_control import check
    import numpy as np
    import scipy
    from scipy.optimize import minimize
    from planner import template_paths,simplify,fillet,GeometryError,dist,add,mul
    started=time.perf_counter();seeds=[];seen=set();submitted=0;first_valid_ms=None
    initializer_budget=min(.2,q['time_limit_s']*.25)
    relaxed={**p,'machine_limits':{k:v for k,v in p['machine_limits'].items() if k!='max_length_mm'}}
    for label,path in template_paths(p):
        check()
        if time.perf_counter()-started>=initializer_budget or len(seen)>=min(384,q['max_iterations']):break
        path=simplify(path);key=tuple(path)
        if key in seen:continue
        seen.add(key)
        try:out=fillet(path,relaxed)
        except GeometryError:continue
        seeds.append((out['developed_length_mm'],path,label))
        # A relaxed seed is only an optimizer input. The public examiner applies
        # the original max length and every other constraint before retaining it.
        if submitted<12:
            examine('SLSQP 模板初值（优化前保存）',path);submitted+=1
            try:fillet(path,p)
            except GeometryError:pass
            else:
                if first_valid_ms is None:first_valid_ms=(time.perf_counter()-started)*1000
    seeds.sort(key=lambda x:(x[0],x[1]));runs=[]
    class StopBudget(Exception):pass
    for _,seed,label in seeds[:2]:
        # Two explicit endpoint anchors keep their tangent directions invariant.
        if len(seed)<4:
            seed=[seed[0],add(seed[0],mul(p['start_direction'],dist(seed[0],seed[1])/2))]+seed[1:-1]+[add(seed[-1],mul(p['end_direction'],-dist(seed[-2],seed[-1])/2)),seed[-1]]
        s=np.array(p['start']);e=np.array(p['end']);ds=np.array(p['start_direction']);de=np.array(p['end_direction'])
        x0=np.r_[dist(s,seed[1]),dist(e,seed[-2]),np.asarray(seed[2:-2]).reshape(-1)]
        def unpack(x):return np.vstack([s,s+ds*x[0],np.asarray(x[2:]).reshape(-1,3),e-de*x[1],e])
        r=p['radius_mm'];lm=p['min_straight_mm'];limits=p['machine_limits']
        def measures(x):
            check()
            if time.perf_counter()-started>q['time_limit_s']:raise StopBudget
            pts=unpack(x);diff=np.diff(pts,axis=0);lengths=np.linalg.norm(diff,axis=1)
            dirs=diff/np.maximum(lengths[:,None],1e-9)
            cos=np.clip(np.sum(dirs[:-1]*dirs[1:],axis=1),-1+1e-10,1-1e-10)
            angles=np.arccos(cos);trims=np.r_[0,r*np.tan(angles/2),0]
            feeds=lengths-trims[:-1]-trims[1:]
            total=float(feeds.sum()+r*angles.sum())
            return pts,lengths,angles,feeds,total
        def objective(x):return measures(x)[-1]
        def constraints(x):
            pts,lengths,angles,feeds,total=measures(x)
            values=list(feeds-lm)+list(math.radians(min(179.9,limits.get('max_bend_deg',179.9)))-angles)
            if 'max_feed_mm' in limits:values.extend(limits['max_feed_mm']-feeds)
            if 'max_length_mm' in limits:values.append(limits['max_length_mm']-total)
            if 'min_cut_mm' in limits:values.append(total-limits['min_cut_mm'])
            # Conservative point sampling of theoretical segments, with half-step
            # margin plus R. Final acceptance still uses the shared continuous checks.
            ts=np.linspace(0,1,25)
            samples=pts[:-1,None,:]*(1-ts[None,:,None])+pts[1:,None,:]*ts[None,:,None]
            pads=p['diameter_mm']/2+p['clearance_mm']+r+1+lengths[:,None,None]/48
            for box in p['obstacles']:
                if box.get('geometry'):
                    from solid_geometry import points_distance
                    distances=points_distance(samples,box['geometry']).reshape(samples.shape[:2])
                    values.extend((distances-pads[:,:,0]).reshape(-1))
                    continue
                low=np.array(box['min'])-pads;high=np.array(box['max'])+pads
                signed=np.maximum(low-samples,samples-high).max(axis=2)
                values.extend(signed.reshape(-1))
            for cap in p.get('capsules',[]):
                a=np.asarray(cap['a']);v=np.asarray(cap['b'])-a;den=float(v@v)
                t=np.clip(np.sum((samples-a)*v,axis=2)/den,0,1) if den else np.zeros(samples.shape[:2])
                distance=np.linalg.norm(samples-a-t[:,:,None]*v,axis=2)
                values.extend((distance-cap['radius']-pads[:,:,0]).reshape(-1))
            return np.asarray(values)
        best=None;best_length=float('inf');iterations=0;geometry_evaluations=0
        def retain(x):
            nonlocal best,best_length,geometry_evaluations
            geometry_evaluations+=1
            try:out=fillet(unpack(x).tolist(),p)
            except (GeometryError,ValueError):return
            if out['developed_length_mm']<best_length:
                best=unpack(x).tolist();best_length=out['developed_length_mm']
                examine('模板初值 + SciPy SLSQP（已验证迭代）',best)
        def on_iteration(x):
            nonlocal iterations
            iterations+=1
            retain(x)
        retain(x0)
        status='time_limit';message='达到搜索时间预算';success=False
        try:
            result=minimize(objective,x0,method='SLSQP',constraints={'type':'ineq','fun':constraints},
                            bounds=[(lm,10000),(lm,10000)]+[(-10000,10000)]*(len(x0)-2),
                            callback=on_iteration,options={'maxiter':min(200,q['max_iterations']),'ftol':1e-7,'disp':False})
            retain(result.x);status=str(result.status);message=str(result.message);success=bool(result.success)
            iterations=int(result.nit)
        except StopBudget:pass
        runs.append({'initializer':label,'initial_vertices':seed,'initial_length_mm':_,
                     'optimizer_status':status,'optimizer_message':message,'optimizer_success':success,
                     'iterations':iterations,'geometry_evaluations':geometry_evaluations,'best_valid_length_mm':best_length if best else None,
                     'improved':best is not None and best_length<_-1e-5})
        if time.perf_counter()-started>=q['time_limit_s']:break
    elapsed=time.perf_counter()-started;exhausted=elapsed>=q['time_limit_s']
    return {'backend':'scipy.optimize.minimize(method=SLSQP)','version':scipy.__version__,
            'initializer_checked':len(seen),'initializer_submitted':submitted,'first_solution_ms':first_valid_ms,
            'runs':runs,'termination':('budget_exhausted' if exhausted else 'finished') if seeds else 'no_valid_initializer',
            'budget_reason':'time_limit' if exhausted else None,'backend_elapsed_s':elapsed}
