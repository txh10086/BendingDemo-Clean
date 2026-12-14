"""Rebuild the six assembly input/model/result snapshots and recheck every route."""
import argparse,datetime,json,platform
from pathlib import Path
from scenes import SPECS,build_scene
from planner import solve,fillet,validate,csv_program

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,required=True);args=ap.parse_args()
    args.output.mkdir(parents=True,exist_ok=True);rows=[]
    for spec in SPECS:
        key=spec[0];built=build_scene({'id':key});task=built['task'];model=built['model']
        result=solve(task);p=validate(result['input'])
        for candidate in result['candidates']:fillet(candidate['vertices'],p)
        witness=fillet(built['validation_witness'],p)
        for suffix,obj in [('input',task),('model',model),('result',result)]:
            (args.output/(key+'_'+suffix+'.json')).write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
        best=result['candidates'][0] if result['candidates'] else None
        if best:(args.output/(key+'_YBC.csv')).write_text(csv_program(best),encoding='utf-8-sig')
        row={'id':key,'name':task['name'],'parts':len(model['parts']),'collision_envelopes':len(p['obstacles']),
             'status':result['status'],'algorithm':result['execution']['actual_algorithm'],
             'valid_candidates':result['valid_candidate_count'],'elapsed_ms':result['elapsed_ms'],
             'length_mm':best['developed_length_mm'] if best else None,'bends':best['bend_count'] if best else None,
             'model_sha256':model['geometry_sha256'],'input_sha256':result['input_sha256'],
             'independent_witness_check':'PASS','witness_length_mm':witness['developed_length_mm'],
             'witness_usage':'Test-only path, never supplied as a planning candidate or seed'}
        rows.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
    summary={'created_at':datetime.datetime.now().astimezone().isoformat(),'platform':platform.platform(),
             'scope':'Six default illustrative assemblies; integration and common geometric validation, not machine acceptance.',
             'runs':rows}
    (args.output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    lines=['# 执行机构场景运行记录','','默认使用模板枚举，所有返回候选再经公共几何校验。测试见证路径未送入规划器。','',
           '| 场景 | 显示部件 | 碰撞包络 | 有效候选 | 展开长度 mm | 弯数 | 耗时 ms |',
           '|---|---:|---:|---:|---:|---:|---:|']
    for r in rows:
        length='—' if r['length_mm'] is None else f"{r['length_mm']:.3f}"
        lines.append(f"| {r['name']} | {r['parts']} | {r['collision_envelopes']} | {r['valid_candidates']} | {length} | {r['bends']} | {r['elapsed_ms']} |")
    lines += ['','几何状态、输入、模型、原始路线和源码哈希见同名 JSON。STEP 与读回检查见 cad 子目录。']
    (args.output/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
if __name__=='__main__':main()

