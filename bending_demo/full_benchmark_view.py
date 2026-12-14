"""Explicit catalogue coverage. Original preset checks are separate from uniform R5 comparison."""
import base64,csv,json,re,time
from collections import Counter
from pathlib import Path
from benchmark_report import TEMPLATE
if globals().get('_CACHE_VERSION')!=3:_CACHE={}
_CACHE_VERSION=3
ROOT=Path(__file__).parent
def atomic_text(path,text):
    temp=path.with_name(path.name+'.writing');temp.write_text(text,encoding='utf-8')
    # Windows indexers/readers can briefly hold an existing file without delete sharing.
    for attempt in range(30):
        try:temp.replace(path);return
        except PermissionError:
            if attempt==29:raise
            time.sleep(.2)
def detail(r,out):
    key=str(out/r['run_id'])
    if key in _CACHE:return _CACHE[key]
    folder=out/'runs'/r['run_id'];path=folder/'result.json'
    raw=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    task=json.loads((folder/'task.json').read_text(encoding='utf-8'))
    candidates=raw.get('candidates' if r['mode']=='single' else 'solutions',[])
    chosen=candidates[0] if candidates else {};tubes=([chosen] if r['mode']=='single' else chosen['tubes']) if chosen else []
    attempts=raw.get('execution',{}).get('attempts',[])
    failures=[f for a in attempts for f in a.get('failed_connections',[])]
    branches=[];pairs=Counter(tuple(f.get('connection',[])) for f in failures)
    for pair,count in pairs.most_common(5):
        rejected=Counter();stops=Counter()
        for f in failures:
            if tuple(f.get('connection',[]))!=pair:continue
            rejected.update({k:v.get('count',0) for k,v in f.get('rejections',{}).items()})
            stops.update(a.get('termination','unknown') for a in f.get('backend_attempts',[]))
        branches.append(dict(connection=pair,count=count,rejections=dict(rejected),backend_stops=dict(stops)))
    messages=[]
    names={'SHORT_STRAIGHT':'净直段不足','SELF_COLLISION':'自干涉','COLLISION':'碰到障碍','NO_VALID_PIPE':'支路没有合格解','budget_exhausted':'后端预算耗尽','no_free_endpoint_voxel':'端点体素被占用','time_limit':'时间上限','iteration_limit_or_solution':'后端达到迭代限制或返回解','goal_reached':'找到终点','no_route':'有限搜索未找到路线'}
    for cat in ('backend','geometry'):
        for k,v in r.get('diagnostics',{}).get(cat,{}).items():messages.append(names.get(k,k)+' '+str(v))
    if raw.get('search_expansions'):
        count=raw['search_expansions'];limit=raw.get('execution',{}).get('options',{}).get('max_iterations')
        if not r['success'] and r['requested_algorithm']=='astar' and limit is not None and count>=limit:
            messages.append('达到 '+str(limit)+' 个展开状态上限，未返回路线')
        else:messages.append('展开状态 '+str(count))
    if not r['success'] and r['mode']=='network':
        messages.append(f"完成 {r.get('completed_tubes',0)}/{r.get('required_tubes',0)} 根支管")
        if pairs:messages.append('主要受阻连接 '+' ↔ '.join(pairs.most_common(1)[0][0]))
    if r.get('error'):messages.append(r['error'])
    reason='；'.join(messages)
    if r['success']:
        reason='最终方案通过全部几何检查。'+('搜索过程统计（包含未采用的尝试）：'+reason if reason else '')
    elif not reason:reason='当前有限搜索未得到完整合格解'
    d=dict(task=task,geometry={k:raw.get('input',{}).get(k,[]) for k in ('obstacles','capsules')},
           tubes=[{k:t[k] for k in ('id','group','connection','rows','vertices','metrics','roundtrip_position_error_mm') if k in t} for t in tubes],
           fittings=[dict(id=f['id'],kind=f['kind'],center=f['center'],seats=[p['seat'] for p in f['ports']]) for f in chosen.get('fittings',[])],
           bom=chosen.get('bom',[]),connections=chosen.get('connections',[]),branch_diagnostics=branches,
           attempts=[{k:a[k] for k in ('termination','planner_status','expanded_states','primitive_straights_mm','backend_elapsed_s') if k in a} for a in attempts],
           candidates=[{k:c[k] for k in ('id','metrics','evaluation','method') if k in c} for c in candidates],
           reason=reason)
    _CACHE[key]=d;return d
def state(r):
    if r.get('status') in ('EXECUTION_ERROR','WORKER_ERROR'):return '执行异常'
    if r.get('negative'):return '封堵误报' if r['success'] else '封堵：无有效路线'
    if r['success'] and set(r.get('actual_algorithms',{}))=={'analytic_straight'}:return '直连通过'
    return '完整通过' if r['success'] else '未找到完整解'
def generate(record,out,target):
    p=record['protocol'];runs=record['runs'];base=[r for r in runs if r['cohort']=='uniform' and r['phase']=='baseline']
    positive=[r for r in base if not r['negative']];negative=[r for r in base if r['negative']];native=[r for r in runs if r['cohort']=='native']
    stats=dict(baseline_done=len(base),baseline_planned=len(p['cases'])*len(p['algorithms']),
               positive_pass=sum(r['success'] for r in positive),positive_done=len(positive),positive_planned=sum(not c['negative'] for c in p['cases'])*len(p['algorithms']),
               negative_done=len(negative),negative_false_positive=sum(r['success'] for r in negative),
               native_done=len(native),native_planned=len(p['entries']))
    data={**record,'stats':stats,'details':{r['run_id']:detail(r,out) for r in runs}}
    text=json.dumps(data,ensure_ascii=False,allow_nan=False)
    atomic_text(out/'report_data.json',text)
    css=re.sub(r'@font-face\{[^}]*\}', '', TEMPLATE.split('<style>')[1].split('</style>')[0])
    template=(ROOT/'full_report_template.html').read_text(encoding='utf-8')
    js=(ROOT/'full_report.js').read_text(encoding='utf-8')
    logo=base64.b64encode((ROOT/'web/brand/liupanshan-horizontal.png').read_bytes()).decode()
    page=template.replace('__CSS__',css).replace('__LOGO__','data:image/png;base64,'+logo).replace('__DATA__',text.replace('<','\\u003c')).replace('__JS__',js)
    atomic_text(out/'report.html',page);atomic_text(target,page)
    cols=['run_id','cohort','phase','case_id','entry_id','mode','scene_name','requested_algorithm','algorithm_label','actual_algorithms','negative','status','success',
          'radius_mm','min_straight_mm','clearance_mm','seed','budget_s','pipe_search_s','elapsed_s','completed_tubes','required_tubes',
          'length_mm','bend_count','large_c_count','large_c_excess_deg','max_c_deg','large_b_count','large_b_excess_deg','total_b_deg','max_b_deg',
          'fitting_count','connection_count','tube_count','min_clearance_mm','straight_margin_mm','score','validation','record_origin','geometry_sha256']
    with (out/'summary.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,cols,extrasaction='ignore');w.writeheader()
        for r in runs:w.writerow({**r,**r.get('process_parameters',{}),**(r.get('metrics') or {}),
                                 'actual_algorithms':json.dumps(r.get('actual_algorithms',{}),ensure_ascii=False,sort_keys=True)})
    lines=['# 全部场景算法评测','',f"状态：{record['state']}；更新时间：{record['updated_at']}。",'',
           '此前报告仅包含新增3个复杂装配、6项任务；两个算法在此子集均0/6，不能推广到全部示例。','',
           f"全目录：39个示例入口，归并29个不同几何任务；377项统一R5首轮、39项原始预设、22项旧复杂场景补测。",'',
           f"统一首轮完成{len(base)}/377；非封堵任务通过{stats['positive_pass']}/{len(positive)}；预设完成{len(native)}/39。",'',
           '直连通过表示全部管件由公共解析直线求解，指定搜索器没有参与，不作为其绕障能力的证据。','',
           '旧复杂单管首轮的具体停止原因：A*在3项任务均达到100000个展开状态上限；90°基元均耗尽10秒时间。当前R5配置的直段基元为2/7/12 mm。整网必须所有必需支路通过才算成功；完整诊断见各条明细。','',
           '统一参数：φ8×1、R5、最小直段2、间距2 mm。种子17；单管10秒；整网300秒、每管2秒；次数100000、网格25、尝试4、布局12、中间组合3。沿用各场景端口与接头约束；首个完整网络停止。','',
           '原始预设使用自身参数、算法与预算，不参与统一参数排名。负例封堵测试不纳入可行任务分母；未生成有效路线不等于证明无解。已有22项补测不是全目录补测。所有计时任务串行，保留machine_ready=false。','',
           '## 统一参数通过情况','',
           '| 算法 | 单管通过/已测非封堵 | 整网通过/已测非封堵 |','|---|---:|---:|']
    for a in p['algorithms']:
        groups=[[r for r in positive if r['mode']==m and r['requested_algorithm']==a['id']] for m in ('single','network')]
        lines.append('| '+a['label']+' | '+' | '.join(f"{sum(r['success'] for r in g)}/{len(g)}" for g in groups)+' |')
    lines+=['','## 全部明细','',
            '| 运行编号 | 条件 | 场景 | 算法 | R/直段/间距 | 结果 | 秒 | 长度mm | 弯数 | 接头 |','|---|---|---|---|---|---|---:|---:|---:|---:|']
    for r in runs:
        m=r.get('metrics') or {};q=r['process_parameters']
        lines.append(f"| {r['run_id']} | {r['phase']} | {r['scene_name']} | {r['algorithm_label']} | {q['radius_mm']}/{q['min_straight_mm']}/{q['clearance_mm']} | {state(r)} | {r.get('elapsed_s','—')} | {m.get('length_mm','—')} | {m.get('bend_count','—')} | {m.get('fitting_count','—')} |")
    lines+=['','## 未完成与封堵诊断','']+[f"- {r['run_id']}：{data['details'][r['run_id']]['reason']}。" for r in runs if not r['success']]
    (out/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')

