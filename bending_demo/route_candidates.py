"""Small deterministic route archive; retain quality plus different corridors."""
import math

def signature(candidate,scale):
    pts=candidate['vertices'];origin=pts[0];directions=[]
    for a,b in zip(pts,pts[1:]):
        d=[y-x for x,y in zip(a,b)];length=math.sqrt(sum(v*v for v in d))
        if length>1e-8:directions.append(tuple(round(v/length,1) for v in d))
    # Direction changes and extents distinguish detours without rewarding tiny
    # perturbations of the same route. This is a diversity heuristic, not homotopy.
    extents=tuple(round((f(p[k] for p in pts)-origin[k])/max(1.,scale)) for k in range(3) for f in (min,max))
    return tuple(directions),extents

def diverse(candidates,limit,scale):
    if len(candidates)<=1:return list(candidates)
    chosen=[];deferred=[];seen=set()
    for candidate in candidates:
        key=signature(candidate,scale)
        if key in seen:deferred.append(candidate)
        else:seen.add(key);chosen.append(candidate)
        if len(chosen)>=limit:return chosen
    return (chosen+deferred)[:limit]
