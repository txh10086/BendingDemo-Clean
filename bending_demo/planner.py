"""Tube geometry validation and planner dispatch. Python 3.10+.

The CSV is an explicitly defined intermediate YBC representation, not a vendor
protocol. Finished-tube collision uses the shared solid-geometry interface.
"""
from __future__ import annotations
import hashlib
import heapq
import itertools
import json
import math
import time
from planning_control import profiled,timed
import runtime_build  # Capture identity when the planner is loaded, not at export.

EPS = 1e-8
AXES = [(1.,0.,0.),(-1.,0.,0.),(0.,1.,0.),(0.,-1.,0.),(0.,0.,1.),(0.,0.,-1.)]
PROFILE = {
    "manufacturer": "奥美森智能装备股份有限公司",
    "agreement_model": "TCBM12-RL2-6000-S", "quotation_model": "TCEM12-RL1(6000A)",
    "diameter_mm": [8,12], "wall_mm": [0.5,2], "radius_mm": [15,80],
    "max_workpiece_mm": 1600, "feed_stroke_mm": 1000,
    "single_cut_mm": [100,700], "rotation_deg": [-360,360], "max_bend_deg": 190,
    "mode": "无芯弯、升降式左右双模位", "online_software": "用户已确认包含；原协议记为选配",
    "installed_die_radii_mm": {"8":25,"10":20,"12":40},
    "installed_die_source": "用户2026-11-11确认，按管子中心线计", "machine_envelope": None,
    "vendor_protocol": None, "source": "用户提供技术协议(1)(2)(3)，弯管结构参数与12.6条",
}

def add(a,b): return tuple(x+y for x,y in zip(a,b))
def sub(a,b): return tuple(x-y for x,y in zip(a,b))
def mul(a,k): return tuple(x*k for x in a)
def dot(a,b): return sum(x*y for x,y in zip(a,b))
def cross(a,b): return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])
def norm(a): return math.sqrt(dot(a,a))
def dist(a,b): return norm(sub(a,b))
def unit(a):
    n=norm(a)
    if n<EPS: raise ValueError("方向向量不能为零")
    return mul(a,1/n)
def angle(a,b): return math.acos(max(-1,min(1,dot(unit(a),unit(b)))))
def rotate(v,n,t):
    return add(add(mul(v,math.cos(t)),mul(cross(n,v),math.sin(t))),mul(n,dot(n,v)*(1-math.cos(t))))
def initial_normal(t):
    ref=(0.,0.,1.) if abs(t[2])<0.95 else (0.,1.,0.)
    return unit(sub(ref,mul(t,dot(ref,t))))
def signed_angle(a,b,axis): return math.atan2(dot(axis,cross(a,b)),dot(a,b))

class InputError(ValueError): pass
class GeometryError(ValueError):
    def __init__(self,code,detail): super().__init__(detail); self.code=code

def number(x,name,lo=None,hi=None):
    if isinstance(x,bool) or not isinstance(x,(float,int)) or not math.isfinite(x):
        raise InputError(f"{name}必须为有限数值")
    x=float(x)
    if lo is not None and x<lo-EPS or hi is not None and x>hi+EPS:
        raise InputError(f"{name}需在 {lo} 至 {hi} 范围内")
    return x

def vector(v,name):
    if not isinstance(v,(list,tuple)) or len(v)!=3: raise InputError(f"{name}需包含三个数值")
    return tuple(number(x,name,-10000,10000) for x in v)

def validate(raw):
    if not isinstance(raw,dict): raise InputError("输入必须是JSON对象")
    s=vector(raw.get("start"),"起点"); e=vector(raw.get("end"),"终点")
    if dist(s,e)<EPS: raise InputError("起点与终点不能重合")
    try: ds=unit(vector(raw.get("start_direction",[1,0,0]),"起点方向")); de=unit(vector(raw.get("end_direction",[1,0,0]),"终点方向"))
    except ValueError as ex: raise InputError(str(ex)) from ex
    d=number(raw.get("diameter_mm",8),"管径",0.1,1000)
    wall=number(raw.get("wall_mm",1),"壁厚",0.01,500)
    if 2*wall>=d: raise InputError("壁厚必须小于管径的一半")
    r=number(raw.get("radius_mm",30),"中心线弯曲半径",0.1,10000)
    if r<=d/2: raise InputError("中心线弯曲半径必须大于管材外半径")
    from bend_dies import check_profile
    check_profile(raw.get('bend_die_profile'),d,r)
    lm=number(raw.get("min_straight_mm",30),"最小直线段",0,300)
    clearance=number(raw.get("clearance_mm",1),"管外壁安全间距",0,100)
    scene_data=None;cloud_ref=None;extras=[]
    if raw.get('point_cloud') is not None:
        if raw.get('scene') is not None: raise InputError('点云与参数化设备场景不能同时作为基础场景')
        from point_cloud import resolve
        cloud_ref,cloud_obstacle=resolve(raw['point_cloud'])
        extras=raw.get('extra_obstacles',[])
        if not isinstance(extras,list) or len(extras)>24: raise InputError('点云场景最多支持24个附加障碍物')
        surroundings=cloud_obstacle.pop('surroundings',None)
        obs=[cloud_obstacle]+([surroundings] if surroundings else [])+extras
        if 'obstacles' in raw:
            from point_cloud import digest
            if digest(raw['obstacles'])!=digest(obs): raise InputError('点云碰撞体由原始资源生成；请通过extra_obstacles添加障碍物')
    elif raw.get('scene') is not None:
        from scenes import build_scene
        try:scene_data=build_scene(raw['scene'])['model']
        except ValueError as ex:raise InputError(str(ex)) from ex
        extras=raw.get('extra_obstacles',[])
        if not isinstance(extras,list) or len(extras)>24:raise InputError('场景最多支持24个附加障碍物')
        obs=scene_data['obstacles']+extras
        previous_hash=raw.get('scene_geometry_sha256')
        if previous_hash is not None and previous_hash!=scene_data['geometry_sha256']:
            raise InputError('场景模型已变更，请重新载入场景后计算')
    else:obs=raw.get("obstacles",[])
    if not isinstance(obs,list) or len(obs)>96: raise InputError("最多支持96个障碍物，可附带圆柱或封闭网格几何")
    from solid_geometry import explicit_obstacle
    boxes=[]
    for i,o in enumerate(obs):
        if not isinstance(o,dict): raise InputError("障碍物需包含min和max坐标")
        lo=vector(o.get("min"),f"障碍物{i+1}最小坐标"); hi=vector(o.get("max"),f"障碍物{i+1}最大坐标")
        if any(a>=b for a,b in zip(lo,hi)): raise InputError("障碍物各轴min必须小于max")
        box={"id":str(o.get("id",f"O{i+1}"))[:80],"min":lo,"max":hi}
        # Scene bodies are reconstructed from their authored parts below.
        # Only external obstacles may supply their own replacement geometry.
        boxes.append(explicit_obstacle(box,o) if not scene_data or i>=len(scene_data['obstacles']) else box)
    if scene_data:
        from solid_geometry import scene_obstacles
        boxes=scene_obstacles(boxes[:len(scene_data['obstacles'])],scene_data)+boxes[len(scene_data['obstacles']):]
    p={"start":s,"end":e,"start_direction":ds,"end_direction":de,"diameter_mm":d,
       "wall_mm":wall,"radius_mm":r,"min_straight_mm":lm,"clearance_mm":clearance,"obstacles":boxes}
    if 'pipe_clearance_mm' in raw:
        p['pipe_clearance_mm']=number(raw['pipe_clearance_mm'],'管与管外壁间隙',0,100)
    if raw.get('bend_die_profile') is not None:p['bend_die_profile']=raw['bend_die_profile']
    if cloud_ref:
        p.update(point_cloud=cloud_ref,extra_obstacles=boxes[-len(extras):] if extras else [])
    if scene_data:
        # A result.input can be replayed, but caller-supplied replacement envelopes
        # cannot silently remove a rendered assembly component from collision tests.
        if 'obstacles' in raw:
            supplied=raw['obstacles']
            if not isinstance(supplied,list) or len(supplied)!=len(boxes) or any(
                not isinstance(a,dict) or any(abs(x-y)>1e-5 for x,y in zip(vector(a.get('min'),'场景包络'),b['min'])) or
                any(abs(x-y)>1e-5 for x,y in zip(vector(a.get('max'),'场景包络'),b['max']))
                for a,b in zip(supplied,boxes)):
                raise InputError('装配包络由场景参数生成；请通过extra_obstacles添加障碍物')
        p.update(scene=scene_data['scene'],scene_geometry_sha256=scene_data['geometry_sha256'],
                 extra_obstacles=boxes[-len(extras):] if extras else [])
    limits=raw.get("machine_limits",{})
    if not isinstance(limits,dict):raise InputError("machine_limits必须为对象")
    p["machine_limits"]={k:number(v,k,0.01,100000) for k,v in limits.items() if k in ["max_feed_mm","max_length_mm","min_cut_mm","single_cut_mm","min_radius_mm","max_bend_deg"]}
    if 'capsules' in raw:
        from collision import capsule
        items=raw['capsules']
        if not isinstance(items,list) or len(items)>12000:raise InputError('胶囊障碍数量需在0至12000之间')
        p['capsules']=[capsule(vector(c['a'],'管障碍起点'),vector(c['b'],'管障碍终点'),
                              number(c['radius'],'管障碍半径',.01,1000),str(c.get('id','tube'))) for c in items]
    if 'end_straight_mm' in raw:
        values=raw['end_straight_mm']
        if not isinstance(values,(list,tuple)) or len(values)!=2:raise InputError('end_straight_mm需为两个数值')
        p['end_straight_mm']=[number(v,'端部净直段',0,1000) for v in values]
    if r<p["machine_limits"].get("min_radius_mm",0)-EPS:raise InputError("半径小于可选工艺约束的最小半径")
    if raw.get("centerline") is not None:
        ps=raw["centerline"]
        if not isinstance(ps,list) or not 2<=len(ps)<=40: raise InputError("指定中心线需为2至40个理论折点")
        p["centerline"]=[vector(v,"中心线坐标") for v in ps]
        if dist(p["centerline"][0],s)>EPS or dist(p["centerline"][-1],e)>EPS:
            raise InputError("指定中心线首尾必须等于起终点")
    from evaluation import equipment_reference
    reference_boxes=boxes
    if not scene_data and raw.get('equipment_reference') is not None:
        supplied=raw['equipment_reference']
        if not isinstance(supplied,dict) or not isinstance(supplied.get('boxes'),list) or not 1<=len(supplied['boxes'])<=96:
            raise InputError('设备评价基准需含1至96个包络')
        reference_boxes=[]
        for item in supplied['boxes']:
            if not isinstance(item,dict):raise InputError('设备评价包络需为对象')
            lo=vector(item.get('min'),'设备评价包络');hi=vector(item.get('max'),'设备评价包络')
            if any(a>=b for a,b in zip(lo,hi)):raise InputError('设备评价包络尺寸错误')
            reference_boxes.append(explicit_obstacle(dict(id=str(item.get('id','equipment')),min=lo,max=hi),item))
    p['equipment_reference']=equipment_reference(scene_data,reference_boxes)
    if 'search_reference' in raw:
        ref=raw['search_reference']
        if not isinstance(ref,dict) or set(ref)-{'length_mm','count_scale','method'}:
            raise InputError('搜索评价基准需含 length_mm 和 count_scale')
        p['search_reference']={'length_mm':number(ref.get('length_mm'),'基准长度',1e-9,1e9),
            'count_scale':number(ref.get('count_scale'),'基准数量',1,10000),
            'method':str(ref.get('method','explicit search reference'))[:120]}
    # Keep the requested routing contract when saved geometry is independently
    # revalidated, not only while candidates are generated by solve().
    p['algorithm']=raw.get('algorithm','auto')
    style=raw.get('routing_style','algorithm_default')
    if style not in ('algorithm_default','equipment_axes_90deg'):
        raise InputError('未知走管形式')
    p['routing_style']=style
    if 'local_spatial_bends' in raw:
        value=raw['local_spatial_bends']
        if not isinstance(value,bool):raise InputError('local_spatial_bends必须为布尔值')
        if value and style!='equipment_axes_90deg':raise InputError('局部空间转接仅用于轴向走管')
        p['local_spatial_bends']=value
    from solid_geometry import summary
    p['collision_geometry']=summary(boxes)
    return p

def expanded(box,pad):
    out={"min":tuple(v-pad for v in box["min"]),"max":tuple(v+pad for v in box["max"])}
    if box.get('geometry'):
        out.update(geometry=box['geometry'],_padding_mm=box.get('_padding_mm',0)+pad)
    return out

def segment_hits_box(a,b,box):
    """AABB broad phase, then the attached solid; tangency is collision."""
    low,high=0.,1.
    for i in range(3):
        v=b[i]-a[i]
        if abs(v)<EPS:
            if a[i]<box["min"][i] or a[i]>box["max"][i]: return False
        else:
            t1=(box["min"][i]-a[i])/v; t2=(box["max"][i]-a[i])/v
            low=max(low,min(t1,t2)); high=min(high,max(t1,t2))
            if low>high: return False
    if box.get('geometry'):
        from solid_geometry import segment_distance as solid_distance
        return solid_distance(a,b,box['geometry'])<=box.get('_padding_mm',0)+EPS
    return True

def segment_distance(a,b,c,d):
    """Minimum distance between two finite segments, with degenerate handling."""
    u=sub(b,a); v=sub(d,c); w=sub(a,c); aa=dot(u,u); bb=dot(u,v); cc=dot(v,v); dd=dot(u,w); ee=dot(v,w)
    if aa<EPS and cc<EPS:return dist(a,c)
    if aa<EPS:return dist(a,add(c,mul(v,max(0,min(1,ee/cc)))))
    if cc<EPS:return dist(add(a,mul(u,max(0,min(1,-dd/aa)))),c)
    den=aa*cc-bb*bb
    ss=max(0,min(1,(bb*ee-cc*dd)/den)) if den>EPS else 0.
    tt=(bb*ss+ee)/cc
    if tt<0: tt=0.; ss=max(0,min(1,-dd/aa))
    elif tt>1: tt=1.; ss=max(0,min(1,(bb-dd)/aa))
    return dist(add(a,mul(u,ss)),add(c,mul(v,tt)))

def simplify(points):
    out=[]
    for p in points:
        p=tuple(p)
        if out and dist(out[-1],p)<EPS:continue
        while len(out)>1:
            u=sub(out[-1],out[-2]);v=sub(p,out[-1])
            if norm(cross(u,v))<=EPS*norm(u)*norm(v) and dot(u,v)>0:out.pop()
            else:break
        out.append(p)
    return out

def axis_aligned_path(points):
    """Straight runs follow the equipment X/Y/Z axes; arcs are checked separately."""
    return all(sum(abs(y-x)>EPS for x,y in zip(a,b))<=1 for a,b in zip(points,points[1:]))

@timed('manufacturing_validation')
def fillet(points,p):
    from planning_control import check,count
    check()
    from bend_dies import check_profile
    check_profile(p.get('bend_die_profile'),p['diameter_mm'],p['radius_mm'])
    count('manufacturing_checks')
    ps=simplify(points)
    if len(ps)<2:raise GeometryError("EMPTY_PATH","中心线长度为零")
    from local_spatial import enabled,inspect
    local=inspect(ps,p) if enabled(p) else None
    if p.get('algorithm')=='templates' and not axis_aligned_path(ps) and not local:
        raise GeometryError('TEMPLATE_ORTHOGONAL','仅模板枚举要求直段沿设备 X/Y/Z 轴，不能使用斜向直段')
    if p.get('routing_style')=='equipment_axes_90deg' and not axis_aligned_path(ps) and not local:
        raise GeometryError('EXPERIMENT_ORTHOGONAL','本试验要求直段沿设备 X/Y/Z 轴及90度弯管')
    dirs=[unit(sub(b,a)) for a,b in zip(ps,ps[1:])]
    if angle(dirs[0],p["start_direction"])>1e-6 or angle(dirs[-1],p["end_direction"])>1e-6:
        raise GeometryError("END_DIRECTION","端点切向不满足输入方向")
    r=p["radius_mm"]; lm=p["min_straight_mm"]; trims=[0.]*len(ps); bends=[]
    for i in range(1,len(ps)-1):
        theta=angle(dirs[i-1],dirs[i])
        if theta>math.pi-1e-5:raise GeometryError("UTURN","单个折点不能直接掉头，应使用两个圆弧")
        if math.degrees(theta)>p["machine_limits"].get("max_bend_deg",180)+EPS:raise GeometryError("BEND_LIMIT","弯角超过可选约束")
        if theta<EPS:continue
        tr=r*math.tan(theta/2); trims[i]=tr
        a=sub(ps[i],mul(dirs[i-1],tr)); b=add(ps[i],mul(dirs[i],tr))
        n=unit(cross(dirs[i-1],dirs[i])); center=add(a,mul(cross(n,dirs[i-1]),r))
        bends.append({"vertex":ps[i],"start":a,"end":b,"center":center,"normal":n,"angle_rad":theta,"radius_mm":r,"in_direction":dirs[i-1],"out_direction":dirs[i]})
    feeds=[]
    for i,(a,b) in enumerate(zip(ps,ps[1:])):
        f=dist(a,b)-trims[i]-trims[i+1]
        required=lm
        if i==0:required=max(required,p.get('end_straight_mm',[0,0])[0])
        if i==len(ps)-2:required=max(required,p.get('end_straight_mm',[0,0])[1])
        if f<required-EPS:raise GeometryError("SHORT_STRAIGHT",f"第{i+1}段净直线长度小于{required:g} mm")
        if f<lm-EPS:raise GeometryError("SHORT_STRAIGHT",f"第{i+1}段圆弧切除后仅余{f:.3f} mm，小于{lm:g} mm")
        if f>p["machine_limits"].get("max_feed_mm",float("inf"))+EPS:raise GeometryError("FEED_STROKE",f"第{i+1}段送料超过可选行程约束")
        feeds.append(max(0.,f))
    length=sum(feeds)+sum(r*b["angle_rad"] for b in bends)
    if length>p["machine_limits"].get("max_length_mm",float("inf"))+EPS:raise GeometryError("WORKPIECE_LENGTH","展开长度超过可选长度约束")
    if length<p["machine_limits"].get("min_cut_mm",0)-EPS:raise GeometryError("CUT_MIN","展开长度小于可选切割约束")
    # Sagitta <= 0.01 mm. Expanding each box by this error bounds the entire arc.
    sag=0.01; max_step=min(math.radians(5),2*math.acos(1-sag/r))
    sampled=[ps[0]]; groups=[]
    def append_sample(point,primitive):
        if dist(point,sampled[-1])>EPS:
            sampled.append(point);groups.append(primitive)
    for i,b in enumerate(bends):
        append_sample(b["start"],2*i)
        k=max(2,math.ceil(b["angle_rad"]/max_step))
        rv=sub(b["start"],b["center"])
        for j in range(1,k+1):append_sample(add(b["center"],rotate(rv,b["normal"],b["angle_rad"]*j/k)),2*i+1)
    append_sample(ps[-1],2*len(bends))
    chord_errors=None
    if 'pipe_clearance_mm' in p or lm==0:
        # Straights have zero approximation error. The circular chord sagitta
        # is h²/(R+sqrt(R²-h²)), where h is half the chord length.
        chord_errors=[]
        for a,b,group in zip(sampled[:-1],sampled[1:],groups,strict=True):
            half_squared=(dist(a,b)/2)**2 if group%2 else 0.
            chord_errors.append(half_squared/(r+math.sqrt(max(0.,r*r-half_squared))))
    pad=p["diameter_mm"]/2+p["clearance_mm"]+sag
    route_lo=[min(v[k] for v in sampled) for k in range(3)]
    route_hi=[max(v[k] for v in sampled) for k in range(3)]
    from collision import environment
    env=p.get('_prepared_collision')
    if env is None:env=environment(p,pad)
    for obstacle_index,ex in enumerate(env):
        check()
        if any(route_hi[k]<ex['min'][k] or route_lo[k]>ex['max'][k] for k in range(3)):continue
        from collision import contact_allows
        contacts=p.get('_contacts',[])
        scan=ex['id']=='point-cloud/body' and any(c.get('scan_contact_region') for c in contacts)
        if scan:
            from point_cloud_contact import terminal_scan_contacts,segment_outside_distance
            sockets=terminal_scan_contacts(sampled,contacts,bends)
        for i,(a,b) in enumerate(zip(sampled,sampled[1:])):
            if not segment_hits_box(a,b,ex):continue
            if scan:
                if groups[i]%2==0 and i in sockets:
                    distance=segment_outside_distance(a,b,ex,sockets[i])
                    if distance is None or distance>ex['_padding_mm']+EPS:continue
                    if chord_errors is not None and distance+EPS>=p['diameter_mm']/2+p['clearance_mm']:continue
            elif contact_allows(a,b,ex,contacts):
                continue
            if chord_errors is not None:
                from collision import segment_box_distance
                required=p['diameter_mm']/2+p['clearance_mm']+chord_errors[i]
                if segment_box_distance(a,b,p['obstacles'][obstacle_index])+EPS>=required:continue
            raise GeometryError("OBSTACLE_COLLISION",f"管外壁及安全间距与障碍物{ex['id']}相交")
    if p.get('capsules'):
        from collision import CollisionList,clear_segment
        capsule_env=CollisionList([],env.capsules)
        for i,(a,b) in enumerate(zip(sampled,sampled[1:])):
            if clear_segment(a,b,capsule_env):continue
            if chord_errors is not None:
                required=p['diameter_mm']/2+p.get('pipe_clearance_mm',p['clearance_mm'])+chord_errors[i]
                if all(segment_distance(a,b,c['a'],c['b'])+EPS>=required+c['radius'] for c in p['capsules']):continue
            raise GeometryError("TUBE_COLLISION","管件与已规划管路的间距不足")
    # Non-local centerline sections must not approach within one tube diameter.
    cumulative=[0.]
    for a,b in zip(sampled,sampled[1:]):cumulative.append(cumulative[-1]+dist(a,b))
    threshold=p["diameter_mm"]+2*sag
    segment_bounds=[([min(a[k],b[k]) for k in range(3)],[max(a[k],b[k]) for k in range(3)])
                    for a,b in zip(sampled,sampled[1:])]
    primitives={}
    for i,g in enumerate(groups):primitives.setdefault(g,[]).append(i)
    primitive_bounds={g:([min(segment_bounds[i][0][k] for i in ids) for k in range(3)],
                         [max(segment_bounds[i][1][k] for i in ids) for k in range(3)]) for g,ids in primitives.items()}
    for ga,gb in itertools.combinations(primitives,2):
        check()
        # One bounded circular arc and its tangent line are local sweep pieces.
        if abs(ga-gb)<=1:continue
        alo,ahi=primitive_bounds[ga];blo,bhi=primitive_bounds[gb]
        if any(ahi[k]+threshold+EPS<blo[k] or bhi[k]+threshold+EPS<alo[k] for k in range(3)):continue
        for i in primitives[ga]:
            ilo,ihi=segment_bounds[i]
            for j in primitives[gb]:
                if j<i+2 or cumulative[j]-cumulative[i+1]<threshold*1.1:continue
                jlo,jhi=segment_bounds[j]
                if any(ihi[k]+threshold+EPS<jlo[k] or jhi[k]+threshold+EPS<ilo[k] for k in range(3)):continue
                required=threshold if chord_errors is None else p["diameter_mm"]+chord_errors[i]+chord_errors[j]
                if segment_distance(sampled[i],sampled[i+1],sampled[j],sampled[j+1])<required-EPS:
                    raise GeometryError("SELF_COLLISION","非相邻管段发生自干涉")
    n=initial_normal(dirs[0]); rows=[]
    for i,b in enumerate(bends):
        theta=b["angle_rad"]; ni=b["normal"]; t=b["in_direction"]
        bl=signed_angle(n,ni,t); br=signed_angle(n,mul(ni,-1),t)
        side="L" if abs(bl)<=abs(br)+EPS else "R"
        roll=bl if side=="L" else br; sign=1 if side=="L" else -1
        n=mul(ni,sign)
        rows.append({"step":i+1,"kind":"BEND","Y_mm":feeds[i],"B_deg":math.degrees(roll),"C_deg":math.degrees(theta)*sign,"R_mm":r,"bend_dir":side})
    tail=feeds[-1]
    rows.append({"step":len(rows)+1,"kind":"TAIL","Y_mm":tail,"B_deg":0.,"C_deg":0.,"R_mm":0.,"bend_dir":""})
    end,tangent=reconstruct(rows,ps[0],dirs[0])
    error=dist(end,ps[-1]); direction_error=math.degrees(angle(tangent,dirs[-1]))
    if error>1e-6 or direction_error>1e-4:raise GeometryError("ROUNDTRIP","YBC重建与中心线不一致")
    rot=sum(abs(row["B_deg"]) for row in rows); turns=sum(abs(row["C_deg"]) for row in rows)
    score=length+30*len(bends)+0.1*rot+0.05*turns
    return {"vertices":ps,"points":sampled,"sampling_sagitta_mm":sag if bends else 0.,"bends":bends,"rows":rows,"developed_length_mm":length,"bend_count":len(bends),"score":score,
            **({'chord_error_bounds_mm':chord_errors} if chord_errors is not None else {}),
            **({'local_spatial_transition':local} if local else {}),
            "roundtrip_position_error_mm":error,"roundtrip_direction_error_deg":direction_error,
            "checks":{"endpoint_tangents":"PASS","radius_and_straight":"PASS","finished_tube_obstacles":"PASS","self_interference":"PASS","axis_ranges":"PASS","ybc_roundtrip":"PASS"},
            "cut_status":("NOT_CONFIGURED" if "single_cut_mm" not in p["machine_limits"] else "SINGLE_CUT_RANGE" if length<=p["machine_limits"]["single_cut_mm"]+EPS else "MULTI_FEED_CUT_NEEDS_CONFIRMATION")}

def reconstruct(rows,start,start_direction):
    q=tuple(start);t=unit(start_direction);n=initial_normal(t)
    for row in rows:
        q=add(q,mul(t,row["Y_mm"]))
        n=rotate(n,t,math.radians(row["B_deg"]))
        c=math.radians(row["C_deg"])
        if abs(c)>EPS:
            sign=1 if c>0 else -1
            center=add(q,mul(cross(n,t),row["R_mm"]*sign))
            q=add(center,rotate(sub(q,center),n,c));t=rotate(t,n,c)
    return q,t

def template_paths(p):
    from planning_control import check
    s,e=p["start"],p["end"];ds,de=p["start_direction"],p["end_direction"]
    r,lm=p["radius_mm"],p["min_straight_mm"]
    # Explicit template mode has a hard axial contract. Auto and SLSQP also use
    # this seed generator and retain their existing freeform spatial candidates.
    orthogonal_only=p.get('algorithm','templates')=='templates'
    if orthogonal_only and any(min(dist(d,axis) for axis in AXES)>EPS for d in (ds,de)):return
    if not orthogonal_only or axis_aligned_path([s,e]):yield "直连",[s,e]
    for perm in itertools.permutations(range(3)):
        q=list(s);ps=[s]
        for a in perm:q=q.copy();q[a]=e[a];ps.append(tuple(q))
        yield "轴序模板",ps
    arms=sorted(set([r+lm,2*r+lm,max(r+lm,dist(s,e)/3)]))
    if not orthogonal_only:
        for start_arm,end_arm in itertools.product(arms,repeat=2):
            a=add(s,mul(ds,start_arm));b=sub(e,mul(de,end_arm))
            yield "空间双弯候选",[s,a,b,e]
    if dot(ds,de)>1-1e-8:
        # Two right-angle bends are useful only if the connecting straight also
        # follows an equipment axis, not a diagonal in a rotated plane.
        span=dot(sub(e,s),ds)
        end_min=p.get('end_straight_mm',[0,0])
        low=r+max(lm,end_min[0]);high=span-r-max(lm,end_min[1])
        if low<=high+EPS:
            for lead in (low,(low+high)/2,high):
                a=add(s,mul(ds,lead));b=sub(e,mul(de,span-lead))
                path=[s,a,b,e]
                if axis_aligned_path(path):yield "轴向双90度偏置模板",path
                elif not orthogonal_only:yield "空间双90度偏置候选",path
    for arm in arms:
        a=add(s,mul(ds,arm));b=sub(e,mul(de,arm))
        for perm in itertools.permutations(range(3)):
            q=list(a);ps=[s,a]
            for dim in perm:q=q.copy();q[dim]=b[dim];ps.append(tuple(q))
            yield "空间偏置模板",ps+[e]
        for dim in range(3):
            off=2*r+lm+p["diameter_mm"]/2+p["clearance_mm"]+1
            levels=[min(s[dim],e[dim])-off,max(s[dim],e[dim])+off]
            for ob in p["obstacles"]:levels += [ob["min"][dim]-off,ob["max"][dim]+off]
            for level in sorted(set(levels)):
                check()
                aa=list(a);bb=list(b);aa[dim]=level;bb[dim]=level
                for perm in itertools.permutations([x for x in range(3) if x!=dim]):
                    q=aa.copy();ps=[s,a,tuple(q)]
                    for k in perm:q=q.copy();q[k]=bb[k];ps.append(tuple(q))
                    yield "障碍绕行模板",ps+[b,e]

def astar_path(p,turn_cost=None,max_expansions=18000,time_limit_s=None,*,details=None):
    """Bounded orthogonal state search; retained two-value public return signature.

    An explicitly supplied turn_cost overrides the additive bend coefficient;
    otherwise the common final objective determines it. Full physical validation
    still gates incumbents.
    """
    from tube_astar import adaptive_search
    if turn_cost is not None:p={**p,'_bend_cost_override':number(turn_cost,'转弯代价',0,1000000)}
    if min(dist(p['start_direction'],x) for x in AXES)>EPS or min(dist(p['end_direction'],x) for x in AXES)>EPS:return None,0
    q={**p.get('planner_options',{}),'max_iterations':max_expansions,'time_limit_s':time_limit_s}
    path,meta=adaptive_search(p,q)
    if details is not None:details.update(meta)
    return path,meta['expanded_states']

@profiled
@timed('tube_solve')
def solve(raw,*,detailed_metrics=True,first_feasible=False,spatial_refinement=True):
    from algorithms import options,catalog,run
    t0=time.perf_counter();p=validate(raw);algorithm,opts=options(raw)
    p.update(algorithm=algorithm,planner_options=opts)
    from planning_control import check,scope,remaining,SearchStopped
    from evaluation import config,tube_metrics,reference,archive,rank
    evaluation=config(raw['evaluation']) if 'evaluation' in raw else None
    if evaluation:p['evaluation']=evaluation
    from collision import prepared
    geometry=prepared(p)
    seen=set();valid=[];rejections={};count=0
    def examine(label,path):
        nonlocal count
        check()
        ps=simplify(path);key=tuple(tuple(round(v,6) for v in q) for q in ps)
        if key in seen:return
        seen.add(key);count+=1
        try:
            from local_spatial import enabled
            if enabled(p) and 'centerline' not in p and not axis_aligned_path(ps):
                raise GeometryError('LOCAL_SPATIAL_SEED','局部空间转接必须由轴向管路中的连续小弯合并得到')
            out=fillet(ps,geometry);out["method"]=label;valid.append(out)
        except GeometryError as ex:
            v=rejections.setdefault(ex.code,{"count":0,"example":str(ex)});v["count"]+=1;return
        if 'centerline' in p:return
        from local_spatial import variants,improves,priority
        base=out;local_checks=0
        for _ in range(max(0,len(ps)-2)):
            best=base
            for local_path in variants(base['vertices'],p):
                check()
                if local_checks>=48:break
                key=tuple(tuple(round(v,6) for v in q) for q in local_path)
                if key in seen:continue
                seen.add(key);count+=1;local_checks+=1
                try:
                    candidate=fillet(local_path,geometry)
                    if improves(base,candidate):
                        candidate['method']=label+' + 局部小弯简化';valid.append(candidate)
                        if priority(candidate)<priority(best):best=candidate
                except GeometryError as ex:
                    v=rejections.setdefault(ex.code,{'count':0,'example':str(ex)});v['count']+=1
            if best is base or local_checks>=48:break
            base=best
    expansions=0
    execution={'requested_algorithm':algorithm,'actual_algorithm':algorithm,'source':next(x for x in catalog() if x['id']==algorithm),
               'options':opts,'fallback_used':False,'attempts':[],'postprocess':'fixed_radius_fillet'}
    available=remaining(opts['time_limit_s'])
    # One clock covers initialization, backend attempts and adaptation. Leave a
    # bounded share for candidate reporting and the network's full-seat checks.
    deadline=time.monotonic()+available*.9
    def left():return max(0.,deadline-time.monotonic())
    def backend(key,budget):
        nonlocal expansions
        execution['actual_algorithm']=key
        if algorithm=='auto':execution['fallback_used']=True
        q={**opts,'time_limit_s':max(.001,budget)}
        if key=='astar':
            details={};path,n=astar_path(p,max_expansions=q['max_iterations'],time_limit_s=q['time_limit_s'],details=details)
            expansions+=n;execution['attempts'].append(details)
            if path:examine('有界 A*',path)
        else:
            meta={}
            try:run(key,p,q,examine,execution=meta)
            finally:
                execution['attempts']+=meta.get('attempts',[])
                execution['actual_algorithm']=key
                for name in ('postprocess','worker_sha256','search_space'):
                    if name in meta:execution[name]=meta[name]
        execution['actual_algorithm']=key
    try:
        with scope(deadline=deadline):
            if "centerline" in p:
                examine("指定中心线",p["centerline"]);execution['actual_algorithm']='prescribed_centerline'
            elif algorithm in ('auto','templates'):
                started=time.perf_counter();generated=0;first_solution_ms=None;stop='templates_exhausted';budget_reason=None
                if algorithm=='templates' and any(min(dist(p[k],d) for d in AXES)>EPS for k in ('start_direction','end_direction')):
                    rejections['TEMPLATE_DIRECTION']={'count':1,'example':'仅模板枚举要求起终点切向沿设备 X/Y/Z 轴'}
                template_budget=left()*(.28 if algorithm=='auto' else .96)
                for label,path in template_paths(p):
                    elapsed=time.perf_counter()-started
                    if elapsed>=template_budget or generated>=opts['max_iterations']:
                        budget_reason='time_limit' if elapsed>=template_budget else 'iteration_limit'
                        stop='budget_exhausted';break
                    if first_feasible and valid and (len(valid)>=6 and generated>=48 or elapsed>=min(.08,available*.2)):
                        stop='feasible_portfolio';break
                    generated+=1;examine(label,path)
                    if valid and first_solution_ms is None:first_solution_ms=(time.perf_counter()-started)*1000
                execution['attempts'].append(dict(backend='local.templates',version='1.4',
                    routing_style='equipment_axes_90deg' if algorithm=='templates' else 'axial_and_spatial',termination=stop,
                    budget_reason=budget_reason,
                    generated_templates=generated,checked_candidates=count,valid_candidates=len(valid),
                    first_solution_ms=round(first_solution_ms,3) if first_solution_ms is not None else None,
                    backend_elapsed_s=time.perf_counter()-started,complete_enumeration=stop=='templates_exhausted'))
                execution['actual_algorithm']='templates'
                if not valid and algorithm=='auto':
                    axis=all(min(dist(p[k],d) for d in AXES)<EPS for k in ('start_direction','end_direction'))
                    if axis and left()>.01:backend('astar',left()*.58)
                    if not valid and left()>.025:
                        backend('rrt_connect',left()*.7)
            elif algorithm=='astar':
                if any(min(dist(p[k],d) for d in AXES)>EPS for k in ('start_direction','end_direction')):
                    raise InputError('当前有界A*只支持沿坐标轴的起终点切向')
                backend('astar',left()*.88)
            else:backend(algorithm,left()*.78)
            from tube_optimization import spatial_enabled,refine_spatial,refinement_key
            if valid and spatial_refinement and spatial_enabled(p) and left()>.005:
                seeds=sorted(valid,key=lambda c:refinement_key(c,p))[:2]
                runs=[];added=0;refine_deadline=min(deadline,time.monotonic()+.2)
                for index,seed in enumerate(seeds):
                    budget=max(0.,refine_deadline-time.monotonic())/(len(seeds)-index)
                    if budget<.003:break
                    candidates,meta=refine_spatial(seed,geometry,budget_s=budget)
                    count+=meta['checks'];runs.append(meta)
                    for candidate in candidates:
                        key=tuple(tuple(round(v,6) for v in q) for q in candidate['vertices'])
                        if key in seen:continue
                        seen.add(key);candidate['method']=seed['method']+' + 空间折点优化'
                        valid.append(candidate);added+=1
                execution['spatial_refinement']=dict(version='spatial-vertex-refinement/1.0',runs=runs,
                    improved_candidates=added,checks=sum(r['checks'] for r in runs))
    except SearchStopped as ex:
        if ex.reason=='cancelled':raise
        execution['attempts'].append(dict(backend='shared_budget',termination=ex.reason,budget_reason='time_limit',retained_candidates=len(valid)))
    execution['search_phase']='first_feasible' if first_feasible else 'refine'
    execution['spatial_refinement_enabled']=spatial_refinement
    from runtime_build import identity,provenance,HASHES
    execution['runtime']=identity()
    execution['adapter_sha256']=provenance(('planner.py','bend_dies.py','endpoint_geometry.py','axis_port_transition.py','local_spatial.py','algorithms.py','grid_planners.py','tube_lattice.py','tube_astar.py','graph_search.py','search_cost.py','tube_optimization.py','scenes.py','complex_scenes.py','collision.py','evaluation.py','planning_control.py'))
    execution['source_lock_sha256']=HASHES.get('sources.lock.json')
    execution['validation']='shared fillet / finished-tube collision / self-collision / YBC endpoint reconstruction'
    execution['search_time_note']='One cooperative tube deadline covers initialization, search and adaptation; final reporting and full-network validation are separately recorded.'
    if 'scene' in p:
        from scenes import build_scene
        from solid_geometry import display_model
        model=display_model(build_scene(p['scene'])['model'])
        execution['scene']={'id':p['scene']['id'],'geometry_sha256':model['geometry_sha256'],
                            'source':model['source'],'obstacle_envelopes':len(p['obstacles']),
                            'collision_model':p['collision_geometry']}
    valid.sort(key=lambda v:(round(v["score"],8),json.dumps(v["vertices"])))
    for i,v in enumerate(valid):v['id']=f'C{i+1:02d}'
    candidate_archive=[];ref=p.get('search_reference') or reference([[p['start'],p['end']]])
    clearance_done=set()
    if evaluation:
        for c in valid:c['metrics']=tube_metrics(c,p,evaluation)
        candidate_archive=archive(valid,evaluation,ref)
        if detailed_metrics:
            for c in candidate_archive:
                c['metrics']=tube_metrics(c,p,evaluation,clearance=True);clearance_done.add(id(c))
        valid=rank(valid,evaluation,ref)
    from route_candidates import diverse
    selected={id(c) for c in diverse(valid,8,2*p['radius_mm']+p['min_straight_mm'])}
    from local_spatial import enabled
    if enabled(p):
        strict=next((c for c in valid if axis_aligned_path(c['vertices'])),None)
        if strict is not None and id(strict) not in selected:
            if len(selected)>=8:selected.remove(next(id(c) for c in reversed(valid) if id(c) in selected))
            selected.add(id(strict))
    # Diversity chooses which routes survive; returned candidates retain the
    # objective order even when vacant slots are filled with similar routes.
    chosen=[c for c in valid if id(c) in selected]
    for i,v in enumerate(chosen):
        if id(v) not in clearance_done:v['metrics']=tube_metrics(v,p,evaluation,clearance=detailed_metrics)
    digest=hashlib.sha256(json.dumps(p,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
    return {"schema_version":"bending-demo/2.2","status":"GEOMETRY_VALID" if chosen else "NO_VALID_CANDIDATE",
            "input":p,"input_sha256":digest,"candidate_count":count,"valid_candidate_count":len(valid),"candidates":chosen,
            "rejections":rejections,"search_expansions":expansions,"execution":execution,"elapsed_ms":round((time.perf_counter()-t0)*1000,2),
            "evaluation_reference":ref,"candidate_archive":candidate_archive if evaluation else [],
            "machine_ready":False,"limits":["检查对象为成品管与输入的轴对齐长方体；尚无机头、夹具及逐步成形包络模型。",
            "Y为相邻圆弧间净直线送料，B为局部弯曲平面转角，C左正右负；末行TAIL为末端直线，需厂家确认转换口径。",
            "默认R30与直线段30 mm是可编辑算法样例；机型能力约束通过machine_limits独立选配。未模拟材料变形与回弹。",
            "候选模板与有界搜索不保证任意空间都能找到解，也不证明全局最优。"]}

def csv_program(candidate):
    import csv,io
    out=io.StringIO(newline="");w=csv.writer(out)
    w.writerow(["step","kind","Y_mm","B_deg","C_deg","R_mm","bend_dir"])
    for r in candidate["rows"]:w.writerow([r["step"],r["kind"],*[f"{r[k]:.8f}" for k in ["Y_mm","B_deg","C_deg","R_mm"]],r["bend_dir"]])
    return out.getvalue()

EXAMPLES = [
    {"name":"平面L形", "start":[0,0,0],"end":[240,160,0],"start_direction":[1,0,0],"end_direction":[0,1,0]},
    {"name":"平面Z形", "start":[0,0,0],"end":[450,160,0],"start_direction":[1,0,0],"end_direction":[1,0,0]},
    {"name":"空间偏置", "start":[0,0,0],"end":[420,180,140],"start_direction":[1,0,0],"end_direction":[0,0,1]},
    {"name":"障碍绕行", "start":[0,0,0],"end":[500,0,0],"start_direction":[1,0,0],"end_direction":[1,0,0],"obstacles":[{"id":"设备占位","min":[210,-50,-50],"max":[290,50,50]}]},
    {"name":"U形回转", "start":[0,0,0],"end":[0,220,0],"start_direction":[1,0,0],"end_direction":[-1,0,0]},
    {"name":"不可行示例", "start":[0,0,0],"end":[500,0,0],"start_direction":[1,0,0],"end_direction":[1,0,0],"obstacles":[{"id":"包围起点","min":[-30,-30,-30],"max":[30,30,30]}]},
    {"name":"A*绕行（限长650 mm）", "start":[0,0,0],"end":[500,0,0],"start_direction":[1,0,0],"end_direction":[1,0,0],"obstacles":[{"id":"设备占位","min":[210,-50,-50],"max":[290,50,50]}],"machine_limits":{"max_length_mm":650}},
]
for _e in EXAMPLES:
    _e.update({"diameter_mm":8,"wall_mm":1,"radius_mm":30,"min_straight_mm":30,"clearance_mm":10})
    _e.setdefault("obstacles",[])

# Each added scene selects its actual backend, rather than relying on auto fallback.
EXAMPLES[6]['algorithm']='astar'
_extra_algorithms=[
 ('rrt_connect','RRT-Connect · 三维绕障','两端随机树连接；固定种子7，记录3次采样尝试。'),
 ('rrt_star','RRT* · 绕障与重连','在相同障碍场景上，观察重连后的展开长度和弯曲次数。'),
 ('informed_rrt_star','Informed RRT* · 限长绕障','有初解后集中采样；检查650 mm长度限制。'),
 ('bit_star','BIT* · 批量采样绕障','调用OMPL原版BIT*，共用端点适配和几何检查。'),
 ('prm_star','PRM* · 概率路网','本次从头建网；不代表已测试跨任务路网复用。'),
 ('lazy_prm_star','Lazy PRM* · 延迟碰撞检查','在候选路线涉及相关边时进行碰撞检查。'),
 ('theta_star','Theta* · 三维斜向绕行','调用pathfinding3d的三维Theta*，网格步长20 mm。'),
 ('lazy_theta_star','Lazy Theta* · 延迟视线检查','开源C++核心逻辑的Python移植；改动与原始源码已保存。'),
 ('state_lattice','弯管基元 · 直段与R30圆弧','用NetworkX A*连接直段和90°圆弧基元，搜索时即检查局部管形。'),
 ('slsqp','SLSQP · 压缩模板路线','记录模板初值，再用SciPy SLSQP调整折点；保持R30并检查650 mm限长。'),
]
for _key,_name,_description in _extra_algorithms:
    _task={**EXAMPLES[3], 'name':_name,'description':_description,'algorithm':_key,
           'planner_options':{'seed':7,'time_limit_s':3,'max_iterations':6000,'grid_step_mm':20,'attempts':3}}
    if _key in ('informed_rrt_star','slsqp'):_task['machine_limits']={'max_length_mm':650}
    if _key=='state_lattice':_task['planner_options']['time_limit_s']=6
    EXAMPLES.append(_task)

from scenes import scene_examples
EXAMPLES.extend(scene_examples())
from network_baseline import single_preset, SELECTED
if SELECTED:
    EXAMPLES=[single_preset(task) for task in EXAMPLES]

if __name__=="__main__":
    import argparse
    from pathlib import Path
    ap=argparse.ArgumentParser(description="输入JSON，输出弯管几何规划结果")
    ap.add_argument("input",type=Path);ap.add_argument("--output",type=Path,required=True);args=ap.parse_args()
    result=solve(json.loads(args.input.read_text(encoding="utf-8-sig")))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(result["status"],result["valid_candidate_count"])
