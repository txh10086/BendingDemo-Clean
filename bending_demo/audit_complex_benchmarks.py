"""Audit saved experiment artifacts without rerunning timed solvers."""
from __future__ import annotations
import argparse, csv, hashlib, io, json, math, zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT=Path(__file__).resolve().parent
def read(path):return json.loads(path.read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def near(a,b):assert abs(a-b)<1e-5,(a,b)
def check_csv(text,tube):
    from planner import reconstruct,dist,sub
    exported=list(csv.DictReader(io.StringIO(text)))
    assert len(exported)==len(tube['rows'])
    for a,b in zip(exported,tube['rows']):
        assert a['kind']==b['kind'] and int(a['step'])==b['step']
        for key in ('Y_mm','B_deg','C_deg','R_mm'):
            a[key]=float(a[key]);assert abs(a[key]-b[key])<1e-7
    vertices=tube['vertices']
    position,_=reconstruct(exported,vertices[0],sub(vertices[1],vertices[0]))
    error=dist(position,vertices[-1]);assert error<1e-5,error
    return error

def audit(out,complete=True):
    summary=read(out/'summary.json');protocol=read(out/'protocol.json');rows=summary['runs']
    assert summary['protocol']==protocol
    identifiers=[r['run_id'] for r in rows];assert len(set(identifiers))==len(identifiers)
    baseline=[r for r in rows if r['phase']=='baseline'];retry=[r for r in rows if r['phase']=='retry']
    if complete:
        assert summary['state']=='completed'
        expected={(m,s,a['id']) for m in ('single','network') for s in (1,2,3) for a in protocol['algorithms']}
        assert {(r['mode'],r['scene'],r['requested_algorithm']) for r in baseline}==expected
        expected_retry={(r['mode'],r['scene'],r['requested_algorithm']) for r in baseline if not r['success']
                        and not(r['requested_algorithm']=='templates' and r['termination']=='finished')}
        assert {(r['mode'],r['scene'],r['requested_algorithm']) for r in retry}==expected_retry
    for name,hash_ in protocol['source_sha256'].items():
        assert sha(out/'frozen_source'/name)==hash_,name
        assert sha(ROOT/name)==hash_,name
    references=defaultdict(set);identities=defaultdict(set);scene_hashes=defaultdict(set);ybc_programs=0;zip_files=0;verified_candidates=0
    max_ybc=0;max_csv_ybc=0;csv_count=0;records=[]
    for row in rows:
        folder=out/'runs'/row['run_id'];assert read(folder/'record.json')==row
        task=read(folder/'task.json');request=read(folder/'request.json');assert request['task']==task
        for key,value in protocol['process_parameters'].items():assert task[key]==value,(row['run_id'],key)
        assert task['planner_options']['seed']==17
        assert task['algorithm']==row['requested_algorithm']
        assert task['planner_options']['max_iterations']==100000
        assert task['planner_options']['grid_step_mm']==25
        assert task['planner_options']['attempts']==4
        assert task['planner_options']['time_limit_s']==({'single':10,'network':2} if row['phase']=='baseline' else {'single':20,'network':5})[row['mode']]
        if row['mode']=='network':
            assert task['network_options']['time_limit_s']==(300 if row['phase']=='baseline' else 600)
            assert task['network_options']['stop_after_first_solution'] is True
            assert task['network_options']['max_layouts']==12
            assert task['network_options']['beam_width']==3
        pair=(row['mode'],row['scene'])
        identities[pair].add(row.get('geometry_sha256'))
        references[pair].add(json.dumps(row.get('evaluation_reference'),sort_keys=True))
        if row['status'] in ('WORKER_ERROR','EXECUTION_ERROR'):
            raise AssertionError('Unresolved execution error: '+row['run_id'])
        result=read(folder/'result.json')
        assert result['machine_ready'] is False
        for key,value in protocol['process_parameters'].items():assert result['input'][key]==value
        scene_hashes[row['scene']].add(result['input']['scene_geometry_sha256'])
        candidates=result['candidates'] if row['mode']=='single' else result['solutions']
        assert row['success']==bool(candidates)
        if not row['success']:
            assert row['metrics'] is None and row['validation']=='NO_VALID_RESULT'
            continue
        assert row['validation']=='PASS' and row['metrics']==candidates[0]['metrics']
        assert row['metrics']['min_clearance_mm']>=2-1e-5
        assert row['metrics']['straight_margin_mm']>=-1e-5
        for c in candidates:
            tubes=[c] if row['mode']=='single' else c['tubes'];verified_candidates+=1
            sums=Counter()
            for t in tubes:
                ybc_programs+=1
                length=sum(r['Y_mm']+math.radians(abs(r['C_deg']))*r['R_mm'] for r in t['rows'])
                near(length,t['developed_length_mm'])
                bend_rows=[r for r in t['rows'] if r['kind']=='BEND']
                sums['length_mm']+=length;sums['bend_count']+=len(bend_rows)
                cs=[abs(r['C_deg']) for r in bend_rows];bs=[abs(r['B_deg']) for r in bend_rows[1:]]
                for prefix,angles,threshold in [('c',cs,90),('b',bs,60)]:
                    sums['large_'+prefix+'_count']+=sum(x>threshold+1e-7 for x in angles)
                    sums['large_'+prefix+'_excess_deg']+=sum(x-threshold for x in angles if x>threshold+1e-7)
                    sums['total_'+prefix+'_deg']+=sum(angles)
                max_ybc=max(max_ybc,t['roundtrip_position_error_mm'])
            for key in ['length_mm','bend_count','large_c_count','large_b_count','large_c_excess_deg',
                        'large_b_excess_deg','total_c_deg','total_b_deg']:near(sums[key],c['metrics'][key])
            assert c['metrics']['tube_count']==len(tubes)
            if row['mode']=='network':
                assert c['metrics']['fitting_count']==sum(x['quantity'] for x in c['bom'])
                assert len(c['connections'])==len(tubes)
        if row['mode']=='network':
            with zipfile.ZipFile(folder/'network.zip') as z:
                assert z.testzip() is None;zip_files+=1
                for tube in candidates[0]['tubes']:
                    max_csv_ybc=max(max_csv_ybc,check_csv(z.read('YBC/'+tube['id']+'.csv').decode('utf-8-sig'),tube));csv_count+=1
        else:
            max_csv_ybc=max(max_csv_ybc,check_csv((folder/'YBC.csv').read_text(encoding='utf-8-sig'),candidates[0]));csv_count+=1
        records.append(dict(run_id=row['run_id'],result_sha256=sha(folder/'result.json'),
                            task_sha256=sha(folder/'task.json'),validated_candidates=len(candidates)))
    assert all(len(v)==1 for v in references.values())
    assert all(len(v)==1 and None not in v for v in identities.values())
    assert all(len(v)==1 for v in scene_hashes.values())
    assert max_ybc<1e-6
    coverage=[]
    for algorithm in protocol['algorithms']:
        entry=dict(id=algorithm['id'],label=algorithm['label'])
        for mode in ('single','network'):
            b=[r for r in baseline if r['mode']==mode and r['requested_algorithm']==algorithm['id']]
            t=[r for r in retry if r['mode']==mode and r['requested_algorithm']==algorithm['id']]
            entry[mode]=dict(baseline_pass=sum(r['success'] for r in b),baseline_total=len(b),
                            recovered=sum(r['success'] for r in t),retry_total=len(t),
                            passed_scenes=sorted({r['scene'] for r in b+t if r['success']}))
        coverage.append(entry)
    findings=dict(state='PASS' if complete else 'PARTIAL_AUDIT_PASS',baseline_count=len(baseline),
                  baseline_pass=sum(r['success'] for r in baseline),retry_count=len(retry),
                  recovered=sum(r['success'] for r in retry),
                  unique_pass=sum(r['success'] for r in baseline+retry),
                  elapsed_solver_s=sum(r['elapsed_s'] for r in rows),
                  source_hashes_checked=len(protocol['source_sha256']),paired_inputs_checked=len(identities),
                  verified_candidates=verified_candidates,ybc_programs_checked=ybc_programs,
                  max_ybc_position_error_mm=max_ybc,network_zips_crc_checked=zip_files,
                  exported_csv_programs_checked=csv_count,max_csv_reconstruction_error_mm=max_csv_ybc,
                  coverage=coverage,successful_result_hashes=records,machine_ready=False)
    (out/'acceptance.json').write_text(json.dumps(findings,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in findings.items() if k not in ('coverage','successful_result_hashes')},ensure_ascii=False))
    return findings

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,default=ROOT.parent/'benchmark_runs/complex_20260917')
    ap.add_argument('--allow-incomplete',action='store_true');args=ap.parse_args()
    audit(args.output.resolve(),complete=not args.allow_incomplete)
