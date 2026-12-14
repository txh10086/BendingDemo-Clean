"""Frozen grouped fixtures and bounded experiment matrices. No human labels."""
from __future__ import annotations
import copy,itertools,random,json
from pathlib import Path
from review_store import digest
ALGORITHMS=('templates','astar','state_lattice','theta_star','lazy_theta_star','rrt_connect','aorrtc',
 'rrt_star','informed_rrt_star','bit_star','eit_star','prm_star','lazy_prm_star','slsqp','auto')
DEV_SEEDS=(7,17,29);FINAL_SEEDS=(7,17,29,43,71)
C0=dict(profile='balanced',weights=dict(length=.35,bends=.25,fittings=.15,connections=.05,large_c=.1,large_b=.1),
        regularity_weight=0,compactness_weight=.2,large_c_deg=90,large_b_deg=60)
Q0=dict(planner_options=dict(time_limit_s=.6,grid_step_mm=20,max_iterations=12000,attempts=1),
        network_options=dict(time_limit_s=120,max_layouts=48,beam_width=2,layout_step_mm=20,
           layout_strategy='feedback',effort_policy='adaptive',stop_after_first_solution=False,exact_alignment=True,conflict_reroute=True))
FAMILIES=('三口供气','多分支汇流','多组交错','狭窄与跨面','已有管路与锁定接头','操作与维护空间','短支路与精确对齐','较大规模与受限安装区')
PROTOCOL=dict(version='single-reviewer/1.0',scene_revision='1.1',date='2026-10-13',routing_style='equipment_axes_90deg',
    algorithms=ALGORITHMS,development_seeds=DEV_SEEDS,final_seeds=FINAL_SEEDS,schedule_seed=20261013,
    C0=C0,Q0=Q0,positive_scenes=24,development=16,holdout=8,controls=4,calibration=24,
    primary='verified recommendation and human unchanged/minor; unreviewed and information remain missing',
    unit='parent_scene_id; seeds are nested repeats; one reviewer',
    new_cost_terms='pending user defect labels; maximum two; no automatic human scoring',
    anchors={1:'基本需要重做',2:'存在多处主要问题，需要大幅修改',3:'有可用基础，但仍需结构性调整',4:'整体合理，仅少量局部调整',5:'当前模型与要求下无需调整'},
    applicability='illustrative engineering fixtures; synthetic holdout; machine_ready=false',
    normalization='fixed input terminal MST and connection count; all effective coefficients form one simplex')

def cost_layers(algorithm):
    return dict(single_search='additive length/bends/large-C/large-B; regularity is zero on axial 90-degree paths' if algorithm in ('astar','state_lattice') else
        'native polyline length' if algorithm in ALGORITHMS[5:13] else 'developed length' if algorithm=='slsqp' else 'backend dependent',
        single_ranking='shared evaluation',network_beam='shared evaluation',layout_feedback='shared evaluation',
        layout_proxy='fixed distance/tangent proxy; NOT full J',recommendation='shared evaluation')

def apply_config(raw,algorithm='templates',seed=7,budget=120,cost=None,params=None):
    p=copy.deepcopy(raw);p.update(algorithm=algorithm,routing_style='equipment_axes_90deg',evaluation=copy.deepcopy(cost or C0))
    for group in ('planner_options','network_options'):p[group]={**p.get(group,{}),**Q0[group],**(params or {}).get(group,{})}
    p['planner_options']['seed']=seed;p['network_options']['time_limit_s']=budget
    return p

def synthetic(family,index):
    """Independent mother assemblies; return a constructive feasible witness.

    Each mother uses a separate physical terminal/topology arrangement. No
    translated or perturbed copy is split into development and holdout.
    """
    from fittings import specs,instance
    from network_planner import normalize,verify_solution,network_metrics,model_for,approaches,fitting_boxes
    from planner import fillet,mul,add,sub
    from collision import tube_capsules
    rng=random.Random(81491+family*877+index*1951)
    group_count=(3+index%2 if family==2 else 4+index if family==7 else 2 if family in (3,5) else 1)
    kind='cross' if family==1 else 'tee';catalog=specs(8,None)
    fits=[];ports=[];paths=[];edges=[]
    for g in range(group_count):
        center=[g*850,(-1 if g%2 else 1)*(50+index*30),180+g*85+index*25]
        if family==2:center=[g*190,0,180+g*240+index*20]
        f=instance(kind,'J'+str(g+1),center,0,catalog[kind],'G'+str(g+1),family==4);fits.append(f)
        for j,socket in enumerate(f['ports']):
            if socket.get('unused'):continue
            axis=socket['axis'];seat=socket['seat'];distance=210+rng.randrange(4)*20
            end=list(add(seat,mul(axis,distance)));path=[seat,end]
            # Two axial bends on one branch; generous known-clear dogleg.
            if j==2 and family in (0,3,5,6,7):
                perpendicular=[0,0,1];offset=100+index*30
                bend=list(add(seat,mul(axis,85)));shift=list(add(bend,mul(perpendicular,offset)))
                end=list(add(end,mul(perpendicular,offset)));path=[seat,bend,shift,end]
            id_='P'+str(g+1)+'_'+str(j+1)
            ports.append(dict(id=id_,label=id_,group=f['group'],position=end,axis=list(mul(axis,-1)),min_straight_mm=25))
            edges.append([socket['id'],id_]);paths.append(path)
    obstacles=[dict(id='mounting-backplate',min=[-360,-430,-95],max=[max(c['center'][0] for c in fits)+370,430,-60])]
    if family==3:
        obstacles.extend([dict(id='left-frame',min=[-440,-380,-60],max=[-400,420,620]),
                          dict(id='rear-frame',min=[-400,-410,-60],max=[group_count*850, -380,620])])
    if family==5:obstacles.append(dict(id='maintenance-zone',min=[-130,-330,50],max=[130,-250,450]))
    raw=dict(name='synthetic',ports=ports,obstacles=obstacles,diameter_mm=8,wall_mm=1,radius_mm=25,
         min_straight_mm=20,clearance_mm=6,network_options=dict(allow_kinds=['tee','cross','elbow','union']))
    if family==4:
        raw['locked_fittings']=[{k:f[k] for k in ('id','kind','center','orientation','group')} for f in fits]
        raw['connections']=edges;raw['capsules']=[dict(id='existing',a=[-320,-300,80],b=[320,-300,80],radius=4)]
    if family==7:raw['network_options']['mounting_zones']=[dict(name='installation-zone',group=f['group'],min=[x-100 for x in f['center']],max=[x+100 for x in f['center']]) for f in fits]
    p,_=normalize(apply_config(raw));tubes=[];occupied=list(p.get('capsules',[]))
    from fittings import endpoint_map
    em=endpoint_map(p,fits)
    for i,(edge,path) in enumerate(zip(edges,paths)):
        a,b=map(em.get,edge);local={**p,'start':a['seat'],'end':b['seat'],'start_direction':a['axis'],
            'end_direction':mul(b['axis'],-1),'end_straight_mm':[a['min_straight_mm'],b['min_straight_mm']],
            'obstacles':p['obstacles']+fitting_boxes(fits),'capsules':occupied,'_contacts':approaches(a,b,p,fits)[1]}
        t=fillet(path,local);t.update(id='T'+str(i+1),connection=edge,group=a['group'],execution={'actual_algorithm':'constructive_fixture_witness'})
        tubes.append(t);occupied+=tube_capsules(t,p['diameter_mm']/2,t['id'])
    solution=dict(fittings=fits,connections=edges,tubes=tubes)
    verify_solution(solution,p);solution['metrics']=network_metrics(tubes,fits,p);solution['model']=model_for(p,fits)
    solution['checks']={k:'PASS' for k in ('connectivity','circuit_isolation','fitting_clearance','tube_collision','socket_straights','ybc_roundtrip','equipment_axes_90deg')}
    return raw,solution

def scenes():
    from network_examples import EXAMPLES
    selected=[0,1,8,10,4,12,'historical',None];out=[];witnesses={}
    for family in range(8):
        for index in range(3):
            scene_id=f'F{family+1:02d}-M{index+1:02d}'
            if index==0 and selected[family]=='historical':
                raw=json.loads((Path(__file__).parent/'experiment_fixtures'/'alignment_counterexample.json').read_text('utf-8-sig'))
                source='historical user alignment counterexample; development only';parent='actuator-front-family';certificate=None
            elif index==0 and selected[family] is not None:
                raw=copy.deepcopy(EXAMPLES[selected[family]]);source='existing illustrative assembly'
                parent='actuator-front-family' if family in (2,3,5) else 'existing-'+str(selected[family]);certificate=None
            else:
                raw,certificate=synthetic(family,index);source='independent synthetic mother assembly'
                parent='synthetic-'+scene_id;witnesses[scene_id]=certificate
            out.append(dict(scene_id=scene_id,family_id=f'F{family+1:02d}',family=FAMILIES[family],
                parent_scene_id=parent,split='holdout' if index==2 else 'development',source=source,
                known_feasible=certificate is not None,feasibility_note='constructive witness checked by shared validator' if certificate else 'existing positive task; budget failure does not prove infeasibility',
                input=apply_config(raw)))
    raw=copy.deepcopy(EXAMPLES[6]);controls=[('N01','封堵支路',raw)]
    raw,_=synthetic(0,1);raw['machine_limits']={'max_length_mm':20};controls.append(('N02','下料上限不足端部净直段',raw))
    raw,_=synthetic(2,1);raw['connections']=[[raw['ports'][0]['id'],raw['ports'][-1]['id']]];controls.append(('N03','错误跨组连接',raw))
    raw,_=synthetic(4,1);raw['connections']=[];f=copy.deepcopy(raw['locked_fittings'][0]);f['id']='DUP';raw['locked_fittings'].append(f);controls.append(('N04','锁定接头实体冲突',raw))
    for sid,reason,raw in controls:out.append(dict(scene_id=sid,family_id='negative',parent_scene_id=sid,split='control',source='known negative control',expected='no accepted network',reason=reason,input=apply_config(raw)))
    return out,witnesses

def parameter_sets(algorithm):
    choices={'time_limit_s':[.3,.6,1.2],'grid_step_mm':[10,20,30],'attempts':[1,2,3],
        'layout_step_mm':[10,20,30],'max_layouts':[24,48,96],'beam_width':[1,2,4],
        'effort_policy':['fixed','adaptive'],'layout_strategy':['baseline','feedback']}
    if algorithm not in ('astar','state_lattice','theta_star','lazy_theta_star','auto'):choices.pop('grid_step_mm')
    rng=random.Random(20261013);rows=[copy.deepcopy(Q0)]
    # Stratified marginal coverage, NOT an assertion of interaction identifiability.
    columns={k:([v[i%len(v)] for i in range(11)]) for k,v in choices.items()}
    for values in columns.values():rng.shuffle(values)
    for i in range(11):
        row=copy.deepcopy(Q0)
        for key,values in columns.items():row['planner_options' if key in ('time_limit_s','grid_step_mm','attempts') else 'network_options'][key]=values[i]
        rows.append(row)
    return rows

def matrix(stage,scene_list,selection=None):
    selection=selection or {};dev=[s for s in scene_list if s['split']=='development'];representative=dev[::2]
    holdout=[s for s in scene_list if s['split']=='holdout'];controls=[s for s in scene_list if s['split']=='control']
    algorithms=selection.get('algorithms',[]);costs=selection.get('costs',[C0]);final=selection.get('final_configs',[])
    specs=[]
    def add(s,a,seed,budget,cost=C0,params=None,label=None):
        raw=apply_config(s['input'],a,seed,budget,cost,params)
        if stage=='B40':
            fixed=selection.get('fixed_layouts',{}).get(s['scene_id'])
            if not fixed or not fixed.get('connections'):raise ValueError('B40需要预先冻结的接头与完整连接表')
            raw['locked_fittings']=copy.deepcopy(fixed['locked_fittings']);raw['connections']=copy.deepcopy(fixed['connections'])
        block=[s['scene_id'],seed,budget]
        review_seed=DEV_SEEDS[(int(s['family_id'][1:])-1)%3] if s['split']=='development' else seed
        review_required=(stage!='G00') and (seed==review_seed if stage=='B11' else seed==7 if stage=='B42' else True)
        spec=dict(stage=stage,scene=s['scene_id'],parent=s['parent_scene_id'],split=s['split'],algorithm=a,seed=seed,budget=budget,
            cost=cost,params=params or Q0,input=raw,block=block,label=label,review_required=review_required,cost_layers=cost_layers(a))
        spec['spec_id']=digest(spec);specs.append(spec)
    if stage in ('G00','B11'):
        for s,a,seed in itertools.product(controls if stage=='G00' else representative,ALGORITHMS,(7,) if stage=='G00' else DEV_SEEDS):add(s,a,seed,10 if stage=='G00' else 30)
    elif stage=='B12':
        if not algorithms or len(algorithms)>3 or 'templates' not in algorithms:raise ValueError('细测保留模板基线及最多两个算法')
        for s,a,seed in itertools.product(dev,algorithms,DEV_SEEDS):add(s,a,seed,120)
    elif stage=='B30':
        if not 1<=len(algorithms)<=3 or not 1<=len(costs)<=3:raise ValueError('B30需要最多3算法及3代价')
        for s,a,seed,cost in itertools.product(representative,algorithms,DEV_SEEDS,costs):add(s,a,seed,120,cost)
    elif stage in ('B40','B41','B42'):
        if not 1<=len(algorithms)<=2:raise ValueError('B4最多两个已选算法')
        for s,a in itertools.product(representative,algorithms):
            configs=[None] if stage=='B40' else [dict(network_options=dict(exact_alignment=x,conflict_reroute=y)) for x,y in itertools.product((True,False),repeat=2)] if stage=='B41' else parameter_sets(a)
            for i,params in enumerate(configs):
                for seed in ((7,17) if stage=='B42' else DEV_SEEDS):add(s,a,seed,60,params=params,label=f'Q{i:02d}')
    elif stage in ('B51','B52'):
        if not 1<=len(final)<=3:raise ValueError('验收需冻结最多三个完整配置')
        for s,configuration,seed,budget in itertools.product(holdout if stage=='B51' else holdout[::2],final,FINAL_SEEDS,(120,) if stage=='B51' else (30,300)):
            add(s,configuration['algorithm'],seed,budget,configuration['cost'],configuration['params'],configuration['name'])
    else:raise ValueError('未知实验阶段')
    if len({s['spec_id'] for s in specs})!=len(specs):raise ValueError('实验配置重复，请合并完全相同的配置后再冻结')
    # Contiguous paired blocks, randomized within each block, one serial worker.
    rng=random.Random(20261013);blocks={}
    for spec in specs:blocks.setdefault(tuple(spec['block']),[]).append(spec)
    keys=list(blocks);rng.shuffle(keys);ordered=[]
    for key in keys:rng.shuffle(blocks[key]);ordered.extend(blocks[key])
    return ordered
