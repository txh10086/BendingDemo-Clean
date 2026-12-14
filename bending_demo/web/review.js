import {createSceneViewer} from '/scene-viewer-core.js';
const $=id=>document.getElementById(id),form=$('rating-form');
let queue=[],current=null,score=null,annotations=[],selection=null,dirty=false,conflict=false,opened=0,baseTime=0,saveTimer=null,detailsViewed=false,loading=false;
let chain=Promise.resolve(),viewers=[],lastForm='';
const statusNames={pending:'未评',draft:'暂存',submitted:'已评',stale:'待复核'};
const batchNames={calibration:'24项试评','calibration-ab':'A/B交互试评',B11:'算法初筛',B12:'算法细测',B20:'代价候选池',B30:'代价重新搜索',B40:'固定布局',B41:'机制对照',B42:'参数筛选',B51:'留出验收',B52:'预算曲线'};
function node(tag,text,attrs={}){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;Object.assign(el,attrs);return el;}
async function api(path,options={}){const response=await fetch('/api/review'+path,{...options,headers:{'Content-Type':'application/json'}});const data=await response.json();if(!response.ok){const error=Error(data.error||'请求失败');error.conflict=response.status===409;throw error;}return data;}
function message(text,error=false){$('save-status').textContent=text;$('save-status').classList.toggle('error',error);}
function filtered(){return queue.filter(q=>q.batch===$('batch').value&&($('filter').value==='all'||q.status===$('filter').value)&&(!$('tag-filter').value||q.tags.includes($('tag-filter').value)));}
function renderQueue(){const items=filtered();$('queue').replaceChildren(...items.map(q=>{const b=node('button',undefined,{type:'button'});b.className=q.id===current?.id?'active':'';b.append(node('span',`${q.mode==='pair'?'A/B':'方案'} ${String(q.number).padStart(3,'0')}`),node('span',statusNames[q.status],{className:'status '+q.status}));b.onclick=()=>openItem(q.id);return b;}));const all=queue.filter(x=>x.batch===$('batch').value);$('progress').textContent=`${all.filter(x=>x.status==='submitted').length} / ${all.length} 已评 · ${all.filter(x=>x.status==='pending').length} 待评`;$('previous').disabled=!current||items.findIndex(x=>x.id===current.id)<=0;$('next').disabled=!current||items.findIndex(x=>x.id===current.id)>=items.length-1;}
async function refreshQueue(){queue=await api('/queue');const old=$('batch').value;const batches=[...new Set(queue.map(x=>x.batch))];$('batch').replaceChildren(...batches.map(b=>node('option',batchNames[b]||b,{value:b})));if(batches.includes(old))$('batch').value=old;renderQueue();}
function makeControls(){for(let i=1;i<=5;i++){const b=node('button',String(i),{type:'button',title:`总体${i}分`});b.dataset.score=i;b.onclick=()=>{score=i;updateScore();changed();};$('score-row').append(b);}for(const name of ['多余绕行','局部多弯','接头位置','接头方向','管间关系','突出过大','操作/维护','工艺余量','疑似碰撞/显示错误','其他']){const label=node('label');label.append(node('input',undefined,{type:'checkbox',value:name}),document.createTextNode(name));$('tags').append(label);$('tag-filter').append(node('option',name,{value:name}));}for(const name of ['走管简洁性','接头布置','整体规整','装配维护便利性','工艺合理性']){const label=node('label',name),s=node('select',undefined,{name});s.append(node('option','无法判断',{value:''}),...[1,2,3,4,5].map(n=>node('option',String(n),{value:n})));label.append(s);$('dimensions').append(label);}}
function updateScore(){const information=form.querySelector('input[name=adoption]:checked')?.value==='information';if(information)score=null;for(const b of $('score-row').children){b.classList.toggle('chosen',Number(b.dataset.score)===score);b.setAttribute('aria-pressed',String(Number(b.dataset.score)===score));b.disabled=information||!current?.sides[0].eligible;}}
function collect(){return {adoption:form.querySelector('input[name=adoption]:checked')?.value||null,score,tags:[...$('tags').querySelectorAll('input:checked')].map(x=>x.value),note:$('note').value,dimensions:Object.fromEntries([...$('dimensions').querySelectorAll('select')].map(x=>[x.name,x.value?Number(x.value):null])),annotations:structuredClone(annotations),camera:viewers.map(v=>v.getCamera()),details_viewed:detailsViewed,duration_ms:Math.max(0,baseTime+Date.now()-opened),pair_choice:form.querySelector('input[name=pair]:checked')?.value||null,review_reason:$('review-reason').value};}
function changed(){if(!current||loading)return;dirty=true;message('正在编辑…');clearTimeout(saveTimer);saveTimer=setTimeout(()=>save('draft'),650);}
function save(action='draft'){
 clearTimeout(saveTimer);if(!current||conflict)return Promise.resolve(false);
 const id=current.id;
 chain=chain.catch(()=>{}).then(async()=>{
  if(current?.id!==id)return false;
  if(!dirty&&action==='draft')return true;
  const rating=collect();if(action==='submit')rating.screenshots=viewers.slice(0,current.sides.length).map(v=>v.screenshot());
  const editingSnapshot=JSON.stringify({...rating,camera:null,duration_ms:null,screenshots:null});
  message(action==='submit'?'正在提交…':'正在暂存…');
  try{const answer=await api('/items/'+id,{method:'POST',body:JSON.stringify({request_id:crypto.randomUUID(),expected_revision:current.revision,action,rating})});
   current.revision=answer.revision;current.action=action;
   dirty=JSON.stringify({...collect(),camera:null,duration_ms:null,screenshots:null})!==editingSnapshot;
   message(action==='submit'?'已提交并保存视图':action==='undo'?'已新增撤销记录，可重新评审':'已暂存 · '+new Date().toLocaleTimeString());
   await refreshQueue();return true;
  }catch(e){message(e.message,true);if(e.conflict){conflict=true;$('reload-item').hidden=false;$('submit').disabled=true;}return false;}
 });return chain;
}
async function openItem(id,{discard=false}={}){
 if(loading)return;clearTimeout(saveTimer);loading=true;form.inert=true;
 try{
  if(!discard&&dirty&&!(await save('draft')))return;
  await chain;if(conflict&&!discard)return;
  const data=await api('/items/'+id);current=data;window.history.replaceState(null,'','#'+id);conflict=data.stale;dirty=false;selection=null;annotations=structuredClone(data.rating.annotations||[]);detailsViewed=!!data.rating.details_viewed;
  baseTime=data.rating.duration_ms||0;opened=Date.now();form.reset();score=data.rating.score??null;
  for(const r of form.querySelectorAll('input[name=adoption]')){r.checked=r.value===data.rating.adoption;r.disabled=!data.sides[0].eligible&&r.value!=='information';}
  for(const r of form.querySelectorAll('input[name=pair]'))r.checked=r.value===data.rating.pair_choice;
  for(const r of $('tags').querySelectorAll('input'))r.checked=(data.rating.tags||[]).includes(r.value);
  $('note').value=data.rating.note||'';$('review-reason').value=data.rating.review_reason||'';
  for(const s of $('dimensions').querySelectorAll('select'))s.value=data.rating.dimensions?.[s.name]??'';
  $('single-rating').hidden=data.mode==='pair';$('pair-rating').hidden=data.mode!=='pair';$('view-b').hidden=data.mode!=='pair';
  $('item-name').textContent=`${data.mode==='pair'?'对比':'方案'} ${String(data.number).padStart(3,'0')}`;
  $('diagnostic').hidden=data.sides.every(s=>s.eligible);$('diagnostic').textContent='诊断样本：'+data.sides.filter(s=>!s.eligible).map(s=>s.diagnosis||'未通过完整检查').join('；')+'。请记录问题并选“信息不足”，不计人工质量分。';
  $('checks').textContent=data.sides.every(s=>s.eligible)?'公共几何检查通过 · 示意模型':'诊断队列 · 请查看问题';
  $('technical').hidden=true;$('technical').replaceChildren();$('selected').textContent='未选择局部管件';$('add-annotation').disabled=true;$('reload-item').hidden=!conflict;$('submit').disabled=conflict;
  updateScore();draw(data);await Promise.all(viewers.slice(0,data.sides.length).map(v=>v.whenReady()));drawAnnotations();renderQueue();message(conflict?'显示版本已变化，请先生成新的评审版本':data.action==='submit'?'已提交 · 修改会另存修订':data.revision?'已恢复暂存记录':'尚未评分',conflict);
 }catch(e){message('载入失败：'+e.message,true);$('submit').disabled=true;}finally{loading=false;form.inert=false;}
}
function draw(data){
 const controls=Object.fromEntries(['ghost-equipment','show-envelopes','show-part-names','viewer-status'].map(id=>[id,$(id)]));
 while(viewers.length<data.sides.length){const index=viewers.length;viewers.push(createSceneViewer(index?$('view-b'):$('view-a'),{controls,onSelect:hit=>{selection={...hit,side:index,review_id:current.sides[index].review_id};$('selected').textContent=`${index?'B':'A'} · ${hit.part_id} · (${hit.point.map(x=>x.toFixed(1)).join(', ')}) mm`;$('add-annotation').disabled=false;},onCamera:camera=>{for(let j=0;j<viewers.length;j++)if(j!==index)viewers[j].setCamera(camera);}}));}
 const extent=[];
 data.sides.forEach((s,i)=>{const p=s.input,ports=p.ports;viewers[i].setFittingIds(s.fitting_ids);viewers[i].setGroups(null);
  const world={...p,start:ports[0].position,end:ports.at(-1).position,network_ports:ports};viewers[i].update(world,{id:s.review_id,tubes:s.tubes},s.model);
  for(const port of ports)extent.push(port.position);for(const b of p.obstacles||[])extent.push(b.min,b.max);for(const t of s.tubes)extent.push(...t.points);
 });
 for(let i=0;i<data.sides.length;i++)viewers[i].fit(extent,'iso');
 if(data.rating.camera?.[0])for(let i=0;i<data.sides.length;i++)viewers[i].setCamera(data.rating.camera[0]);
 const p=data.sides[0].input;$('requirements').textContent=`要求：轴向90° · 外径 ${p.diameter_mm} · R ${p.radius_mm} · 最小直段 ${p.min_straight_mm} · 间隙 ${p.clearance_mm} mm`;
 $('group-filter').replaceChildren(node('option','全部气路',{value:''}),...[...new Set(p.ports.map(x=>x.group))].map(g=>node('option',g,{value:g})));
}
function drawAnnotations(){$('annotations').replaceChildren(...annotations.map((a,i)=>{const row=node('article'),text=node('span',`${a.side?'B':'A'} · ${a.part_id}：${a.note}`),locate=node('button','定位',{type:'button'}),remove=node('button','移除',{type:'button'});locate.onclick=()=>{viewers[a.side].setCamera(a.camera);viewers[a.side].highlight(a.part_id);};remove.onclick=()=>{annotations.splice(i,1);drawAnnotations();changed();};row.append(text,locate,remove);return row;}));}
async function navigate(delta){const items=filtered(),index=items.findIndex(x=>x.id===current?.id),next=items[index+delta];if(next)await openItem(next.id);}
form.addEventListener('change',()=>{updateScore();changed();});form.addEventListener('input',changed);
form.onsubmit=async e=>{e.preventDefault();if(await save('submit')){if(dirty){message('提交时内容发生变化，请确认后再提交',true);return;}await navigate(1);}};
$('save').onclick=()=>save('draft');$('undo').onclick=async()=>{const id=current?.id;dirty=true;if(await save('undo'))await openItem(id,{discard:true});};$('reload-item').onclick=()=>openItem(current.id,{discard:true});
$('previous').onclick=()=>navigate(-1);$('next').onclick=()=>navigate(1);
for(const b of document.querySelectorAll('[data-view]'))b.onclick=()=>viewers[0]?.setView(b.dataset.view);
$('batch').onchange=async()=>{renderQueue();const first=filtered().find(x=>x.status!=='submitted')||filtered()[0];if(first)await openItem(first.id);};
for(const id of ['filter','tag-filter'])$(id).onchange=renderQueue;
$('group-filter').onchange=()=>viewers.forEach(v=>v.setGroups($('group-filter').value?[$('group-filter').value]:null));
$('add-annotation').onclick=()=>{if(!selection)return;$('annotation-target').textContent=`${selection.side?'B':'A'} · ${selection.part_id}`;$('annotation-note').value='';$('annotation-dialog').showModal();};
$('annotation-confirm').onclick=e=>{if(!$('annotation-note').value.trim()){e.preventDefault();return;}annotations.push({...selection,note:$('annotation-note').value.trim()});drawAnnotations();changed();};
$('details').onclick=async()=>{if(!current)return;try{detailsViewed=true;dirty=true;if(!(await save('draft')))return;const data=await api('/items/'+current.id+'?details=1');$('technical').hidden=false;$('technical').replaceChildren(...data.sides.map((s,i)=>{const section=node('section');section.append(node('h3',i?'方案 B':'方案 A'));if(!s.metrics)section.append(node('p','暂无完整方案统计'));else section.append(node('p',`管长 ${s.metrics.length_mm?.toFixed(1)} mm · 弯数 ${s.metrics.bend_count} · 接头 ${s.metrics.fitting_count} · 最小工艺余量 ${s.metrics.straight_margin_mm?.toFixed(1)} mm`));for(const t of s.ybc||[])section.append(node('pre',t.id+'\n'+t.rows.map(r=>`Y ${r.Y_mm.toFixed(2)}    B ${r.B_deg.toFixed(2)}    C ${r.C_deg.toFixed(2)}    R ${r.R_mm.toFixed(2)}`).join('\n')));return section;}));}catch(e){message(e.message,true);}};
$('export').onclick=()=>{const a=node('a',undefined,{href:'/api/review/export.csv',download:'review-ratings.csv'});a.click();};
$('backup').onclick=async()=>{if(dirty&&!(await save('draft')))return;try{const r=await api('/backup',{method:'POST',body:'{}'});message('完整备份已保存：'+r.name);}catch(e){message(e.message,true);}};
$('calibrate').onclick=()=>$('calibration-dialog').showModal();
$('freeze-calibration').onclick=async e=>{e.preventDefault();try{await api('/calibration',{method:'POST',body:JSON.stringify({minor_change_boundary:$('minor-boundary').value,interaction_confirmed:$('interaction-confirmed').checked})});$('calibration-dialog').close();message('校准标准已冻结，可进入负控与算法初筛');}catch(e){$('calibration-error').textContent=e.message;}};
document.addEventListener('keydown',e=>{const active=document.activeElement;if(['TEXTAREA','SELECT'].includes(active.tagName)||(active.tagName==='INPUT'&&!['radio','checkbox'].includes(active.type))||document.querySelector('dialog[open]'))return;if(e.altKey&&e.key==='ArrowRight'){e.preventDefault();navigate(1);}else if(e.altKey&&e.key==='ArrowLeft'){e.preventDefault();navigate(-1);}else if(/^[1-5]$/.test(e.key)&&current?.mode==='single'&&current.sides[0].eligible){e.preventDefault();score=Number(e.key);updateScore();changed();}});
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
makeControls();try{await refreshQueue();const resumed=queue.find(x=>x.id===location.hash.slice(1));if(resumed)$('batch').value=resumed.batch;const first=resumed||filtered().find(x=>x.status==='draft')||filtered().find(x=>x.status!=='submitted')||filtered()[0];if(first)await openItem(first.id);else message('暂无队列，请先导入校准样本');}catch(e){message(e.message,true);}
