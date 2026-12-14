"""Validate saved full-catalogue inputs, coverage, metrics, YBC and provenance."""
import argparse,copy,csv,hashlib,io,json,math,zipfile
from collections import Counter,defaultdict
from pathlib import Path
from run_full_benchmarks import DEFAULT,OLD,ROOT,PROCESS,normalized
from run_complex_benchmarks import source_identity,digest,geometric_identity
from audit_complex_benchmarks import check_csv
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def audit(out=DEFAULT,complete=True):
    record=read(out/'summary.json');protocol=read(out/'protocol.json');rows=record['runs']
    assert record['protocol']==protocol
    assert protocol['source_sha256']==source_identity()
    for name,h in protocol['source_sha256'].items():assert sha(out/'frozen_source'/name)==h
    assert len({r['run_id'] for r in rows})==len(rows)
    assert len(protocol['entries'])==39 and len(protocol['cases'])==29
    entries={e['id']:e for e in protocol['entries']};cases={c['id']:c for c in protocol['cases']}
    assert sorted(x for c in cases.values() for x in c['aliases'])==sorted(entries)
    baseline=[r for r in rows if r['cohort']=='uniform' and r['phase']=='baseline']
    native=[r for r in rows if r['cohort']=='native'];retry=[r for r in rows if r['phase']=='retry']
    if complete:
        assert record['state']=='completed'
        assert {(r['case_id'],r['requested_algorithm']) for r in baseline}=={(c,a['id']) for c in cases for a in protocol['algorithms']}
        assert {r['entry_id'] for r in native}==set(entries)
        assert len(rows)==438 and len(baseline)==377 and len(native)==39 and len(retry)==22
    original=read(OLD/'summary.json');original_rows={r['run_id']:r for r in original['runs']}
    references=defaultdict(set);identities=defaultdict(set);programs=0;csvs=0;zips=0;max_error=0.;valid=0;source_reuse=0
    source_hashes=[];errors=[];negative=[]
    for r in rows:
        folder=out/'runs'/r['run_id'];saved=read(folder/'record.json');assert saved==r
        task=read(folder/'task.json')
        if r.get('status') in ('EXECUTION_ERROR','WORKER_ERROR'):
            errors.append(dict(run_id=r['run_id'],error=r.get('error')));assert not r['success'];continue
        result=read(folder/'result.json');assert result['machine_ready'] is False
        assert r['negative']==cases[r['case_id']]['negative']
        if r['cohort']=='uniform':
            assert all(task[k]==v and result['input'][k]==v for k,v in PROCESS.items())
            q=task['planner_options'];assert q['seed']==17
            assert (q['max_iterations'],q['grid_step_mm'],q['attempts'])==(100000,25,4)
            assert q['time_limit_s']==({'single':10,'network':2} if r['phase']=='baseline' else {'single':20,'network':5})[r['mode']]
            if r['mode']=='network':
                n=task['network_options'];assert n['time_limit_s']==(300 if r['phase']=='baseline' else 600)
                assert (n['max_layouts'],n['beam_width'],n['stop_after_first_solution'])==(12,3,True)
            geometry=geometric_identity(normalized(task,r['mode']))
            assert geometry==cases[r['case_id']]['geometry_sha256']==r['geometry_sha256']
            identities[r['case_id']].add(geometry);references[r['case_id']].add(digest(result['evaluation_reference']))
        else:
            e=entries[r['entry_id']]
            assert all(result['input'][k]==e['native_process'][k] for k in PROCESS)
            assert geometric_identity(normalized(task,r['mode']))==geometric_identity(normalized(e['native_task'],r['mode']))
            assert task['algorithm']==e['native_algorithm']
            from algorithms import options
            assert task['planner_options']==options(e['native_task'])[1]
            if r['mode']=='network':
                from network_planner import normalize
                assert task['network_options']==normalize(e['native_task'])[0]['network_options']
        if r['record_origin']=='sealed_complex_batch':
            source=OLD/'runs'/r['original_run_id'];old=original_rows[r['original_run_id']]
            assert sha(source/'result.json')==sha(folder/'result.json')
            assert sha(source/'task.json')==sha(folder/'task.json')
            for k in ('elapsed_s','metrics','status','success','validation','geometry_sha256'):assert r[k]==old[k]
            source_reuse+=1
        candidates=result.get('candidates' if r['mode']=='single' else 'solutions',[])
        assert r['success']==bool(candidates)
        if r['negative']:
            assert not r['success'],'False positive in a blocked scene'
            negative.append(r['run_id'])
        if not candidates:
            assert r['metrics'] is None and r['validation']=='NO_VALID_RESULT';continue
        valid+=1;assert r['validation']=='PASS' and r['metrics']==candidates[0]['metrics']
        clearance=r['metrics']['min_clearance_mm']
        assert clearance is None or clearance>=result['input']['clearance_mm']-1e-5
        assert r['metrics']['straight_margin_mm']>=-1e-5
        for c in candidates:
            tubes=[c] if r['mode']=='single' else c['tubes'];sums=Counter()
            for tube in tubes:
                programs+=1;steps=tube['rows'];length=sum(x['Y_mm']+math.radians(abs(x['C_deg']))*x['R_mm'] for x in steps)
                assert abs(length-tube['developed_length_mm'])<1e-5
                bends=[x for x in steps if x['kind']=='BEND'];sums['length_mm']+=length;sums['bend_count']+=len(bends)
                for name,angles,threshold in [('c',[abs(x['C_deg']) for x in bends],90),('b',[abs(x['B_deg']) for x in bends[1:]],60)]:
                    sums['large_'+name+'_count']+=sum(v>threshold+1e-7 for v in angles)
                    sums['large_'+name+'_excess_deg']+=sum(v-threshold for v in angles if v>threshold+1e-7)
                    sums['total_'+name+'_deg']+=sum(angles)
                assert tube['roundtrip_position_error_mm']<1e-6
            for k,v in sums.items():assert abs(c['metrics'][k]-v)<1e-5,(r['run_id'],k)
            assert c['metrics']['tube_count']==len(tubes)
            if r['mode']=='network':
                assert c['metrics']['fitting_count']==sum(b['quantity'] for b in c['bom'])
                assert len(c['connections'])==len(tubes)
        if r['mode']=='single':
            max_error=max(max_error,check_csv((folder/'YBC.csv').read_text(encoding='utf-8-sig'),candidates[0]));csvs+=1
        else:
            with zipfile.ZipFile(folder/'network.zip') as z:
                assert z.testzip() is None;zips+=1
                for t in candidates[0]['tubes']:
                    max_error=max(max_error,check_csv(z.read('YBC/'+t['id']+'.csv').decode('utf-8-sig'),t));csvs+=1
        source_hashes.append(dict(run_id=r['run_id'],result_sha256=sha(folder/'result.json'),task_sha256=sha(folder/'task.json')))
    assert all(len(x)==1 for x in identities.values()) and all(len(x)==1 for x in references.values())
    assert source_reuse==100
    exported=list(csv.DictReader((out/'summary.csv').open(encoding='utf-8-sig',newline='')))
    assert {r['run_id'] for r in exported}=={r['run_id'] for r in rows}
    rows_by_id={r['run_id']:r for r in rows}
    for item in exported:
        assert json.loads(item['actual_algorithms'])==rows_by_id[item['run_id']].get('actual_algorithms',{})
    view=read(out/'report_data.json');assert view['runs']==rows
    for r in rows:
        if r['run_id'] in view['details']:
            assert view['details'][r['run_id']]['task']==read(out/'runs'/r['run_id']/'task.json')
    browser_csv=out/'ui_qa/browser_S05_lattice_YBC.csv'
    if browser_csv.is_file():
        browser_tube=read(out/'runs/uniform_S05_state_lattice/result.json')['candidates'][0]
        assert check_csv(browser_csv.read_text(encoding='utf-8-sig'),browser_tube)<1e-5
    if complete:assert len(negative)==28
    status='PASS' if complete and not errors else 'PARTIAL_AUDIT_PASS' if not errors else 'ERRORS_RECORDED'
    findings=dict(status=status,completed=complete,total_records=len(rows),uniform_baseline=len(baseline),native_presets=len(native),
                  old_retries=len(retry),sealed_records_verified=source_reuse,successful_runs=valid,negative_no_false_positive=len(negative),
                  ybc_programs_checked=programs,exported_csvs_checked=csvs,network_zips_crc_checked=zips,
                  max_csv_reconstruction_error_mm=max_error,execution_errors=errors,successful_result_hashes=source_hashes,
                  machine_ready=False)
    (out/'acceptance.json').write_text(json.dumps(findings,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in findings.items() if k!='successful_result_hashes'},ensure_ascii=False),flush=True)
    return findings
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,default=DEFAULT);ap.add_argument('--allow-incomplete',action='store_true');args=ap.parse_args()
    audit(args.output.resolve(),not args.allow_incomplete)

