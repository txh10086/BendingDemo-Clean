const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
module.exports=async function(){
    const elements=new Map(),requests=[],replies=[],stored=new Map(),timers=[];
    const element=id=>{if(!elements.has(id))elements.set(id,{value:'',dataset:{},files:[]});return elements.get(id);};
    let refreshes=0,viewerOptions=null,detectionJob=null;
    const sandbox=vm.createContext({console,JSON,Number,Error,
        StitchCloudViewer:function(canvas,data,options){viewerOptions=options;this.dispose=()=>{};this.setPointSize=()=>{};this.setNormals=()=>{};this.reset=()=>{};},
        document:{getElementById:element,querySelectorAll:()=>[]},
        localStorage:{getItem:key=>stored.get(key),setItem:(key,value)=>stored.set(key,value),removeItem:key=>stored.delete(key)},
        WorkflowStitch:{backendUrl:'http://127.0.0.1:8766',active:true,refresh(){refreshes++;},useResult(job){detectionJob=job;}},
        setTimeout:fn=>{timers.push(fn);return timers.length;},clearTimeout(){},
        fetch:async(url,options)=>{requests.push({url,body:JSON.parse(options.body)});return replies.shift();}
    });
    let source=fs.readFileSync(path.join(__dirname,'stitch_workflow.js'),'utf8').replace('return {render,bind,dispose};','return {render,bind,dispose,state,choose,inspect,start,poll};');
    new vm.Script(source).runInContext(sandbox);
    const a=sandbox.StitchWorkflow;
    assert.ok(a.render().includes('数据拼接'));
    a.state.restored=true;a.bind();
    element('stitchCleanPreset').onclick();
    assert.equal(a.state.options.cleanup_mode,'enhanced');
    assert.equal(a.state.options.voxel_mm,.4);
    assert.equal(a.state.options.normal_radius_mm,3);
    a.state.options.voxel_mm=.3;
    replies.push({ok:true,json:async()=>({cancelled:false,directory:'E:/中文输入'})});
    await a.choose('input');assert.equal(a.state.input,'E:/中文输入');
    replies.push({ok:true,json:async()=>({frame_count:3,missing_depth:[],intrinsics_file:'E:/中文输入/intri_param.json'})});
    await a.inspect();assert.ok(a.state.message.includes('3 张'));
    assert.equal(a.state.intrinsics,'E:/中文输入/intri_param.json');
    const job={id:'a'.repeat(32),state:'queued',output_directory:'E:/result'};
    replies.push({ok:true,json:async()=>({job})});await a.start();
    assert.equal(requests.at(-1).body.input_directory,'E:/中文输入');
    assert.equal(requests.at(-1).body.voxel_mm,.3);
    assert.equal(requests.at(-1).body.cleanup_mode,'enhanced');
    assert.equal(stored.get('stitch.lastJob'),job.id);
    assert.ok(timers.length);const count=requests.length;await a.start();assert.equal(requests.length,count);
    replies.push({ok:true,json:async()=>({job:{...job,state:'completed',point_count:100,image_width:50,image_height:40,log:'finished'}})});
    replies.push({ok:true,json:async()=>({cloud:{points:[[0,0,1]],normals:[[0,0,1]],preview_points:1}})});
    await a.poll();assert.ok(a.state.cloud);
    assert.equal(requests.at(-1).body.limit,500000);
    let html=a.render();for(const file of ['estimated_poses.csv','fused_cloud.ply','fused_preview.png','mech_stitch.log','registration_report.json'])assert.ok(html.includes(file));
    assert.ok(html.includes('stitchCanvas'));assert.ok(html.includes('50 × 40'));
    assert.ok(html.includes('表面明暗'));assert.ok(html.includes('100万点'));
    a.state.restored=true;a.bind();
    assert.equal(viewerOptions.colorMode,'surface');assert.equal(viewerOptions.showNormals,false);
    element('stitchDetect').onclick();assert.equal(detectionJob,a.state.job);
    assert.ok(html.includes('使用此结果进行 2D 检测'));
    assert.ok(!html.includes('style="display:none"><h3>已保存的结果文件'));
    assert.equal(viewerOptions.roundPoints,true);
    replies.push({ok:true,json:async()=>({cloud:{points:[[0,0,1],[1,0,1]],normals:[[0,0,1],[0,0,1]],preview_points:2}})});
    await element('stitchDensity').onchange({target:{value:'1000000'}});
    assert.equal(requests.at(-1).body.limit,1000000);
    assert.equal(a.state.cloud.preview_points,2);
    assert.equal(a.state.previewLimit,1000000);
    sandbox.WorkflowStitch.active=false;const before=refreshes;
    replies.push({ok:true,json:async()=>({job:{...job,state:'failed',error:'No overlap'}})});
    await a.poll();assert.equal(refreshes,before);assert.ok(a.state.message.includes('No overlap'));
    replies.push({ok:false,status:404,json:async()=>({error:'Not found'})});await a.inspect();assert.ok(a.state.message.includes('旧服务'));
    // Restore must not claim a task is running until the service confirms it.
    sandbox.WorkflowStitch.active=true;
    const missingId='f'.repeat(32),pending=[];
    stored.set('stitch.lastJob',missingId);
    sandbox.fetch=(url,options)=>new Promise(resolve=>pending.push({url,body:JSON.parse(options.body),resolve}));
    new vm.Script(source).runInContext(sandbox);
    const restored=sandbox.StitchWorkflow;
    restored.bind();
    assert.equal(restored.state.job.state,'restoring');
    assert.ok(restored.render().includes('任务状态：正在确认任务'));
    assert.ok(!restored.render().includes('任务状态：正在拼接'));
    assert.equal(pending[0].body.id,missingId);
    const timerCount=timers.length;
    pending.shift().resolve({ok:false,status:400,json:async()=>({error:'拼接任务不存在'})});
    await new Promise(setImmediate);
    assert.equal(restored.state.job,null);
    assert.equal(restored.state.cloud,null);
    assert.equal(stored.has('stitch.lastJob'),false);
    assert.equal(restored.state.timer,null);
    assert.equal(timers.length,timerCount,'missing task stops polling');
    assert.ok(restored.render().includes('可以检查输入后重新开始拼接'));
    assert.ok(restored.render().includes('class="capture-primary" >开始拼接'));
    assert.ok(!restored.render().includes('任务状态：'));
    assert.equal(restored.state.input,'E:/中文输入','invalid task recovery preserves form settings');
    const startAgain=restored.start();
    assert.ok(pending[0].url.endsWith('/api/stitch/start'));
    pending.shift().resolve({ok:true,json:async()=>({job})});await startAgain;
    assert.equal(restored.state.job.state,'queued');
    // Temporary network failure keeps tracking, but shows uncertainty, then recovers.
    sandbox.fetch=async()=>{throw Error('offline');};
    await restored.poll();
    assert.equal(restored.state.job.state,'unavailable');
    assert.equal(stored.get('stitch.lastJob'),job.id);
    assert.ok(restored.render().includes('暂时无法确认'));
    assert.ok(!restored.render().includes('任务状态：正在拼接'));
    sandbox.fetch=async()=>({ok:true,json:async()=>({job:{...job,state:'running'}})});
    await restored.poll();assert.equal(restored.state.job.state,'running');
    // A late failure from an older request cannot clear a newer job.
    sandbox.fetch=(url,options)=>new Promise(resolve=>pending.push({resolve}));
    const late=restored.poll();
    const newer={...job,id:'b'.repeat(32),state:'running'};
    restored.state.job=newer;stored.set('stitch.lastJob',newer.id);
    pending.shift().resolve({ok:false,status:400,json:async()=>({error:'拼接任务不存在'})});await late;
    assert.equal(restored.state.job.id,newer.id);
    assert.equal(stored.get('stitch.lastJob'),newer.id);
    // Malformed cached IDs also recover instead of blocking the start button.
    sandbox.fetch=async()=>({ok:false,status:400,json:async()=>({error:'无效的拼接任务编号'})});
    await restored.poll();assert.equal(restored.state.job,null);
    return 'PASS: stitching workflow, missing/invalid cached job recovery, polling stops, restart enabled, transient network recovery, stale-request protection, previews and tab isolation';
};
if(require.main===module)module.exports().then(console.log).catch(error=>{console.error(error);process.exitCode=1;});
