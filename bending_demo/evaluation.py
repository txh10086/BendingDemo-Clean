"""Input-relative metrics and preference ranking; no population normalization."""
import copy,math
KEYS=('length','bends','fittings','connections','large_c','large_b')
BALANCED=dict(zip(KEYS,(.35,.25,.15,.05,.1,.1)))
PROFILES={'balanced':'均衡','shortest':'长度最短','length_bends':'长度与弯数','material':'省料','bends':'少弯','fittings':'少接头','angles':'少大角度','neat':'装配规整','compact':'贴近设备'}

def scored_fitting_count(metrics):
    """Charge every physical fitting, including mounted device-mouth elbows."""
    return metrics.get('fitting_count',0)

def scored_length(metrics):
    """Network objective includes fittings; old raw records remain readable."""
    return metrics.get('connection_length_mm',metrics['length_mm'])

def c_angle_cost(metrics,cfg,ref):
    """Continuous total and peak bend cost; scale is fixed by the input."""
    if metrics.get('total_c_deg') is None or metrics.get('max_c_deg') is None:
        return metrics['large_c_burden']/ref['count_scale'],'legacy_threshold_burden/1.0'
    angle=cfg['large_c_deg']
    return (.5*metrics['total_c_deg']/(ref['count_scale']*angle)
            +.5*(metrics['max_c_deg']/angle)**2),'total_and_peak_c/2.0'

def compactness_cost(burden):
    """Bound the preference's influence using the existing equipment scale."""
    return burden/(1+burden)

def sharp_bend_metrics(angles):
    """Actual inside angles below 90 degrees add convex bend effort, per bend."""
    cs=[abs(c) for c in angles]
    return dict(sharp_bend_count=sum(c>90+1e-7 for c in cs),
                sharp_bend_burden=sum((max(0.,c-90)/30)**2 for c in cs),
                min_corner_angle_deg=180-max(cs) if cs else None)

def config(raw=None):
    from planner import InputError,number
    x={} if raw is None else raw
    if not isinstance(x,dict):raise InputError('evaluation必须是对象')
    if set(x)-{'profile','weights','large_c_deg','large_b_deg','regularity_weight','compactness_weight'}:raise InputError('未知评价参数')
    profile=x.get('profile','balanced')
    if profile not in PROFILES:raise InputError('未知评价偏好')
    weights=BALANCED.copy()
    if profile=='shortest':weights=dict(zip(KEYS,(1,0,0,0,0,0)))
    elif profile=='length_bends':weights=dict(zip(KEYS,(.6,.4,0,0,0,0)))
    target={'material':['length'],'bends':['bends'],'fittings':['fittings'],'angles':['large_c','large_b']}.get(profile)
    if target:
        t=sum(BALANCED[k] for k in target)
        weights={k:BALANCED[k]*(.7/t if k in target else .3/(1-t)) for k in KEYS}
    if 'weights' in x:
        if not isinstance(x['weights'],dict) or set(x['weights'])!=set(KEYS):raise InputError('自定义权重需含全部六个指标')
        weights={k:number(x['weights'][k],k,0,100) for k in KEYS}
        if sum(weights.values())<=0:raise InputError('评价权重不能全为零')
        total=sum(weights.values())
        if abs(total-1)>1e-12:weights={k:v/total for k,v in weights.items()}
    result={'profile':profile,'weights':weights,'large_c_deg':number(x.get('large_c_deg',90),'大弯阈值',1,179),
            'large_b_deg':number(x.get('large_b_deg',60),'大转管阈值',1,180)}
    result['regularity_weight']=number(x.get('regularity_weight',.35 if profile=='neat' else 0),'规整权重',0,.9)
    result['compactness_weight']=number(x.get('compactness_weight',.4 if profile=='compact' else 0),'贴近设备权重',0,.9)
    if result['regularity_weight']+result['compactness_weight']>.9+1e-9:raise InputError('规整与贴近设备权重之和不能超过90%')
    return result

def equipment_reference(model=None,boxes=()):
    """Fixed equipment envelopes only; keepouts and installed tubes are not surfaces.

    Valid authored solids use the same distance interface as collision checks.
    Boxes and unresolved CAD retain their conservative component envelopes.
    """
    solids=[]
    if model:
        for part in model['parts']:
            if not part.get('collision') or part.get('category') not in ('equipment','manufacturer_cad'):continue
            if part['shape']=='cylinder':
                a,b,r=part['a'],part['b'],part['radius'];axis=max(range(3),key=lambda k:abs(b[k]-a[k]))
                lo=[min(a[k],b[k])-(r if k!=axis else 0) for k in range(3)]
                hi=[max(a[k],b[k])+(r if k!=axis else 0) for k in range(3)]
            elif part['shape'] in ('box','mesh'):
                lo=[v-s/2 for v,s in zip(part['center'],part['size'])];hi=[v+s/2 for v,s in zip(part['center'],part['size'])]
            else:continue
            item=dict(id=part['id'],min=lo,max=hi)
            source=next((b for b in boxes if b['id'].split(' · ',1)[0].split('/',1)[0]==part['id']),None)
            if source and source.get('geometry'):item.update(geometry=source['geometry'])
            solids.append(item)
    else:solids=[dict(id=b['id'],min=list(b['min']),max=list(b['max']),
                     **({'geometry':b['geometry']} if b.get('geometry') else {})) for b in boxes]
    if not solids:return None
    lo=[min(b['min'][k] for b in solids) for k in range(3)];hi=[max(b['max'][k] for b in solids) for k in range(3)]
    return dict(boxes=solids,min=lo,max=hi,scale_mm=max(25,min(b-a for a,b in zip(lo,hi))/4),
        method=('equipment-solid/2.0' if any(b.get('geometry') for b in solids) else 'equipment-aabb/1.0')+
               '; outer-wall standoff sampled at <=10 mm; max protrusion along equipment axes',
        source='scene equipment components; excludes keepouts, connections and installed tubes' if model else 'declared obstacle boxes')

def compact_metrics(candidate,p):
    """Length-weighted standoff and outer-wall protrusion; independent of candidates."""
    ref=p.get('equipment_reference')
    if not ref:return dict(compactness_available=False,max_protrusion_mm=0.,mean_standoff_mm=0.,compactness_burden=0.,local_detour_mm=0.,local_detour_burden=0.)
    import numpy as np
    pts=np.asarray(candidate['points'],dtype=float);a,b=pts[:-1],pts[1:]
    lengths=np.linalg.norm(b-a,axis=1);counts=np.maximum(1,np.ceil(lengths/10).astype(int))
    samples=np.concatenate([u+(v-u)*((np.arange(n)+.5)/n)[:,None] for u,v,n in zip(a,b,counts)])
    weights=np.repeat(lengths/counts,counts);radius=p['diameter_mm']/2
    lo=np.array([o['min'] for o in ref['boxes']]);hi=np.array([o['max'] for o in ref['boxes']])
    delta=np.maximum(np.maximum(lo[None,:,:]-samples[:,None,:],samples[:,None,:]-hi[None,:,:]),0)
    distances=np.linalg.norm(delta,axis=2)
    for i,obstacle in enumerate(ref['boxes']):
        if obstacle.get('geometry'):
            from solid_geometry import points_distance
            distances[:,i]=points_distance(samples,obstacle['geometry'])
    gaps=np.maximum(0,distances.min(axis=1)-radius)
    mean=float(np.dot(gaps,weights)/weights.sum()) if weights.sum() else 0.
    extra={}
    if 'clearance_mm' in p and 'radius_mm' in p:
        ends=pts[[0,-1]]
        end_delta=np.maximum(np.maximum(lo[None,:,:]-ends[:,None,:],ends[:,None,:]-hi[None,:,:]),0)
        end_distances=np.linalg.norm(end_delta,axis=2)
        for i,obstacle in enumerate(ref['boxes']):
            if obstacle.get('geometry'):
                from solid_geometry import points_distance
                end_distances[:,i]=points_distance(ends,obstacle['geometry'])
        end_gaps=np.maximum(0,end_distances.min(axis=1)-radius)
        allowance=max(float(end_gaps.max()),p['clearance_mm'])+p['radius_mm']
        detour=float(np.dot(np.maximum(0,gaps-allowance),weights)/weights.sum()) if weights.sum() else 0.
        extra=dict(local_detour_mm=detour,local_detour_burden=detour/ref['scale_mm'])
    # Fillet chord sampling has bounded sagitta. Inflate only the reported outer
    # extent by that bound; hard collision checks remain in the geometry layer.
    sag=float(candidate.get('sampling_sagitta_mm',0))
    protrusion=float(max(0,(np.asarray(ref['min'])-pts.min(axis=0)+radius+sag).max(),
                            (pts.max(axis=0)+radius+sag-np.asarray(ref['max'])).max()))
    return dict(compactness_available=True,max_protrusion_mm=protrusion,mean_standoff_mm=mean,
                compactness_burden=(protrusion+mean)/(2*ref['scale_mm']),
                **extra)

def network_compactness(metrics,fittings,p):
    ref=p.get('equipment_reference')
    if not ref:return metrics
    from collision import bbox_distance
    from solid_geometry import pair_distance
    gaps=[];protrusion=metrics.get('max_protrusion_mm',0)
    for f in fittings:
        boxes=f['obstacles']
        gaps.append(min(pair_distance(a,b) if a.get('geometry') or b.get('geometry') else
                        bbox_distance(a['min'],a['max'],b['min'],b['max']) for a in boxes for b in ref['boxes']))
        protrusion=max(protrusion,max(max(ref['min'][k]-a['min'][k],a['max'][k]-ref['max'][k]) for a in boxes for k in range(3)))
    fitting_gap=sum(gaps)/len(gaps) if gaps else 0.
    # Max prevents a remote junction being hidden by many short close tube ends.
    standoff=max(metrics.get('mean_standoff_mm',0),fitting_gap)
    metrics.update(max_protrusion_mm=protrusion,fitting_standoff_mm=fitting_gap,
                   compactness_burden=(protrusion+standoff)/(2*ref['scale_mm']))
    return metrics
def reference(groups):
    import networkx as nx
    from planner import dist
    length=0.;scale=0
    for points in groups:
        graph=nx.Graph();graph.add_nodes_from(range(len(points)))
        for i,a in enumerate(points):
            for j in range(i):graph.add_edge(i,j,weight=dist(a,points[j]))
        length+=sum(d['weight'] for _,_,d in nx.minimum_spanning_tree(graph).edges(data=True))
        scale+=max(1,len(points)-1)
    return {'length_mm':max(length,1.),'count_scale':max(scale,1),'method':'Euclidean terminal MST; fixed for this input'}
def tube_metrics(candidate,p,cfg=None,clearance=False):
    cfg=config(cfg);rows=[r for r in candidate['rows'] if r['kind']=='BEND']
    cs=[abs(r['C_deg']) for r in rows];bs=[abs(r['B_deg']) for r in rows[1:]]
    nc=sum(v>cfg['large_c_deg']+1e-7 for v in cs);nb=sum(v>cfg['large_b_deg']+1e-7 for v in bs)
    ec=sum(v-cfg['large_c_deg'] for v in cs if v>cfg['large_c_deg']+1e-7)
    eb=sum(v-cfg['large_b_deg'] for v in bs if v>cfg['large_b_deg']+1e-7)
    requirements=[p['min_straight_mm']]*len(candidate['rows'])
    if requirements:
        requirements[0]=max(requirements[0],p.get('end_straight_mm',[0,0])[0])
        requirements[-1]=max(requirements[-1],p.get('end_straight_mm',[0,0])[1])
    out={'length_mm':candidate['developed_length_mm'],'bend_count':candidate['bend_count'],
        'large_b_continuous_burden':sum((max(0.,b-cfg['large_b_deg'])/cfg['large_b_deg'])**2 for b in bs),
        'large_c_count':nc,'large_b_count':nb,'large_c_excess_deg':ec,'large_b_excess_deg':eb,
        'large_c_burden':nc+ec/cfg['large_c_deg'],'large_b_burden':nb+eb/cfg['large_b_deg'],
        'max_c_deg':max(cs,default=0),'max_b_deg':max(bs,default=0),'total_c_deg':sum(cs),'total_b_deg':sum(bs),
        'initial_b_deg':rows[0]['B_deg'] if rows else 0,'fitting_count':0,'routing_fitting_count':0,'port_elbow_count':0,'connection_count':2,'tube_count':1,
        'straight_margin_mm':min((r['Y_mm']-req for r,req in zip(candidate['rows'],requirements)),default=0),
        'min_clearance_mm':None}
    if all('R_mm' in r for r in rows):out['bend_effort_mm']=sum(2*r['R_mm']+p['min_straight_mm'] for r in rows)
    if clearance:
        from collision import pipe_clearance
        if 'pipe_clearance_mm' in p:
            body=pipe_clearance(candidate,{**p,'capsules':[]})
            pipes=pipe_clearance(candidate,{**p,'obstacles':[]})
            out.update(min_equipment_clearance_mm=body,min_pipe_clearance_mm=pipes,
                       min_clearance_mm=min((v for v in (body,pipes) if v is not None),default=None))
        else:
            out['min_clearance_mm']=pipe_clearance(candidate,p)
    # Declared assembly/world axes, measured on straight tangent primitives;
    # curved samples must never be counted as diagonal straight pipe.
    from planner import sub,norm
    diagonal=0.
    vertices=candidate.get('vertices',[])
    for row,a,b in zip(candidate['rows'],vertices,vertices[1:]):
        v=sub(b,a);length=norm(v)
        if length and max(abs(x)/length for x in v)<1-1e-7:diagonal+=row['Y_mm']
    out.update(off_axis_length_mm=diagonal,non_orthogonal_bend_count=sum(abs(c-90)>1e-5 for c in cs),
               bend_deviation_burden=sum(abs(c-90)/90 for c in cs))
    out.update(sharp_bend_metrics(cs))
    out.update(compact_metrics(candidate,p))
    return out
def aggregate(tubes,fittings,connections,*,device_ports=(),edges=None):
    vals=[t['metrics'] for t in tubes]
    port_elbows=sum(f['kind']=='elbow' and bool(f.get('mount')) for f in fittings)
    port_straights=sum(f['kind']=='union' and bool(f.get('mount')) for f in fittings)
    sumkeys=('length_mm','bend_count','large_c_count','large_b_count','large_c_excess_deg','large_b_excess_deg',
             'large_c_burden','large_b_burden','total_c_deg','total_b_deg')
    out={k:sum(v[k] for v in vals) for k in sumkeys}
    for key in ('bend_effort_mm','large_b_continuous_burden','local_detour_mm','local_detour_burden'):
        if all(v.get(key) is not None for v in vals):out[key]=sum(v[key] for v in vals)
    for key in ('off_axis_length_mm','non_orthogonal_bend_count','bend_deviation_burden'):out[key]=sum(v.get(key,0) for v in vals)
    out.update(max_c_deg=max((v['max_c_deg'] for v in vals),default=0),max_b_deg=max((v['max_b_deg'] for v in vals),default=0),
        fitting_count=len(fittings),routing_fitting_count=len(fittings)-port_elbows-port_straights,port_elbow_count=port_elbows,
        connection_count=connections,tube_count=len(tubes),
        straight_margin_mm=min((v['straight_margin_mm'] for v in vals),default=0),
        min_clearance_mm=min((v['min_clearance_mm'] for v in vals if v['min_clearance_mm'] is not None),default=None))
    if port_straights:out['port_straight_count']=port_straights
    direct_tees=sum(f['kind']=='tee' and bool(f.get('mount')) for f in fittings)
    if direct_tees:out['port_tee_count']=direct_tees
    if all(v.get('sharp_bend_burden') is not None for v in vals):
        out.update(sharp_bend_count=sum(v['sharp_bend_count'] for v in vals),
                   sharp_bend_burden=sum(v['sharp_bend_burden'] for v in vals),
                   min_corner_angle_deg=min((v['min_corner_angle_deg'] for v in vals
                       if v.get('min_corner_angle_deg') is not None),default=None))
    out.update(compactness_available=any(v.get('compactness_available') for v in vals),
        max_protrusion_mm=max((v.get('max_protrusion_mm',0) for v in vals),default=0),
        mean_standoff_mm=sum(v.get('mean_standoff_mm',0)*v['length_mm'] for v in vals)/max(out['length_mm'],1e-9),
        compactness_burden=sum(v.get('compactness_burden',0)*v['length_mm'] for v in vals)/max(out['length_mm'],1e-9))
    from fittings import connection_length_metrics
    out.update(connection_length_metrics(out['length_mm'],fittings,device_ports,edges))
    return out
def score(metrics,cfg,ref):
    n=ref['count_scale']
    c_cost,c_policy=c_angle_cost(metrics,cfg,ref)
    bend_effort=metrics.get('bend_effort_mm')
    b_burden=metrics.get('large_b_continuous_burden')
    normalized={'length':scored_length(metrics)/ref['length_mm'],
        'bends':bend_effort/ref['length_mm'] if bend_effort is not None else metrics['bend_count']/n,
        'fittings':scored_fitting_count(metrics)/n,'connections':metrics['connection_count']/(2*n),
        'large_c':c_cost,'large_b':(b_burden if b_burden is not None else metrics['large_b_burden'])/n}
    contributions={k:normalized[k]*cfg['weights'][k] for k in KEYS}
    # Keep actual bend count unchanged, and expose the extra effort separately.
    # Missing legacy aggregates cannot recover the per-bend square sum; callers
    # with saved geometry must recompute it from YBC before explicit reranking.
    sharp=metrics.get('sharp_bend_burden')
    normalized['sharp_bends']=(sharp if sharp is not None else 0)/n
    contributions['sharp_bends']=normalized['sharp_bends']*cfg['weights']['bends']
    regularity=cfg.get('regularity_weight',.35 if cfg['profile']=='neat' else 0)
    compactness=cfg.get('compactness_weight',.4 if cfg['profile']=='compact' else 0) if metrics.get('compactness_available') else 0
    normalized['regularity']=metrics.get('off_axis_length_mm',0)/ref['length_mm']+metrics.get('bend_deviation_burden',0)/n
    normalized['compactness']=compactness_cost(metrics.get('compactness_burden',0))
    detour=metrics.get('local_detour_burden')
    normalized['local_detour']=compactness_cost(detour/n) if detour is not None else 0.
    if regularity or compactness:
        contributions={k:v*(1-regularity-compactness) for k,v in contributions.items()}
    if regularity:
        contributions['regularity']=normalized['regularity']*regularity
    if compactness:
        contributions['compactness']=normalized['compactness']*compactness*(.5 if detour is not None else 1.)
        if detour is not None:contributions['local_detour']=normalized['local_detour']*compactness*.5
    return {'score':sum(contributions.values()),'contributions':contributions,'normalized':normalized,
            'profile':cfg['profile'],'weights':cfg['weights'],'regularity_weight':regularity,'compactness_weight':compactness,
            'score_version':'quality/2.4','angle_cost_policy':c_policy,'compactness_policy':'bounded_burden/2.0',
            'length_mm_used':scored_length(metrics),
            'length_cost_policy':metrics.get('length_basis','tube_developed_length/1.0'),
            'bend_cost_policy':'radius_straight_effort/1.0' if bend_effort is not None else 'legacy_count/1.0',
            'b_angle_cost_policy':'squared_excess/1.0' if b_burden is not None else 'legacy_threshold_burden/1.0',
            'local_detour_policy':'endpoint_equipment_excursion/1.0' if detour is not None else 'not_provided',
            'sharp_bend_policy':'per_bend_excess_square/1.0' if sharp is not None else 'not_provided',
            'sharp_bend_weight':cfg['weights']['bends'],
            'fitting_count_used':scored_fitting_count(metrics),'fitting_count_policy':'all_physical_fittings/2.0'}
def rank(candidates,cfg,ref):
    cfg=config(cfg)
    for c in candidates:c['evaluation']=score(c['metrics'],cfg,ref)
    def key(c):
        cl=c['metrics'].get('min_clearance_mm')
        return (round(c['evaluation']['score'],9),-(cl if cl is not None else 0),
                -c['metrics'].get('straight_margin_mm',0),str(c.get('id',c.get('vertices',''))))
    return sorted(candidates,key=key)
def frontier(candidates):
    # Pareto claims apply only to the discovered candidate set.
    fields=('length_mm','bend_count','fitting_count','connection_count')
    fields+=(('large_b_continuous_burden',) if all(c['metrics'].get('large_b_continuous_burden') is not None for c in candidates)
             else ('large_b_burden',))
    fields+=(('total_c_deg','max_c_deg') if all(c['metrics'].get('total_c_deg') is not None
        and c['metrics'].get('max_c_deg') is not None for c in candidates) else ('large_c_burden',))
    if all(c['metrics'].get('sharp_bend_burden') is not None for c in candidates):fields+=('sharp_bend_burden',)
    if all(c['metrics'].get('local_detour_burden') is not None for c in candidates):fields+=('local_detour_burden',)
    fields+=('off_axis_length_mm','bend_deviation_burden')
    fields+=('max_protrusion_mm','mean_standoff_mm','fitting_standoff_mm')
    values=[tuple(scored_fitting_count(c['metrics']) if k=='fitting_count' else scored_length(c['metrics']) if k=='length_mm' else c['metrics'].get(k,0) for k in fields) for c in candidates];out=[]
    for i,v in enumerate(values):
        dominated=any(j!=i and all(a<=b+1e-8 for a,b in zip(w,v)) and any(a<b-1e-8 for a,b in zip(w,v)) for j,w in enumerate(values))
        candidates[i]['pareto']=not dominated
        if not dominated:out.append(candidates[i])
    return out
def archive(candidates,cfg,ref,limit=128):
    # Find dominance before truncation; preserve preference leaders and a spread.
    front=frontier(candidates);ordered=rank(candidates,cfg,ref)
    retained=[]
    def keep(c):
        if not any(c is x for x in retained):retained.append(c)
    for profile in PROFILES:
        for c in rank(front or candidates,config({'profile':profile}),ref)[:4]:keep(c)
    # Keep a reviewed representative of each actual fitting family/plane, even
    # when another family wins the selected scalar preference.
    families=set()
    for c in ordered:
        if 'fittings' not in c:continue
        from fittings import ROTATIONS
        family=tuple(sorted((f['kind'],bool(f.get('mount')),tuple(abs(x) for x in [r[2] for r in ROTATIONS[f['orientation']]])) for f in c['fittings'] if f['kind']!='plug'))
        if family not in families:families.add(family);keep(c)
        if len(retained)>=limit:break
    for c in ordered:
        if len(retained)>=limit:break
        keep(c)
    return rank(retained,cfg,ref)
