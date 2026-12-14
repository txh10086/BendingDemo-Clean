"""Serial paired assessment. Keeps the 20260917 reports immutable."""
from __future__ import annotations
import os
for _name in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'):os.environ[_name]='1'
import argparse,copy,csv,datetime,hashlib,html,json,platform,statistics,sys,time,traceback
from pathlib import Path
from algorithms import catalog
from planner import solve,validate,fillet
from network_planner import solve_network,normalize,verify_solution
from evaluation import rank,config
from run_complex_benchmarks import write,source_identity,geometric_identity

ROOT=Path(__file__).resolve().parent
OUT=ROOT.parent/'benchmark_runs/layout_upgrade_20260923/paired_final'

def sources():
    return source_identity()|{'run_layout_upgrade.py':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}

def requests():
    from complex_scenes import single_examples,network_examples
    for seed in (7,17):
        for mode,fixtures in [('single',single_examples()),('network',network_examples())]:
            for i,fixture in enumerate(fixtures,1):
                for algorithm in ('rrt_connect','bit_star','aorrtc'):
                    strategies=('baseline','feedback') if mode=='network' and algorithm=='rrt_connect' else ('baseline',)
                    for strategy in strategies:
                        task=copy.deepcopy(fixture);task['algorithm']=algorithm
                        task['planner_options'].update(seed=seed,time_limit_s=1 if mode=='single' else .6,
                            max_iterations=12000,attempts=1)
                        if mode=='network':task['network_options'].update(time_limit_s=20,max_layouts=10,beam_width=2,
                            layout_strategy=strategy,stop_after_first_solution=False)
                        yield dict(id=f'{mode}_{i}_{algorithm}_{strategy}_{seed}',mode=mode,case=f'复杂评测{i}',
                            algorithm=algorithm,strategy=strategy,seed=seed,task=task)
    task=json.loads((ROOT.parent/'examples/network_layout_feedback.json').read_text(encoding='utf-8'))
    for strategy in ('baseline','feedback'):
        p=copy.deepcopy(task);p['network_options'].update(layout_strategy=strategy,time_limit_s=30,max_layouts=10)
        yield dict(id='placement_'+strategy,mode='network',case='受限安装区专项',algorithm='templates',
            strategy=strategy,seed=p.get('planner_options',{}).get('seed',7),task=p)

def run(request,out):
    folder=out/'runs'/request['id'];write(folder/'task.json',request['task'])
    row={k:v for k,v in request.items() if k!='task'};task=request['task'];start=time.perf_counter()
    try:
        result=solve(task) if row['mode']=='single' else solve_network(task)
        write(folder/'result.json',result)
        candidates=result['candidates'] if row['mode']=='single' else result['solutions']
        p=validate(result['input']) if row['mode']=='single' else normalize(result['input'])[0]
        for c in candidates:
            if row['mode']=='single':
                v=fillet(c['vertices'],p)
                assert len(v['rows'])==len(c['rows'])
                assert all(abs(a[k]-b[k])<1e-6 for a,b in zip(v['rows'],c['rows']) for k in ('Y_mm','B_deg','C_deg','R_mm'))
            else:verify_solution(copy.deepcopy(c),p)
        best=candidates[0] if candidates else None
        row.update(status=result['status'],success=bool(best),termination=result.get('termination','finished'),
            elapsed_s=result['elapsed_ms']/1000,first_complete_s=result['execution'].get('first_complete_ms'),
            score=best['evaluation']['score'] if best and best.get('evaluation') else None,
            metrics=best['metrics'] if best else None,input_sha256=result['input_sha256'],
            geometry_sha256=geometric_identity(p),evaluation_reference=result['evaluation_reference'],
            profile=result['execution']['profile'],layouts=result['execution'].get('attempts',[]) if row['mode']=='network' else [],
            failures=result.get('failures',result.get('rejections',{})),
            missing_connections=(result.get('partial') or {}).get('missing_connections',[]),
            validation='PASS' if best else 'NO_COMPLETE_RESULT',result_file=str(folder.relative_to(out)/'result.json'))
        if row['first_complete_s'] is not None:row['first_complete_s']/=1000
        if row['mode']=='network' and best:
            from collections import Counter
            row['actual_algorithms']=dict(Counter(t['execution']['actual_algorithm'] for t in best['tubes']))
        elif row['mode']=='single':row['actual_algorithms']={result['execution']['actual_algorithm']:1}
        write(folder/'record.json',row)
    except Exception as ex:
        row.update(success=False,status='EXECUTION_ERROR',error=str(ex),elapsed_s=time.perf_counter()-start)
        write(folder/'error.json',dict(error=str(ex),traceback=traceback.format_exc()))
        write(folder/'record.json',row)
    return row

def report(out,protocol,rows):
    grouped={}
    for r in rows:
        if not r['case'].startswith('复杂评测'):continue
        grouped.setdefault((r['mode'],r['algorithm'],r['strategy']),[]).append(r)
    summary=[]
    for (mode,algorithm,strategy),values in sorted(grouped.items()):
        valid=[r for r in values if r.get('success')]
        first=[r['first_complete_s'] for r in valid if r.get('first_complete_s') is not None]
        summary.append(dict(mode=mode,algorithm=algorithm,strategy=strategy,completed=len(valid),total=len(values),
            median_elapsed_s=statistics.median(r['elapsed_s'] for r in values),
            median_first_complete_s=statistics.median(first) if first else None))
    pairs=[]
    for b in rows:
        if b['mode']!='network' or b['strategy']!='baseline' or b['algorithm'] not in ('rrt_connect','templates'):continue
        f=next((r for r in rows if r['case']==b['case'] and r['seed']==b['seed'] and r['algorithm']==b['algorithm'] and r['strategy']=='feedback'),None)
        if f is None:continue
        for key in ('geometry_sha256','evaluation_reference'):
            if key in b and key in f:assert b[key]==f[key],f'配对输入不一致: {b["id"]} / {key}'
        both=b.get('success') and f.get('success')
        pairs.append(dict(case=b['case'],seed=b['seed'],baseline=b['status'],feedback=f['status'],
            baseline_score=b.get('score'),feedback_score=f.get('score'),
            score_improvement_pct=100*(b['score']-f['score'])/b['score'] if both and b['score'] else None,
            length_change_mm=f['metrics']['length_mm']-b['metrics']['length_mm'] if both else None,
            bend_change=f['metrics']['bend_count']-b['metrics']['bend_count'] if both else None))
    data={'protocol':protocol,'runs':rows,'summary':summary,'paired_layouts':pairs,
          'complete':len(rows)==len(protocol['requests']),'machine_ready':False}
    write(out/'summary.json',data);write(ROOT/'web/layout-benchmark.json',data)
    def fmt(x,n=2):return '—' if x is None else f'{x:.{n}f}'
    table=[]
    for r in rows:
        m=r.get('metrics') or {};p=r.get('profile',{});counts=p.get('counters',{})
        table.append([r['case'],r['mode'],r['algorithm'],r['strategy'],r['seed'],r['status'],
            fmt(r.get('elapsed_s')),fmt(r.get('first_complete_s')),fmt(m.get('length_mm')),m.get('bend_count','—'),
            m.get('fitting_count','—'),fmt(r.get('score'),4),counts.get('native_processes',0),counts.get('tube_reuse_hits',0)])
    headers=['场景','模式','算法','布局策略','种子','状态','总耗时 s','整网首解 s','长度 mm','弯数','接头','评分','后端调用','管路复用']
    with (out/'summary.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(headers);w.writerows(table)
    note=('参数：φ8 / 壁厚1 / R5 / 最小直段2 / 间隙2 mm；设备和接头的端部直段要求仍生效。'
          '复杂场景网络预算20 s、单管预算1 s、网络单管后端0.6 s，最多10个布局、beam=2、12000次终止检查上限、一次尝试。'
          '种子7、17，串行执行，BLAS线程数1。20 s是快速回归预算，失败不代表几何无解。专项样例使用模板和30 s预算。'
          '比较布局策略时固定RRT-Connect；比较后端时固定原有枚举策略。所有结果重新独立校验。'
          '这是两个种子的探索性对照，不能作为普遍算法排名；墙钟截断受系统调度影响。'
          'AORRTC使用OMPL 2.0.1 + PR1471 + numerical guards，补丁和代码哈希见协议。')
    summary_headers=['模式','算法','布局策略','完整解 / 已运行','总耗时中位数 s','成功项整网首解中位数 s']
    summary_table=[[r['mode'],r['algorithm'],r['strategy'],f"{r['completed']} / {r['total']}",fmt(r['median_elapsed_s']),fmt(r['median_first_complete_s'])] for r in summary]
    pair_headers=['场景','种子','原枚举','反馈优化','原评分','新评分','评分改善 %','长度变化 mm','弯数变化']
    pair_table=[[r['case'],r['seed'],r['baseline'],r['feedback'],fmt(r['baseline_score'],4),fmt(r['feedback_score'],4),
                 fmt(r['score_improvement_pct']),fmt(r['length_change_mm']),r['bend_change'] if r['bend_change'] is not None else '—'] for r in pairs]
    def md_table(head,table):
        return ['| '+' | '.join(head)+' |','| '+' | '.join(['---']*len(head))+' |']+['| '+' | '.join(str(v) for v in row)+' |' for row in table]
    lines=['# 接头反馈与 AORRTC 对照评测','',note,'',f"完成 {len(rows)}/{len(protocol['requests'])} 项；有效结果 {sum(r.get('success',False) for r in rows)} 项。",'',
        '## 复杂场景汇总','',*md_table(summary_headers,summary_table),'',
        '首解时间只对成功项统计；未完成项仍计入总耗时，不能用成功项时间掩盖失败。','',
        '## 同输入布局对照','',*md_table(pair_headers,pair_table),'',
        '评分越低越好，改善为正表示反馈方案更优；只有两方完整通过才比较质量。失败项不赋予虚构评分。','',
        '## 全部逐项记录','',
        '| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']
    lines+=['| '+' | '.join(str(v) for v in row)+' |' for row in table]
    lines+=['','原始输入、完整结果、失败诊断逐项保存在 runs/<记录ID>/；protocol.json 固定了预算和源文件哈希。','几何验证：machine_ready=false。']
    (out/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    thead=''.join('<th>'+html.escape(h)+'</th>' for h in headers)
    body=''.join('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in row)+'</tr>' for row in table)
    diagnostics=''.join('<details><summary>'+html.escape(r['id'])+'</summary><pre>'+html.escape(json.dumps({
        'input':next(q['task'] for q in protocol['requests'] if q['id']==r['id']),
        'failure':r.get('failures',{}),'error':r.get('error'),'termination':r.get('termination'),
        'actual_algorithms':r.get('actual_algorithms'),'missing':r.get('missing_connections',[]),'layout_trace':r.get('layouts',[]),
        'profile':r.get('profile',{})},ensure_ascii=False,indent=2))+'</pre></details>' for r in rows)
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>接头反馈与 AORRTC 对照评测</title>
<style>body{margin:0;background:#f2f5f8;color:#15334d;font:15px/1.7 "Microsoft YaHei",sans-serif}main{padding:32px;max-width:1640px;margin:auto}h1{border-left:6px solid #f04b16;padding-left:16px}a{color:#0053a5}section{background:white;padding:20px;margin:18px 0;border:1px solid #d8e2ec;border-radius:8px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:13px}th,td{padding:9px;border-bottom:1px solid #dde5ed;white-space:nowrap;text-align:left}th{background:#eaf1f8}pre{white-space:pre-wrap;font-size:12px}summary{cursor:pointer;padding:10px}p{max-width:1300px}</style>
<main><a href="/">返回规划工作台</a> · <a href="/benchmark.html">历史完整评测</a> · <a href="/layout-benchmark.json" download>下载本轮输入与指标 JSON</a><h1>接头反馈与 AORRTC 对照评测</h1>'''
    page+=f'<p>{html.escape(note)}</p><p>完成 {len(rows)}/{len(protocol["requests"])} 项 · 有效结果 {sum(r.get("success",False) for r in rows)} 项 · machine_ready=false</p>'
    def html_table(head,table):
        return '<table><thead><tr>'+''.join('<th>'+html.escape(v)+'</th>' for v in head)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in row)+'</tr>' for row in table)+'</tbody></table>'
    page+='<section class="scroll"><h2>复杂场景汇总</h2>'+html_table(summary_headers,summary_table)+'<p>首解时间只对成功项统计；未完成项仍计入总耗时。专项样例单列，不混入复杂场景完成率。</p></section>'
    page+='<section class="scroll"><h2>同输入布局对照</h2>'+html_table(pair_headers,pair_table)+'<p>评分越低越好，改善为正表示反馈方案更优；只有两方完整通过才比较质量。失败项不赋予虚构评分。</p></section>'
    page+='<section class="scroll"><h2>全部逐项记录</h2><table><thead><tr>'+thead+'</tr></thead><tbody>'+body+'</tbody></table></section>'
    page+='<section><h2>逐项输入、失败诊断与优化轨迹</h2>'+diagnostics+'</section></main></html>'
    (out/'report.html').write_text(page,encoding='utf-8');(ROOT/'web/layout-benchmark.html').write_text(page,encoding='utf-8')

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,default=OUT);ap.add_argument('--resume',action='store_true');ap.add_argument('--report-only',action='store_true')
    args=ap.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=True);path=out/'protocol.json'
    if path.exists():
        protocol=json.loads(path.read_text(encoding='utf-8'))
        if not args.report_only:
            if not args.resume:raise SystemExit('已有协议，请用 --resume 或指定新目录')
            if protocol['source_sha256']!=sources():raise SystemExit('源码已改变，请指定新目录开始评测')
    else:
        protocol={'schema':'layout-upgrade/1.0','created_at':datetime.datetime.now().astimezone().isoformat(),
            'source_sha256':sources(),'requests':list(requests()),'algorithms':catalog(),
            'environment':{'python':sys.version,'platform':platform.platform(),'threads':1,'concurrent_runs':1},
            'patches':json.loads((ROOT/'sources.lock.json').read_text(encoding='utf-8'))['patches']}
        write(path,protocol)
        for name in protocol['source_sha256']:
            dest=out/'frozen_source'/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes((ROOT/name).read_bytes())
        dest=out/'frozen_source/run_layout_upgrade.py';dest.write_bytes(Path(__file__).read_bytes())
    rows=[json.loads(f.read_text(encoding='utf-8')) for f in sorted((out/'runs').glob('*/record.json'))];done={r['id'] for r in rows}
    if not args.report_only:
        for req in protocol['requests']:
            if req['id'] in done:continue
            print('START '+req['id'],flush=True);r=run(req,out);rows.append(r)
            print('DONE '+json.dumps({k:r.get(k) for k in ('id','status','elapsed_s','score')},ensure_ascii=False),flush=True)
            report(out,protocol,rows)
    report(out,protocol,rows)
    print('COMPLETE '+str(out),flush=True)
if __name__=='__main__':main()
