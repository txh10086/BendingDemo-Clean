import {createSceneViewer} from '/scene-viewer-core.js';
const $=id=>document.getElementById(id);
const controls=Object.fromEntries(['show-port-names','show-envelopes','show-broadphase','viewer-status'].map(id=>[id,$(id)]));
const viewer=createSceneViewer($('catalog-viewer'),{controls,portMarkerRadius:1,portAxes:true,portLabels:true,portLabelOffset:10,minFitDistance:60});
let active=null,ticket=0;
async function show(){
 const n=++ticket,kind=$('catalog-kind').value,version=$('catalog-version').value,direct=kind==='mounted_tee';
 $('catalog-diameter').disabled=direct;$('catalog-thread').disabled=kind==='tee'||direct;
 if(direct){$('catalog-diameter').value='8';$('catalog-thread').value='Rc1/4';}
 const d=$('catalog-diameter').value,code={'Rc1/4':'4','Rc3/8':'6','Rc1/2':'8'}[$('catalog-thread').value];
 const sku=direct?'CBTM8M-4R-S316':`SS-${d}M0-${kind==='tee'?'3':`${kind==='union'?'1':'2'}-${code}RT`}`;
 $('status').textContent='正在载入模型…';
 try{if(direct&&version!=='instrumentation-316-rt/3.0')throw Error('直装三通属于组合STEP目录3.0；请选择该目录。');const r=await fetch('/api/fittings/'+sku+'?catalogue='+encodeURIComponent(version));const data=await r.json();if(!r.ok)throw Error(data.error);if(n!==ticket)return;active=data;
  const f=data.fitting,row=data.metadata,ports=f.ports.map(p=>({...p,label:(p.interface_kind==='male_thread'?'R外螺纹':'卡套孔')+' '+p.id.split('/').at(-1)}));
  const lo=f.obstacles[0].min,hi=f.obstacles[0].max;
  viewer.update({start:lo,end:hi,obstacles:f.obstacles,diameter_mm:row.diameter_mm,clearance_mm:0,network_ports:ports},{id:sku,tubes:[]},
   {parts:f.parts,ports,obstacles:f.obstacles,geometry_sha256:row.mesh_sha256,title:sku});
  viewer.fit([lo,hi]);await viewer.whenReady();
  $('part-number').textContent=sku;$('manufacturer-source').href=row.source_url;
  const step=$('download-step');step.hidden=!row.step_file;step.href='/api/fittings/'+sku+'/source.stp?catalogue='+encodeURIComponent(version);step.download=sku+'.stp';
  $('source-help').textContent=row.step_file?'厂家STEP闭合实体，原生毫米尺度，保留卡套孔、内通道和六角棱边。螺母为手紧参考位置。':'历史VRML预览网格，按型号目录尺寸恢复毫米尺度；旧方案继续使用这一版本。';
  const dim=row.catalogue_dimensions_mm;
  const rows=[['几何来源',row.source_format],['材质','316不锈钢'],['目录尺寸 A',dim.A+' mm'],['卡套插入深度 D',dim.D+' mm'],['通道 E（最小）',dim.E_min+' mm'],['螺母对边 G',dim.nut_G+' mm'],['显示三角形',row.mesh_triangles],['尺寸来源',row.manufacturer==='Hy-Lok'?'厂家当前产品页与STEP':'MS-01-140 第'+row.dimension_source.page+'页']];
  if(direct)rows.push(['支管中心至螺纹端',dim.L1+' mm'],['装配实体','本体、2个螺母、4个卡套']);
  if(row.thread)rows.splice(1,0,['设备 / 接头',row.thread.equipment_thread+' / '+row.thread.male_thread],['默认旋入参考',row.thread.gauge_length_mm+' mm']);
  $('dimensions').replaceChildren(...rows.flatMap(([k,v])=>{const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=k;dd.textContent=v;return [dt,dd];}));
  $('status').textContent='闭合实体网格 · 目录与模型已匹配';
 }catch(error){$('status').textContent=error.message;}
}
for(const id of ['catalog-version','catalog-diameter','catalog-kind','catalog-thread'])$(id).addEventListener('change',show);
$('view-iso').onclick=()=>viewer.setView('iso');$('view-front').onclick=()=>viewer.setView('front');
$('download-model').onclick=()=>{if(!active)return;const blob=new Blob([JSON.stringify(active.model,null,2)],{type:'application/json'}),a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=active.metadata.part_number+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);};
show();
