import {createSceneViewer} from '/scene-viewer-core.js';
const $=id=>document.getElementById(id);
const styles={spatial:'空间走管',orthogonal:'横平竖直'};
const stages={screen:'算法初筛',layout:'布局开发',cost:'代价搜索',validation:'留出复核',default:'旧默认策略参考'};
const costs={length_bends:'长度与弯数',shortest:'长度最短',fewer_bends:'少弯优先'};
const study=new URLSearchParams(location.search).get('study')==='complex'?'complex':'automatic';
const complex=study==='complex';
const captions=complex?['上一版联合搜索','本轮改进搜索']:['原有搜索','联合位置与方向'];
let summary=null,viewers=[],ticket=0,currentResults=[];
const fmt=(x,n=2)=>x===null||x===undefined?'—':Number(x).toFixed(n);
const sign=(x,n=2)=>(x>0?'+':'')+fmt(x,n);
const url=path=>'/api/automatic/'+path+'?study='+study;
function node(tag,text){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;}
async function api(path){const r=await fetch(url(path));const data=await r.json();if(!r.ok)throw Error(data.error||'载入失败');return data;}
function options(id,values,labels={}){
  const el=$(id),old=el.value;el.replaceChildren(...values.map(v=>new Option(labels[v]||v,v)));
  if(values.includes(old))el.value=old;
}
function rows(){return summary.runs.filter(r=>r.stage===$('stage').value&&r.style===$('style').value);}
function updateFilters(){const rs=rows();options('scene',[...new Set(rs.map(r=>r.scene))].sort(),summary.scene_labels||{});updateSeeds();}
function updateSeeds(){
  const rs=rows().filter(r=>r.scene===$('scene').value);
  options('seed',[...new Set(rs.map(r=>String(r.seed)))].sort((a,b)=>a-b));
  options('algorithm',[...new Set(rs.map(r=>r.algorithm))].sort());
  options('cost',[...new Set(rs.map(r=>r.cost))],costs);
  $('algorithm-label').hidden=$('stage').value!=='screen';$('cost-label').hidden=$('stage').value!=='cost';draw();
}
function cards(){
  const root=$('summary-cards');root.replaceChildren();
  for(const style of Object.keys(styles)){
    const source=complex&&summary.analysis?summary.analysis.groups:summary.paired_summary;
    const r=source?.find(r=>r.stage==='validation'&&r.style===style)||source?.find(r=>r.stage==='layout'&&r.style===style);
    const card=node('article');card.className='summary-card';card.append(node('h3',styles[style]));
    if(r){
      const line=node('div');line.append(node('strong',r.baseline_delivered+' → '+r.joint_delivered+' / '+r.pairs),node('span','完整交付'));card.append(line);
      const d=r.mean_difference_scene_equal||r.mean_difference;
      card.append(node('p',d?'管长 '+sign(d.length_mm,1)+' mm · 弯数 '+sign(d.bend_count,2)+' · J '+sign(d.score,4):'暂无共同成功配对'));
      if(d&&complex)card.append(node('p','密弯 '+sign(d.dense_bend_pairs,2)+' · ≥4弯管数 '+sign(d.high_bend_tubes,2)+' · 单管最多弯数 '+sign(d.max_tube_bends,2)));
      const unit=r.mean_difference_scene_equal?'场景等权均值':'共同成功配对均值';
      const sub=node('p',stages[r.stage]+' · 共同成功 '+r.common_pairs+' 对 · J 改善 '+r.improved+'，持平 '+r.tied+'，变差 '+r.worsened+'。'+unit+'。');
      sub.className='sub';card.append(sub);
      if(complex){
        const complete=summary.stages[r.stage]?.completed===summary.stages[r.stage]?.planned;
        const text=!complete?'该阶段尚未完成，当前结果仅供查看':r.stability_label==='meets_predeclared_synthetic_holdout_rule'?'达到预先设定的合成留出判据':r.stability_label==='not_established'?'尚未证实稳定同时减少管长与局部多弯':'开发结果，稳定性待留出复核';
        const status=node('p',text);status.className='assessment';card.append(status);
      }
    }else card.append(node('p','配对结果待生成'));
    root.append(card);
  }
}
function tables(){
  for(const stage of ['screen','cost']){
    const target=$(stage+'-table');target.replaceChildren();
    const rs=summary.tables.filter(r=>r.stage===stage).sort((a,b)=>a.style.localeCompare(b.style)||b.delivered-a.delivered||(a.mean_cost_on_delivered??Infinity)-(b.mean_cost_on_delivered??Infinity));
    for(const r of rs){
      const tr=node('tr');if(summary.selections?.algorithm?.algorithms?.[r.style]===r.algorithm&&stage==='screen')tr.className='selected';
      const fields=stage==='screen'?[styles[r.style],r.algorithm,r.delivered+' / '+r.observed,fmt(r.mean_cost_on_delivered,4),fmt(r.mean_length_mm,1),fmt(r.mean_bends)]:[styles[r.style],costs[r.cost],r.delivered+' / '+r.observed,fmt(r.mean_length_mm,1),fmt(r.mean_bends),fmt(r.mean_cost_on_delivered,4),fmt(r.mean_own_objective_on_delivered,4)];
      for(const v of fields)tr.append(node('td',v));target.append(tr);
    }
    if(!rs.length){const tr=node('tr'),td=node('td','该阶段尚未运行');td.colSpan=7;tr.append(td);target.append(tr);}
  }
  const target=$('scene-table');target.replaceChildren();
  for(const r of summary.analysis?.scenes||[]){
    const tr=node('tr'),d=r.mean_difference;
    const values=[stages[r.stage],styles[r.style],summary.scene_labels[r.scene]||r.scene,r.baseline_delivered+' → '+r.joint_delivered+' / '+r.pairs,
      sign(d?.length_mm,1),sign(d?.bend_count),sign(d?.dense_bend_pairs),sign(d?.high_bend_tubes),sign(d?.max_tube_bends),r.improved+' / '+r.tied+' / '+r.worsened];
    values.forEach((v,i)=>{const td=node('td',v);if(i>=4&&i<=8&&Number(v)>0)td.className='regression';tr.append(td);});target.append(tr);
  }
  if(complex&&!target.children.length){const tr=node('tr'),td=node('td','逐场景分析将在本批运行结束后生成');td.colSpan=10;tr.append(td);target.append(tr);}
}
async function draw(){
  const mine=++ticket;let rs=rows().filter(r=>r.scene===$('scene').value&&String(r.seed)===$('seed').value);
  const paired=['layout','validation'].includes($('stage').value);
  if(!paired)rs=rs.filter(r=>r.algorithm===$('algorithm').value&&r.cost===$('cost').value).slice(0,1);
  else rs=['baseline','joint'].map(v=>rs.find(r=>r.variant===v));
  $('side-b').hidden=!paired;document.querySelectorAll('.metrics').forEach(e=>e.textContent='');currentResults=[];
  for(const v of viewers)v.setGroups([]);for(const id of ['view-a','view-b'])$(id).style.visibility='hidden';
  if(!rs.some(Boolean)){$('difference').textContent='该组合尚无结果。';return;}
  try{
    $('difference').textContent='正在载入该任务的结果…';
    const results=await Promise.all(rs.map(r=>r?api('result/'+r.id):null));if(mine!==ticket)return;
    const extent=[],controls=Object.fromEntries(['ghost-equipment','show-envelopes','show-part-names','viewer-status'].map(id=>[id,$(id)]));
    for(let i=0;i<results.length;i++){
      if(!viewers[i])viewers[i]=createSceneViewer(i?$('view-b'):$('view-a'),{controls,onCamera:camera=>viewers.forEach((v,j)=>{if(j!==i)v.setCamera(camera);})});
      const obj=results[i],label=i?'b':'a';$('caption-'+label).textContent=paired?captions[i]:(rs[i]?.stage==='default'?'上一版 · 关闭联合搜索':rs[i]?.algorithm||'结果');
      if(!obj){$('metrics-'+label).textContent='本侧尚未完成';continue;}
      const p=obj.input,ports=p.ports,s=obj.solution;
      viewers[i].setGroups(null);viewers[i].setFittingIds((s?.fittings||[]).map(f=>f.id));
      viewers[i].update({...p,start:ports[0].position,end:ports.at(-1).position,network_ports:ports},s,obj.model);
      for(const port of ports)extent.push(port.position);for(const b of p.obstacles||[])extent.push(b.min,b.max);for(const t of s?.tubes||[])extent.push(...t.points);
      const m=obj.record.metrics,maximum=s?Math.max(0,...s.tubes.map(t=>t.bend_count)):null;
      $('metrics-'+label).textContent=m?'整网：管长 '+fmt(m.length_mm,1)+' mm · '+m.bend_count+' 弯 · '+m.fitting_count+' 接头 · 密弯 '+m.dense_bend_pairs+' · 单管最多 '+maximum+' 弯 · J '+fmt(m.score,4)+' · '+fmt(obj.record.solver_elapsed_ms/1000,2)+' 秒':'未找到完整合规网络；不填入质量分。';
    }
    currentResults=results;
    options('group',['',...new Set(results.filter(Boolean).flatMap(r=>r.input.ports.map(p=>p.group)))],{'':'全部气路'});
    for(let i=0;i<results.length;i++)if(viewers[i]){viewers[i].fit(extent,'iso');if(results[i])$(i?'view-b':'view-a').style.visibility='visible';}
    focusGroup();await Promise.all(viewers.map(v=>v.whenReady()));if(mine!==ticket)return;
    const a=results[0]?.record,b=results[1]?.record;
    if(paired&&a?.valid&&b?.valid)$('difference').textContent='整网差值（'+(complex?'本轮－上一版':'联合－原有')+'）：管长 '+sign(b.metrics.length_mm-a.metrics.length_mm,1)+' mm，弯数 '+sign(b.metrics.bend_count-a.metrics.bend_count,0)+'，密弯 '+sign(b.metrics.dense_bend_pairs-a.metrics.dense_bend_pairs,0)+'，J '+sign(b.metrics.score-a.metrics.score,4)+'。两侧均通过统一几何检查。';
    else $('difference').textContent=paired?'只在双方均成功时计算质量差值。失败仍计入完整交付数量。':rs[0].scene+' · 种子 '+rs[0].seed+' · '+rs[0].budget+' 秒预算 · '+costs[rs[0].cost];
  }catch(e){$('difference').textContent=e.message;}
}
function focusGroup(){
  const group=$('group').value,points=[];
  for(const r of currentResults){if(!r)continue;for(const p of r.input.ports)if(!group||p.group===group)points.push(p.position);for(const t of r.solution?.tubes||[])if(!group||t.group===group)points.push(...t.points);if(!group)for(const b of r.input.obstacles||[])points.push(b.min,b.max);}
  for(const v of viewers){v.setGroups(group?[group]:null);if(points.length)v.fit(points,'iso');}
}
async function refresh(){
  try{
    summary=await api('summary');
    $('progress').textContent=Object.entries(summary.stages).map(([name,s])=>stages[name]+' '+s.completed+'/'+s.planned).join(' · ');
    cards();tables();
    const order=complex?['validation','layout','default']:['validation','layout','cost','screen'];
    options('stage',order.filter(s=>summary.stages[s]),stages);
    if(!summary.runs.some(r=>r.stage===$('stage').value))$('stage').value=order.find(s=>summary.runs.some(r=>r.stage===s))||order[0];
    updateFilters();
    if(!complex&&summary.pool_ready){
      const pool=await api('pool');
      $('pool-note').textContent='同池重排已完成：'+pool.groups.length+' 组、'+pool.groups.reduce((s,g)=>s+g.candidates,0)+' 条规范化去重候选记录；分别按10种偏好排序，并保存长度、弯数、接头和连接数的Pareto前沿代表。';
      const a=node('a',' 下载同池代价与Pareto结果');a.href=url('pool');a.download='cost-pool.json';$('pool-note').append(a);
    }
  }catch(e){$('progress').textContent=e.message;}
}
$('study').value=study;
$('study').onchange=()=>{const target=new URL(location.href);target.searchParams.set('study',$('study').value);location.href=target;};
$('download-summary').href=url('summary');$('download-summary').download=study+'-summary.json';
$('study-note').textContent=complex?'10个复杂合成场景；两版均开启接头联合搜索，正交用A*、空间用EIT*。差值为本轮减上一版。':'首轮算法与联合布局比较，保留原始结果。';
$('comparison-description').textContent=complex?'上一版与本轮改进；相同输入、种子、预算':'原有搜索与联合位置、方向搜索';
$('stability-panel').hidden=!complex;$('screen-panel').hidden=complex;$('cost-panel').hidden=complex;
for(const id of ['stage','style'])$(id).onchange=updateFilters;
$('scene').onchange=updateSeeds;for(const id of ['seed','algorithm','cost'])$(id).onchange=draw;
for(const b of document.querySelectorAll('[data-view]'))b.onclick=()=>viewers[0]?.setView(b.dataset.view);
$('show-part-names').addEventListener('change',()=>document.querySelector('.views').classList.toggle('show-labels',$('show-part-names').checked));
$('group').onchange=focusGroup;$('refresh').onclick=refresh;refresh();
