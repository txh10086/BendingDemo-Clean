// Actual viewer and OrbitControls; CPU renderer/DOM doubles, no visual acceptance.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import vm from 'node:vm';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
const root=path.resolve(process.argv[2]||path.join(path.dirname(fileURLToPath(import.meta.url)),'web'));
const fallback=path.resolve(process.argv[3]||root);
const THREE=await import(pathToFileURL(path.join(fallback,'vendor/three/three.module.js')));
let drawnScene;const memory=new Map();
class Element{
 constructor(){this.children=[];this.style={};this.dataset={};this.events=new Map();this.width=1000;this.height=650;this.clientWidth=1000;this.clientHeight=650;this.value='';this.checked=false;}
 append(...items){this.children.push(...items);}prepend(...items){this.children.unshift(...items);}add(value){this.children.push(value);}
 replaceChildren(...items){this.children=items;this.value=items[0]?.value||'';}
 get selectedOptions(){return this.children.filter(x=>x.value===this.value);}
 setAttribute(){}remove(){}
 addEventListener(type,handler){if(!this.events.has(type))this.events.set(type,new Set());this.events.get(type).add(handler);}
 removeEventListener(type,handler){this.events.get(type)?.delete(handler);}
 emit(type){for(const handler of this.events.get(type)||[])handler({});}
 getRootNode(){return document;}getBoundingClientRect(){return{width:1000,height:650,left:0,top:0};}
 setPointerCapture(){}releasePointerCapture(){}hasPointerCapture(){return true;}
}
const document=new Element();document.createElement=()=>new Element();
class Renderer{setPixelRatio(n){this.ratio=n;}getPixelRatio(){return this.ratio;}setClearColor(){}setSize(){}render(scene,camera){scene.updateMatrixWorld(true);camera.updateMatrixWorld(true);drawnScene=scene;}dispose(){}}
const failUrls=new Set();
const context=vm.createContext({console,document,devicePixelRatio:1,Option:class{constructor(text,value){this.text=text;this.value=value;this.dataset={};}},ResizeObserver:class{observe(){}disconnect(){}},localStorage:{getItem:k=>memory.get(k),setItem:(k,v)=>memory.set(k,v)},fetch:async url=>({ok:!failUrls.has(url),json:async()=>({positions:[-10,-20,510,10,20,700],bounds:[[-10,-20,510],[10,20,700]]})})});
const threeModule=new vm.SyntheticModule(Object.keys(THREE),function(){for(const key of Object.keys(THREE))this.setExport(key,key==='WebGLRenderer'?Renderer:THREE[key]);},{context});
const loaded=new Map([['three',threeModule]]);
async function moduleFor(name){if(loaded.has(name))return loaded.get(name);const relative=name.replace(/^\//,'');let code;try{code=await fs.readFile(path.join(root,relative),'utf8');}catch{code=await fs.readFile(path.join(fallback,relative),'utf8');}const mod=new vm.SourceTextModule(code,{context,identifier:name});loaded.set(name,mod);await mod.link(moduleFor);return mod;}
const mod=await moduleFor('/scene-viewer-core.js');await mod.evaluate();
const near=(actual,expected)=>assert.ok(actual.every((v,i)=>Math.abs(v-expected[i])<1e-8),JSON.stringify({actual,expected}));
const controls=Object.fromEntries(['focus-scene','focus-route','focus-port','focus-port-button','cloud-opacity','cloud-opacity-value','cloud-opacity-control','ghost-equipment'].map(id=>[id,new Element()]));
const viewer=mod.namespace.createSceneViewer(new Element(),{controls});
const ports=[{id:'P1',position:[-75,-101,579],axis:[.074,-.086,-.994],group:'G1'},{id:'P2',position:[11,119,531],axis:[-.205,-.074,-.976],group:'G1'}];
const p={point_cloud:{source_sha256:'scan'},start:ports[0].position,end:ports[1].position,network_ports:ports,diameter_mm:8,clearance_mm:6,obstacles:[{id:'scene',min:[-250,-153,508],max:[221,167,707]}]};
const model={geometry_sha256:'scan',parts:[{id:'point-cloud',shape:'point_cloud',url:'/display.json',label:'scan',point_count:2,source_sha256:'scan'}]};
viewer.update(p,{id:'preview',tubes:[]},model);await viewer.whenReady();
assert.equal(viewer.focusRoute(),false);assert.equal(controls['focus-route'].disabled,true);
const cloud=drawnScene.children.flatMap(x=>x.children).find(x=>x.isPoints),positions=Array.from(cloud.geometry.attributes.position.array);
const tube=(id,points)=>({id,group:'G1',connection:['P1','P2'],points,vertices:points});
const selection={id:'plan',selectedTube:'B',tubes:[tube('A',[[-80,-80,560],[-40,-40,570]]),tube('B',[[100,120,600],[160,160,620]])]};
const inputBefore=JSON.stringify([p,selection,model]);viewer.update(p,selection,model);
assert.equal(controls['focus-route'].disabled,false);
for(const axis of ['+X','-X','+Y','-Y','+Z','-Z']){
 viewer.setUpAxis(axis);const sceneCamera=viewer.getCamera(),floor=drawnScene.children.find(x=>x.type==='GridHelper'),floorPosition=floor.position.toArray();
 assert.equal(viewer.focusRoute(),true);near(Array.from(viewer.getCamera().target),[130,140,610]);assert.deepEqual(Array.from(viewer.getCamera().up),Array.from(sceneCamera.up));
 assert.equal(viewer.focusPort(1),true);near(Array.from(viewer.getCamera().target),ports[1].position);assert.equal(viewer.getCamera().scene_up_axis,axis);
 controls['focus-scene'].emit('click');near(Array.from(viewer.getCamera().target),Array.from(sceneCamera.target));assert.deepEqual(floor.position.toArray(),floorPosition,'focus does not move reference floor');
 assert.equal(viewer.focusPort(20),false);
}
controls['focus-port'].value='1';controls['focus-port-button'].emit('click');near(Array.from(viewer.getCamera().target),ports[1].position);
controls['cloud-opacity'].value='35';controls['cloud-opacity'].emit('input');assert.equal(cloud.material.opacity,.35);assert.equal(cloud.material.transparent,true);assert.equal(cloud.material.depthWrite,false);assert.equal(controls['cloud-opacity-value'].textContent,'35%');
viewer.setCloudOpacity(1);assert.equal(cloud.material.opacity,1);assert.equal(cloud.material.transparent,false);assert.equal(cloud.material.depthWrite,true);
controls['ghost-equipment'].checked=true;controls['ghost-equipment'].emit('change');assert.equal(cloud.material.opacity,.24);controls['ghost-equipment'].checked=false;controls['ghost-equipment'].emit('change');
viewer.setCloudOpacity(2);assert.equal(cloud.material.opacity,1);viewer.setCloudOpacity(-1);assert.equal(cloud.material.opacity,0);viewer.setCloudOpacity('bad');assert.equal(cloud.material.opacity,0);
assert.deepEqual(Array.from(cloud.geometry.attributes.position.array),positions);assert.equal(JSON.stringify([p,selection,model]),inputBefore,'display controls must not mutate geometry or routes');
viewer.setCloudOpacity(1);viewer.update({...p,network_ports:[ports[1],ports[0]]},selection,model);assert.equal(controls['focus-port'].value,'0','port selection follows its id after reorder');
viewer.dispose();console.log('PASS: actual viewer/OrbitControls, selected-route and port framing, six up axes, stable full-scene/floor, opacity/ghost/clamps, immutable geometry, retained port identity. CPU rendering only.');

const findings=[];
async function reviewTest(name,fn){try{await fn();console.log('PASS '+name);}catch(e){findings.push(name);console.error('FAIL '+name+': '+e.message);}}
await reviewTest('preserve camera when candidate fitting model changes',async()=>{
 const v=mod.namespace.createSceneViewer(new Element(),{preserveCamera:true});
 try{v.update(p,selection,model);await v.whenReady();v.setCamera({...v.getCamera(),position:[680,420,900],target:[10,20,600]});const before=v.getCamera();
 v.update(p,{...selection,id:'new'}, {...model,geometry_sha256:'moved-fittings'});await v.whenReady();near(Array.from(v.getCamera().position),Array.from(before.position));near(Array.from(v.getCamera().target),Array.from(before.target));}finally{v.dispose();}
});
await reviewTest('failed former cloud does not poison current scene readiness',async()=>{
 const v=mod.namespace.createSceneViewer(new Element(),{});failUrls.add('/bad-cloud.json');
 try{const failed={...model,geometry_sha256:'bad',parts:[{...model.parts[0],url:'/bad-cloud.json'}]};v.update(p,selection,failed);await assert.rejects(v.whenReady());
 v.update(p,selection,model);await v.whenReady();failUrls.delete('/bad-cloud.json');v.update(p,selection,failed);await v.whenReady();}finally{v.dispose();failUrls.clear();}
});
await reviewTest('new point-cloud frame keeps its own default up axis',async()=>{
 const v=mod.namespace.createSceneViewer(new Element(),{preserveCamera:true});
 try{v.update({...p,point_cloud:undefined},selection,{...model,geometry_sha256:'ordinary'});await v.whenReady();assert.equal(v.getCamera().scene_up_axis,'+Z');v.update(p,selection,model);await v.whenReady();assert.equal(v.getCamera().scene_up_axis,'-Z');}finally{v.dispose();}
});
if(findings.length)throw Error(findings.join('; '));
