const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
const {File,Blob}=require('node:buffer');
module.exports=async function(){
    const elements=new Map(),requests=[],stored=new Map(),queued=[];
    const element=id=>{
        if(!elements.has(id))elements.set(id,{value:'',checked:false,disabled:false,style:{},classList:{toggle(){}},replaceChildren(){},appendChild(){},
            getContext:()=>({clearRect(){},drawImage(){},strokeRect(){},fillText(){},setLineDash(){}})});
        return elements.get(id);
    };
    const job={id:'a'.repeat(32),state:'completed',output_directory:'E:/中文/拼接结果'};
    const mapping={preview:{width:1600,height:800}};
    const imageBytes=new Uint8Array([1,2,3,4]);
    let missing='',rawSource=null,hold=null,invalidMapping=false;
    const sandbox=vm.createContext({console,File,Blob,Uint8Array,
        window:{addEventListener(){}},document:{getElementById:element,querySelectorAll:()=>[]},
        localStorage:{getItem:key=>stored.get(key)},
        DATA:{parts:[],frame:'test'},schedule(){},queueMicrotask(fn){queued.push(fn);},
        setCropRawSource(file){rawSource=file;},
        Image:class {constructor(){this.complete=false;this.naturalWidth=0;this.naturalHeight=0;}},
        URL:{createObjectURL:()=> 'blob:test',revokeObjectURL(){}},
        btoa:value=>Buffer.from(value,'binary').toString('base64'),
        fetch:async(url,options={})=>{
            requests.push({url,body:options.body?JSON.parse(options.body):null});
            if(url.endsWith('/api/health'))return {ok:true,json:async()=>({model:{name:'best.pt',classes:{0:'part'}},capabilities:['crop']})};
            if(url.endsWith('/api/stitch/status'))return {ok:true,json:async()=>({job})};
            if(url.endsWith('/api/predict'))return {ok:true,json:async()=>({width:1600,height:800,model:'best.pt',confidence_threshold:.25,
                detections:[{class_name:'part',confidence:.9,xyxy:[10,20,100,200]}],annotated_jpeg_base64:'test'})};
            const name=url.split('/').pop();
            if(name===missing)return {ok:false,status:400};
            if(hold)await hold;
            return {ok:true,blob:async()=>new Blob([name==='registration_report.json'?
                JSON.stringify(invalidMapping?{}:mapping):imageBytes])};
        }
    });
    let source=fs.readFileSync(path.join(__dirname,'workflow.js'),'utf8'),end=source.lastIndexOf('})();');
    source=source.slice(0,end)+'globalThis.api={WF,cropInput,detectionDirectory,stitchedDetection,loadStitchedDetection,loadDetectionImage,showWorkflow};'+source.slice(end);
    new vm.Script(source).runInContext(sandbox);
    const a=sandbox.api;
    const flush=async()=>{for(let i=0;i<4;i++)await new Promise(resolve=>setImmediate(resolve));};
    const decode=()=>{Object.assign(a.WF.detImg,{complete:true,naturalWidth:1600,naturalHeight:800});a.WF.detImg.onload();};
    queued.shift()();await flush();
    assert.equal(a.WF.stage,'detection','opening the page defaults to 2D detection');
    assert.equal(element('registrationView').hidden,true);
    assert.equal(element('flowView').hidden,false);
    assert.ok(element('flowContent').innerHTML.includes('<h2>2D 检测</h2>'));
    assert.ok(requests.some(r=>r.url.endsWith('/api/health')),'connect to inference on startup');
    a.WF.stage='stitch';a.WF.detFile=new File([imageBytes],'old.png');
    a.WF.detImg={complete:true,naturalWidth:1600,naturalHeight:800};
    // Explicit use carries all three original artifacts, replacing a manual source.
    a.cropInput.followImage=false;
    await sandbox.WorkflowStitch.useResult(job);
    assert.equal(a.WF.detFile.name,'fused_preview.png');
    assert.equal(a.WF.detFile.webkitRelativePath,'拼接结果/fused_preview.png');
    assert.equal(requests.filter(r=>r.url.endsWith('/api/predict')).length,0,'wait for image decoding');
    decode();await flush();
    assert.equal(a.cropInput.followImage,true);
    assert.equal(a.WF.sourcePly.name,'fused_cloud.ply');
    assert.equal(rawSource,a.WF.sourcePly,'3D and crop share the complete File');
    assert.equal(a.WF.mappingReport.preview.width,1600);
    assert.equal(a.WF.livePrediction.images[0].detections.length,1);
    const prediction=requests.find(r=>r.url.endsWith('/api/predict'));
    assert.equal(prediction.body.image_base64,Buffer.from(imageBytes).toString('base64'),'inference receives unchanged image bytes');
    assert.ok(a.stitchedDetection.status.includes(job.output_directory));
    assert.ok(element('flowContent').innerHTML.includes('加载最近拼接结果'));
    // Missing or invalid artifacts leave the current image and association intact.
    const original=a.WF.detFile,originalPly=a.WF.sourcePly;
    missing='fused_cloud.ply';await a.loadStitchedDetection(job);
    assert.equal(a.WF.detFile,original);assert.equal(a.WF.sourcePly,originalPly);
    assert.ok(a.stitchedDetection.status.includes('fused_cloud.ply'));
    missing='';invalidMapping=true;await a.loadStitchedDetection(job);
    assert.equal(a.WF.detFile,original);assert.ok(a.stitchedDetection.status.includes('preview.width'));
    invalidMapping=false;
    // A manual image chosen while downloads are pending wins over the late result.
    let release;hold=new Promise(resolve=>{release=resolve;});
    const loading=a.loadStitchedDetection(job);
    const manual=new File([imageBytes],'manual.png');a.loadDetectionImage(manual);
    release();await loading;hold=null;
    assert.equal(a.WF.detFile,manual);
    // Entering detection after refresh resolves the persisted job without a file picker.
    stored.set('stitch.lastJob',job.id);
    a.WF.stage='stitch';a.WF.detFile=null;a.WF.detImg=null;a.WF.livePrediction=null;
    a.stitchedDetection.attempted=false;
    a.showWorkflow('detection');await flush();
    assert.equal(a.WF.detFile.name,'fused_preview.png');
    assert.ok(requests.some(r=>r.url.endsWith('/api/stitch/status')&&r.body.id===job.id));
    decode();await flush();assert.equal(a.WF.sourcePly.name,'fused_cloud.ply');
    // Failed/in-progress jobs do not replace usable inputs.
    const restored=a.WF.detFile;
    await a.loadStitchedDetection({...job,state:'running'});
    assert.equal(a.WF.detFile,restored);assert.ok(a.stitchedDetection.status.includes('尚未完成'));
    return 'PASS: stitched-result handoff, original image inference, full cloud/report association, refresh restore, missing artifacts, invalid mapping and stale-request protection';
};
if(require.main===module)module.exports().then(console.log).catch(error=>{console.error(error);process.exitCode=1;});
