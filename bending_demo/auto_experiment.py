"""Bounded, serial, automatic cost experiments. No human-rating gate."""
from __future__ import annotations
import argparse,copy,gzip,hashlib,itertools,json,os,random,shutil,subprocess,sys,time
from collections import defaultdict
from pathlib import Path

ROOT=Path(__file__).resolve().parent
DEFAULT=ROOT.parent/'benchmark_runs'/'automatic_layout_20261013'
ALGORITHMS=('templates','astar','state_lattice','theta_star','lazy_theta_star','rrt_connect','aorrtc','rrt_star','informed_rrt_star','bit_star','eit_star','prm_star','lazy_prm_star','slsqp','auto')
STYLES={'spatial':'algorithm_default','orthogonal':'equipment_axes_90deg'}
KEYS=('length','bends','fittings','connections','large_c','large_b')
COSTS={name:dict(profile='balanced',weights=dict(zip(KEYS,values)),regularity_weight=0,compactness_weight=0,large_c_deg=90,large_b_deg=60)
       for name,values in [('length_bends',(.6,.4,0,0,0,0)),('shortest',(1,0,0,0,0,0)),('fewer_bends',(.2,.8,0,0,0,0))]}
SCREEN=('F01-M01','F02-M01','F03-M01','F07-M01')
DEVELOPMENT=SCREEN+('F04-M01','F08-M01')
VALIDATION=('F01-M03','F03-M03','F05-M03','F07-M03')

def encoded(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':')).encode('utf-8')
def digest(value):return hashlib.sha256(encoded(value)).hexdigest()
def read(path):return json.loads(Path(path).read_text('utf-8-sig'))
def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);temporary=path.with_suffix(path.suffix+'.tmp');temporary.write_bytes(encoded(value));os.replace(temporary,path)
def freeze(path,value):
    path=Path(path)
    if path.exists() and read(path)!=value:raise ValueError(str(path)+'已冻结，修改请新建实验版本')
    write(path,value);return value

def initialize(root):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    if (root/'protocol.json').exists():return read(root/'protocol.json')
    from experiment_protocol import scenes
    scene_list,_=scenes()
    protocol=dict(version='automatic-cost/1.0',human_evaluation=False,routing_styles=STYLES,costs=COSTS,
        objective='complete valid networks first; J=.60 L/input_MST+.40 bends/input_count; raw and paired metrics retained',
        screen=list(SCREEN),development=list(DEVELOPMENT),validation=list(VALIDATION),algorithms=list(ALGORITHMS),
        seeds=[7,17,29],schedule_seed=20261013,budgets=dict(screen=8,layout=20,cost=12,validation=20),
        validation_scope='four predeclared synthetic mother assemblies, no field acceptance',machine_ready=False)
    write(root/'scenes.json',scene_list);freeze(root/'protocol.json',protocol);return protocol

def source_snapshot(root,label):
    import runtime_build
    target=root/('source_'+label)
    if target.exists():raise ValueError('源码快照已存在，不覆盖')
    target.mkdir(parents=True)
    for name in runtime_build.HASHES:
        (target/name).parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,target/name)
    write(target/'BASELINE_MANIFEST.json',dict(identity=runtime_build.identity(),files=runtime_build.HASHES))
    return dict(path=str(target),**runtime_build.identity())

def records(root,stage=None):
    output=[]
    for path in sorted((root/'runs').glob('*/*/record.json')):
        row=read(path)
        if stage is None or row['stage']==stage:output.append(row)
    return output

def require_complete(root,stage):
    plan=read(root/(stage+'-plan.json'));rows=records(root,stage)
    if {r['id'] for r in rows}!={s['id'] for s in plan}:raise ValueError(stage+'计算尚未完成')
    return rows

def select_algorithms(root):
    path=root/'algorithm-selection.json'
    if path.exists():return read(path)
    rows=require_complete(root,'screen');chosen={};comparisons=[]
    for style in STYLES:
        stats=[]
        for algorithm in ALGORITHMS:
            rs=[r for r in rows if r['style']==style and r['algorithm']==algorithm];valid=[r for r in rs if r['valid']]
            mean=sum(r['metrics']['score'] for r in valid)/len(valid) if valid else None
            stats.append(dict(algorithm=algorithm,valid=len(valid),planned=len(rs),mean_cost_on_delivered=mean))
        tied=[r for r in stats if r['valid']==max(s['valid'] for s in stats)]
        common=set.intersection(*[{r['scene'] for r in rows if r['style']==style and r['algorithm']==s['algorithm'] and r['valid']} for s in tied])
        for s in tied:
            vals=[r['metrics']['score'] for r in rows if r['style']==style and r['algorithm']==s['algorithm'] and r['scene'] in common]
            s['selection_common_mean']=sum(vals)/len(vals) if vals else None
        best=min(tied,key=lambda r:(r['selection_common_mean'] if r['selection_common_mean'] is not None else 0,ALGORITHMS.index(r['algorithm'])))
        chosen[style]=best['algorithm'];comparisons.append(dict(style=style,common_scenes=sorted(common),results=stats))
    return freeze(path,dict(algorithms=chosen,screening=comparisons,rule='delivery count, then mean on scenes shared by all tied leaders, then predeclared algorithm order; one-seed exploratory screening, not universal best'))

def choose_layout(root):
    path=root/'layout-selection.json'
    if path.exists():return read(path)
    rows=require_complete(root,'layout');blocks=defaultdict(dict)
    for r in rows:blocks[(r['style'],r['scene'],r['seed'])][r['variant']]=r
    choices={};evidence={}
    for style in STYLES:
        pairs=[p for k,p in blocks.items() if k[0]==style and set(p)=={'baseline','joint'}]
        base_valid=sum(p['baseline']['valid'] for p in pairs);new_valid=sum(p['joint']['valid'] for p in pairs)
        common=[p for p in pairs if all(r['valid'] for r in p.values())]
        changes=[p['joint']['metrics']['score']-p['baseline']['metrics']['score'] for p in common]
        mean=sum(changes)/len(changes) if changes else None
        improve=new_valid>base_valid or (new_valid==base_valid and mean is not None and mean < -1e-8)
        choices[style]='joint' if improve else 'baseline'
        evidence[style]=dict(baseline_valid=base_valid,joint_valid=new_valid,common_pairs=len(common),mean_paired_cost_change=mean)
    return freeze(path,dict(variants=choices,evidence=evidence,rule='no lower delivery count; lower paired cost if tied; otherwise retain baseline'))

def plan(root,stage):
    protocol=initialize(root);path=root/(stage+'-plan.json')
    if path.exists():return read(path)
    scene_map={s['scene_id']:s for s in read(root/'scenes.json')};selection=None
    if stage not in protocol['budgets']:raise ValueError('阶段应为screen/layout/cost/validation')
    if stage!='screen':selection=select_algorithms(root)['algorithms']
    if stage=='validation':choose_layout(root)
    variants=choose_layout(root)['variants'] if stage=='cost' else None
    names=SCREEN if stage in ('screen','cost') else DEVELOPMENT if stage=='layout' else VALIDATION
    seeds=[7] if stage in ('screen','cost') else [7,17,29];specs=[]
    for scene,style,seed in itertools.product(names,STYLES,seeds):
        algorithms=ALGORITHMS if stage=='screen' else [selection[style]]
        options=['baseline'] if stage=='screen' else [variants[style]] if stage=='cost' else ['baseline','joint']
        costs=list(COSTS) if stage=='cost' else ['length_bends']
        for algorithm,variant,cost in itertools.product(algorithms,options,costs):
            source=scene_map[scene];p=copy.deepcopy(source['input'])
            p.update(algorithm=algorithm,routing_style=STYLES[style],evaluation=copy.deepcopy(COSTS[cost]))
            p['planner_options'].update(seed=seed,time_limit_s=.6,grid_step_mm=20,max_iterations=12000,attempts=1)
            p['network_options'].update(time_limit_s=protocol['budgets'][stage],max_layouts=48,beam_width=2,layout_step_mm=20,layout_strategy='feedback',effort_policy='adaptive',stop_after_first_solution=False)
            p['network_options'].pop('joint_pose_search',None)
            if variant=='joint':p['network_options']['joint_pose_search']=True
            spec=dict(stage=stage,scene=scene,parent=source['parent_scene_id'],scene_source=source['source'],style=style,seed=seed,
                algorithm=algorithm,variant=variant,cost=cost,budget=protocol['budgets'][stage],input=p)
            spec['id']=digest(spec)[:24];specs.append(spec)
    rng=random.Random(protocol['schedule_seed']);blocks=defaultdict(list)
    for s in specs:blocks[(s['scene'],s['style'],s['seed'])].append(s)
    keys=list(blocks);rng.shuffle(keys);ordered=[]
    for key in keys:rng.shuffle(blocks[key]);ordered.extend(blocks[key])
    return freeze(path,ordered)

def compact_metrics(solution,p,reference):
    from evaluation import score,config
    metrics=copy.deepcopy(solution['metrics']);metrics['score']=score(metrics,config(COSTS['length_bends']),reference)['score']
    metrics['objective_score']=score(metrics,config(p['evaluation']),reference)['score']
    metrics['dense_bend_pairs']=sum(sum(row['Y_mm']<=2*p['radius_mm']+1e-8 for row in tube['rows'][1:] if row['kind']=='BEND') for tube in solution['tubes'])
    return metrics

def run(root,stage,limit=None):
    specs=plan(root,stage);done={r['id'] for r in records(root,stage)};completed=0
    # One OS lock for this study; no simultaneous timed experiments.
    lock=open(root/'runner.lock','a+b');lock.seek(0);lock.write(b'1');lock.flush();lock.seek(0)
    try:
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        source_map={}
        for variant in {s['variant'] for s in specs}:
            source=root/('source_'+variant)
            if not source.exists():raise ValueError('缺少冻结源码：'+str(source))
            identity=json.loads(subprocess.check_output([sys.executable,str(source/'runtime_build.py')],text=True))
            source_map[variant]=dict(path=str(source),**identity)
        freeze(root/(stage+'-execution.json'),dict(sources=source_map,worker_sha256=hashlib.sha256((ROOT/'experiment_worker.py').read_bytes()).hexdigest(),plan_sha256=digest(specs)))
        for spec in specs:
            if spec['id'] in done:continue
            if limit is not None and completed>=limit:break
            out=root/'runs'/stage/spec['id'];out.mkdir(parents=True,exist_ok=True);write(out/'input.json',spec['input'])
            cmd=[sys.executable,'-X','utf8',str(ROOT/'experiment_worker.py'),'--source',source_map[spec['variant']]['path'],'--input',str(out/'input.json'),'--output',str(out)]
            with open(out/'worker.log','w',encoding='utf-8') as log:
                result=subprocess.run(cmd,cwd=str(ROOT.parent),stdout=log,stderr=subprocess.STDOUT)
            if not (out/'receipt.json').exists():raise RuntimeError('工作进程未留下回执；原记录保留，可重新运行：'+str(out))
            receipt=read(out/'receipt.json')
            if receipt['build']['build_id']!=source_map[spec['variant']]['build_id']:raise ValueError('求解构建与冻结版本不同')
            row={k:v for k,v in spec.items() if k!='input'};row.update(directory=out.relative_to(root).as_posix(),valid=False,metrics=None,
                state=receipt['state'],error=receipt.get('error'),build=receipt['build'],elapsed_ms=receipt['total_ms'],streamed_candidates=receipt['streamed_candidates'])
            if result.returncode==0:
                obj=read(out/'result.json');solution=obj['solutions'][0] if obj['solutions'] else None
                row.update(valid=solution is not None,status=obj['status'],termination=obj['termination'],failures=obj.get('failures'),
                    initial_metrics=obj.get('initial_solution',{}).get('metrics') if obj.get('initial_solution') else None,
                    first_solution_ms=obj['initial_solution']['found_at_ms'] if obj.get('initial_solution') else None,
                    solver_elapsed_ms=obj['elapsed_ms'],profile=obj.get('execution',{}).get('profile'))
                if solution:row['metrics']=compact_metrics(solution,obj['input'],obj['evaluation_reference'])
            write(out/'record.json',row);completed+=1
            summarize(root)
            print(json.dumps(dict(stage=stage,completed=len(done)+completed,total=len(specs),scene=spec['scene'],style=spec['style'],algorithm=spec['algorithm'],variant=spec['variant'],valid=row['valid'],cost=row['metrics']['score'] if row['metrics'] else None),ensure_ascii=False),flush=True)
        return dict(stage=stage,completed=len(records(root,stage)),total=len(specs))
    finally:lock.close()

def summarize(root):
    rows=records(root);groups=defaultdict(list);paired=defaultdict(dict)
    for r in rows:
        groups[(r['stage'],r['style'],r['algorithm'],r['variant'],r['cost'])].append(r)
        if r['stage'] in ('layout','validation'):paired[(r['stage'],r['style'],r['scene'],r['seed'])][r['variant']]=r
    tables=[]
    for key,rs in groups.items():
        valid=[r for r in rs if r['valid']]
        tables.append(dict(zip(('stage','style','algorithm','variant','cost'),key),observed=len(rs),delivered=len(valid),
            mean_cost_on_delivered=sum(r['metrics']['score'] for r in valid)/len(valid) if valid else None,
            mean_own_objective_on_delivered=sum(r['metrics'].get('objective_score',r['metrics']['score']) for r in valid)/len(valid) if valid else None,
            mean_length_mm=sum(r['metrics']['length_mm'] for r in valid)/len(valid) if valid else None,
            mean_bends=sum(r['metrics']['bend_count'] for r in valid)/len(valid) if valid else None))
    differences=[]
    for key,p in paired.items():
        if set(p)!={'baseline','joint'}:continue
        both=all(x['valid'] for x in p.values());a,b=p['baseline'],p['joint']
        differences.append(dict(zip(('stage','style','scene','seed'),key),baseline=a['id'],joint=b['id'],baseline_valid=a['valid'],joint_valid=b['valid'],
            differences={k:b['metrics'][k]-a['metrics'][k] for k in ('score','length_mm','bend_count','dense_bend_pairs')} if both else None))
    stages={stage:dict(planned=len(read(path)),completed=sum(r['stage']==stage for r in rows)) for path in root.glob('*-plan.json') for stage in [path.name.removesuffix('-plan.json')]}
    aggregates=[]
    for stage,style in itertools.product(('layout','validation'),STYLES):
        ds=[d for d in differences if d['stage']==stage and d['style']==style];common=[d['differences'] for d in ds if d['differences'] is not None]
        if ds:aggregates.append(dict(stage=stage,style=style,pairs=len(ds),baseline_delivered=sum(d['baseline_valid'] for d in ds),joint_delivered=sum(d['joint_valid'] for d in ds),common_pairs=len(common),
            mean_difference={k:sum(d[k] for d in common)/len(common) for k in common[0]} if common else None,
            improved=sum(d['score']<-1e-8 for d in common),worsened=sum(d['score']>1e-8 for d in common),tied=sum(abs(d['score'])<=1e-8 for d in common)))
    selections={name:read(root/(name+'-selection.json')) for name in ('algorithm','layout') if (root/(name+'-selection.json')).exists()}
    summary=dict(protocol=initialize(root),updated=time.time(),stages=stages,tables=tables,paired=differences,paired_summary=aggregates,runs=rows,selections=selections,
        machine_ready=False,human_evaluation=False,interpretation='objective geometry/cost comparison only; one-seed screening is exploratory; compare quality only on common successful blocks')
    write(root/'summary.json',summary);return summary


def pool_geometry(candidate,p):
    """Conservative representation key: preserve interface and pose identities.

    Ignore tube/list order, traversal direction and sampled-arc density. Different
    interface or fitting pose IDs can remain even when their envelopes coincide;
    this is not a proof of unique physical geometry.
    """
    def coords(values):return tuple(round(float(v),6) for v in values)
    tubes=[]
    for tube in candidate['tubes']:
        vertices=tuple(coords(v) for v in tube['vertices'])
        radii=tuple(round(float(r['R_mm']),6) for r in tube['rows'] if r['kind']=='BEND')
        vertices,radii=min((vertices,radii),(vertices[::-1],radii[::-1]))
        tubes.append((tube['group'],tuple(sorted(tube['connection'])),vertices,radii))
    fittings=sorted((f['id'],f['group'],f['kind'],coords(f['center']),f['orientation']) for f in candidate['fittings'])
    from evaluation import scored_fitting_count
    metric=candidate['metrics']
    ranking={k:metric.get(k,False if k=='compactness_available' else 0) for k in
        ('length_mm','bend_count','connection_count','large_c_burden','large_b_burden',
         'off_axis_length_mm','bend_deviation_burden','compactness_available','compactness_burden')}
    ranking['routing_fitting_count']=scored_fitting_count(metric)
    return dict(version='interface-geometry/2',diameter_mm=round(float(p['diameter_mm']),6),
                tubes=sorted(tubes),fittings=fittings,ranking_metrics=ranking)


def cost_pool(root):
    """Re-rank the same observed candidate pool; this does not rerun a solver."""
    from evaluation import config,score,scored_fitting_count
    pools=defaultdict(dict);references={}
    for row in records(root):
        if row['state']!='completed':continue
        folder=root/row['directory'];result=read(folder/'result.json');key=(row['scene'],row['style'])
        reference=result['evaluation_reference']
        if key in references and references[key]!=reference:raise ValueError('同池输入参考尺度不一致')
        references[key]=reference
        with gzip.open(folder/'candidates.jsonl.gz','rt',encoding='utf-8') as stream:
            for candidate_index,line in enumerate(stream,1):
                candidate=json.loads(line)
                identity=digest(pool_geometry(candidate,result['input']))
                pools[key].setdefault(identity,dict(geometry_id=identity,run_id=row['id'],candidate_index=candidate_index,solution_id=candidate['id'],metrics=candidate['metrics']))
    profiles={**COSTS,**{name:config({'profile':name}) for name in ('balanced','material','bends','fittings','angles','neat','compact')}}
    output=[]
    for (scene,style),pool in sorted(pools.items()):
        values=list(pool.values());ref=references[scene,style];rankings={}
        for name,cfg in profiles.items():
            ranks=sorted((dict(row,cost=score(row['metrics'],config(cfg),ref)['score']) for row in values),key=lambda r:(r['cost'],r['geometry_id']))
            rankings[name]=ranks[0] if ranks else None
        def vector(row):
            m=row['metrics'];return (m['length_mm'],m['bend_count'],scored_fitting_count(m),m['connection_count'])
        frontier=[]
        for row in sorted(values,key=vector):
            vec=vector(row)
            if any(all(a<=b+1e-8 for a,b in zip(vector(old),vec)) for old in frontier):continue
            frontier.append(row)
        output.append(dict(scene=scene,style=style,role='validation' if scene in VALIDATION else 'development',candidates=len(values),reference=ref,rankings=rankings,pareto=frontier))
    out=dict(profiles=profiles,groups=output,deduplication=dict(version='interface-geometry/2',coordinate_decimals=6,
        preserves=['gas group','endpoint ID pair','diameter','bend radii','fitting ID, kind, center and pose ID','all metrics used by evaluation.score'],
        ignores=['tube/list order','tube traversal direction','arc sampling density'],
        scope='normalized candidate records; different interface or pose identities may remain physically equivalent'),
        interpretation='same finite observed candidate pool; re-ranking does not prove a search method is optimal; development and validation remain separate',machine_ready=False)
    write(root/'cost-pool.json',out);return dict(groups=len(output),candidates=sum(g['candidates'] for g in output))

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,default=DEFAULT)
    subs=parser.add_subparsers(dest='action',required=True)
    for name in ('init','status','analyze','select','pool'):subs.add_parser(name)
    p=subs.add_parser('snapshot');p.add_argument('label')
    for name in ('plan','run'):
        p=subs.add_parser(name);p.add_argument('stage',choices=('screen','layout','cost','validation'));p.add_argument('--limit',type=int)
    args=parser.parse_args();root=args.root.resolve();initialize(root)
    if args.action=='init':out=initialize(root)
    elif args.action=='snapshot':out=source_snapshot(root,args.label)
    elif args.action=='plan':
        specs=plan(root,args.stage);out=dict(stage=args.stage,count=len(specs),budget_seconds=sum(s['budget'] for s in specs))
    elif args.action=='run':out=run(root,args.stage,args.limit)
    elif args.action=='select':out=select_algorithms(root)
    elif args.action=='pool':out=cost_pool(root)
    else:
        report=summarize(root);out={k:report[k] for k in ('stages','tables','paired')}
    print(json.dumps(out,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
