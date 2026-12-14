/* Live local Ultralytics training UI. Training state lives in the service, not in a tab. */
'use strict';
globalThis.TrainingWorkflow=(()=>{
    const W=id=>document.getElementById(id),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const terminal=new Set(['completed','failed','cancelled']);
    const state={job:null,jobs:[],restoreId:null,connected:false,busy:false,message:'',polling:false,timer:null,initialized:false,images:{},imageJob:'',files:[],yaml:'',
        options:{dataset_mode:'path',data_path:'',model:'',epochs:100,imgsz:640,batch:8,device:'auto',patience:120,lr0:.01,seed:42},weights:null,
        continueOptions:{checkpoint:'last.pt',additional_epochs:1,patience:0,lr0:.001}};
    const labels={starting:'正在启动',running:'正在训练',validating:'正在完成最终验证',completed:'训练完成',failed:'训练失败',cancelled:'已停止'};
    function remember(job){try{localStorage.setItem('viewer-training-job',JSON.stringify({id:job?.id,url:WorkflowTraining.backendUrl}));}catch{}}
    async function api(route,payload={}){
        const response=await fetch(WorkflowTraining.backendUrl.replace(/\/+$/,'')+route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
        const result=await response.json();if(!response.ok)throw Error(result.error||'HTTP '+response.status);return result;
    }
    async function health(){
        const response=await fetch(WorkflowTraining.backendUrl.replace(/\/+$/,'')+'/api/health',{cache:'no-store',signal:AbortSignal.timeout(15000)});
        if(!response.ok)throw Error('服务连接失败：HTTP '+response.status);
        const result=await response.json();
        if(result.settings&&!state.options.model)state.options.model=result.settings.default_model||'';
        if(!result.capabilities?.includes('train'))throw Error('当前是旧版服务，尚无训练接口。请停止旧服务，双击软件根目录的启动程序.bat。');
        state.connected=true;return result;
    }
    function schedulePoll(){clearTimeout(state.timer);state.timer=setTimeout(()=>poll(),2500);}
    function accept(job){
        if(!job)return;
        if(state.job?.id!==job.id){state.images={};state.imageJob='';}
        if(state.job?.id!==job.id||state.job&&!terminal.has(state.job.state)&&terminal.has(job.state))state.continueOptions={checkpoint:job.last_available?'last.pt':'best.pt',additional_epochs:Math.max(1,job.config.epochs-(job.completed_epochs||0)),patience:0,lr0:Math.min(job.config.lr0||.01,.001)};
        state.job=job;remember(job);
        const summary={id:job.id,state:job.state,completed_epochs:job.completed_epochs,epochs:job.config.epochs,early_stopped:job.early_stopped};
        state.jobs=[summary,...state.jobs.filter(item=>item.id!==job.id)];
        WorkflowTraining.setMetrics(job.headers||[],job.rows||[]);
    }
    function refresh(){
        if(!WorkflowTraining.active)return;
        const active=document.activeElement;
        const focused=active?.id&&['INPUT','SELECT','TEXTAREA'].includes(active.tagName)?{id:active.id,value:active.value,start:active.selectionStart,end:active.selectionEnd}:null;
        const scroll=W('flowView')?.scrollTop;
        WorkflowTraining.refresh();
        if(focused){
            const next=W(focused.id);
            if(next&&!next.disabled&&!next.matches?.(':disabled')){
                next.value=focused.value;next.focus?.({preventScroll:true});
                if(focused.start!=null)try{next.setSelectionRange(focused.start,focused.end);}catch{}
            }
        }
        if(Number.isFinite(scroll)&&W('flowView'))W('flowView').scrollTop=scroll;
    }
    async function poll(){
        if(state.polling)return;state.polling=true;
        const requestedId=state.job?.id||state.restoreId;
        try{
            const result=await api('/api/train/status',{id:requestedId});
            if(requestedId&&state.job&&state.job.id!==requestedId)return;
            accept(result.job);state.connected=true;
            if(state.job&&terminal.has(state.job.state))await loadImages();
            refresh();
        }catch(error){state.message='训练状态读取失败：'+error.message;refresh();}
        finally{state.polling=false;if(state.job&&!terminal.has(state.job.state))schedulePoll();}
    }
    async function connect(){
        state.busy=true;state.message='正在连接本机训练服务…';refresh();
        try{
            const result=await health();state.message='已连接训练服务 · '+result.device;
            const latest=await api('/api/train/status');accept(latest.job);
            if(result.capabilities.includes('train_continue')){try{const list=await api('/api/train/list');if(list?.jobs)state.jobs=list.jobs;}catch{}}
            if(state.job){if(terminal.has(state.job.state))await loadImages();else schedulePoll();}
        }catch(error){state.connected=false;state.message=error.message;}
        finally{state.busy=false;refresh();}
    }
    async function selectJob(id){
        if(state.busy||!id)return;
        clearTimeout(state.timer);state.busy=true;
        try{const result=await api('/api/train/status',{id});accept(result.job);state.restoreId=id;if(terminal.has(state.job.state))await loadImages();else schedulePoll();state.message='已打开训练任务 '+id+'。';}
        catch(error){state.message='读取训练任务失败：'+error.message;}
        finally{state.busy=false;refresh();}
    }
    function datasetFiles(){return state.files.length?state.files:WorkflowTraining.dataset;}
    function relativeFiles(){
        const files=datasetFiles().filter(file=>/\.(jpg|jpeg|png|bmp|webp|tiff?|txt|ya?ml)$/i.test(file.name));
        const allHaveRoot=files.every(file=>file.webkitRelativePath?.includes('/'));
        const paths=files.map(file=>({file,path:allHaveRoot?file.webkitRelativePath.split('/').slice(1).join('/'):file.webkitRelativePath||file.name}));
        return paths;
    }
    function yamlPaths(){return relativeFiles().filter(entry=>/\.ya?ml$/i.test(entry.path)).map(entry=>entry.path);}
    async function base64(file){
        const bytes=new Uint8Array(await file.arrayBuffer());let result='';for(let i=0;i<bytes.length;i+=32768)result+=String.fromCharCode(...bytes.subarray(i,i+32768));return btoa(result);
    }
    async function start(){
        if(state.busy||state.job&&!terminal.has(state.job.state))return;
        captureForm();state.busy=true;state.message='正在检查训练输入…';refresh();let started=false;
        try{
            await health();const payload={...state.options};
            if(payload.dataset_mode==='upload'){
                const entries=relativeFiles();if(!entries.length)throw Error('请先选择包含 images、labels、data.yaml 的数据集目录。');
                if(entries.reduce((s,e)=>s+e.file.size,0)>500*1024**2)throw Error('目录超过 500 MB，请使用 data.yaml 本机路径方式。');
                payload.yaml_path=state.yaml||yamlPaths().find(name=>/(^|\/)data\.ya?ml$/i.test(name))||yamlPaths()[0];
                if(!payload.yaml_path)throw Error('所选目录没有 data.yaml，请先划分数据集并添加类别配置。');
                payload.files=[];
                for(let i=0;i<entries.length;i++){state.message='正在准备数据集 '+(i+1)+' / '+entries.length;refresh();payload.files.push({path:entries[i].path,data:await base64(entries[i].file)});}
            }
            if(state.weights)payload.weights_base64=await base64(state.weights);
            const result=await api('/api/train/start',payload);accept(result.job);started=true;state.message='训练已启动，可以切换页面；此页会自动更新进度。';schedulePoll();
        }catch(error){state.message='无法启动训练：'+error.message;}
        finally{state.busy=false;refresh();if(started&&WorkflowTraining.active)W('trainingResultPanel')?.scrollIntoView?.({block:'nearest',behavior:'smooth'});}
    }
    async function cancel(){
        if(!state.job||state.busy)return;state.busy=true;
        try{const result=await api('/api/train/cancel',{id:state.job.id});accept(result.job);state.message=state.job.stop_requested?'已请求停止，将在当前轮结束后保存权重；停止后可点击“继续训练（新阶段）”。':'已停止训练；可在下方选择 last.pt，点击“继续训练（新阶段）”。';if(!terminal.has(state.job.state))schedulePoll();}
        catch(error){state.message='停止失败：'+error.message;}
        finally{state.busy=false;refresh();}
    }
    async function continueTraining(){
        if(state.busy||!state.job||!terminal.has(state.job.state))return;
        const parentId=state.job.id;state.busy=true;state.message='正在基于原权重创建新训练阶段…';refresh();
        try{
            const response=await health();
            if(!response.capabilities.includes('train_continue'))throw Error('服务还不支持继续训练，请停止旧服务并重新运行软件根目录的启动程序.bat。');
            const result=await api('/api/train/continue',{id:parentId,...state.continueOptions});
            accept(result.job);state.message='继续训练已启动：使用原权重开启新阶段，原结果完整保留。';schedulePoll();
        }catch(error){state.message='继续训练失败：'+error.message;}
        finally{state.busy=false;refresh();}
    }
    async function artifact(name){return api('/api/train/artifact',{id:state.job.id,name});}
    async function download(name){
        try{
            state.message='正在准备下载 '+name;refresh();const result=await artifact(name),raw=atob(result.data_base64),bytes=Uint8Array.from(raw,c=>c.charCodeAt(0));
            const url=URL.createObjectURL(new Blob([bytes])),link=document.createElement('a');link.href=url;link.download=name==='results.zip'?'training_'+state.job.id+'.zip':name;document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
            state.message='已下载 '+name;
        }catch(error){state.message='下载失败：'+error.message;}refresh();
    }
    async function loadImages(){
        if(state.imageJob===state.job.id)return;
        const id=state.job.id,images={};
        for(const name of state.job.artifacts.filter(name=>/\.(png|jpg)$/i.test(name))){try{const result=await artifact(name);images[name]='data:image/'+(name.endsWith('.jpg')?'jpeg':'png')+';base64,'+result.data_base64;}catch{}}
        if(state.job.id===id){state.images=images;state.imageJob=id;}
    }
    async function useBest(){
        if(!state.job)return;state.busy=true;state.message='正在加载训练出的最佳权重…';refresh();
        try{const result=await api('/api/train/use',{id:state.job.id});state.message='最佳权重已用于检测。';WorkflowTraining.useModel(result.model);}
        catch(error){state.message='权重加载失败：'+error.message;}
        finally{state.busy=false;refresh();}
    }
    function metricChart(rows,keys,title){
        if(!rows.length||!keys.length)return '';
        const vals=rows.flatMap(r=>keys.map(k=>Number(r[k]))).filter(Number.isFinite);if(!vals.length)return '';
        const lo=Math.min(0,...vals),hi=Math.max(...vals,lo+.001),colors=['#5bc8ff','#5ce0a0','#ffc56a','#cf92ff','#ff7777','#8bafff'];
        let paths='',legend='';
        keys.forEach((key,j)=>{const pts=[];rows.forEach((row,i)=>{const v=Number(row[key]);if(Number.isFinite(v))pts.push((55+i*810/Math.max(1,rows.length-1))+','+(35+(hi-v)*175/(hi-lo)));});paths+='<polyline fill="none" stroke="'+colors[j%6]+'" stroke-width="2" points="'+pts.join(' ')+'"/>';legend+='<span style="color:'+colors[j%6]+'">● '+esc(key)+'</span> ';});
        return '<section class="flow-card"><h3>'+title+'</h3><div class="small">'+legend+'</div><svg class="chart" viewBox="0 0 900 250"><path class="chart-grid" fill="none" d="M55 35V210H865"/><text x="5" y="40">'+hi.toFixed(3)+'</text><text x="5" y="210">'+lo.toFixed(3)+'</text>'+paths+'<text x="55" y="239">Epoch 1</text><text x="800" y="239">'+rows.length+'</text></svg></section>';
    }
    function input(id,label,value,type='number',extra=''){return '<label class="small">'+label+' <input id="'+id+'" type="'+type+'" value="'+esc(value)+'" '+extra+'></label>';}
    function continuationPanel(job){
        if(!job)return '';
        let html='';
        if(job.continuation){const prior=job.continuation.prior_total_epochs||0;html+='<section class="flow-card"><h3>继续训练 · 新阶段</h3><div class="hint">'+esc(job.continuation.checkpoint)+' 权重来自任务 '+esc(job.continuation.parent_id)+'；优化器和学习率调度重新初始化，原结果保留。</div><div class="status">此前已训练 '+prior+' 轮；本阶段 '+job.completed_epochs+' / '+job.config.epochs+' 轮；累计训练量 '+(prior+job.completed_epochs)+' / '+(prior+job.config.epochs)+' 轮。</div></section>';}
        if(!terminal.has(job.state)||!job.last_available&&!job.best_available)return html;
        const o=state.continueOptions;
        return html+'<section class="flow-card" id="trainingContinuation"><h3>基于当前权重继续训练</h3><p class="small">早停属于正常结束。完成后的权重通常已清除优化器状态；此功能沿用数据集、图像尺寸、Batch 和设备，在新目录启动额外轮数，不覆盖原结果。</p><fieldset '+(state.busy?'disabled':'')+' style="border:0;padding:0"><div class="flow-actions"><label class="small">起始权重 <select id="continueCheckpoint" style="width:auto"><option value="last.pt" '+(o.checkpoint==='last.pt'?'selected':'')+' '+(!job.last_available?'disabled':'')+'>last.pt（末轮）</option><option value="best.pt" '+(o.checkpoint==='best.pt'?'selected':'')+' '+(!job.best_available?'disabled':'')+'>best.pt（最佳轮）</option></select></label>'+input('continueEpochs','额外训练轮数',o.additional_epochs,'number','min="1" max="10000" style="width:90px"')+input('continuePatience','早停 patience（0 关闭）',o.patience,'number','min="0" max="10000" style="width:85px"')+input('continueLr','新阶段学习率',o.lr0,'number','min="0.00000001" max="1" step="0.0001" style="width:95px"')+'<button id="continueTraining">继续训练（新阶段）</button></div></fieldset><div class="hint">默认额外轮数为“原目标 − 已完成”，至少 1 轮；默认 patience=0，以免再次因早停提前结束。新阶段 Epoch 从 1 开始。</div></section>';
    }
    function render(history){
        const job=state.job,running=job&&!terminal.has(job.state),o=state.options,paths=yamlPaths();
        if(!paths.includes(state.yaml))state.yaml=paths.find(p=>/(^|\/)data\.ya?ml$/i.test(p))||paths[0]||'';
        const disabled=state.busy||running?'disabled':'',rows=job?.rows||[],headers=job?.headers||[];
        const images=Object.entries(state.images).map(([name,url])=>'<figure class="flow-card"><figcaption>'+esc(name)+'</figcaption><img class="training-result-image" src="'+url+'" alt="'+esc(name)+'"></figure>').join('');
        const charts=metricChart(rows,headers.filter(k=>/loss/i.test(k)),'训练 / 验证损失')+metricChart(rows,headers.filter(k=>/precision|recall|mAP/i.test(k)),'Precision / Recall / mAP');
        const last=rows.at(-1),metricKeys=headers.filter(k=>/precision|recall|mAP/i.test(k));
        const jobSelector=state.jobs.length?'<div class="flow-actions" style="margin-top:10px"><label class="small" for="trainingJobSelect">查看 / 继续历史任务</label><select id="trainingJobSelect" style="flex:1" '+(state.busy?'disabled':'')+'>'+state.jobs.map(item=>'<option value="'+esc(item.id)+'" '+(item.id===job?.id?'selected':'')+'>'+esc(item.id)+' · '+item.completed_epochs+' / '+item.epochs+' 轮 · '+esc(item.early_stopped?'正常早停':labels[item.state]||item.state)+'</option>').join('')+'</select></div>':'';
        return '<h2>模型训练</h2><p>在本机启动 YOLO 目标检测训练，自动展示进度、日志、损失曲线、验证指标和结果图片。原始数据不覆盖。</p>'+ 
            '<section class="flow-card"><h3>本机训练服务</h3><div class="flow-actions">'+input('trainBackendUrl','地址',WorkflowTraining.backendUrl,'text','style="width:230px"')+'<button id="connectTraining" '+(state.busy?'disabled':'')+'>连接 / 恢复最近任务</button></div><div class="cmd" style="margin-top:8px">双击软件根目录的“启动程序.bat”；服务地址由 portable_config.json 配置。</div><div id="trainingMessage" class="status" role="status">'+esc(state.message||'首次使用请启动新版服务，再连接。')+'</div>'+jobSelector+'</section>'+ 
            '<section class="flow-card" id="trainingForm"><h3>训练输入与参数</h3><fieldset '+disabled+' style="border:0;padding:0"><div class="flow-actions training-dataset-row"><label class="small">数据集输入 <select id="trainDatasetMode" style="width:auto"><option value="path" '+(o.dataset_mode==='path'?'selected':'')+'>本机 data.yaml 路径</option><option value="upload" '+(o.dataset_mode==='upload'?'selected':'')+'>选择目录 / 复用数据集页</option></select></label>'+
            (o.dataset_mode==='path'?'<label class="small training-dataset-path" for="trainDataPath">data.yaml 完整路径 <input id="trainDataPath" type="text" value="'+esc(o.data_path)+'"></label></div>':'</div><div class="flow-actions" style="margin-top:10px"><label class="filebutton">选择 YOLO 数据集目录<input id="trainDatasetFolder" type="file" webkitdirectory directory multiple hidden></label><span class="small">'+datasetFiles().length+' 个文件；也可复用“数据集”页的目录</span><select id="trainYaml" style="width:auto">'+paths.map(p=>'<option '+(p===state.yaml?'selected':'')+'>'+esc(p)+'</option>').join('')+'</select></div><div class="hint">需要已划分的 images/train、images/val 和对应 labels、data.yaml；上传超过 500 MB 时请用本机路径。</div>')+
            '<div class="flow-actions" style="margin-top:10px">'+input('trainModel','初始模型',o.model,'text','style="width:300px"')+'<label class="filebutton">选择初始 .pt<input id="trainInitialWeights" type="file" accept=".pt" hidden></label><span class="small">'+esc(state.weights?.name||'默认使用本机 YOLO26n 权重')+'</span></div>'+
            '<div class="flow-actions" style="margin-top:10px">'+input('trainEpochs','轮数',o.epochs,'number','min="1" max="10000" style="width:85px"')+input('trainImgsz','图像尺寸',o.imgsz,'number','min="32" max="4096" step="32" style="width:85px"')+input('trainBatch','Batch',o.batch,'number','min="1" max="512" style="width:75px"')+'<label class="small">设备 <select id="trainDevice" style="width:auto">'+[['auto','自动 CUDA / CPU'],['0','GPU 0'],['cpu','CPU']].map(([value,label])=>'<option value="'+value+'" '+(o.device===value?'selected':'')+'>'+label+'</option>').join('')+'</select></label>'+input('trainPatience','早停 patience',o.patience,'number','min="0" max="10000" style="width:75px"')+input('trainLr','初始学习率',o.lr0,'number','min="0.00000001" max="1" step="0.001" style="width:90px"')+input('trainSeed','随机种子',o.seed,'number','min="0" style="width:85px"')+'</div></fieldset><div class="flow-actions" style="margin-top:14px"><button id="startTraining" '+disabled+'>一键开始训练</button><button id="cancelTraining" '+(!running||state.busy||job?.stop_requested?'disabled':'')+'>停止训练</button><button id="refreshTraining">刷新任务状态</button></div><div class="hint">训练在独立进程执行，后台保留；关闭页面不会停止。输出保存在 配置的输出目录；具体路径见下方任务结果。停止任务将保留已保存文件。</div></section>'+
            (job?'<section id="trainingResultPanel" class="flow-card"><h3>'+esc(job.stop_requested?'正在停止并保存':job.early_stopped?'已早停（正常完成）':labels[job.state]||job.state)+'</h3>'+(job.finish_reason?'<div class="status">'+esc(job.finish_reason)+'</div>':'')+'<progress max="'+job.config.epochs+'" value="'+(job.completed_epochs||0)+'" style="width:100%"></progress><div class="flow-grid"><div class="flow-stat"><span>已完成 Epoch</span><b>'+job.completed_epochs+' / '+job.config.epochs+'</b></div>'+metricKeys.map(k=>'<div class="flow-stat"><span>'+esc(k)+'</span><b>'+(last?Number(last[k]).toFixed(4):'—')+'</b></div>').join('')+'</div><div class="hint">输出目录：'+esc(job.output)+'</div>'+(job.error?'<div class="status">'+esc(job.error)+'</div>':'')+'<div class="flow-actions" style="margin-top:10px"><button id="useTrainingBest" '+(job.state!=='completed'||!job.best_available||state.busy?'disabled':'')+'>最佳权重用于 2D 检测</button><button data-training-download="best.pt" '+(!terminal.has(job.state)||!job.best_available?'disabled':'')+'>下载 best.pt</button><button data-training-download="results.zip" '+(!terminal.has(job.state)?'disabled':'')+'>下载全部训练结果</button></div><pre id="liveTrainingLog" class="cmd" style="max-height:260px;overflow:auto">'+esc(job.log||'等待训练进程输出…')+'</pre></section>'+continuationPanel(job)+charts+(images?'<h3>训练与验证结果图</h3><div class="training-images">'+images+'</div>':''):'')+
            '<details class="flow-card" '+(!job?'open':'')+'><summary>读取已有训练结果（离线）</summary>'+history.replace(/^<h2>[\s\S]*?<\/p>/,'')+'</details>';
    }
    const fields={trainDataPath:'data_path',trainModel:'model',trainEpochs:'epochs',trainImgsz:'imgsz',trainBatch:'batch',trainDevice:'device',trainPatience:'patience',trainLr:'lr0',trainSeed:'seed'};
    function captureForm(){for(const [id,key] of Object.entries(fields)){const node=W(id);if(node)state.options[key]=node.type==='number'?Number(node.value):node.value.trim();}}
    function bind(){
        for(const id of Object.keys(fields)){const node=W(id);if(node)node.oninput=captureForm;}
        W('trainBackendUrl').onchange=e=>{WorkflowTraining.backendUrl=e.target.value.trim();state.connected=false;state.job=null;state.images={};clearTimeout(state.timer);};
        W('trainDatasetMode').onchange=e=>{captureForm();state.options.dataset_mode=e.target.value;WorkflowTraining.refresh();};
        const folder=W('trainDatasetFolder');if(folder)folder.onchange=e=>{state.files=[...e.target.files];WorkflowTraining.setDataset(state.files);WorkflowTraining.refresh();};
        const yaml=W('trainYaml');if(yaml)yaml.onchange=e=>{state.yaml=e.target.value;};
        W('trainInitialWeights').onchange=e=>{state.weights=e.target.files[0]||null;WorkflowTraining.refresh();};
        W('connectTraining').onclick=connect;W('startTraining').onclick=start;W('cancelTraining').onclick=cancel;W('refreshTraining').onclick=poll;
        const use=W('useTrainingBest');if(use)use.onclick=useBest;
        const jobSelect=W('trainingJobSelect');if(jobSelect)jobSelect.onchange=()=>selectJob(jobSelect.value);
        for(const [id,key] of [['continueEpochs','additional_epochs'],['continuePatience','patience'],['continueLr','lr0']]){const node=W(id);if(node)node.oninput=()=>{state.continueOptions[key]=Number(node.value);};}
        const checkpoint=W('continueCheckpoint');if(checkpoint)checkpoint.onchange=()=>{state.continueOptions.checkpoint=checkpoint.value;};
        const continuation=W('continueTraining');if(continuation)continuation.onclick=continueTraining;
        document.querySelectorAll('[data-training-download]').forEach(button=>button.onclick=()=>download(button.dataset.trainingDownload));
        const log=W('liveTrainingLog');if(log)log.scrollTop=log.scrollHeight;
        if(!state.initialized){state.initialized=true;try{const saved=JSON.parse(localStorage.getItem('viewer-training-job')||'null');if(saved?.url===WorkflowTraining.backendUrl&&saved?.id){state.restoreId=saved.id;poll();}}catch{}}
    }
    return {render,bind};
})();
