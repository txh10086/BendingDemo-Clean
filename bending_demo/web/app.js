const $=id=>document.getElementById(id), dirs=[[1,0,0],[-1,0,0],[0,1,0],[0,-1,0],[0,0,1],[0,0,-1]], labels=['+X','−X','+Y','−Y','+Z','−Z'];
window.checkBackend=async()=>{
 const response=await fetch('/api/health'),h=await response.json(),v=document.querySelector('.version');
 v.textContent='后端 v'+h.version;v.title='运行构建 '+(h.build_id||'未知');
 if(!h.build_id||h.restart_required)throw Error('后端需要更新：请保存任务，重新运行 START_DEMO.cmd 后刷新页面');
 if(document.querySelector('meta[name="backend-build"]')?.content!==h.build_id)throw Error('后端已更新，请保存任务后刷新页面再导入');
 if(h.storage?.low_space)throw Error('项目所在磁盘空间不足，暂不能保存新任务或人工修改。请先释放磁盘空间。');
 return h;
};
window.checkBackend().catch(e=>{document.getElementById('message').textContent=e.message;});
let algorithms=[],comparison=[],examples=[],result=null,selected=null,stale=true,busy=false,revision=0,yaw=-.63,pitch=.52,zoom=1,drag=null;
let singleTaskName='自定义单管任务';
let activeAssembly=null,activeScene=null,sceneLoading=false,sceneError='',sceneTicket=0,layoutDirty=false;
function singleActions(){for(const id of ['generate','compare','compare-all'])$(id).disabled=busy||sceneLoading||!!sceneError;}
// Raw form drafts preserve even temporarily incomplete edits. Loading geometry
// never silently replaces settings the user has changed in the current mode.
const workbenchSettings=(()=>{
 const shared=['algorithm','routing-style','local-spatial','bend-die-profile','diameter','wall','radius','straight','clearance','pipe-gap','seed','time-limit','iterations','grid-step','attempts','single-evaluation','eval-profile','eval-c','eval-b','eval-regularity','eval-compactness',...['length','bends','fittings','connections','large_c','large_b'].map(k=>'weight-'+k)];
 const network=['net-strategy','net-joint','net-budget','net-layouts','net-beam','net-step','net-first-solution','net-escape','net-fitting-specs',...['tee','cross','union','elbow','manifold2','manifold4','manifold6'].map(k=>'net-kind-'+k)];
 const modes={single:{edited:new Set(),draft:null},network:{edited:new Set(),draft:null}};let current='single';
 const read=ids=>Object.fromEntries(ids.filter(id=>$(id)).map(id=>[id,$(id).type==='checkbox'?$(id).checked:$(id).value]));
 const restore=values=>{for(const [id,v] of Object.entries(values||{})){const el=$(id);if(el)(el.type==='checkbox'?el.checked=v:el.value=v);}window.bendDieControls?.sync(false);};
 function edited(e){if(!shared.includes(e.target.id)&&!network.includes(e.target.id))return;modes[current].edited.add(e.target.id);if(['diameter','bend-die-profile'].includes(e.target.id))modes[current].edited.add('radius');if(e.target.id==='eval-profile')shared.filter(id=>id.startsWith('weight-')||['eval-regularity','eval-compactness'].includes(id)).forEach(id=>modes[current].edited.add(id));}
 document.addEventListener('input',edited);document.addEventListener('change',edited);
 return {restore,preserved:()=>read([...modes[current].edited]),clear:()=>modes[current].edited.clear(),editedCount:()=>modes[current].edited.size,
  recommend:p=>{for(const [id,key,def] of [['diameter','diameter_mm',8],['wall','wall_mm',1],['radius','radius_mm',25],['straight','min_straight_mm',20],['clearance','clearance_mm',1],['pipe-gap','pipe_clearance_mm','']])$(id).value=p[key]??def;for(const [id,key,def] of [['seed','seed',7],['time-limit','time_limit_s',3],['iterations','max_iterations',6000],['grid-step','grid_step_mm',20],['attempts','attempts',3]])$(id).value=p.planner_options?.[key]??def;$('algorithm').value=p.algorithm||'auto';$('routing-style').value=p.routing_style||'algorithm_default';loadLocalSpatial(p);window.bendDieControls.load(p);algorithmHelp();},
  enter:next=>{if(next===current)return;modes[current].draft=read(shared);current=next;restore(modes[current].draft);algorithmHelp();}};
})();
for(const id of ['sd','ed'])dirs.forEach((d,i)=>$(id).add(new Option(labels[i],String(i))));
const text=(id,s)=>$(id).textContent=s;
function setStatus(s,kind='waiting'){text('status',s);$('status').className='status '+kind;}
function parameterSource(){const n=workbenchSettings.editedCount();text('parameter-source',n?`已保留你改过的 ${n} 项`:'参数来自示例或基线');}
const checkLabels={endpoint_tangents:'端点切向',radius_and_straight:'半径与净直段',finished_tube_obstacles:'成品管与障碍',self_interference:'管件自干涉',axis_ranges:'轴向范围',ybc_roundtrip:'YBC重建',connectivity:'气路连通',circuit_isolation:'气路隔离',port_occupancy:'气口占用',fitting_clearance:'接头间隙',tube_collision:'管件碰撞',socket_straights:'端部直段',equipment_axes_90deg:'全部轴向90°',equipment_axes_with_local_spatial_bends:'主体轴向及局部空间转接',step_fine_geometry:'STEP几何复核'};
window.renderCheckList=(host,checks)=>{host.replaceChildren();const data=checks&&typeof checks==='object'?checks:null;if(!data){const row=document.createElement('span');row.className='check-open';row.textContent='分项检查 · 未验证';host.append(row);return;}for(const [key,value] of Object.entries(data)){const row=document.createElement('span');const label=checkLabels[key]||key;const state=value==='PASS'?'通过':value==='FAIL'?'未通过':(value||'未验证');row.textContent=`${label} · ${state}`;if(value!=='PASS')row.className=value==='FAIL'?'check-fail':'check-open';host.append(row);}};
window.workbenchGapBelowLimit=(input,metrics,tubes=[])=>{
 if(!metrics||!input)return false;
 const below=(gap,limit)=>gap!=null&&limit!=null&&gap+1e-8<limit;
 if(input.pipe_clearance_mm==null)return below(metrics.min_clearance_mm,input.clearance_mm);
 const parts=tubes.length?tubes.map(t=>t.metrics):[metrics];
 return parts.some(m=>m&&(below(m.min_equipment_clearance_mm,input.clearance_mm)||below(m.min_pipe_clearance_mm,input.pipe_clearance_mm)));
};
function headlineGap(metrics,input){const gap=metrics?.min_clearance_mm;text('clearance-result',gap==null?'未验证':Number(gap).toFixed(2));$('clearance-result').classList.toggle('bad',window.workbenchGapBelowLimit(input,metrics));text('fitting-count',metrics?.fitting_count==null?'—':String(metrics.fitting_count));}
function invalidate(){if(window.networkWorkbench?.active())return window.networkWorkbench.invalidate();window.networkWorkbench?.discardPendingRank?.();const oldRun={...window.workbenchState.value};if(['queued','running','cancelling'].includes(oldRun.lifecycle))window.workbenchCancelJob(oldRun.mode,oldRun.jobId);window.workbenchState.invalidate('规划输入已修改');busy=false;singleActions();$('net-cancel').disabled=true;revision++;comparison=[];$('compare-export').disabled=true;$('compare-rows').replaceChildren();text('compare-progress','');$('execution').hidden=true;stale=true;for(const k of ['csv','json','image'])$(k).disabled=true;for(const k of ['length','bends','valid','error','clearance-result','fitting-count'])text(k,'—');$('clearance-result').classList.remove('bad');text('total','条');text('timing','');text('rejections','');$('candidates').replaceChildren();$('checks').replaceChildren();$('rows').innerHTML='<tr><td colspan="7" class="empty">参数已修改，重新生成后显示</td></tr>';if(!busy)setStatus('参数已修改，请重新生成');parameterSource();draw();}
document.querySelector('aside').addEventListener('input',event=>{if(!window.jobView.inputShouldInvalidate(event.target))return;invalidate();});
function input(){
 const advanced=JSON.parse($('advanced').value);
 const p={start:['sx','sy','sz'].map(k=>Number($(k).value)),end:['ex','ey','ez'].map(k=>Number($(k).value)),start_direction:dirs[+$('sd').value],end_direction:dirs[+$('ed').value],diameter_mm:Number($('diameter').value),wall_mm:Number($('wall').value),radius_mm:Number($('radius').value),min_straight_mm:Number($('straight').value),clearance_mm:Number($('clearance').value),obstacles:JSON.parse($('obstacles').value),...advanced,algorithm:$('algorithm').value||'auto',routing_style:$('routing-style').value,planner_options:{...advanced.planner_options,seed:Number($('seed').value),time_limit_s:Number($('time-limit').value),max_iterations:Number($('iterations').value),grid_step_mm:Number($('grid-step').value),attempts:Number($('attempts').value)}};
 for(const id of ['sx','sy','sz','ex','ey','ez','diameter','wall','radius','straight','clearance','seed','time-limit','iterations','grid-step','attempts'])if(!$(id).value.trim()||!Number.isFinite(Number($(id).value)))throw Error('请输入有效数值：'+($(id).labels?.[0]?.textContent||id));
 if($('pipe-gap').value!=='')p.pipe_clearance_mm=Number($('pipe-gap').value);
 if(activeScene||activeAssembly){p.scene=activeScene||activeAssembly.scene;p.extra_obstacles=p.obstacles;delete p.obstacles;}
 delete p.local_spatial_bends;if(p.routing_style==='equipment_axes_90deg')p.local_spatial_bends=$('local-spatial').checked;
 if(window.networkWorkbench?.singleEvaluation())p.evaluation=window.networkWorkbench.singleEvaluation();return window.bendDieControls.apply(p);
}
function routingHelp(){const axial=$('routing-style').value==='equipment_axes_90deg',local=$('local-spatial').checked;$('local-spatial-option').hidden=!axial;$('routing-style').querySelector('option[value=equipment_axes_90deg]').textContent=local?'横平竖直 · 允许局部空间转接':'横平竖直 · 轴向90°硬约束';text('routing-help',axial?(local?'主干沿场景X/Y/Z轴。倾斜气口可用端部短弯接入轴向主干，内部连续小弯也可局部简化；各段仍检查原半径、直段和安全间距。':'所有直段沿设备X/Y/Z轴、弯管为90°；不允许斜管。'):'空间走管允许斜管，仍检查碰撞、半径和端部直段。');}
function loadLocalSpatial(p){$('local-spatial').checked=p.local_spatial_bends??(p.routing_style!=='equipment_axes_90deg');routingHelp();}
$('routing-style').addEventListener('change',routingHelp);$('local-spatial').addEventListener('change',routingHelp);
function algorithmHelp(){routingHelp();const a=algorithms.find(x=>x.id===$('algorithm').value);text('algorithm-help',a?`${a.description} 来源：${a.source} ${a.version}`:'');const link=$('source-link');link.hidden=!a?.source_url;if(a?.source_url)link.href=a.source_url;}
async function loadTask(p,providedModel,{preserveSettings=false}={}){if(p.ports&&window.networkWorkbench)return window.networkWorkbench.load(p,{preserveSettings});if(window.networkWorkbench?.active())window.networkWorkbench.mode(false,{restoreSingle:false});window.workbenchReplace('single');busy=false;result=null;selected=null;singleTaskName=p.name||'自定义单管任务';
 const kept=preserveSettings?workbenchSettings.preserved():{};if(!preserveSettings)workbenchSettings.clear();
 window.networkWorkbench?.setSingleEvaluation(p.evaluation);const ticket=++sceneTicket,epoch=window.workbenchState.value.epoch;activeScene=p.scene?structuredClone(p.scene):null;activeAssembly=null;sceneLoading=!!p.scene&&!providedModel;sceneError='';invalidate();const ownsScene=()=>ticket===sceneTicket&&epoch===window.workbenchState.value.epoch&&!window.networkWorkbench?.active();
 $('routing-style').value=p.routing_style||'algorithm_default';loadLocalSpatial(p);$('algorithm').value=p.algorithm||'auto';if(!$('algorithm').value)throw Error('任务指定了未注册算法');
 const opts=p.planner_options||{};for(const [id,key,def] of [['seed','seed',7],['time-limit','time_limit_s',3],['iterations','max_iterations',6000],['grid-step','grid_step_mm',20],['attempts','attempts',3]])$(id).value=opts[key]??def;
 text('example-help',p.description||'可修改几何参数，并切换指定算法进行对比。');algorithmHelp();
 ['sx','sy','sz'].forEach((k,i)=>$(k).value=p.start[i]);['ex','ey','ez'].forEach((k,i)=>$(k).value=p.end[i]);
 const adv={};for(const [id,key] of [['sd','start_direction'],['ed','end_direction']]){const d=p[key]||[1,0,0],idx=dirs.findIndex(x=>JSON.stringify(x)===JSON.stringify(d));$(id).value=String(Math.max(0,idx));if(idx<0)adv[key]=d;}
 for(const [id,key,def] of [['diameter','diameter_mm',8],['wall','wall_mm',1],['radius','radius_mm',30],['straight','min_straight_mm',30],['clearance','clearance_mm',1],['pipe-gap','pipe_clearance_mm','']])$(id).value=p[key]??def;
 window.bendDieControls.load(p);
 for(const k of ['centerline','machine_limits','capsules','search_reference'])if(p[k])adv[k]=p[k];
 const extras=Object.fromEntries(Object.entries(opts).filter(([k])=>['search_method','search_pruning','max_search_work'].includes(k)));if(Object.keys(extras).length)adv.planner_options=extras;
 $('obstacles').value=JSON.stringify(p.scene?(p.extra_obstacles||[]):(p.obstacles||[]),null,2);$('advanced').value=JSON.stringify(adv,null,2);
 workbenchSettings.restore(kept);algorithmHelp();updateAssemblyEditor();
 // Apply controls before asynchronous work; a late model response cannot reset edits.
 try{if(p.scene){let model=providedModel;if(!model){const response=await fetch('/api/scene',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(p.scene)});const data=await response.json();if(!ownsScene())return false;if(!response.ok)throw Error(data.error||'装配场景加载失败');model=data.model;}if(!ownsScene())return false;activeAssembly=model;updateAssemblyEditor();}
  if(!ownsScene())return false;sceneLoading=false;invalidate();draw();return true;
 }catch(e){if(!ownsScene())return false;sceneError=e.message;text('message','场景加载失败，请重新载入任务：'+e.message);throw e;}finally{if(ownsScene()){sceneLoading=false;singleActions();}}
}
function updateAssemblyEditor(){
 const m=activeAssembly;$('assembly-editor').hidden=!m;$('assembly-summary').hidden=!m;layoutDirty=false;
 text('obstacles-label',m?'附加障碍物 JSON（装配本体自动加入）':'障碍物 JSON（盒体、圆柱或封闭网格）');
 if(!m)return;
 const p=m.scene.parameters;$('accessory-forward').value=p.accessory_forward_mm;$('accessory-lift').value=p.accessory_lift_mm;$('maintenance-margin').value=p.maintenance_margin_mm;$('existing-tube').checked=p.existing_tube;
 text('assembly-origin',m.source.dimensions==='illustrative_mm'?'按照片布局自建 · 尺寸为示意':m.source.dimensions);
 const panel=$('assembly-summary');panel.replaceChildren();
 const title=document.createElement('b');title.textContent=m.title;panel.append(title);
 const detail=document.createElement('span');detail.textContent=`${m.parts.length} 个显示部件 · ${m.obstacles.length} 个碰撞包络 · 单位 mm`;panel.append(detail);
 const note=document.createElement('small');const geometry=m.collision_geometry;note.textContent=geometry?`圆柱及合格网格按实体避障；${geometry.shaped_obstacles} 个部件使用精细几何。橙色为碰撞实体，管半径和安全间距在计算时加入。${geometry.fallbacks.length?'未闭合CAD保留完整包围盒。':''}`:'此保存模型采用原障碍包络；橙色显示其碰撞实体。';panel.append(note);
 if(m.source.url){const link=document.createElement('a');link.href=m.source.url;link.target='_blank';link.rel='noopener';link.textContent='厂家CAD来源 ↗';panel.append(link);}
}
function currentLayout(){return {id:activeAssembly.scene.id,parameters:{accessory_forward_mm:Number($('accessory-forward').value),accessory_lift_mm:Number($('accessory-lift').value),maintenance_margin_mm:Number($('maintenance-margin').value),existing_tube:$('existing-tube').checked}};}
async function applyAssembly(){
 if(!activeAssembly)return;const descriptor=currentLayout();const ticket=sceneTicket,owner=window.workbenchState.request('scene-layout');
 for(const id of ['accessory-forward','accessory-lift','maintenance-margin'])if(!$(id).value.trim())throw Error('布局数值不能为空');
 $('apply-layout').disabled=true;
 try{const response=await fetch('/api/scene',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(descriptor)});const data=await response.json();if(!window.workbenchState.accept(owner))return;if(!response.ok)throw Error(data.error||'场景生成失败');if(ticket!==sceneTicket||!activeAssembly||JSON.stringify(currentLayout())!==JSON.stringify(descriptor))return;
  const task={...input()};for(const k of ['start','end','start_direction','end_direction','scene'])task[k]=data.task[k];
  await loadTask(task,data.model,{preserveSettings:true});text('message','布局已更新，端点跟随选定接口；其余参数已保留。');
 }catch(e){if(window.workbenchState.accept(owner))throw e;}finally{if(ticket===sceneTicket)$('apply-layout').disabled=false;}
}
$('apply-layout').onclick=()=>applyAssembly().catch(e=>text('message',e.message));
for(const id of ['accessory-forward','accessory-lift','maintenance-margin','existing-tube'])$(id).addEventListener('input',()=>{layoutDirty=true;text('message','布局参数待应用；生成或对比前会自动更新装配模型。');});
function save(name,data,type){const a=document.createElement('a');const u=URL.createObjectURL(new Blob([data],{type}));a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),3000);}
function selectCandidate(i){
 selected=result.candidates[i];$('candidates').querySelectorAll('button').forEach((b,j)=>{b.classList.toggle('selected',i===j);b.classList.toggle('active',i===j);b.setAttribute('aria-pressed',String(i===j));});
 text('length',selected.developed_length_mm.toFixed(2));text('bends',selected.bend_count);headlineGap(selected.metrics,result.input);text('valid',result.valid_candidate_count);text('total',`/ ${result.candidate_count} 条`);text('error',selected.roundtrip_position_error_mm<.000001?'< 0.000001':selected.roundtrip_position_error_mm.toFixed(6));
 const tbody=$('rows');tbody.replaceChildren();for(const r of selected.rows){const tr=document.createElement('tr');for(const v of [r.step,r.kind==='TAIL'?'末端直线':'弯曲',r.Y_mm.toFixed(3),r.B_deg.toFixed(3),r.C_deg.toFixed(3),r.R_mm?r.R_mm.toFixed(3):'—',r.bend_dir||'—']){const td=document.createElement('td');td.textContent=v;tr.append(td);}tbody.append(tr);}
 window.renderCheckList($('checks'),selected.checks);window.networkWorkbench?.singleMetrics(selected);draw();window.dispatchEvent(new CustomEvent('workbench-candidates-change'));
}
async function runSingleJob(p,owner){
 await window.checkBackend();if(!window.workbenchState.accept(owner))return null;
 const j=await window.bendingData.request('/api/plan/jobs',p);
 if(!window.workbenchState.bindJob(owner,j.id)){window.workbenchCancelJob('single',j.id);return null;}
 $('net-cancel').disabled=false;$('net-cancel').textContent='取消计算';
 for(;;){
  const status=await window.bendingData.request('/api/plan/jobs/'+j.id+'/status');
  if(!window.workbenchState.accept(owner)){window.workbenchCancelJob('single',j.id);return null;}
  window.workbenchState.progress(owner,status);text('timing',(status.elapsed_ms/1000).toFixed(1)+' s');
  if(['completed','cancelled','failed','interrupted'].includes(status.state)){
   if(status.error)throw Error(status.error);
   if(!status.result_available){window.workbenchState.finish(owner,{state:status.state,empty:true});return null;}
   const r=await window.bendingData.request('/api/plan/jobs/'+j.id+'/result');if(!window.workbenchState.accept(owner))return null;
   if(status.persistence_error)r.storage_warning=status.persistence_error;
   return r;
  }
  await new Promise(resolve=>setTimeout(resolve,250));
 }
}
async function generate(){if(window.networkWorkbench?.active())return window.networkWorkbench.generate();
 if(busy)return;if(sceneLoading||sceneError){text('message',sceneLoading?'场景模型正在加载，请稍候。':'场景加载失败，请重新载入任务。');return;}let p;try{if(layoutDirty)await applyAssembly();p=input();}catch(e){text('message','输入格式错误：'+e.message);invalidate();return;}
 const owner=window.workbenchState.begin(p,'single');result=null;selected=null;stale=true;$('candidates').replaceChildren();$('checks').replaceChildren();for(const k of ['length','bends','valid','error','clearance-result','fitting-count'])text(k,'—');draw();busy=true;$('compare').disabled=true;$('generate').disabled=true;for(const id of ['csv','json','image'])$(id).disabled=true;setStatus('正在生成候选路径…');text('message','');
 try{const r=await runSingleJob(p,owner);if(!r||!window.workbenchState.accept(owner))return;showResult(r);
 }catch(e){if(!window.workbenchState.accept(owner))return;stale=true;window.workbenchState.fail(owner,e.message);setStatus('输入或计算失败','bad');text('message',e.message+'；请修改后重新生成。');}
 finally{if(window.workbenchState.accept(owner)){busy=false;$('generate').disabled=false;$('compare').disabled=false;$('net-cancel').disabled=true;window.dispatchEvent(new CustomEvent('network-workbench-change'));}}
}
function showResult(r){const keepId=selected?.id;result=r;selected=null;stale=false;window.workbenchState.finish(window.workbenchState.capture(),{verified:window.workbenchVerified(r.candidates?.[0]),sha:r.input_sha256,state:r.termination==='cancelled'?'cancelled':'completed',empty:!r.candidates?.length});if(!r.execution?.source){for(const id of ['csv','json','image'])$(id).disabled=true;setStatus(r.termination==='cancelled'?'已取消，未保存完整候选':'本次无完整候选');$('candidates').replaceChildren();draw();return;}
 for(const id of ['csv','image'])$(id).disabled=true;$('json').disabled=!window.workbenchState.canExport();
 const x=r.execution;const src=x.source;const parts=[`实际算法：${x.actual_algorithm}`,`${src.source} ${src.version}`,`有效候选 ${r.valid_candidate_count}/${r.candidate_count}`,`种子 ${x.options.seed}`];
 const run=(x.actual_algorithm==='astar'?x.attempts?.find(a=>a.generated_edges!=null):null)||x.attempts?.[0];if(run?.runs){const ok=run.runs.filter(v=>v.optimizer_success).length;parts.push(`优化收敛 ${ok}/${run.runs.length}；几何通过与收敛分别记录`);}
 if(run?.backend==='local.templates'){parts.push(`已检查 ${run.checked_candidates} 个模板候选`);if(run.termination==='budget_exhausted')parts.push('模板搜索预算已用尽，保留已通过检查的候选');}
 if(run?.generated_edges!=null){parts.push(`搜索方式：${run.backend==='local.bounded_dijkstra'?'Dijkstra':'A*'}`);parts.push(`展开 ${run.expanded_states} 个状态，检查 ${run.edge_checks} 条边，按已验证上界剪枝 ${run.bound_pruned_edges} 条边`);if(['budget_exhausted','work_budget_exhausted'].includes(run.termination))parts.push(run.termination==='work_budget_exhausted'?'搜索工作量已用尽':'搜索时间或迭代预算已用尽');}
 text('execution',parts.join(' · '));$('execution').hidden=false;
  text('timing',`${(r.elapsed_ms/1000).toFixed(2)} s · ${r.candidate_count} 个候选`);$('candidates').replaceChildren();
  const rej=Object.entries(r.rejections||{}).map(([k,v])=>`${k} ${v.count}条`);text('rejections','未入选候选的筛除（不表示当前候选失败）：'+(rej.join('；')||'无'));
  if(r.candidates.length){setStatus(window.workbenchState.canExport()?'几何检查通过':'待验证，检查记录不完整','');r.candidates.forEach((c,i)=>{const b=document.createElement('button');b.textContent=`${c.id} · ${c.bend_count}弯 · ${c.developed_length_mm.toFixed(1)} mm`;b.title=c.method+'；综合代价 '+c.score.toFixed(2);b.onclick=()=>selectCandidate(i);$('candidates').append(b);});selectCandidate(Math.max(0,r.candidates.findIndex(c=>c.id===keepId)));for(const id of ['csv','json','image'])$(id).disabled=!window.workbenchState.canExport();}
  else{setStatus('本次未找到可行候选','bad');text('message',Object.values(r.rejections).slice(0,3).map(v=>v.example).join('；'));for(const k of ['length','bends','error'])text(k,'—');text('valid','0');text('total',`/ ${r.candidate_count} 条`);$('rows').innerHTML='<tr><td colspan="7" class="empty">无可导出的路径</td></tr>';$('checks').replaceChildren();draw();}

}
$('generate').onclick=generate;$('algorithm').onchange=algorithmHelp;$('example').onchange=()=>loadTask(examples[+$('example').value],undefined,{preserveSettings:true}).catch(e=>text('message',e.message));
const singleDefaults=document.createElement('button');singleDefaults.id='single-defaults';singleDefaults.textContent='采用本场景推荐参数';$('example-help').after(singleDefaults);
singleDefaults.onclick=()=>{const p=examples[+$('example').value];if(!p)return;workbenchSettings.clear();workbenchSettings.recommend(p);window.networkWorkbench?.setSingleEvaluation(p.evaluation);invalidate();text('message','已主动恢复本场景的推荐算法、工艺与搜索参数；端点和障碍编辑保留。');};
$('save-input').onclick=async()=>{if(window.networkWorkbench?.active())return window.networkWorkbench.saveTask();try{if(layoutDirty)await applyAssembly();save('bending_task.json',JSON.stringify(input(),null,2),'application/json');}catch(e){text('message',e.message);}};
$('save-model').onclick=async()=>{try{if(layoutDirty)await applyAssembly();if(activeAssembly&&window.workbenchState.canExport())save(activeAssembly.scene.id+'_model.json',JSON.stringify(activeAssembly,null,2),'application/json');}catch(e){text('message',e.message);}};
$('import').onchange=async e=>{const field=e.target;let owner=window.workbenchState.request('task-import');const importSequence=owner.sequence;try{const f=field.files[0];if(!f)return;if(f.size>2000000)throw Error('任务文件过大');const source=await f.text();if(!window.workbenchState.accept(owner))return;const p=JSON.parse(source);const loading=loadTask(p);owner=window.workbenchState.capture();const done=await loading;if(done!==false&&window.workbenchState.accept(owner))text('message','任务已导入，点击生成开始计算。');}catch(error){if(window.workbenchState.accept(owner)){text('message','导入失败：'+error.message);}}finally{if(window.workbenchState.sequence['task-import']===importSequence)field.value='';}};
$('csv').onclick=()=>{if(window.networkWorkbench?.active())return window.networkWorkbench.csv();if(stale||!selected||!window.workbenchState.canExport())return;const cols=['step','kind','Y_mm','B_deg','C_deg','R_mm','bend_dir'];save(selected.id+'_YBC.csv','\ufeff'+[cols.join(','),...selected.rows.map(r=>cols.map(k=>typeof r[k]==='number'?Number.isInteger(r[k])?r[k]:r[k].toFixed(8):r[k]).join(','))].join('\r\n'),'text/csv;charset=utf-8');};
$('json').onclick=()=>{if(window.networkWorkbench?.active())return window.networkWorkbench.json();if(!stale&&result&&window.workbenchState.canExport())save('bending_result.json',JSON.stringify({...result,selected_candidate:selected?.id},null,2),'application/json');};
$('image').onclick=async()=>{if(window.networkWorkbench?.active())return window.networkWorkbench.image();if(stale||!selected||!window.workbenchState.canExport())return;const owner=window.workbenchState.capture(),id=selected.id;try{await window.workbenchExportImage({input:world(),candidate:selected,model:activeAssembly,label:'单管 '+selected.id,allowed:()=>window.workbenchState.canExport()&&selected?.id===id});}catch(e){if(window.workbenchState.accept(owner))text('message',e.message);}};
// Orthographic world-to-screen projection; all geometry comes from the solver.
function world(){let p;try{p=result?result.input:input();}catch{p={};}if(activeAssembly&&!p.obstacles)p={...p,obstacles:[...activeAssembly.obstacles,...(p.extra_obstacles||[])]};const vector=v=>Array.isArray(v)&&v.length===3&&v.every(Number.isFinite);return {...p,start:vector(p.start)?p.start:[0,0,0],end:vector(p.end)?p.end:[420,180,140],obstacles:Array.isArray(p.obstacles)?p.obstacles.filter(b=>b&&vector(b.min)&&vector(b.max)):[]};}
const canvas=$('scene'),ctx=canvas.getContext('2d');
function draw(){if(window.networkWorkbench?.active())return window.networkWorkbench.draw();
 if(window.sceneViewer){if(!window.comparisonWorkbench?.active())window.sceneViewer.update(world(),selected,activeAssembly);return;}
 const rect=canvas.getBoundingClientRect(),dpr=devicePixelRatio||1;if(!rect.width)return;canvas.width=rect.width*dpr;canvas.height=rect.height*dpr;ctx.setTransform(dpr,0,0,dpr,0,0);const w=rect.width,h=rect.height;ctx.fillStyle='#f7faff';ctx.fillRect(0,0,w,h);
 const p=world(),pts=selected&&!stale?selected.points:[p.start,p.end],all=[...pts];for(const b of p.obstacles||[])all.push(b.min,b.max);
 const lo=[0,1,2].map(k=>Math.min(...all.map(q=>q[k]))),hi=[0,1,2].map(k=>Math.max(...all.map(q=>q[k]))),center=lo.map((v,k)=>(v+hi[k])/2),span=Math.max(120,...hi.map((v,k)=>v-lo[k]));const scale=Math.min(w*.71,h*1.2)/span*zoom;
 function pr(q){const [x,y,z]=q.map((v,k)=>v-center[k]),xx=Math.cos(yaw)*x-Math.sin(yaw)*y,yy=Math.sin(yaw)*x+Math.cos(yaw)*y;return [w/2+xx*scale,h/2+35+(Math.sin(pitch)*yy-Math.cos(pitch)*z)*scale,Math.cos(pitch)*yy+Math.sin(pitch)*z];}
 function line(points,color,width=1,dash=[]){if(!points.length)return;ctx.beginPath();points.forEach((q,i)=>{const xy=pr(q);if(i)ctx.lineTo(xy[0],xy[1]);else ctx.moveTo(xy[0],xy[1]);});ctx.strokeStyle=color;ctx.lineWidth=width;ctx.lineCap='round';ctx.lineJoin='round';ctx.setLineDash(dash);ctx.stroke();ctx.setLineDash([]);}
 const grid=Math.pow(10,Math.floor(Math.log10(span/5))),z0=lo[2]-span*.08;for(let i=-6;i<=6;i++){line([[center[0]-span*.7,center[1]+i*grid,z0],[center[0]+span*.7,center[1]+i*grid,z0]],'#e3ebf3');line([[center[0]+i*grid,center[1]-span*.7,z0],[center[0]+i*grid,center[1]+span*.7,z0]],'#e3ebf3');}
 for(const b of p.obstacles||[]){const vs=[];for(let i=0;i<8;i++)vs.push([0,1,2].map(k=>i&(1<<k)?b.max[k]:b.min[k]));const faces=[[0,1,3,2],[4,5,7,6],[0,1,5,4],[2,3,7,6],[0,2,6,4],[1,3,7,5]].sort((a,b)=>a.reduce((s,i)=>s+pr(vs[i])[2],0)-b.reduce((s,i)=>s+pr(vs[i])[2],0));for(const face of faces){ctx.beginPath();face.forEach((i,j)=>{const xy=pr(vs[i]);j?ctx.lineTo(xy[0],xy[1]):ctx.moveTo(xy[0],xy[1]);});ctx.closePath();ctx.fillStyle='rgba(218,156,109,.10)';ctx.fill();ctx.strokeStyle='#c89b78';ctx.lineWidth=1;ctx.stroke();}const a=pr(b.max);ctx.fillStyle='#a57652';ctx.font='11px Microsoft YaHei';ctx.fillText(b.id||'障碍物',a[0]+6,a[1]-5);}
 if(selected&&!stale){line(selected.vertices,'#b6c8d7',1,[4,5]);const width=Math.max(4,Math.min(18,(p.diameter_mm||8)*scale));line(pts,'#155890',width+2);line(pts,'#418dc9',width);line(pts,'#86bdeb',Math.max(1,width*.25));}else line(pts,'#acbfd0',2,[5,6]);
 for(const [i,q] of [p.start,p.end].entries()){const a=pr(q);ctx.beginPath();ctx.arc(a[0],a[1],5,0,Math.PI*2);ctx.fillStyle=i?'#df8353':'#098778';ctx.fill();ctx.strokeStyle='white';ctx.lineWidth=2;ctx.stroke();ctx.font='600 12px Microsoft YaHei';ctx.fillStyle=i?'#ae663c':'#098778';ctx.fillText(i?'终点 E':'起点 S',a[0]+10,a[1]-11);}
 // Axis indicator in the lower-right corner.
 const origin=[w-63,h-49],len=25;for(const [a,col,name] of [[0,'#b96260','X'],[1,'#649573','Y'],[2,'#5a83b0','Z']]){const q=[...center];q[a]+=len/scale;const xy=pr(q),o=pr(center);ctx.beginPath();ctx.moveTo(...origin);ctx.lineTo(origin[0]+xy[0]-o[0],origin[1]+xy[1]-o[1]);ctx.strokeStyle=col;ctx.lineWidth=2;ctx.stroke();ctx.fillStyle=col;ctx.font='10px Segoe UI';ctx.fillText(name,origin[0]+xy[0]-o[0]+3,origin[1]+xy[1]-o[1]);}
}
window.refreshBendingView=draw;
canvas.onpointerdown=e=>{drag=[e.clientX,e.clientY];canvas.setPointerCapture(e.pointerId);};canvas.onpointermove=e=>{if(!drag)return;yaw+=(e.clientX-drag[0])*.008;pitch=Math.max(-1.55,Math.min(1.55,pitch+(e.clientY-drag[1])*.006));drag=[e.clientX,e.clientY];draw();};canvas.onpointerup=()=>drag=null;canvas.onpointercancel=()=>drag=null;
canvas.onwheel=e=>{e.preventDefault();zoom=Math.max(.3,Math.min(4,zoom*Math.exp(-e.deltaY*.001)));draw();};
for(const b of document.querySelectorAll('[data-view]'))b.onclick=()=>{document.querySelectorAll('[data-view]').forEach(x=>x.classList.toggle('active',x===b));const v=b.dataset.view;if(window.sceneViewer){window.sceneViewer.setView(v);return;}if(v==='top'){yaw=0;pitch=Math.PI/2;}else if(v==='front'){yaw=0;pitch=0;}else{yaw=-.63;pitch=.52;}zoom=1;draw();};$('reset-view').onclick=()=>{if(window.sceneViewer){window.sceneViewer.setView();return;}yaw=-.63;pitch=.52;zoom=1;draw();};new ResizeObserver(draw).observe(canvas.parentElement);
async function runCompare(all){if(window.networkWorkbench?.active())return window.networkWorkbench.compare();
 if(busy)return;if(sceneLoading||sceneError){text('message',sceneLoading?'场景模型正在加载，请稍候。':'场景加载失败，请重新载入任务。');return;}let p;try{if(layoutDirty)await applyAssembly();p=input();if(p.centerline)throw Error('请清除指定中心线后比较算法');}catch(e){text('message',e.message);return;}
 const items=algorithms.filter(a=>a.available&&a.id!=='auto'&&!a.network_only&&(all||a.id===$('algorithm').value));if(!items.length){text('message','当前算法不可用');return;}
 let owner=window.workbenchState.begin(p,'single');comparison=[];result=null;selected=null;stale=true;draw();$('compare-rows').replaceChildren();$('compare-export').disabled=true;busy=true;for(const id of ['generate','compare','compare-all'])$(id).disabled=true;
 try{for(const [i,a] of items.entries()){
  if(!window.workbenchState.accept(owner)||window.workbenchState.value.cancelRequested)break;if(i)owner=window.workbenchState.begin(p,'single');
  text('compare-progress',`正在运行 ${i+1}/${items.length}：${a.label} · 相同输入、预算与种子`);
  const task={...p,algorithm:a.id};let r=null,error='';try{r=await runSingleJob(task,owner);}catch(e){error=e.message;}
  if(!window.workbenchState.accept(owner))return;
  const c=r?.candidates?.[0];comparison.push({algorithm:a.id,label:a.label,input:task,result:r,error,job_id:window.workbenchState.value.jobId});
  const tr=document.createElement('tr');for(const value of [a.label,error||(!r?'已停止':c?'几何通过':r.termination||'无完整解'),r?(r.elapsed_ms/1000).toFixed(3):'—',c?c.developed_length_mm.toFixed(2):'—',c?c.bend_count:'—']){const td=document.createElement('td');td.textContent=value;tr.append(td);}
  const td=document.createElement('td');if(r){const button=document.createElement('button');button.textContent='查看';button.onclick=()=>{if(busy)return;$('algorithm').value=a.id;algorithmHelp();showResult(r);text('message','算法对照记录 · '+a.label);};td.append(button);}else td.textContent=error;tr.append(td);$('compare-rows').append(tr);$('compare-export').disabled=false;
  const stopped=window.workbenchState.value.cancelRequested||r?.termination==='cancelled';if(r){$('algorithm').value=a.id;showResult(r);}else if(error)window.workbenchState.fail(owner,error);if(stopped||!r&&!error)break;
 }if(window.workbenchState.accept(owner))text('compare-progress',`已保存 ${comparison.length} 项同输入、同预算和同种子记录；实际后端与构建见导出。失败及取消记录保留。`);
 }finally{if(window.workbenchState.accept(owner)){busy=false;for(const id of ['generate','compare','compare-all'])$(id).disabled=false;$('net-cancel').disabled=true;window.dispatchEvent(new CustomEvent('network-workbench-change'));}}
}
$('compare').onclick=()=>runCompare(false);$('compare-all').onclick=()=>runCompare(true);
$('compare-export').onclick=()=>window.networkWorkbench?.active()?window.networkWorkbench.exportComparison():save('bending_algorithm_comparison.json',JSON.stringify({schema_version:'bending-comparison/1.0',runs:comparison},null,2),'application/json');
const workbenchReady=new Promise(resolve=>document.readyState==='loading'?document.addEventListener('DOMContentLoaded',resolve,{once:true}):resolve());
const initialOwner=window.workbenchState.capture();
Promise.all([fetch('/api/algorithms').then(r=>r.json()),fetch('/api/examples').then(r=>r.json()),workbenchReady]).then(async([catalog,data])=>{
 algorithms=catalog;for(const a of catalog){const option=new Option(a.label+(a.available?'':'（依赖未就绪）'),a.id);option.dataset.networkOnly=a.network_only?'1':'';option.dataset.available=a.available?'1':'';option.hidden=!!a.network_only&&!window.networkWorkbench?.active();option.disabled=!a.available||option.hidden;$('algorithm').add(option);}
 examples=data;data.forEach((p,i)=>$('example').add(new Option(p.name,String(i))));
 if(!window.workbenchState.accept(initialOwner))return;const link=new URLSearchParams(location.search),scene=link.get('scene');
 if(link.has('fitting_case')){await window.mainFittingWorkbench.restore(link.get('fitting_case'));return;}
 if(scene&&link.get('mode')==='network'){await window.networkWorkbench.loadScene(scene);return;}
 const index=scene?examples.findIndex(p=>p.scene?.id===scene):17;if(index<0)throw Error('未找到指定的单管示例');
 $('example').value=String(index);await loadTask(examples[index]||examples[2]);
 setStatus('选择场景后开始生成');parameterSource();
}).catch(e=>text('message','加载示例失败：'+e.message));
window.bendingPage={taskName:()=>singleTaskName,get result(){return result;},set result(value){result=value;},get stale(){return stale;},showResult,loadTask,input,select:id=>{const i=result?.candidates?.findIndex(c=>c.id===id)??-1;if(i>=0)selectCandidate(i);},context:()=>({input:world(),result,selected,model:activeAssembly,source:{mode:'single',job_id:window.workbenchState.value.jobId,input_sha256:result?.input_sha256},valid:!stale&&window.workbenchState.canExport()}),cancel:async()=>{const s=window.workbenchState.value;if(s.mode!=='single'||!s.jobId)return;window.workbenchState.cancelRequested();$('net-cancel').disabled=true;await window.bendingData.request('/api/plan/jobs/'+s.jobId+'/cancel',{});}};
document.addEventListener('keydown',event=>{
 if(event.altKey||event.ctrlKey||event.metaKey)return;
 const tag=document.activeElement?.tagName;
 if(['INPUT','TEXTAREA','SELECT'].includes(tag)||document.activeElement?.isContentEditable)return;
 if(event.key!=='ArrowLeft'&&event.key!=='ArrowRight')return;
 if(window.networkWorkbench?.active()){if(window.networkWorkbench.moveCandidate?.(event.key==='ArrowRight'?1:-1))event.preventDefault();return;}
 if(!result?.candidates?.length||stale)return;
 const index=result.candidates.indexOf(selected);if(index<0)return;
 const next=Math.max(0,Math.min(result.candidates.length-1,index+(event.key==='ArrowRight'?1:-1)));
 if(next!==index){event.preventDefault();selectCandidate(next);}
});
