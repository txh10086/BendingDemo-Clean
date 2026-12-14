import {createSceneViewer} from '/scene-viewer-core.js';
const $=id=>document.getElementById(id), clone=x=>structuredClone(x);
let cases=[],current=null,selected='',busy=false,sourceView=false,undo=[],activeJob=null,dragging=false;
const statusNames={original:'原始方案',draft:'草稿 · 待验证',validated:'检查通过 · 未采纳',adopted:'已采纳'};
const styleName=x=>x==='equipment_axes_90deg'?'轴向90°':'空间走管';
const node=(tag,text,attrs={})=>Object.assign(document.createElement(tag),{textContent:text,...attrs});
async function api(path,body){return window.bendingData.request('/api/fitting-edit'+path,body);}
function msg(text,error=false){$('status').textContent=text;$('status').classList.toggle('error',error);}
function request(extra={}){return {expected_revision:current.revision,request_id:crypto.randomUUID(),...extra};}
function axes(){return [...$('plane').value].map(Number);}
function editable(){return !busy&&!dragging&&!sourceView&&!!current;}
function controls(){
 for(const id of ['fitting','plane','x','y','z','orientation','apply-pose','snap','snap-mode','target','tolerance','auto-plan','reset','replan','note','save-note','source-view','complete','style'])$(id).disabled=busy||dragging||(!current&&id!=='style');
 $('adopt').disabled=!editable()||!current?.quality;$('undo').disabled=!editable()||!undo.length;
 if(sourceView)for(const id of ['apply-pose','replan','adopt','save-note'])$(id).disabled=true;
 $('cancel').hidden=!activeJob;
 $('continue-main').disabled=busy||dragging||!current?.source.metadata.result_hash;
 for(const b of $('queue').children)b.disabled=busy||dragging;
 configureViewer();
}
function configureViewer(){
 if(!viewer||!current)return;
 viewer.setFittingEditor({enabled:editable(),selected,fittings:current.fittings,movable:current.movable_ids,
  axes:axes(),ports:current.source.input.ports,connections:current.connections||current.source.solution.connections,
  snap:{enabled:$('snap').checked,mode:$('snap-mode').value,target:$('target').value,tolerance:Number($('tolerance').value)}});
}
const viewer=createSceneViewer($('viewer'),{controls:Object.fromEntries(['ghost-equipment','show-envelopes','show-part-names','show-port-names','viewer-status'].map(id=>[id,$(id)])),
 onSelect:hit=>{if(editable()&&current.movable_ids.includes(hit.part_id)){selected=hit.part_id;selectFitting();}},
 onFittingDragStart:({id})=>{selected=id;dragging=true;$('fitting').value=id;for(const b of $('queue').children)b.disabled=true;},
 onFittingDragMove:({center,events})=>{for(const [i,id] of ['x','y','z'].entries())$(id).value=Number(center[i].toFixed(3));$('badge').textContent='拖动预览 · 待验证';for(const cell of [...$('metrics').rows[1].cells].slice(1))cell.textContent='待验证';$('snap-status').textContent=events.length?events.map(e=>`${e.socket_id} ↔ ${e.target_id}：${'XYZ'[e.axis]}=${e.value.toFixed(1)} mm`).join('；'):'自由移动 · 松手保存并检查';},
 onFittingDragEnd:value=>{dragging=false;if(!value.changed){draw();return;}work(async()=>{const changes=clone(current.state.poses);changes[value.id].center=value.center;await commit(changes,value.events,'drag');});}
});
async function work(fn){if(busy)return;busy=true;controls();try{await fn();}catch(e){draw();msg(e.message,true);}finally{busy=false;controls();}}
function renderQueue(){
 const filtered=cases.filter(c=>!$('style').value||c.metadata.style===$('style').value);$('count').textContent=filtered.length;
 $('queue').replaceChildren(...filtered.map((c,i)=>{const b=node('button','');b.className=c.id===current?.id?'active':'';b.dataset.id=c.id;
  b.append(node('strong',c.metadata.label||c.metadata.scene||`方案 ${i+1}`),node('small',styleName(c.metadata.style)+' · '+(statusNames[c.status]||c.status)),node('div',(c.metadata.tags||[]).join(' · '),{className:'tags'}),node('small',`${c.metrics.length_mm.toFixed(1)} mm / ${c.metrics.bend_count} 弯`));b.onclick=()=>work(()=>load(c.id));return b;}));
}
async function refreshQueue(){cases=await api('/cases');renderQueue();}
function selectFitting(){
 $('fitting').value=selected;const f=current?.fittings.find(f=>f.id===selected);if(!f)return;
 for(const [i,id] of ['x','y','z'].entries())$(id).value=f.center[i];$('orientation').value=f.orientation;
 $('fitting-detail').textContent=`${f.name} · ${f.group} · 共 ${f.ports.length} 个孔口`;viewer.highlight(selected);configureViewer();
}
function draw(){
 if(!current)return;const p=current.source.input,solution=sourceView?current.source.solution:current.state.solution,model=sourceView?current.source.solution.model:current.model;
 const listed=cases.find(c=>c.id===current.id);if(listed){listed.status=current.state.action;listed.revision=current.revision;}
 viewer.setFittingIds(current.movable_ids);viewer.update({...p,start:p.ports[0].position,end:p.ports.at(-1).position,network_ports:p.ports},{id:current.id+':'+current.revision,tubes:solution?.tubes||[]},model);
 $('title').textContent=current.source.metadata.label||'干净实景接头调整';$('subtitle').textContent=styleName(p.routing_style)+' · '+(current.source.metadata.tags||[]).join(' / ');
 $('badge').textContent=sourceView?'正在查看原方案':statusNames[current.state.action];$('source-view').textContent=sourceView?'返回当前调整':'查看原方案';
 $('requirements').textContent=`外径 ${p.diameter_mm} · R ${p.radius_mm} · 最小直段 ${p.min_straight_mm} · 间隙 ${p.clearance_mm} mm；重算保持全部接头位置与连接关系。沿用原任务预算：单管首轮 ${p.planner_options.time_limit_s} 秒，整网最多 ${p.network_options.time_limit_s} 秒；超时加时重试计入总预算，找到完整方案即停止。`;
 const rows=[['原方案',current.source.solution.metrics],['当前',current.quality]];
 $('metrics').replaceChildren(...rows.map(([name,m])=>{const tr=document.createElement('tr');tr.append(node('td',name),...['connection_length_mm','length_mm','fitting_length_mm','bend_count','max_protrusion_mm','mean_standoff_mm'].map(k=>node('td',m?m[k]===undefined?'—':Number(m[k]).toFixed(k==='bend_count'?0:1):'待验证')));return tr;}));
 selectFitting();renderQueue();controls();
}
async function load(id){
 await saveNoteIfChanged();
 current=await api('/cases/'+id);sourceView=false;undo=[];selected=current.movable_ids[0]||'';
 $('fitting').replaceChildren(...current.movable_ids.map(id=>node('option',id,{value:id})));
 $('target').replaceChildren(node('option','同气路 · 优先直接相连气口',{value:''}),...current.source.input.ports.map(p=>node('option',`${p.id} · ${p.group}`,{value:p.id})));
 $('note').value=current.state.note||'';draw();await viewer.whenReady();history.replaceState(null,'','?case='+id);
 msg(current.revision?'已恢复最新修改；可继续拖动。':'原始候选已载入。拖动青色手柄开始调整。');
 if(current.state.action==='draft'&&current.attempt)msg('上次重算：'+(current.attempt.error||current.attempt.termination||current.attempt.state)+'；调整草稿已恢复。',true);
 const saved=JSON.parse(localStorage.getItem('fitting-edit-job:'+id)||'null');
 if(saved&&saved.revision===current.revision){activeJob=saved.id;await finishJob();}
}
async function commit(changes,snap=[],reason='numeric',adapters=current.port_adapters){
 undo.push({poses:clone(current.state.poses),port_adapters:clone(current.port_adapters)});
 current=await api('/cases/'+current.id+'/draft',request({poses:changes,port_adapters:adapters,snap,note:$('note').value,reason}));
 sourceView=false;draw();msg('调整已暂存，正在等待管路验证。');
 if($('auto-plan').checked)await plan();
}
async function plan(){
 const job=await api('/cases/'+current.id+'/plan',request());activeJob=job.id;
 localStorage.setItem('fitting-edit-job:'+current.id,JSON.stringify({id:job.id,revision:current.revision}));controls();await finishJob();
}
async function finishJob(){
 const caseId=current.id;let recorded=false;
 try{while(activeJob){
  const job=await window.bendingData.request('/api/network/jobs/'+activeJob+'/status');
  if(['queued','running'].includes(job.state)){msg(`正在重新走管… ${((job.progress?.elapsed_ms||0)/1000).toFixed(1)} 秒；当前布局已保存。`);await new Promise(r=>setTimeout(r,600));continue;}
  await api('/cases/'+caseId+'/attempt',request({job_id:activeJob}));recorded=true;
  if(job.state==='completed'&&job.solution_count>0){current=await api('/cases/'+caseId+'/validate',request({job_id:activeJob}));draw();msg('完整管路检查通过。满意后点击“采纳当前方案”。');}
  else {draw();msg(job.state==='cancelled'?'已取消重算；调整草稿已保留。':job.error||'本次预算内未找到完整管路；草稿已保留，可撤销、继续移动或重新尝试。',job.state!=='cancelled');}
  break;
 }}finally{activeJob=null;if(recorded)localStorage.removeItem('fitting-edit-job:'+caseId);await refreshQueue();}
}
async function saveNoteIfChanged(){if(current&&$('note').value!==(current.state.note||''))current=await api('/cases/'+current.id+'/note',request({note:$('note').value}));}
$('continue-main').onclick=()=>work(async()=>{await saveNoteIfChanged();location.href='/?mode=network&fitting_case='+encodeURIComponent(current.id);});
for(let i=0;i<24;i++)$('orientation').append(node('option','姿态 '+i,{value:i}));
$('fitting').onchange=()=>{selected=$('fitting').value;selectFitting();};
$('plane').onchange=()=>{viewer.setView({'02':'front','01':'top','12':'side','0':'front','1':'top','2':'front'}[$('plane').value]);configureViewer();};
for(const id of ['snap','snap-mode','target','tolerance'])$(id).onchange=configureViewer;
for(const b of document.querySelectorAll('[data-view]'))b.onclick=()=>viewer.setView(b.dataset.view);
$('style').onchange=renderQueue;
$('source-view').onclick=()=>{if(busy)return;sourceView=!sourceView;draw();};
$('apply-pose').onclick=()=>work(async()=>{if(!selected)return;const changes=clone(current.state.poses),center=['x','y','z'].map(id=>Number($(id).value));if(!center.every(Number.isFinite))throw Error('请输入有限坐标');changes[selected]={center,orientation:Number($('orientation').value)};await commit(changes,[],'numeric');});
$('undo').onclick=()=>work(async()=>{const prior=undo.pop();if(!prior)return;const savedUndo=clone(undo);await commit(prior.poses,[],'undo',prior.port_adapters);undo=savedUndo;});
$('reset').onclick=()=>work(()=>commit(Object.fromEntries(current.source.solution.fittings.filter(f=>f.kind!=='plug').map(f=>[f.id,{center:f.center,orientation:f.orientation}])),[],'reset',Object.fromEntries(current.source.solution.fittings.filter(f=>f.mount).map(f=>[f.mount.device_port,f.orientation]))));
$('replan').onclick=()=>work(plan);
$('cancel').onclick=async()=>{if(!activeJob)return;try{await fetch('/api/network/jobs/'+activeJob+'/cancel',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});msg('正在取消重算…');}catch(e){msg(e.message,true);}};
$('adopt').onclick=()=>work(async()=>{current=await api('/cases/'+current.id+'/adopt',request({note:$('note').value}));await refreshQueue();draw();msg('已采纳并保存。继续调整其他方案，完成后在聊天中告诉我。');});
$('save-note').onclick=()=>work(async()=>{current=await api('/cases/'+current.id+'/note',request({note:$('note').value}));draw();msg('备注已暂存。');});
$('complete').onclick=()=>work(async()=>{await saveNoteIfChanged();const r=await api('/complete',{});msg(`本轮已保存 ${r.adopted} 个采纳方案。完成后在聊天中告诉我，即可据此分析优化项。`);});
window.addEventListener('beforeunload',event=>{if(dragging||(current&&$('note').value!==(current.state.note||''))){event.preventDefault();event.returnValue='';}});
await work(async()=>{await refreshQueue();const requested=new URLSearchParams(location.search).get('case');if(requested||cases[0])await load(requested||cases[0].id);else{msg('正在准备干净实景高分候选。');$('title').textContent='候选准备中';}});
