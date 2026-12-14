"""Repeatable local evaluation. Saves failures as well as valid trajectories."""
import argparse,datetime,json,platform,sys
from pathlib import Path
from algorithms import catalog
from planner import EXAMPLES,solve,csv_program,fillet,validate

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--presets',action='store_true',help='Export every built-in scene using its configured algorithm')
    parser.add_argument('--scene',type=int,default=3,help='Zero-based scene index; default 3 is obstacle detour without length limit')
    parser.add_argument('--seeds',default='7,107,207')
    parser.add_argument('--algorithms',default='all')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    if args.presets:tasks=[(f'{i+1:02d}_{p.get("algorithm","auto")}',p) for i,p in enumerate(EXAMPLES)]
    else:
        if not 0<=args.scene<len(EXAMPLES):parser.error('--scene is outside the built-in scene list')
        ids=[x['id'] for x in catalog() if x['available'] and x['id']!='auto'] if args.algorithms=='all' else args.algorithms.split(',')
        tasks=[]
        for seed in map(int,args.seeds.split(',')):
            for alg in ids:
                task={**EXAMPLES[args.scene],'algorithm':alg,'planner_options':{**EXAMPLES[args.scene].get('planner_options',{}),'seed':seed}}
                tasks.append((f'{alg}_seed{seed}',task))
    summary=[]
    for key,task in tasks:
        (args.output/(key+'_input.json')).write_text(json.dumps(task,ensure_ascii=False,indent=2),encoding='utf-8')
        try:
            r=solve(task)
            for c in r['candidates']:fillet(c['vertices'],validate(r['input']))
            (args.output/(key+'_result.json')).write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
            c=r['candidates'][0] if r['candidates'] else None
            if c:(args.output/(key+'_YBC.csv')).write_text(csv_program(c),encoding='utf-8-sig')
            row={'key':key,'scene':task['name'],'requested_algorithm':task.get('algorithm','auto'),
                 'actual_algorithm':r['execution']['actual_algorithm'],'status':r['status'],'seed':r['execution']['options']['seed'],
                 'valid_candidates':r['valid_candidate_count'],'examined_candidates':r['candidate_count'],
                 'elapsed_ms':r['elapsed_ms'],'length_mm':c['developed_length_mm'] if c else None,
                 'bends':c['bend_count'] if c else None,'score':c['score'] if c else None,
                 'input_sha256':r['input_sha256'],'result_file':key+'_result.json'}
        except Exception as e:
            row={'key':key,'scene':task['name'],'requested_algorithm':task.get('algorithm','auto'),'status':'EXECUTION_ERROR','error':str(e)}
            (args.output/(key+'_error.json')).write_text(json.dumps(row,ensure_ascii=False,indent=2),encoding='utf-8')
        summary.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
    record={'created_at':datetime.datetime.now().astimezone().isoformat(),'platform':platform.platform(),'python':sys.version,
            'scope':'Integration smoke check' if args.presets else 'Repeated scene experiment; not a global algorithm ranking',
            'settings':vars(args)|{'output':str(args.output)},'runs':summary}
    (args.output/'summary.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=['# 算法运行记录','','所有成功路线均再次通过公共几何校验。未找到路线与执行错误如实保留。',
           '结果为当前实现和参数下的观察；候选按综合代价选取，长度列不代表该算法的最短长度。','',
           '| 场景 | 实际算法 | 状态 | 耗时 ms | 展开长度 mm | 弯数 |','|---|---|---|---:|---:|---:|']
    for row in summary:
        length='—' if row.get('length_mm') is None else f"{row['length_mm']:.3f}"
        bends='—' if row.get('bends') is None else row['bends']
        lines.append(f"| {row['scene']} | {row.get('actual_algorithm',row['requested_algorithm'])} | {row['status']} | {row.get('elapsed_ms','—')} | {length} | {bends} |")
    (args.output/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
if __name__=='__main__':main()
