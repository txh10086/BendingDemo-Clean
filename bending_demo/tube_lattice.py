"""Finite tube primitives with shared additive cost and bounded local A*.

The former NetworkX adapter is frozen in the 20260928 baseline. NetworkX
Dijkstra remains an independent oracle for tests of these materialized graphs.
"""
import math
import time
from graph_search import shortest_path
from search_cost import TubeCost

class LatticeGraph:
    def __init__(self,p,bounds=None):
        from algorithms import setup_space
        from collision import environment
        from planner import AXES,dist
        self.p=p;self.cost=TubeCost(p);self.target=('goal',)
        self.r=p['radius_mm'];self.lm=p['min_straight_mm']
        self.bounds=bounds or setup_space(p)[2]
        self.boxes=environment(p,p['diameter_mm']/2+p['clearance_mm']+.01)
        self.sd=min(range(6),key=lambda k:dist(AXES[k],p['start_direction']))
        self.ed=min(range(6),key=lambda k:dist(AXES[k],p['end_direction']))
        self.source=self.state(p['start'],self.sd,self.cost.initial_plane,False)

    @staticmethod
    def state(v,k,plane,bent):return tuple(round(c,9) for c in v)+(k,plane,bent)

    def heuristic(self,node):
        from planner import dist
        return 0. if node==self.target else self.cost.lower_bound(node[:3],node[3],self.ed)

    def within(self,pt):return all(self.bounds[0][k]<=pt[k]<=self.bounds[1][k] for k in range(3))

    def arc_clear(self,pt,d,nd,length):
        from planner import add,mul
        from collision import clear_segment
        r=self.r;start=add(pt,mul(d,length));center=add(start,mul(nd,r))
        steps=max(8,math.ceil((math.pi/2)/(2*math.acos(max(-1,1-.01/r)))))
        if not clear_segment(pt,start,self.boxes):return False
        previous=start
        for t in range(1,steps+1):
            point=add(center,add(mul(nd,-r*math.cos(t*math.pi/(2*steps))),mul(d,r*math.sin(t*math.pi/(2*steps)))))
            if not clear_segment(previous,point,self.boxes):return False
            previous=point
        return True

    def neighbours(self,node):
        from planner import AXES,dist,add,sub,mul,dot,EPS
        from collision import clear_segment
        if node==self.target:return
        pt=node[:3];direction,plane,bent=node[3:];d=AXES[direction];r=self.r;lm=self.lm
        delta=sub(self.p['end'],pt);tail=dot(delta,d)
        if direction==self.ed and tail>=lm-1e-7 and dist(add(pt,mul(d,tail)),self.p['end'])<1e-5:
            yield self.target,self.cost.length*tail,[],lambda:clear_segment(pt,self.p['end'],self.boxes)
        yield from self.goal_connectors(node)
        # Include residual lengths aligned with the continuous target. Fixed
        # increments alone cannot reach e.g. a 17.5 mm transverse offset when
        # R=5 and lm=2. Arc geometry/cost are unchanged for these variable leads.
        lengths={lm,lm+r,lm+2*r}
        projection=dot(delta,d)
        lengths.update(round(v,9) for v in (projection,projection-r,projection-2*r-lm) if v>=lm-1e-8)
        for length in sorted(lengths):
            end=add(pt,mul(d,length))
            if self.within(end):
                yield self.state(end,direction,plane,bent),self.cost.length*length,[],lambda a=pt,b=end:clear_segment(a,b,self.boxes)
            if self.p['machine_limits'].get('max_bend_deg',180)<90-EPS:continue
            for k,nd in enumerate(AXES):
                if k//2==direction//2:continue
                vertex=add(pt,mul(d,length+r));end=add(vertex,mul(nd,r))
                if not self.within(end):continue
                new_plane,penalty=self.cost.turn(direction,k,plane,bent)
                weight=self.cost.length*(length+r*math.pi/2)+penalty
                yield self.state(end,k,new_plane,True),weight,[vertex],lambda a=pt,u=d,v=nd,l=length:self.arc_clear(a,u,v,l)

    def goal_connectors(self,node):
        """Analytic one/two-turn continuous tails, charged like other primitives."""
        from planner import AXES,add,sub,mul,dot,dist,simplify,fillet,GeometryError
        pt=node[:3];direction,plane,bent=node[3:];d=AXES[direction];ed=AXES[self.ed]
        end=self.p['end'];delta=sub(end,pt);r=self.r;lm=self.lm;paths=[]
        if direction//2==self.ed//2:
            transverse=sub(delta,mul(d,dot(delta,d)))
            if sum(abs(v)>1e-6 for v in transverse)==1:
                span=dot(delta,d)
                leads=(r+lm,max(r+lm,span/2)) if direction==self.ed else (r+lm+max(0,span),)
                for lead in leads:
                    a=add(pt,mul(d,lead));paths.append([pt,a,add(a,transverse),end])
        else:
            a=add(pt,mul(d,dot(delta,d)));b=sub(end,mul(ed,dot(delta,ed)))
            paths.append([pt,a,b,end])
        for points in paths:
            points=simplify(points)
            if len(points)<3:continue
            dirs=[];lengths=[]
            for a,b in zip(points,points[1:]):
                v=sub(b,a);length=dist(a,b);axis=min(range(6),key=lambda k:dist(mul(AXES[k],length),v))
                if dist(mul(AXES[axis],length),v)>1e-6:break
                dirs.append(axis);lengths.append(length)
            else:
                if dirs[0]!=direction or dirs[-1]!=self.ed or any(a//2==b//2 for a,b in zip(dirs,dirs[1:])):continue
                if any(length-r*(int(i>0)+int(i<len(lengths)-1))<lm-1e-7 for i,length in enumerate(lengths)):continue
                if self.p['machine_limits'].get('max_bend_deg',180)<90:continue
                n=len(dirs)-1;cost=self.cost.length*(sum(lengths)+n*r*(math.pi/2-2));plane_=plane;bent_=bent
                for a,b in zip(dirs,dirs[1:]):
                    plane_,penalty=self.cost.turn(a,b,plane_,bent_);cost+=penalty;bent_=True
                local={**self.p,'start':pt,'start_direction':d,'end_straight_mm':[lm,self.p.get('end_straight_mm',[0,0])[1]]}
                def valid(points=points,local=local):
                    try:fillet(points,local);return True
                    except GeometryError:return False
                yield self.target,cost,points[1:-1],valid

    def vertices(self,chain):
        from planner import simplify
        return simplify([self.p['start']]+[v for _,data in chain for v in data]+[self.p['end']])

def lattice_search(p,q):
    from planner import AXES,dist,fillet,GeometryError,InputError
    started=time.perf_counter()
    if min(dist(p['start_direction'],d) for d in AXES)>1e-6 or min(dist(p['end_direction'],d) for d in AXES)>1e-6:
        raise InputError('当前90°弯管基元只支持沿坐标轴的起终点切向')
    graph=LatticeGraph(p)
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
    meta.update(model='straight + constant-radius 90-degree arcs',
        setup_ms=round(setup_ms,3),
        primitive_straights_mm=[graph.lm,graph.lm+graph.r,graph.lm+2*graph.r],
        continuous_goal_alignment=True,
        objective=graph.cost.describe(),raw_paths=[path] if path else [])
    return path,meta
