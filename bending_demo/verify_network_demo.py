"""Save actual seven-scenario run records and reviewable exports (no device actions)."""
from pathlib import Path
import copy,datetime,hashlib,json,zipfile,io
from network_examples import BASIC_EXAMPLES as EXAMPLES
from network_planner import solve_network,normalize,verify_solution
from network_jobs import export_zip,rerank_result
from fittings import digest

ROOT=Path(__file__).resolve().parent
OUT=ROOT.parent/'examples'/'network_v2_2'
def write(name,data): (OUT/name).write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')

def main():
    OUT.mkdir(parents=True,exist_ok=True);records=[]
    for i,task in enumerate(EXAMPLES,1):
        r=solve_network(copy.deepcopy(task))
        p,_=normalize(r['input'])
        for s in r['solutions']:assert verify_solution(copy.deepcopy(s),p)
        expected=i!=7
        assert bool(r['solutions'])==expected,(i,r['termination'],r['failures'])
        write(f'{i:02d}_task.json',r['input']);write(f'{i:02d}_result.json',r)
        z=export_zip(r);(OUT/f'{i:02d}_network.zip').write_bytes(z)
        with zipfile.ZipFile(io.BytesIO(z)) as zip_:assert zip_.testzip() is None
        families=sorted({'+'.join(f['kind'] for f in s['fittings']) for s in r['solutions']})
        if i==2:assert 'cross' in families and 'tee+tee' in families,families
        if i==3:assert 'manifold4' in families and 'tee+tee+tee' in families,families
        profiles={}
        for profile in ('balanced','material','bends','fittings','angles'):
            rr=rerank_result(copy.deepcopy(r),{'profile':profile})
            profiles[profile]={'id':rr['solutions'][0]['id'],'metrics':rr['solutions'][0]['metrics'],'score':rr['solutions'][0]['evaluation']} if rr['solutions'] else None
        record=dict(example=i,name=task['name'],status=r['status'],termination=r['termination'],elapsed_ms=r['elapsed_ms'],
            solutions=r['solution_count'],families=families,profiles=profiles,input_sha256=r['input_sha256'],zip_sha256=hashlib.sha256(z).hexdigest(),
            missing_connections=r['partial']['missing_connections'] if r['partial'] else [],machine_ready=r['machine_ready'])
        records.append(record);write('verification.json',dict(generated_at=datetime.datetime.now().astimezone().isoformat(),scenarios=records))
        print(i,r['status'],r['solution_count'],families,r['termination'],r['elapsed_ms'],flush=True)
    # The difficult locked-route example also exercises true seeded RRT, not just analytic direct edges.
    original=json.loads((OUT/'05_result.json').read_text(encoding='utf-8'))
    replay=solve_network(original['input'])
    assert replay['input_sha256']==original['input_sha256']
    assert [s['fingerprint'] for s in replay['solutions']]==[s['fingerprint'] for s in original['solutions']]
    write('replay.json',dict(example=5,input_sha256=replay['input_sha256'],fingerprints=[s['fingerprint'] for s in replay['solutions']],matched=True,
        note='This seeded RRT-Connect run finished before the wall-clock cutoff; cutoff-limited algorithms need statistical repeats.'))
    print('Replay matched. Seven exports validated.',flush=True)

if __name__=='__main__':main()
