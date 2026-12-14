"""Finite layout proposals only; routing, budget and acceptance stay in solve_network.

The baseline preserves the previous enumeration. Feedback interleaves bounded
Sobol region samples and several routed coordinate neighbourhoods.
No optimizer calls another network solve; no learned model or global cache.
"""
from __future__ import annotations
from fitting_catalog import is_manufacturer
import itertools,json
from scipy.optimize import linear_sum_assignment
from fittings import instance,plug_for,digest
from planner import add,sub,mul,dist,dot,unit,EPS
from planning_control import check,timed,count

STRATEGIES={'baseline':'原有布局枚举','feedback':'管路反馈优化'}
VERSION='regional-sobol-feedback/5.1'

def placement_comparison(initial,selected):
    """Describe observed changes; this is not a causal claim about one move."""
    if not initial or not selected:return None
    before={f['id']:f for f in initial['fittings'] if f['kind']!='plug'}
    after={f['id']:f for f in selected['fittings'] if f['kind']!='plug'}
    rows=[]
    for id_ in sorted(before.keys()|after.keys()):
        a,b=before.get(id_),after.get(id_)
        same=a and b and a['kind']==b['kind'] and a['group']==b['group']
        delta=[round(y-x,6) for x,y in zip(a['center'],b['center'])] if same else None
        rows.append(dict(id=id_,kind=(b or a)['kind'],group=(b or a)['group'],
            before={k:a[k] for k in ('center','orientation')} if a else None,
            after={k:b[k] for k in ('center','orientation')} if b else None,
            delta_mm=delta,distance_mm=dist(a['center'],b['center']) if same else None,
            orientation_changed=a['orientation']!=b['orientation'] if same else None,
            locked=(b or a).get('locked',False),status='matched' if same else 'added' if not a else 'removed' if not b else 'replaced'))
    metrics={key:dict(before=initial['metrics'][key],after=selected['metrics'][key],
                     delta=selected['metrics'][key]-initial['metrics'][key])
             for key in ('connection_length_mm','length_mm','fitting_length_mm','bend_count','fitting_count','routing_fitting_count','port_elbow_count','connection_count')
             if key in initial['metrics'] and key in selected['metrics']}
    a,b=initial['evaluation']['score'],selected['evaluation']['score']
    return dict(basis='first_verified_network_in_this_run',initial_id=initial['id'],selected_id=selected['id'],
        initial_score=a,selected_score=b,score_improvement_pct=100*(a-b)/a if a else 0,
        moved_count=sum((r['distance_mm'] or 0)>1e-6 for r in rows),metrics=metrics,fittings=rows,
        note='比较本次首个完整解与当前方案；接法、孔位和管路也可能改变，不等于仅移动接头的独立收益。')

def signature(combo):
    # A symmetric rotation plus socket renumbering is the SAME physical layout.
    # Do not spend another network search merely to change tee port labels.
    fits=[f for l in combo for f in l['fittings']]
    ports={o['id']:json.dumps([f['id'],o['seat'],o['axis']]) for f in fits for o in f['ports']}
    solids=sorted((f['id'],f['kind'],sorted((o['min'],o['max']) for o in f['obstacles'])) for f in fits)
    edges=sorted(sorted(ports.get(v,v) for v in e) for l in combo for e in l['edges'])
    return digest([solids,edges])

def compact(combo):
    return [{'id':f['id'],'kind':f['kind'],'center':f['center'],'orientation':f['orientation'],
             'locked':f.get('locked',False),'mount':f.get('mount')} for l in combo for f in l['fittings'] if f['kind']!='plug']

def emit_trace(sink,event,combo=None,**fields):
    """Optional caller-owned diagnostics; no persistent/global trace state."""
    if sink is None:return
    if combo is not None:
        fields.setdefault('signature',signature(combo));fields['poses']=compact(combo)
    sink(dict(event=event,**fields))

def region_keys(combo):
    return tuple(sorted({(f['group'],l.get('mounting_zone','锁定布局')) for l in combo for f in l['fittings']
                         if f['kind']!='plug' and not f.get('mount')}))

def coverage(search,attempts,p=None):
    regions={}
    for zone in (p or {}).get('network_options',{}).get('mounting_zones',[]):
        for group in (p or {}).get('groups',{}):
            if zone['group'] in ('*',group):regions[group,zone['name']]=dict(group=group,zone=zone['name'],generated=0,tried=0,complete=0)
    for combo in getattr(search,'seeds',[]):
        for group,zone in region_keys(combo):
            row=regions.setdefault((group,zone),dict(group=group,zone=zone,generated=0,tried=0,complete=0))
            row['generated']+=1
    adapters={x['id']:dict(device_port=x['id'],mode=x['adapter'],tried=0,complete=0,orientations=[])
              for x in (p or {}).get('ports',[]) if x.get('adapter') in ('auto','required')}
    poses=set();positions=set();elbows=0;elbow_success=0
    for attempt in attempts:
        for group,zone in attempt.get('regions',[]):
            row=regions.setdefault((group,zone),dict(group=group,zone=zone,generated=0,tried=0,complete=0))
            row['tried']+=1;row['complete']+=attempt.get('score') is not None
        for f in attempt.get('poses',[]):
            poses.add((f['kind'],f['orientation']));positions.add(tuple(f['center']))
            if f.get('mount') and f['kind']=='elbow':
                row=adapters.setdefault(f['mount']['device_port'],dict(device_port=f['mount']['device_port'],mode='direct',tried=0,complete=0,orientations=[]));row['tried']+=1;row['complete']+=attempt.get('score') is not None
                if f['orientation'] not in row['orientations']:row['orientations'].append(f['orientation'])
        if any(f['kind']=='elbow' for f in attempt.get('poses',[])):
            elbows+=1;elbow_success+=attempt.get('score') is not None
    return dict(regions=list(regions.values()),seed_pool=getattr(search,'seed_count',0),attempted_layouts=len(attempts),
        distinct_positions=len(positions),distinct_kind_poses=len(poses),elbow_layouts_tried=elbows,elbow_layouts_complete=elbow_success,port_elbows=list(adapters.values()),
        global_optimality_proven=False,local_optimality_proven=False,
        interpretation='预算内找到的最好方案；区域计数仅指有限候选，不能代表连续空间覆盖率或最优性证明。')

@timed('port_adapters')
def adapter_layouts(layout,ports,p,catalogue,seen_direct=None):
    """Compare compact device elbows in the existing layout queue, not a solver.

    Keep every feasible orthogonal outlet, rather than the proxy's one winner.
    Required elbows are an explicit assembly constraint; automatic ones compete
    with direct tube connections. No extra network solve is introduced here.
    """
    from fittings import mounted_elbows,fitting_layout_valid,endpoint_map,check_topology
    if is_manufacturer(p.get('fitting_catalog')):
        from fitting_catalog import adapter_layouts as manufacturer_adapters
        return manufacturer_adapters(layout,ports,p,catalogue,seen_direct=seen_direct)
    if 'elbow' not in p['network_options']['allow_kinds'] or p['connections']:return []
    selected=[x for x in ports if x.get('adapter','direct') in ('auto','required')]
    if not selected:return []
    em=endpoint_map(p,layout['fittings']);choices=[]
    for port in selected:
        edge=next((e for e in layout['edges'] if port['id'] in e),None)
        if edge is None:continue
        target=em[edge[1] if edge[0]==port['id'] else edge[0]]
        options=[]
        for f in mounted_elbows(port,catalogue):
            check()
            if not fitting_layout_valid(layout['fittings']+[f],p):continue
            value=_cost(f['ports'][1],target,p)+_cost(target,f['ports'][1],p)-_cost(port,target,p)-_cost(target,port,p)
            options.append((value,f))
        options.sort(key=lambda x:(x[0],x[1]['orientation']))
        if not options and port.get('adapter')=='required':return []
        if options:choices.append((port,[f for _,f in options]))
    required=[fs for port,fs in choices if port.get('adapter')=='required']
    optional=[fs for port,fs in choices if port.get('adapter')!='required']
    bases=list(itertools.islice(itertools.product(*required),128)) if required else [()]
    variants=list(bases) if required else []
    # Interleave outlet directions so one device does not monopolise the queue.
    for direction in range(4):
        for fs in optional:
            if direction<len(fs):variants.append(bases[direction%len(bases)]+(fs[direction],))
    for offset in range(4):
        if len(optional)>1:variants.append(bases[offset%len(bases)]+tuple(fs[(offset+i)%len(fs)] for i,fs in enumerate(optional)))
    out=[]
    for adapters in variants:
        mapping={f['mount']['device_port']:f['ports'][1]['id'] for f in adapters}
        fs=layout['fittings']+list(adapters);edges=[[mapping.get(v,v) for v in e] for e in layout['edges']]
        if not fitting_layout_valid(fs,p):continue
        group=ports[0]['group']
        check_topology({**p,'ports':ports,'groups':{group:[x['id'] for x in ports]}},fs,edges)
        out.append({**layout,'fittings':fs,'edges':edges,'layout_method':layout['layout_method']+' + port elbow'})
    return out

def broad_layouts(ports,p,catalogue,group,variants,locked,order,centers,source):
    """A finite joint position/pose pool. Feasible samples are not an optimality proof."""
    from scipy.stats import qmc
    from network_planner import build_assigned
    from fittings import fitting_layout_valid
    zones=[z for z in p['network_options'].get('mounting_zones',[]) if z['group'] in ('*',group)]
    if not zones:
        lo,hi=p['network_options']['bounds']
        zones=[dict(name='自动空间布局',min=lo,max=hi)]
    step=p['network_options']['layout_step_mm'];required=any(x.get('adapter')=='required' for x in ports) or is_manufacturer(p.get('fitting_catalog'))
    seen_direct=set()
    def family(kinds,zone):
        free=max(0,len(kinds)-len(locked))
        seed=(p['planner_options']['seed']+int(digest([group,zone['name'],kinds])[:8],16))%2147483647
        # Power-of-two Sobol generation retains the library's balanced base draw.
        # Snapping/filtering/truncation below intentionally has no coverage guarantee.
        samples=qmc.Sobol(d=max(1,4*free),scramble=True,rng=seed).random_base2(5)
        lo,hi=zone['min'],zone['max'];spread=max(range(3),key=lambda k:max(x['position'][k] for x in ports)-min(x['position'][k] for x in ports))
        spacing=math_ceil((2*catalogue['tee']['arm_mm']+p['clearance_mm']+4)/step)*step
        for i,sample in enumerate(samples):
            check();positions=[f['center'] for f in locked]
            for j in range(free):
                if i==0:pos=[(a+b)/2 for a,b in zip(lo,hi)]
                elif i==1:
                    pos=[sum(x['position'][k] for x in ports)/len(ports) for k in range(3)]
                    pos=[max(lo[k],min(hi[k],v)) for k,v in enumerate(pos)]
                elif not p['network_options'].get('mounting_zones') and i<min(8,len(centers)):
                    pos=list(centers[i-2])
                else:pos=[lo[k]+float(sample[4*j+k])*(hi[k]-lo[k]) for k in range(3)]
                if i<2:pos[spread]+=(j-(free-1)/2)*spacing
                positions.append([max(math_ceil(lo[k]/step)*step,min(int(hi[k]//step)*step,round(v/step)*step)) for k,v in enumerate(pos)])
            # The first samples use the best socket assignment in each physical
            # plane. Later ones explore all 24 axial poses at different positions.
            plane=[None,1,0,2][i%4] if i<4 else None
            orientations=None if i<4 else [(i-4+7*j)%24 for j in range(len(kinds))]
            result=build_assigned(kinds,positions,ports,order,catalogue,group,locked,p,plane,orientations)
            if not result:continue
            fs,edges=result
            if not fitting_layout_valid(fs,p):continue
            layout=dict(fittings=fs,edges=edges,layout_method=' + '.join(kinds) or 'direct',topology_source=source,
                        mounting_zone=zone['name'] if kinds else '设备口连接',
                        sample_method='anchor' if i<2 or (not p['network_options'].get('mounting_zones') and i<min(8,len(centers))) else 'scipy.sobol',sample_index=i)
            if not required:yield layout
            adapters=adapter_layouts(layout,ports,p,catalogue,seen_direct=seen_direct)
            if not kinds or required:
                yield from adapters
            elif adapters:
                # Different samples cycle through every feasible direction; only
                # one extra candidate at each sample to preserve spatial breadth.
                yield adapters[i%len(adapters)]
            if not kinds or not free:return
    from math import ceil as math_ceil
    generators=[iter(family(kinds,z)) for z in zones for kinds in variants]
    emitted=set()
    while generators:
        active=[]
        for generator in generators:
            for layout in generator:
                key=signature((layout,))
                if key in emitted:continue
                emitted.add(key);yield layout;active.append(generator);break
        generators=active

def _cost(outlet,target,p):
    """Cheap ordering proxy, not a validity test or the reported network score."""
    from collision import clear_segment,environment,contact_allows
    reach=outlet['min_straight_mm']+2*p['radius_mm']+p['min_straight_mm']
    anchor=add(outlet['seat'],mul(outlet['axis'],reach))
    delta=sub(target['seat'],anchor)
    direction=unit(delta) if dist(anchor,target['seat'])>EPS else outlet['axis']
    # Device-only leads; shared exact verification also checks all other fittings.
    env=environment(p,p['diameter_mm']/2+p['clearance_mm']+.01)
    # A permitted device socket insertion must not add an artificial 100000
    # penalty. Apply the same narrow axial-contact rule as finished-tube checks;
    # other components and off-axis contacts remain in this ordering probe.
    for source,box in zip(p['obstacles'],env):box['id']=source['id']
    contacts=[{**outlet,'contact_length':reach}] if outlet.get('owner') else []
    env[:]=[box for box in env if not contact_allows(outlet['position'],anchor,box,contacts)]
    penalty=100000 if not clear_segment(outlet['position'],anchor,env) else 0
    return dist(anchor,target['seat'])+reach+45*(1-dot(direction,outlet['axis']))+penalty

def proxy(combo,p):
    from fittings import endpoint_map,connection_length_metrics
    fits=[f for l in combo for f in l['fittings']];edges=[e for l in combo for e in l['edges']]
    em=endpoint_map(p,fits)
    return (sum(_cost(em[a],em[b],p)+_cost(em[b],em[a],p) for a,b in edges)+
            2*connection_length_metrics(0,fits,p['ports'],edges)['fitting_length_mm'])

def replace_fitting(combo,id_,center,orientation,p,catalogue,pose_matching=False):
    """Preserve the tree's logical neighbours; rematch their physical sockets."""
    from fittings import endpoint_map,fitting_layout_valid,check_topology
    fittings=[f for l in combo for f in l['fittings']]
    old=next(f for f in fittings if f['id']==id_)
    if old.get('locked') or old.get('mount'):return None
    em=endpoint_map(p,fittings)
    own={o['id'] for o in old['ports']}
    edges=[e for l in combo for e in l['edges']]
    neighbours=[(a,b) if a in own else (b,a) for a,b in edges if a in own or b in own]
    new=instance(old['kind'],id_,center,orientation,catalogue[old['kind']],old['group'])
    estimate=pose_edge_cost if pose_matching else _cost
    costs=[[estimate(outlet,em[target],p) for outlet in new['ports']] for _,target in neighbours]
    rows,cols=linear_sum_assignment(costs)
    mapping={neighbours[row][0]:new['ports'][col]['id'] for row,col in zip(rows,cols)}
    used=set(mapping.values());plugs=[plug_for(new,o) for o in new['ports'] if o['id'] not in used]
    result=[]
    for layout in combo:
        if not any(f['id']==id_ for f in layout['fittings']):result.append(layout);continue
        nodes=[new if f['id']==id_ else f for f in layout['fittings'] if f.get('parent')!=id_]+plugs
        result.append({**layout,'fittings':nodes,'edges':[[mapping.get(v,v) for v in e] for e in layout['edges']]})
    fits=[f for l in result for f in l['fittings']]
    if not fitting_layout_valid(fits,p):return None
    check_topology(p,fits,[e for l in result for e in l['edges']])
    return tuple(result)

def alignment_centers(f,edges,em):
    """Exact socket planes, including compatible pairs; never round to the grid."""
    own={o['id']:o for o in f['ports']};constraints=[]
    for a,b in edges:
        if b in own:a,b=b,a
        if a not in own:continue
        outlet=own[a];target=em[b]
        ua=[k for k,v in enumerate(outlet['axis']) if abs(v)>EPS]
        ub=[k for k,v in enumerate(target['axis']) if abs(v)>EPS]
        if len(ua)!=1 or len(ub)!=1:continue
        # Perpendicular tangents need one common plane for one bend. Parallel
        # tangents need both transverse coordinates aligned for a straight run.
        dims=set(range(3))-set(ua+ub)
        constraints.append({k:target['seat'][k]-(outlet['seat'][k]-f['center'][k]) for k in dims})
    merged=constraints.copy()
    for a,b in itertools.combinations(constraints,2):
        if all(k not in b or abs(v-b[k])<EPS for k,v in a.items()):merged.append({**a,**b})
    centers=set()
    for assignment in merged:
        center=list(f['center'])
        for k,value in assignment.items():center[k]=value
        if dist(center,f['center'])>EPS:centers.add(tuple(center))
    return sorted(centers)

def simple_pair_score(a,b,p):
    """Zero/one-bend hint with end straights; not an obstacle feasibility test."""
    u,v=a['axis'],b['axis'];delta=sub(b['seat'],a['seat'])
    if any(sum(abs(x)>EPS for x in direction)!=1 for direction in (u,v)):return 0
    along_a=dot(delta,u);along_b=-dot(delta,v);cosine=dot(u,v)
    required_a=max(p['min_straight_mm'],a['min_straight_mm'])
    required_b=max(p['min_straight_mm'],b['min_straight_mm'])
    if cosine<-1+EPS and dist(delta,mul(u,along_a))<EPS:
        if along_a>=max(required_a,required_b)-EPS:return 2
    elif abs(cosine)<EPS and dist(delta,sub(mul(u,along_a),mul(v,along_b)))<EPS:
        if along_a>=p['radius_mm']+required_a-EPS and along_b>=p['radius_mm']+required_b-EPS:return 1
    return 0


def simple_connection_score(combo,p):
    """Ordering hint for zero/one-bend axial connections, not a collision proof."""
    from fittings import endpoint_map
    em=endpoint_map(p,[f for layout in combo for f in layout['fittings']]);value=0
    for a,b in (edge for layout in combo for edge in layout['edges']):value+=simple_pair_score(em[a],em[b],p)
    return value


def one_bend_metrics(a,b,p):
    """Analytic free-space 0/1-bend estimate with endpoint net-straight limits."""
    import math
    u,v=a['axis'],b['axis'];delta=sub(b['seat'],a['seat']);c=dot(u,v)
    axial=p.get('routing_style')=='equipment_axes_90deg' or p.get('algorithm')=='templates'
    if axial and any(sum(abs(q)>EPS for q in d)!=1 for d in (u,v)):return None
    ra=max(p['min_straight_mm'],a['min_straight_mm'])
    rb=max(p['min_straight_mm'],b['min_straight_mm'])
    if c<-1+1e-8:
        length=dot(delta,u)
        if length>=max(ra,rb)-EPS and dist(delta,mul(u,length))<1e-6:
            return length,0
        return None
    if c>1-1e-8:return None
    angle=math.acos(max(-1.,min(1.,-c)));trim=p['radius_mm']*math.tan(angle/2)
    d0,d1=dot(delta,u),-dot(delta,v);den=1-c*c
    x,y=(d0+c*d1)/den,(c*d0+d1)/den
    if x<ra+trim-EPS or y<rb+trim-EPS:return None
    if dist(delta,sub(mul(u,x),mul(v,y)))>1e-6:return None
    if axial and abs(c)>1e-8:return None
    return x+y-2*trim+p['radius_mm']*angle,1


def pose_edge_cost(a,b,p):
    """Candidate ordering only; unaligned edges use an optimistic rough proxy."""
    exact=one_bend_metrics(a,b,p)
    if exact is not None:
        length,bends=exact
    else:
        delta=sub(b['seat'],a['seat'])
        axial=p.get('routing_style')=='equipment_axes_90deg' or p.get('algorithm')=='templates'
        length=sum(abs(x) for x in delta) if axial else dist(a['seat'],b['seat'])
        # A missing analytic path is not infeasibility; the real route may need
        # more bends and a detour around obstacles or other pipes.
        bends=2+int(axial and sum(abs(x)>EPS for x in delta)==3)
        reach=max(p['min_straight_mm'],a['min_straight_mm'])+p['radius_mm']
        length+=max(0.,reach-dot(delta,a['axis']))+max(0.,reach+dot(delta,b['axis']))
    ref=p['search_reference'];weights=p['evaluation']['weights']
    return (weights['length']*length+weights['bends']*bends*(2*p['radius_mm']+p['min_straight_mm']))/ref['length_mm']


def pose_estimate(combo,p):
    from fittings import endpoint_map,connection_length_metrics
    fittings=[f for layout in combo for f in layout['fittings']]
    edges=[e for layout in combo for e in layout['edges']]
    em=endpoint_map(p,fittings)
    internal=connection_length_metrics(0,fittings,p['ports'],edges)['fitting_length_mm']
    return (sum(pose_edge_cost(em[a],em[b],p) for a,b in edges)+
            p['evaluation']['weights']['length']*internal/p['search_reference']['length_mm'])


def one_bend_center(outlet,target,center,anchor,p,domain=None):
    """Closest center to an anchor on a single-bend endpoint constraint.

    The two tangent lengths have closed-form nonnegative least-squares
    projections. This proposes a position, never bypasses collision checks.
    """
    import math
    u,v=outlet['axis'],target['axis'];c=dot(u,v)
    offset=sub(outlet['seat'],center);origin=sub(target['seat'],offset)
    ra=max(p['min_straight_mm'],outlet['min_straight_mm'])
    rb=max(p['min_straight_mm'],target['min_straight_mm'])
    if c<-1+1e-8:
        low,high=max(ra,rb),float('inf')
        if domain:
            for k in range(3):
                if abs(u[k])<EPS:
                    if not domain[0][k]-EPS<=origin[k]<=domain[1][k]+EPS:return None
                else:
                    a,b=(origin[k]-domain[0][k])/u[k],(origin[k]-domain[1][k])/u[k]
                    low=max(low,min(a,b));high=min(high,max(a,b))
        if low>high+EPS:return None
        return sub(origin,mul(u,max(low,min(high,dot(sub(origin,anchor),u)))))
    if c>1-1e-8:return None
    trim=p['radius_mm']*math.tan(math.acos(max(-1.,min(1.,-c)))/2)
    low_a,low_b=ra+trim,rb+trim;y=sub(anchor,origin)
    d0,d1=-dot(u,y),dot(v,y);den=1-c*c
    aa,bb=(d0+c*d1)/den,(c*d0+d1)/den
    choices=[]
    if aa>=low_a and bb>=low_b:choices.append((aa,bb))
    choices.extend([(low_a,max(low_b,dot(v,add(y,mul(u,low_a))))),
                    (max(low_a,-dot(u,sub(y,mul(v,low_b)))),low_b)])
    if domain:
        # Convex two-variable projection. A feasible optimum is interior, on
        # one active boundary, or at a pair of boundary intersections.
        limits=[(-1.,0.,-low_a),(0.,-1.,-low_b)]
        for k in range(3):
            limits.extend([(-u[k],v[k],domain[1][k]-origin[k]),
                           (u[k],-v[k],origin[k]-domain[0][k])])
        if any(abs(a)+abs(b)<EPS and bound < -EPS for a,b,bound in limits):return None
        limits=[row for row in limits if abs(row[0])+abs(row[1])>=EPS]
        choices.append((aa,bb))
        for a,b,bound in limits:
            ga,gb=(a+c*b)/den,(b+c*a)/den
            scale=(a*aa+b*bb-bound)/(a*ga+b*gb)
            choices.append((aa-scale*ga,bb-scale*gb))
        for (a,b,bound),(d,e,other) in itertools.combinations(limits,2):
            determinant=a*e-b*d
            if abs(determinant)>1e-10:
                choices.append(((bound*e-b*other)/determinant,(a*other-bound*d)/determinant))
        choices=[(a,b) for a,b in choices if all(x*a+y*b<=bound+1e-7 for x,y,bound in limits)]
        if not choices:return None
    centers=[add(sub(origin,mul(u,a)),mul(v,b)) for a,b in choices]
    return min(centers,key=lambda value:(dist(value,anchor),value))

def joint_pose_trials(f,edges,em,p,catalogue,trace=None):
    """Simultaneous socket-plane/pose proposals, before costly physical checks.

    Project onto up to two compatible zero/one-bend constraints. Do not first
    require the new rotation to fit at the old center: translation may resolve
    that collision. A 24-item cheap shortlist bounds exact rematching work.
    """
    own={o['id'] for o in f['ports']}
    targets=[em[b if a in own else a] for a,b in edges if a in own or b in own]
    if not targets:return []
    from statistics import median
    orientations=set();candidates={}
    anchors=[f['center'],[median(t['seat'][k] for t in targets) for k in range(3)]]
    low,high=p['network_options']['bounds']
    zones=[z for z in p['network_options'].get('mounting_zones',[]) if z['group'] in ('*',f['group'])]
    domains=[([max(a,b) for a,b in zip(low,z['min'])],[min(a,b) for a,b in zip(high,z['max'])]) for z in zones] or [(low,high)]
    def project(rules,anchor,domain):
        lower=list(domain[0]);upper=list(domain[1])
        for _,_,lo,hi in rules:
            lower=[max(a,b) for a,b in zip(lower,lo)]
            upper=[min(a,b) for a,b in zip(upper,hi)]
        if any(a>b+EPS for a,b in zip(lower,upper)):return None
        return tuple(max(a,min(b,v)) for v,a,b in zip(anchor,lower,upper))
    for orientation in range(24):
        check();rotated=instance(f['kind'],f['id'],f['center'],orientation,catalogue[f['kind']],f['group'])
        physical=tuple(sorted((tuple(o['seat']),tuple(o['axis'])) for o in rotated['ports']))
        if physical in orientations:continue
        orientations.add(physical);rules=[]
        for i,outlet in enumerate(rotated['ports']):
            u=outlet['axis'];ua=[k for k,v in enumerate(u) if abs(v)>EPS]
            if len(ua)!=1:continue
            offset=sub(outlet['seat'],f['center']);a=ua[0]
            for j,target in enumerate(targets):
                v=target['axis'];ub=[k for k,x in enumerate(v) if abs(x)>EPS]
                if len(ub)!=1:continue
                cosine=dot(u,v)
                if cosine>EPS:continue
                lo=[-float('inf')]*3;hi=[float('inf')]*3
                for k in set(range(3))-set(ua+ub):lo[k]=hi[k]=target['seat'][k]-offset[k]
                ra=max(p['min_straight_mm'],outlet['min_straight_mm'])
                rb=max(p['min_straight_mm'],target['min_straight_mm'])
                if cosine<-1+EPS:
                    bound=target['seat'][a]-offset[a]-u[a]*max(ra,rb)
                    (hi if u[a]>0 else lo)[a]=bound
                else:
                    b=ub[0]
                    bound=target['seat'][a]-offset[a]-u[a]*(p['radius_mm']+ra)
                    (hi if u[a]>0 else lo)[a]=bound
                    bound=target['seat'][b]-offset[b]+v[b]*(p['radius_mm']+rb)
                    (lo if v[b]>0 else hi)[b]=bound
                rules.append((i,j,lo,hi))
        centers={project([r],anchor,domain) for r in rules for anchor in anchors for domain in domains}
        centers.update(project([a,b],anchor,domain) for a,b in itertools.combinations(rules,2)
                       if a[0]!=b[0] and a[1]!=b[1] for anchor in anchors for domain in domains)
        if p.get('routing_style')!='equipment_axes_90deg' and p.get('algorithm')!='templates':
            for outlet,target,anchor in itertools.product(rotated['ports'],targets,anchors):
                if sum(abs(x)>EPS for x in target['axis'])==1:continue
                for domain in domains:
                    value=one_bend_center(outlet,target,f['center'],anchor,p,domain)
                    if value is not None:centers.add(tuple(value))
        for center in centers-{None}:
            if dist(center,f['center'])<EPS and orientation==f['orientation']:continue
            # This cheap pass checks center domains only. Fitting extents, bodies,
            # socket rematching and all pipes still pass the shared exact checks.
            low,high=p['network_options']['bounds']
            if any(x<lo-EPS or x>hi+EPS for x,lo,hi in zip(center,low,high)):continue
            zones=[z for z in p['network_options'].get('mounting_zones',[]) if z['group'] in ('*',f['group'])]
            if zones and not any(all(lo-EPS<=x<=hi+EPS for x,lo,hi in zip(center,z['min'],z['max'])) for z in zones):continue
            shift=sub(center,f['center'])
            outlets=[{**o,'seat':add(o['seat'],shift)} for o in rotated['ports']]
            hints=[[2-one_bend_metrics(o,t,p)[1] if one_bend_metrics(o,t,p) else 0 for o in outlets] for t in targets]
            lengths=[[dist(o['seat'],t['seat']) for o in outlets] for t in targets]
            values=[[pose_edge_cost(o,t,p) for o in outlets] for t in targets]
            rr,cc=linear_sum_assignment(values)
            gain=sum(hints[i][j] for i,j in zip(rr,cc));length=sum(lengths[i][j] for i,j in zip(rr,cc))
            key=(center,physical)
            candidates[key]=(sum(values[i][j] for i,j in zip(rr,cc)),-gain,length,orientation,center)
    ordered=sorted(candidates.values());selected=ordered[:12]
    mode=lambda v:(v[3],tuple(abs(x-y)<EPS for x,y in zip(v[4],f['center'])))
    modes={mode(v) for v in selected}
    for v in ordered:
        if len(selected)>=24:break
        if mode(v) not in modes:selected.append(v);modes.add(mode(v))
    selected += [v for v in ordered if v not in selected][:24-len(selected)]
    if trace is not None:
        chosen=set((v[3],v[4]) for v in selected)
        for estimate,gain,length,orientation,center in ordered:
            emit_trace(trace,'pose_trial',fitting=f['id'],before=dict(center=f['center'],orientation=f['orientation']),
                center=list(center),orientation=orientation,predicted_cost=estimate,
                admitted=(orientation,center) in chosen,reason='pose_trial_limit' if (orientation,center) not in chosen else 'selected')
    return [('joint_pose',list(center),orientation) for _,_,_,orientation,center in selected]

def paired_pose_neighbours(combo,free,joint,p,catalogue,seen,current_simple,trace=None):
    """At most two coupled moves; both junctions go through the normal checks."""
    from fittings import endpoint_map
    first=[]
    for f in free[:2]:
        options=[v for v in joint if v['change']['fitting']==f['id']]
        if options:first.append(min(options,key=lambda v:(v['predicted_cost'],v['signature'])))
    if trace is not None:
        selected={id(v) for v in first};eligible={f['id'] for f in free[:2]}
        for v in joint:
            emit_trace(trace,'pair_primary',v['combo'],signature=v['signature'],fitting=v['change']['fitting'],
                admitted=id(v) in selected,reason='selected' if id(v) in selected else
                'pair_first_move_limit' if v['change']['fitting'] in eligible else 'pair_fitting_limit')
    proposals=[]
    for initial in first:
        moving=initial['change']['fitting'];middle=initial['combo']
        partners=[f for f in free[:2] if f['id']!=moving]
        fits=[f for layout in middle for f in layout['fittings']]
        em=endpoint_map(p,fits);edges=[e for l in middle for e in l['edges']]
        for old in partners:
            partner=next(f for f in fits if f['id']==old['id'])
            pair_trace=(lambda row:trace(dict(row,generator='paired',pair_first=initial['signature'],
                pair_partner=partner['id']))) if trace is not None else None
            trials=(joint_pose_trials(partner,edges,em,p,catalogue,trace=pair_trace) if pair_trace is not None
                    else joint_pose_trials(partner,edges,em,p,catalogue))
            if trace is not None:
                for i,(_,center,orientation) in enumerate(trials):
                    emit_trace(pair_trace,'pair_trial',center=list(center),orientation=orientation,
                        admitted=i<4,reason='selected' if i<4 else 'pair_trial_limit')
            for _,center,orientation in trials[:4]:
                check();proposal=replace_fitting(middle,partner['id'],center,orientation,p,catalogue,True)
                count('layout_pair_proposals')
                if proposal is None:
                    if trace is not None:emit_trace(pair_trace,'pair_candidate',center=list(center),orientation=orientation,
                        outcome='rejected',reason='fitting_layout')
                    continue
                key=signature(proposal)
                if key in seen:
                    if trace is not None:emit_trace(pair_trace,'pair_candidate',proposal,signature=key,
                        outcome='duplicate',reason='physical_duplicate')
                    continue
                seen.add(key)
                change=dict(fitting=partner['id'],before=dict(center=partner['center'],orientation=partner['orientation']),
                            after=dict(center=list(center),orientation=orientation))
                proposals.append(dict(combo=proposal,signature=key,proxy=proxy(proposal,p),
                    predicted_cost=pose_estimate(proposal,p),action='joint_pair',
                    change={'fittings':[initial['change'],change]},
                    reason='coupled_socket_position_orientation',repair_priority=-1,
                    alignment_gain=simple_connection_score(proposal,p)-current_simple))
                if trace is not None:emit_trace(pair_trace,'pair_candidate',proposal,signature=key,
                    outcome='generated',predicted_cost=proposals[-1]['predicted_cost'])
    ordered=sorted(proposals,key=lambda v:(v['predicted_cost'],-v['alignment_gain'],v['proxy'],v['signature']))
    if trace is not None:
        for i,v in enumerate(ordered):
            emit_trace(trace,'pair_rank',v['combo'],signature=v['signature'],predicted_cost=v['predicted_cost'],
                admitted=i<2,rank=i,reason='selected' if i<2 else 'pair_neighbour_limit')
    return ordered[:2]

def adapter_removal_neighbours(combo,observation,p):
    """Compare direct connections at an already successful fitting layout.

    The ordinary queue and tube-reuse path perform routing and verification.
    This does not start a nested solve or change a requested/locked adapter.
    """
    if observation.get('score') is None or p['connections']:return []
    from fittings import check_topology,fitting_layout_valid
    ports={x['id']:x for x in p['ports']}
    locked={f['id'] for f in p.get('locked_fittings',[])}
    candidates=sorted((f for l in combo for f in l['fittings'] if f.get('mount') and f['kind']=='elbow'
        and not f.get('locked') and f['id'] not in locked
        and ports[f['mount']['device_port']].get('adapter')!='required'),key=lambda f:f['id'])
    out=[]
    for f in candidates[:2]:
        check();count('layout_proposals')
        device=f['mount']['device_port'];socket=next(x['id'] for x in f['ports'] if x['id']!=f['mount']['socket'])
        replacement=None
        if is_manufacturer(p.get('fitting_catalog')):
            from fitting_catalog import mounted,specs as manufacturer_specs
            replacement=next(mounted(ports[device],manufacturer_specs(p['diameter_mm'],p.get('fitting_specs'),version=p['fitting_catalog']),'union',f['id']),None)
            if replacement is None:continue
        proposal=[]
        for layout in combo:
            fits=[x for x in layout['fittings'] if x['id']!=f['id'] and x.get('parent')!=f['id']]
            if replacement and any(x['id']==f['id'] for x in layout['fittings']):fits.append(replacement)
            edges=[[(replacement['ports'][1]['id'] if replacement else device) if v==socket else v for v in e] for e in layout['edges']]
            method=layout['layout_method']
            if not any(x.get('mount') for x in fits):method=method.replace(' + port elbow','')
            proposal.append({**layout,'fittings':fits,'edges':edges,'layout_method':method})
        fits=[x for layout in proposal for x in layout['fittings']]
        edges=[e for layout in proposal for e in layout['edges']]
        if not fitting_layout_valid(fits,p):count('layout_proposals_rejected');continue
        check_topology(p,fits,edges)
        out.append(dict(combo=proposal,signature=signature(proposal),action='remove_port_elbow',
            change=dict(fitting=f['id'],device_port=device,removed=True),
            reason='compare_direct_at_verified_layout',repair_priority=-3,alignment_gain=0,
            proxy=proxy(proposal,p),predicted_cost=pose_estimate(proposal,p)))
    return out


def manufacturer_adapter_neighbours(combo,observation,p,catalogue):
    """Try real straight/elbow outlets at the current verified junction layout.

    Reuse and routing remain in the network loop. Explicit wiring, locked
    hardware and direct/required port choices keep their assembly semantics.
    """
    if observation.get('score') is None or p['connections']:return []
    from fitting_catalog import mounted
    from fittings import fitting_layout_valid,check_topology
    ports={x['id']:x for x in p['ports']}
    locked={f['id'] for f in p.get('locked_fittings',[])}
    current=signature(combo);seen={current};out=[]
    for f in (f for l in combo for f in l['fittings'] if f.get('mount')):
        port=ports[f['mount']['device_port']]
        if f.get('locked') or f['id'] in locked or (f['kind']!='tee' and port.get('adapter') not in ('auto','required')):continue
        kinds=(['tee'] if f['kind']=='tee' else (['union'] if port['adapter']=='auto' else [])+(['elbow'] if 'elbow' in p['network_options']['allow_kinds'] else []))
        choices=[]
        for kind in kinds:
            for replacement in mounted(port,catalogue,kind,f['id']):
                check();count('layout_proposals')
                proposal=[{**l,'fittings':[replacement if x['id']==f['id'] else x for x in l['fittings']]}
                          for l in combo]
                key=signature(proposal)
                if key in seen:continue
                seen.add(key)
                fits=[x for l in proposal for x in l['fittings']]
                if not fitting_layout_valid(fits,p):count('layout_proposals_rejected');continue
                check_topology(p,fits,[e for l in proposal for e in l['edges']])
                choices.append(dict(combo=proposal,signature=key,action='change_port_adapter',
                    change=dict(fitting=f['id'],device_port=port['id'],
                        before=dict(kind=f['kind'],orientation=f['orientation']),
                        after=dict(kind=kind,orientation=replacement['orientation'])),
                    reason='compare_real_outlets_at_verified_layout',repair_priority=-3,alignment_gain=0,
                    proxy=proxy(proposal,p),predicted_cost=pose_estimate(proposal,p)))
        # At most two outlets per device; the existing 24/64 queue and all
        # original solve budgets apply. No combination optimizer is added.
        out.extend(sorted(choices,key=lambda v:(v['predicted_cost'],v['signature']))[:2])
    from mounted_tees import collapsed_neighbours
    out.extend(collapsed_neighbours(combo,p,catalogue,seen))
    return out


@timed('layout_neighbourhood')
def neighbours(combo,observation,p,catalogue,trace=None):
    """Prefer failed or expensive branches. Move/rotate at most two junctions."""
    from evaluation import score
    free=[f for l in combo for f in l['fittings'] if f['kind']!='plug' and not f.get('locked') and not f.get('mount')]
    if p['connections']:return []
    removals=(manufacturer_adapter_neighbours(combo,observation,p,catalogue)
              if is_manufacturer(p.get('fitting_catalog'))
              else adapter_removal_neighbours(combo,observation,p))
    if not free:return removals
    repair_edges=observation.get('repair_edges') or observation.get('failed_edges',[])
    failed={v for edge in repair_edges for v in edge}
    burdens={f['id']:0. for f in free}
    for f in free:
        if any(o['id'] in failed for o in f['ports']):burdens[f['id']]+=1e6
    for tube in observation.get('tubes',[]):
        value=score(tube['metrics'],p['evaluation'],observation['reference'])['score']
        for f in free:
            if any(o['id'] in tube['connection'] for o in f['ports']):burdens[f['id']]+=value
    free.sort(key=lambda f:(-burdens[f['id']],f['id']))
    from fittings import endpoint_map
    em=endpoint_map(p,[f for layout in combo for f in layout['fittings']])
    edges=[edge for layout in combo for edge in layout['edges']]
    current_simple=simple_connection_score(combo,p)
    moves=[];rotations=[];aligned=[];joint=[];seen={signature(combo)};step=p['network_options']['layout_step_mm']
    for f in free[:2]:
        # Socket alignment can remove bends at offsets that a fixed grid misses.
        # Compatible plane pairs allow a small X/Z change in one proposal.
        trials=[('align',center,f['orientation']) for center in alignment_centers(f,edges,em)] if p['network_options'].get('exact_alignment',True) else []
        trials += [('move',add(f['center'],mul(axis,scale*step)),f['orientation'])
                for scale in (1,2) for axis in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0),(0,0,1),(0,0,-1))]
        trials += [('rotate' if i!=f['orientation'] else 'reassign',f['center'],i) for i in range(24)]
        if p['network_options'].get('joint_pose_search',False):trials+=joint_pose_trials(f,edges,em,p,catalogue,trace=trace)
        for action,center,orientation in trials:
            check();proposal=replace_fitting(combo,f['id'],center,orientation,p,catalogue,action=='joint_pose')
            count('layout_proposals')
            if proposal is None:
                count('layout_proposals_rejected')
                emit_trace(trace,'generation_rejected',fitting=f['id'],action=action,center=list(center),orientation=orientation,reason='fitting_layout')
                continue
            key=signature(proposal)
            if key in seen:
                emit_trace(trace,'generation_rejected',proposal,action=action,reason='physical_duplicate');continue
            gain=simple_connection_score(proposal,p)-current_simple if action in ('align','joint_pose') else 0
            if action=='align' and gain<=0:
                emit_trace(trace,'generation_rejected',proposal,action=action,reason='no_alignment_gain');continue
            seen.add(key)
            item={'combo':proposal,'signature':key,'proxy':proxy(proposal,p),'action':action,
                  'change':{'fitting':f['id'],'before':{'center':f['center'],'orientation':f['orientation']},
                            'after':{'center':list(center),'orientation':orientation}},
                  'reason':'socket_position_orientation' if action=='joint_pose' else 'socket_plane_alignment' if action=='align' else 'incomplete_branch' if any(o['id'] in failed for o in f['ports']) else 'routed_cost',
                  'alignment_gain':gain,'repair_priority':-1 if action in ('align','joint_pose') else 0}
            if p['network_options'].get('joint_pose_search',False):item['predicted_cost']=pose_estimate(proposal,p)
            (joint if action=='joint_pose' else aligned if action=='align' else moves if action=='move' else rotations).append(item)
    # A distance proxy must not erase a downward tee or a different socket map.
    # Each of at most two fittings has only 24 axial rotations; physical duplicates
    # were removed above. The existing bounded queue, not a top-two pose filter,
    # decides which of these alternatives receives a real route/validation attempt.
    key=lambda v:(v['proxy'],v['signature'])
    pairs=(paired_pose_neighbours(combo,free,joint,p,catalogue,seen,current_simple,trace=trace) if trace is not None
           else paired_pose_neighbours(combo,free,joint,p,catalogue,seen,current_simple)) if p['network_options'].get('joint_pose_search',False) else []
    ordered=sorted(joint,key=lambda v:(v.get('predicted_cost',0),-v['alignment_gain'],*key(v)))
    selected=ordered[:3]
    mode=lambda v:(v['change']['fitting'],tuple(abs(x-y)<EPS for x,y in zip(v['change']['before']['center'],v['change']['after']['center'])))
    modes={mode(v) for v in selected}
    for v in ordered:
        if len(selected)>=6:break
        if mode(v) not in modes:selected.append(v);modes.add(mode(v))
    selected += [v for v in ordered if v not in selected][:6-len(selected)]
    admitted=removals+pairs+selected+sorted(aligned,key=lambda v:(-v['alignment_gain'],*key(v)))[:6]+sorted(moves,key=key)[:3]+sorted(rotations,key=key)
    if trace is not None:
        accepted={id(v) for v in admitted}
        for v in removals+pairs+joint+aligned+moves+rotations:
            emit_trace(trace,'neighbour_generated',v['combo'],signature=v['signature'],action=v['action'],change=v.get('change'),
                predicted_cost=v.get('predicted_cost'),proxy=v['proxy'],admitted=id(v) in accepted,
                reason='neighbourhood_limit' if id(v) not in accepted else 'selected')
    return admitted

def proposal_key(item,p=None):
    # In manufacturer mode compare each child estimate across complete parents.
    # A poor parent must not hide a promising pair of physical outlet directions.
    if (p is not None and is_manufacturer(p.get('fitting_catalog'))
            and item['parent_rank'][0]==0 and 'predicted_cost' in item
            and item.get('action') not in ('resume','reroute')):
        return ((0,item['predicted_cost']),0,item['parent_rank'][1],item['proxy'],item['signature'])
    # The cost-order experiment covered strict-axis A* only. Preserve the
    # established alignment order for templates and spatial/local bend modes.
    if (p is not None and p['algorithm']=='astar'
            and p.get('routing_style')=='equipment_axes_90deg'
            and not p.get('local_spatial_bends',False)
            and item['parent_rank'][0] == 0 and 'predicted_cost' in item
            and item.get('action') not in ('resume','reroute','remove_port_elbow','change_port_adapter')):
        count('layout_cost_priority_calls')
        return (item['parent_rank'],0,item['predicted_cost'],item['proxy'],item['signature'])
    return (item['parent_rank'],item.get('repair_priority',0),-item.get('alignment_gain',0),item['proxy'],item['signature'])

class LayoutSearch:
    """A small proposal queue consumed by the existing, single network loop."""
    def __init__(self,p,catalogue,lists,trace=None):
        self.p=p;self.catalogue=catalogue;self.mode=p['network_options']['layout_strategy']
        self.trace=trace
        self.limit=p['network_options']['max_layouts'];self.issued=0;self.seen=set();self.pending=[]
        self.seed_index=0;self.has_solution=False;self.best_reuse=[];self.best_score=float('inf')
        self.effort_history={}
        self.resumed=set()
        # Q1 was verified for strict-axis A*. Other route modes keep their order.
        self.direct_removal_priority=(self.mode=='feedback' and p['algorithm']=='astar'
            and p.get('routing_style')=='equipment_axes_90deg' and not p.get('local_spatial_bends',False))
        self.feedback_selected=0;self.first_enqueue={}
        combinations=list(itertools.islice(itertools.product(*lists),self.limit))
        if len(lists)>1:
            combinations=[tuple(ls[i%len(ls)] for ls in lists) for i in range(self.limit)]
        if self.mode=='baseline':
            schedule=([(i,combo,oi) for oi in range(3 if len(p['groups'])>1 else 2)
                       for i,combo in enumerate(combinations)] if p['network_options'].get('mounting_zones')
                      else [(i,combo,None) for i,combo in enumerate(combinations)])
            self.baseline=iter(schedule);self.seed_count=len(combinations);self.seeds=combinations
            if self.trace is not None:
                self.trace_baseline_issued=0;self.trace_baseline_seen=set();self.trace_baseline_total=len(schedule)
        else:
            # Interleave independent circuit changes before coupled changes.
            # Appending them after limit diagonal seeds made them unreachable:
            # adding one supply tee then also forced elbows into both A/B lines.
            if len(lists)>1:
                combinations=[tuple(ls[0] for ls in lists)]
                for j in range(1,max(len(ls) for ls in lists)):
                    combinations.extend(tuple(ls[j] if k==group else ls[0] for k,ls in enumerate(lists))
                                        for group,options in enumerate(lists) if j<len(options))
                    combinations.append(tuple(ls[j%len(ls)] for ls in lists))
            unique={signature(c):c for c in combinations}
            # Preserve broad seed order; partial repairs get interleaved slots.
            # Zero-progress failures do not generate local repair proposals.
            # Route a representative of every generated installation region
            # before concentrating around one incumbent. Regions may still fail.
            first=[];later=[];regions=set()
            for combo in unique.values():
                keys=set(region_keys(combo))
                if not first or keys-regions:first.append(combo);regions.update(keys)
                else:later.append(combo)
            # Coverage also includes WHICH device receives an elbow. Repeated
            # A/B outlet directions must not postpone a supply-device elbow
            # until after dozens of coupled alternatives.
            for port in p['ports']:
                if port.get('adapter') not in ('auto','required'):continue
                mounted=lambda c:[f['mount']['device_port'] for l in c for f in l['fittings'] if f.get('mount') and f['kind']=='elbow']
                if any(port['id'] in mounted(c) for c in first):continue
                choices=[c for c in later if port['id'] in mounted(c)]
                if choices:
                    chosen=min(choices,key=lambda c:(len(mounted(c)),sum(l is not ls[0] for l,ls in zip(c,lists))))
                    first.append(chosen);later.remove(chosen)
            # Distant samples, port adapters and structured anchors share the
            # global slots; a long prefix of tiny centroid changes cannot hide
            # the Sobol samples at the back of the pool.
            buckets=[[],[],[]]
            for combo in later:
                sampled=any(l.get('sample_method')=='scipy.sobol' for l in combo)
                adapted=any(f.get('mount') and f['kind']=='elbow' for l in combo for f in l['fittings'])
                buckets[0 if sampled else 1 if adapted else 2].append(combo)
            later=[c for row in itertools.zip_longest(*buckets) for c in row if c is not None]
            self.seeds=first+later;self.seed_count=len(self.seeds)
            self.initial_seeds=min(len(first),max(1,self.limit//2))
        if self.trace is not None:
            for i,combo in enumerate(self.seeds):
                emit_trace(self.trace,'seed_generated',combo,seed_index=i,mandatory=i<getattr(self,'initial_seeds',0))

    def log(self,event,item,**fields):
        if self.trace is None:return
        emit_trace(self.trace,event,item['combo'],signature=item.get('signature',signature(item['combo'])),
            action=item.get('action'),parent=item.get('parent'),layout=item.get('index',-1)+1,
            change=item.get('change'),parent_rank=item.get('parent_rank'),
            first_enqueue_ordinal=self.first_enqueue.get(item.get('signature')),
            predicted_cost=item.get('predicted_cost'),parent_predicted_cost=item.get('parent_predicted_cost'),
            predicted_gain=item.get('predicted_gain'),continuation_prediction=item.get('continuation_prediction'),
            proxy=item.get('proxy'),**fields)

    def close_trace(self,reason):
        if self.trace is None:return
        pending=[v for v in self.pending if v['signature'] not in self.seen]
        for item in pending:self.log('queue_remaining',item,reason=reason)
        baseline=self.mode=='baseline'
        issued=self.trace_baseline_issued if baseline else self.issued
        seeds=len(self.trace_baseline_seen) if baseline else self.seed_index
        emit_trace(self.trace,'search_end',reason=reason,issued=issued,seed_index=seeds,
            remaining_seed_count=max(0,len(self.seeds)-seeds),pending_count=len(pending),
            remaining_schedule_count=self.trace_baseline_total-issued if baseline else None,
            stale_pending_count=len(self.pending)-len(pending))

    def next(self):
        if self.mode=='baseline':
            item=next(self.baseline,None)
            if item is None:return None
            i,combo,order=item
            if self.trace is not None:
                self.trace_baseline_issued+=1;self.trace_baseline_seen.add(i)
            value=dict(index=i,combo=combo,scheduled_order=order,action='seed',parent=None,change=None,
                        reason='baseline_enumeration',reuse=[])
            self.log('layout_selected',value,selection_reason='baseline');return value
        if self.issued>=self.limit:return None
        manufacturer=is_manufacturer(self.p.get('fitting_catalog'))
        repair_due=bool(self.pending) and (self.issued%3!=1 if self.has_solution and manufacturer else self.issued%3==2)
        # Before the first complete network, two broad seeds alternate with one
        # repair of a routed partial. Zero-progress failures never create repairs.
        # After a solution, preserve the established mandatory seed coverage.
        # Once physical hardware has a complete network, alternate one broad
        # seed with two local comparisons. Before that keep the original 2:1
        # exploration. Both consume the original layout/time limits.
        want_seed=not repair_due or (self.has_solution and self.seed_index<self.initial_seeds
            and not is_manufacturer(self.p.get('fitting_catalog')))
        item=None;selection_reason='seed'
        while want_seed and self.seed_index<len(self.seeds):
            combo=self.seeds[self.seed_index];self.seed_index+=1;key=signature(combo)
            if key not in self.seen:
                item=dict(combo=combo,signature=key,action='seed',parent=None,change=None,reason='regional_exploration',reuse=self.best_reuse);break
            emit_trace(self.trace,'seed_skipped',combo,reason='already_tried',seed_index=self.seed_index-1)
        if item is None:
            self.pending.sort(key=lambda v:proposal_key(v,self.p))
            if self.direct_removal_priority:
                available=[v for v in self.pending if v['signature'] not in self.seen]
                if self.trace is not None:
                    for v in self.pending:
                        if v['signature'] in self.seen:self.log('queue_drop',v,reason='already_tried')
                if available:
                    self.feedback_selected+=1
                    age=lambda v:(self.first_enqueue[v['signature']],v['signature'])
                    if self.feedback_selected%4==0:
                        item=min(available,key=age);count('layout_fifo_selections')
                        selection_reason='fifo'
                    else:
                        direct=[v for v in available if v.get('action')=='remove_port_elbow' and v['parent_rank'][0]==0]
                        item=min(direct,key=age) if direct else available[0]
                        if direct:count('layout_direct_removal_selections')
                        selection_reason='complete_parent_removal' if direct else 'proposal_key'
                        continuations=[v for v in available if v.get('action')=='resume' and v.get('continuation_prediction')]
                        if not direct and continuations:
                            item=min(continuations,key=lambda v:(v['continuation_prediction']['predicted_cost'],age(v)))
                            selection_reason='promising_timeout_resume';count('layout_promising_timeout_resumes')
                        # Parent quality is not the quality of a moved child.
                        # Reorder only already retained complete-parent children;
                        # preserve FIFO, direct-removal and existing repair slots.
                        special=('resume','reroute','remove_port_elbow','change_port_adapter')
                        if (not direct and not continuations and item['parent_rank'][0]==0 and 'predicted_cost' in item
                                and item.get('action') not in special):
                            children=[v for v in available if v['parent_rank'][0]==0
                                      and 'predicted_cost' in v and v.get('action') not in special]
                            item=min(children,key=lambda v:(v.get('predicted_gain',1.)<=1e-12,v['predicted_cost'],v['parent_rank'][1],proposal_key(v,self.p)))
                            selection_reason='child_predicted_improvement';count('layout_child_cost_selections')
                    if self.trace is not None:
                        fields=('signature','action','parent','parent_rank','predicted_cost','parent_predicted_cost','predicted_gain','continuation_prediction','proxy','repair_priority')
                        self.log('selection_comparison',item,selection_reason=selection_reason,next_layout=self.issued+1,
                            available=[dict({k:v.get(k) for k in fields},first_enqueue_ordinal=self.first_enqueue[v['signature']]) for v in available])
                    self.pending=[v for v in available if v['signature']!=item['signature']]
            else:
                while self.pending:
                    v=self.pending.pop(0)
                    if v['signature'] not in self.seen:item=v;selection_reason='proposal_key';break
                    self.log('queue_drop',v,reason='already_tried')
        while item is None and self.seed_index<len(self.seeds):
            combo=self.seeds[self.seed_index];self.seed_index+=1
            key=signature(combo)
            if key in self.seen:continue
            item=dict(combo=combo,signature=key,action='seed',parent=None,change=None,reason='regional_exploration',reuse=self.best_reuse)
        if item is None:return None
        self.seen.add(item['signature']);item.update(index=self.issued,scheduled_order=None);self.issued+=1
        self.log('layout_selected',item,selection_reason=selection_reason)
        return item

    def enqueue(self,item):
        # Re-admission or a better parent must not reset a candidate's age.
        if self.direct_removal_priority:
            self.first_enqueue.setdefault(item['signature'],len(self.first_enqueue))
        self.pending.append(item)
        self.log('queue_enqueue',item)

    def effort_factor(self,item):
        """A soft share reduction, never an infeasibility verdict or seed removal.

        Two costly, non-improving attempts in the same region/fitting family are
        required. Every candidate still receives at least half its usual share.
        """
        if self.p['network_options'].get('effort_policy','adaptive')=='fixed':return 1.
        history=self.effort_history.get(self.effort_key(item),{})
        streak=history.get('streak',0)
        return max(.5,.75**(streak-1)) if streak>=2 else 1.

    @staticmethod
    def effort_key(item):
        combo=item['combo']
        return (region_keys(combo),tuple(sorted(f['kind'] for l in combo for f in l['fittings'])))

    def observe_effort(self,item,observation):
        history=self.effort_history.setdefault(self.effort_key(item),dict(streak=0,best_score=None,completed=0))
        score=observation.get('score');completed=observation.get('completed',0)
        improved=(score is not None and (history['best_score'] is None or score<history['best_score']-1e-10))
        improved=improved or (score is None and completed>history['completed'])
        work=observation.get('work',{})
        rejected=work.get('segment_collision_rejections',0)+work.get('search_dominated_edges',0)+work.get('search_rejected_edges',0)+work.get('search_stale_pops',0)
        costly=(rejected>=256 or observation.get('elapsed_ms',0)>=.8*max(1,observation.get('allocated_ms',0)))
        history['streak']=0 if improved else history['streak']+1 if costly else history['streak']
        history['completed']=max(history['completed'],completed)
        if score is not None:history['best_score']=score if history['best_score'] is None else min(score,history['best_score'])

    def observe(self,item,observation):
        self.observe_effort(item,observation)
        if self.mode!='feedback' or self.issued>=self.limit:return
        self.has_solution=self.has_solution or observation.get('score') is not None
        if observation.get('score') is not None and observation['score']<self.best_score:
            self.best_score=observation['score'];self.best_reuse=observation.get('tubes',[])
        if not self.has_solution and not observation.get('tubes'):return
        # Only complete/partially routed layouts generate a bounded neighbourhood.
        if not observation.get('tubes') and not observation.get('failed_edges'):return
        rank=(0,observation['score']) if observation.get('score') is not None else (1,-observation.get('completed',0))
        conflict=observation.get('conflict_repair')
        if conflict and self.p['network_options'].get('conflict_reroute',True) and item['action']!='reroute':
            for size in range(1,min(2,len(conflict['blocker_edges']))+1):
                blockers=conflict['blocker_edges'][:size]
                kept=[t['connection'] for t in conflict['tubes'] if t['connection'] not in blockers]
                key=digest(['reroute',signature(item['combo']),conflict['failed_edge'],blockers])
                if key in self.seen:continue
                self.enqueue(dict(combo=item['combo'],signature=key,action='reroute',parent=item['index']+1,
                    change={'failed_edge':conflict['failed_edge'],'rerouted_edges':blockers},reason='observed_pipe_conflicts',
                    route_priority=[conflict['failed_edge']]+blockers,keep_edges=kept,
                    reuse=[t for t in conflict['tubes'] if t['connection'] in kept],
                    parent_rank=rank,repair_priority=-2,proxy=proxy(item['combo'],self.p)))
        # Continue a timed-out partial before changing its geometry. A verified
        # prefix is reusable; timeout is not a geometric rejection. Each physical
        # layout/completion level gets at most one continuation, within max_layouts.
        resume_key=(signature(item['combo']),observation.get('completed',0))
        prediction=item.get('continuation_prediction')
        if prediction is None and item.get('predicted_gain',0)>1e-12:
            prediction={k:item[k] for k in ('predicted_cost','parent_predicted_cost','predicted_gain')}
        promising=(self.direct_removal_priority and prediction is not None and observation.get('score') is None)
        timed_out=(observation.get('layout_budget_exhausted') or
                   (promising and observation.get('tube_budget_exhausted')))
        if timed_out and observation.get('tubes') and resume_key not in self.resumed:
            self.resumed.add(resume_key)
            continuation=dict(combo=item['combo'],signature=digest(['resume',*resume_key]),
                action='resume',parent=item['index']+1,change=None,reason='finish_budget_limited_partial',
                reuse=observation['tubes'],parent_rank=rank,repair_priority=-1,proxy=proxy(item['combo'],self.p))
            # Retain this selected continuation ahead of new geometry in its
            # existing parent bucket; the 24/64 limits remain unchanged.
            if promising:continuation.update(continuation_prediction=prediction,repair_priority=-3)
            self.enqueue(continuation)
        trace=(lambda row:self.trace(dict(row,parent=item['index']+1))) if self.trace is not None else None
        options=(neighbours(item['combo'],observation,self.p,self.catalogue,trace=trace) if trace is not None
                 else neighbours(item['combo'],observation,self.p,self.catalogue))
        # A flat geometric prediction must not monopolize ordinary feedback
        # slots after its parent has already been routed. Prefer predicted
        # improvements, keeping other candidates eligible and FIFO unchanged.
        cost_children=[v for v in options if 'predicted_cost' in v
                       and v.get('action') not in ('resume','reroute','remove_port_elbow','change_port_adapter')]
        if self.direct_removal_priority and rank[0]==0 and cost_children:
            parent_prediction=pose_estimate(item['combo'],self.p)
            for candidate in cost_children:
                candidate.update(parent_predicted_cost=parent_prediction,
                    predicted_gain=parent_prediction-candidate['predicted_cost'])
        for candidate in options:
            if candidate['signature'] in self.seen:
                self.log('queue_drop',candidate,reason='already_tried');continue
            candidate.update(parent=item['index']+1,parent_rank=rank,reuse=observation.get('tubes',[]))
            self.enqueue(candidate)
        # Bounded memory even when all proposals have similar proxies.
        self.pending.sort(key=lambda v:proposal_key(v,self.p))
        before=list(self.pending) if self.trace is not None else None
        self.pending=list({v['signature']:v for v in reversed(self.pending)}.values())
        if before is not None:
            ids={id(v) for v in self.pending}
            for v in before:
                if id(v) not in ids:self.log('queue_drop',v,reason='duplicate_parent')
        self.pending.sort(key=lambda v:proposal_key(v,self.p))
        buckets={}
        for proposal in self.pending:buckets.setdefault((region_keys(proposal['combo']),proposal['parent']),[]).append(proposal)
        self.pending=[x for row in itertools.zip_longest(*[v[:24] for v in buckets.values()]) for x in row if x is not None][:64]
        if self.trace is not None:
            ids={id(v) for v in self.pending}
            for bucket in buckets.values():
                for i,v in enumerate(bucket):
                    self.log('queue_keep' if id(v) in ids else 'queue_drop',v,
                        reason='retained' if id(v) in ids else 'bucket_capacity' if i>=24 else 'global_capacity')
