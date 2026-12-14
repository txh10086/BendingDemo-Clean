"""3D grid adapters; Theta* uses pathfinding3d directly, Lazy Theta* is a source port.

Lazy Theta* ComputeCost/SetVertex/UpdateVertex flow is adapted from:
ChanJoon/3D-Astar-Path-Planners, dbe4d65010bff51fc090187f1fbf2705dbb3a208,
src/Planners/LazyThetaStar.cpp (MIT, Copyright (c) 2021 Rafael Rey Arcenegui).
Original files/license and a detailed changes list are in third_party/lazy_theta.
Changes: ROS-free Python storage, exact AABB LOS, Euclidean heuristic, exact goal
connector, stale-heap protection, finite budget and invalid-parent rejection.
"""
import heapq
import itertools
import math
import time


def grid_search(algorithm,a,b,bounds,boxes,q):
    from planning_control import check
    from algorithms import visible
    from planner import InputError,dist
    started=time.perf_counter();step=q['grid_step_mm']
    # Start-anchored regular lattice; exact end connected from a visible grid node.
    low=[a[k]-math.ceil((a[k]-bounds[0][k])/step)*step for k in range(3)]
    shape=[math.ceil((bounds[1][k]-low[k])/step)+1 for k in range(3)]
    if math.prod(shape)>300000:raise InputError('三维网格超过30万个节点，请增大 grid_step_mm 或缩小场景')
    def pos(ix):return tuple(low[k]+ix[k]*step for k in range(3))
    def index(pt):return tuple(round((pt[k]-low[k])/step) for k in range(3))
    def free(ix):return all(0<=ix[k]<shape[k] for k in range(3)) and visible(pos(ix),pos(ix),boxes)
    s=index(a);near=index(b)
    goals=[tuple(near[k]+d[k] for k in range(3)) for d in itertools.product(range(-2,3),repeat=3)]
    goals=[v for v in goals if free(v) and visible(pos(v),b,boxes)]
    goals.sort(key=lambda v:(dist(pos(v),b),v))
    meta={'backend':algorithm,'grid_shape':shape,'grid_step_mm':step,'expanded_states':0,'raw_paths':[],
          'termination':'no_route','backend_elapsed_s':0.}
    if not free(s) or not goals:return [],meta
    target=goals[0];paths=[]
    if algorithm=='theta_star':
        import numpy as np
        from pathfinding3d.core.grid import Grid
        from pathfinding3d.core.heuristic import euclidean
        from pathfinding3d.finder.theta_star import ThetaStarFinder
        from pathfinding3d.finder.finder import ExecutionTimeException,ExecutionRunsException
        class BudgetedThetaStarFinder(ThetaStarFinder):
            def keep_running(self):
                check()
                return super().keep_running()
        matrix=np.ones(shape,dtype=np.int8)
        # Occupied voxel includes its full cube, so LOS cannot cut through a box.
        for box in boxes:
            check()
            if box.get('geometry'):
                from collision import paint_solid
                paint_solid(matrix,low,step,box)
                continue
            slices=tuple(slice(max(0,math.ceil((box['min'][k]-step/2-low[k])/step)),
                               min(shape[k],math.floor((box['max'][k]+step/2-low[k])/step)+1)) for k in range(3))
            matrix[slices]=0
        from collision import paint_capsules
        paint_capsules(matrix,low,step,getattr(boxes,'capsules',[]))
        starts=[tuple(s[k]+d[k] for k in range(3)) for d in itertools.product(range(-2,3),repeat=3)]
        starts=[v for v in starts if free(v) and matrix[v] and visible(a,pos(v),boxes)]
        starts.sort(key=lambda v:(dist(a,pos(v)),v))
        goals=[v for v in goals if matrix[v]]
        if not starts or not goals:
            meta['termination']='no_free_endpoint_voxel'
            meta['backend_elapsed_s']=time.perf_counter()-started
            # Refine a bounded local volume only when coarse endpoint voxels
            # erase a physically clear connector. Occupancy is never cleared.
            remaining=q['time_limit_s']-meta['backend_elapsed_s']
            if not q.get('_refined') and step>5 and remaining>.02:
                margin=max(3*step,dist(a,b)*.3)
                local=[[max(bounds[0][k],min(a[k],b[k])-margin) for k in range(3)],
                       [min(bounds[1][k],max(a[k],b[k])+margin) for k in range(3)]]
                fine=max(5,step/2)
                if math.prod(math.ceil((local[1][k]-local[0][k])/fine)+2 for k in range(3))<=300000:
                    paths,refined=grid_search(algorithm,a,b,local,boxes,{**q,'grid_step_mm':fine,'time_limit_s':remaining,'_refined':True})
                    refined['coarse_endpoint_failure']=meta;return paths,refined
            return [],meta
        s=starts[0]
        meta['endpoint_connectors']={'start':pos(s),'end':pos(goals[0]),'exact_start':a,'exact_end':b}
        target=goals[0]
        grid=Grid(matrix=matrix)
        finder=BudgetedThetaStarFinder(heuristic=euclidean,time_limit=max(.001,q['time_limit_s']-(time.perf_counter()-started)),max_runs=q['max_iterations'])
        try:
            path,runs=finder.find_path(grid.node(*s),grid.node(*target),grid)
            meta['expanded_states']=runs
            if path:paths=[[a]+[pos((n.x,n.y,n.z)) for n in path]+[b]];meta['termination']='exact_grid_goal'
        except (ExecutionTimeException,ExecutionRunsException) as ex:
            meta['termination']='budget_exhausted';meta['message']=str(ex);meta['expanded_states']=finder.runs
            meta['budget_reason']='time_limit' if isinstance(ex,ExecutionTimeException) else 'iteration_limit'
    else:
        # Port of upstream Lazy Theta*: assume grandparent visibility on discovery,
        # verify once on pop, repair using a visible closed neighbor when required.
        moves=[v for v in itertools.product((-1,0,1),repeat=3) if v!=(0,0,0)]
        def neighbors(v):
            for d in moves:
                w=tuple(x+y for x,y in zip(v,d))
                if free(w):yield w
        g={s:0.};parent={s:None};closed=set();serial=itertools.count()
        heap=[(dist(pos(s),pos(target)),next(serial),0.,s)];los=0
        while heap:
            check()
            if meta['expanded_states']>=q['max_iterations'] or time.perf_counter()-started>=q['time_limit_s']:
                meta['budget_reason']='iteration_limit' if meta['expanded_states']>=q['max_iterations'] else 'time_limit'
                meta['termination']='budget_exhausted';break
            _,_,old,current=heapq.heappop(heap)
            if current in closed or abs(old-g.get(current,float('inf')))>1e-8:continue
            par=parent[current]
            if par is not None:
                los+=1
                if not visible(pos(par),pos(current),boxes):
                    candidates=[]
                    for nb in neighbors(current):
                        if nb in closed:
                            los+=1
                            if visible(pos(nb),pos(current),boxes):candidates.append((g[nb]+dist(pos(nb),pos(current)),nb))
                    if not candidates:
                        # Upstream leaves the invalid parent unchanged here; reject it.
                        g[current]=float('inf');parent[current]=None;continue
                    g[current],parent[current]=min(candidates)
            meta['expanded_states']+=1
            if current==target:
                route=[];node=current
                while node is not None:route.append(pos(node));node=parent[node]
                paths=[[a]+list(reversed(route))+[b]];meta['termination']='exact_grid_goal';break
            closed.add(current)
            for nb in neighbors(current):
                if nb in closed:continue
                par=parent[current]
                cost=g[par]+dist(pos(par),pos(nb)) if par is not None else float('inf')
                direct=g[current]+dist(pos(current),pos(nb))
                if direct<cost:cost=direct;par=current
                if cost<g.get(nb,float('inf')):
                    g[nb]=cost;parent[nb]=par
                    heapq.heappush(heap,(cost+dist(pos(nb),pos(target)),next(serial),cost,nb))
        meta['line_of_sight_checks']=los
    meta['raw_paths']=paths;meta['backend_elapsed_s']=time.perf_counter()-started
    return paths,meta
