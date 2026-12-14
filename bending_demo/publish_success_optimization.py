"""Build the report from retained records, including regressions and failures."""
import argparse,json
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
OUT=ROOT/'benchmark_runs/success_optimization_20260929'
BASE=ROOT/'benchmark_runs/success_audit_20260929'
def read(path):return json.loads(path.read_text(encoding='utf-8'))
def first(rows):
    v=[r['first_complete_ms']/1000 for r in rows if r.get('success') and r.get('first_complete_ms') is not None]
    return '—' if not v else f'{min(v):.3f}–{max(v):.3f}'

def main():
    ap=argparse.ArgumentParser();ap.add_argument('stage');args=ap.parse_args()
    final=OUT/args.stage;rows=read(final/'records.json');protocol=read(final/'protocol.json')
    assert len(rows)==len(protocol['requests']),'Benchmark still running'
    assert not any(r['status']=='EXECUTION_ERROR' for r in rows)
    baseline=read(BASE/'records.json')
    paired=[];details=[];verified_networks=0;verified_tubes=0
    algorithms=[x['id'] for x in read(BASE/'summary.json')['algorithms']]
    for algorithm in algorithms:
        ids=[f'network_{algorithm}_{seed}' for seed in (17,7)]
        old=[read(BASE/'runs'/id_/'record.json') for id_ in ids]
        new=[read(final/'runs'/id_/'record.json') for id_ in ids]
        paired.append(dict(algorithm=algorithm,baseline=sum(r['success'] for r in old),current=sum(r['success'] for r in new),
                           first_before=first(old),first_after=first(new)))
        for id_,before,after in zip(ids,old,new):
            a=read(BASE/'runs'/id_/'result.json');b=read(final/'runs'/id_/'result.json')
            assert a['input_sha256']==b['input_sha256'],id_
            delta=after['score']-before['score'] if before.get('score') is not None and after.get('score') is not None else None
            details.append(dict(id=id_,before_success=before['success'],after_success=after['success'],score_delta=delta,
                                before_score=before['score'],after_score=after['score']))
    for r in rows:
        if r['mode']=='network' and r['success']:
            saved=read(final/'runs'/r['id']/'result.json')['solutions']
            verified_networks+=len(saved);verified_tubes+=sum(len(s['tubes']) for s in saved)
    normal=[r for r in rows if r['mode']=='single' and not r.get('expected_blocked')]
    blocked=[r for r in rows if r.get('expected_blocked')]
    extra=[r for r in rows if r['mode']=='network' and not r['id'].startswith('network_')]
    summary=dict(stage=args.stage,paired=paired,details=details,
        original_network_before=sum(r['baseline'] for r in paired),original_network_after=sum(r['current'] for r in paired),
        single_success=sum(r['success'] for r in normal),single_runs=len(normal),
        blocked_rejected=sum(not r['success'] for r in blocked),blocked_runs=len(blocked),
        extended_success=sum(r['success'] for r in extra),extended_runs=len(extra),
        verified_networks=verified_networks,verified_tubes=verified_tubes,execution_errors=0,machine_ready=False)
    (OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    text=['# 成功率与首解调度优化 v2.9.0（2026-09-29）','',
        '本轮保留原任务的管径、弯曲半径、直段、插入深度、安全间隙及锁定约束。旧版与新版使用相同输入、种子和预算；每个保存候选都重新经过共同几何与YBC检查。',
        f"原失败场景的15算法×2种子、20秒整网预算：完整通过从 {summary['original_network_before']}/30 变为 {summary['original_network_after']}/30。它是同一场景的小样本对照，不是软件总体成功率。",'',
        '| 算法 | v2.8.1 完整/2 | v2.9.0 完整/2 | 旧首解秒 | 新首解秒 |',
        '|---|---:|---:|---:|---:|']
    text += [f"| {r['algorithm']} | {r['baseline']}/2 | {r['current']}/2 | {r['first_before']} | {r['first_after']} |" for r in paired]
    text += ['', '## 实现内容','',
        '1. 启动时固定构建ID与源码/原生程序摘要；健康接口报告运行版本与文件变更。启动脚本只复用指定端口的相同构建，旧构建有任务时不自动中断，不再悄悄切换端口。页面与后端互验，导出继续可用。网络原始请求、运行身份、结果或错误以原子替换保存到runtime/jobs，最多128项、7天，重启后按任务ID仍可读取。',
        '2. 单管初始化、模板、后备搜索和适配共享一个协作式期限；首解阶段有限枚举并保留不同走向，完整解之后再精修。auto按端点轴向与剩余时间调用A*或RRT-Connect，也处理恢复插接座后才失败的情况；显式指定算法不调用其他规划器。整网给终检预留一小段预算。',
        '3. 记录碰撞查询涉及的阻挡管及完整座点恢复阶段的拒绝原因。在现有布局反馈队列内撤回最多2根阻挡管，先重新安排失败支路；其余管仍经过新环境复检后复用。受限接口排序保留为补充顺序。碰撞查询命中是修复线索，不代表已证明该管是唯一根因。',
        '4. OMPL/Theta路线适配增加基于原路线节点的切除长度检查与有界可见捷径、正交变体；保持原候选与最终统一检查。SLSQP限制初始化时间，立即提交可行初值并保留有效迭代，放宽长度的初值不能绕过最终长度约束。',
        '5. Theta*通过精确线段连接相邻空闲体素，必要时只细化有限局部区域，不能直接把障碍体素清空。90°基元增加连续残差直段及一/二弯目标连接。A*在制造检查拒绝路线后才尝试有限替代历史，避免常规任务无条件重复展开。',
        '6. 单次求解/连接内预计算固定障碍与占用管的外扩几何，环境变化必须重建；不跨任务缓存失败。A*的启发值在单次搜索内缓存，常规单历史搜索不执行双历史簿记。PRM/LazyPRM通过公开milestoneCount读取节点数，避免结束搜索后复制整张路网；新增统计阶段计时。完成的首个整网方案会立即传给页面预览，后续继续优化。','',
        '## 回归与质量','',
        f"三个普通单管样例 × 15算法：{summary['single_success']}/{summary['single_runs']}通过；包围起点的封堵例：{summary['blocked_rejected']}/{summary['blocked_runs']}正确拒绝。另有干净三口/七口两种子以及复杂场景：{summary['extended_success']}/{summary['extended_runs']}完整通过。", 
        f"正式批次保存的{verified_networks}套完整网络、{verified_tubes}根管全部独立复检。执行错误0；失败记录原样保留。",'',
        '| 对照项 | 旧得分 | 新得分 | 差值（负值更好） |','|---|---:|---:|---:|']
    for d in details:
        if d['score_delta'] is not None:text.append(f"| {d['id']} | {d['before_score']:.6f} | {d['after_score']:.6f} | {d['score_delta']:+.6f} |")
    text+=['', '## 对照中发现的退化与范围','',
        'candidate_all保留了开发中间版本：无条件双历史标签和提前受限接口排序使A*首解明显变慢。final_v290是发现A*仍有退化后中止的开发批次，不能视为正式发布验证。正式版本改为制造拒绝后才启用第二历史、减少单历史簿记并缓存启发值，保留原首轮顺序。LazyPRM的短时限失败进一步定位为搜索结束后整张路网复制开销；改用公开节点数接口。中间结果均不并入正式通过率。',
        '预算单独快照p1_budget与原版作同任务20秒对照；其他阶段有功能见证与源码快照，最终结果属于组合改动，不能把全部增益归因于某一项。墙钟截断下不能保证候选逐位相同；计数型迭代限制在不同算法之间不是等量工作。',
        '本轮没有引入常驻原生worker、跨任务PRM路网或第二套整网优化器。当前仍是保守设备包络和成品管几何检查；真实机床夹具、回弹和工艺校准尚未验证，machine_ready=false。','',
        '## 证据','',f'- 正式源码、协议与逐项request/result/record：benchmark_runs/success_optimization_20260929/{args.stage}/。',
        '- 原版：benchmark_runs/success_audit_20260929/source 与 runs；配对网络输入SHA256逐项相同。',
        '- 中间阶段：p0_runtime、p1_budget、p1_slsqp、p2_endpoints、p1_repair_adapter、candidate_all。',
        '- 功能回归、专项见证、原页面复测与启动版本防错记录见本轮证据目录。']
    (ROOT/'docs/成功率与首解调度优化_20260929.md').write_text('\n'.join(text)+'\n',encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False))

if __name__=='__main__':main()
