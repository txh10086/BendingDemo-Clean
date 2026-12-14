"""Serial, frozen-input assembly review. Results are never silently overwritten."""
import argparse,copy,json,sys,time,hashlib
from pathlib import Path

def main():
    parser=argparse.ArgumentParser();parser.add_argument('task');parser.add_argument('output');parser.add_argument('--source')
    args=parser.parse_args();target=Path(args.output).resolve()
    if target.exists():raise SystemExit('Output already exists: '+str(target))
    if args.source:sys.path.insert(0,str(Path(args.source).resolve()))
    from network_planner import solve_network,normalize,verify_solution
    from fittings import ROTATIONS
    import network_planner
    root=Path(network_planner.__file__).parent
    task=json.loads(Path(args.task).read_text(encoding='utf-8'));started=time.perf_counter()
    result=solve_network(task);elapsed=time.perf_counter()-started
    p,_=normalize(result['input'])
    for s in result['solutions']:verify_solution(copy.deepcopy(s),p)
    best=next(iter(result['solutions']),None)
    record=dict(status=result['status'],wall_s=elapsed,first_complete_ms=result['execution'].get('first_complete_ms'),
        solution_count=len(result['solutions']),best_metrics=best['metrics'] if best else None,
        families=sorted(set(' + '.join(sorted(f['kind']+('@'+f['mount']['device_port'] if f.get('mount') else '') for f in s['fittings'])) for s in result['solutions'])),
        planes=sorted(set(tuple(abs(row[2]) for row in ROTATIONS[f['orientation']]) for s in result['solutions'] for f in s['fittings'] if f['kind'] in ('tee','cross'))),
        validated=True,algorithm=task['algorithm'],requested_task_sha256=hashlib.sha256(Path(args.task).read_bytes()).hexdigest(),
        source={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in ('planner.py','collision.py','network_planner.py','layout_search.py','fittings.py','evaluation.py')})
    target.mkdir(parents=True);(target/'task.json').write_text(json.dumps(task,ensure_ascii=False,indent=2),encoding='utf-8')
    (target/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    (target/'record.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(record,ensure_ascii=True),flush=True)

if __name__=='__main__':main()
