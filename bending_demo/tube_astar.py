"""Adaptive six-axis graph with nonnegative, exact filleted-length accounting."""
import math
import time
from graph_search import shortest_path
from search_cost import TubeCost, paid_straight, paid_position

class AdaptiveTubeGraph:
    def __init__(self,p,coords=None):
        from planner import AXES, dist
        from collision import environment
        self.p=p;self.cost=TubeCost(p);self.target=('goal',)
        self.radius=p['radius_mm'];self.run_min=2*self.radius+p['min_straight_mm']
        self.sd=min(range(6),key=lambda i:dist(p['start_direction'],AXES[i]))
        self.ed=min(range(6),key=lambda i:dist(p['end_direction'],AXES[i]))
        self.cap=max(self.run_min,self.radius+max(p.get('end_straight_mm',[0,0])))
        pad=p['diameter_mm']/2+p['clearance_mm']+self.radius+1
        self.coords=[]
        for k in range(3):
            s,e=p['start'][k],p['end'][k]
            vals={s,e,s+self.run_min,s-self.run_min,e+self.run_min,e-self.run_min,(s+e)/2}
            for ob in p['obstacles']:vals.update([ob['min'][k]-pad,ob['max'][k]+pad])
            self.coords.append(sorted(vals))
        if coords is not None:self.coords=coords
        si=tuple(self.coords[k].index(p['start'][k]) for k in range(3))
        self.ei=tuple(self.coords[k].index(p['end'][k]) for k in range(3))
        self.source=(si,self.sd,0.,self.cost.initial_plane,False)
        self.boxes=environment(p,p['diameter_mm']/2+p['clearance_mm']+.02)
        from graph_collision import checker
        self._clear_segment,self.collision_backend=checker(self.boxes)

    def position(self,ix):return tuple(self.coords[k][ix[k]] for k in range(3))

    def heuristic(self,state):
        from tube_bound import fast_bound
        return fast_bound(self,state)

    def neighbours(self,state):
        from planner import AXES,dist,EPS
        if state==self.target:return
        ix,d,run,plane,bent=state;pt=self.position(ix);p=self.p;r=self.radius
        required=max(p['min_straight_mm'],p.get('end_straight_mm',[0,0])[1])
        if ix==self.ei and d==self.ed and run>=r+required-EPS:
            tail=run-(r if bent else 0)-paid_straight(run,r,bent)
            yield self.target,self.cost.length*max(0.,tail),[],None
        for k in range(6):
            if k==(d^1) or (state==self.source and k!=self.sd):continue
            turn=k!=d
            minimum=self.run_min if bent else max(self.run_min,r+p.get('end_straight_mm',[0,0])[0])
            if turn and (run<minimum-EPS or p['machine_limits'].get('max_bend_deg',180)<90-EPS):continue
            dim=k//2;ni=list(ix);ni[dim]+=1 if k%2==0 else -1
            if not 0<=ni[dim]<len(self.coords[dim]):continue
            ni=tuple(ni);np=self.position(ni);length=dist(pt,np)
            if turn:
                new_plane,penalty=self.cost.turn(d,k,plane,bent)
                nr=length;new_bent=True
                weight=self.cost.length*(math.pi*r/2+paid_straight(nr,r,True))+penalty
            else:
                new_plane,new_bent=plane,bent;nr=run+length
                weight=self.cost.length*max(0.,paid_straight(nr,r,bent)-paid_straight(run,r,bent))
            ns=(ni,k,round(min(self.cap,nr),9),new_plane,new_bent)
            yield ns,weight,[np],lambda a=pt,b=np:self._clear_segment(a,b)

    def vertices(self,chain):
        from planner import simplify
        return simplify([self.p['start']]+[v for _,data in chain for v in data])

def adaptive_search(p,q):
    from planner import fillet,GeometryError
    started=time.perf_counter()
    graph=AdaptiveTubeGraph(p)
    setup_ms=(time.perf_counter()-started)*1000
    q=dict(q,_search_started=started,_history_labels=1)
    def accept(chain):
        try:fillet(graph.vertices(chain),p);return True
        except GeometryError:return False
    result,meta=shortest_path(graph.source,graph.target,graph.neighbours,graph.heuristic,q,accept)
    if result is None and meta['rejected_goals'] and time.perf_counter()-started<q['time_limit_s']*.8:
        previous=meta
        result,meta=shortest_path(graph.source,graph.target,graph.neighbours,graph.heuristic,
                                 {**q,'_history_labels':2},accept)
        meta['history_retry']=previous
    path=graph.vertices(result) if result is not None else None
    meta.update(model='adaptive six-axis, straight reserve + exact R arcs',
                setup_ms=round(setup_ms,3),collision_backend=graph.collision_backend,objective=graph.cost.describe(),raw_paths=[path] if path else [])
    return path,meta
