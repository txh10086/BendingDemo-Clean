import {createSceneViewer} from '/scene-viewer-core.js';
window.createWorkbenchViewer=createSceneViewer;
const controls=Object.fromEntries(['viewer-status','ghost-equipment','show-envelopes','show-broadphase','show-part-names','show-port-names','focus-scene','focus-route','focus-port','focus-port-button','cloud-opacity','cloud-opacity-value','cloud-opacity-control'].map(id=>[id,document.getElementById(id)]));
window.sceneViewer=createSceneViewer(document.querySelector('.canvas-wrap'),{oldCanvas:document.getElementById('scene'),canvasId:'assembly-canvas',controls,preserveCamera:true,
onSelect:hit=>window.dispatchEvent(new CustomEvent('network-tube-select',{detail:hit.part_id})),
onFittingDragStart:detail=>window.dispatchEvent(new CustomEvent('network-fitting-drag-start',{detail})),
onFittingDragMove:detail=>window.dispatchEvent(new CustomEvent('network-fitting-drag-move',{detail})),
onFittingDragEnd:detail=>window.dispatchEvent(new CustomEvent('network-fitting-drag-end',{detail}))});
controls['viewer-status'].textContent='拖动旋转 · 滚轮缩放 · 右键平移 · 悬停查看部件';
window.refreshBendingView?.();

let epoch=window.workbenchState.value.epoch;
window.addEventListener('workbench-state-change',()=>{if(epoch!==window.workbenchState.value.epoch){epoch=window.workbenchState.value.epoch;window.sceneViewer.resetFraming();}});
export function viewerData(input,candidate,model){
 if(!candidate?.tubes)return {input,candidate,model};
 const ports=input.ports||model?.ports||[],assembly=model||candidate.model;
 return {input:{...input,extra_obstacles:[],start:ports[0]?.position||[0,0,0],end:ports.at(-1)?.position||[1,0,0],network_ports:ports,obstacles:assembly?.obstacles||input.obstacles||[]},candidate:{id:candidate.id,tubes:candidate.tubes,selectedTube:candidate.tubes[0]?.id},model:assembly};
}
window.workbenchExportImage=async function({input,candidate,model,label,allowed=()=>window.workbenchState.canExport()}){
 const owner=window.workbenchState.capture();if(!allowed())throw Error('当前方案不可导出');
 const host=document.createElement('div');host.style.cssText='position:fixed;left:-10000px;top:0;width:1400px;height:900px;';document.body.append(host);
 let viewer;
 try{
  viewer=createSceneViewer(host,{preserveCamera:true,background:'#e8eff5'});const data=viewerData(input,candidate,model);viewer.update(data.input,data.candidate,data.model);viewer.setCamera(window.sceneViewer.getCamera());await viewer.whenReady();
  if(!window.workbenchState.accept(owner)||!allowed())return;
  const output=document.createElement('canvas');output.width=1400;output.height=960;const ctx=output.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,1400,960);ctx.drawImage(viewer.canvas,0,60,1400,900);ctx.fillStyle='#004386';ctx.font='22px "Microsoft YaHei",sans-serif';ctx.fillText('六盘山实验室 · 弯管轨迹规划 · '+label,24,37);ctx.font='16px "Microsoft YaHei",sans-serif';ctx.fillStyle='#607086';ctx.fillText('仅供几何检查 · 尚未达到机床加工就绪',940,37);
  const blob=await new Promise(resolve=>output.toBlob(resolve,'image/png'));if(!window.workbenchState.accept(owner)||!allowed())return;
  const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='管路方案_'+candidate.id+'.png';a.click();setTimeout(()=>URL.revokeObjectURL(url),3000);
 }finally{viewer?.dispose();host.remove();}
};
