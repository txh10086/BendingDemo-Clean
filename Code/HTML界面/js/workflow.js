/* Local-only workflow result visualization for the five pipeline stages. */
'use strict';
(() => {
const localServiceUrl=typeof location!=='undefined'&&/^https?:$/.test(location.protocol)&&['127.0.0.1','localhost'].includes(location.hostname)?location.origin:'http://127.0.0.1:8766';
const WF={stage:'registration',dataset:[],rows:[],headers:[],boxes:null,livePrediction:null,images:[],boxIndex:0,imageUrl:'',annotatedUrl:'',predictionStatus:'',inferenceBusy:false,crop:null,cropPlys:[],mappingReport:null,mappingName:'',sourcePly:null,autoCrops:[],cropBusy:false,modelInfo:null,backend:null,backendUrl:localServiceUrl,predictToken:0};
const W=id=>document.getElementById(id);
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=n=>Number(n||0).toLocaleString();
function csv(text){let rows=[],row=[],value='',quoted=false;for(let i=0;i<text.length;i++){const c=text[i];if(quoted){if(c==='"'&&text[i+1]==='"'){value+='"';i++;}else if(c==='"')quoted=false;else value+=c;}else if(c==='"')quoted=true;else if(c===','){row.push(value.trim());value='';}else if(c==='\n'){row.push(value.trim());rows.push(row);row=[];value='';}else if(c!=='\r')value+=c;}if(value||row.length){row.push(value.trim());rows.push(row);}return rows.filter(r=>r.some(x=>x!==''));}
function commandBox(text){return '<section class="flow-card"><h3>运行对应脚本</h3><div class="cmd">'+esc(text)+'</div><button class="copy-command" data-command="'+encodeURIComponent(text)+'">复制命令</button><p class="small">浏览器负责显示和核对文件；命令在 Python / HALCON 环境执行。</p></section>';}
function stat(name,value){return '<div class="flow-stat"><span>'+name+'</span><b>'+value+'</b></div>';}
function buildDataset(){
 const files=WF.dataset,imgs=files.filter(f=>/\.(jpg|jpeg|png|bmp|webp|tiff?)$/i.test(f.name)),labs=files.filter(f=>f.name.toLowerCase().endsWith('.txt')&&!/^(classes|labels)\.txt$/i.test(f.name)),cfg=files.filter(f=>/^data\.ya?ml$/i.test(f.name)),classFile=files.find(f=>/^(classes|labels)\.txt$/i.test(f.name));
 const counts={train:0,val:0,test:0};for(const f of imgs){const p=(f.webkitRelativePath||f.name).replace(/\\/g,'/').toLowerCase();for(const k of Object.keys(counts))if(p.includes('/'+k+'/')){counts[k]++;break;}}
 let names=classFile&&classFile.content?classFile.content.split(/\r?\n/).map(x=>x.trim()).filter(Boolean):[];
 let noLabel=0;if(imgs.length&&labs.length){const set=new Set(labs.map(x=>x.name.replace(/\.txt$/i,'')));noLabel=imgs.filter(x=>!set.has(x.name.replace(/\.[^.]+$/,''))).length;}
 const sample=imgs.slice(0,8).map(x=>'<tr><td>'+esc(x.webkitRelativePath||x.name)+'</td><td>'+fmt(x.size)+' B</td></tr>').join('');
 return '<h2>数据集</h2><p>选择本地数据集目录，自动统计图像、YOLO 标签、类别清单和划分。浏览器仅读取本地文件，不会上传。</p><section class="flow-card"><label class="filebutton">选择数据集目录<input id="datasetFolder" type="file" webkitdirectory directory multiple hidden></label><label class="filebutton">选择 data.yaml<input id="datasetYaml" type="file" accept=".yaml,.yml" hidden></label><span class="small">'+(files.length?files.length+' 个文件':'未加载数据集')+'</span></section><div class="flow-grid">'+stat('图像',fmt(imgs.length))+stat('标签 TXT',fmt(labs.length))+stat('类别',fmt(names.length))+stat('data.yaml',cfg.length?'目录内已找到':'请单独选择')+'</div><section class="flow-card"><h3>数据划分</h3><table class="table"><tr><th>集合</th><th>图像数</th></tr>'+Object.entries(counts).map(x=>'<tr><td>'+x[0]+'</td><td>'+fmt(x[1])+'</td></tr>').join('')+'</table><p>'+(noLabel?'<b style="color:#ffc06c">检测到 '+noLabel+' 张图像没有同名 TXT。背景图也需要空 TXT。</b>':'请核对图像与标签文件是否同名。')+'</p><p>类别顺序：'+(names.length?names.map((n,i)=>i+': '+esc(n)).join(' · '):'从类别清单读取')+'</p></section>'+(sample?'<section class="flow-card"><h3>图像文件（前 8 项）</h3><table class="table">'+sample+'</table></section>':'')+commandBox('python "数据转换\\dataSetSplit.py" --dataset "<增强后数据集目录>" --output "<新划分目录>" --ratios 0.8 0.1 0.1 --seed 42');
}
function buildTraining(){return typeof TrainingWorkflow!=='undefined'?TrainingWorkflow.render(buildTrainingHistory()):buildTrainingHistory();}
function buildTrainingHistory(){
 const numeric=WF.headers.filter(h=>WF.rows.some(r=>Number.isFinite(Number(r[h]))&&r[h]!==''));const keys=numeric.filter(h=>/loss|map|precision|recall/i.test(h));let chart='<div class="status">载入 results.csv 后显示训练曲线。</div>',metrics='';
 if(WF.rows.length&&keys.length){const values=keys.map(k=>WF.rows.map(r=>Number(r[k])).filter(Number.isFinite));let all=values.flat(),lo=Math.min(...all),hi=Math.max(...all);if(lo===hi){lo-=.1;hi+=.1;}const colors=['#5bc8ff','#5ce0a0','#ffc56a','#cf92ff','#ff7777','#8bafff'];const w=900,h=250,l=55,t=25,r=20,b=35;let grid='';for(let i=0;i<5;i++){let y=t+i*(h-t-b)/4;grid+='<line class="chart-grid" x1="'+l+'" y1="'+y+'" x2="'+(w-r)+'" y2="'+y+'"/><text x="'+(l-7)+'" y="'+(y+4)+'" text-anchor="end">'+(hi-i*(hi-lo)/4).toPrecision(3)+'</text>';}
 let lines=keys.slice(0,6).map((k,j)=>{let points=[];WF.rows.forEach((row,i)=>{let v=Number(row[k]);if(Number.isFinite(v)){let x=l+i*(w-l-r)/Math.max(1,WF.rows.length-1),y=t+(hi-v)*(h-t-b)/(hi-lo);points.push(x.toFixed(1)+','+y.toFixed(1));}});return points.length>1?'<polyline fill="none" stroke="'+colors[j%colors.length]+'" stroke-width="2" points="'+points.join(' ')+'"/>':'';}).join('');let legend=keys.slice(0,6).map((k,i)=>'<text style="fill:'+colors[i%colors.length]+'" x="'+(l+i*135)+'" y="14">● '+esc(k)+'</text>').join('');chart='<svg class="chart" viewBox="0 0 '+w+' '+h+'">'+grid+lines+legend+'<text x="'+l+'" y="'+(h-8)+'">epoch 1</text><text x="'+(w-r)+'" y="'+(h-8)+'" text-anchor="end">epoch '+WF.rows.length+'</text></svg>';
 let last=WF.rows[WF.rows.length-1];metrics='<section class="flow-card"><h3>最后一轮指标</h3><table class="table"><tr><th>指标</th><th>数值</th></tr>'+keys.map(k=>'<tr><td>'+esc(k)+'</td><td>'+esc(last[k])+'</td></tr>').join('')+'</table></section>';}
 return '<h2>模型训练</h2><p>载入训练日志查看 loss、Precision、Recall、mAP 曲线。训练仍由 Ultralytics / Python 命令执行。</p><section class="flow-card"><label class="filebutton">加载 results.csv<input id="resultsCsv" type="file" accept=".csv,text/csv" hidden></label> <label class="filebutton">加载 best.pt（可选）<input id="bestPt" type="file" accept=".pt" hidden></label><span class="small">'+esc(WF.bestName||'未加载模型权重')+'</span></section><div class="flow-grid">'+stat('Epoch',WF.rows.length?fmt(WF.rows.length):'—')+stat('识别到的训练指标',fmt(keys.length))+stat('最佳权重',WF.bestName?'已选择':'—')+'</div><section class="flow-card"><h3>训练指标曲线</h3>'+chart+'</section>'+metrics+commandBox('yolo detect train model=yolo26n.pt data="<YOLO data.yaml 完整路径>" epochs=100 imgsz=640');
}
const manualBox={enabled:false,deleting:false,className:'',customClassName:'',customMode:false,draft:null,deleteDraft:null,deleted:[],message:''};
function deleteDetectionBox(index){
 const record=activeImageRecord();
 if(WF.inferenceBusy||!Number.isInteger(index)||!record?.detections?.[index])return false;
 const [detection]=record.detections.splice(index,1);
 manualBox.deleted.push({record,index,detection});
 invalidateBoxResults();manualBox.message='已删除框：'+detection.class_name+'。可点击“撤销删除”恢复。';
 return true;
}
function undoDeletedBox(){
 if(WF.inferenceBusy)return false;
 const record=activeImageRecord();
 const index=manualBox.deleted.map(item=>item.record).lastIndexOf(record);
 if(index<0)return false;
 const [item]=manualBox.deleted.splice(index,1);
 record.detections.splice(Math.min(item.index,record.detections.length),0,item.detection);
 invalidateBoxResults();manualBox.message='已恢复框：'+item.detection.class_name+'。';return true;
}
function boxAtPoint(point){
 const record=activeImageRecord();if(!recordMatchesImage(record))return -1;
 let hit=-1,area=Infinity;
 for(const [index,d] of (record.detections||[]).entries()){
  const [x1,y1,x2,y2]=d.xyxy.map(Number),size=(x2-x1)*(y2-y1);
  if(point[0]>=x1&&point[0]<=x2&&point[1]>=y1&&point[1]<=y2&&size<=area){hit=index;area=size;}
 }
 return hit;
}
function activeImageRecord(){return activeBoxData()?.images?.[WF.boxIndex||0];}
function prepareDetectionImage(){
 const data=activeBoxData(),index=(data?.images||[]).findIndex(record=>recordMatchesImage(record));
 if(index>=0)WF.boxIndex=index;
 else if(data){WF.livePrediction=null;WF.boxes=null;WF.boxIndex=0;}
 manualBox.draft=null;manualBox.message='';
 drawBoxes();syncManualBoxControls();
}
const detectionDirectory={files:[],images:[],selected:''};
const stitchedDetection={busy:false,status:'',attempted:false};
async function loadStitchedDetection(job=null){
 if(stitchedDetection.busy)return;
 let id=job?.id;
 if(!id){try{id=localStorage.getItem('stitch.lastJob');}catch{}}
 if(!id){stitchedDetection.status='尚无最近拼接任务，请先完成数据拼接，或加载已保存的结果目录。';showWorkflow('detection');return;}
 const token=WF.predictToken;
 stitchedDetection.busy=true;stitchedDetection.attempted=true;stitchedDetection.status='正在加载拼接原图、完整点云和映射报告…';
 showWorkflow('detection');
 try{
  // Resolve the saved job through the service, including after a page reload.
  if(!job)job=(await apiJson('/api/stitch/status',{id})).job;
  if(job.state!=='completed')throw Error(job.state==='failed'?'最近一次拼接失败，请重新拼接或加载已有结果目录':'拼接尚未完成，请完成后再加载');
  const base=WF.backendUrl.replace(/\/+$/,'')+'/api/stitch/files/'+encodeURIComponent(id)+'/';
  const folder=String(job.output_directory||id).replace(/\\/g,'/').split('/').filter(Boolean).pop();
  const files=await Promise.all(['fused_preview.png','fused_cloud.ply','registration_report.json'].map(async name=>{
   const response=await fetch(base+name,{cache:'no-store'});
   if(!response.ok)throw Error(name+' 加载失败（HTTP '+response.status+'）');
   const file=new File([await response.blob()],name);
   Object.defineProperty(file,'webkitRelativePath',{value:folder+'/'+name});
   return file;
  }));
  parseCropMapping(await files[2].text());
  // A newly chosen image or imported project takes precedence over this request.
  if(token!==WF.predictToken){stitchedDetection.status='';return;}
  WF.boxes=null;WF.boxIndex=0;cropInput.followImage=true;
  stitchedDetection.status='已加载拼接结果：'+job.output_directory+'；点云和映射报告随原图自动关联。';
  await loadDetectionDirectory(files);
 }catch(error){stitchedDetection.status=token===WF.predictToken?'加载拼接结果失败：'+error.message+'。可用“加载图片目录”选择保存目录。':'';}
 finally{stitchedDetection.busy=false;if(WF.stage==='detection')showWorkflow('detection');}
}
const relativeFilePath=file=>(file.webkitRelativePath||file.name).replace(/\\/g,'/');
const parentFilePath=file=>relativeFilePath(file).replace(/[^/]+$/,'');
function detectionDirectoryControls(){
 if(!detectionDirectory.images.length)return '<div class="hint">使用“加载图片目录”可自动把当前图片同目录的融合 PLY 和 registration_report.json 传入点云裁剪；单独加载图片时仍可手动选择点云目录。</div>';
 return '<div class="flow-actions" style="margin-top:10px"><label class="small" for="detDirectoryImage">目录内图片</label><select id="detDirectoryImage" style="flex:1"><option value="">请选择图片</option>'+detectionDirectory.images.map(file=>'<option value="'+esc(relativeFilePath(file))+'" '+(file===WF.detFile?'selected':'')+'>'+esc(relativeFilePath(file))+'</option>').join('')+'</select></div><div class="hint">裁剪目录跟随当前图片的同级目录；切换图片会同步更新点云和映射报告。</div>';
}
async function loadDetectionDirectory(files){
 if(!files.length)return;
 detectionDirectory.files=files;
 detectionDirectory.images=files.filter(file=>/\.(png|jpe?g|bmp|webp)$/i.test(file.name)).sort((a,b)=>relativeFilePath(a).localeCompare(relativeFilePath(b)));
 if(!detectionDirectory.images.length){WF.predictionStatus='所选目录没有浏览器可预览的 PNG / JPG / BMP / WEBP 图片。';showWorkflow('detection');return;}
 const record=activeImageRecord(),recordName=record?.image_path.split(/[\\/]/).pop();
 const same=detectionDirectory.images.filter(file=>file.name===recordName),previews=detectionDirectory.images.filter(file=>/^fused_preview\.(png|jpg|jpeg)$/i.test(file.name));
 const preferred=same.length===1?same[0]:previews.length===1?previews[0]:detectionDirectory.images.length===1?detectionDirectory.images[0]:null;
 if(preferred){loadDetectionImage(preferred);return;}
 WF.predictionStatus='目录中有多张图片，请从“目录内图片”选择本次检测的原图。';showWorkflow('detection');
}
async function authorizeCurrentImageDirectory(files){
 const image=WF.detFile;if(!files.length)return;
 if(!image){cropInput.status='请先在 2D 检测页选择检测原图。';refreshCropInputView();return;}
 const matches=files.filter(file=>file.name===image.name&&file.size===image.size&&file.lastModified===image.lastModified);
 if(matches.length!==1){cropInput.status=matches.length?'目录含多个同名检测图片，请选择更具体的图片所在目录。':'所选目录中没有当前检测图片，请选择当前图片所在目录或使用手动点云目录。';refreshCropInputView();return;}
 const token=++cropInput.token;
 cropInput.status='正在确认检测图片并关联同目录点云…';refreshCropInputView();
 try{
  const [a,b]=await Promise.all([image.arrayBuffer(),matches[0].arrayBuffer()]);
  if(WF.detFile!==image||token!==cropInput.token)return;
  const left=new Uint8Array(a),right=new Uint8Array(b);
  if(left.length!==right.length||!left.every((v,i)=>v===right[i]))throw Error('所选目录内的同名图片内容与当前检测图片不同');
  detectionDirectory.files=files;detectionDirectory.images=files.filter(file=>/\.(png|jpe?g|bmp|webp)$/i.test(file.name));
  WF.detFile=matches[0];detectionDirectory.selected=relativeFilePath(matches[0]);cropInput.followImage=true;
  await syncImageCropSource(true);
 }catch(error){if(WF.detFile===image&&token===cropInput.token){cropInput.status='授权图片目录失败：'+error.message;refreshCropInputView();}}
}
function loadDetectionImage(file){
 if(!file)return;
 if(WF.imageUrl)URL.revokeObjectURL(WF.imageUrl);
 ++WF.predictToken;WF.inferenceBusy=false;WF.detFile=file;WF.detImageName=file.name;
 WF.livePrediction=null;WF.annotatedUrl='';WF.predictionStatus='正在加载图片…';manualBox.draft=null;
 detectionDirectory.selected=relativeFilePath(file);
 clearCropInputResults();
 if(cropInput.followImage){
  ++cropInput.token;cropInput.autoImage=null;cropInput.origin='image';cropInput.directory='';cropInput.entries=[];cropInput.selected='';
  WF.sourcePly=null;WF.mappingReport=null;WF.mappingName='';
  if(typeof setCropRawSource==='function')setCropRawSource(null);
 }
 WF.imageUrl=URL.createObjectURL(file);
 const image=new Image();WF.detImg=image;
 image.onload=()=>{
  if(WF.detImg!==image||WF.detFile!==file)return;
  prepareDetectionImage();WF.predictionStatus=file.name+' · 原图已载入'+(WF.modelInfo?'，正在启动检测…':'，可手动补框或加载 best.pt 检测。');
  const status=W('imagePreviewStatus');if(status)status.textContent=WF.predictionStatus;
  syncImageCropSource();
  if(WF.modelInfo)runLiveInference();
 };
 image.onerror=()=>{if(WF.detImg===image){WF.predictionStatus='图片解码失败，请选择 PNG / JPG / BMP / WEBP。';if(W('imagePreviewStatus'))W('imagePreviewStatus').textContent=WF.predictionStatus;}};
 image.src=WF.imageUrl;showWorkflow('detection');
}
function recordMatchesImage(record){
 return !!(record&&WF.detImg?.naturalWidth&&WF.detFile&&record.image_path.split(/[\\/]/).pop()===WF.detFile.name&&Number(record.width)===WF.detImg.naturalWidth&&Number(record.height)===WF.detImg.naturalHeight);
}
function manualBoxClasses(){
 const names=new Map(Object.entries(WF.modelInfo?.classes||{}).map(([id,name])=>[String(name),Number(id)]));
 for(const record of activeBoxData()?.images||[])for(const d of record.detections||[])if(!names.has(d.class_name))names.set(d.class_name,d.class_id);
 return names;
}
function manualBoxTools(){
 const names=[...manualBoxClasses().keys()];
 const selected=manualBox.className||names[0]||'',custom=manualBox.customMode||!names.includes(selected);
 const customValue=manualBox.customMode?manualBox.customClassName:custom?selected:manualBox.customClassName;
 const options=names.map(name=>`<option value="${esc(name)}" ${!custom&&name===selected?'selected':''}>${esc(name)}</option>`).join('');
 return `<div class="manual-box-tools"><div class="flow-actions">
 <label class="row"><input id="manualBoxEnabled" type="checkbox" ${manualBox.enabled?'checked':''}>手动补框</label>
 <label class="row" for="manualBoxClass">工件类别 <select id="manualBoxClass" class="manual-box-category">${options}<option value="" ${custom?'selected':''}>自定义类别…</option></select></label>
 <label id="manualBoxCustomRow" class="row" for="manualBoxCustomClass" ${custom?'':'hidden'}>自定义类别 <input id="manualBoxCustomClass" class="manual-box-category" value="${esc(customValue)}" placeholder="输入工件类别"></label>
 <label class="row"><input id="deleteBoxEnabled" type="checkbox" ${manualBox.deleting?'checked':''}>点击删除框</label>
 <button id="undoDeletedBox">撤销删除</button><button id="undoManualBox">撤销最后一个手动框</button><button id="downloadBoxesJson">导出当前 boxes.json</button></div>
 <div class="hint">勾选“手动补框”后，从下拉框选择类别；下拉框始终显示模型与检测结果中的全部类别，也可选择“自定义类别”。在下图按住左键拖出矩形，松开即添加。勾选“点击删除框”后点击框内删除误检，重叠时优先删除最小框；也可在坐标表逐条删除，用“撤销删除”恢复。橙色为手动框，绿色为模型框；坐标自动换算为原图像素。手动框会一并用于下一步点云裁剪。重新运行检测会替换当前框。</div><div id="manualBoxStatus" class="hint" role="status">${esc(manualBox.message)}</div></div>`;
}
function syncManualBoxControls(){
 const ready=!!(WF.detImg?.complete&&WF.detImg.naturalWidth&&WF.detFile&&!WF.inferenceBusy),record=activeImageRecord();
 const enabled=W('manualBoxEnabled');if(enabled)enabled.disabled=!ready;
 const deleting=W('deleteBoxEnabled');if(deleting)deleting.disabled=!ready;
 const restore=W('undoDeletedBox');if(restore)restore.disabled=WF.inferenceBusy||!manualBox.deleted.some(item=>item.record===record);
 document.querySelectorAll('[data-remove-box]').forEach(button=>{button.disabled=WF.inferenceBusy;});
 const category=W('manualBoxClass');if(category)category.disabled=!ready;
 const customCategory=W('manualBoxCustomClass');if(customCategory)customCategory.disabled=!ready;
 const undo=W('undoManualBox');if(undo)undo.disabled=!ready||!recordMatchesImage(record)||!record.detections?.some(d=>d.source==='manual');
 const download=W('downloadBoxesJson');if(download)download.disabled=WF.inferenceBusy||!activeBoxData();
 const canvas=W('boxesCanvas');if(canvas)canvas.classList.toggle('drawing',ready&&manualBox.enabled);
 if(canvas)canvas.classList.toggle('deleting',ready&&manualBox.deleting);
}
function invalidateBoxResults(){
 REG.imported=false;REG.projectCrops=[];
 const record=activeImageRecord();if(record){const manualCount=(record.detections||[]).filter(d=>d.source==='manual').length;WF.predictionStatus='当前结果：'+(record.detections||[]).length+' 个框（模型 '+((record.detections||[]).length-manualCount)+'，手动 '+manualCount+'） · '+record.width+'×'+record.height;}
 WF.autoCrops=[];WF.crop=null;WF.cropStatusText='2D 框已更新，将按最新框重新裁剪。';cropAttemptKey='';cropResultKey='';
 REG.resultKey='';REG.lastAttempt='';REG.zip='';REG.items=[];REG.status='';
 if(DATA.parts.length)applyRegistrationResults({parts:[],frame:WF.mappingReport?.coordinate_frame||DATA.frame,halcon:DATA.halcon,center:[0,0,0],extent:[1,1,1]});
 updateStageBadges();updateRegistrationPanel();
}
function addManualBox(start,end,className){
 const img=WF.detImg;
 if(WF.inferenceBusy||!img?.complete||!img.naturalWidth||!WF.detFile)throw Error('请等待图片加载或检测完成后再补框。');
 const name=className.trim();
 if(!name||!(/^[\p{L}\p{N}_.-]+$/u).test(name)||name==='.'||name==='..')throw Error('请输入工件类别，仅使用中文、字母、数字、下划线、横线或点。');
 const clamp=(v,max)=>Math.max(0,Math.min(max,v));
 const xyxy=[clamp(Math.min(start[0],end[0]),img.naturalWidth),clamp(Math.min(start[1],end[1]),img.naturalHeight),clamp(Math.max(start[0],end[0]),img.naturalWidth),clamp(Math.max(start[1],end[1]),img.naturalHeight)].map(v=>Math.round(v*1000)/1000);
 if(!xyxy.every(Number.isFinite)||xyxy[2]-xyxy[0]<2||xyxy[3]-xyxy[1]<2)throw Error('框太小，请拖出宽高至少 2 个原图像素的矩形。');
 let record=activeImageRecord();
 if(record&&!recordMatchesImage(record))throw Error('当前框记录与图片不对应，请加载所选记录对应的原始图片。');
 if(!record){WF.livePrediction={confidence_threshold:WF.conf??.25,images:[{image_path:WF.detFile.name,width:img.naturalWidth,height:img.naturalHeight,detections:[]}]};WF.boxes=null;WF.boxIndex=0;record=activeImageRecord();}
 const classId=manualBoxClasses().get(name)??-1;
 const [x1,y1,x2,y2]=xyxy;
 // confidence=1 is a compatibility value, not a model confidence. source labels manual boxes.
 const detection={class_id:classId,class_name:name,confidence:1,source:'manual',xyxy,xywh:[x1,y1,x2-x1,y2-y1]};
 (record.detections??=[]).push(detection);manualBox.className=name;manualBox.customMode=false;
 invalidateBoxResults();manualBox.message='已添加手动框：'+name+' · 当前共 '+record.detections.length+' 个框。进入“点云裁剪”可使用全部框。';
 return detection;
}
function boxPointFromPointer(canvas,event){
 const rect=canvas.getBoundingClientRect(),img=WF.detImg;
 return [Math.max(0,Math.min(img.naturalWidth,(event.clientX-rect.left)/rect.width*img.naturalWidth)),Math.max(0,Math.min(img.naturalHeight,(event.clientY-rect.top)/rect.height*img.naturalHeight))];
}
function bindManualBoxEditor(){
 const toggle=W('manualBoxEnabled'),category=W('manualBoxClass'),canvas=W('boxesCanvas');
 if(!canvas)return;
 const customCategory=W('manualBoxCustomClass');
 const selectedCategory=()=>category.value||(customCategory?.value||'').trim();
 toggle.onchange=()=>{manualBox.enabled=toggle.checked;if(toggle.checked){manualBox.deleting=false;W('deleteBoxEnabled').checked=false;}manualBox.draft=null;manualBox.deleteDraft=null;syncManualBoxControls();drawBoxes();};
 W('deleteBoxEnabled').onchange=e=>{manualBox.deleting=e.target.checked;if(manualBox.deleting){manualBox.enabled=false;toggle.checked=false;}manualBox.draft=null;manualBox.deleteDraft=null;syncManualBoxControls();drawBoxes();};
 W('undoDeletedBox').onclick=()=>{if(undoDeletedBox())showWorkflow('detection');};
 category.onchange=()=>{
  manualBox.customMode=category.value==='';
  const customRow=W('manualBoxCustomRow');if(customRow)customRow.hidden=category.value!=='';
  manualBox.className=selectedCategory();manualBox.draft=null;drawBoxes();
  if(!category.value)customCategory?.focus?.();
 };
 if(customCategory)customCategory.oninput=()=>{manualBox.customClassName=customCategory.value;manualBox.className=selectedCategory();};
 W('undoManualBox').onclick=()=>{
  if(WF.inferenceBusy)return;
  const record=activeImageRecord();if(!recordMatchesImage(record))return;
  const index=record.detections.map(d=>d.source).lastIndexOf('manual');if(index<0)return;
  record.detections.splice(index,1);invalidateBoxResults();manualBox.message='已撤销最后一个手动框。';showWorkflow('detection');
 };
 W('downloadBoxesJson').onclick=()=>{
  const data=activeBoxData();if(!data)return;
  const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)+'\n'],{type:'application/json;charset=utf-8'})),link=document.createElement('a');
  link.href=url;link.download='boxes.json';document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
 };
 canvas.onpointerdown=e=>{
  if(manualBox.deleting&&!WF.inferenceBusy&&e.button===0&&WF.detImg?.complete&&recordMatchesImage(activeImageRecord())){
   e.preventDefault();manualBox.deleteDraft={x:e.clientX,y:e.clientY,pointer:e.pointerId};canvas.setPointerCapture(e.pointerId);return;
  }
  if(!manualBox.enabled||manualBox.draft||WF.inferenceBusy||e.button!==0||!WF.detImg?.complete||!WF.detImg.naturalWidth)return;
  const className=selectedCategory();
  if(!className){manualBox.message='请先选择或输入工件类别。';W('manualBoxStatus').textContent=manualBox.message;return;}
  e.preventDefault();manualBox.draft={start:boxPointFromPointer(canvas,e),end:boxPointFromPointer(canvas,e),pointer:e.pointerId,className};
  canvas.setPointerCapture(e.pointerId);drawBoxes();
 };
 canvas.onpointermove=e=>{if(manualBox.draft?.pointer!==e.pointerId)return;manualBox.draft.end=boxPointFromPointer(canvas,e);drawBoxes();};
 canvas.onpointerup=e=>{
  const pendingDelete=manualBox.deleteDraft;
  if(pendingDelete?.pointer===e.pointerId){
   manualBox.deleteDraft=null;if(canvas.hasPointerCapture(e.pointerId))canvas.releasePointerCapture(e.pointerId);
   if(Math.hypot(e.clientX-pendingDelete.x,e.clientY-pendingDelete.y)>5)return;
   const index=boxAtPoint(boxPointFromPointer(canvas,e));
   if(deleteDetectionBox(index))showWorkflow('detection');else{manualBox.message='未选中框，请点击框内；也可在下方坐标表删除。';W('manualBoxStatus').textContent=manualBox.message;}
   return;
  }
  const draft=manualBox.draft;if(!draft||draft.pointer!==e.pointerId)return;
  manualBox.draft=null;if(canvas.hasPointerCapture(e.pointerId))canvas.releasePointerCapture(e.pointerId);
  try{addManualBox(draft.start,boxPointFromPointer(canvas,e),draft.className);showWorkflow('detection');}
  catch(error){manualBox.message=error.message;W('manualBoxStatus').textContent=error.message;drawBoxes();}
 };
 canvas.onpointercancel=canvas.onlostpointercapture=()=>{manualBox.deleteDraft=null;if(manualBox.draft){manualBox.draft=null;drawBoxes();}};
 canvas.onkeydown=e=>{if(e.key==='Escape'){manualBox.deleteDraft=null;manualBox.draft=null;drawBoxes();}};
 syncManualBoxControls();
}
function drawBoxes(){
 const data=WF.livePrediction||WF.boxes,canvas=W('boxesCanvas'),images=data&&data.images||[],record=images[WF.boxIndex||0],img=WF.detImg;
 if(!canvas||!img||!img.complete||!img.naturalWidth)return;
 const scale=Math.min(1,1100/img.naturalWidth,540/img.naturalHeight);canvas.width=Math.max(1,Math.round(img.naturalWidth*scale));canvas.height=Math.max(1,Math.round(img.naturalHeight*scale));
 const c=canvas.getContext('2d');c.clearRect(0,0,canvas.width,canvas.height);c.drawImage(img,0,0,canvas.width,canvas.height);
 const sx=canvas.width/img.naturalWidth,sy=canvas.height/img.naturalHeight;
 for(const d of (recordMatchesImage(record)?record.detections:[])||[]){const [x1,y1,x2,y2]=d.xyxy.map(Number).map((v,i)=>v*(i%2?sy:sx));c.strokeStyle=d.source==='manual'?'#ffbd59':'#39ff91';c.lineWidth=Math.max(2,canvas.width/700);c.strokeRect(x1,y1,x2-x1,y2-y1);c.font=Math.max(12,canvas.width/75)+'px sans-serif';c.fillStyle=c.strokeStyle;c.fillText(d.class_name+(d.source==='manual'?' 手动':' '+Number(d.confidence).toFixed(2)),x1,Math.max(14,y1-4));}
 const draft=manualBox.draft;if(draft){c.strokeStyle='#ffbd59';c.setLineDash([6,4]);c.lineWidth=2;c.strokeRect(draft.start[0]*sx,draft.start[1]*sy,(draft.end[0]-draft.start[0])*sx,(draft.end[1]-draft.start[1])*sy);c.setLineDash([]);}
 syncManualBoxControls();
}
function activeBoxData(){return WF.livePrediction||WF.boxes;}
function base64Buffer(buffer){const bytes=new Uint8Array(buffer);let binary='',step=0x8000;for(let i=0;i<bytes.length;i+=step)binary+=String.fromCharCode(...bytes.subarray(i,Math.min(i+step,bytes.length)));return btoa(binary);}
async function apiJson(route,payload){const response=await fetch(WF.backendUrl.replace(/\/+$/,'')+route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});const data=await response.json();if(!response.ok)throw new Error(data.error||('HTTP '+response.status));return data;}
async function checkInferenceBackend(){WF.backendUrl=(W('backendUrl')&&W('backendUrl').value.trim())||WF.backendUrl;const status=W('backendStatus');if(status)status.textContent='正在连接本机服务…';try{const r=await fetch(WF.backendUrl.replace(/\/+$/,'')+'/api/health',{cache:'no-store'});if(!r.ok)throw new Error('HTTP '+r.status);WF.backend=await r.json();if(WF.backend.model)WF.modelInfo=WF.backend.model;if(status)status.textContent='本机推理服务已连接 · Ultralytics '+WF.backend.ultralytics+' · '+WF.backend.device+(WF.backend.model?' · 已有权重 '+WF.backend.model.name:' · 尚未加载权重');const modelStatus=W('modelStatus');if(modelStatus&&WF.modelInfo)modelStatus.textContent='已加载 '+WF.modelInfo.name+' · '+WF.modelInfo.task+' · '+Object.values(WF.modelInfo.classes||{}).join(', ');const run=W('runInference');if(run&&WF.modelInfo&&WF.detFile)run.disabled=false;if(WF.modelInfo&&WF.detFile&&WF.stage==='detection'&&!stitchedDetection.busy&&!activeBoxData()&&!WF.inferenceBusy)runLiveInference();return WF.backend;}catch(error){WF.backend=null;if(status)status.textContent='连接失败：'+error.message+'。请在 yolo26 环境启动服务命令。';return null;}}
async function loadInferenceModel(file){if(!file)return;WF.backendUrl=(W('backendUrl')&&W('backendUrl').value.trim())||WF.backendUrl;const status=W('modelStatus');if(status)status.textContent='正在发送权重并加载模型：'+file.name+'（大型权重可能需要等待）';try{const result=await apiJson('/api/model',{name:file.name,weights_base64:base64Buffer(await file.arrayBuffer())});WF.modelInfo=result.model;const health=await fetch(WF.backendUrl.replace(/\/+$/,'')+'/api/health',{cache:'no-store'});if(health.ok)WF.backend=await health.json();const current=W('modelStatus');if(current)current.textContent='已加载 '+WF.modelInfo.name+' · '+WF.modelInfo.task+' · '+Object.values(WF.modelInfo.classes||{}).join(', ');const run=W('runInference');if(run&&WF.detFile)run.disabled=false;if(WF.detFile)await runLiveInference();}catch(error){const current=W('modelStatus');if(current)current.textContent='权重加载失败：'+error.message;}}
async function runLiveInference(){
 const file=WF.detFile;if(!file||!WF.detImg?.complete||!WF.detImg.naturalWidth)return;
 if(WF.inferenceBusy)return;
 const token=++WF.predictToken;
 WF.inferenceBusy=true;
 manualBox.draft=null;manualBox.deleteDraft=null;syncManualBoxControls();
 WF.backendUrl=(W('backendUrl')&&W('backendUrl').value.trim())||WF.backendUrl;
 WF.predictionStatus='正在运行 YOLO 检测…';
 const status=W('imagePreviewStatus'),button=W('runInference');
 if(button)button.disabled=true;
 if(status)status.textContent=WF.predictionStatus;
 try{
  const conf=Number((W('liveConf')||{}).value||.25),imgsz=Number((W('liveImgsz')||{}).value||640);
  WF.conf=conf;
  const result=await apiJson('/api/predict',{name:file.name,image_base64:base64Buffer(await file.arrayBuffer()),conf,imgsz});
  if(token!==WF.predictToken)return;
  WF.livePrediction={confidence_threshold:result.confidence_threshold,images:[{image_path:file.name,width:result.width,height:result.height,detections:result.detections}]};
  WF.boxes=null;WF.boxIndex=0;manualBox.deleted=[];WF.annotatedUrl='data:image/jpeg;base64,'+result.annotated_jpeg_base64;
  WF.predictionStatus='检测完成：'+result.detections.length+' 个目标 · '+result.width+'×'+result.height+' · '+result.model;
  showWorkflow('detection');
 }catch(error){
  if(token===WF.predictToken){WF.predictionStatus='检测失败：'+error.message+'。请检查推理服务和检测权重。';const current=W('imagePreviewStatus');if(current)current.textContent=WF.predictionStatus;}
 }finally{
  if(token===WF.predictToken){WF.inferenceBusy=false;const current=W('runInference');if(current)current.disabled=false;syncManualBoxControls();}
 }
}
function buildDetection(){
 const data=activeBoxData(),images=data&&data.images||[],i=WF.boxIndex||0,r=images[i],dets=r&&r.detections||[];
 const preview=WF.detImg?manualBoxTools()+'<canvas id="boxesCanvas" class="box-image" tabindex="0" aria-label="检测框编辑图片，启用手动补框后拖拽添加矩形"></canvas>':'<div class="status">请选择图片；选中后会立即显示原图。加载 best.pt 后自动调用本机 YOLO 推理。</div>';
 const imageSelect=images.length?'<select id="detRecord">'+images.map((x,j)=>'<option value="'+j+'" '+(j===i?'selected':'')+'>'+esc(x.image_path.split(/[\\/]/).pop())+' · '+x.width+'×'+x.height+' · '+(x.detections||[]).length+'框</option>').join('')+'</select>':'';
 const boxTable=data?'<section class="flow-card"><h3>2D 框坐标（原图像素）</h3>'+(dets.length?'<table class="table"><tr><th>序号</th><th>类别</th><th>来源 / 置信度</th><th>xyxy</th><th>操作</th></tr>'+dets.map((x,index)=>'<tr><td>'+(index+1)+'</td><td>'+esc(x.class_name)+'</td><td>'+(x.source==='manual'?'手动补框':Number(x.confidence).toFixed(3))+'</td><td>'+x.xyxy.map(v=>Number(v).toFixed(1)).join(', ')+'</td><td>'+('<button data-remove-box="'+index+'" '+(WF.inferenceBusy?'disabled':'')+'>删除框</button>')+'</td></tr>').join('')+'</table>':'<p>当前图片没有检测框，可在上图手动补框。</p>')+'</section>':'';
 const modelStatus=WF.modelInfo?'已加载 '+esc(WF.modelInfo.name)+' · '+esc(WF.modelInfo.task)+' · '+Object.values(WF.modelInfo.classes||{}).map(esc).join(', '):'尚未加载训练权重';
 const backendStatus=WF.backend?'已连接 · Ultralytics '+esc(WF.backend.ultralytics)+' · '+esc(WF.backend.device):'未连接。本机推理服务只监听 127.0.0.1。';
 return '<h2>2D 检测</h2><p>加载训练得到的 best.pt 和图片后，页面会直接调用本机 Ultralytics 模型推理，并显示画框结果图和 2D 坐标。</p><section class="flow-card"><h3>推理服务</h3><div class="flow-actions"><button id="checkBackend">连接推理服务</button><label class="small">地址 <input id="backendUrl" value="'+esc(WF.backendUrl)+'" style="width:190px"></label><span id="backendStatus" class="small">'+backendStatus+'</span></div><div class="cmd" style="margin-top:10px">双击软件根目录的“启动程序.bat”；服务地址由 portable_config.json 配置。</div><p class="small">此服务在本机运行推理；模型和图片不会上传到互联网。</p></section><section class="flow-card"><h3>模型与图片</h3><div class="flow-actions"><label class="filebutton">加载 best.pt<input id="modelWeights" type="file" accept=".pt,application/octet-stream" hidden></label><span id="modelStatus" class="small">'+modelStatus+'</span></div><div class="flow-actions" style="margin-top:9px"><button id="loadStitchedDetection" '+(stitchedDetection.busy?'disabled':'')+'>加载最近拼接结果</button><label class="filebutton">加载图片<input id="detImageFile" type="file" accept="image/*" hidden></label><label class="filebutton">加载图片目录（自动关联点云）<input id="detImageDir" type="file" webkitdirectory directory multiple hidden></label><label class="filebutton">读取已有 boxes.json<input id="boxesJson" type="file" accept=".json" hidden></label><button id="runInference" '+(WF.modelInfo&&WF.detFile?'':'disabled')+'>运行检测</button><label class="small">置信度 <input id="liveConf" type="number" min="0" max="1" step="0.05" value="'+(WF.conf||.25)+'" style="width:75px"></label><label class="small">图像尺寸 <input id="liveImgsz" type="number" min="32" max="4096" step="32" value="640" style="width:85px"></label></div>'+detectionDirectoryControls()+'<p class="small capture-path" role="status">'+esc(stitchedDetection.status)+'</p></section><div class="flow-grid">'+stat('图片',fmt(images.length))+stat('当前目标框',fmt(dets.length))+stat('置信度阈值',data?Number(data.confidence_threshold||0).toFixed(2):'—')+'</div><section class="flow-card"><h3>'+(WF.annotatedUrl?'检测结果图':'图片预览')+'</h3>'+imageSelect+'<div id="imagePreviewStatus" class="small">'+(WF.predictionStatus|| (WF.detImg?esc(WF.detImageName||'已选图片')+' · '+(WF.annotatedUrl?'Detection complete':'Waiting for detection'):'Select an image; loading best.pt and connecting the local service will run inference.'))+'</div><div style="margin-top:12px">'+preview+'</div></section>'+boxTable+'<section class="flow-card"><h3>离线查看已有结果</h3><p>也可载入 predict_boxes.py 生成的 boxes.json 与对应图片，直接查看历史框和坐标。</p></section>';
}
function currentDetections(){const data=activeBoxData(),row=data&&data.images&&data.images[WF.boxIndex||0];return row&&row.detections||[];}
const cropOptions={padding:0,surfaceOnly:false,toleranceMm:1,automatic:true};
let cropAttemptKey='',cropResultKey='';
const cropInput={entries:[],selected:'',token:0,status:'',followImage:true,origin:'',directory:'',autoImage:null};
function cropDirectoryEntries(files){
 const reports=new Map(files.filter(file=>file.name.toLowerCase()==='registration_report.json').map(file=>[parentFilePath(file),file]));
 return files.filter(file=>/\.ply$/i.test(file.name)).map(ply=>({key:relativeFilePath(ply),ply,reportFile:reports.get(parentFilePath(ply))})).sort((a,b)=>a.key.localeCompare(b.key));
}
async function syncImageCropSource(force=false){
 const image=WF.detFile;
 if(!cropInput.followImage)return;
 if(!image||!WF.detImg?.complete||!WF.detImg.naturalWidth){if(force){cropInput.status=image?'检测图片尚未加载完成，请稍候。':'请先在 2D 检测页加载图片或图片目录。';refreshCropInputView();}return;}
 if(!force&&cropInput.autoImage===image)return;
 cropInput.autoImage=image;cropInput.origin='image';
 const available=detectionDirectory.files.includes(image),parent=available?parentFilePath(image):'';
 cropInput.directory=parent;cropInput.entries=available?cropDirectoryEntries(detectionDirectory.files.filter(file=>parentFilePath(file)===parent)):[];
 const entries=cropInput.entries,fused=entries.filter(entry=>entry.ply.name.toLowerCase()==='fused_cloud.ply');
 const preferred=entries.length===1?entries[0]:fused.length===1?fused[0]:null;
 if(preferred){await selectCropSource(preferred,{image});return;}
 await selectCropSource(null,{image});
 if(cropInput.autoImage!==image||!cropInput.followImage)return;
 cropInput.status=!available?'浏览器单选图片不会提供同目录文件，请在 2D 检测页使用“加载图片目录”，或手动选择融合点云目录。':entries.length?'当前图片同目录有多个 PLY，请在下方选择对应融合点云。':'当前图片同目录没有 PLY，请手动选择融合点云目录。';
 refreshCropInputView();
}
function manualCropInput(){cropInput.followImage=false;cropInput.autoImage=null;cropInput.origin='manual';++cropInput.token;}
function clearCropInputResults(){
 REG.imported=false;REG.projectCrops=[];
 WF.autoCrops=[];WF.crop=null;WF.cropStatusText='';cropAttemptKey='';cropResultKey='';
 REG.resultKey='';REG.lastAttempt='';REG.zip='';REG.items=[];REG.status='';
 if(DATA.parts.length)applyRegistrationResults({parts:[],frame:WF.mappingReport?.coordinate_frame||DATA.frame,halcon:DATA.halcon,center:[0,0,0],extent:[1,1,1]});
 updateStageBadges();updateRegistrationPanel();
}
function parseCropMapping(text){
 const report=JSON.parse(text.replace(/^\uFEFF/,''));
 if(!report||!report.preview||!Number.isSafeInteger(report.preview.width)||report.preview.width<1||!Number.isSafeInteger(report.preview.height)||report.preview.height<1)throw Error('报告缺少有效的 preview.width / preview.height。');
 return report;
}
function refreshCropInputView(){if(WF.stage==='crop')showWorkflow('crop');}
async function selectCropSource(entry,options={}){
 const token=++cropInput.token;
 cropInput.selected=entry?.key||'';
 if(entry)cropInput.directory=parentFilePath(entry.ply);
 WF.sourcePly=entry?.ply||null;WF.mappingReport=null;WF.mappingName='';
 if(typeof setCropRawSource==='function')setCropRawSource(WF.sourcePly);
 clearCropInputResults();
 if(!entry){cropInput.status='请选择要裁剪的原始融合点云。';refreshCropInputView();return;}
 if(!entry.reportFile){cropInput.status='已加载 '+entry.ply.name+'；同目录未找到 registration_report.json，请手动选择对应报告。';refreshCropInputView();return;}
 cropInput.status='正在自动读取同目录 registration_report.json…';refreshCropInputView();
 try{
  const report=parseCropMapping(await entry.reportFile.text());
  if(token!==cropInput.token)return;
  if(options.image&&(WF.detFile!==options.image||!cropInput.followImage))return;
  if(options.image&&(report.preview.width!==WF.detImg.naturalWidth||report.preview.height!==WF.detImg.naturalHeight))throw Error('同目录报告尺寸与当前检测原图不一致，已拒绝自动关联，请核对是否为同次拼接的原始预览图。');
  WF.mappingReport=report;WF.mappingName=entry.reportFile.name+'（同目录自动加载）';
  cropInput.directory=parentFilePath(entry.ply);cropInput.status=(options.image?'已跟随检测图片目录自动加载 ':'已加载 ')+entry.ply.name+' 和同目录 registration_report.json。';
 }catch(error){if(token!==cropInput.token)return;cropInput.status='点云已加载，自动读取拼接报告失败：'+error.message+' 请手动选择正确报告。';}
 refreshCropInputView();
}
async function loadCropSourceDirectory(files){
 manualCropInput();cropInput.directory='';
 cropInput.entries=cropDirectoryEntries(files);
 const entries=cropInput.entries;
 const fused=entries.filter(entry=>entry.ply.name.toLowerCase()==='fused_cloud.ply');
 const preferred=entries.length===1?entries[0]:fused.length===1?fused[0]:null;
 if(preferred){await selectCropSource(preferred);return;}
 await selectCropSource(null);
 cropInput.status=entries.length?'目录内有多个 PLY，请在下方选择原始融合点云；选择后自动读取其同目录报告。':'所选目录没有 PLY 文件，请选择融合点云所在目录。';
 refreshCropInputView();
}
async function loadManualCropMapping(file){
 if(!file)return;
 manualCropInput();
 const token=++cropInput.token;
 WF.mappingReport=null;WF.mappingName='';clearCropInputResults();
 cropInput.status='正在读取所选拼接报告…';refreshCropInputView();
 try{
  const report=parseCropMapping(await file.text());
  if(token!==cropInput.token)return;
  WF.mappingReport=report;WF.mappingName=file.name;cropInput.status='已手动加载 '+file.name+'。';
 }catch(error){if(token!==cropInput.token)return;cropInput.status='拼接报告读取失败：'+error.message;}
 refreshCropInputView();
}
function cropInputControls(){
 const association=`<label class="row"><input id="cropFollowImage" type="checkbox" ${cropInput.followImage?'checked':''}>自动跟随 2D 检测图片目录</label><div class="hint">当前目录：${esc(cropInput.directory||'尚未授权图片目录')} · ${cropInput.followImage?'自动模式':'手动模式'}</div><div class="flow-actions" style="margin:8px 0"><button id="loadCropFromImage">从当前图片目录重新加载</button><label class="filebutton">授权检测图片所在目录<input id="cropImageDirectory" type="file" webkitdirectory directory multiple hidden></label></div>`;
 const choices=cropInput.entries.length?`<div class="flow-actions" style="margin-top:9px"><label class="small" for="cropSourceChoice">目录内点云</label><select id="cropSourceChoice" style="flex:1;min-width:160px"><option value="">请选择原始融合点云 PLY</option>${cropInput.entries.map(entry=>`<option value="${esc(entry.key)}" ${entry.key===cropInput.selected?'selected':''}>${esc(entry.key)}</option>`).join('')}</select></div>`:'';
 return association+`<div class="flow-actions"><label class="filebutton">手动选择融合点云目录（自动加载报告）<input id="cropSourceDirectory" type="file" webkitdirectory directory multiple hidden></label><label class="filebutton">仅选择 PLY<input id="cropSourcePly" type="file" accept=".ply,application/octet-stream" hidden></label><span class="small">${esc(WF.sourcePly?.name||'未选择原始点云')}</span></div>${choices}<div class="hint">加载图片目录后自动选择图片同目录的 PLY 和报告；手动选择时切到手动模式。仅一个 PLY 或存在唯一 fused_cloud.ply 时自动选中，其他情况从列表选择。</div><div class="flow-actions" style="margin-top:9px"><label class="filebutton">手动选择 registration_report.json<input id="mappingReportFile" type="file" accept=".json,application/json" hidden></label><span class="small">${esc(WF.mappingName||'未选择拼接映射报告')}</span></div><div class="hint" role="status">${esc(cropInput.status)}</div>`;
}
function currentCropKey(){
 const data=activeBoxData(),record=data&&data.images&&data.images[WF.boxIndex||0];
 const fileKey=f=>f?[f.name,f.size,f.lastModified]:null;
 return JSON.stringify([fileKey(WF.detFile),fileKey(WF.sourcePly),WF.mappingReport,record,cropOptions.padding,cropOptions.surfaceOnly,cropOptions.toleranceMm,cropInput.token]);
}
function maybeAutomaticCrop(){
 if(WF.stage!=='crop'||!cropOptions.automatic||WF.cropBusy||WF.inferenceBusy)return;
 if(!WF.detFile||!currentDetections().length||!WF.sourcePly||!WF.mappingReport||!WF.backend)return;
 if(!recordMatchesImage(activeImageRecord()))return;
 const key=currentCropKey();if(key===cropAttemptKey)return;
 queueMicrotask(()=>{if(WF.stage==='crop'&&!WF.cropBusy&&key===currentCropKey()&&key!==cropAttemptKey)runAutomaticCrop();});
}
function buildCrop(){
 const boxes=currentDetections(),crops=cropResultKey===currentCropKey()?WF.autoCrops:[];
 const rows=crops.map((c,i)=>'<tr><td>'+esc(c.detection.class_name)+'</td><td>'+(c.detection.source==='manual'?'手动补框':Number(c.detection.confidence).toFixed(3))+'</td><td>'+fmt(c.point_count)+'</td><td><button data-download-crop="'+i+'">下载 '+esc(c.ply)+'</button></td></tr>').join('');
 const inputsReady=!!(WF.detFile&&boxes.length&&WF.sourcePly&&WF.mappingReport&&WF.backend&&!WF.cropBusy&&!WF.inferenceBusy);
 return '<h2>点云裁剪</h2><p>使用上一步模型检测和手动补充的 2D 框，结合拼接报告中的 XY 投影映射，自动从原始融合点云裁剪各目标点云。</p>'+ 
 '<section class="flow-card"><h3>输入</h3>'+cropInputControls()+'<div class="status" style="margin-top:10px">检测图片：'+esc(WF.detFile?WF.detFile.name:'未选择')+' · 检测框：'+fmt(boxes.length)+' · 点云：'+(WF.sourcePly?'已加载':'待加载')+' · 投影映射：'+(WF.mappingReport?'已加载':'待加载')+'<br>图片必须是与拼接报告对应的原始 fused_preview.png（尺寸一致，未缩放/裁剪），点云和报告须来自同一次拼接。</div></section>'+ 
 '<section class="flow-card"><h3>本机处理服务</h3><div class="flow-actions"><button id="cropCheckBackend">连接本机服务</button><span id="cropBackendStatus" class="small">'+(WF.backend?'已连接：'+esc(WF.backend.device):'未连接；裁剪通过本机 Python 服务执行。')+'</span></div><div class="cmd" style="margin-top:8px">双击软件根目录的“启动程序.bat”；服务地址由 portable_config.json 配置。</div></section>'+ 
 '<section class="flow-card"><h3>自动裁剪设置</h3><label class="row"><input id="cropAutomatic" type="checkbox" '+(cropOptions.automatic?'checked':'')+'>输入齐全后自动裁剪</label><div class="flow-actions"><label class="small">框外扩边距（px） <input id="cropPadding" type="number" min="0" step="1" value="'+cropOptions.padding+'" style="width:80px"></label><label class="row"><input id="cropSurfaceOnly" type="checkbox" '+(cropOptions.surfaceOnly?'checked':'')+'>只保留可见表面</label><label class="small">表面厚度（mm） <input id="cropTolerance" type="number" min="0" step="0.1" value="'+cropOptions.toleranceMm+'" style="width:80px"></label><button id="runAutoCrop" '+(inputsReady?'':'disabled')+'>'+(WF.cropBusy?'正在裁剪…':'按当前 2D 框裁剪 / 重新裁剪')+'</button></div><div id="autoCropStatus" class="hint">'+esc(WF.cropBusy?'正在本机处理点云，请稍候…':WF.cropStatusText||(inputsReady?'输入齐全，可以开始裁剪。':'请先在 2D 检测页生成检测框，再加载原始 PLY、拼接报告并连接本机服务。'))+'</div></section>'+ 
 (crops.length?'<section class="flow-card"><h3>裁剪结果（可逐个下载）</h3><div class="flow-grid">'+stat('检测框',fmt(crops.length))+stat('总点数',fmt(crops.reduce((s,x)=>s+x.point_count,0)))+stat('点云内有效点',fmt(WF.cropProjected||0))+'</div><table class="table"><tr><th>类别</th><th>置信度</th><th>点数</th><th>PLY</th></tr>'+rows+'</table><button id="downloadAllAutoCrops">下载全部 PLY</button></section>':'')+
 '<section class="flow-card"><h3>裁剪原理</h3><p>映射公式：u = floor((X−minX)/resolution)，v = floor((Y−minY)/resolution)。默认沿 Z 保留框内所有深度；“只保留可见表面”会仅留每像素最近表面之后设定厚度内的点。输出 PLY 坐标、单位和法线保持原始点云坐标系。</p></section>'+
 commandBox('python "点云脚本\\crop_cloud_by_boxes.py" --ply "<原始 fused_cloud.ply>" --image "<对应 fused_preview.png>" --boxes "<boxes.json>" --registration-report "<同次拼接的 registration_report.json>" --output "<新输出目录>"');
}
function downloadCropFile(crop){const raw=atob(crop.ply_base64),bytes=new Uint8Array(raw.length);for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);const url=URL.createObjectURL(new Blob([bytes],{type:'application/octet-stream'})),a=document.createElement('a');a.href=url;a.download=crop.ply;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);}
async function runAutomaticCrop(){
 if(WF.cropBusy)return;
 if(WF.inferenceBusy)return;
 const boxes=currentDetections(),source=WF.sourcePly,mapping=WF.mappingReport,data=activeBoxData(),record=data&&data.images&&data.images[WF.boxIndex||0];
 const status=W('autoCropStatus');
 if(!WF.detFile||!record||!boxes.length||!source||!mapping){if(status)status.textContent='请提供检测图片、2D 检测框、原始融合 PLY 和 registration_report.json。';return;}
 if(!recordMatchesImage(record)){if(status)status.textContent='检测框记录与当前原图不对应，请选择对应图片后再裁剪。';return;}
 if(!WF.backend){if(status)status.textContent='本机推理/裁剪服务未连接，请先启动服务并连接。';return;}
 if(!WF.backend.capabilities?.includes('crop')){if(status)status.textContent='当前连接的是旧版推理服务，没有裁剪接口。请停止旧服务，运行软件根目录的启动程序.bat 后重新连接。';return;}
 if(record.width!==mapping.preview?.width||record.height!==mapping.preview?.height){if(status)status.textContent='检测图片尺寸与拼接报告的预览网格不一致。请使用本次拼接的原始 fused_preview.png 重新检测。';return;}
 const options={...cropOptions};
 if(!Number.isFinite(options.padding)||options.padding<0||!Number.isFinite(options.toleranceMm)||options.toleranceMm<0){if(status)status.textContent='框外扩像素数和可见表面厚度必须是非负数。';return;}
 const requestKey=currentCropKey();cropAttemptKey=requestKey;
 const image=WF.detFile;
 WF.cropBusy=true;WF.cropStatusText='';showWorkflow('crop');
 try{
  const cropStatus=W('autoCropStatus');if(cropStatus)cropStatus.textContent='正在读取原始点云并按 '+boxes.length+' 个 2D 框裁剪…';
  const result=await apiJson('/api/crop',{ply_name:source.name,ply_base64:base64Buffer(await source.arrayBuffer()),image_name:image.name,image_base64:base64Buffer(await image.arrayBuffer()),width:record.width,height:record.height,detections:boxes,registration_report:mapping,padding_pixels:options.padding,surface_only:options.surfaceOnly,surface_tolerance_m:options.toleranceMm/1000});
  if(requestKey!==currentCropKey()){WF.cropStatusText='裁剪输入已变化，已忽略旧请求结果。';return;}
  WF.autoCrops=result.crops;WF.cropProjected=result.projected_in_image;WF.cropPointTotal=result.total_points;WF.autoCropMapping=result.mapping_mode;
  cropResultKey=requestKey;
  WF.cropStatusText='裁剪完成：'+WF.autoCrops.length+' 个点云文件，共 '+WF.autoCrops.reduce((sum,c)=>sum+c.point_count,0).toLocaleString()+' 个点。';
 }catch(error){WF.cropStatusText='自动裁剪失败：'+error.message;}
 finally{WF.cropBusy=false;if(WF.stage==='crop'){showWorkflow('crop');const target=W('autoCropStatus');if(target)target.textContent=WF.cropStatusText||'裁剪完成。';}}
}
function showWorkflow(stage){const previous=WF.stage;if(typeof CameraCapture!=='undefined')CameraCapture.dispose();if(typeof StitchWorkflow!=='undefined')StitchWorkflow.dispose();WF.stage=stage;if(typeof RegistrationSidebar!=='undefined')RegistrationSidebar.setStage(stage);const reg=stage==='registration';W('registrationView').hidden=!reg;W('flowView').hidden=reg;document.querySelectorAll('[data-registration-only]').forEach(x=>x.hidden=!reg);document.querySelectorAll('.workflow-tab').forEach(x=>x.classList.toggle('active',x.dataset.stage===stage));if(reg){if(typeof syncCropRawCloud==='function')syncCropRawCloud();schedule();maybeAutomaticRegistration();return;}const html={capture:()=>CameraCapture.render(),stitch:()=>StitchWorkflow.render(),dataset:buildDataset,training:buildTraining,detection:buildDetection,crop:buildCrop}[stage]();W('flowContent').innerHTML=html;bindWorkflow();updateStageBadges();if(stage==='detection'&&previous!=='detection'){checkInferenceBackend();if(!WF.detFile&&!stitchedDetection.attempted)loadStitchedDetection();}if(stage==='crop'){syncImageCropSource();maybeAutomaticCrop();}}
function updateStageBadges(){const done={dataset:WF.dataset.length>0,training:WF.rows.length>0,detection:!!(WF.boxes||WF.livePrediction),crop:!!WF.crop||(WF.autoCrops.length>0&&cropResultKey===currentCropKey()),registration:DATA.parts.length>0};document.querySelectorAll('.workflow-tab').forEach(x=>x.classList.toggle('done',done[x.dataset.stage]));const progress=W('workflowProgress');if(progress)progress.innerHTML=['dataset','training','detection','crop','registration'].map((k,i)=>'<div>'+(done[k]?'✓':'○')+' '+['数据集','模型训练','2D 检测','点云裁剪','3D 配准'][i]+'</div>').join('');}
async function bindWorkflow(){
 if(WF.stage==='stitch'&&typeof StitchWorkflow!=='undefined')StitchWorkflow.bind();
 if(WF.stage==='capture'&&typeof CameraCapture!=='undefined')CameraCapture.bind();
 if(WF.stage==='training'&&typeof TrainingWorkflow!=='undefined')TrainingWorkflow.bind();
 document.querySelectorAll('.copy-command').forEach(b=>b.onclick=async()=>{try{await navigator.clipboard.writeText(decodeURIComponent(b.dataset.command));b.textContent='已复制';}catch{b.textContent='请手动复制上方命令';}});
 const ds=W('datasetFolder');if(ds)ds.onchange=async e=>{WF.dataset=Array.from(e.target.files);await Promise.all(WF.dataset.filter(f=>/^(classes|labels)\.txt$/i.test(f.name)).map(async f=>{f.content=await f.text();}));showWorkflow('dataset');};
 const yaml=W('datasetYaml');if(yaml)yaml.onchange=async e=>{const f=e.target.files[0];if(f){WF.dataset=[...WF.dataset.filter(x=>!/^data\.ya?ml$/i.test(x.name)),f];showWorkflow('dataset');}};
 const csvFile=W('resultsCsv');if(csvFile)csvFile.onchange=async e=>{const f=e.target.files[0];if(!f)return;const rows=csv(await f.text());WF.headers=rows.shift()||[];WF.rows=rows.map(r=>Object.fromEntries(WF.headers.map((h,i)=>[h,r[i]||''])));showWorkflow('training');};
 const pt=W('bestPt');if(pt)pt.onchange=e=>{WF.bestName=e.target.files[0]&&e.target.files[0].name;showWorkflow('training');};
 const weights=W('modelWeights');if(weights)weights.onchange=e=>loadInferenceModel(e.target.files[0]);
 const backend=W('checkBackend');if(backend)backend.onclick=()=>checkInferenceBackend();
 const address=W('backendUrl');if(address)address.onchange=()=>{WF.backendUrl=address.value.trim()||WF.backendUrl;};
 const run=W('runInference');if(run)run.onclick=()=>runLiveInference();
 const conf=W('liveConf');if(conf)conf.onchange=()=>{WF.conf=Number(conf.value);};
 const box=W('boxesJson');if(box)box.onchange=async e=>{const f=e.target.files[0];if(!f)return;try{WF.boxes=JSON.parse(await f.text());WF.livePrediction=null;WF.boxFile=f.name;WF.boxIndex=0;showWorkflow('detection');}catch(err){alert('boxes.json 读取失败：'+err.message);}};
 const stitched=W('loadStitchedDetection');if(stitched)stitched.onclick=()=>loadStitchedDetection();
 const img=W('detImageFile');if(img)img.onchange=e=>loadDetectionImage(e.target.files[0]);
 const imgdir=W('detImageDir');if(imgdir)imgdir.onchange=e=>loadDetectionDirectory([...e.target.files]);
 const dirImage=W('detDirectoryImage');if(dirImage)dirImage.onchange=e=>{const file=detectionDirectory.images.find(file=>relativeFilePath(file)===e.target.value);if(file)loadDetectionImage(file);};
 const select=W('detRecord');if(select)select.onchange=e=>{WF.boxIndex=Number(e.target.value);manualBox.draft=null;showWorkflow('detection');if(WF.detImg)drawBoxes();};if(W('boxesCanvas')&&WF.detImg){drawBoxes();bindManualBoxEditor();}
 document.querySelectorAll('[data-remove-box]').forEach(button=>button.onclick=()=>{if(deleteDetectionBox(Number(button.dataset.removeBox)))showWorkflow('detection');});
 const cr=W('cropReport');if(cr)cr.onchange=async e=>{const f=e.target.files[0];if(f){try{WF.crop=JSON.parse(await f.text());showWorkflow('crop');}catch(err){alert('裁剪报告读取失败：'+err.message);}}};
 const plys=W('cropPlyFiles');if(plys)plys.onchange=async e=>{WF.cropPlys=[];for(const f of e.target.files){const a=await f.arrayBuffer(),head=new TextDecoder('ascii').decode(new Uint8Array(a,0,Math.min(a.byteLength,8192))),n=Number((head.match(/^element\s+vertex\s+(\d+)/m)||[])[1]);WF.cropPlys.push({name:f.name,count:Number.isFinite(n)?n:0});}showWorkflow('crop');};
 const sourceDirectory=W('cropSourceDirectory');if(sourceDirectory)sourceDirectory.onchange=e=>{const files=[...e.target.files];if(files.length)loadCropSourceDirectory(files);};
 const sourceChoice=W('cropSourceChoice');if(sourceChoice)sourceChoice.onchange=()=>{manualCropInput();selectCropSource(cropInput.entries.find(entry=>entry.key===sourceChoice.value));};
 const source=W('cropSourcePly');if(source)source.onchange=e=>{const file=e.target.files[0];if(!file)return;manualCropInput();cropInput.directory='';cropInput.entries=[];selectCropSource({key:'',ply:file});};
 const followImage=W('cropFollowImage');if(followImage)followImage.onchange=()=>{if(followImage.checked){cropInput.followImage=true;syncImageCropSource(true);}else{manualCropInput();clearCropInputResults();refreshCropInputView();}};
 const fromImage=W('loadCropFromImage');if(fromImage)fromImage.onclick=()=>{cropInput.followImage=true;syncImageCropSource(true);};
 const imageDirectory=W('cropImageDirectory');if(imageDirectory)imageDirectory.onchange=e=>authorizeCurrentImageDirectory([...e.target.files]);
 const mapFile=W('mappingReportFile');if(mapFile)mapFile.onchange=e=>loadManualCropMapping(e.target.files[0]);
 const runCrop=W('runAutoCrop');if(runCrop)runCrop.onclick=()=>runAutomaticCrop();
 const automatic=W('cropAutomatic');if(automatic)automatic.onchange=()=>{cropOptions.automatic=automatic.checked;maybeAutomaticCrop();};
 for(const [id,key] of [['cropPadding','padding'],['cropTolerance','toleranceMm'],['cropSurfaceOnly','surfaceOnly']]){const input=W(id);if(input)input.onchange=()=>{cropOptions[key]=input.type==='checkbox'?input.checked:Number(input.value);WF.autoCrops=[];WF.cropStatusText='';showWorkflow('crop');};}
 const checkCrop=W('cropCheckBackend');if(checkCrop)checkCrop.onclick=async()=>{const status=W('cropBackendStatus');if(status)status.textContent='正在连接本机服务…';const backend=await checkInferenceBackend();const current=W('cropBackendStatus');if(current)current.textContent=backend?'已连接：'+backend.device:'连接失败。请检查本机推理服务。';showWorkflow('crop');};
 document.querySelectorAll('[data-download-crop]').forEach(button=>button.onclick=()=>downloadCropFile(WF.autoCrops[Number(button.dataset.downloadCrop)]));
 const downloadAll=W('downloadAllAutoCrops');if(downloadAll)downloadAll.onclick=()=>WF.autoCrops.forEach((crop,index)=>setTimeout(()=>downloadCropFile(crop),index*180));
}
const REG={templates:[],revision:0,busy:false,automatic:true,lastAttempt:'',resultKey:'',zip:'',zipName:'halcon_registration_results.zip',items:[],status:'',mode:'category',sharedCategory:''};
let templateCacheQueue=Promise.resolve(),templateReadToken=0;
const templatePayloadCache=new WeakMap();
function cachedTemplatePayload(file){
 if(!templatePayloadCache.has(file))templatePayloadCache.set(file,file.arrayBuffer().then(base64Buffer).catch(error=>{templatePayloadCache.delete(file);throw error;}));
 return templatePayloadCache.get(file);
}
function templateCacheAccess(write,value){
 return new Promise((resolve,reject)=>{
  if(typeof indexedDB==='undefined'){reject(Error('浏览器未提供本地缓存'));return;}
  const open=indexedDB.open('point-cloud-workflow',1);
  open.onupgradeneeded=()=>open.result.createObjectStore('settings');
  open.onerror=()=>reject(open.error);
  open.onblocked=()=>reject(Error('本地缓存被其他页面占用'));
  open.onsuccess=()=>{
   const db=open.result;let result;
   try{
    const transaction=db.transaction('settings',write?'readwrite':'readonly'),store=transaction.objectStore('settings');
    const request=write?store.put(value,'registrationTemplates'):store.get('registrationTemplates');
    request.onsuccess=()=>{result=request.result;};
    transaction.oncomplete=()=>{db.close();resolve(result);};
    transaction.onerror=transaction.onabort=()=>{db.close();reject(transaction.error||Error('缓存操作失败'));};
   }catch(error){db.close();reject(error);}
  };
 });
}
function saveTemplateCache(){
 const value={templates:REG.templates,mode:REG.mode,sharedCategory:REG.sharedCategory};
 const revision=REG.revision;
 templateCacheQueue=templateCacheQueue.catch(()=>{}).then(()=>templateCacheAccess(true,value)).then(()=>{
  if(REG.revision===revision&&W('templateCacheStatus'))W('templateCacheStatus').textContent='模板已保存到本地缓存，刷新后自动恢复；更换目录时才更新。';
 }).catch(error=>{if(REG.revision===revision&&W('templateCacheStatus'))W('templateCacheStatus').textContent='本次会话内模板可继续复用；本地缓存保存失败：'+error.message;});
 return templateCacheQueue;
}
async function restoreTemplateCache(){
 const revision=REG.revision;
 try{
  const value=await templateCacheAccess(false);
  if(REG.revision!==revision||templateReadToken||!value?.templates?.length)return;
  if(!value.templates.every(t=>t.category&&typeof t.ply?.arrayBuffer==='function'&&Array.isArray(t.geo_center)))throw Error('缓存格式无效，请重新选择模板目录。');
  REG.templates=value.templates;REG.mode=value.mode==='shared'?'shared':'category';
  REG.sharedCategory=value.templates.some(t=>t.category===value.sharedCategory)?value.sharedCategory:value.templates[0].category;
  REG.revision++;updateRegistrationPanel();maybeAutomaticRegistration();
  if(W('templateCacheStatus'))W('templateCacheStatus').textContent='已从本地缓存恢复模板；无需重复选择目录。';
 }catch(error){if(W('templateCacheStatus'))W('templateCacheStatus').textContent='本地模板缓存不可用，请选择一次模板目录：'+error.message;}
}
function registrationKey(){return JSON.stringify([cropResultKey,REG.revision,REG.mode,REG.sharedCategory]);}
function readyCrops(){return WF.autoCrops.length>0&&cropResultKey===currentCropKey();}
function requiredCategories(){return [...new Set((readyCrops()?WF.autoCrops:[]).map(c=>c.ply.replace(/^\d+_/,'').replace(/\.ply$/i,'')))];}
function selectedSharedTemplate(){return REG.templates.find(t=>t.category===REG.sharedCategory);}
function registrationMissing(){const present=new Set(REG.templates.map(t=>t.category));return REG.mode==='shared'?(!selectedSharedTemplate()?['请选择一个共用模板']:[]):requiredCategories().filter(c=>!present.has(c));}
function updateRegistrationPanel(){
 const missing=registrationMissing(),hasCrops=readyCrops();
 const templateStatus=W('registrationTemplateStatus');
 if(templateStatus)templateStatus.textContent=REG.templates.length?('已加载 '+REG.templates.length+' 个模板：'+REG.templates.map(t=>t.category).join(', ')+(REG.mode==='category'&&missing.length?'；缺少裁剪类别模板：'+missing.join(', '):'')):'尚未选择包含类别 PLY 和 geo_center.json 的模板目录';
 const mode=W('registrationTemplateMode');if(mode&&mode.value!==REG.mode)mode.value=REG.mode;
 const sharedRow=W('sharedTemplateRow'),sharedSelect=W('registrationSharedTemplate');
 if(sharedRow)sharedRow.hidden=REG.mode!=='shared';
 if(sharedSelect){const old=sharedSelect.value;sharedSelect.innerHTML=REG.templates.map(t=>`<option value="${esc(t.category)}">${esc(t.category)}</option>`).join('');if(REG.templates.some(t=>t.category===old))sharedSelect.value=old;else if(REG.templates.some(t=>t.category===REG.sharedCategory))sharedSelect.value=REG.sharedCategory;else if(REG.templates.length){sharedSelect.value=REG.templates[0].category;REG.sharedCategory=sharedSelect.value;}}
 const run=W('runRegistration');if(run)run.disabled=REG.busy||!hasCrops||!REG.templates.length||missing.length>0||!WF.backend;
 const status=W('registrationStatus');if(status)status.textContent=REG.busy?'HALCON 正在进行表面匹配和位姿精修，请稍候…':REG.status||(!hasCrops?'请先完成点云裁剪，或更新已变更的裁剪输入。':!REG.templates.length?'裁剪结果已就绪，请选择模板目录。':missing.length?(REG.mode==='shared'?'请选择一个已加载的共用模板。':'请补全裁剪类别对应的模板及 geo_center.json。'):!WF.backend?'请连接新版本机处理服务。':'输入齐全，可进行 HALCON 配准。');
 const edited=DATA.parts.some(part=>part.manual_adjusted);
 const download=W('downloadRegistration');if(download)download.disabled=!REG.zip||REG.resultKey!==registrationKey()||!hasCrops||edited;
 const summary=W('registrationSummary');if(summary){summary.replaceChildren();if(REG.imported||REG.resultKey===registrationKey()&&hasCrops)for(const item of REG.items){const line=document.createElement('div');const candidate=item.candidates?.[0];line.textContent=item.name+' · '+(DATA.parts.find(part=>part.name===item.name)?.manual_adjusted?'手动调整，质量待重新验证':candidate?'分数 '+candidate.halcon_score.toFixed(3)+' · '+(candidate.quality_passed?'指标通过':'候选待确认'):item.status==='no_match'?'未找到匹配':'执行失败');summary.appendChild(line);}}
}
function maybeAutomaticRegistration(){
 if(readyCrops()&&REG.resultKey!==registrationKey()&&DATA.parts.length){
  applyRegistrationResults({parts:[],frame:WF.mappingReport?.coordinate_frame||'input_cloud_coordinates',halcon:DATA.halcon,center:[0,0,0],extent:[1,1,1]});
  updateStageBadges();
 }
 updateRegistrationPanel();
 if(WF.stage!=='registration'||!REG.automatic||REG.busy||!readyCrops()||registrationMissing().length||!REG.templates.length||!WF.backend)return;
 const key=registrationKey();if(REG.lastAttempt===key)return;
 queueMicrotask(()=>{if(WF.stage==='registration'&&!REG.busy&&registrationKey()===key&&REG.lastAttempt!==key)runAutomaticRegistration();});
}
async function readTemplateDirectory(files){
 if(!files.length)return;
 const token=++templateReadToken;
 const templates=[],errors=[];const used=new Set();
 for(const ply of files.filter(file=>/\.ply$/i.test(file.name))){
  const category=ply.name.replace(/\.ply$/i,''),parent=(ply.webkitRelativePath||ply.name).replace(/[^/]+$/,'');
  const geo=files.find(file=>file.name==='geo_center.json'&&(file.webkitRelativePath||file.name).replace(/[^/]+$/,'')===parent);
  if(!geo){errors.push(category+' 缺少同目录 geo_center.json');continue;}
  if(used.has(category)){errors.push(category+' 模板重复');continue;}
  try{const pose=JSON.parse(await geo.text());if(!Array.isArray(pose)||pose.length!==1||!Array.isArray(pose[0])||pose[0].length!==7||!pose[0].every(Number.isFinite))throw Error('须为 [[x,y,z,qw,qx,qy,qz]]');templates.push({category,ply,geo_center:pose});used.add(category);}
  catch(error){errors.push(category+': '+error.message);}
 }
 if(token!==templateReadToken)return;
 if(errors.length||!templates.length){REG.status='模板未更换，保留现有模板。'+(errors.join('\n')||'目录内没有有效模板。');updateRegistrationPanel();return;}
 REG.templates=templates;REG.revision++;REG.zip='';REG.items=[];REG.status='';
 if(!templates.some(t=>t.category===REG.sharedCategory))REG.sharedCategory=templates[0].category;
 REG.lastAttempt='';updateRegistrationPanel();saveTemplateCache();maybeAutomaticRegistration();
}
async function runAutomaticRegistration(){
 if(REG.busy)return;
 if(!readyCrops()||!REG.templates.length||registrationMissing().length){REG.status=REG.mode==='shared'?'请先完成当前图片的点云裁剪，并选择一个共用模板。':'请先完成当前图片的点云裁剪，并选择全部类别对应的模板。';updateRegistrationPanel();return;}
 if(!WF.backend?.capabilities?.includes('register')){REG.status='当前服务没有 HALCON 配准接口。请停止旧服务，用软件根目录的启动程序.bat 重新启动并连接。';updateRegistrationPanel();return;}
 const key=registrationKey(),crops=WF.autoCrops.slice();
 const selectedTemplates=REG.mode==='shared'
  ?[...new Map([selectedSharedTemplate(),...requiredCategories().map(category=>({...selectedSharedTemplate(),category,source_category:REG.sharedCategory}))].map(template=>[template.category,template])).values()]
  :REG.templates.filter(t=>requiredCategories().includes(t.category));
 REG.busy=true;REG.lastAttempt=key;REG.status='';REG.zip='';updateRegistrationPanel();
 REG.imported=false;REG.projectCrops=[];
 try{
  const templates=[];for(const template of selectedTemplates)templates.push({category:template.category,ply_name:template.ply.name,ply_base64:await cachedTemplatePayload(template.ply),geo_center:template.geo_center,source_category:template.source_category||template.category});
  const result=await apiJson('/api/register',{coordinate_frame:WF.mappingReport?.coordinate_frame||'input_cloud_coordinates',template_mode:REG.mode,shared_template_category:REG.mode==='shared'?REG.sharedCategory:null,crops:crops.map(c=>({ply:c.ply,ply_base64:c.ply_base64,detection:c.detection})),templates});
  if(key!==registrationKey()||!readyCrops()){REG.status='输入在配准期间发生变化，已忽略旧结果。';return;}
  REG.items=result.items;REG.resultKey=key;REG.zip=result.result_zip_base64;REG.zipName=result.result_zip_name;
  applyRegistrationResults(result.viewer_data);
  const found=result.items.filter(item=>item.candidates?.length).length,passed=result.items.filter(item=>item.status==='quality_passed').length;
  REG.status='HALCON 配准完成：'+result.items.length+' 个工件，'+found+' 个有候选，'+passed+' 个达到质量阈值。位姿单位为米，未通过结果需查看叠加后确认。';updateStageBadges();
 }catch(error){REG.status='HALCON 自动配准失败：'+error.message;}
 finally{REG.busy=false;updateRegistrationPanel();}
}
const templateInput=W('registrationTemplates');if(templateInput)templateInput.onchange=e=>readTemplateDirectory([...e.target.files]);
const registrationRun=W('runRegistration');if(registrationRun)registrationRun.onclick=()=>runAutomaticRegistration();
const registrationAuto=W('registrationAutomatic');if(registrationAuto)registrationAuto.onchange=()=>{REG.automatic=registrationAuto.checked;maybeAutomaticRegistration();};
const registrationMode=W('registrationTemplateMode');if(registrationMode)registrationMode.onchange=()=>{REG.mode=registrationMode.value;saveTemplateCache();REG.lastAttempt='';REG.zip='';REG.items=[];updateRegistrationPanel();maybeAutomaticRegistration();};
const sharedTemplate=W('registrationSharedTemplate');if(sharedTemplate)sharedTemplate.onchange=()=>{REG.sharedCategory=sharedTemplate.value;saveTemplateCache();REG.lastAttempt='';REG.zip='';REG.items=[];updateRegistrationPanel();maybeAutomaticRegistration();};
const registrationConnect=W('registrationConnect');if(registrationConnect)registrationConnect.onclick=async()=>{REG.status='正在连接本机服务…';updateRegistrationPanel();const backend=await checkInferenceBackend();REG.status=backend?'已连接本机服务。':'连接失败，请双击软件根目录的启动程序.bat。';maybeAutomaticRegistration();};
window.addEventListener('viewer-pose-edited',e=>{
 if(e.detail.manual_adjusted){REG.status=e.detail.name+' 的位姿已手动调整，配准结果包仍是原始 HALCON 结果，已禁用下载。';}
 else if(!DATA.parts.some(part=>part.manual_adjusted)){REG.status='已恢复原始配准位姿；可继续查看或下载原始配准结果。';}
 updateRegistrationPanel();
});
const registrationDownload=W('downloadRegistration');if(registrationDownload)registrationDownload.onclick=()=>{if(REG.zip&&readyCrops()&&REG.resultKey===registrationKey()&&!DATA.parts.some(part=>part.manual_adjusted))downloadCropFile({ply_base64:REG.zip,ply:REG.zipName});};

globalThis.WorkflowProject={
 capture(){return {sourcePly:WF.sourcePly,mappingReport:WF.mappingReport,boxes:activeBoxData(),items:REG.items.length?REG.items:(DATA.registration_items||[]),zip:REG.zip,crops:REG.imported?REG.projectCrops||[]:readyCrops()?WF.autoCrops:[],busy:REG.busy||WF.cropBusy||WF.inferenceBusy};},
 restore(value){
  ++WF.predictToken;++cropInput.token;WF.detFile=null;WF.detImg=null;WF.boxes=null;WF.livePrediction=null;WF.annotatedUrl='';
  WF.sourcePly=value.sourcePly;WF.mappingReport=value.mappingReport;WF.mappingName=value.mappingReport?'registration_report.json（工程导入）':'';
  WF.autoCrops=[];WF.crop=null;cropResultKey='';cropAttemptKey='';cropInput.entries=[];cropInput.selected='';cropInput.status='原始点云来自导入工程。';
  cropInput.followImage=false;cropInput.origin='project';cropInput.directory='';cropInput.autoImage=null;detectionDirectory.files=[];detectionDirectory.images=[];detectionDirectory.selected='';
  REG.zip='';REG.resultKey='';REG.lastAttempt='';REG.items=value.items||[];REG.imported=true;REG.projectCrops=value.crops||[];
  REG.automatic=false;if(W('registrationAutomatic'))W('registrationAutomatic').checked=false;
  REG.status='已导入配准工程，显示保存的位姿和点云。自动匹配已关闭；重新配准会替换导入结果。';
  showWorkflow('registration');updateStageBadges();updateRegistrationPanel();
 }
};
globalThis.WorkflowStitch={
 get backendUrl(){return WF.backendUrl;},get active(){return WF.stage==='stitch';},
 refresh(){if(WF.stage==='stitch')showWorkflow('stitch');},
 useResult(job){return loadStitchedDetection(job);}
};
globalThis.WorkflowCapture={
 get backendUrl(){return WF.backendUrl;},get active(){return WF.stage==='capture';},
 refresh(){if(WF.stage==='capture')showWorkflow('capture');}
};
globalThis.WorkflowTraining={
 get dataset(){return WF.dataset;},get backendUrl(){return WF.backendUrl;},set backendUrl(value){WF.backendUrl=value;WF.backend=null;},
 get active(){return WF.stage==='training';},
 setDataset(files){WF.dataset=files;},
 setMetrics(headers,rows){WF.headers=headers;WF.rows=rows;},
 refresh(){if(WF.stage==='training')showWorkflow('training');},
 useModel(model){WF.modelInfo=model;WF.bestName=model.name;WF.livePrediction=null;WF.boxes=null;WF.predictionStatus='';showWorkflow('detection');if(WF.detFile)runLiveInference();}
};
document.querySelectorAll('.workflow-tab').forEach(b=>b.onclick=()=>showWorkflow(b.dataset.stage));
updateStageBadges();
updateRegistrationPanel();
restoreTemplateCache();
queueMicrotask(()=>showWorkflow('detection'));
})();
