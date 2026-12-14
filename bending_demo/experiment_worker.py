"""Execute one frozen input with one source tree; no human ratings or extra solver."""
import argparse,gzip,hashlib,json,os,sys,time,traceback
from pathlib import Path

for name in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'):os.environ[name]='1'
ap=argparse.ArgumentParser();ap.add_argument('--source',required=True);ap.add_argument('--input',required=True);ap.add_argument('--output',required=True)
args=ap.parse_args();source=Path(args.source).resolve();destination=Path(args.output).resolve();destination.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(source))
from network_planner import solve_network,verify_solution
import runtime_build
raw=json.loads(Path(args.input).read_text('utf-8-sig'));started=time.monotonic();count=0
receipt=dict(build=runtime_build.identity(),source=str(source),input_sha256=hashlib.sha256(Path(args.input).read_bytes()).hexdigest(),
             python=sys.version,threads={name:os.environ[name] for name in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS')})
try:
    with gzip.open(destination/'candidates.jsonl.gz','wt',encoding='utf-8') as stream:
        def archive(solution,p):
            global count
            stream.write(json.dumps(solution,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n');count+=1
        result=solve_network(raw,candidate_sink=archive)
    receipt['solve_and_archive_ms']=(time.monotonic()-started)*1000
    for solution in result['solutions']:verify_solution(solution,result['input'])
    receipt.update(state='completed',streamed_candidates=count,all_retained_reverified=True,machine_ready=False)
    (destination/'result.json').write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')),encoding='utf-8')
except Exception as ex:
    receipt.update(state='failed',error=str(ex),traceback=traceback.format_exc(),streamed_candidates=count,machine_ready=False)
receipt['total_ms']=(time.monotonic()-started)*1000
(destination/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(receipt,ensure_ascii=False),flush=True)
if receipt['state']!='completed':sys.exit(1)
