"""Serial reproducible reliability assessment; historical reports stay immutable."""
from __future__ import annotations
import os
for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'):os.environ[key]='1'
import argparse,copy,datetime,hashlib,json,platform,shutil,sys
from pathlib import Path
from run_layout_upgrade import run
from run_complex_benchmarks import write,source_identity
from complex_scenes import network_examples
from actuator_networks import realistic_examples
from network_examples import BASIC_EXAMPLES

ROOT=Path(__file__).resolve().parent

def requests():
    # Identical input, route backend, seed and 60-second ceiling for each pair.
    for seed in (7,17):
        for i,task in enumerate(network_examples(),1):
            for strategy in ('baseline','feedback'):
                p=copy.deepcopy(task);p['planner_options']['seed']=seed
                p['network_options']['layout_strategy']=strategy
                yield dict(id=f'complex_{i}_{strategy}_{seed}',cohort='paired',mode='network',case=f'复杂评测{i}',
                           algorithm=p['algorithm'],strategy=strategy,seed=seed,task=p)
    # Same protocol for open-source backend comparison; reference RRT runs above.
    for algorithm in ('bit_star','eit_star'):
        for i,task in enumerate(network_examples(),1):
            p=copy.deepcopy(task);p['algorithm']=algorithm
            yield dict(id=f'complex_{i}_{algorithm}_17',cohort='backend',mode='network',case=f'复杂评测{i}',
                       algorithm=algorithm,strategy='feedback',seed=17,task=p)
    # Unmodified recommended defaults, plus one additional seed.
    for seed in (7,17):
        for i,task in enumerate(realistic_examples(),1):
            p=copy.deepcopy(task);p['planner_options']['seed']=seed
            yield dict(id=f'real_{i}_{seed}',cohort='defaults',mode='network',case=f'实景{i}',
                       algorithm=p['algorithm'],strategy=p['network_options']['layout_strategy'],seed=seed,task=p)
    for i,task in enumerate(BASIC_EXAMPLES,1):
        p=copy.deepcopy(task)
        # Defaults themselves are checked; the intentionally blocked scene must fail.
        yield dict(id=f'basic_{i}',cohort='functional',mode='network',case=f'基础{i}',algorithm=p['algorithm'],
                   strategy='baseline',seed=p['planner_options']['seed'],expect_valid=i!=7,task=p)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',type=Path,required=True);ap.add_argument('--only',default='')
    args=ap.parse_args();out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    reqs=[r for r in requests() if not args.only or r['cohort'] in args.only.split(',')]
    sources=source_identity();sources['run_reliability.py']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    protocol=dict(schema='network-reliability/2.4',created_at=datetime.datetime.now().astimezone().isoformat(),
        python=sys.version,platform=platform.platform(),process_mode='serial, one native solve at a time',
        sources=sources,requests=reqs,machine_ready=False,
        note='配对使用相同几何/预算/种子。首解对比是单次搜索内的变化，独立于基线对比；墙钟预算并非逐位复现保证。')
    if (out/'protocol.json').exists():raise SystemExit('Use a new output directory; frozen cohorts cannot be overwritten')
    write(out/'protocol.json',protocol)
    for file in sources:
        target=out/'source'/file;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/file,target)
    rows=[]
    for i,req in enumerate(reqs,1):
        if any(hashlib.sha256((ROOT/f).read_bytes()).hexdigest()!=h for f,h in sources.items()):raise RuntimeError('Source changed during serial assessment')
        print(f'START {i}/{len(reqs)} {req["id"]}',flush=True)
        row=run(req,out);result_file=out/'runs'/req['id']/'result.json'
        if result_file.exists():
            result=json.loads(result_file.read_text(encoding='utf-8'));row['placement_comparison']=result.get('layout_comparison')
            row['expected_outcome_passed']=bool(row.get('success'))==req.get('expect_valid',True)
            row['modified_layouts']=sum(a.get('action')!='seed' for a in result['execution']['attempts'])
        rows.append(row);write(out/'summary.json',dict(protocol=protocol,runs=rows,complete=len(rows)==len(reqs)))
        print(req['id'],row['status'],row.get('elapsed_s'),row.get('score'),flush=True)
    print('COMPLETE',sum(r.get('expected_outcome_passed',False) for r in rows),'/',len(rows),flush=True)

if __name__=='__main__':main()
