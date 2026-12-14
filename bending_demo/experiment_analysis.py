"""Evidence-bounded analyses; never generate, impute, or optimize human scores."""
from __future__ import annotations
import collections,copy,json,math,random
from review_store import canonical,digest,GateError
from experiment_protocol import C0,DEV_SEEDS
from evaluation import config,score,KEYS,PROFILES
TERMS=tuple(KEYS)+('regularity','compactness')

def effective(cfg,available=True):
    cfg=config(cfg);r=cfg['regularity_weight'];c=cfg['compactness_weight'] if available else 0
    return {**{k:v*(1-r-c) for k,v in cfg['weights'].items()},'regularity':r,'compactness':c}

def coefficients_to_config(weights):
    if set(weights)!=set(TERMS) or any(not isinstance(v,(float,int)) or not math.isfinite(v) or v<0 for v in weights.values()):raise ValueError('无效的有效系数')
    total=sum(weights.values())
    if total<=0:raise ValueError('权重不能全零')
    w={k:v/total for k,v in weights.items()};base=sum(w[k] for k in KEYS)
    if base<.1-1e-9:raise ValueError('现有评价接口要求六项基础总权重至少0.10')
    return config(dict(profile='balanced',weights={k:w[k]/base for k in KEYS},regularity_weight=w['regularity'],compactness_weight=w['compactness']))

def drop_terms(cfg,terms):
    weights=effective(cfg)
    for term in terms:weights[term]=0
    return coefficients_to_config(weights)

def ratings(store):
    # Original and repeated presentations are distinct observations. Repeats
    # diagnose intra-rater consistency, not extra experimental sample size.
    with store.connect() as c:
        queue=c.execute('SELECT * FROM queue WHERE active=1 ORDER BY COALESCE(base_batch,batch),ordinal').fetchall();result={};repeats=[];pairs=[]
        for q in queue:
            last=store.latest(c,q['id'])
            if not last or last['action']!='submit':continue
            batch=q['base_batch'] or q['batch'];b=json.loads(last['body']);record=dict(b,queue=q['id'],revision=last['revision'],batch=batch)
            meta=c.execute('SELECT renderer_hash FROM solutions WHERE review_id=?',(q['left_id'],)).fetchone()
            from review_store import renderer_hash
            if meta['renderer_hash']!=renderer_hash():continue
            if q['mode']=='pair':
                if not batch.startswith('calibration'):pairs.append(dict(record,left=q['left_id'],right=q['right_id'],repeat_of=q['repeat_of']))
                continue
            if q['repeat_of']:repeats.append(dict(record,repeat_of=q['repeat_of'],review=q['left_id']));continue
            # Calibration is never silently reused as formal algorithm evidence.
            if batch.startswith('calibration'):continue
            result.setdefault(q['left_id'],record)
        consistency=[]
        for r in repeats:
            original=store.latest(c,r['repeat_of'])
            if not original or original['action']!='submit':continue
            b=json.loads(original['body'])
            consistency.append(dict(queue=r['queue'],original=r['repeat_of'],adoption_agrees=b.get('adoption')==r.get('adoption'),
                score_difference=None if b.get('score') is None or r.get('score') is None else r['score']-b['score'],
                needs_review=(b.get('adoption')!=r.get('adoption') or abs((r.get('score') or 0)-(b.get('score') or 0))>=2),
                review_reason=r.get('review_reason','')))
    return result,consistency,pairs

def build_pool(store):
    from experiment_runner import require_reviewed,completed_runs
    require_reviewed(store,'B12')
    if store.gate('pool:B20'):return store.gate('pool:B20')
    rows=completed_runs(store,'B12');by_scene={}
    for run in rows.values():
        meta=json.loads(run['metadata']);by_scene.setdefault(meta['scene'],{}).setdefault(meta['algorithm'],{})[meta['seed']]=run
    chosen=[];receipts=[]
    with store.connect() as c:
        for scene,algorithms in sorted(by_scene.items()):
            scene_ids=[]
            for algorithm,runs in sorted(algorithms.items()):
                ids=[];missing=[]
                for seed in DEV_SEEDS:
                    run=runs.get(seed)
                    row=c.execute('SELECT s.* FROM run_solutions rs JOIN solutions s ON s.review_id=rs.review WHERE rs.run=? AND rs.recommended=1 AND s.eligible=1',(run['id'],)).fetchone() if run else None
                    if row:ids.append(row['review_id'])
                    else:missing.append(seed)
                # One extra geometry per algorithm: first accepted distinct
                # streamed candidate in seed order, independent of human rating.
                extra=None
                for seed in DEV_SEEDS:
                    run=runs.get(seed)
                    if not run:continue
                    candidates=c.execute('SELECT s.* FROM run_solutions rs JOIN solutions s ON s.review_id=rs.review WHERE rs.run=? AND s.eligible=1 ORDER BY rs.ordinal',(run['id'],)).fetchall()
                    geometries={c.execute('SELECT geometry_id FROM solutions WHERE review_id=?',(x,)).fetchone()[0] for x in ids}
                    extra=next((r['review_id'] for r in candidates if r['geometry_id'] not in geometries),None)
                    if extra:break
                if extra:ids.append(extra)
                scene_ids.extend(ids);receipts.append(dict(scene=scene,algorithm=algorithm,missing_recommended_seeds=missing,extra_found=bool(extra),reviews=ids))
            unique=list(dict.fromkeys(scene_ids))[:12];chosen.extend(unique)
    value=dict(rule='3 seed recommendations + first distinct streamed candidate per algorithm',items=chosen,coverage=receipts)
    if chosen:store.make_queue('B20',chosen,repeats=True)
    store.freeze_gate('pool:B20',value);return value

def weight_design(inactive=(),seed=20261013,around=None,count=96):
    import numpy as np
    rng=np.random.default_rng(seed);active=[k for k in TERMS if k not in inactive]
    if not any(k in KEYS for k in active):return []
    out=[];tries=0
    while len(out)<count and tries<count*100:
        tries+=1
        alpha=np.ones(len(active)) if around is None else np.array([max(.05,around.get(k,0)*60) for k in active])
        values=rng.dirichlet(alpha);weights=dict.fromkeys(TERMS,0.);weights.update(zip(active,map(float,values)))
        try:cfg=coefficients_to_config(weights)
        except ValueError:continue
        out.append(cfg)
    return out

def pool_analysis(store,human,pairs):
    pool=store.gate('pool:B20')
    if not pool:return dict(status='pending_candidate_pool',conclusion=None)
    candidates=[]
    with store.connect() as c:
        for rid in pool['items']:
            row=c.execute("SELECT r.scene,r.metadata FROM runs r JOIN run_solutions rs ON rs.run=r.id WHERE rs.review=? AND r.stage='B12' ORDER BY r.created LIMIT 1",(rid,)).fetchone()
            if not row:continue
            b=store.review_body(rid);p=b['input'];metrics=b['solution'].get('metrics')
            if not metrics:continue
            meta=json.loads(row['metadata']);ref=p['search_reference'];values=score(metrics,config(C0),ref)['normalized']
            candidates.append(dict(review=rid,scene=row['scene'],parent=meta['parent'],metrics=metrics,ref=ref,values=values,human=human.get(rid)))
    missing=[x['review'] for x in candidates if not x['human'] or x['human'].get('adoption')=='information']
    by_scene={}
    for x in candidates:by_scene.setdefault(x['scene'],[]).append(x)
    inactive=[k for k in TERMS if all(max(x['values'].get(k,0) for x in values)-min(x['values'].get(k,0) for x in values)<1e-10 for values in by_scene.values())]
    anchors=[dict(name='C0',config=config(C0))]+[dict(name='preset:'+p,config=config(dict(profile=p))) for p in PROFILES]
    for term in ('length','bends'):
        anchors.append(dict(name='only:'+term,config=coefficients_to_config({k:float(k==term) for k in TERMS})))
    anchors.append(dict(name='length+bends',config=coefficients_to_config({k:.5 if k in ('length','bends') else 0 for k in TERMS})))
    for term in TERMS:
        if term in inactive:continue
        try:anchors.append(dict(name='drop:'+term,config=drop_terms(C0,[term])))
        except ValueError:pass
    anchors.append(dict(name='drop:fittings+connections',config=drop_terms(C0,['fittings','connections'])))
    scanned=[dict(name=f'simplex:{i+1:03d}',config=cfg) for i,cfg in enumerate(weight_design(inactive))]
    designs=anchors+scanned
    def evaluate(design,subset):
        selected=[];correlations=[];cfg=design['config'];local={}
        for x in subset:local.setdefault(x['scene'],[]).append(x)
        costs={x['review']:score(x['metrics'],cfg,x['ref'])['score'] for x in subset}
        for scene,values in local.items():
            best=min(values,key=lambda x:(costs[x['review']],x['review']));h=best['human']
            selected.append(dict(scene=scene,review=best['review'],adopted=h.get('adoption') in ('unchanged','minor') if h else None,score=h.get('score') if h else None))
            usable=[x for x in values if x['human'] and x['human'].get('score') is not None]
            if len(usable)>2 and len({x['human']['score'] for x in usable})>1 and len({costs[x['review']] for x in usable})>1:
                from scipy.stats import spearmanr
                rho=float(spearmanr([-costs[x['review']] for x in usable],[x['human']['score'] for x in usable]).statistic)
                if math.isfinite(rho):correlations.append(dict(scene=scene,rho=rho))
        votes=[]
        for pair in pairs:
            if pair['left'] not in costs or pair['right'] not in costs or pair['repeat_of'] or pair['pair_choice'] not in ('A','B','equal'):continue
            d=costs[pair['left']]-costs[pair['right']];predicted='equal' if abs(d)<1e-9 else 'A' if d<0 else 'B'
            votes.append(dict(queue=pair['queue'],agrees=predicted==pair['pair_choice']))
        adopted=sum(x['adopted'] is True for x in selected);scores=[x['score'] for x in selected if x['score'] is not None]
        return dict(name=design['name'],config=cfg,selected=selected,adopted=adopted,scene_count=len(selected),
            mean_human_score=sum(scores)/len(scores) if scores else None,rank_correlations=correlations,pair_agreement=votes)
    out=dict(status='no_candidates' if not candidates else 'incomplete_ratings' if missing else 'ready_for_user_selection',pool_count=len(candidates),missing=missing,
        unidentifiable={term:'constant within every observed scene; not a universal uselessness claim' for term in inactive},
        normalization='fixed input MST/count; coefficients renormalized jointly, missing equipment reference follows actual config',
        new_terms='requires repeated human defect labels; no terms selected automatically',conclusion=None)
    out['designs']=[dict(name=d['name'],config=d['config']) for d in designs]
    if missing or not candidates:return out
    evaluated=[evaluate(d,candidates) for d in designs]
    key=lambda r:(r['adopted'],r['mean_human_score'] or 0)
    winner=max(evaluated,key=key)
    refined=[dict(name=f'local:{i+1:02d}',config=cfg) for i,cfg in enumerate(weight_design(inactive,around=effective(winner['config']),count=24))]
    out['evaluations']=evaluated+[evaluate(d,candidates) for d in refined]
    # Nested leave-one-mother-out selection: held-out labels do not choose the
    # local refinement centre or candidate weights in that fold.
    folds=[]
    for parent in sorted({x['parent'] for x in candidates}):
        train=[x for x in candidates if x['parent']!=parent];test=[x for x in candidates if x['parent']==parent]
        if not train:continue
        chosen=max((evaluate(d,train) for d in designs),key=key)
        local=[dict(name='fold-local',config=c) for c in weight_design(inactive,around=effective(chosen['config']),count=24)]
        chosen=max([chosen]+[evaluate(d,train) for d in local],key=key)
        folds.append(dict(parent=parent,training_choice=chosen['config'],held_out=evaluate(chosen,test)))
    out['grouped_validation']=folds;out['conclusion']='fixed candidate pool only; requires B30 replanning and independent B5 confirmation'
    return out

def clustered_interval(records,seed=20261013,repeats=2000):
    if any(x['adopted'] is None for x in records):return None
    clusters=collections.defaultdict(list)
    for x in records:clusters[x['parent']].append(int(x['adopted']))
    groups=list(clusters.values())
    if len(groups)<2:return None
    rng=random.Random(seed);values=[]
    for _ in range(repeats):
        selected=[rng.choice(groups) for _ in groups];values.append(sum(map(sum,selected))/sum(map(len,selected)))
    values.sort();return [values[int(.025*repeats)],values[min(repeats-1,int(.975*repeats))]]

def report(store):
    human,consistency,pairs=ratings(store)
    with store.connect() as c:
        runs=c.execute("SELECT * FROM runs WHERE stage NOT IN ('calibration','display_revision') ORDER BY created").fetchall();records=[];latest={}
        for run in runs:
            meta=json.loads(run['metadata']);latest[(run['stage'],meta.get('spec_id',run['id']))]=(run,meta)
        for run,meta in latest.values():
            row=c.execute('SELECT s.* FROM run_solutions rs JOIN solutions s ON s.review_id=rs.review WHERE rs.run=? AND rs.recommended=1',(run['id'],)).fetchone()
            h=human.get(row['review_id']) if row else None;complete=bool(row and row['eligible'])
            adopted=(h['adoption'] in ('unchanged','minor') if h and h['adoption']!='information' else None) if complete else False
            records.append(dict(run=run['id'],stage=run['stage'],parent=meta.get('parent',run['scene']),scene=run['scene'],
                spec=meta.get('spec_id'),algorithm=meta.get('algorithm'),configuration=digest([meta.get('algorithm'),meta.get('cost'),meta.get('params'),meta.get('label')])[:16],
                seed=meta.get('seed'),budget=meta.get('budget'),state=run['state'],complete=complete,adopted=adopted,
                score=h.get('score') if complete and h else None,rating_reference=dict(queue=h['queue'],revision=h['revision']) if h else None,
                error=run['error'],missing_reason='information' if h and h.get('adoption')=='information' else 'unreviewed' if complete and not h else None))
    groups={}
    for r in records:
        if r['stage']=='G00':continue
        groups.setdefault((r['stage'],r['configuration'],r['budget']),[]).append(r)
    summaries=[]
    for (stage,configuration,budget),rows in groups.items():
        manifest=store.root/(stage+'-manifest.json');planned=None
        if manifest.exists():
            specs=json.loads(manifest.read_bytes())['specs'];planned=sum(digest([s['algorithm'],s['cost'],s['params'],s['label']])[:16]==configuration and s['budget']==budget for s in specs)
        missing=sum(r['adopted'] is None for r in rows);complete=not missing and planned==len(rows) and all(r['state'] in ('completed','failed') for r in rows)
        summaries.append(dict(stage=stage,configuration=configuration,algorithm=rows[0]['algorithm'],budget=budget,
            planned=planned,observed=len(rows),delivered=sum(r['complete'] for r in rows),unrated_or_information=missing,
            adopted_observed=sum(r['adopted'] is True for r in rows),human_adoptable_delivery_rate=sum(r['adopted'] is True for r in rows)/len(rows) if complete else None,
            grouped_95_interval=clustered_interval(rows) if complete else None,
            score_distribution=dict(collections.Counter(r['score'] for r in rows if r['score'] is not None)),final=complete))
    paired=[];blocks=collections.defaultdict(list)
    for row in records:blocks[(row['stage'],row['scene'],row['seed'],row['budget'])].append(row)
    for block,rows in blocks.items():
        for i,a in enumerate(rows):
            for b in rows[i+1:]:
                paired.append(dict(block=list(block),a=a['run'],b=b['run'],adoption_difference=int(a['adopted'])-int(b['adopted']) if a['adopted'] is not None and b['adopted'] is not None else None,
                    score_difference=a['score']-b['score'] if a['score'] is not None and b['score'] is not None else None))
    return dict(protocol='single-reviewer/1.0',machine_ready=False,independent_unit='parent_scene_id',raw_runs=records,
        summaries=summaries,paired=paired,repeat_consistency=consistency,pair_votes=pairs,cost_pool=pool_analysis(store,human,pairs),
        scope='one reviewer engineering preference; synthetic holdout; no field acceptance',
        recommendation=None if not summaries or any(not s['final'] for s in summaries) else 'user decision required; compare paired counts and adverse cases')
