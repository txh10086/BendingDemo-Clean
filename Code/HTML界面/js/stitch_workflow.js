'use strict';
globalThis.StitchWorkflow=(()=>{
    const state={input:'',output:'',intrinsics:'',busy:false,job:null,cloud:null,viewer:null,timer:null,message:'选择采集目录，然后检查输入数据。',inspected:null,previewLimit:500000,previewBusy:false,colorMode:'surface',pointSize:2,showNormals:false,
        options:{min_depth_m:.45,max_depth_m:1.5,depth_scale:.001,voxel_mm:.3,preview_resolution_mm:.25,normal_radius_mm:3,cleanup_mode:'standard'}};
    try{Object.assign(state,JSON.parse(localStorage.getItem('stitch.settings')||'{}'));state.job=null;state.cloud=null;state.viewer=null;state.busy=false;}catch{}
    const el=id=>document.getElementById(id),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const bridge=()=>globalThis.WorkflowStitch,active=()=>bridge()?.active,refresh=()=>{if(active())bridge().refresh();};
    function save(){try{localStorage.setItem('stitch.settings',JSON.stringify({input:state.input,output:state.output,intrinsics:state.intrinsics,options:state.options}));}catch{}}
    async function api(route,payload={}){
        let response;
        try{response=await fetch(bridge().backendUrl.replace(/\/+$/,'')+route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});}catch{throw Error('无法连接本机服务，请运行“启动程序.bat”。');}
        const data=await response.json();
        if(!response.ok){const error=Error(response.status===404?'当前服务尚未支持数据拼接，请关闭旧服务并重新启动。':data.error||('HTTP '+response.status));error.code=data.code;error.status=response.status;throw error;}
        return data;
    }
    const payload=()=>({input_directory:state.input,output_directory:state.output,intrinsics_file:state.intrinsics,...state.options});
    function dispose(){state.viewer?.dispose();state.viewer=null;}
    async function choose(key){
        if(state.busy)return;state.busy=true;state.message='请在窗口中选择'+(key==='input'?'采集目录':'结果保存目录')+'…';refresh();
        try{const result=await api('/api/camera/choose-directory',{initial_directory:state[key]});if(!result.cancelled){state[key]=result.directory;if(key==='input'){state.intrinsics='';state.inspected=null;}save();state.message='已选择：'+result.directory;}else state.message='已取消选择，目录保持不变。';}catch(error){state.message=error.message;}finally{state.busy=false;refresh();}
    }
    async function inspect(){
        if(state.busy)return;state.busy=true;state.message='正在检查输入文件…';refresh();
        try{const result=await api('/api/stitch/inspect',payload());state.inspected=result;if(!state.intrinsics&&result.intrinsics_file)state.intrinsics=result.intrinsics_file;save();state.message='找到 '+result.frame_count+' 张 RGB 图；缺少配对深度 '+result.missing_depth.length+' 张。'+(state.intrinsics?' 已找到内参文件。':' 请选择内参 JSON。');}catch(error){state.message=error.message;}finally{state.busy=false;refresh();}
    }
    function running(){return ['queued','running'].includes(state.job?.state);}
    function tracking(){return running()||['restoring','unavailable'].includes(state.job?.state);}
    function schedule(){clearTimeout(state.timer);state.timer=null;if(tracking())state.timer=setTimeout(poll,1500);}
    function missingJob(error){return error.code==='stitch_job_not_found'||['拼接任务不存在','无效的拼接任务编号'].includes(error.message);}
    function forgetJob(id){
        if(state.job?.id!==id)return;
        clearTimeout(state.timer);state.timer=null;dispose();state.job=null;state.cloud=null;
        try{if(localStorage.getItem('stitch.lastJob')===id)localStorage.removeItem('stitch.lastJob');}catch{}
    }
    async function loadCloud(){
        if(state.job?.state==='completed'&&!state.cloud){state.cloud=(await api('/api/stitch/preview',{id:state.job.id,limit:state.previewLimit})).cloud;}
    }
    async function changeDensity(limit){
        if(state.previewBusy)return;
        state.previewBusy=true;refresh();
        try{const result=await api('/api/stitch/preview',{id:state.job.id,limit});state.cloud=result.cloud;state.previewLimit=limit;}
        catch(error){state.message='加载点云预览失败：'+error.message;}
        finally{state.previewBusy=false;refresh();}
    }
    async function poll(){
        if(!state.job)return;
        const requestedId=state.job.id;
        try{
            const result=await api('/api/stitch/status',{id:requestedId});
            if(state.job?.id!==requestedId)return;
            state.job=result.job;
            if(!running()){
                state.message=state.job.state==='completed'?'拼接完成，结果已保存到：'+state.job.output_directory:'拼接失败：'+state.job.error;
                await loadCloud();
            }else state.message=state.job.state==='queued'?'拼接任务等待运行。':'拼接任务正在运行，可切换标签。';
            refresh();
        }catch(error){
            if(state.job?.id!==requestedId)return;
            if(missingJob(error)){
                forgetJob(requestedId);
                state.message='上次拼接任务已不存在，已清除失效的任务记录。可以检查输入后重新开始拼接。';
            }else{
                if(tracking()){
                    state.job={...state.job,state:'unavailable'};
                    state.message=error.message+'；暂时无法确认任务状态，正在重试。';
                }else state.message=error.message;
            }
            refresh();
        }finally{if(state.job?.id===requestedId)schedule();}
    }
    async function start(){
        if(state.busy||tracking())return;
        state.busy=true;state.message='正在检查参数并启动拼接…';refresh();
        try{const result=await api('/api/stitch/start',payload());state.job=result.job;state.cloud=null;try{localStorage.setItem('stitch.lastJob',state.job.id);}catch{}state.message='拼接任务已启动，可切换标签，任务会继续运行。';schedule();}catch(error){state.message=error.message;}finally{state.busy=false;refresh();}
    }
    function fileUrl(name,download=false){return bridge().backendUrl.replace(/\/+$/,'')+'/api/stitch/files/'+state.job.id+'/'+name+(download?'?download=1':'');}
    function render(){
        const disabled=state.busy||tracking()?'disabled':'';
        const directory=(key,label)=>'<div class="capture-directory" style="margin-bottom:12px"><label for="stitch'+key+'">'+label+'</label><input id="stitch'+key+'" value="'+esc(state[key])+'" '+disabled+' placeholder="'+(key==='input'?'选择包含 color/depth 的目录':'留空自动创建新的结果目录')+'"><button data-stitch-folder="'+key+'" '+disabled+'>选择文件夹…</button></div>';
        const options=Object.entries({min_depth_m:'最小深度（m）',max_depth_m:'最大深度（m）',depth_scale:'深度转米系数',voxel_mm:'融合体素（mm）',preview_resolution_mm:'2D 分辨率（mm/像素）',normal_radius_mm:'法向量半径（mm）'}).map(([key,label])=>'<label>'+label+' <input data-stitch-option="'+key+'" type="number" step="any" value="'+esc(state.options[key])+'" '+disabled+'></label>').join('');
        const job=state.job,done=job?.state==='completed';
        const quality=job?.quality;
        const qualityText=quality?'<p class="small">清理：'+(quality.cleanup_mode==='enhanced'?'增强':'标准')+'；融合后过滤 '+Number(quality.removed_points).toLocaleString()+' 点，其中游离碎片 '+Number(quality.detached_fragment_points).toLocaleString()+' 点；保留 '+Number(quality.kept_components||0)+' 个连通片。'+(quality.overlap_rmse_mm_max!=null?'相邻帧重叠区域 RMSE '+Number(quality.overlap_rmse_mm_min).toFixed(2)+'～'+Number(quality.overlap_rmse_mm_max).toFixed(2)+' mm（仍可能有局部错层）。':'')+'</p>':'';
        return '<h2>数据拼接</h2><p>使用成对的 RGB-D 图像估计相机位姿，融合点云并生成 2D 正交拼接图。场景应保持静止，相邻视角需要足够重叠。</p>'+
            '<section class="flow-card"><h3>输入与保存目录</h3>'+directory('input','采集目录')+directory('output','保存目录')+'<div class="flow-actions"><label class="filebutton">选择内参 JSON<input id="stitchIntrinsicsFile" type="file" accept=".json" hidden '+disabled+'></label><button id="stitchInspect" '+disabled+'>检查输入数据</button></div><p class="small capture-path">内参：'+esc(state.intrinsics||'自动查找目录内 intri_param.json，或手动选择')+'</p><div class="capture-message" role="status">'+esc(state.message)+'</div></section>'+
            '<section class="flow-card"><h3>拼接参数</h3><div class="flow-actions stitch-options">'+options+'</div><div class="flow-actions" style="margin-top:12px"><label class="stitch-cleanup-label">噪点清理 <select id="stitchCleanup" '+disabled+'><option value="standard" '+(state.options.cleanup_mode!=='enhanced'?'selected':'')+'>标准（保留更多细小结构）</option><option value="enhanced" '+(state.options.cleanup_mode==='enhanced'?'selected':'')+'>增强（过滤游离碎片）</option></select></label><button id="stitchCleanPreset" '+disabled+'>使用增强清理推荐参数</button></div><button id="stitchStart" style="margin-top:12px" class="capture-primary" '+disabled+'>'+(state.job?.state==='restoring'?'正在确认任务…':state.job?.state==='unavailable'?'等待服务连接…':running()?'正在拼接…':'开始拼接 2D 图和点云')+'</button></section>'+
            (job?'<section class="flow-card"><h3>任务状态：'+esc(({queued:'等待运行',running:'正在拼接',restoring:'正在确认任务',unavailable:'暂时无法确认',completed:'已完成',failed:'失败'})[job.state]||job.state)+'</h3><p class="small capture-path">保存目录：'+esc(job.output_directory)+'</p>'+qualityText+'<pre class="cmd stitch-log">'+esc(job.log||'正在准备拼接…')+'</pre></section>':'')+
            (done?'<section class="flow-card"><h3>2D 拼接图</h3><div class="flow-actions"><button id="stitchDetect" class="capture-primary">使用此结果进行 2D 检测</button></div><p class="small">原始 2D 图、完整点云和映射报告已保存；进入检测时会自动关联，加载模型后直接识别。</p><a href="'+esc(fileUrl('fused_preview.png'))+'" target="_blank" rel="noopener"><img class="stitch-image" alt="2D 正交拼接图" src="'+esc(fileUrl('fused_preview.png'))+'"></a><p class="small">'+job.image_width+' × '+job.image_height+' 像素；点击图片可打开完整原图。</p></section><section class="flow-card"><h3>拼接点云</h3><div class="flow-actions"><label>预览密度 <select id="stitchDensity" '+(state.previewBusy?'disabled':'')+'>'+[[60000,'快速 · 6万点'],[500000,'精细 · 50万点'],[1000000,'高密度 · 100万点']].map(([value,label])=>'<option value="'+value+'" '+(value===state.previewLimit?'selected':'')+'>'+label+'</option>').join('')+'</select></label><label>着色 <select id="stitchColor"><option value="surface" '+(state.colorMode==='surface'?'selected':'')+'>表面明暗</option><option value="normals" '+(state.colorMode==='normals'?'selected':'')+'>法向量方向</option></select></label><label>点大小 <input id="stitchPointSize" type="range" min="1" max="5" step="0.5" value="'+state.pointSize+'"></label><label><input id="stitchShowNormals" type="checkbox" '+(state.showNormals?'checked':'')+'> 显示法向量</label><button id="stitchResetView">重置视角</button></div><canvas id="stitchCanvas" aria-label="拼接点云，可拖动旋转与滚轮缩放"></canvas><p id="stitchViewerError" role="status"></p><p class="small">完整点云 '+Number(job.point_count).toLocaleString()+' 点，当前预览 '+Number(state.cloud?.preview_points||state.cloud?.points?.length||0).toLocaleString()+' 点。'+(state.previewBusy?'正在加载预览… ':'')+'表面明暗用于观察形状，法向量颜色表示方向。预览密度与点大小只影响显示，保存的 PLY 保留完整 XYZ、法向量与曲率，坐标单位 m。</p></section><section class="flow-card"><h3>已保存的结果文件</h3><div class="flow-actions">'+['estimated_poses.csv','fused_cloud.ply','fused_preview.png','mech_stitch.log','registration_report.json'].map(name=>'<a class="filebutton" href="'+esc(fileUrl(name,true))+'" download="'+name+'">'+name+'</a>').join('')+'</div><p class="small">上述五个文件已自动保存到结果目录；已有拼接结果的目录不会被覆盖。</p></section>':'');
    }
    function bind(){
        for(const key of ['input','output'])el('stitch'+key).oninput=e=>{state[key]=e.target.value;if(key==='input'){state.intrinsics='';state.inspected=null;}save();};
        document.querySelectorAll('[data-stitch-folder]').forEach(button=>button.onclick=()=>choose(button.dataset.stitchFolder));
        document.querySelectorAll('[data-stitch-option]').forEach(input=>input.oninput=()=>{state.options[input.dataset.stitchOption]=Number(input.value);save();});
        el('stitchInspect').onclick=inspect;el('stitchStart').onclick=start;
        el('stitchCleanup').onchange=e=>{state.options.cleanup_mode=e.target.value;save();};
        el('stitchCleanPreset').onclick=()=>{Object.assign(state.options,{cleanup_mode:'enhanced',voxel_mm:.4,normal_radius_mm:3});save();refresh();};
        el('stitchIntrinsicsFile').onchange=async e=>{const file=e.target.files[0];if(!file)return;try{const result=await api('/api/stitch/intrinsics',{content:await file.text()});state.intrinsics=result.intrinsics_file;save();state.message='已加载内参：'+file.name;}catch(error){state.message=error.message;}refresh();};
        if(el('stitchDetect'))el('stitchDetect').onclick=()=>bridge().useResult(state.job);
        if(el('stitchDensity'))el('stitchDensity').onchange=e=>changeDensity(Number(e.target.value));
        if(el('stitchColor'))el('stitchColor').onchange=e=>{state.colorMode=e.target.value;refresh();};
        if(el('stitchPointSize'))el('stitchPointSize').oninput=e=>{state.pointSize=Number(e.target.value);if(state.viewer)state.viewer.setPointSize(state.pointSize);};
        if(state.cloud&&el('stitchCanvas')){try{state.viewer=new StitchCloudViewer(el('stitchCanvas'),state.cloud,{colorMode:state.colorMode,showNormals:state.showNormals,pointSize:state.pointSize,roundPoints:true});el('stitchShowNormals').onchange=e=>{state.showNormals=e.target.checked;state.viewer.setNormals(e.target.checked);};el('stitchResetView').onclick=()=>state.viewer.reset();}catch(error){el('stitchViewerError').textContent='点云预览失败：'+error.message+'；完整 PLY 已保存。';}}
        if(!state.restored){state.restored=true;try{const id=localStorage.getItem('stitch.lastJob');if(id){state.job={id,state:'restoring'};state.message='正在确认上次拼接任务是否仍然存在…';refresh();poll();}}catch{}}
    }
    return {render,bind,dispose};
})();
