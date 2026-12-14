"""Self-contained interactive report for the fixed complex-scene experiment."""
import base64,html,json
from collections import Counter
from pathlib import Path

def analyze(record,out):
    runs=record['runs'];coverage=[];leaders=[];failures={};geometry={};fittings={};branch_diagnostics={}
    for algorithm in record['protocol']['algorithms']:
        row={'algorithm':algorithm['label']}
        for mode in ('single','network'):
            baseline=[r for r in runs if r['mode']==mode and r['phase']=='baseline' and r['requested_algorithm']==algorithm['id']]
            retries=[r for r in runs if r['mode']==mode and r['phase']=='retry' and r['requested_algorithm']==algorithm['id']]
            row[mode]={'baseline':sum(r['success'] for r in baseline),'recovered':sum(r['success'] for r in retries),'total':len(baseline)}
        coverage.append(row)
    for mode in ('single','network'):
        for scene in (1,2,3):
            cohort=[r for r in runs if r['phase']=='baseline' and r['mode']==mode and r['scene']==scene]
            valid=[r for r in cohort if r['success']]
            row={'mode':mode,'scene':scene,'completed':len(cohort),'passed':len(valid)}
            for source in cohort:
                raw_path=out/'runs'/source['run_id']/'result.json'
                if raw_path.is_file():
                    raw=json.loads(raw_path.read_text(encoding='utf-8'))['input']
                    geometry[f'{mode}_{scene}']={k:raw.get(k,[]) for k in ('obstacles','capsules')}
                    break
            for key in ('elapsed_s','length_mm','bend_count','score'):
                value=lambda r:r.get(key,r['metrics'].get(key))
                if valid:
                    best=min(value(r) for r in valid)
                    row[key]={'value':best,'algorithms':[r['algorithm_label'] for r in valid if abs(value(r)-best)<1e-7]}
            leaders.append(row)
    translations={'SHORT_STRAIGHT':'净直段不足','SELF_COLLISION':'管件自碰撞','COLLISION':'碰到障碍',
                  'NO_VALID_PIPE':'部分支路未得到合格管件','BUDGET_EXHAUSTED':'整网预算耗尽',
                  'no_free_endpoint_voxel':'端点附近体素被保守包络占用','budget_exhausted':'后端搜索预算耗尽',
                  'time_limit':'后端达到时间限制'}
    for r in runs:
        if r['success']:
            if r['mode']=='network':
                raw=json.loads((out/'runs'/r['run_id']/'result.json').read_text(encoding='utf-8'))
                fittings[r['run_id']]=[{'id':f['id'],'kind':f['kind'],'center':f['center'],
                                      'seats':[p['seat'] for p in f['ports']]} for f in raw['solutions'][0]['fittings']]
            continue
        messages=[];diag=r.get('diagnostics',{})
        raw_path=out/'runs'/r['run_id']/'result.json'
        if r['mode']=='single' and r['requested_algorithm']=='astar' and raw_path.is_file():
            result=json.loads(raw_path.read_text(encoding='utf-8'))
            expanded=result.get('search_expansions',0)
            if expanded>=100000:messages.append('展开 100000 个状态后仍未到达终点，达到次数上限')
        for category in ('backend','geometry'):
            for code,count in diag.get(category,{}).items():
                if code in translations:messages.append(translations[code]+f'（{count}）')
        if r['mode']=='network':
            raw=json.loads(raw_path.read_text(encoding='utf-8')) if raw_path.is_file() else {}
            details=[f for layout in raw.get('execution',{}).get('attempts',[]) for f in layout.get('failed_connections',[])]
            pairs=Counter(tuple(f.get('connection',[])) for f in details)
            branch_diagnostics[r['run_id']]=[]
            for connection,count in pairs.most_common(5):
                matching=[f for f in details if tuple(f.get('connection',[]))==connection]
                rejected=Counter();backends=Counter()
                for f in matching:
                    rejected.update({k:v.get('count',0) for k,v in f.get('rejections',{}).items()})
                    backends.update(a.get('termination','unknown') for a in f.get('backend_attempts',[]))
                branch_diagnostics[r['run_id']].append(dict(connection=list(connection),recorded_failures=count,
                    geometry_rejections=dict(rejected),backend_stops=dict(backends),
                    max_recorded_expansions=max((max([f.get('search_expansions',0)]+[a.get('expanded_states',0) for a in f.get('backend_attempts',[])]) for f in matching),default=0)))
            if pairs:
                main=pairs.most_common(1)[0][0]
                messages.append('主要失败连接：'+' ↔ '.join(main))
            rejection_codes={k for f in details for k in f.get('rejections',{})}
            if rejection_codes:messages.append('支路拒绝原因：'+'、'.join(translations.get(k,k) for k in sorted(rejection_codes)))
            messages.append(f"诊断网络完成 {r.get('completed_tubes',0)}/{r.get('required_tubes',0)} 根管")
            if r.get('unconnected_ports'):messages.append('未连通气口：'+', '.join(r['unconnected_ports']))
        failures[r['run_id']]='；'.join(messages) or '本次有限搜索未获得通过全部检查的结果，详见原始记录'
    return dict(coverage=coverage,leaders=leaders,failures=failures,geometry=geometry,fittings=fittings,branch_diagnostics=branch_diagnostics)

def generate_report(record,out,web_target):
    runs=record['runs'];protocol=record['protocol'];baselines=[r for r in runs if r['phase']=='baseline']
    analysis=analyze(record,out)
    (out/'analysis.json').write_text(json.dumps(analysis,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    lines=['# 复杂场景全部算法评测','',f"更新时间：{record['updated_at']}；状态：{record['state']}。",
        '', '## 统一条件','',
        '- 3 个复杂装配，各提供单管与多气口任务；13 个入口（12 个指定入口 + 自动模式单列），首轮共 78 项。',
        '- 工艺参数：外径 8 mm、壁厚 1 mm、中心线半径 5 mm、最小净直段 2 mm、外壁安全间距 2 mm。',
        '- 接头插入深度与端部安装直段另行检查，设备接口为 12 mm / 25 mm。',
        '- 首轮：单管后端 10 s；整网 300 s、每管后端 2 s。失败补测：单管 20 s；整网 600 s、每管 5 s。',
        '- 种子 17，最多 100000 次、网格 25 mm、4 次采样尝试；整网 12 套布局、中间组合 3。',
        '- 整网以首个完整通过检查的网络为停止条件；单管按统一均衡评分选择候选。',
        '- 串行运行。耗时包含搜索、弯管适配和求解内检查；导出及独立复核另计。',
        '- 几何、评价基准及种子在不同算法间保持一致，结果保存来源哈希及实际算法。',
        '', '## 结果解释','',
        '覆盖率表示这一组固定场景中通过的数量，不是多随机种子的成功概率。补测单列，不能当作与首轮相同预算的胜出。自动模式、SLSQP模板初值和公共直连的实际调用均单独记录。失败指标留空；未找到解不证明不存在可行路线。保留 machine_ready=false。','',
        f"首轮已完成 {len(baselines)}/78，通过 {sum(r['success'] for r in baselines)} 项；补测已完成 {len(runs)-len(baselines)} 项。",'',
        '| 阶段 | 模式 / 场景 | 算法 | 通过 | 耗时 s | 长度 mm | 弯数 | 大 C / 大 B 次数 | 接头 | 管件 |',
        '|---|---|---|---|---:|---:|---:|---:|---:|---:|']
    def fmt(v):return '—' if v is None else f'{v:.2f}'
    for r in runs:
        m=r.get('metrics') or {}
        lines.append(f"| {r['phase']} | {r['mode']} / {r['scene']} | {r['algorithm_label']} | {'是' if r['success'] else r['status']} | {fmt(r.get('elapsed_s'))} | {fmt(m.get('length_mm'))} | {m.get('bend_count','—')} | {m.get('large_c_count','—')} / {m.get('large_b_count','—')} | {m.get('fitting_count','—')} | {m.get('tube_count','—')} |")
    (out/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    conclusion=['# 本轮评测解读','',f"状态：{record['state']}；更新时间：{record['updated_at']}。",'',
                '以下为 3 个固定场景的覆盖数量，分开统计单管和整网。首轮和追加预算不能混为同预算排名。','',
                '| 算法入口 | 单管首轮 | 单管补测救回 | 整网首轮 | 整网补测救回 |',
                '|---|---:|---:|---:|---:|']
    for r in analysis['coverage']:
        s,n=r['single'],r['network']
        conclusion.append(f"| {r['algorithm']} | {s['baseline']}/{s['total']} | {s['recovered']} | {n['baseline']}/{n['total']} | {n['recovered']} |")
    conclusion+=['','## 首轮同任务比较','',
                 '仅比较同一模式、场景及预算的已通过结果。各项指标取自每个入口均衡偏好推荐的同一方案。整网统一在首个合格网络处停止；下列领先项只针对本轮这些推荐方案。']
    for r in analysis['leaders']:
        conclusion+=['',f"### {'单管' if r['mode']=='single' else '整网'}场景 {r['scene']}（完成 {r['completed']}/13，通过 {r['passed']}）",'']
        for key,label,unit in [('elapsed_s','耗时最少','s'),('length_mm','用管最短','mm'),('bend_count','弯数最少','次'),('score','均衡评分最低','')]:
            if key in r:conclusion.append(f"- {label}：{'、'.join(r[key]['algorithms'])}，{r[key]['value']:.3f} {unit}。")
    conclusion+=['','## 未通过项的具体限制','']
    conclusion += [f'- `{run}`：{reason}。' for run,reason in analysis['failures'].items()]
    conclusion+=['','## 下一轮应优先验证什么','',
        '- 有界 A* 与基元搜索：检查状态数、基元步长和接口约束对搜索规模的影响；另设调参或改版实验，不能把其结果混入本轮固定条件。',
        '- Theta*：定位保守体素占用的接口，评估更合适的分辨率与出管锚点。',
        '- 已找到折线但弯管检查拒绝的任务：优先检查端部直段、自干涉及折线转圆弧的适配，不宜只增加整网秒数。',
        '- 用更多随机种子复测已通过入口，检查稳定性。本轮失败不证明几何无解，也不代表相应算法在其他实现中的能力上限。',
        '', '支路诊断中的次数是保存的布局与布管尝试记录数，可能重复同一连接；它不是独立随机试验次数。']
    conclusion+=['','一轮固定种子不能得出稳定成功概率或全局最优结论。工艺参数为 φ8 × 1、R5、最小直段 2、安全间距 2 mm；仅验证几何，machine_ready=false。']
    (out/'conclusions.md').write_text('\n'.join(conclusion)+'\n',encoding='utf-8')
    payload=json.dumps({**record,'analysis':analysis},ensure_ascii=False,allow_nan=False).replace('<','\\u003c')
    logo_path=Path(__file__).parent/'web/brand/liupanshan-horizontal.png'
    logo='data:image/png;base64,'+base64.b64encode(logo_path.read_bytes()).decode()
    page=TEMPLATE.replace('__LOGO__',logo).replace('__DATA__',payload)
    (out/'report.html').write_text(page,encoding='utf-8')
    web_target.write_text(page,encoding='utf-8')

TEMPLATE=r"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>复杂场景算法评测 · 六盘山实验室</title><style>
@font-face{font-family:SourceHan;src:url('/brand/SourceHanSansCN-VF.woff2') format('woff2');font-display:swap}
*{box-sizing:border-box}body{margin:0;background:#f2f4f7;color:#3e3a39;font:14px/1.7 SourceHan,"Microsoft YaHei",sans-serif}
header{background:#fff;border-bottom:6px solid #004386;padding:24px max(24px,calc((100vw - 1660px)/2));display:flex;align-items:center;gap:32px}
header img{width:280px;height:auto}h1{margin:0;font-size:30px;line-height:1.4;color:#10386b}header p{margin:4px 0 0;color:#657285}
main{max-width:1680px;margin:auto;padding:24px}h2{color:#004386;font-size:18px;margin:0 0 14px}
section{background:white;border:1px solid #dce3eb;border-radius:5px;padding:22px;margin-bottom:20px}
.intro{display:flex;gap:24px;justify-content:space-between;align-items:flex-start}.intro p{margin:6px 0}
.tag{display:inline-block;background:#eef4fb;color:#004386;padding:3px 9px;border-radius:3px;margin-right:7px;font-size:12px}
.note{color:#657285;font-size:13px}.banner{border-left:4px solid #e94709;padding-left:16px}.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin:20px 0}
.stat{background:#fff;border:1px solid #dce3eb;padding:16px}.stat b{display:block;color:#004386;font-size:27px}.stat span{color:#657285}
button,select,a.button{font:inherit;font-size:13px;border:1px solid #cbd6e2;background:white;color:#004386;border-radius:4px;padding:9px 13px;cursor:pointer;text-decoration:none;display:inline-block}
button:hover,a.button:hover{background:#eef4fb}select{max-width:100%}.actions{display:flex;gap:8px;flex-wrap:wrap}.controls{display:flex;gap:16px;flex-wrap:wrap;margin-bottom:18px}label{font-size:12px;color:#657285}label select{display:block;margin-top:5px}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:12px;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:11px 12px;border-bottom:1px solid #e0e7ee;text-align:right}th{background:#edf3fa;color:#004386;font-weight:600}
.result-grid{max-height:560px;overscroll-behavior:contain}
th:first-child,td:first-child{text-align:left}thead{position:sticky;top:0}td.left{text-align:left}.success{color:#004386;background:#edf5ff}.failure{color:#9b410f;background:#fff2eb}.pending{color:#8b95a3;background:#f8f9fb}
.heat td{text-align:center;min-width:95px}.heat td:first-child{text-align:left}.legend{display:flex;gap:18px;margin-top:12px;flex-wrap:wrap}.legend span{padding:3px 8px}
.reason{white-space:normal;max-width:320px;min-width:170px;font-size:12px}details{border-top:1px solid #dce3eb;padding-top:12px;margin-top:14px}summary{cursor:pointer;color:#004386}
pre{white-space:pre-wrap;word-break:break-word;font-size:12px;background:#f4f7fa;padding:16px;max-height:380px;overflow:auto}
#preview{display:none}svg{width:100%;height:auto;max-height:340px;background:#f7f9fc;border:1px solid #dce3eb}footer{padding:12px 0;color:#657285;font-size:12px}
@media(max-width:800px){header{flex-direction:column;align-items:flex-start;gap:18px}header img{width:240px}h1{font-size:26px}main{padding:14px}section{padding:16px}.intro{flex-direction:column}.stats{grid-template-columns:repeat(2,1fr)}}
</style></head><body><header><img src="__LOGO__" alt="六盘山实验室"><div><h1>复杂场景算法评测</h1><p>单管与多气口网络 · 同场景、多指标、结果可复核</p></div></header>
<main><section class="intro"><div class="banner"><h2 id="state"></h2><p><span class="tag">φ8 × 1 mm</span><span class="tag">R5</span><span class="tag">净直段 ≥ 2 mm</span><span class="tag">外壁间距 ≥ 2 mm</span><span class="tag">种子 17</span></p>
<p class="note">接头插入 12 mm、接口安装直段 25 mm 单独约束。大 C：|C| &gt; 90°；大 B：后续 |B| &gt; 60°，初始定位 B 单列。</p><p id="updated" class="note"></p></div>
<div class="actions"><a class="button" href="/">返回规划工作台</a><button id="refresh">刷新进度</button><button id="csv">导出明细 CSV</button><button id="json">导出评测 JSON</button></div></section>
<div class="stats"><div class="stat"><b id="done"></b><span>首轮完成 / 计划</span></div><div class="stat"><b id="valid"></b><span>首轮完整通过</span></div><div class="stat"><b id="retry"></b><span>追加预算通过 / 补测</span></div><div class="stat"><b id="wall"></b><span>累计求解时间</span></div></div>
<section><h2>场景覆盖矩阵</h2><p class="note">每格是一项固定输入实验。先显示首轮状态，补测通过时标为“补测通过”；这不是随机试验成功率。单管与整网的总长度不作直接对比。</p><div class="scroll"><table class="heat"><thead><tr><th>算法入口</th><th>单管①</th><th>单管②</th><th>单管③</th><th>整网①</th><th>整网②</th><th>整网③</th></tr></thead><tbody id="coverage"></tbody></table></div>
<div class="legend"><span class="success">首轮通过</span><span class="failure">未通过 / 补测通过</span><span class="pending">待运行</span></div></section>
<section><h2>同一任务的指标领先项</h2><p class="note">仅使用统一首轮预算下已通过的结果；不同目标可能对应不同算法。各项只代表本轮候选，完成数量不足 13 时仍为阶段结果。点击任务可在工作台载入场景并修改参数。</p><div class="scroll"><table><thead><tr><th>任务</th><th>已完成 / 通过</th><th>耗时最少</th><th>用管最短</th><th>弯数最少</th><th>均衡评分最低</th></tr></thead><tbody id="leaders"></tbody></table></div></section>
<section><h2>多维度结果</h2><div class="controls">
<label>任务模式<select id="mode"><option value="">全部</option><option value="single">单管</option><option value="network">多气口网络</option></select></label>
<label>场景<select id="scene"><option value="">全部</option><option value="1">① 双层桥架与侧置接线箱</option><option value="2">② 检修门与交叉管路</option><option value="3">③ 八口三气路与下置汇流</option></select></label>
<label>预算阶段<select id="phase"><option value="baseline">统一首轮预算</option><option value="retry">追加预算补测</option><option value="">全部（分阶段）</option></select></label>
<label>排序<select id="sort"><option value="default">场景 / 算法</option><option value="elapsed_s">耗时</option><option value="length_mm">用管长度</option><option value="bend_count">弯数</option><option value="score">均衡评分</option></select></label></div>
<div class="scroll result-grid"><table><thead><tr><th>场景 / 模式</th><th>算法</th><th>阶段 / 预算 s</th><th>结果</th><th>求解 s</th><th>长度 mm</th><th>弯数</th><th>大 C 次数</th><th>C 超额 °</th><th>大 B 次数</th><th>B 超额 °</th><th>累计 B °</th><th>接头</th><th>连接点</th><th>管件</th><th>间隙 mm</th><th>直段余量 mm</th><th>均衡评分</th><th>独立复核</th><th></th></tr></thead><tbody id="rows"></tbody></table></div>
<p class="note">各项质量指标取自该入口均衡偏好推荐的同一方案。耗时包含搜索、弯管适配与求解内检查；独立复核、导出另计。失败质量指标留空。请在同一场景、模式和预算阶段内比较。</p>
<div id="preview"><h2 id="detail-title"></h2><p id="detail-description" class="note"></p><label>中心线投影<select id="projection"><option value="0,2">正视 X / Z</option><option value="0,1">俯视 X / Y</option></select></label><div id="drawing"></div><pre id="detail"></pre></div></section>
<section><h2>评测方法与来源</h2><p>每个指定入口保持本来的搜索方法，全部候选经过相同的几何检查。整网在首个完整通过检查的网络处停止，未把局部成功算作整网成功；单管按均衡评价选取候选。自动模式单列，公共直连记为 analytic_straight。</p>
<p>首轮：单管后端 10 s；整网 300 s、每管 2 s。失败补测：单管 20 s；整网 600 s、每管 5 s。其余几何、种子和评价基准固定。模板已完成全部枚举后不会因增加秒数重复运行。</p>
<p class="note">这是一轮固定种子的场景覆盖与几何质量评测，不宣称统计稳定性、全局最优或真实机床可制造性。machine_ready=false。</p>
<details><summary>查看算法来源、环境与冻结哈希</summary><pre id="protocol"></pre></details></section>
<footer>六盘山实验室 · 弯管轨迹规划与网络方案评价</footer></main>
<script id="data" type="application/json">__DATA__</script><script>
const data=JSON.parse(document.querySelector('#data').textContent),runs=data.runs,$=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=(v,n=2)=>v==null?'—':(Math.abs(Number(v))<0.5*10**(-n)?0:Number(v)).toFixed(n),modes={single:'单管',network:'整网'};
const statusLabels={NO_VALID_CANDIDATE:'未找到合格路径',NO_COMPLETE_NETWORK:'整网未完成',NETWORK_INCOMPLETE:'整网未完成',BUDGET_EXHAUSTED:'预算耗尽',EXECUTION_ERROR:'执行异常',WORKER_ERROR:'进程异常',CANCELLED:'已取消'};
const base=runs.filter(r=>r.phase==='baseline'),retry=runs.filter(r=>r.phase==='retry');
$('#state').textContent=data.state==='completed'?'本轮评测已完成':'评测进行中';
const current=data.current?.run_id.match(/^(baseline|retry)_(single|network)_(\d+)_(.*)$/),currentLabel=current?(current[1]==='baseline'?'首轮':'补测')+' · '+modes[current[2]]+current[3]+' · '+(data.protocol.algorithms.find(a=>a.id===current[4])?.label||current[4]):'';
$('#updated').textContent='更新时间：'+new Date(data.updated_at).toLocaleString('zh-CN',{hour12:false})+(currentLabel?' · 当前：'+currentLabel:'');
$('#done').textContent=base.length+' / 78';$('#valid').textContent=base.filter(r=>r.success).length+' / '+base.length;
$('#retry').textContent=retry.filter(r=>r.success).length+' / '+retry.length;$('#wall').textContent=num(runs.reduce((s,r)=>s+(r.elapsed_s||0),0)/60,1)+' min';
$('#protocol').textContent=JSON.stringify({...data.protocol,cases:data.protocol.cases.map(({task,...c})=>c)},null,2);
const workbenchBase=location.protocol==='file:'?'http://127.0.0.1:8765/':'/';
document.querySelector('a.button').href=workbenchBase;
$('#leaders').innerHTML=data.analysis.leaders.map(r=>{const c=data.protocol.cases.find(c=>c.mode===r.mode&&c.scene===r.scene);return '<tr><td><a class="button" target="_blank" rel="noopener" href="'+workbenchBase+'?scene='+encodeURIComponent(c.task.scene.id)+'&amp;mode='+r.mode+'">'+modes[r.mode]+' '+r.scene+' ↗</a></td><td>'+r.completed+' / '+r.passed+'</td>'+['elapsed_s','length_mm','bend_count','score'].map(k=>'<td class="reason">'+(r[k]?esc(r[k].algorithms.join('、'))+'<br><b>'+num(r[k].value,k==='score'?4:2)+({elapsed_s:' s',length_mm:' mm',bend_count:' 次',score:''}[k])+'</b>':'待运行')+'</td>').join('')+'</tr>';}).join('');
for(const a of data.protocol.algorithms){let tr='<tr><td>'+esc(a.label)+(a.id==='auto'?'（流程基线）':'')+'</td>';
 for(const mode of ['single','network'])for(let scene=1;scene<=3;scene++){const b=base.find(r=>r.mode===mode&&r.scene===scene&&r.requested_algorithm===a.id),t=retry.find(r=>r.mode===mode&&r.scene===scene&&r.requested_algorithm===a.id);
 tr+='<td class="'+(!b?'pending':b.success?'success':'failure')+'">'+(!b?'待运行':b.success?'首轮通过':t?.success?'补测通过':t?'两轮未通过':'首轮未通过')+'</td>';}$('#coverage').insertAdjacentHTML('beforeend',tr+'</tr>');}
function render(){let list=runs.filter(r=>(!$('#mode').value||r.mode===$('#mode').value)&&(!$('#scene').value||r.scene===Number($('#scene').value))&&(!$('#phase').value||r.phase===$('#phase').value));const key=$('#sort').value;
if(key!=='default')list.sort((a,b)=>((a[key]??a.metrics?.[key])??Infinity)-((b[key]??b.metrics?.[key])??Infinity));
else list.sort((a,b)=>['single','network'].indexOf(a.mode)-['single','network'].indexOf(b.mode)||a.scene-b.scene||data.protocol.algorithms.findIndex(x=>x.id===a.requested_algorithm)-data.protocol.algorithms.findIndex(x=>x.id===b.requested_algorithm)||a.phase.localeCompare(b.phase));
$('#rows').innerHTML=list.map(r=>{const m=r.metrics||{};let cells=[r.scene+' / '+modes[r.mode],r.algorithm_label,(r.phase==='baseline'?'首轮':'补测')+' / '+r.budget_s,r.success?'完整通过':(statusLabels[r.status]||r.status),num(r.elapsed_s),num(m.length_mm),m.bend_count??'—',m.large_c_count??'—',num(m.large_c_excess_deg),m.large_b_count??'—',num(m.large_b_excess_deg),num(m.total_b_deg),m.fitting_count??'—',m.connection_count??'—',m.tube_count??'—',num(m.min_clearance_mm),num(m.straight_margin_mm),num(r.score,4),r.validation||'—'];
return '<tr>'+cells.map((c,i)=>'<td'+(i===3?' class="'+(r.success?'success':'failure')+'"':'')+'>'+esc(c)+'</td>').join('')+'<td><button data-run="'+esc(r.run_id)+'">详情</button></td></tr>';}).join('');}
let selected=null;
function drawing(){if(!selected?.preview){$('#drawing').innerHTML='';return}const axes=$('#projection').value.split(',').map(Number),comparison=runs.filter(r=>r.mode===selected.mode&&r.scene===selected.scene&&r.preview),geometry=data.analysis.geometry[selected.mode+'_'+selected.scene]||{obstacles:[],capsules:[]},points=[...comparison.flatMap(r=>r.preview.flatMap(t=>t.points)),...geometry.obstacles.flatMap(o=>[o.min,o.max]),...geometry.capsules.flatMap(o=>[o.a,o.b])];let lo=axes.map(k=>points.reduce((v,p)=>Math.min(v,p[k]),Infinity)),hi=axes.map(k=>points.reduce((v,p)=>Math.max(v,p[k]),-Infinity));const scale=Math.min(730/Math.max(hi[0]-lo[0],1),280/Math.max(hi[1]-lo[1],1)),colors=['#004386','#e94709','#7335a0','#147264'],groups=[...new Set(selected.preview.map(t=>t.group))],ox=(800-(hi[0]-lo[0])*scale)/2,oy=(330+(hi[1]-lo[1])*scale)/2,xy=p=>[ox+(p[axes[0]]-lo[0])*scale,oy-(p[axes[1]]-lo[1])*scale];
const boxes=geometry.obstacles.map(o=>{const p=xy(o.min),q=xy(o.max),color=/检修|维护|keepout/.test(o.id)?'#e94709':'#6e8299';return '<rect x="'+p[0]+'" y="'+q[1]+'" width="'+(q[0]-p[0])+'" height="'+(p[1]-q[1])+'" fill="'+color+'" fill-opacity=".10" stroke="'+color+'" stroke-opacity=".3" stroke-width=".6"><title>'+esc(o.id)+'</title></rect>';}).join('');
const installed=geometry.capsules.map(o=>{const a=xy(o.a),b=xy(o.b);return '<line x1="'+a[0]+'" y1="'+a[1]+'" x2="'+b[0]+'" y2="'+b[1]+'" stroke="#8b9daa" stroke-width="'+Math.max(1.5,2*o.radius*scale)+'"><title>'+esc(o.id)+'</title></line>';}).join('');
const lines=selected.preview.map(t=>'<polyline fill="none" stroke="'+colors[groups.indexOf(t.group)%4]+'" stroke-width="2.3" points="'+t.points.map(p=>xy(p).map(x=>x.toFixed(1)).join(',')).join(' ')+'"><title>'+esc(t.group)+'</title></polyline>').join('');
const connectors=(data.analysis.fittings[selected.run_id]||[]).map(f=>{const a=xy(f.center);return f.seats.map(p=>{const b=xy(p);return '<line x1="'+a[0]+'" y1="'+a[1]+'" x2="'+b[0]+'" y2="'+b[1]+'" stroke="#b18a39" stroke-width="5" stroke-linecap="round"><title>'+esc(f.id+' '+f.kind)+'</title></line>';}).join('');}).join('');$('#drawing').innerHTML='<svg viewBox="0 0 800 330" role="img" aria-label="已通过检查的管路与保守障碍投影">'+boxes+installed+lines+connectors+'</svg>';}
$('#rows').onclick=e=>{const id=e.target.closest('button')?.dataset.run;if(!id)return;selected=runs.find(r=>r.run_id===id);$('#preview').style.display='block';$('#detail-title').textContent=selected.scene_name+' · '+selected.algorithm_label;$('#detail-description').textContent=selected.success?'同场景使用共同尺度；淡灰为保守障碍，灰蓝为已装管，橙色阴影为维护空间，金色为接头连接示意。投影重叠不代表三维碰撞，可到工作台查看三维模型。':data.analysis.failures[id];const{preview,...rest}=selected;$('#detail').textContent=JSON.stringify({...rest,branch_diagnostics:data.analysis.branch_diagnostics?.[id]},null,2);drawing();$('#preview').scrollIntoView({behavior:'auto',block:'start'});};
for(const id of ['mode','scene','phase','sort'])$('#'+id).onchange=render;$('#projection').onchange=drawing;render();
function download(name,text,type){const a=document.createElement('a'),url=URL.createObjectURL(new Blob([text],{type}));a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
$('#json').onclick=()=>download('complex_benchmark_summary.json',JSON.stringify(data,null,2),'application/json');
$('#csv').onclick=()=>{const columns=['phase','mode','scene','algorithm_label','status','elapsed_s','budget_s','length_mm','bend_count','large_c_count','large_c_excess_deg','large_b_count','large_b_excess_deg','total_b_deg','fitting_count','connection_count','tube_count','min_clearance_mm','straight_margin_mm','score'];const q=v=>'"'+String(v??'').replace(/"/g,'""')+'"';download('complex_benchmark_metrics.csv','\ufeff'+[columns.map(q).join(','),...runs.map(r=>columns.map(k=>q(r[k]??r.metrics?.[k])).join(','))].join('\r\n'),'text/csv');};
$('#refresh').onclick=()=>location.reload();
</script></body></html>"""
