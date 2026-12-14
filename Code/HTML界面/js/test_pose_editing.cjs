const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const assert=require('node:assert/strict');
module.exports=async function(){
    const elements=new Map(),frames=[],events=[];let clock=0,bufferUploads=0;
    const gl=new Proxy({NO_ERROR:0,getShaderParameter:()=>true,getProgramParameter:()=>true,getError:()=>0,
        bufferData(){bufferUploads++;}}, {get(target,key){if(key in target)return target[key];if(key.toUpperCase()===key)return 1;return ()=>({});}});
    function element(id){
        if(id==='subtitle')return null;
        if(!elements.has(id))elements.set(id,{
            value:'',textContent:'',innerHTML:'',style:{},checked:false,disabled:false,
            clientWidth:1000,clientHeight:800,width:1000,height:800,
            classList:{toggle(){}},replaceChildren(){},appendChild(){},querySelectorAll:()=>[],
            getContext:()=>gl,getBoundingClientRect:()=>({left:0,top:0,width:1000,height:800}),
            setPointerCapture(){},hasPointerCapture:()=>true,releasePointerCapture(){},addEventListener(){},
        });return elements.get(id);
    }
    for(const id of ['showAxes','showRings','showScene','showModel','axesOnTop'])element(id).checked=true;
    const encode=values=>Buffer.from(new Float32Array(values).buffer).toString('base64');
    const matrix=[1,0,0,0,0,1,0,0,0,0,1,1,0,0,0,1];
    const sandbox=vm.createContext({Float32Array,Uint8Array,Map,WeakMap,
        document:{getElementById:element,querySelectorAll:()=>[],createElement:()=>element('generated')},
        window:{addEventListener(){},dispatchEvent:e=>events.push(e)},CustomEvent:class{constructor(type,options){this.type=type;this.detail=options.detail;}},
        performance:{now:()=>clock},requestAnimationFrame:fn=>frames.push(fn),devicePixelRatio:1,
        atob:text=>Buffer.from(text,'base64').toString('binary'),setTimeout(){},
    });
    const poseScript=fs.readFileSync(path.join(__dirname,'pose_editing.js'),'utf8');
    new vm.Script(poseScript).runInContext(sandbox);
    const PE=sandbox.PoseEditing;
    const pose=PE.fields(matrix);
    element('viewer-data').textContent=JSON.stringify({parts:[{name:'test_part',geo_matrix:matrix,
        geo_pose:pose,tmm:pose.translation_mm,q:pose.quaternion_wxyz,rpy:pose.rpy_deg,
        scene_data:encode([-.05,-.05,.95,.05,.05,1.05]),model_data:encode([.01,0,1]),
        score:.8,fit:.9,support:.9,rmse:.1,quality_passed:true}],center:[0,0,1],extent:[.1,.1,.1],frame:'camera',halcon:'test'});
    const viewer=fs.readFileSync(path.join(__dirname,'registration_viewer.js'),'utf8');
    new vm.Script(viewer+`\nglobalThis.api={DATA,selectPart,screenPoint,pickPoseHandle,buildPoseCsv,
        get drag(){return poseDrag;},get matrix(){return viewMatrix;},
        get camera(){return targetRotation.slice();},get models(){return modelLayers;}};`).runInContext(sandbox);
    const a=sandbox.api,c=element('gl');a.selectPart(0);
    const flush=()=>{for(let i=0;i<50&&frames.length;i++){const batch=frames.splice(0);clock+=20;for(const fn of batch)fn(clock);}};
    flush();
    const event=(point,extra={})=>({clientX:point[0],clientY:point[1],pointerId:1,button:0,ctrlKey:true,type:'pointerdown',preventDefault(){},...extra});
    const origin=a.screenPoint([0,0,1]),end=a.screenPoint([.025,0,1]);
    const axisPoint=[origin[0]+(end[0]-origin[0])*.9,origin[1]+(end[1]-origin[1])*.9];
    const hit=a.pickPoseHandle(axisPoint);assert.equal(hit.kind,'translate');assert.equal(hit.axis,0);
    const camera=Array.from(a.camera);
    c.onpointermove(event(axisPoint));
    const colorCode=vm.runInContext('poseHover.kind+poseHover.axis',sandbox);assert.equal(colorCode,'translate0');
    c.onpointerdown(event(axisPoint));assert.ok(a.drag);
    const uploadsBefore=bufferUploads;
    const move=[axisPoint[0]+(end[0]-origin[0])*.2,axisPoint[1]+(end[1]-origin[1])*.2];
    c.onpointermove(event(move,{type:'pointermove'}));flush();
    assert.ok(Math.abs(a.DATA.parts[0].geo_matrix[3]-.005)<1e-9,'axis drag = 5 mm');
    assert.equal(a.DATA.parts[0].manual_adjusted,true);assert.equal(a.DATA.parts[0].quality_passed,false);
    assert.equal(a.DATA.parts[0].score,null);assert.ok(element('details').innerHTML.includes('手动调整'));
    c.onpointerup(event(move,{type:'pointerup'}));flush();
    assert.equal(a.drag,null);assert.deepEqual(Array.from(a.camera),camera,'editing must not rotate the camera');
    assert.ok(events.some(e=>e.type==='viewer-pose-edited'));
    assert.equal(a.models.length,1,'template has its own GPU transform');
    assert.ok(bufferUploads>uploadsBefore,'gizmo geometry updates');
    const model=PE.transform(PE.modelTransform(a.DATA.parts[0]),[.01,0,1]);
    assert.ok(Math.abs(model[0]-.015)<1e-9,'registered template follows pose');
    assert.equal(a.DATA.parts[0].scene[0],new Float32Array([-.05])[0],'scene stays fixed');
    assert.ok(a.buildPoseCsv(a.DATA.parts,'camera').includes('手动调整，待验证'));
    assert.ok(a.buildPoseCsv(a.DATA.parts,'camera').includes('manual_adjusted'));
    element('undoPoseEdit').onclick();flush();
    assert.deepEqual(Array.from(a.DATA.parts[0].geo_matrix),matrix);assert.equal(a.DATA.parts[0].score,.8);

    // Drag a front-facing ring through 30 degrees, keeping its centre fixed.
    const ring=angle=>a.screenPoint([.018*Math.cos(angle),.018*Math.sin(angle),1]);
    const ringStart=ring(.45),ringEnd=ring(.45+Math.PI/6);
    const ringHit=a.pickPoseHandle(ringStart);assert.equal(ringHit.kind,'rotate');assert.equal(ringHit.axis,2);
    c.onpointerdown(event(ringStart));assert.ok(a.drag);
    c.onpointermove(event(ringEnd,{type:'pointermove'}));flush();
    c.onpointerup(event(ringEnd,{type:'pointerup'}));flush();
    const rotated=a.DATA.parts[0];
    assert.ok(Math.abs(rotated.geo_matrix[0]-Math.cos(Math.PI/6))<1e-6);
    assert.ok(Math.abs(rotated.geo_matrix[4]-Math.sin(Math.PI/6))<1e-6);
    assert.ok(Math.abs(rotated.rpy[2]-30)<1e-5);
    assert.deepEqual(Array.from(rotated.tmm),[0,0,1000]);
    element('resetPoseEdit').onclick();flush();assert.deepEqual(Array.from(rotated.geo_matrix),matrix);
    element('undoPoseEdit').onclick();flush();assert.ok(Math.abs(rotated.rpy[2]-30)<1e-5,'reset is undoable');
    element('resetPoseEdit').onclick();flush();

    c.onpointerdown(event(axisPoint));c.onpointermove(event(move,{type:'pointermove'}));flush();
    c.onpointercancel(event(move,{type:'pointercancel'}));flush();
    assert.deepEqual(Array.from(rotated.geo_matrix),matrix,'cancel restores pre-drag pose');
    assert.equal(rotated.quality_passed,true);
    a.selectPart(-1);assert.equal(a.pickPoseHandle(axisPoint),null,'overview cannot edit a pose');

    // Numeric checks on arbitrary poses and local-axis rotation composition.
    let t=PE.rotate(PE.identity(),1,.7);t=PE.translate(t,2,.2);
    const inv=PE.multiply(t,PE.inverse(t));assert.ok(inv.every((v,i)=>Math.abs(v-PE.identity()[i])<1e-12));
    const f=PE.fields(t);assert.ok(Math.abs(Math.hypot(...f.quaternion_wxyz)-1)<1e-12);
    return 'PASS: Ctrl axis/ring drag, hover picking, camera isolation, GPU template movement, pose fields/CSV, quality invalidation, undo/reset/cancel, rigid math';
};
if(require.main===module)module.exports().then(console.log).catch(e=>{console.error(e);process.exitCode=1;});
