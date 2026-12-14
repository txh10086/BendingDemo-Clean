const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const {Blob,File}=require('node:buffer');
const {TextEncoder,TextDecoder}=require('node:util');
function ply(count=30){
    const header=Buffer.from(`ply\nformat binary_little_endian 1.0\nelement vertex ${count}\nproperty float x\nproperty float y\nproperty float z\nproperty float nx\nproperty float ny\nproperty float nz\nproperty float curvature\nproperty uchar red\nend_header\n`);
    const body=Buffer.alloc(count*29);
    for(let i=0;i<count;i++){const values=[.01+i*.001,.02,1,1,0,0,.123];values.forEach((v,k)=>body.writeFloatLE(v,i*29+k*4));body[i*29+28]=170;}
    return new Uint8Array(Buffer.concat([header,body]));
}
module.exports=async function(){
    const elements=new Map(),events=new Map(),frames=[];
    const gl=new Proxy({NO_ERROR:0,getShaderParameter:()=>true,getProgramParameter:()=>true,getError:()=>0},{get:(t,k)=>k in t?t[k]:k.toUpperCase()===k?1:()=>({})});
    function element(id){
        if(id==='subtitle')return null;
        if(!elements.has(id))elements.set(id,{value:'',textContent:'',innerHTML:'',style:{},checked:false,disabled:false,hidden:false,
            clientWidth:1000,clientHeight:800,width:1000,height:800,classList:{toggle(){}},replaceChildren(){},appendChild(){},remove(){},click(){},
            querySelectorAll:()=>[],getContext:()=>gl,getBoundingClientRect:()=>({left:0,top:0,width:1000,height:800}),setPointerCapture(){},hasPointerCapture:()=>false,releasePointerCapture(){},addEventListener(){}});
        return elements.get(id);
    }
    for(const id of ['showAxes','showModel','showScene','showRaw','axesOnTop'])element(id).checked=true;
    element('rawUnits').value='m';
    const sandbox=vm.createContext({Float32Array,Uint8Array,Uint32Array,ArrayBuffer,DataView,TextEncoder,TextDecoder,Blob,File,Response,DecompressionStream,
        document:{getElementById:element,querySelectorAll:()=>[],createElement:()=>element('new'),body:{appendChild(){}}},
        window:{addEventListener:(type,fn)=>{if(!events.has(type))events.set(type,[]);events.get(type).push(fn);},dispatchEvent:e=>(events.get(e.type)||[]).forEach(fn=>fn(e))},
        CustomEvent:class{constructor(type,value){this.type=type;this.detail=value.detail;}},
        performance:{now:()=>0},requestAnimationFrame:fn=>frames.push(fn),devicePixelRatio:1,queueMicrotask(){},setTimeout,
        atob:s=>Buffer.from(s,'base64').toString('binary'),btoa:s=>Buffer.from(s,'binary').toString('base64'),URL:{createObjectURL:()=>'',revokeObjectURL(){}},
    });
    function run(name,extra=''){new vm.Script(fs.readFileSync(path.join(__dirname,name),'utf8')+extra).runInContext(sandbox);}
    run('pose_editing.js');
    const PE=sandbox.PoseEditing,m=PE.identity();m[11]=1;
    const fields=PE.fields(m),model=ply(),scene=ply(31),raw=ply(100),encode=a=>Buffer.from(a).toString('base64');
    const preview=encode(new Uint8Array(new Float32Array([.01,.02,1,.039,.02,1]).buffer));
    const part={name:'001_A',geo_matrix:m,geo_pose:fields,tmm:fields.translation_mm,q:fields.quaternion_wxyz,rpy:fields.rpy_deg,score:.8,fit:.9,support:.7,rmse:.2,quality_passed:true,
        scene_data:preview,model_data:preview,scene_ply_base64:encode(scene),model_ply_base64:encode(model)};
    element('viewer-data').textContent=JSON.stringify({halcon:'test',frame:'camera',parts:[part],center:[0,0,1],extent:[.1,.1,.1]});
    run('registration_viewer.js','\nglobalThis.viewerTest={DATA,selectPart,setCropRawSource,loadRawFiles,showDetails};');
    let workflow=fs.readFileSync(path.join(__dirname,'workflow.js'),'utf8'),end=workflow.lastIndexOf('})();');
    workflow=workflow.slice(0,end)+'globalThis.workflowTest={WF,REG};'+workflow.slice(end);new vm.Script(workflow).runInContext(sandbox);
    run('project_archive.js');run('registration_project.js');
    const archive=sandbox.RegistrationArchive,project=sandbox.RegistrationProject,viewer=sandbox.viewerTest,wf=sandbox.workflowTest;
    const rawFile=new File([raw],'原始.ply');
    wf.WF.sourcePly=rawFile;wf.WF.mappingReport={preview:{width:2,height:2},coordinate_frame:'camera'};
    wf.REG.imported=true;wf.REG.projectCrops=[{ply:'001_A.ply',ply_base64:encode(scene),detection:{class_name:'A',confidence:.8,xyxy:[0,0,2,2]}}];
    wf.REG.items=[{name:'001_A',candidates:[{halcon_score:.8,quality_passed:true}]}];
    viewer.setCropRawSource(rawFile);assert.equal(await viewer.loadRawFiles([rawFile]),true);viewer.selectPart(0);
    const p=viewer.DATA.parts[0],before=PE.snapshot(p);
    const current=PE.translate(PE.rotate(p.geo_matrix,2,Math.PI/2),0,.005);
    PE.apply(p,current);PE.commit(p,before);viewer.showDetails();
    const {blob,manifest}=await project.createProject();
    assert.equal(manifest.parts.length,1);assert.equal(manifest.crops.length,1);assert.equal(manifest.raw.length,1);
    assert.equal(manifest.parts[0].metadata.manual_adjusted,true);
    const zip=await archive.readZip(blob);
    assert.deepEqual(Buffer.from(await zip.get(manifest.raw[0].file)),Buffer.from(raw),'raw bytes retained');
    assert.deepEqual(Buffer.from(await zip.get(manifest.parts[0].scene)),Buffer.from(scene),'crop bytes retained');
    const aligned=await zip.get(manifest.parts[0].model),header=archive.plyHeader(aligned),view=new DataView(aligned.buffer,aligned.byteOffset,aligned.byteLength);
    assert.equal(header.count,30,'exports full model, not two preview points');
    const expected=PE.transform(PE.modelTransform(p),[.01,.02,1]);
    for(let i=0;i<3;i++)assert.ok(Math.abs(view.getFloat32(header.end+i*4,true)-expected[i])<1e-6);
    assert.ok(Math.abs(view.getFloat32(header.end+12,true))<1e-6,'normal x rotated');
    assert.ok(Math.abs(view.getFloat32(header.end+16,true)-1)<1e-6,'normal y rotated');
    assert.equal(aligned[header.end+28],170,'other attributes unchanged');
    const csv=new TextDecoder().decode(await zip.get('poses.csv'));assert.ok(csv.includes('手动调整，待验证'));
    assert.equal((await zip.json('poses.json')).parts[0].geo_matrix[3],p.geo_matrix[3]);
    const staged=await project.readProject(blob);
    assert.equal(staged.parts[0].scene.length,31*3);assert.equal(staged.parts[0].model.length,30*3,'reconstruct preview from complete data');
    assert.equal(staged.raw[0].cloud.count,100);assert.equal(staged.parts[0].manual_adjusted,true);
    project.installProject(staged);
    assert.equal(viewer.DATA.parts[0].manual_adjusted,true);
    assert.equal(wf.REG.automatic,false,'import cannot automatically overwrite saved results');
    assert.equal(wf.REG.imported,true);assert.equal(wf.REG.projectCrops.length,1);
    assert.equal(wf.WF.sourcePly.name,'原始.ply');
    const roundtrip=await project.createProject(),zip2=await archive.readZip(roundtrip.blob);
    assert.deepEqual(Buffer.from(await zip2.get(roundtrip.manifest.parts[0].model)),Buffer.from(aligned),'re-export does not double-transform edited model');
    PE.reset(viewer.DATA.parts[0]);assert.deepEqual(Array.from(viewer.DATA.parts[0].geo_matrix),Array.from(m),'original HALCON baseline restored');
    // A failed validation must not install anything.
    const badManifest=JSON.parse(JSON.stringify(manifest));badManifest.parts[0].metadata.geo_matrix[0]=2;
    const badEntries=[];for(const name of zip.files.keys())badEntries.push({name,data:name==='manifest.json'?JSON.stringify(badManifest):await zip.get(name)});
    const invalid=await archive.writeZip(badEntries),previous=viewer.DATA.parts[0];
    await assert.rejects(()=>project.readProject(invalid),/刚体旋转/);assert.equal(viewer.DATA.parts[0],previous);
    const corrupt=new Uint8Array(await blob.arrayBuffer()),firstName=zip.files.keys().next().value;
    corrupt[30+Buffer.byteLength(firstName)+5]^=1;
    const broken=await archive.readZip(corrupt);await assert.rejects(()=>broken.get(firstName),/校验失败/);
    // ZIP traversal and duplicate names are rejected.
    await assert.rejects(()=>archive.writeZip([{name:'../escape',data:'x'}]),/路径无效/);
    await assert.rejects(()=>archive.writeZip([{name:'a',data:'x'},{name:'a',data:'y'}]),/重复/);
    const ascii=new TextEncoder().encode('ply\nformat ascii 1.0\nelement vertex 1\nproperty double x\nproperty double y\nproperty double z\nproperty float nx\nproperty float ny\nproperty float nz\nproperty int category\nend_header\n1 0 0 1 0 0 7\n');
    const asciiOut=archive.transformPly(ascii,PE.rotate(PE.identity(),2,Math.PI/2));
    assert.ok(new TextDecoder().decode(asciiOut).includes(' 1 0 '));assert.ok(new TextDecoder().decode(asciiOut).trim().endsWith('7'));
    return {result:'PASS: full cloud ZIP roundtrip, edited poses/model/normals, raw/crop attribute retention, offline import, baseline reset, no double transform, CRC/invalid project rejection',blob,manifest};
};
if(require.main===module)module.exports().then(r=>console.log(r.result)).catch(e=>{console.error(e);process.exitCode=1;});
module.exports.checkLegacyZip=async function(file){
    const context=vm.createContext({TextEncoder,TextDecoder,Blob,Response,DecompressionStream,setTimeout});
    new vm.Script(fs.readFileSync(path.join(__dirname,'project_archive.js'),'utf8')).runInContext(context);
    const archive=await context.RegistrationArchive.readZip(new Blob([fs.readFileSync(file)]));
    assert.equal(Buffer.from(await archive.get('001_A/aligned_template.ply')).toString(),'legacy-compressed-ply-bytes');
    return 'PASS: native deflate decoding of existing HALCON result ZIP';
};
