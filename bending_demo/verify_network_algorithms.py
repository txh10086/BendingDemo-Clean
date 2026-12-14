"""Same geometry/reference and wall budget across all registered explicit backends."""
import copy,datetime,json
from pathlib import Path
from algorithms import catalog
from network_examples import EXAMPLES
from network_planner import solve_network,normalize,verify_solution
from fittings import digest

def main():
    out=Path(__file__).resolve().parent.parent/'examples'/'network_algorithm_comparison';out.mkdir(parents=True,exist_ok=True)
    task=copy.deepcopy(EXAMPLES[4]);task['network_options'].update(time_limit_s=6,beam_width=2,max_layouts=1)
    task['planner_options'].update(time_limit_s=.3,max_iterations=3000,attempts=1)
    runs=[];baseline=None
    for a in catalog():
        if a['id']=='auto' or not a['available']:continue
        p={**task,'algorithm':a['id']};r=solve_network(p)
        if baseline is None:baseline=r['evaluation_reference']
        assert baseline==r['evaluation_reference']
        normalized,_=normalize(r['input'])
        for solution in r['solutions']:assert verify_solution(copy.deepcopy(solution),normalized)
        run=dict(algorithm=a['id'],result=r);runs.append(run)
        (out/'results.json').write_text(json.dumps(dict(created_at=datetime.datetime.now().astimezone().isoformat(),task=task,reference=baseline,runs=runs),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        print(a['id'],r['status'],r['termination'],r['solution_count'],r['elapsed_ms'],flush=True)
    return runs
if __name__=='__main__':main()
