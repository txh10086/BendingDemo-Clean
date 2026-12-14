"""Short inclined-port leads joined to the existing scene-axis route search.

The supplied socket pose stays fixed. Only an explicitly enabled local spatial
transition permits its first/last segment to be non-axial; the trunk is XYZ.
"""
import math
import time

from planner import AXES,EPS,GeometryError,add,angle,axis_aligned_path,dist,dot,fillet,mul,sub
from planning_control import SearchStopped,check,remaining,scope
from endpoint_geometry import extensions


def needed(p):
    return (p.get('routing_style')=='equipment_axes_90deg'
            and any(not axis_aligned_path([[0,0,0],p[key]]) for key in ('start_direction','end_direction')))


def trunk_context(full,extra):
    """Leave exactly the original straight minimum before the tilt-to-axis arc.

    Core end reserves pay that arc's outgoing trim too; no finished straight
    or tangent distance is counted twice when the complete tube is re-filleted.
    """
    start,end=full['start'],full['end'];outward=[full['start_direction'],mul(full['end_direction'],-1)]
    minimum=[max(full['min_straight_mm'],v) for v in full.get('end_straight_mm',[0,0])]
    corners=[];headings=[];reserves=[];leads=[]
    from local_spatial import span_limit
    for i,(seat,direction) in enumerate(zip((start,end),outward)):
        heading=max(AXES,key=lambda axis:dot(axis,direction))
        tilt=angle(direction,heading);inclined=not axis_aligned_path([[0,0,0],direction])
        trim=full['radius_mm']*math.tan(tilt/2) if inclined else 0.
        length=minimum[i]+trim+extra[i]+1e-5 if inclined else 0.
        if length>span_limit(full):return None,None
        corners.append(add(seat,mul(direction,length)))
        headings.append(heading)
        reserves.append(full['min_straight_mm']+trim+1e-5 if inclined else minimum[i])
        leads.append(dict(inclined=inclined,axis=list(heading),tilt_deg=math.degrees(tilt),
                          original_min_straight_mm=minimum[i],extra_straight_mm=extra[i] if inclined else 0.,
                          corner_distance_mm=length,arc_trim_mm=trim,core_end_reserve_mm=reserves[-1]))
    core={**full,'start':corners[0],'end':corners[1],'start_direction':headings[0],
          'end_direction':mul(headings[1],-1),'end_straight_mm':reserves,
          'algorithm':'templates' if full['algorithm']=='templates' else 'astar',
          'routing_style':'equipment_axes_90deg','local_spatial_bends':False}
    for key in ('point_cloud','scene','extra_obstacles','scene_geometry_sha256','_contacts','_prepared_collision'):
        core.pop(key,None)
    return core,leads


class ConstructionLimit(Exception):pass


def search(full,options,*,solve_core):
    """Short port leads, existing 1–3 bend axial representatives, then core A*."""
    from axis_geometry import proposals
    from local_spatial import enabled
    started=time.monotonic();available=remaining(options['time_limit_s']);deadline=started+available
    receipt=dict(policy='inclined_port_axis_trunk/1.0',frame='scene_XYZ',checks=0,patterns=0,
                 attempts=[],backend_attempts=[],rejections={},termination='not_applicable',
                 original_options=dict(options),port_poses_unchanged=True,
                 transition_max_span_mm=6*full['radius_mm']+2*full['min_straight_mm'],
                 backend_iterations_reserved=0,backend_work_reserved=0)
    if not needed(full) or not enabled(full):return [],receipt
    iteration_limit=options['max_iterations'];work_limit=options.get('max_search_work',0)
    candidates=[];cores=[];seen=set()
    short_deadline=min(deadline,started+min(.3,available*.35))
    def capacity():
        construction=receipt['patterns']+receipt['checks']
        left=iteration_limit-construction-receipt['backend_iterations_reserved']
        if work_limit:left=min(left,work_limit-construction-receipt['backend_work_reserved'])
        return left
    def expanded():
        check()
        if capacity()<=0:raise ConstructionLimit
        receipt['patterns']+=1
    def accept(path,record):
        check()
        if capacity()<=0:raise ConstructionLimit
        receipt['checks']+=1
        try:candidate=fillet([full['start']]+path+[full['end']],full)
        except GeometryError as error:
            rejects=receipt['rejections'];rejects[error.code]=rejects.get(error.code,0)+1
            record['rejections'][error.code]=record['rejections'].get(error.code,0)+1
            return
        candidate['execution']=dict(requested_algorithm=full['algorithm'],
            actual_algorithm='axis_trunk_with_inclined_port_transitions',
            source=dict(source='existing axial representatives / A* with fixed-radius port arcs',version='inclined_port_axis_trunk/1.0'),
            axis_port_transition=receipt,postprocess='fixed_radius_fillet',
            selected_port_leads=record['port_leads'])
        candidates.append(candidate)
    try:
        with scope(deadline=deadline):
            try:
                with scope(deadline=short_deadline):
                    receipt['termination']='bounded_representatives_exhausted'
                    for extra in extensions(full['radius_mm']):
                        core,leads=trunk_context(full,extra)
                        if core is None:continue
                        key=(tuple(core['start']),tuple(core['end']))
                        if key in seen:continue
                        seen.add(key);cores.append((core,leads))
                        record=dict(extra_straights_mm=list(extra),port_leads=leads,rejections={},trunk_proposals=0)
                        receipt['attempts'].append(record)
                        for proposal in proposals(core,on_expand=expanded):
                            record['trunk_proposals']+=1
                            accept(proposal['vertices'],record)
                            if len(candidates)>=3:break
                        if candidates:
                            receipt['termination']='short_axis_connection_found';break
                        if receipt['checks']>=96:break
            except SearchStopped as stopped:
                if stopped.reason=='cancelled':raise
                receipt['termination']='initial_construction_time_limit'
            except ConstructionLimit:receipt['termination']='iteration_limit'
            if candidates:return candidates,receipt
            # The finite representatives are not an infeasibility proof. Use
            # the same A* entry for obstacle detours, retaining the original
            # single-tube clock and deducting construction iterations.
            fallback=cores[:1]
            for extra in ((full['radius_mm'],full['radius_mm']),(2*full['radius_mm'],2*full['radius_mm'])):
                core,leads=trunk_context(full,extra)
                if core is not None and all((core['start'],core['end'])!=(old['start'],old['end']) for old,_ in fallback):
                    fallback.append((core,leads))
            for index,(core,leads) in enumerate(fallback):
                check();left=deadline-time.monotonic();iterations=capacity()
                if left<.12 or iterations<13:break
                per_time=left/(len(fallback)-index);per_iterations=max(10,(iterations-3)//(len(fallback)-index))
                task={**core,'planner_options':{**options,'time_limit_s':max(.1,per_time),
                                               'max_iterations':per_iterations}}
                if work_limit:task['planner_options']['max_search_work']=per_iterations
                record=dict(port_leads=leads,rejections={},allocated_options=task['planner_options'])
                receipt['backend_attempts'].append(record)
                result=solve_core(task,detailed_metrics=False,first_feasible=True,spatial_refinement=False)
                record['execution']=result['execution'];record['candidate_count']=len(result['candidates'])
                receipt['backend_iterations_reserved']+=per_iterations
                if work_limit:receipt['backend_work_reserved']+=per_iterations
                for candidate in result['candidates']:
                    accept(candidate['vertices'],record)
                    if len(candidates)>=3:break
                if candidates:
                    receipt['termination']='backend_trunk_found';break
            if not candidates and deadline-time.monotonic()<.12:receipt['termination']='time_limit'
    except ConstructionLimit:receipt['termination']='iteration_limit'
    except SearchStopped as stopped:
        if stopped.reason=='cancelled':raise
        receipt['termination']='time_limit'
    finally:
        receipt['elapsed_ms']=round((time.monotonic()-started)*1000,3)
        receipt['construction_units']=receipt['patterns']+receipt['checks']
    return candidates,receipt
