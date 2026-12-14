/* Local Mech-Eye acquisition and independent WebGL preview. */
'use strict';
globalThis.CameraCapture = (() => {
    let savedDirectory='';
    try{savedDirectory=globalThis.localStorage?.getItem('camera.saveDirectory')||'';}catch{}
    const state = {busy:false, connected:false, layoutReady:false, camera:null, devices:[], ip:'', saveDirectory:savedDirectory, directoryMessage:'', message:'搜索相机，或输入相机 IP 后连接。', products:{}, viewer:null, initialized:false};
    const el = id => document.getElementById(id);
    const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const bridge = () => globalThis.WorkflowCapture;
    const refresh = () => { if(bridge()?.active) bridge().refresh(); };
    const base = () => bridge().backendUrl.replace(/\/+$/, '');
    const url = path => base() + path;
    const number = value => Number(value).toLocaleString('zh-CN', {maximumFractionDigits:2});
    function dispose(){state.viewer?.dispose();state.viewer=null;}
    async function api(action, payload={}){
        let response;
        try {response=await fetch(base()+'/api/camera/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});}
        catch {throw Error('无法连接本机服务，请双击软件根目录的“启动程序.bat”。');}
        if(response.status===404)throw Error('当前服务不支持数据采集，请关闭旧服务后重新运行“启动程序.bat”。');
        const data=await response.json();
        if(!response.ok)throw Error(action==='choose-directory'&&data.error==='未知相机操作'?'当前服务尚未支持选择文件夹，请关闭旧服务后重新运行“启动程序.bat”。':data.error||('HTTP '+response.status));
        return data;
    }
    async function run(action, payload={}){
        if(state.busy)return;
        state.busy=true;
        state.message=({discover:'正在搜索相机…',connect:'正在连接相机…',disconnect:'正在断开相机…',capture:'正在采集，请保持相机和工件静止…',status:'正在查询相机状态…','choose-directory':'请在弹出的窗口中选择保存文件夹…'})[action];
        if(action==='choose-directory')state.directoryMessage=state.message;
        refresh();
        try{
            if(action==='capture'){
                if(!state.layoutReady)throw Error('当前服务尚未支持新的保存格式，请关闭旧服务后重新运行“启动程序.bat”。');
                payload={...payload,save_directory:state.saveDirectory.trim()};
            }
            const data=await api(action,payload);
            if(action==='choose-directory'){
                if(!data.cancelled&&data.directory){setDirectory(data.directory);state.message='已选择保存目录：'+state.saveDirectory;}
                else state.message='已取消选择，保存目录保持不变。';
                state.directoryMessage=state.message;
                return;
            }
            state.connected=data.connected;state.camera=data.camera;
            state.layoutReady=data.capture_layout_version>=2;
            if(!state.saveDirectory&&data.default_save_directory)state.saveDirectory=data.default_save_directory;
            if(!state.layoutReady)throw Error('当前服务尚未支持新的保存格式，请关闭旧服务后重新运行“启动程序.bat”。');
            if(data.devices){state.devices=data.devices;if(!state.ip&&data.devices.length)state.ip=data.devices[0].ip_address;}
            if(action==='capture'){
                // Each card retains its own capture time when acquiring individually.
                if(payload.kind==='all')state.products={};
                for(const [key,product] of Object.entries(data.products))state.products[key]={...product,time:data.time,directory:data.directory,id:data.id};
                state.message=(data.errors?.length?'采集部分失败：'+data.errors.join('；'):'采集完成，数据已保存。')+' 编号：'+String(data.index).padStart(5,'0')+'；保存目录：'+data.directory;
            }else if(action==='discover')state.message=data.devices.length?'找到 '+data.devices.length+' 台相机，请选择后连接。':'未发现相机，请检查网线、电源和网段，或直接输入 IP 连接。';
            else state.message=state.connected?'相机已连接：'+state.camera.ip_address:'相机未连接。';
        }catch(error){
            state.message=error.message;
            if(action==='choose-directory')state.directoryMessage=state.message;
            // Reconcile after capture/connection errors, including a physical disconnect.
            if(action!=='status'&&action!=='choose-directory'){
                try{const status=await api('status');state.connected=status.connected;state.camera=status.camera;}catch{}
            }
        }finally{state.busy=false;refresh();}
    }
    function setDirectory(value){state.saveDirectory=value;try{globalThis.localStorage?.setItem('camera.saveDirectory',value);}catch{}}
    function download(path,name){const a=document.createElement('a');a.href=url(path)+'?filename='+encodeURIComponent(name);a.download=name;document.body.appendChild(a);a.click();a.remove();}
    const stamp = product => '<p class="small">采集时间：'+esc(new Date(product.time).toLocaleString())+'</p>'+(product.path?'<p class="small capture-path">已保存：'+esc(product.path)+'</p>':'');
    function imageCard(key,title){
        const p=state.products[key];
        return '<section class="flow-card capture-card"><h3>'+title+'</h3>'+(p?
            '<a href="'+esc(url(p.url))+'" target="_blank" rel="noopener"><img class="capture-image" src="'+esc(url(p.url))+'" alt="'+title+'预览"></a><p class="small">'+p.width+' × '+p.height+(key==='depth'?' · 深度 '+number(p.min_mm)+' ～ '+number(p.max_mm)+' mm · 无效像素为黑色':'')+'</p>'+stamp(p)+
            (key==='depth'?'<div class="capture-depth-scale"><span>'+number(p.min_mm)+' mm</span><i></i><span>'+number(p.max_mm)+' mm</span></div>':'')+
            '<button data-capture-download="'+key+'">'+(key==='depth'?'下载深度 PNG':'下载 2D JPG')+'</button>'+(key==='depth'&&p.float_url?' <button id="captureFloatDepth">下载浮点深度 TIFF</button>':''):
            '<div class="capture-empty">'+(key==='depth'?'采集后显示深度伪彩图':'采集后显示 2D 图像')+'</div>')+'</section>';
    }
    function render(){
        const disabled=state.busy?'disabled':'',captureDisabled=state.busy||!state.connected||!state.layoutReady?'disabled':'';
        const cloud=state.products.cloud;
        return '<h2>数据采集</h2><p>连接 Mech-Eye 相机，采集并查看 2D 图、深度图和带法向量的点云。</p>'+
            '<section class="flow-card"><h3>相机连接 <span class="capture-badge '+(state.connected?'connected':'')+'">'+(state.connected?'已连接':'未连接')+'</span></h3>'+
            '<div class="flow-actions"><button id="captureDiscover" '+disabled+'>搜索相机</button><label> <select id="captureDevice" '+disabled+'><option value="">选择相机</option>'+state.devices.map(d=>'<option value="'+esc(d.ip_address)+'" '+(d.ip_address===state.ip?'selected':'')+'>'+esc([d.model,d.ip_address,d.serial_number].filter(Boolean).join(' · '))+'</option>').join('')+'</select></label>'+
            '<label>相机 IP <input id="captureIp" type="text" inputmode="decimal" placeholder="192.168.1.100" value="'+esc(state.ip)+'" '+disabled+'></label>'+
            '<button id="captureConnect" '+(state.busy||state.connected?'disabled':'')+'>连接相机</button><button id="captureDisconnect" '+(state.busy||!state.connected?'disabled':'')+'>断开连接</button><button id="captureStatus" '+disabled+'>刷新状态</button></div>'+
            (state.camera?'<p class="small">'+esc([state.camera.model,state.camera.serial_number,state.camera.ip_address].filter(Boolean).join(' · '))+'</p>':'')+
            '<div class="capture-message" role="status" aria-live="polite">'+esc(state.message)+'</div></section>'+
            '<section class="flow-card"><h3>保存设置</h3><div class="capture-directory"><label for="captureSaveDirectory">保存目录</label><input id="captureSaveDirectory" type="text" placeholder="选择文件夹或输入完整目录" value="'+esc(state.saveDirectory)+'" '+disabled+'><button id="captureChooseDirectory" type="button" '+disabled+'>选择文件夹…</button></div><div id="captureDirectoryStatus" class="capture-path small" role="status" aria-live="polite">'+esc(state.directoryMessage)+'</div><p class="small">点击“选择文件夹”浏览本机文件夹，也可直接输入路径。在此目录下自动创建 color、depth、ply 文件夹。编号从 00000 递增，同次采集编号一致，已有文件不会覆盖。</p><div class="cmd">color/rgb_image_00000.jpg\ndepth/depth_image_00000.png\nply/point_cloud_00000.ply</div><p class="small">深度 PNG 为 16 位单通道，数值单位 mm，0 表示无效深度，四舍五入到整数毫米；需要小数精度时可另下载浮点 TIFF。</p></section>'+
            '<section class="flow-card"><div class="flow-actions"><button id="captureAll" class="capture-primary" '+captureDisabled+'>一键采集全部</button><button id="captureImage" '+captureDisabled+'>采集 2D 图</button><button id="captureDepth" '+captureDisabled+'>采集深度图</button><button id="captureCloud" '+captureDisabled+'>采集带法向量点云</button></div><p class="small">一键采集依次获取 2D 和 3D 数据，深度图与点云来自同一帧。请保持工件静止；数据自动保存在本机采集目录。</p></section>'+
            '<div class="capture-images">'+imageCard('image','2D 图像')+imageCard('depth','深度图')+'</div>'+
            '<section class="flow-card capture-cloud"><h3>带法向量的点云</h3>'+(cloud?'<div class="flow-actions"><label><input id="captureShowNormals" type="checkbox" checked> 显示法向量</label><button id="captureResetView">重置视角</button><button data-capture-download="cloud">保存带法向量 PLY</button></div><canvas id="captureCanvas" aria-label="可拖动旋转和滚轮缩放的带法向量点云"></canvas><p id="captureViewerError" role="status"></p><p class="small">拖动旋转 · 滚轮缩放 · 颜色表示法向量方向；青色短线表示部分点的法向量。有效点 '+number(cloud.total_points)+'，预览 '+number(cloud.preview_points)+' 点；坐标单位 mm。PLY 保存完整点云及法向量。</p>'+stamp(cloud):'<div class="capture-empty">连接相机并采集后，可在此旋转、缩放点云并查看法向量。</div>')+'</section>';
    }
    function bind(){
        el('captureIp').oninput=e=>state.ip=e.target.value;
        el('captureSaveDirectory').oninput=e=>setDirectory(e.target.value);
        el('captureChooseDirectory').onclick=()=>run('choose-directory',{initial_directory:state.saveDirectory.trim()});
        el('captureDevice').onchange=e=>{if(e.target.value){state.ip=e.target.value;el('captureIp').value=state.ip;}};
        el('captureDiscover').onclick=()=>run('discover');
        el('captureConnect').onclick=()=>run('connect',{ip:state.ip.trim()});
        el('captureDisconnect').onclick=()=>run('disconnect');
        el('captureStatus').onclick=()=>run('status');
        for(const [id,kind] of Object.entries({captureAll:'all',captureImage:'image',captureDepth:'depth',captureCloud:'cloud'}))el(id).onclick=()=>run('capture',{kind});
        document.querySelectorAll('[data-capture-download]').forEach(button=>button.onclick=()=>{const key=button.dataset.captureDownload,p=state.products[key];download(p.raw_url||p.url,p.filename||({image:'rgb_image_00000.jpg',depth:'depth_image_00000.png',cloud:'point_cloud_00000.ply'})[key]);});
        if(el('captureFloatDepth'))el('captureFloatDepth').onclick=()=>{const p=state.products.depth;download(p.float_url,p.filename.replace(/\.png$/i,'.tiff'));};
        if(state.products.cloud){
            try{
                state.viewer=new CloudViewer(el('captureCanvas'),state.products.cloud);
                el('captureShowNormals').onchange=e=>state.viewer.setNormals(e.target.checked);
                el('captureResetView').onclick=()=>state.viewer.reset();
            }catch(error){el('captureViewerError').textContent='三维预览失败：'+error.message+'。可以保存 PLY 文件查看完整数据。';}
        }
        if(!state.initialized){state.initialized=true;run('status');}
    }

    class CloudViewer {
        constructor(canvas,data,options={}){
            this.canvas=canvas;this.gl=canvas.getContext('webgl',{antialias:true});
            this.colorMode=options.colorMode||'normals';this.pointSize=options.pointSize||2;this.roundPoints=!!options.roundPoints;
            if(!this.gl)throw Error('浏览器未启用 WebGL');
            const gl=this.gl;
            const shader=(type,source)=>{const s=gl.createShader(type);gl.shaderSource(s,source);gl.compileShader(s);if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));return s;};
            const vs=shader(gl.VERTEX_SHADER,'attribute vec3 position; attribute vec3 color; uniform vec2 angles; uniform float zoom; uniform float aspect; uniform float pointSize; varying vec3 rgb; void main(){float a=angles.x,b=angles.y; vec3 p=vec3(cos(a)*position.x+sin(a)*position.z,position.y,-sin(a)*position.x+cos(a)*position.z); p=vec3(p.x,cos(b)*p.y-sin(b)*p.z,sin(b)*p.y+cos(b)*p.z); gl_Position=vec4(p.x*zoom/aspect,-p.y*zoom,p.z*0.25,1.0); gl_PointSize=pointSize;rgb=color;}');
            const fs=shader(gl.FRAGMENT_SHADER,'precision mediump float; uniform bool roundPoints; varying vec3 rgb; void main(){if(roundPoints && distance(gl_PointCoord,vec2(0.5))>0.5)discard;gl_FragColor=vec4(rgb,1.0);}');
            this.program=gl.createProgram();gl.attachShader(this.program,vs);gl.attachShader(this.program,fs);gl.linkProgram(this.program);gl.deleteShader(vs);gl.deleteShader(fs);
            if(!gl.getProgramParameter(this.program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(this.program));
            const lo=[Infinity,Infinity,Infinity],hi=[-Infinity,-Infinity,-Infinity];
            for(const p of data.points)for(let j=0;j<3;j++){lo[j]=Math.min(lo[j],p[j]);hi[j]=Math.max(hi[j],p[j]);}
            const center=lo.map((v,j)=>(v+hi[j])/2),radius=Math.max(Math.hypot(...hi.map((v,j)=>v-lo[j]))/2,1e-6);
            const vertices=new Float32Array(data.points.length*6),lines=[],step=Math.max(1,Math.ceil(data.points.length/1500));
            data.points.forEach((p,i)=>{
                const n=data.normals[i],v=p.map((x,j)=>(x-center[j])/radius),shade=.3+.7*Math.abs(n[0]*.25-n[1]*.35+n[2]*.902);
                const color=this.colorMode==='surface'?[shade*.8,shade*.87,shade*.95]:n.map(x=>0.3+0.7*Math.abs(x));
                vertices.set([...v,...color],i*6);
                if(i%step===0&&n.some(x=>x!==0))lines.push(...v,0.25,0.9,1,...v.map((x,j)=>x+n[j]*0.045),0.25,0.9,1);
            });
            const buffer=values=>{const b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,values instanceof Float32Array?values:new Float32Array(values),gl.STATIC_DRAW);return b;};
            this.points=buffer(vertices);this.lines=buffer(lines);this.pointCount=vertices.length/6;this.lineCount=lines.length/6;
            this.showNormals=options.showNormals??true;this.reset();
            canvas.onpointerdown=e=>{this.drag={x:e.clientX,y:e.clientY};canvas.setPointerCapture(e.pointerId);};
            canvas.onpointermove=e=>{if(!this.drag)return;this.yaw+=(e.clientX-this.drag.x)*0.008;this.pitch+=(e.clientY-this.drag.y)*0.008;this.drag={x:e.clientX,y:e.clientY};this.draw();};
            canvas.onpointerup=canvas.onpointercancel=()=>this.drag=null;
            this.wheel=e=>{e.preventDefault();this.zoom=Math.min(20,Math.max(.15,this.zoom*Math.exp(-e.deltaY*.001)));this.draw();};
            canvas.addEventListener('wheel',this.wheel,{passive:false});
            this.observer=new ResizeObserver(()=>this.draw());this.observer.observe(canvas);
        }
        reset(){this.yaw=0;this.pitch=0;this.zoom=.9;this.draw();}
        setNormals(value){this.showNormals=value;this.draw();}
        setPointSize(value){this.pointSize=value;this.draw();}
        draw(){
            const gl=this.gl,canvas=this.canvas,dpr=Math.min(globalThis.devicePixelRatio||1,2);
            canvas.width=Math.max(1,Math.round(canvas.clientWidth*dpr));canvas.height=Math.max(1,Math.round(canvas.clientHeight*dpr));
            gl.viewport(0,0,canvas.width,canvas.height);gl.clearColor(.025,.04,.07,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.enable(gl.DEPTH_TEST);gl.useProgram(this.program);
            gl.uniform2f(gl.getUniformLocation(this.program,'angles'),this.yaw,this.pitch);gl.uniform1f(gl.getUniformLocation(this.program,'zoom'),this.zoom);gl.uniform1f(gl.getUniformLocation(this.program,'aspect'),canvas.width/canvas.height);
            gl.uniform1f(gl.getUniformLocation(this.program,'pointSize'),this.pointSize*dpr);
            const draw=(buffer,count,mode)=>{gl.bindBuffer(gl.ARRAY_BUFFER,buffer);for(const [name,offset] of [['position',0],['color',12]]){const a=gl.getAttribLocation(this.program,name);gl.enableVertexAttribArray(a);gl.vertexAttribPointer(a,3,gl.FLOAT,false,24,offset);}gl.drawArrays(mode,0,count);};
            gl.uniform1i(gl.getUniformLocation(this.program,'roundPoints'),this.roundPoints?1:0);
            draw(this.points,this.pointCount,gl.POINTS);if(this.showNormals){gl.uniform1i(gl.getUniformLocation(this.program,'roundPoints'),0);draw(this.lines,this.lineCount,gl.LINES);}
        }
        dispose(){this.observer?.disconnect();this.canvas.removeEventListener('wheel',this.wheel);this.gl.deleteBuffer(this.points);this.gl.deleteBuffer(this.lines);this.gl.deleteProgram(this.program);this.gl.getExtension('WEBGL_lose_context')?.loseContext();}
    }
    globalThis.StitchCloudViewer=CloudViewer;
    return {render,bind,dispose};
})();
