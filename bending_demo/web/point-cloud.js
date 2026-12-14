/* Import controls only. PLY decoding, pose conversion and collision stay in Python. */
(() => {
 const $=id=>document.getElementById(id),button=document.createElement('button');
 button.className='file-button';button.id='point-cloud-open';button.textContent='导入点云 PLY';
 document.querySelector('.head-actions').prepend(button);
 const pane=document.createElement('section');pane.id='point-cloud-controls';pane.hidden=true;
 pane.innerHTML=`<h2><span>扫描</span> 点云场景与气口</h2>
 <p class="help">保留扫描坐标系。三维视图右上角可设置“场景朝上”，与下方气口的局部朝外轴分开设置。</p>
 <label for="pc-file">现场点云 PLY</label><input id="pc-file" type="file" accept=".ply" aria-label="选择点云PLY文件">
 <div class="pair"><div><label for="pc-units">点云坐标单位</label><select id="pc-units"><option value="m">米 m</option><option value="mm">毫米 mm</option></select></div>
 <div><label for="pc-padding">点云附加余量 mm</label><input id="pc-padding" type="number" min="0" max="20" step=".5" value="1"></div></div>
 <label for="pc-mode">规划碰撞表示</label><select id="pc-mode"><option value="surface_voxels">观测表面体素 · 保留设备凹处</option><option value="convex_hull">保守封闭包络 · 凸包</option></select>
 <label for="pc-voxel">占用体素边长 mm</label><input id="pc-voxel" type="number" min=".5" max="30" step=".5" value="4">
 <p id="pc-mode-note" class="help">每个有观测点的完整体素参与避障；未观测空间仍未知。附加余量另计，不代表相机精度。</p>
 <button id="pc-upload" class="layout-button">导入并查看点云</button><p id="pc-status" class="help" role="status"></p>
 <details id="pc-info" hidden><summary>点云尺寸与来源</summary><p id="pc-info-text"></p></details>
 <label for="pc-reference">位姿对应的位置</label><select id="pc-reference"><option value="device_thread_mouth">设备螺纹孔口 · 规划安装接头</option><option value="installed_fitting_center">已装接头中心 · 沿局部 +Z 直接出管</option></select>
 <div id="pc-socket-fields" hidden><span id="pc-fine-fields"><label for="pc-fine">接头附近体素边长</label><select id="pc-fine"><option value="">使用整体体素</option><option value="1">1 mm</option><option value="0.5">0.5 mm</option></select></span><label for="pc-csv">接头识别 CSV</label><input id="pc-csv" type="file" accept=".csv,text/csv"><label for="pc-reach">本口轴向接触长度 mm</label><input id="pc-reach" type="number" min="0" max="1000" step="0.1" value="20"><p class="help">从识别中心沿 +Z 计量。仅本管的这段轴线允许与该接头局部点云重合；请按实物核对长度。已装管和周围设备继续参与避障。</p></div>
 <label for="pc-poses">气口位姿（PoseList / JSON 或接头识别 CSV）</label><textarea id="pc-poses" rows="8" spellcheck="false" placeholder="PoseList:\nSize:2\n[[x,y,z,w,x,y,z], [x,y,z,w,x,y,z]]"></textarea>
 <div class="pair"><div><label for="pc-pose-units">气口位置单位</label><select id="pc-pose-units"><option value="m">米 m</option><option value="mm">毫米 mm</option></select></div>
 <div><label for="pc-quaternion">四元数顺序</label><select id="pc-quaternion"><option value="wxyz">w, x, y, z</option><option value="xyzw">x, y, z, w</option></select></div>
 <div><label for="pc-outward">气口局部朝外轴</label><select id="pc-outward">${['+Z','-Z','+X','-X','+Y','-Y'].map(x=>'<option>'+x+'</option>').join('')}</select></div>
 <div><label for="pc-thread">设备气口螺纹</label><select id="pc-thread"><option>Rc1/4</option><option>Rc3/8</option><option>Rc1/2</option></select></div>
 <div><label for="pc-group">气路组</label><input id="pc-group" value="G1" maxlength="40"></div></div>
<label for="pc-groups">逐口气路组（可选）</label><textarea id="pc-groups" rows="2" spellcheck="false" placeholder="例如：G1,G1,A,A,B,B；顺序与位姿相同"></textarea><p class="help">留空时使用上方气路组。每组2—8口；超过8口时请明确逐口分组，不自动判断气路连接。</p>\n <p id="pc-thread-help" class="help">位置按所选单位解释，程序不会把毫米猜成米。载入后气口表一律是毫米。孔口按设备螺纹孔口中心，外侧安装厂家接头。管径和弯曲半径沿用下方工艺参数。</p>
 <label for="pc-contact">气口点云中已有的零件</label><select id="pc-contact"><option value="existing_fitting">已安装接头 · 允许对应模型局部重合</option><option value="thread_only">仅螺纹孔口 · 按原安装接触检查</option></select>
 <p id="pc-contact-help" class="help">已有接头的重合区按同规格直通接头及体素尺寸限定；只供本口接头与其轴向插管段使用，其他管路继续避障。此设置表示人工确认的对应关系。</p>
 <button id="pc-apply" class="primary" disabled>载入气口与厂家接头 →</button>
 <button id="pc-update" class="layout-button">将碰撞表示与重合设置应用到当前场景</button>
 <details><summary>已有接头的安装重合区</summary><p id="pc-contact-info" class="help">按厂家同规格直通接头范围、间隙和体素覆盖范围计算，不随候选管路扩大。</p></details>
 <p id="pc-pose-status" class="help" role="status"></p><p id="pc-mount-status" class="help" role="status"></p>`;
 const dialog=document.createElement('dialog');dialog.id='pc-dialog';dialog.className='wb-cloud-dialog';
 dialog.innerHTML='<div class="wb-cloud-title"><div><h2>导入点云与气口</h2><p>暂存预览；点击载入后才替换当前任务。</p></div><button id="pc-close">取消并返回</button></div><div class="wb-cloud-grid"><div id="pc-form-host"></div><div class="wb-cloud-preview"><div id="pc-preview-viewer"></div><p id="pc-preview-caption">选择 PLY 后建立预览。当前任务保持原状。</p></div></div>';
 document.body.append(dialog);$('pc-form-host').append(pane);pane.hidden=false;
 let dialogGeneration=0,previewViewer=null,abortUpload=null,savedDraft=null;
 const fields=()=>[...pane.querySelectorAll('input:not([type=file]),select,textarea')];
 const ticket=channel=>({generation:dialogGeneration,owner:window.workbenchState.request(channel)});
 const owns=t=>t.generation===dialogGeneration&&dialog.open&&window.workbenchState.accept(t.owner);
 function closeDialog(committed=false){dialogGeneration++;abortUpload?.abort();abortUpload=null;previewViewer?.dispose();previewViewer=null;uploading=false;applying=false;readingCsv=false;$('pc-csv').value='';if(!committed&&savedDraft){cloud=savedDraft.cloud;dirty=savedDraft.dirty;for(const [id,value] of savedDraft.values)$(id).value=value;}if(!committed)$('pc-file').value='';dialog.close();controls();}
 function openDialog(){if(window.networkWorkbench.editContext().editing){$('message').textContent='请先保留或放弃接头草稿，再导入点云。';return true;}window.comparisonWorkbench?.close();savedDraft={cloud,dirty,values:fields().map(e=>[e.id,e.value])};dialogGeneration++;dialog.showModal();controls();return true;}
 $('pc-close').onclick=()=>closeDialog();dialog.addEventListener('cancel',event=>{event.preventDefault();closeDialog();});
 window.pointCloudWorkbench={open:openDialog,close:closeDialog};
 $('pc-upload').textContent='建立点云预览';$('pc-apply').textContent='载入当前任务';$('pc-update').textContent='重建并载入当前点云任务';

 let cloud=null,uploading=false,applying=false,readingCsv=false,dirty=false;
 const status=text=>$('pc-status').textContent=text;
 const fail=error=>{status(error.message);$('message').textContent=error.message;};
 const call=async(url,body)=>{const response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const data=await response.json();if(!response.ok)throw Error(data.error||'请求失败');return data;};
 const installed=()=>$('pc-reference').value==='installed_fitting_center';
 const controls=()=>{
  const context=window.networkWorkbench.editContext(),busy=!!(uploading||applying||readingCsv||context.editing||context.running);
  for(const id of ['pc-upload','pc-update','pc-contact','pc-file','pc-units','pc-padding','pc-mode','pc-voxel','pc-poses','pc-group','pc-groups','pc-pose-units','pc-quaternion','pc-outward','pc-thread','pc-reference','pc-csv','pc-reach','pc-fine'])$(id).disabled=busy;
  const outlet=installed();
  $('pc-socket-fields').hidden=!outlet;
  $('pc-fine-fields').hidden=$('pc-mode').value!=='surface_voxels';
  $('pc-thread-help').hidden=outlet;$('pc-contact-help').hidden=outlet;
  for(const id of ['pc-thread','pc-contact'])$(id).disabled=busy||outlet;
  $('pc-outward').disabled=busy||outlet;
  if(outlet){
   $('pc-outward').value='+Z';
   const header=$('pc-poses').value.trimStart().split('\n',1)[0];
   if(header.includes('X_mm')&&header.includes('qw')){
    $('pc-pose-units').value='mm';$('pc-quaternion').value='wxyz';
    $('pc-pose-units').disabled=true;$('pc-quaternion').disabled=true;
   }
  }
  $('pc-apply').disabled=busy||!cloud||dirty;
 };
 $('pc-reference').onchange=controls;
 $('pc-poses').addEventListener('input',controls);
 $('pc-csv').onchange=async()=>{
  const file=$('pc-csv').files[0],generation=dialogGeneration;if(!file)return;
  readingCsv=true;$('pc-poses').value='';controls();
  try{
   if(file.size>100000)throw Error('位姿文件过大');
   const value=await file.text();
   if(generation!==dialogGeneration||!dialog.open||!installed()||$('pc-csv').files[0]!==file)return;
   $('pc-poses').value=value;
  }catch(error){if(generation===dialogGeneration)fail(error);}
  finally{if(generation===dialogGeneration){readingCsv=false;controls();}}
 };
 function refinementFor(ports,existing){
  const fine=Number($('pc-fine').value);
  if(!installed()||$('pc-mode').value!=='surface_voxels'||!fine)return null;
  const regions=ports.filter(p=>p.scan_contact_mode==='installed_outlet').map(p=>({center_mm:p.position||p.seat,axis:p.axis}));
  const same=(a,b)=>a.length===b.length&&a.every((v,i)=>Math.abs(v-b[i])<1.e-8);
  if(existing&&regions.every(r=>existing.regions.some(s=>same(r.center_mm,s.center_mm)&&same(r.axis,s.axis))))return {...existing,voxel_mm:fine};
  return {voxel_mm:fine,regions};
 }
 const rebuild=(ref,refinement)=>call('/api/point-cloud/rebuild',{point_cloud:ref,mode:$('pc-mode').value,voxel_mm:Number($('pc-voxel').value),padding_mm:Number($('pc-padding').value),outlet_refinement:refinement});
 function describe(ref){const m=ref.metadata;const span=m.bounds_mm[0].map((x,i)=>(m.bounds_mm[1][i]-x).toFixed(1));
  $('pc-info').hidden=false;$('pc-info-text').textContent=`${m.filename}；${m.finite_points.toLocaleString()}个有效点；显示${m.display_points.toLocaleString()}点；占用${m.occupied_voxels.toLocaleString()}体素。XYZ尺寸：${span.join(' × ')} mm。移除非有限点：${m.removed_nonfinite_points}。源文件SHA-256：${m.source_sha256}`;
  if(m.outlet_refinement)$('pc-info-text').textContent+=' 接头附近 '+m.outlet_refinement.voxel_mm+' mm（'+m.outlet_cells+' 个），外围 '+m.voxel_mm+' mm（'+m.surrounding_cells+' 个）。';
  status(`${dialog.open?'暂存预览':'当前点云'} ${m.filename} · ${m.mode==='convex_hull'?'保守凸包':'观测表面体素'} · ${m.input_units} → mm`);
 }
 function modeNote(){ $('pc-mode-note').textContent=$('pc-mode').value==='convex_hull'?'凸包包住全部观测点，也封闭未测到的内部凹陷；不会凭空重建背面。附加余量另计，不代表相机精度。':'每个有观测点的完整体素参与避障；无点区域仍是未知，不能据此判定真实空间无障碍。仅供离线探索。'; }
 for(const id of ['pc-file','pc-units','pc-padding','pc-mode','pc-voxel'])$(id).addEventListener('change',()=>{dirty=true;controls();modeNote();if(cloud)status('输入或建模参数已修改，请重新导入后再载入气口。');});
 button.onclick=openDialog;
 $('pc-upload').onclick=async()=>{
  const file=$('pc-file').files[0];if(!file){fail(Error('请先选择现场PLY文件'));return;}
  if(window.networkWorkbench.editContext().running){fail(Error('请等待当前规划结束后导入点云'));return;}
  const owner=ticket('cloud-upload');abortUpload=new AbortController();uploading=true;controls();status('正在读取并建立点云碰撞表示…');
  try{
   const query=new URLSearchParams({filename:file.name,units:$('pc-units').value,voxel_mm:$('pc-voxel').value,padding_mm:$('pc-padding').value,mode:$('pc-mode').value});
   const response=await fetch('/api/point-cloud/import?'+query,{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file,signal:abortUpload.signal});
   const ref=await response.json();if(!owns(owner))return;if(!response.ok)throw Error(ref.error||'点云导入失败');cloud=ref;dirty=false;describe(ref);
   const collision=await fetch('/api/point-cloud/assets/'+cloud.asset_id+'/collision.json').then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.error);return d;});
   if(!owns(owner))return;const m=cloud.metadata,lo=m.bounds_mm[0],hi=m.bounds_mm[1];
   const part={id:'point-cloud',label:m.filename,shape:'point_cloud',category:'point_cloud',url:'/api/point-cloud/assets/'+cloud.asset_id+'/display.json',center:lo.map((x,k)=>(x+hi[k])/2),bounds:m.bounds_mm,point_count:m.display_points,source_sha256:m.source_sha256};
   previewViewer?.dispose();previewViewer=window.createWorkbenchViewer($('pc-preview-viewer'),{preserveCamera:true});previewViewer.update({point_cloud:cloud,obstacles:[collision],start:lo,end:hi,network_ports:[],diameter_mm:Number($('diameter').value),clearance_mm:Number($('clearance').value)},
    {id:'cloud-import',tubes:[]},{parts:[part],ports:[],geometry_sha256:cloud.asset_id,preferred_view:'iso'});
   await previewViewer.whenReady();if(!owns(owner))return;$('pc-preview-caption').textContent='暂存预览 · '+m.filename+' · '+m.display_points.toLocaleString()+' 个显示点';$('pc-pose-status').textContent='请核对气口位姿，再点击载入当前任务。预览尚未替换规划任务。';
  }catch(e){if(owns(owner)&&e.name!=='AbortError')fail(e);}finally{if(owns(owner)){uploading=false;controls();}}
 };
 $('pc-apply').onclick=async()=>{
  if(!cloud||dirty)return;if(window.networkWorkbench.editContext().running){fail(Error('请等待当前规划结束'));return;}
  const owner=ticket('cloud-commit');applying=true;controls();
  try{
   const diameter=Number($('diameter').value),outlet=installed();
   if(outlet&&(!$('pc-reach').value.trim()||!$('pc-reach').checkValidity()))throw Error('请输入有效的本口轴向接触长度');
   const answer=await call('/api/point-cloud/poses',{poses:$('pc-poses').value,units:$('pc-pose-units').value,order:$('pc-quaternion').value,outward:$('pc-outward').value,group:$('pc-group').value,diameter_mm:diameter,position_reference:$('pc-reference').value,...(outlet?{socket_contact_mm:Number($('pc-reach').value),min_straight_mm:Number($('straight').value)}:{})});
   if(!owns(owner))return;
   const ports=window.assignCloudPortGroups(answer.ports,$('pc-groups').value).map(p=>outlet?p:{...p,port_thread:$('pc-thread').value,port_thread_basis:'user_selected',scan_contact_mode:$('pc-contact').value});
   const refinement=refinementFor(ports,cloud.metadata.outlet_refinement);
   const ref=refinement||cloud.metadata.outlet_refinement?await rebuild(cloud,refinement):cloud;
   if(!owns(owner))return;
   const inNetwork=window.networkWorkbench.active();
   const task={schema_version:'tube-network/1.0',name:'点云 · '+ref.metadata.filename,point_cloud:ref,ports,
    diameter_mm:diameter,wall_mm:Number($('wall').value),radius_mm:Number($('radius').value),min_straight_mm:Number($('straight').value),clearance_mm:Number($('clearance').value),
    fitting_catalog:inNetwork?($('net-fitting-catalog').value||'instrumentation-316-rt/3.0'):'instrumentation-316-rt/3.0',algorithm:inNetwork?($('algorithm').value||'network_baseline'):'network_baseline',routing_style:$('routing-style').value,
    local_spatial_bends:$('routing-style').value==='equipment_axes_90deg'&&$('local-spatial').checked,
    network_options:{time_limit_s:120,max_layouts:128,allow_kinds:['tee','union','elbow']}};
   if($('pipe-gap').value!=='')task.pipe_clearance_mm=Number($('pipe-gap').value);
   window.bendDieControls.apply(task);
   if(!owns(owner))return;const loaded=await window.networkWorkbench.load(task,{staged:true,accept:()=>owns(owner)});if(!loaded||owner.generation!==dialogGeneration)return;cloud=ref;describe(ref);closeDialog(true);
   $('pc-pose-status').textContent=`已载入${ports.length}个设备气口；位置换算为mm，${$('pc-quaternion').value}四元数、${$('pc-outward').value}朝外。箭头表示气口朝外方向。`;
   const pending=ports.filter(p=>p.pose_source?.registration?.quality_passed?.toLowerCase()==='false').length;
   $('message').textContent=outlet?'已载入 '+ports.length+' 个已装接头中心，沿局部 +Z 出管。'+(pending?'识别质量待确认 '+pending+' 项。':''):'点云与气口已载入；可切换碰撞实体查看包络，再生成管路。';
  }catch(e){if(owns(owner))fail(e);}finally{if(owner.generation===dialogGeneration&&dialog.open){applying=false;controls();}}
 };
 $('pc-update').onclick=async()=>{
  if(window.networkWorkbench.editContext().running){fail(Error('请等待当前规划结束'));return;}
  const owner=ticket('cloud-commit');applying=true;controls();
  try{
   const task=window.networkWorkbench.readTask();if(!task.point_cloud)throw Error('请先载入一个点云场景');
   const ref=await rebuild(task.point_cloud,refinementFor(task.ports,task.point_cloud.metadata.outlet_refinement));
   if(!owns(owner))return;task.point_cloud=ref;delete task.obstacles;
   const reachChanged=installed()&&savedDraft?.values.find(([id])=>id==='pc-reach')?.[1]!==$('pc-reach').value;
   if(reachChanged&&(!$('pc-reach').value.trim()||!$('pc-reach').checkValidity()))throw Error('请输入有效的本口轴向接触长度');
   task.ports=task.ports.map(p=>{
    if(p.owner!=='point-cloud')return p;
    if(p.scan_contact_mode==='installed_outlet')return reachChanged?{...p,socket_contact_mm:Number($('pc-reach').value)}:p;
    return {...p,scan_contact_mode:$('pc-contact').value};
   });
   const loaded=await window.networkWorkbench.load(task,{staged:true,accept:()=>owns(owner)});if(!loaded||owner.generation!==dialogGeneration)return;cloud=ref;dirty=false;describe(ref);closeDialog(true);
   $('pc-pose-status').textContent='已更新当前场景；原始点云和气口位姿保留，可重新生成管路。';
  }catch(e){if(owns(owner))fail(e);}finally{if(owner.generation===dialogGeneration&&dialog.open){applying=false;controls();}}
 };
 function restorePoseControls(task){
  if(!task?.point_cloud)return;
  const fine=task.point_cloud.metadata?.outlet_refinement?.voxel_mm;
  if(fine&&!Array.from($('pc-fine').options).some(o=>o.value===String(fine)))$('pc-fine').add(new Option(fine+' mm',String(fine)));
  $('pc-fine').value=fine?String(fine):'';
  $('pc-groups').value=task.ports.map(p=>p.group).join(',');
  const src=task.ports.map(p=>p.pose_source);
  const allInstalled=task.ports.every(p=>p.scan_contact_mode==='installed_outlet');
  $('pc-reference').value=allInstalled?'installed_fitting_center':'device_thread_mouth';
  if(allInstalled)$('pc-reach').value=task.ports[0].socket_contact_mm??20;
  if(src.length&&src.every(Boolean)&&src.every(p=>p.position_units===src[0].position_units&&p.quaternion_order===src[0].quaternion_order&&p.outward_axis===src[0].outward_axis)){
   if(allInstalled&&src.every(s=>s.registration)){
    const columns=[...new Set(src.flatMap(s=>Object.keys(s.registration)))].filter(k=>!['X_mm','Y_mm','Z_mm','qw','qx','qy','qz'].includes(k));
    const escape=v=>'"'+String(v??'').replaceAll('"','""')+'"';
    $('pc-poses').value=[[...columns,'X_mm','Y_mm','Z_mm','qw','qx','qy','qz'],...src.map(s=>[...columns.map(k=>s.registration[k]),...s.values])].map(row=>row.map(escape).join(',')).join('\n');
   }else $('pc-poses').value=JSON.stringify(src.map(p=>p.values),null,2);
   $('pc-pose-units').value=src[0].position_units;$('pc-quaternion').value=src[0].quaternion_order;$('pc-outward').value=src[0].outward_axis;controls();
  }
 }
 window.addEventListener('network-task-loaded',event=>restorePoseControls(event.detail));
 window.addEventListener('pointcloud-preview',event=>{
  const d=event.detail;
  $('pc-mount-status').textContent=!d?.checked?'':d.ports.map(p=>{
   const c=p.scan_contact,prefix=p.device_port+' · '+p.part_number+'：'+(p.valid?'安装预检通过':'安装预检未通过');
   if(c?.reason==='requires_surface_voxels')return prefix+'，请选观测表面体素后应用到当前场景；凸包填平的空间不作为安装豁免';
   if(c)return prefix+'，已有接头区域 '+c.associated_voxels+' 个体素；区域外间隙 '+(c.outside_gap_mm==null?'>'+p.required_gap_mm.toFixed(2):c.outside_gap_mm.toFixed(2))+' mm / 要求 '+p.required_gap_mm.toFixed(2)+' mm';
   return prefix+'，非螺纹本体间隙 '+p.non_mating_body_gap_mm.toFixed(2)+' mm / 要求 '+p.required_gap_mm.toFixed(2)+' mm';
  }).concat((d.outlets||[]).map(p=>p.label+' · '+p.straight_mm+' mm 出管直段'+(p.valid?'通过点云预检':'与观测体素相交'))).join('；');$('pc-mount-status').style.color=d?.valid?'#226c53':'#a23c32';
  $('pc-contact-info').textContent=(d?.ports||[]).filter(p=>p.scan_contact?.region).map(p=>{
   const r=p.scan_contact.region;return p.device_port+'：半径 '+r.radius_mm.toFixed(1)+' mm，沿孔口朝外轴 '+r.axial_min_mm.toFixed(1)+' 至 '+r.axial_max_mm.toFixed(1)+' mm；参考 '+r.reference_part_number;
  }).concat((d?.outlets||[]).map(p=>p.label+' · 本口轴向接触长度 '+p.socket_contact_mm+' mm')).join('；')||'当前未启用已有接头的局部点云关联。原始点云保持完整。';
 });
 window.addEventListener('network-workbench-change',()=>{
  if(dialog.open||applying||uploading||!window.networkWorkbench.active())return;
  try{const task=window.networkWorkbench.readTask();if(!task.point_cloud)return;controls();
   $('pc-contact').value=task.ports.some(p=>p.scan_contact_mode==='existing_fitting')?'existing_fitting':'thread_only';
   if(cloud?.asset_id!==task.point_cloud.asset_id){cloud=task.point_cloud;dirty=false;const m=cloud.metadata;
    $('pc-units').value=m.input_units;$('pc-voxel').value=m.voxel_mm;$('pc-padding').value=m.padding_mm;$('pc-mode').value=m.mode;modeNote();describe(cloud);controls();
    restorePoseControls(task);
   }
  }catch{}
 });
})();
