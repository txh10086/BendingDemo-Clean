"""Publish v2.6 evidence, keeping the initial queue audit and all failures."""
import copy,hashlib,json,zipfile
from pathlib import Path

APP=Path(__file__).resolve().parent
ROOT=APP.parent
RUNS=ROOT/'benchmark_runs/placement_v26_20260923'

def read(p):return json.loads(p.read_text(encoding='utf-8'))

def main():
    cases=read(RUNS/'protocol.json')['cases'];selected=[];records=[]
    for stage in ('runs','verified'):
        for folder in sorted((RUNS/stage).glob('*')):
            if not (folder/'result.json').exists():continue
            result=read(folder/'result.json');best=next(iter(result['solutions']),None)
            records.append(dict(id=folder.name,stage=stage,task=read(folder/'task.json'),
                status=result['status'],termination=result['termination'],elapsed_s=result['elapsed_ms']/1000,
                solutions=len(result['solutions']),score=best['evaluation']['score'] if best else None,
                metrics=best['metrics'] if best else None,coverage=result['search_coverage'],
                fittings=[dict(id=f['id'],kind=f['kind'],center=f.get('center'),orientation=f.get('orientation'),mount=f.get('mount')) for f in best['fittings']] if best else [],
                families=read(folder/'record.json')['families'],source=result['execution']['adapter_sha256']))
    for name in cases:
        matches=[r for r in records if r['id']==name];selected.append(matches[-1])
    comparisons=[]
    for seed in (17,7):
        a=next(r for r in selected if r['id']==f'real2-baseline-s{seed}')
        b=next(r for r in selected if r['id']==f'real2-feedback-s{seed}')
        qa,qb=copy.deepcopy(a['task']),copy.deepcopy(b['task'])
        qa['network_options'].pop('layout_strategy');qb['network_options'].pop('layout_strategy')
        assert qa==qb,'Comparison inputs differ beyond layout strategy'
        comparisons.append(dict(seed=seed,before=a['id'],after=b['id'],score_change_pct=100*(b['score']-a['score'])/a['score'],
            changes={k:b['metrics'][k]-a['metrics'][k] for k in ('length_mm','bend_count','fitting_count','max_protrusion_mm','mean_standoff_mm')}))
    text=(RUNS/'regression-release.log').read_text(encoding='utf-8-sig');import re
    assert re.search(r'\nOK\s*$',text);tests=int(re.search(r'Ran (\d+) tests',text)[1])
    data=dict(version='2.6',tests=tests,cases=selected,all_records=records,comparisons=comparisons,machine_ready=False,
        notes=['实景②采用修正后的同一七口模型；同种子对照仅布局策略不同，均60秒、最多36套布局。',
               'baseline为本轮原有枚举策略；反馈采用最终区域及设备口覆盖调度。不是与历史八口场景直接比较。',
               '初轮记录完整保留；verified为设备口调度修正后复测。逐根独立校验所有保存的网络。',
               '这些是有限预算功能对照，不是全算法、多种子成功率统计，也不证明全局或局部最优。',
               '贴装距离基于设备部件AABB包络；平均距离沿弯管采样，非精确CAD曲面距离。'])
    (APP/'web/placement-review.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    primary=RUNS/'verified/real2-feedback-s17'
    (APP/'web/placement-real2-task.json').write_text((primary/'task.json').read_text(encoding='utf8'),encoding='utf8')
    from network_jobs import export_zip
    result=read(primary/'result.json')
    (APP/'web/placement-real2-network.zip').write_bytes(export_zip(result))
    sources=list(APP.glob('*.py'))+list((APP/'web').glob('*.js'))+[APP/'sources.lock.json',APP/'web/index.html']
    manifest={p.relative_to(APP).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
    (RUNS/'release-source-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
    with zipfile.ZipFile(APP/'web/placement-results.zip','w',zipfile.ZIP_DEFLATED) as z:
        for stage in ('runs','verified'):
            for path in (RUNS/stage).glob('*/*.json'):z.write(path,path.relative_to(RUNS))
        for name in ('protocol.json','regression-release.log','run-source.zip','run-source-manifest.json','verified-source.zip','verified-source-manifest.json','release-source-manifest.json','regression-first.log','regression-version-assert.log'):
            z.write(RUNS/name,name)
        for path in sources:z.write(path,'release-source/'+path.relative_to(APP).as_posix())
        for path in (APP/'assets/actuator').glob('*.json'):z.write(path,'release-source/assets/actuator/'+path.name)
        z.write(ROOT/'docs/接头广域搜索与贴装评价_20260923.md','README.md')
        z.write(APP/'web/placement-review.json','summary.json')
        for name in ('placement-review.html','placement-result.png'):
            z.write(APP/'web'/name,'report/'+name)
        qa=ROOT/'output/playwright/QA_placement_v2_6_20260923.md'
        if qa.exists():z.write(qa,'browser-QA.md')
        for name in ('placement-network-ui.zip','placement-network-ui-result.json','placement-model-ui.json'):
            path=ROOT/'output/playwright'/name
            if path.exists():z.write(path,'ui-run/'+name)
    with zipfile.ZipFile(APP/'web/placement-results.zip') as z:assert z.testzip() is None
    print(json.dumps(dict(tests=tests,cases=len(selected),complete=sum(r['solutions']>0 for r in selected),comparisons=comparisons),ensure_ascii=True))

if __name__=='__main__':main()
