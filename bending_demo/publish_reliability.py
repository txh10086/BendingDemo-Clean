"""Publish a completed cohort without rewriting the historical reports."""
import argparse,json,zipfile,hashlib
from pathlib import Path
from layout_search import placement_comparison
from run_complex_benchmarks import write

ROOT=Path(__file__).resolve().parent
def publish(folders):
    rows=[];protocols=[];pairs=[]
    for folder in folders:
        data=json.loads((folder/'summary.json').read_text(encoding='utf-8'))
        if not data['complete']:raise ValueError('Refuse to publish an unfinished cohort')
        protocol=data['protocol'];protocols.append({k:v for k,v in protocol.items() if k!='requests'})
        requests={r['id']:r for r in protocol['requests']}
        for row in data['runs']:
            row['request']=requests[row['id']];row['_folder']=str(folder);rows.append(row)
    for b in rows:
        if b['cohort']!='paired' or b['strategy']!='baseline':continue
        f=next(r for r in rows if r['cohort']=='paired' and r['strategy']=='feedback' and r['case']==b['case'] and r['seed']==b['seed'])
        assert b['geometry_sha256']==f['geometry_sha256'] and b['evaluation_reference']==f['evaluation_reference']
        assert b['request']['task']['planner_options']==f['request']['task']['planner_options']
        displacements=[]
        if b['success'] and f['success']:
            def best(r):return json.loads((Path(r['_folder'])/'runs'/r['id']/'result.json').read_text(encoding='utf-8'))['solutions'][0]
            comparison=placement_comparison(best(b),best(f))
            displacements=[x for x in comparison['fittings'] if (x['distance_mm'] or 0)>1e-6]
        both=b['success'] and f['success']
        pairs.append(dict(case=b['case'],seed=b['seed'],baseline_status=b['status'],feedback_status=f['status'],baseline_score=b['score'],feedback_score=f['score'],
            improvement_pct=100*(b['score']-f['score'])/b['score'] if both else None,
            length_delta_mm=f['metrics']['length_mm']-b['metrics']['length_mm'] if both else None,
            bend_delta=f['metrics']['bend_count']-b['metrics']['bend_count'] if both else None,displacements=displacements))
    for r in rows:r.pop('_folder')
    result=dict(complete=True,protocols=protocols,runs=rows,pairs=pairs,machine_ready=False,
        expected_passed=sum(r.get('expected_outcome_passed',False) for r in rows),
        root_cause_note='独立几何复现：φ8/R5单个110°—170°圆弧曾被错误地当作自身接触。修复只排除同一解析圆弧及其相接切线内部的局部采样对；真实远处交叉、间距不足及管—障碍检查仍拒绝。')
    write(ROOT/'web/reliability.json',result)
    archive=ROOT/'web/reliability-results.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for folder in folders:
            for f in folder.rglob('*'):
                if f.is_file():z.write(f,folder.name+'/'+f.relative_to(folder).as_posix())
        z.write(ROOT/'web/reliability.json','published-summary.json')
    with zipfile.ZipFile(archive) as z:assert z.testzip() is None
    write(folders[0].parent/'publication.json',dict(sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),bytes=archive.stat().st_size,runs=len(rows)))
    print('Published',len(rows),'runs;',result['expected_passed'],'expected outcomes passed')

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('folders',nargs='+',type=Path);publish(ap.parse_args().folders)
