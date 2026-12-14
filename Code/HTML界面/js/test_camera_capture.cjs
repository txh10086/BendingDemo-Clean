const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
module.exports=async function(){
    const elements=new Map(),requests=[],replies=[];
    const element=id=>{if(!elements.has(id))elements.set(id,{value:'',disabled:false,dataset:{},click(){},remove(){}});return elements.get(id);};
    let refreshes=0;const stored=new Map();
    const sandbox=vm.createContext({
        console,Date,Number,JSON,Error,
        localStorage:{getItem:key=>stored.get(key),setItem:(key,value)=>stored.set(key,value)},
        document:{getElementById:element,querySelectorAll:()=>[],createElement:()=>element('link'),body:{appendChild(){}}},
        WorkflowCapture:{backendUrl:'http://127.0.0.1:8766',active:true,refresh(){refreshes++;}},
        fetch:async(url,options)=>{requests.push({url,body:JSON.parse(options.body)});return replies.shift()||{ok:true,json:async()=>({connected:false,camera:null})};}
    });
    const source=fs.readFileSync(path.join(__dirname,'camera_capture.js'),'utf8').replace('return {render,bind,dispose};','return {render,bind,dispose,run,state};');
    new vm.Script(source).runInContext(sandbox);
    const a=sandbox.CameraCapture;
    assert.ok(a.render().includes('id="captureAll" class="capture-primary" disabled'));
    replies.push({ok:true,json:async()=>({connected:true,capture_layout_version:2,default_save_directory:'E:/captures/2026-12-03',camera:{ip_address:'192.168.1.10'}})});
    await a.run('connect',{ip:'192.168.1.10'});
    assert.equal(a.state.connected,true);
    assert.equal(requests[0].body.ip,'192.168.1.10');
    assert.equal(a.state.saveDirectory,'E:/captures/2026-12-03');
    a.state.saveDirectory='E:/MechImage/DN300/2026-11-19';
    const products={image:{url:'/api/image.jpg',filename:'rgb_image_00000.jpg',width:4,height:3},depth:{url:'/api/depth_preview.png',raw_url:'/api/depth.png',float_url:'/api/depth.tiff',filename:'depth_image_00000.png',width:2,height:2,min_mm:10,max_mm:20}};
    const capture=(value,errors=[])=>({ok:true,json:async()=>({connected:true,capture_layout_version:2,camera:{ip_address:'192.168.1.10'},index:0,id:'a',directory:'E:/out',time:'2026-12-03T12:00:00+08:00',products:value,errors})});
    replies.push(capture(products));await a.run('capture',{kind:'all'});
    assert.ok(a.render().includes('http://127.0.0.1:8766/api/image.jpg'));
    assert.ok(a.render().includes('下载深度 PNG'));
    assert.ok(a.render().includes('下载浮点深度 TIFF'));
    assert.ok(a.render().includes('color/rgb_image_00000.jpg'));
    assert.equal(requests.at(-1).body.save_directory,a.state.saveDirectory);
    const connectedBefore=a.state.connected;
    a.state.initialized=true;a.bind();
    replies.push({ok:true,json:async()=>({ok:true,cancelled:false,directory:'E:/中文/选中的文件夹'})});
    await element('captureChooseDirectory').onclick();
    assert.equal(requests.at(-1).body.initial_directory,'E:/MechImage/DN300/2026-11-19');
    assert.equal(a.state.saveDirectory,'E:/中文/选中的文件夹');
    assert.equal(stored.get('camera.saveDirectory'),a.state.saveDirectory);
    assert.equal(a.state.connected,connectedBefore,'folder selection must preserve connection state');
    assert.ok(a.render().includes('id="captureChooseDirectory"'));
    assert.ok(a.render().includes('E:/中文/选中的文件夹'));
    replies.push({ok:true,json:async()=>({ok:true,cancelled:true,directory:''})});
    await a.run('choose-directory',{});
    assert.equal(a.state.saveDirectory,'E:/中文/选中的文件夹','cancel keeps the previous path');
    assert.ok(a.state.message.includes('取消'));
    replies.push({ok:false,status:400,json:async()=>({error:'未知相机操作'})});
    await a.run('choose-directory',{});
    assert.ok(a.state.message.includes('尚未支持选择文件夹'));
    assert.ok(a.render().includes('id="captureDirectoryStatus"'));
    assert.equal(a.state.directoryMessage,a.state.message);
    assert.equal(a.state.saveDirectory,'E:/中文/选中的文件夹');
    replies.push(capture({image:products.image}));await a.run('capture',{kind:'image'});
    assert.ok(a.state.products.depth,'individual image capture preserves previous depth and its timestamp');
    replies.push(capture({image:products.image},['3D failed']));await a.run('capture',{kind:'all'});
    assert.ok(a.state.message.includes('3D failed'));
    assert.equal(a.state.products.depth,undefined,'all capture clears stale products');
    a.state.busy=true;const count=requests.length;await a.run('capture',{kind:'all'});assert.equal(requests.length,count);a.state.busy=false;
    replies.push({ok:false,status:404});await a.run('discover');assert.ok(a.state.message.includes('旧服务'));
    replies.push({ok:false,status:404});await a.run('choose-directory',{});
    assert.ok(a.state.directoryMessage.includes('旧服务'),'old API failure is visible next to the folder button');
    sandbox.WorkflowCapture.active=false;const before=refreshes;
    await a.run('status');assert.equal(refreshes,before,'requests finishing on another tab do not replace its content');
    assert.equal(a.state.connected,false);
    a.state.layoutReady=false;const pending=requests.filter(r=>r.url.endsWith('/capture')).length;await a.run('capture',{kind:'all'});
    assert.equal(requests.filter(r=>r.url.endsWith('/capture')).length,pending,'old service must not receive capture request');
    assert.ok(a.state.message.includes('保存格式'));
    return 'PASS: camera connection, previews, JPG/PNG filenames, folder selection/cancel/persistence, save-directory payload, partial failure, stale-data handling, duplicate protection, old-service message and tab switching';
};
if(require.main===module)module.exports().then(console.log).catch(error=>{console.error(error);process.exitCode=1;});
