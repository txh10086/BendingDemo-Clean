"""Bounded local-transition proposals from physical seats, without a certificate.

Orthogonal guides need not accommodate finished 90-degree arcs. They are never
returned as physical tubes: only the shared final fillet can accept a proposal.
"""
import math
import time

from axis_geometry import heading, patterns, representative_lengths
from planner import EPS, GeometryError, angle, dist, mul, sub, unit, dot, simplify
from planning_control import (SearchStopped, SearchWorkExhausted, check, count,
    charge_search_work, remaining, scope, search_work_scope)

MAX_GUIDES = 6
MAX_VALIDATIONS = 3
MAX_PRECHECK_S = .12
PRECHECK_SHARE = .25


class IterationExhausted(Exception):
    pass


def eligible(p):
    return (p.get('algorithm') == 'astar'
            and p.get('routing_style') == 'equipment_axes_90deg'
            and p.get('local_spatial_bends', False)
            and 'centerline' not in p
            and heading(p['start_direction']) is not None
            and heading(p['end_direction']) is not None)


def build_candidates(p, *, budget_s, max_iterations, max_work):
    from collision import prepared
    from local_spatial import variants, inspect
    from planner import fillet
    from search_cost import TubeCost
    started = time.monotonic()
    receipt = dict(version='local-guide/1.0', allocated_s=budget_s,
        iterations_used=0, search_work_used=0, guide_count=0, proposals=0,
        validation_calls=0, accepted=0, rejections={}, termination='not_applicable',
        certificate=False, basis='physical seats; final original fillet only')
    accepted = []
    if not eligible(p):
        return accepted, receipt
    if budget_s <= .001:
        receipt['termination'] = 'precheck_time_limit'
        receipt['elapsed_s'] = time.monotonic()-started
        return accepted, receipt

    def expand():
        check()
        if receipt['iterations_used'] >= max_iterations:
            raise IterationExhausted
        receipt['iterations_used'] += 1

    def reject(code):
        receipt['rejections'][code] = receipt['rejections'].get(code, 0)+1

    def intrinsic_rank(points, cost):
        """Cheap ordering/rejection only; no collision or optimality claim."""
        points = simplify(points)
        inspect(points, p)
        directions = [unit(sub(b,a)) for a,b in zip(points,points[1:])]
        turns = [angle(a,b) for a,b in zip(directions,directions[1:])]
        if any(t > math.pi-1e-5 for t in turns):
            return None
        trims = [0.]+[p['radius_mm']*math.tan(t/2) for t in turns]+[0.]
        feeds = [dist(a,b)-trims[i]-trims[i+1]
                 for i,(a,b) in enumerate(zip(points,points[1:]))]
        req = [p['min_straight_mm']]*len(feeds)
        req[0] = max(req[0], p.get('end_straight_mm',[0,0])[0])
        req[-1] = max(req[-1], p.get('end_straight_mm',[0,0])[1])
        if any(f < r-EPS for f,r in zip(feeds,req)):
            return None
        length = sum(feeds)+p['radius_mm']*sum(turns)
        sharp = sum((max(0.,math.degrees(t)-90)/30)**2 for t in turns)
        value = cost.length*length+cost.bends*len(turns)+getattr(cost,'sharp',0)*sharp
        return value, length, len(turns), tuple(points)

    try:
        with search_work_scope(max_work) as work:
            try:
                with scope(deadline=started+min(budget_s,remaining(budget_s))):
                    check()
                    cost = TubeCost(p)
                    sd, ed = heading(p['start_direction']), heading(p['end_direction'])
                    ends = p.get('end_straight_mm',[0,0])
                    radius, minimum = p['radius_mm'], p['min_straight_mm']
                    displacement = sub(p['end'],p['start'])
                    guides, seen = [], set()
                    for directions in patterns(sd,ed):
                        expand()
                        lower = [radius+max(minimum,ends[0])]
                        lower += [minimum]*(len(directions)-2)
                        lower += [radius+max(minimum,ends[1])]
                        for lengths in representative_lengths(directions,displacement,lower):
                            points = [tuple(p['start'])]
                            for i,(direction,length) in enumerate(zip(directions,lengths)):
                                check(); charge_search_work()
                                axis = direction//2
                                q = list(points[-1])
                                q[axis] = (p['end'][axis]
                                    if all(d//2 != axis for d in directions[i+1:])
                                    else q[axis]+(1 if direction%2==0 else -1)*length)
                                points.append(tuple(q))
                            key = tuple(points)
                            if key not in seen and dist(points[-1],p['end']) < EPS:
                                seen.add(key); guides.append(points)
                    guides.sort(key=lambda pts:(len(pts),sum(dist(a,b) for a,b in zip(pts,pts[1:])),pts))
                    guides = guides[:MAX_GUIDES]
                    receipt['guide_count'] = len(guides)
                    proposals, seen = [], set()
                    for guide in guides:
                        for points in [guide,*variants(guide,p)]:
                            expand()
                            key = tuple(simplify(points))
                            if key in seen:
                                continue
                            seen.add(key)
                            for _ in key[1:]:charge_search_work()
                            receipt['proposals'] += 1
                            try: rank = intrinsic_rank(key,cost)
                            except GeometryError as error:
                                reject(error.code); continue
                            if rank is None:
                                reject('intrinsic_straight_or_turn'); continue
                            proposals.append((rank,key))
                    proposals.sort(key=lambda row:row[0])
                    full = prepared(p)
                    receipt['termination'] = 'bounded_family_exhausted'
                    for _,points in proposals[:MAX_VALIDATIONS]:
                        expand()
                        receipt['validation_calls'] += 1
                        try: candidate = fillet(points,full)
                        except GeometryError as error:
                            reject(error.code); continue
                        check()
                        candidate['execution'] = dict(requested_algorithm=p['algorithm'],
                            actual_algorithm='local_guide_candidate',
                            source=dict(source='bounded physical-seat local guide proposals',version='local-guide/1.0'),
                            note='Guide may be unfilletable; accepted final tube passed original full geometry/YBC checks; no optimum certificate')
                        accepted.append(candidate)
                        receipt['accepted'] += 1
            finally:
                receipt['search_work_used'] = work['used']
    except SearchWorkExhausted:
        receipt['termination'] = 'work_limit'
    except IterationExhausted:
        receipt['termination'] = 'iteration_limit'
    except SearchStopped as stopped:
        if stopped.reason == 'cancelled':
            raise
        receipt['termination'] = 'precheck_time_limit'
    finally:
        receipt['elapsed_s'] = time.monotonic()-started
    return accepted, receipt


def route_edge(edge,p,fittings,occupied,cache,seed_offset,reuse=(),*,fallback):
    import network_planner as network
    from axis_connector import port_reservations
    from evaluation import tube_metrics, score
    from route_candidates import diverse
    started = time.monotonic()
    available = remaining(p['planner_options']['time_limit_s'])
    deadline = started+available
    endpoints = network.endpoint_map(p,fittings)
    a,b = [endpoints[key] for key in edge]
    coincident = dist(a['seat'],b['seat']) < EPS
    direct = (not coincident and dot(unit(sub(b['seat'],a['seat'])),a['axis']) > .999999
              and dot(a['axis'],b['axis']) < -.999999)
    matching_reuse = any(tuple(sorted(t['connection'])) == tuple(sorted(edge))
        and dist((t['vertices'] if t['connection']==edge else list(reversed(t['vertices'])))[0],a['seat']) <= 1e-6
        and dist((t['vertices'] if t['connection']==edge else list(reversed(t['vertices'])))[-1],b['seat']) <= 1e-6
        for t in reuse)
    full = {**p,'start':a['seat'],'end':b['seat'],'start_direction':a['axis'],
            'end_direction':mul(b['axis'],-1),
            'end_straight_mm':[a['min_straight_mm'],b['min_straight_mm']]}
    if coincident or direct or matching_reuse or not eligible(full):
        return fallback(edge,p,fittings,occupied,cache,seed_offset,reuse)
    options = p['planner_options']
    work_limit = options.get('max_search_work',0) or 64*options['max_iterations']
    contacts = network.approaches(a,b,p,fittings)[1]
    reserved = port_reservations(edge,p,fittings)
    full.update(obstacles=p['obstacles']+network.fitting_boxes(fittings),
                capsules=p.get('capsules',[])+occupied+reserved,_contacts=contacts)
    candidates,receipt = build_candidates(full,
        budget_s=min(MAX_PRECHECK_S,PRECHECK_SHARE*available),
        max_iterations=options['max_iterations'],max_work=work_limit)
    check()  # A parent deadline/cancel remains authoritative.
    receipt['reserved_ports'] = [c['id'] for c in reserved]
    count('local_connector_attempts');count('local_connector_hits',bool(candidates))
    count('local_connector_iterations',receipt['iterations_used'])
    for candidate in candidates:
        candidate['metrics'] = tube_metrics(candidate,full,p['evaluation'],clearance=False)
        candidate['geometry_context'] = {k:full[k] for k in
            ('start','end','start_direction','end_direction','end_straight_mm')}
        candidate['contacts'] = contacts
    left = deadline-time.monotonic()
    iterations_left = options['max_iterations']-receipt['iterations_used']
    work_left = work_limit-receipt['search_work_used']
    info = dict(code='NO_VALID_PIPE',connection=edge)
    receipt['fallback'] = False
    first_feasible = bool(candidates) and p.get('_first_feasible',False)
    receipt['first_feasible_policy'] = first_feasible
    if first_feasible:
        receipt['fallback_skipped'] = 'existing_first_feasible_policy; no optimality claim'
    elif left >= .1 and iterations_left >= 10 and work_left >= 1:
        receipt['fallback'] = True
        reduced = {**options,'time_limit_s':left,'max_iterations':iterations_left,'max_search_work':work_left}
        receipt['fallback_options'] = reduced
        try:
            with scope(deadline=deadline):
                results,info = fallback(edge,{**p,'planner_options':reduced},fittings,occupied,cache,seed_offset,reuse)
            candidates.extend(results)
        except SearchStopped as stopped:
            if stopped.reason == 'cancelled':raise
            check()  # Translate only this edge timeout, never a parent timeout.
            info['time_budget_exhausted'] = True
            receipt['fallback_termination'] = 'edge_time_limit'
    else:
        info['time_budget_exhausted'] = left < .1
    if candidates:
        candidates.sort(key=lambda c:(score(c['metrics'],p['evaluation'],p['search_reference'])['score'],
                                      c['developed_length_mm'],c['vertices']))
        candidates = diverse(candidates,3,2*p['radius_mm']+p['min_straight_mm'])
        info['code'] = 'OK'
        info.pop('time_budget_exhausted',None)
    info['local_connector'] = receipt
    for candidate in candidates:
        candidate['execution']['local_connector'] = dict(receipt)
    return candidates,info
