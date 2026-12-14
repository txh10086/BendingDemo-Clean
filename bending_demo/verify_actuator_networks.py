"""Record real mounted-actuator runs, all complete-solution checks and exports."""
import copy,datetime,hashlib,io,json,zipfile
from pathlib import Path
from actuator_networks import realistic_examples
from network_planner import solve_network,normalize,verify_solution
from network_jobs import export_zip,rerank_result

ROOT=Path(__file__).resolve().parent
OUT=ROOT.parent/'examples'/'actuator_networks'

def write(name,data):
    (OUT/name).write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')

def main():
    OUT.mkdir(parents=True,exist_ok=True);records=[]
    for i,task in enumerate(realistic_examples(),1):
        print('START',i,task['name'],flush=True)
        r=solve_network(task);p,_=normalize(r['input'])
        assert r['solutions'],(i,r['failures'],r['termination'])
        for s in r['solutions']:assert verify_solution(copy.deepcopy(s),p)
        write(f'{i:02d}_task.json',r['input']);write(f'{i:02d}_result.json',r)
        data=export_zip(r);(OUT/f'{i:02d}_network.zip').write_bytes(data)
        with zipfile.ZipFile(io.BytesIO(data)) as z:assert z.testzip() is None
        variants={}
        for s in r['solutions']:
            label='; '.join(x['family']+' @ '+x['zone'] for x in s['layout_summary'] if x['family']!='direct')
            variants.setdefault(label,dict(id=s['id'],length_mm=s['metrics']['length_mm'],bends=s['metrics']['bend_count'],fittings=s['metrics']['fitting_count']))
        if i==1:
            assert len(variants)>=2,variants
            assert {'下侧安装区','上侧安装区'}<={l['zone'] for s in r['solutions'] for l in s['layout_summary']}
            assert {1,2}<={s['metrics']['fitting_count'] for s in r['solutions']}
        preferences={}
        for profile in ('balanced','material','bends','fittings','angles'):
            choice=rerank_result(copy.deepcopy(r),{'profile':profile})['solutions'][0]
            preferences[profile]=dict(id=choice['id'],length_mm=choice['metrics']['length_mm'],bends=choice['metrics']['bend_count'],fittings=choice['metrics']['fitting_count'])
        row=dict(scene=i,name=task['name'],ports=len(task['ports']),groups=len(p['groups']),status=r['status'],
            termination=r['termination'],elapsed_ms=r['elapsed_ms'],solutions=len(r['solutions']),variants=variants,preferences=preferences,
            actual_algorithms=sorted({t['execution']['actual_algorithm'] for s in r['solutions'] for t in s['tubes']}),
            input_sha256=r['input_sha256'],zip_sha256=hashlib.sha256(data).hexdigest(),machine_ready=False)
        records.append(row);write('verification.json',dict(generated_at=datetime.datetime.now().astimezone().isoformat(),scenes=records))
        print('DONE',i,row['solutions'],row['elapsed_ms'],row['variants'],flush=True)
    print('All three mounted scenes independently checked; ZIP CRCs passed.',flush=True)

if __name__=='__main__':main()
