const $=id=>document.getElementById(id),copy=value=>structuredClone(value),bridge=window.networkWorkbench;
const panel=document.createElement('section');panel.id='main-fitting-panel';panel.hidden=true;
panel.innerHTML=`<div class="main-fit-heading"><div><h2>手动优化接头 <span id="mf-badge"></span></h2><p id="mf-title"></p></div><button id="mf-close">返回规划结果</button></div>
 <p id="mf-budget" class="help"></p>
 <details open><summary>设备气口接头</summary><div class="main-fit-grid"><label>设备气口<select id="mf-adapter-port"></select></label><label>接法 / 出管方向<select id="mf-adapter-direction"></select></label></div><p id="mf-fixed-position" class="help"></p><button id="mf-adapter-apply">应用气口接法</button><p id="mf-adapter-help" class="help">选择气口和出管方向，可添加、转向或移除弯头。弯头入口始终贴合设备气口，管路检查通过后再应用。</p></details>
 <div class="main-fit-grid"><label>自由接头<select id="mf-fitting"></select></label><label>拖动平面 / 单轴<select id="mf-plane"><option value="02">XZ · 正面</option><option value="01">XY · 水平</option><option value="12">YZ · 侧面</option><option value="0">X轴</option><option value="1">Y轴</option><option value="2">Z轴</option></select></label>
 <label>目标气口<select id="mf-target"></select></label><label>吸附距离 mm<input id="mf-tolerance" type="number" min="0" max="100" value="8"></label></div>
 <div class="main-fit-options"><label><input id="mf-snap" type="checkbox" checked> 自动对齐吸附</label><select id="mf-snap-mode" aria-label="对齐基准"><option value="socket">对齐实际孔口</option><option value="center">对齐接头中心</option></select><label><input id="mf-auto" type="checkbox" checked> 松手后自动重新走管</label><button id="mf-source">查看调整前</button></div>
 <details><summary>坐标、姿态与备注</summary><div class="main-fit-grid"><label>X mm<input id="mf-x" type="number" step="1"></label><label>Y mm<input id="mf-y" type="number" step="1"></label><label>Z mm<input id="mf-z" type="number" step="1"></label><label>接头姿态<select id="mf-orientation"></select></label></div><div class="main-fit-options"><button id="mf-pose">应用坐标 / 姿态</button><label class="main-fit-note">调整原因（可选）<input id="mf-note" type="text" maxlength="5000" placeholder="例如：与气口持平、减少局部小弯"></label><button id="mf-save-note">保存备注</button></div></details>
 <div class="main-fit-actions"><button id="mf-export-applied">导出已应用方案</button><button id="mf-undo">撤销上一步</button><button id="mf-reset">恢复调整前</button><button id="mf-plan">重新走管并检查</button><button id="mf-cancel" hidden>取消重算，保留草稿</button><button id="mf-apply" class="main-fit-primary">应用到当前方案</button></div>
 <div class="main-fit-bottom"><p id="mf-status" role="status" aria-live="polite"></p><table><thead><tr><th></th><th>连接总长 mm</th><th>管材 mm</th><th>接头段 mm</th><th>弯数</th><th>外凸 mm</th><th>最小间隙 / 要求 mm</th></tr></thead><tbody id="mf-metrics"></tbody></table></div>
 <p class="help">长度比较包含接头内部中心线，插入段不重复计入；管材列保持实际展开下料长度。</p>
 <p id="mf-snap-status" class="help">拖动青色接头手柄；空白处旋转，滚轮缩放。设备口弯头和原锁定接头保持固定。</p>`;
document.querySelector('.canvas-wrap').before(panel);
const start=document.createElement('button');start.id='main-fitting-start';start.textContent='手动优化接头';start.disabled=true;
const resume=document.createElement('button');resume.id='main-fitting-resume';resume.textContent='继续上次调整';
document.querySelector('.scene-toolbar').append(start);document.querySelector('.views').append(resume);
let editorEpoch=0,internalTransition=false,taskEpoch=null,appliedContext=null;
let displayEvaluation=null,current=null,selected='',busy=false,dragging=false,pending=false,sourceView=false,activeJob=null,undo=[],locked=[];
const lastKey='bending-main-fitting-case',stateNames={original:'原方案',draft:'草稿 · 待验证',validated:'检查通过 · 待应用',adopted:'已应用'};
const option=(label,value)=>new Option(label,value),axes=()=>[...$('mf-plane').value].map(Number);
const originalAdapters=()=>Object.fromEntries(current.source.solution.fittings.filter(f=>f.mount&&['elbow','tee'].includes(f.kind)).map(f=>[f.mount.device_port,f.orientation]));
const snapshot=()=>({poses:copy(current.state.poses),port_adapters:copy(current.port_adapters||originalAdapters())});
const abandoned=()=>Object.assign(Error('编辑请求已过期'),{abandoned:true});
async function api(path,body){const epoch=editorEpoch,id=current?.id,revision=current?.revision;try{const value=await window.bendingData.request('/api/fitting-edit'+path,body);if(epoch!==editorEpoch||id!==current?.id||revision!==current?.revision)throw abandoned();return value;}catch(e){if(epoch!==editorEpoch||id!==current?.id||revision!==current?.revision)throw abandoned();throw e;}}
async function present(result,id){internalTransition=true;try{await bridge.presentEdited(result,id);}finally{internalTransition=false;taskEpoch=window.workbenchState.value.epoch;}}

function message(value,error=false){if(panel.hidden)$('message').textContent=value;$('mf-status').textContent=value;$('mf-status').classList.toggle('error',error);}
function request(extra={}){return {expected_revision:current.revision,request_id:crypto.randomUUID(),...extra};}
function available(){const context=bridge.editContext();start.hidden=!context.active;resume.hidden=!localStorage.getItem(lastKey);start.disabled=!context.ready||!!current||busy;resume.disabled=!!current||busy||context.running;}
function syncLocks(){const known=new Set(locked.map(([el])=>el));for(const el of document.querySelectorAll('.layout > aside input,.layout > aside select,.layout > aside textarea,.layout > aside button,#mode-single,#mode-network,#save-input,#import,#compare,#compare-export,#generate,#json,#net-zip,.program button')){if(!known.has(el))locked.push([el,el.disabled]);el.disabled=true;}}
function lockMain(){syncLocks();bridge.editing(true);}
function release(){editorEpoch++;taskEpoch=null;activeJob=null;busy=false;exitDialog.close();exportDialog.close();for(const [el,disabled] of locked)el.disabled=disabled;locked=[];window.sceneViewer?.setFittingEditor(null);window.sceneViewer?.setFittingIds([]);panel.hidden=true;current=null;sourceView=false;pending=false;bridge.editing(false);available();}
function configure(){if(!current||dragging)return;window.sceneViewer?.setFittingEditor({enabled:!busy&&!sourceView,selected,fittings:current.fittings,movable:current.movable_ids,
 axes:axes(),ports:current.source.input.ports,connections:current.connections||current.source.solution.connections,hideRoutes:pending,
 snap:{enabled:$('mf-snap').checked,mode:$('mf-snap-mode').value,target:$('mf-target').value,tolerance:Number($('mf-tolerance').value)}});}
function controls(){for(const el of panel.querySelectorAll('input,select,button'))el.disabled=busy||dragging||!current;
 $('mf-cancel').hidden=!activeJob;$('mf-cancel').disabled=!activeJob;
 $('mf-apply').disabled=busy||dragging||sourceView||!current?.quality||!['validated','original'].includes(current?.state.action)||!window.workbenchVerified(current?.state.solution);
 $('mf-export-applied').disabled=busy||dragging||!appliedContext;
 if(!selected)for(const id of ['mf-x','mf-y','mf-z','mf-orientation','mf-pose','mf-plane','mf-target','mf-snap','mf-snap-mode','mf-tolerance'])$(id).disabled=true;
 $('mf-undo').disabled=busy||dragging||sourceView||!undo.length;
 if(sourceView)for(const id of ['mf-pose','mf-plan','mf-reset','mf-save-note','mf-adapter-apply'])$(id).disabled=true;
 const adapter=current?.port_adapter_choices?.find(x=>x.device_port===$('mf-adapter-port').value);
 $('mf-adapter-apply').disabled=busy||dragging||sourceView||!adapter||adapter.locked||!adapter.orientations.length;
 configure();available();}
function selection(){const fit=current?.fittings.find(f=>f.id===selected);$('mf-fitting').value=selected;if(!fit)return;
 ['x','y','z'].forEach((id,i)=>{$('mf-'+id).value=fit.center[i];});$('mf-orientation').value=fit.orientation;window.sceneViewer.highlight(selected);configure();}
function adapterSelection(){if(!current)return;const row=current.port_adapter_choices?.find(x=>x.device_port===$('mf-adapter-port').value);
 const port=current.source.input.ports.find(p=>p.id===row?.device_port);$('mf-fixed-position').textContent=port?'固定孔口 XYZ：'+port.position.map(v=>Number(v).toFixed(3)).join(' / ')+' mm（只读）':'无设备气口';
 const direct=option(row?.manufacturer_catalogue?'设备口直通（厂家型号）':'直接接管（不装弯头）','');direct.disabled=!!row?.required;
 $('mf-adapter-direction').replaceChildren(direct,...(row?.orientations||[]).map(x=>option((row?.mounted_kind==='tee'?'直装三通 · ':'90°弯头 · 朝 ')+x.label,String(x.orientation))));
 $('mf-adapter-direction').value=current.port_adapters?.[row?.device_port]??'';
 $('mf-adapter-help').textContent=row?.mounted_kind==='tee'?'直装三通固定在原孔口；两路出口一同旋转。保存后重算并检查，通过后才能应用。':row&&!row.orientations.length?'此气口为斜向轴线，当前正交弯头目录没有可用安装方向。':row?.locked?'此气口弯头在原任务中锁定，不能改动。':row?.required?'此气口要求使用弯头；可选择出管方向，不能移除。':'弯头入口始终贴合设备气口。选择出管方向并保存后，重新走管检查，最后应用到方案。';controls();}
function draw(){if(!current)return;const source=current.source,p=source.input,s=sourceView?source.solution:current.state.solution,model=sourceView?source.solution.model:current.model;
 window.sceneViewer.setFittingIds(current.movable_ids);window.sceneViewer.update({...p,start:p.ports[0].position,end:p.ports.at(-1).position,network_ports:p.ports},
 {id:current.id+':'+current.revision+':'+sourceView,tubes:s?.tubes||[]},model);
 $('mf-title').textContent=source.metadata.label||source.input.name;$('mf-badge').textContent=sourceView?'正在查看调整前':stateNames[current.state.action];
 $('mf-budget').textContent=`沿用原任务预算：单管首轮 ${p.planner_options.time_limit_s} 秒，整网最多 ${p.network_options.time_limit_s} 秒。先保留合格旧管，再在同一布局预算内检查改线。`;
 $('mf-source').textContent=sourceView?'返回当前调整':'查看调整前';$('mf-metrics').replaceChildren();
 const required=source.input.clearance_mm;
 for(const [name,m] of [['调整前',source.solution.metrics],['当前',current.quality]]){const tr=document.createElement('tr');const gap=window.jobView.gapText(m,required);for(const text of [name,...['connection_length_mm','length_mm','fitting_length_mm','bend_count','max_protrusion_mm'].map(k=>m?m[k]===undefined?'—':Number(m[k]).toFixed(k==='bend_count'?0:2):'待验证'),gap]){const td=document.createElement('td');td.textContent=text;tr.append(td);}$('mf-metrics').append(tr);}
 selection();adapterSelection();controls();}
async function work(fn){if(busy||dragging)return;const epoch=++editorEpoch;busy=true;controls();try{await fn();}catch(e){if(epoch!==editorEpoch||e.abandoned)return;pending=false;if(e.status===409&&current){const id=current.id;const latest=await api('/cases/'+id);if(epoch!==editorEpoch)return;current=latest;$('mf-note').value=latest.state.note||'';undo=[];sourceView=false;draw();message('版本冲突：已载入最新修订 '+latest.revision+'，请核对后继续；本次修改未覆盖它。',true);}else{if(current)draw();message(e.message,true);}}finally{if(epoch===editorEpoch){busy=false;controls();}}}
async function open(item){const layerMenu=document.querySelector('.wb-layers');if(layerMenu)layerMenu.open=false;const epoch=editorEpoch;taskEpoch=window.workbenchState.value.epoch;current=item;selected=item.movable_ids[0]||'';sourceView=false;undo=[];localStorage.setItem(lastKey,item.id);
 $('mf-fitting').replaceChildren(...item.movable_ids.map(id=>option(id,id)));$('mf-target').replaceChildren(option('同气路 · 优先直接相连',''),...item.source.input.ports.map(p=>option(p.id+' · '+p.group,p.id)));
 $('mf-adapter-port').replaceChildren(...(item.port_adapter_choices||[]).map(p=>option(p.device_port+' · '+p.group,p.device_port)));
 $('mf-note').value=item.state.note||'';panel.hidden=false;draw();await window.sceneViewer.whenReady();if(epoch!==editorEpoch||current?.id!==item.id)return;message(item.movable_ids.length?'可调整设备口接头方向，或拖动青色手柄调整接头。修改暂存后，检查通过才可应用。':'可在上方调整设备口接头；原锁定接头保持固定。');
 panel.scrollIntoView({block:'start'});
 if(current.state.action==='draft'&&current.attempt)message('上次重算：'+(current.attempt.error||current.attempt.termination||current.attempt.state)+'；草稿已恢复。',true);
 const saved=JSON.parse(localStorage.getItem('main-fitting-job:'+item.id)||'null');
 if(saved&&saved.revision===item.revision){activeJob=saved.id;await finishJob();}}
start.onclick=()=>work(async()=>{const context=bridge.editContext();if(!context.ready)throw Error('先生成并选择一个完整方案');lockMain();panel.hidden=false;message('正在载入当前方案…');
 displayEvaluation=context.evaluation;appliedContext=copy(bridge.resultContext());taskEpoch=window.workbenchState.value.epoch;try{const item=context.case_id?await api('/cases/'+context.case_id):await api('/from-job',{job_id:context.job_id,solution_id:context.solution_id,evaluation:context.evaluation});await open(item);}catch(e){if(!e.abandoned){release();message(e.message,true);}throw e;}});
async function restoreCase(id){if(!/^[a-f0-9]{24}$/.test(id||''))throw Error('接头方案编号无效');lockMain();panel.hidden=false;message('正在恢复已保存的调整…');
 try{const item=await api('/cases/'+id),result=await api('/cases/'+id+'/rerank',{revision:item.applied_revision??0,original:item.applied_revision==null});displayEvaluation=result.display_evaluation||result.input.evaluation;await present(result,id);appliedContext=copy(bridge.resultContext());await open(item);}catch(e){if(!e.abandoned){release();message(e.message,true);}throw e;}}
window.mainFittingWorkbench={restore:id=>work(()=>restoreCase(id))};
resume.onclick=()=>{const id=localStorage.getItem(lastKey);if(id)return window.mainFittingWorkbench.restore(id);};
async function saveNote(){if(current&&$('mf-note').value!==(current.state.note||''))current=await api('/cases/'+current.id+'/note',request({note:$('mf-note').value}));}
async function commit(changes,snap=[],reason='numeric',recordUndo=true,adapters=current.port_adapters){pending=true;configure();const previous=snapshot();
 current=await api('/cases/'+current.id+'/draft',request({poses:changes,port_adapters:adapters,snap,reason,note:$('mf-note').value}));if(recordUndo)undo.push(previous);
 pending=false;sourceView=false;draw();message('接头位置已暂存，管路待验证。');if($('mf-auto').checked)await plan();}
async function plan(){const epoch=editorEpoch,caseId=current.id,rev=current.revision;const job=await window.bendingData.request('/api/fitting-edit/cases/'+caseId+'/plan',request({evaluation:displayEvaluation}));if(epoch!==editorEpoch||current?.id!==caseId||current.revision!==rev){window.workbenchCancelJob('network',job.id);throw abandoned();}activeJob=job.id;localStorage.setItem('main-fitting-job:'+current.id,JSON.stringify({id:job.id,revision:current.revision}));controls();await finishJob();}
async function finishJob(){const caseId=current.id,rev=current.revision,epoch=editorEpoch,jobId=activeJob;let recorded=false;
 try{while(activeJob){const job=await window.bendingData.request('/api/network/jobs/'+jobId+'/status');if(epoch!==editorEpoch||current?.id!==caseId||current.revision!==rev){window.workbenchCancelJob('network',jobId);throw abandoned();}
  if(['queued','running'].includes(job.state)){message('正在保持接头位置重新走管… '+((job.progress?.elapsed_ms||0)/1000).toFixed(1)+' 秒');await new Promise(r=>setTimeout(r,500));continue;}
  await api('/cases/'+caseId+'/attempt',request({job_id:activeJob}));recorded=true;
  if(job.state==='completed'&&job.solution_count>0){current=await api('/cases/'+caseId+'/validate',request({job_id:activeJob}));draw();message('整网检查通过。点击“应用到当前方案”即可继续查看和导出。');}
  else{draw();message(job.state==='cancelled'?'重算已取消，调整草稿已保留。':job.error||'本次未找到完整管路。草稿已保留，可撤销或继续调整。',job.state!=='cancelled');}break;
 }}finally{if(epoch===editorEpoch){activeJob=null;if(recorded)localStorage.removeItem('main-fitting-job:'+caseId);}}}
for(let i=0;i<24;i++)$('mf-orientation').append(option('姿态 '+i,i));
$('mf-fitting').onchange=()=>{selected=$('mf-fitting').value;selection();};
$('mf-adapter-port').onchange=adapterSelection;
$('mf-adapter-apply').onclick=()=>work(async()=>{const previous=snapshot(),value=$('mf-adapter-direction').value;pending=true;configure();
 current=await api('/cases/'+current.id+'/adapter',request({device_port:$('mf-adapter-port').value,orientation:value===''?null:Number(value),note:$('mf-note').value}));
 undo.push(previous);pending=false;sourceView=false;draw();message('气口接法已保存为草稿，管路待验证。');if($('mf-auto').checked)await plan();});
$('mf-plane').onchange=()=>{window.sceneViewer.setView({'02':'front','01':'top','12':'side','0':'front','1':'top','2':'front'}[$('mf-plane').value]);configure();};
for(const id of ['mf-snap','mf-snap-mode','mf-target','mf-tolerance'])$(id).onchange=configure;
$('mf-source').onclick=()=>{sourceView=!sourceView;draw();};
$('mf-pose').onclick=()=>work(async()=>{if(!selected)return;const center=['x','y','z'].map(id=>{const text=$('mf-'+id).value;if(!text.trim())throw Error('坐标不能为空');return Number(text);});if(!center.every(Number.isFinite))throw Error('请输入有效坐标');const changes=copy(current.state.poses);changes[selected]={center,orientation:Number($('mf-orientation').value)};await commit(changes);});
$('mf-undo').onclick=()=>work(async()=>{const previous=undo.at(-1);if(!previous)return;await commit(previous.poses,[],'undo',false,previous.port_adapters);undo.pop();});
$('mf-reset').onclick=()=>work(()=>commit(Object.fromEntries(current.source.solution.fittings.filter(f=>f.kind!=='plug').map(f=>[f.id,{center:f.center,orientation:f.orientation}])),[],'reset',true,originalAdapters()));
$('mf-plan').onclick=()=>work(plan);
$('mf-cancel').onclick=async()=>{if(!activeJob)return;try{await fetch('/api/network/jobs/'+activeJob+'/cancel',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});message('正在取消重算，草稿已保存…');}catch(e){message(e.message,true);}};
$('mf-save-note').onclick=()=>work(async()=>{await saveNote();draw();message('备注已保存。');});
const exitDialog=document.createElement('dialog');exitDialog.className='wb-choice-dialog';exitDialog.innerHTML='<h2>退出接头编辑</h2><p>位置和接法已暂存。请选择如何处理草稿。</p><div><button id="mf-keep-exit">保留草稿并退出</button><button id="mf-discard-exit">放弃草稿</button><button id="mf-continue">继续编辑</button></div>';document.body.append(exitDialog);
$('mf-close').onclick=()=>{if(current?.state.action==='draft'||current?.state.action==='validated'||$('mf-note').value!==(current?.state.note||''))exitDialog.showModal();else{release();$('message').textContent='已返回当前已应用方案。';}};
$('mf-continue').onclick=()=>exitDialog.close();
$('mf-keep-exit').onclick=()=>work(async()=>{await saveNote();release();$('message').textContent='草稿已暂存，尚未应用；可继续上次调整。';});
$('mf-discard-exit').onclick=()=>work(async()=>{current=await api('/cases/'+current.id+'/discard',request());release();$('message').textContent='已放弃当前草稿，返回已应用方案；历史修订仍保留。';});
$('mf-apply').onclick=()=>work(async()=>{current=await api('/cases/'+current.id+'/adopt',request({note:$('mf-note').value}));const result=await api('/cases/'+current.id+'/rerank',{evaluation:displayEvaluation,revision:current.revision});await present(result,current.id);release();});
window.addEventListener('workbench-state-change',()=>{if(taskEpoch!==null&&!internalTransition&&taskEpoch!==window.workbenchState.value.epoch){const id=activeJob;release();if(id)window.workbenchCancelJob('network',id);}});
window.addEventListener('network-workbench-change',()=>{if(locked.length)syncLocks();available();});
window.addEventListener('network-tube-select',event=>{if(!current||busy||dragging||sourceView)return;const id=current.movable_ids.find(id=>event.detail===id||event.detail?.startsWith(id+'/'));if(id){selected=id;selection();}});
window.addEventListener('network-fitting-drag-start',event=>{if(!current)return;selected=event.detail.id;dragging=true;controls();});
window.addEventListener('network-fitting-drag-move',event=>{if(!current)return;const {center,events}=event.detail;['x','y','z'].forEach((id,i)=>{$('mf-'+id).value=Number(center[i].toFixed(3));});$('mf-badge').textContent='拖动预览 · 待验证';for(const row of $('mf-metrics').rows)if(row.cells[0]?.textContent==='当前')for(const td of [...row.cells].slice(1))td.textContent='待验证';$('mf-snap-status').textContent=events.length?events.map(e=>`${e.socket_id} ↔ ${e.target_id}：${'XYZ'[e.axis]}=${e.value.toFixed(1)} mm`).join('；'):'自由移动；松手后保存。';});
window.addEventListener('network-fitting-drag-end',event=>{if(!current)return;dragging=false;const value=event.detail;if(!value.changed){draw();return;}pending=true;work(async()=>{const changes=copy(current.state.poses);changes[value.id].center=value.center;await commit(changes,value.events,'drag');});});
window.addEventListener('beforeunload',event=>{if(current&&(busy||dragging||$('mf-note').value!==(current.state.note||''))){event.preventDefault();event.returnValue='';}});
available();

const exportDialog=document.createElement('dialog');exportDialog.className='wb-choice-dialog';exportDialog.innerHTML='<h2>导出已应用方案</h2><p id="mf-export-version"></p><div>'+[['json','结果 JSON'],['model','模型 JSON'],['csv','管路 CSV'],['image','图片'],['zip','整网 ZIP']].map(([id,label])=>'<button data-applied-export="'+id+'">'+label+'</button>').join('')+'<button id="mf-export-close">关闭</button></div>';document.body.append(exportDialog);
$('mf-export-close').onclick=()=>exportDialog.close();
$('mf-export-applied').onclick=()=>{if(!appliedContext)return;const m=appliedContext.result.manual_edit;$('mf-export-version').textContent=(m?'档案 '+m.case_id+' · 修订 '+m.revision:'原规划 '+appliedContext.source.job_id)+' · '+appliedContext.selected.id+'；当前草稿不包含在导出中。';exportDialog.showModal();};
function download(name,value,type){const url=URL.createObjectURL(value instanceof Blob?value:new Blob([value],{type})),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),3000);}
exportDialog.addEventListener('click',async event=>{const kind=event.target.dataset.appliedExport;if(!kind||!appliedContext)return;const context=appliedContext,epoch=editorEpoch,c=context.selected,r=context.result,source=context.source,allowed=()=>appliedContext===context&&epoch===editorEpoch&&window.workbenchVerified(c);try{
 if(kind==='json')download('已应用_'+c.id+'.json',JSON.stringify({...r,solutions:[c]},null,2),'application/json');
 if(kind==='model')download('已应用模型_'+c.id+'.json',JSON.stringify(c.model,null,2),'application/json');
 if(kind==='csv'){const cols=['tube','step','kind','Y_mm','B_deg','C_deg','R_mm','bend_dir'];download('已应用管路_'+c.id+'.csv','\ufeff'+[cols.join(','),...c.tubes.flatMap(t=>t.rows.map(row=>[t.id,...cols.slice(1).map(k=>row[k]??'')].join(',')))].join('\r\n'),'text/csv;charset=utf-8');}
 if(kind==='image')await window.workbenchExportImage({input:r.input,candidate:c,model:c.model,label:'已应用 '+c.id+' · 修订 '+(r.manual_edit?.revision??0),allowed});
 if(kind==='zip'){const response=await fetch(source.case_id?'/api/fitting-edit/cases/'+source.case_id+'/export':'/api/network/jobs/'+source.job_id+'/export',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({solution_id:c.id,revision:r.manual_edit?.revision,original:r.manual_edit?.original,evaluation:r.display_evaluation||r.input.evaluation})});if(!response.ok)throw Error((await response.json()).error);const blob=await response.blob();if(allowed())download('已应用_'+c.id+'.zip',blob,'application/zip');}
 }catch(e){if(allowed())message(e.message,true);}});
