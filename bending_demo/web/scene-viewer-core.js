import * as THREE from 'three';
import { OrbitControls } from '/vendor/three/OrbitControls.js';
import {snapFitting} from '/fitting-snap.js';
import {cadDisplayGeometry} from '/cad-mesh-display.js';
import {UP_AXES,viewFrame,floorPosition} from '/scene-view-frame.js';

export function createSceneViewer(host,options={}) {
const viewer={}, oldCanvas=options.oldCanvas;
let disposed=false;const listeners=[],cameraListeners=new Set();
function listen(el,type,handler,opts){el?.addEventListener?.(type,handler,opts);listeners.push(()=>el?.removeEventListener?.(type,handler,opts));}

const ui=id=>options.controls?.[id]||{checked:false,textContent:'',addEventListener(){}};
const portNames=options.controls?.['show-port-names'];
if(portNames){try{portNames.checked=localStorage.getItem('bending-show-port-names')!=='false';}catch{}}
let syncing=false,visibleGroups=null;

const canvas=document.createElement('canvas');canvas.id=options.canvasId||'';canvas.setAttribute('aria-label','可旋转的执行机构装配与规划管路三维视图');
host.prepend(canvas);
const hint=document.createElement('div');hint.className='part-tooltip';host.append(hint);
const labelLayer=document.createElement('div');labelLayer.className='model-labels';host.append(labelLayer);
const meshCache=new Map();let currentResources=new Set();let renderer;
try{renderer=new THREE.WebGLRenderer({canvas,antialias:true,preserveDrawingBuffer:true});}
catch(e){canvas.remove();ui('viewer-status').textContent='三维渲染不可用，当前显示保守障碍包络。';throw e;}
if(oldCanvas)oldCanvas.hidden=true;
renderer.setPixelRatio(Math.min(devicePixelRatio||1,2));renderer.setClearColor(options.background||'#e8eff5');
renderer.outputColorSpace=THREE.SRGBColorSpace;
const scene=new THREE.Scene(),camera=new THREE.PerspectiveCamera(38,1,.5,50000);
camera.up.set(0,0,1);
let controls=new OrbitControls(camera,canvas);controls.enableDamping=false;controls.screenSpacePanning=true;
controls.minDistance=30;controls.maxDistance=25000;
scene.add(new THREE.HemisphereLight('#ffffff','#728497',2.1));
for(const [pos,power] of [[[400,-700,1100],2.3],[[-600,300,500],1.3]]){
 const light=new THREE.DirectionalLight('#ffffff',power);light.position.set(...pos);scene.add(light);
}
const equipment=new THREE.Group(),proxies=new THREE.Group(),broadphase=new THREE.Group(),route=new THREE.Group(),markers=new THREE.Group();
scene.add(equipment,proxies,broadphase,route,markers);
let grid=null,geometryKey='',model=null,lastP=null,selectedKey='',meshRevision=0,labels=[],fitBox=new THREE.Box3(),needRouteFit=true;
const vec=p=>new THREE.Vector3(...p);
let upAxis='+Z',cloudFrameKey=null,currentView='iso',focusPorts=[],focusSelection=null,cloudOpacity=1;
const frameRotation=new THREE.Quaternion();
const frameBar=document.createElement('label'),frameSelect=document.createElement('select'),flipFrame=document.createElement('button');
frameBar.className='viewer-frame-bar';frameBar.hidden=true;
frameBar.style.cssText='position:absolute;right:14px;top:14px;z-index:4;align-items:center;gap:8px;padding:6px 9px;background:#fffffff2;border:1px solid #d8e1eb;border-radius:5px;color:#31506b;font-size:12px;';
frameBar.append('场景朝上 ');frameSelect.setAttribute('aria-label','场景朝上方向');
frameSelect.title='显示视角与参考地面的朝向；与气口局部朝外轴分开设置';
frameSelect.style.cssText='width:70px;margin:0;padding:4px;border:1px solid #bdcddd;background:white;';
for(const axis of UP_AXES)frameSelect.add(new Option(axis,axis));
flipFrame.type='button';flipFrame.textContent='上下翻转';flipFrame.style.cssText='padding:4px 8px;font-size:12px;';
frameBar.append(frameSelect,flipFrame);host.append(frameBar);
function cameraChanged(){render();if(!syncing&&!disposed){const camera=getCamera();options.onCamera?.(camera);for(const fn of cameraListeners)fn(camera);}}
function applyUpAxis(axis) {
 const frame=viewFrame(axis);frameSelect.value=axis;
 if(axis===upAxis)return;
 upAxis=axis;const up=vec(frame.up);
 frameRotation.setFromRotationMatrix(new THREE.Matrix4().makeBasis(vec(frame.right),vec(frame.back),up));
 const target=controls.target.clone(),enabled=controls.enabled;
 controls.dispose();camera.up.copy(up);
 // OrbitControls captures camera.up at construction. Recreate through its
 // public API, so dragging after a flip continues around the selected up axis.
 controls=new OrbitControls(camera,canvas);controls.enableDamping=false;controls.screenSpacePanning=true;
 controls.minDistance=30;controls.maxDistance=25000;controls.target.copy(target);controls.enabled=enabled;
 controls.addEventListener('change',cameraChanged);
 for(const label of labels)label.position.copy(label.anchor).addScaledVector(up,label.height);
 if(grid)placeFloor();
}
function placeFloor(){
 if(!grid||fitBox.isEmpty())return;
 grid.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0),camera.up);
 grid.position.set(...floorPosition(fitBox.min.toArray(),fitBox.max.toArray(),upAxis));
}
function setUpAxis(axis,{remember=true}={}){
 if(drag)return;
 applyUpAxis(axis);
 if(remember&&cloudFrameKey)try{localStorage.setItem(cloudFrameKey,axis);}catch{}
 setView(currentView);
}
listen(frameSelect,'change',()=>setUpAxis(frameSelect.value));
listen(flipFrame,'click',()=>setUpAxis((upAxis[0]==='+'?'-':'+')+upAxis[1]));
function release(group){for(const object of [...group.children]){group.remove(object);object.traverse(o=>{if(o.geometry&&!o.userData.sharedGeometry)o.geometry.dispose();if(o.material){for(const m of Array.isArray(o.material)?o.material:[o.material]){m.map?.dispose();m.dispose();}}});}}
function material(color,extra={}){return new THREE.MeshStandardMaterial({color,roughness:.54,metalness:.32,...extra});}
function addBox(group,lo,hi,color,opacity=1){
 const size=lo.map((x,i)=>hi[i]-x),center=lo.map((x,i)=>(x+hi[i])/2);
 const mesh=new THREE.Mesh(new THREE.BoxGeometry(...size),material(color,{transparent:opacity<1,opacity,depthWrite:opacity===1}));mesh.position.set(...center);group.add(mesh);return mesh;
}
function cylinder(a,b,r,color){
 const delta=vec(b).sub(vec(a)),mesh=new THREE.Mesh(new THREE.CylinderGeometry(r,r,delta.length(),32,1),material(color));
 mesh.position.copy(vec(a).add(vec(b)).multiplyScalar(.5));mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0),delta.normalize());return mesh;
}
function solidObject(g,color='#d3a257'){
 let object;
 if(g.type==='compound'){object=new THREE.Group();for(const child of g.children)object.add(solidObject(child,color));return object;}
 if(g.type==='cylinder')return cylinder(g.a,g.b,g.radius,color);
 if(g.type==='box'){object=new THREE.Mesh(new THREE.BoxGeometry(...g.min.map((v,k)=>g.max[k]-v)),material(color));object.position.set(...g.min.map((v,k)=>(v+g.max[k])/2));}
 else if(g.type==='sphere'){object=new THREE.Mesh(new THREE.SphereGeometry(g.radius,32,16),material(color));object.position.set(...g.center);}
 else if(g.type==='capsule'){const delta=vec(g.b).sub(vec(g.a));object=new THREE.Mesh(new THREE.CapsuleGeometry(g.radius,delta.length(),8,32),material(color));object.position.copy(vec(g.a).add(vec(g.b)).multiplyScalar(.5));if(delta.length()>1e-9)object.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0),delta.normalize());}
 else if(g.type==='mesh'){const geo=new THREE.BufferGeometry();geo.setAttribute('position',new THREE.Float32BufferAttribute(g.vertices.flat(),3));geo.setIndex(g.triangles.flat());geo.computeVertexNormals();object=new THREE.Mesh(geo,material(color,{side:THREE.DoubleSide}));}
 else if(g.type==='voxel_grid'){
  const extent=g.size+2*(g.error_mm||0),geo=new THREE.BoxGeometry(extent,extent,extent);
  object=new THREE.InstancedMesh(geo,material(color),g.cells.length);const matrix=new THREE.Matrix4();
  g.cells.forEach((c,i)=>{matrix.makeTranslation(...c.map((v,k)=>g.origin[k]+(v+.5)*g.size));object.setMatrixAt(i,matrix);});object.instanceMatrix.needsUpdate=true;
 }
 return object;
}
function obstaclePart(b,group=equipment){
 const object=solidObject(b.geometry||{type:'box',min:b.min,max:b.max});
 object.traverse(o=>{if(o.isMesh)o.userData={label:b.id||'障碍物',partId:b.id,extraObstacle:true};});group.add(object);return object;
}
class SampledCurve extends THREE.Curve{
 constructor(points){super();this.points=points.map(vec);this.lengths=[0];for(let i=1;i<points.length;i++)this.lengths.push(this.lengths[i-1]+this.points[i].distanceTo(this.points[i-1]));}
 getPoint(t,target=new THREE.Vector3()){
  const distance=t*this.lengths.at(-1);let low=1,high=this.lengths.length-1;
  while(low<high){const mid=(low+high)>>1;if(this.lengths[mid]<distance)low=mid+1;else high=mid;}
  const i=low,span=this.lengths[i]-this.lengths[i-1];return target.copy(this.points[i-1]).lerp(this.points[i],span>1e-10?(distance-this.lengths[i-1])/span:0);
 }
}
function tube(points,r,color,highlight=false){
 const curve=new SampledCurve(points),geo=new THREE.TubeGeometry(curve,Math.min(4096,Math.max(80,points.length*3)),r,12,false);
 return new THREE.Mesh(geo,material(color,{roughness:highlight?.3:.45,metalness:highlight?.18:.6,emissive:highlight?'#562c05':'#000000',emissiveIntensity:.2}));
}
function partCenter(part){if(part.center)return vec(part.center);if(part.a)return vec(part.a).add(vec(part.b)).multiplyScalar(.5);return vec(part.points[Math.floor(part.points.length/2)]);}
function addLabel(text,anchor,kind='part',height=0){
 const el=document.createElement('span');el.className='model-label '+kind;el.textContent=text;labelLayer.append(el);labels.push({el,anchor,height,position:anchor.clone().addScaledVector(camera.up,height),kind});
}
function clearLabels(kind){labels=labels.filter(x=>{if(!kind||x.kind===kind){x.el.remove();return false;}return true;});}
function gaugeDial(part){
 const surface=document.createElement('canvas');surface.width=surface.height=256;const c=surface.getContext('2d');
 c.fillStyle='#f8f8f3';c.fillRect(0,0,256,256);c.translate(128,128);c.strokeStyle='#40505a';c.lineWidth=3;
 for(let i=0;i<=30;i++){const a=(.75+i/30*1.5)*Math.PI;c.beginPath();c.moveTo(Math.cos(a)*(i%5?88:80),Math.sin(a)*(i%5?88:80));c.lineTo(Math.cos(a)*102,Math.sin(a)*102);c.stroke();}
 c.fillStyle='#52636d';c.font='21px sans-serif';c.textAlign='center';c.fillText('MPa',0,64);c.fillText('0',-67,61);c.fillText('1.0',70,61);
 c.strokeStyle='#b84934';c.lineWidth=6;c.beginPath();c.moveTo(12,13);c.lineTo(-50,-63);c.stroke();c.fillStyle='#384956';c.beginPath();c.arc(0,0,10,0,Math.PI*2);c.fill();
 const texture=new THREE.CanvasTexture(surface);texture.colorSpace=THREE.SRGBColorSpace;
 const dial=new THREE.Mesh(new THREE.CircleGeometry(part.radius,48),new THREE.MeshBasicMaterial({map:texture,side:THREE.DoubleSide,polygonOffset:true,polygonOffsetFactor:-2,polygonOffsetUnits:-2}));
 dial.position.set(part.a[0],Math.min(part.a[1],part.b[1]),part.a[2]);dial.rotation.x=Math.PI/2;return dial;
}
function makePart(part,token){
 // Archived models can use a content-addressed URL instead of the catalogue
 // route. Select the compact STEP display from the preserved catalogue/SKU,
 // without changing the archived part, its transform or validation geometry.
 if(part.shape==='mesh'&&part.category==='fitting'&&['swagelok-316-rt/2.0','instrumentation-316-rt/3.0'].includes(part.fitting_catalog)&&/^(?:SS-(?:8|10|12)M0-|CBTM8M-4R-S316$)/.test(part.part_number||'')){
  part={...part,positions:undefined,indices:undefined,url:'/api/fittings/'+encodeURIComponent(part.part_number)+'/display.json?catalogue='+encodeURIComponent(part.fitting_catalog)+'&mesh=planning'};
 }
 let object;
 if(part.shape==='point_cloud'){
  if(!meshCache.has(part.url))meshCache.set(part.url,fetch(part.url).then(r=>{if(!r.ok)throw Error('点云资源读取失败');return r.json();}).then(data=>{
   const geo=new THREE.BufferGeometry(),positions=new Float32Array(data.positions);geo.setAttribute('position',new THREE.BufferAttribute(positions,3));
   if(data.colors)geo.setAttribute('color',new THREE.Float32BufferAttribute(data.colors,3));
   else{const colors=new Float32Array(positions.length),lo=data.bounds[0][2],span=Math.max(1,data.bounds[1][2]-lo);for(let i=0;i<positions.length;i+=3){const h=(positions[i+2]-lo)/span;colors[i]=.25+.3*h;colors[i+1]=.38+.27*h;colors[i+2]=.47+.24*h;}geo.setAttribute('color',new THREE.BufferAttribute(colors,3));}
   geo.computeBoundingSphere();return geo;
  }));
  const resource=meshCache.get(part.url);currentResources.add(resource);resource.catch(()=>{if(meshCache.get(part.url)===resource)meshCache.delete(part.url);if(token===meshRevision)geometryKey='';});
  resource.then(geo=>{if(disposed||token!==meshRevision)return;
   const cloud=new THREE.Points(geo,new THREE.PointsMaterial({size:1.65,vertexColors:true,sizeAttenuation:true}));
   cloud.userData={label:part.label+' · '+part.point_count+'个显示点',partId:part.id,category:'point_cloud',sharedGeometry:true};
   equipment.add(cloud);viewer.pointCloudLoaded={source_sha256:part.source_sha256,count:geo.attributes.position.count};setTransparency();render();
  }).catch(()=>{if(disposed||token!==meshRevision)return;ui('viewer-status').textContent='点云显示资源读取失败，请重新导入原PLY；碰撞输入仍保留。';});
 }
 else if(part.shape==='box')object=addBox(equipment,part.center.map((x,i)=>x-part.size[i]/2),part.center.map((x,i)=>x+part.size[i]/2),part.color,part.category==='keepout'?.12:1);
 else if(part.shape==='cylinder'){object=part.id.endsWith('face')?gaugeDial(part):cylinder(part.a,part.b,part.radius,part.color);equipment.add(object);}
 else if(part.shape==='tube'){object=tube(part.points,part.radius,part.color);equipment.add(object);}
 else if(part.shape==='sphere'||part.shape==='capsule'){object=solidObject({...part,type:part.shape},part.color);equipment.add(object);}
 else if(part.shape==='voxel_grid'){object=solidObject(part.geometry,part.color);equipment.add(object);}
 else if(part.shape==='mesh'&&part.positions){
  object=part.category==='fitting'&&part.part_number
   ?new THREE.Mesh(cadDisplayGeometry(part.positions,part.indices),material(part.color,{side:THREE.DoubleSide}))
   :solidObject({type:'mesh',vertices:Array.from({length:part.positions.length/3},(_,i)=>part.positions.slice(i*3,i*3+3)),triangles:Array.from({length:part.indices.length/3},(_,i)=>part.indices.slice(i*3,i*3+3))},part.color);
  equipment.add(object);
 }
 else if(part.shape==='mesh'){
  // Apply the display choice here so saved tasks and every shared viewer agree.
  // Keep the original URL and provenance in saved results unchanged.
  let meshUrl=part.url;
  if(part.category==='fitting'&&part.part_number&&/^\/api\/fittings\/SS-(?:8|10|12)M0-/.test(meshUrl)){
   const parsed=new URL(meshUrl,location.origin);
   if(parsed.pathname.endsWith('/display.json')){parsed.searchParams.set('mesh','planning');meshUrl=parsed.pathname+parsed.search;}
  }
  if(!meshCache.has(meshUrl))meshCache.set(meshUrl,fetch(meshUrl).then(r=>{if(!r.ok)throw Error('模型文件加载失败');return r.json();}).then(data=>{
   if(data.metadata?.schema==='manufacturer-fitting-display/1.0')return cadDisplayGeometry(data.positions,data.indices);
   const geo=new THREE.BufferGeometry();geo.setAttribute('position',new THREE.Float32BufferAttribute(data.positions,3));geo.setIndex(data.indices);geo.computeVertexNormals();return geo;
  }));
  const resource=meshCache.get(meshUrl);currentResources.add(resource);resource.catch(()=>{if(meshCache.get(meshUrl)===resource)meshCache.delete(meshUrl);if(token===meshRevision)geometryKey='';});
  resource.then(geo=>{if(disposed||token!==meshRevision)return;
   const cad=new THREE.Mesh(geo,material(part.color,{side:THREE.DoubleSide}));cad.userData={label:part.label,partId:part.id,sharedGeometry:true,category:part.category};
   const placement=new THREE.Group();placement.position.set(...part.center);placement.userData={...cad.userData};
   if(part.rotation_matrix){const r=part.rotation_matrix;placement.setRotationFromMatrix(new THREE.Matrix4().set(r[0][0],r[0][1],r[0][2],0,r[1][0],r[1][1],r[1][2],0,r[2][0],r[2][1],r[2][2],0,0,0,0,1));}
   else placement.rotation.z=part.rotation_z||0;
   cad.position.set(...part.source_center.map(x=>-x));placement.add(cad);equipment.add(placement);setTransparency();render();
  }).catch(()=>{if(disposed||token!==meshRevision)return;ui('viewer-status').textContent='厂家表面加载失败；包络与算法输入仍保留。';});
 }
 if(object){object.userData={label:part.label,partId:part.id,category:part.category};if(part.category==='keepout')object.renderOrder=2;}
 const chosen=['actuator-body','drive-box','rotork-gta143','filter-head','positioner','solenoid-body','installed-tube','valve-body','upper-tray'];
 if(chosen.includes(part.id)||(part.category==='fitting'&&part.id.endsWith('/body')))addLabel(part.label,partCenter(part),'part',24);
}
function setTransparency(){
 const ghost=ui('ghost-equipment').checked;
 equipment.traverse(o=>{if((o.isMesh||o.isPoints)&&o.material){const keepout=o.userData.category==='keepout',cloud=o.userData.category==='point_cloud';const opacity=keepout?.12:o.userData.extraObstacle?.25:cloud?Math.min(cloudOpacity,ghost?.24:1):ghost?.24:1;o.material.transparent=opacity<1;o.material.opacity=opacity;o.material.depthWrite=!o.material.transparent;}});
}
function rebuildProxies(p){
 release(proxies);release(broadphase);
 for(const b of p.obstacles||[]){
  const object=solidObject(b.geometry||{type:'box',min:b.min,max:b.max});
  const meshes=[];object.traverse(o=>{if(o.isMesh)meshes.push(o);});
  for(const mesh of meshes){mesh.material.dispose();mesh.material=material('#d18a21',{transparent:true,opacity:.14,depthWrite:false,side:THREE.DoubleSide,polygonOffset:true,polygonOffsetFactor:-2,polygonOffsetUnits:-2});if(!mesh.isInstancedMesh){const edge=new THREE.LineSegments(new THREE.EdgesGeometry(mesh.geometry),new THREE.LineBasicMaterial({color:'#c27a11',transparent:true,opacity:.8}));mesh.add(edge);}}
  proxies.add(object);
  const shape=new THREE.BoxGeometry(...b.min.map((v,k)=>b.max[k]-v)),edge=new THREE.LineSegments(new THREE.EdgesGeometry(shape),new THREE.LineBasicMaterial({color:'#738494',transparent:true,opacity:.45}));shape.dispose();edge.position.set(...b.min.map((v,k)=>(v+b.max[k])/2));broadphase.add(edge);
 }
 proxies.visible=ui('show-envelopes').checked;
 broadphase.visible=ui('show-broadphase').checked;
}
function setView(view='iso',bounds=fitBox){
 currentView=view;
 if(bounds.isEmpty())return;const center=bounds.getCenter(new THREE.Vector3()),size=bounds.getSize(new THREE.Vector3());
 placeFloor();
 const radius=size.length()/2,distance=Math.max(options.minFitDistance??180,radius/Math.sin(THREE.MathUtils.degToRad(camera.fov/2))*1.07);
 let direction=view==='top'?new THREE.Vector3(.0001,-.001,1):view==='front'?new THREE.Vector3(0,-1,.001):view==='side'?new THREE.Vector3(1,0,.001):new THREE.Vector3(.85,-1.6,.85).normalize();
 direction.applyQuaternion(frameRotation);
 camera.position.copy(center).addScaledVector(direction,distance);camera.near=.5;camera.far=Math.max(5000,distance*8);camera.updateProjectionMatrix();controls.target.copy(center);controls.update();render();
}
// Camera framing is independent of scene fitBox, floor placement and geometry.
function routeFocusPoints(){
 if(focusSelection?.tubes){const chosen=focusSelection.tubes.find(t=>t.id===focusSelection.selectedTube);return (chosen?[chosen]:focusSelection.tubes).flatMap(t=>t.points||[]);}
 return focusSelection?.points||[];
}
function syncFocusPorts(p){
 focusPorts=p.network_ports||[{id:'S',label:'起点',position:p.start},{id:'E',label:'终点',position:p.end}];
 const select=options.controls?.['focus-port'];if(!select)return;
 const signature=JSON.stringify(focusPorts.map((port,i)=>[port.id??String(i),port.label]));
 if(select.dataset.portSignature!==signature){const selectedId=select.selectedOptions[0]?.dataset.portId;select.replaceChildren(...focusPorts.map((port,i)=>{const option=new Option(port.id?(port.label&&port.label!==port.id?port.id+' · '+port.label:port.id):port.label||'气口 '+(i+1),String(i));option.dataset.portId=port.id??String(i);return option;}));const index=focusPorts.findIndex((port,i)=>(port.id??String(i))===selectedId);if(index>=0)select.value=String(index);select.dataset.portSignature=signature;}
 select.disabled=!focusPorts.length;ui('focus-port-button').disabled=!focusPorts.length;
}
function focusScene(){if(drag||fitBox.isEmpty())return false;setView(currentView);return true;}
function focusRoute(){if(drag)return false;const points=routeFocusPoints();if(!points.length)return false;const bounds=new THREE.Box3();for(const point of points)bounds.expandByPoint(vec(point));bounds.expandByScalar(Math.max(8,(lastP?.diameter_mm||8)*2));setView(currentView,bounds);return true;}
function focusPort(index=0){if(drag)return false;const port=focusPorts[index];if(!port?.position)return false;const bounds=new THREE.Box3().setFromCenterAndSize(vec(port.position),new THREE.Vector3(100,100,100));setView(currentView,bounds);return true;}
function setCloudOpacity(value){const amount=Number(value);if(!Number.isFinite(amount))return;cloudOpacity=Math.max(0,Math.min(1,amount));ui('cloud-opacity').value=String(Math.round(cloudOpacity*100));ui('cloud-opacity-value').textContent=Math.round(cloudOpacity*100)+'%';setTransparency();render();}
listen(ui('focus-scene'),'click',focusScene);
listen(ui('focus-route'),'click',focusRoute);
listen(ui('focus-port-button'),'click',()=>focusPort(Number(ui('focus-port').value)));
listen(ui('cloud-opacity'),'input',()=>setCloudOpacity(Number(ui('cloud-opacity').value)/100));
function render(){
 if(disposed)return;
 const rect=host.getBoundingClientRect();if(!rect.width)return;
 if(canvas.width!==Math.round(rect.width*renderer.getPixelRatio())||canvas.height!==Math.round(rect.height*renderer.getPixelRatio()))renderer.setSize(rect.width,rect.height,false);
 camera.aspect=rect.width/rect.height;camera.updateProjectionMatrix();for(const obj of route.children)if(obj.userData.group)obj.visible=!visibleGroups||visibleGroups.includes(obj.userData.group);renderer.render(scene,camera);
 const names=ui('show-part-names').checked;
 for(const x of labels){const enabled=x.kind==='port'?(portNames?.checked??true):(x.kind==='placement'||x.kind==='snap'||names);
  const p=x.position.clone().project(camera),visible=p.z>-1&&p.z<1&&Math.abs(p.x)<.94&&Math.abs(p.y)<.92&&enabled&&!(drag?.moved&&x.kind==='part');
  x.el.hidden=!visible;x.el.style.left=((p.x+1)*rect.width/2)+'px';x.el.style.top=((-p.y+1)*rect.height/2)+'px';
 }
}
function update(p,selected,assembly){
 if(disposed)return;let savedCamera=options.preserveCamera&&viewer.initialized&&!needRouteFit?getCamera():null;
 lastP=p;model=assembly;focusSelection=selected;syncFocusPorts(p);
 ui('focus-scene').disabled=false;ui('focus-route').disabled=!routeFocusPoints().length;
 const cloud=p.point_cloud||assembly?.point_cloud;
 const nextFrameKey=cloud?'bending-cloud-up-'+cloud.source_sha256:null;
 frameBar.hidden=!cloud;frameBar.style.display=cloud?'inline-flex':'none';ui('cloud-opacity-control').hidden=!cloud;
 if(nextFrameKey!==cloudFrameKey){savedCamera=null;
  cloudFrameKey=nextFrameKey;let axis=cloud?'-Z':'+Z';
  if(cloudFrameKey)try{const saved=localStorage.getItem(cloudFrameKey);if(UP_AXES.includes(saved))axis=saved;}catch{}
  applyUpAxis(axis);
 }
 const key=JSON.stringify([assembly?.geometry_sha256,p.obstacles,p.diameter_mm,p.clearance_mm]);
 if(key!==geometryKey){
  const changedModel=(assembly?.view_key||assembly?.geometry_sha256)!==viewer?.viewKey;
  geometryKey=key;meshRevision++;currentResources=new Set();release(equipment);clearLabels();fitBox.makeEmpty();
  for(const b of p.obstacles||[]){fitBox.expandByPoint(vec(b.min));fitBox.expandByPoint(vec(b.max));}
  fitBox.expandByPoint(vec(p.start));fitBox.expandByPoint(vec(p.end));
  for(const port of p.network_ports||[])fitBox.expandByPoint(vec(port.position));
  for(const v of selected?.network_extent||[])fitBox.expandByPoint(vec(v));
  if(assembly){for(const part of assembly.parts)makePart(part,meshRevision);
   for(const b of p.extra_obstacles||[])if(!assembly.parts.some(part=>part.id===b.id||part.id?.startsWith(b.id+'/')))obstaclePart(b);
  }else for(const b of p.obstacles||[])obstaclePart(b);
  rebuildProxies(p);setTransparency();
  if(grid){scene.remove(grid);grid.geometry.dispose();grid.material.dispose();}
  const span=Math.max(500,...fitBox.getSize(new THREE.Vector3()).toArray())*1.8;
  grid=new THREE.GridHelper(span,20,'#bccbda','#e1e7ef');placeFloor();scene.add(grid);
  if(changedModel||!viewer?.initialized){setView(assembly?.preferred_view);needRouteFit=true;}
  if(viewer){viewer.modelHash=assembly?.geometry_sha256;viewer.viewKey=assembly?.view_key||assembly?.geometry_sha256;viewer.initialized=true;}
 }
 const pathKey=JSON.stringify([selected?.id,selected?.points,selected?.tubes,selected?.selectedTube,selected?.placement_changes,p.network_ports,p.start,p.end,p.diameter_mm]);
 if(pathKey!==selectedKey){hint.hidden=true;selectedKey=pathKey;release(route);release(markers);clearLabels('port');clearLabels('placement');
  if(selected?.tubes){
   for(const change of selected.placement_changes||[]){
    const before=change.before,after=change.after;
    for(const part of before.parts){let ghost;if(part.shape==='box'){ghost=new THREE.Mesh(new THREE.BoxGeometry(...part.size),new THREE.MeshBasicMaterial({color:'#138d9c',wireframe:true,transparent:true,opacity:.8,depthTest:false}));ghost.position.set(...part.center);}else if(part.shape==='cylinder'){ghost=cylinder(part.a,part.b,part.radius,'#138d9c');ghost.material.dispose();ghost.material=new THREE.MeshBasicMaterial({color:'#138d9c',wireframe:true,transparent:true,opacity:.45,depthTest:false});}if(ghost){ghost.renderOrder=5;route.add(ghost);}}
    const from=vec(before.center),delta=vec(after.center).sub(from),length=delta.length();
    if(length>1e-6){const arrow=new THREE.ArrowHelper(delta.normalize(),from,length,'#e54436',Math.min(10,length*.25),Math.min(5,length*.12));arrow.traverse(o=>{if(o.material){o.material.depthTest=false;o.material.transparent=true;o.renderOrder=6;}});route.add(arrow);addLabel(change.id+' 移动 '+length.toFixed(1)+' mm',from.clone().addScaledVector(delta,length/2),'placement',18);}
   }
   const groups=[...new Set((p.network_ports||[]).map(v=>v.group))],colors=['#ee952b','#2589cd','#aa66cf','#24a68e','#db667b','#5f75c7','#8b973b','#b27745'];
   for(const t of selected.tubes){const chosen=t.id===selected.selectedTube;
    const mesh=tube(t.points,(p.diameter_mm||8)/2,colors[groups.indexOf(t.group)%colors.length]||colors[0],chosen);
    mesh.userData={label:t.id+' · '+t.group+' · '+t.connection.join(' ↔ '),tubeId:t.id,group:t.group};if(!chosen)mesh.material.emissiveIntensity=0;route.add(mesh);
    if(chosen){const geo=new THREE.BufferGeometry().setFromPoints(t.vertices.map(vec)),line=new THREE.Line(geo,new THREE.LineDashedMaterial({color:'#4c6077',dashSize:5,gapSize:5,transparent:true,opacity:.65}));line.computeLineDistances();route.add(line);}
    if(needRouteFit)for(const v of t.points)fitBox.expandByPoint(vec(v));
   }
   if(needRouteFit&&selected.tubes.length){for(const v of selected.network_extent||[])fitBox.expandByPoint(vec(v));setView(assembly?.preferred_view);needRouteFit=false;}
  }else if(selected?.points?.length>1){const pipe=tube(selected.points,(p.diameter_mm||8)/2,'#f19b29',true);pipe.userData.label='本次规划管件';route.add(pipe);
   if(needRouteFit){for(const v of selected.points)fitBox.expandByPoint(vec(v));setView();needRouteFit=false;}
  }else if(options.showEndpointGuide){const geo=new THREE.BufferGeometry().setFromPoints([vec(p.start),vec(p.end)]);const line=new THREE.Line(geo,new THREE.LineDashedMaterial({color:'#eda75a',dashSize:9,gapSize:6,transparent:true,opacity:.7}));line.computeLineDistances();route.add(line);}
  for(const [i,port] of (p.network_ports||[{position:p.start,label:'出口 S'},{position:p.end,label:'气口 E'}]).entries()){
   const v=port.position;
   const sphere=new THREE.Mesh(new THREE.SphereGeometry(options.portMarkerRadius??6,20,16),material(i?'#e8794a':'#0d9b86',{emissive:i?'#733819':'#074e45',emissiveIntensity:.3}));sphere.position.set(...v);markers.add(sphere);
   if((options.portAxes||p.point_cloud)&&port.axis)markers.add(new THREE.ArrowHelper(vec(port.axis),vec(v),p.point_cloud?35:10,'#bf612e',6,3));
   addLabel(options.portLabels?(port.label||port.id):p.network_ports?port.id:(port.label||port.id),vec(v),'port',options.portLabelOffset??18);
  }
 }
 if(savedCamera){needRouteFit=false;setCamera(savedCamera);}else render();
}
const raycaster=new THREE.Raycaster(),mouse=new THREE.Vector2();
const editOverlay=new THREE.Group();scene.add(editOverlay);
let editor=null,drag=null,suppressClick=false;
function setRay(event){const r=canvas.getBoundingClientRect();mouse.set((event.clientX-r.left)/r.width*2-1,-(event.clientY-r.top)/r.height*2+1);raycaster.setFromCamera(mouse,camera);}
function editorHandle(){
 release(editOverlay);
 if(!editor?.enabled)return;
 const f=editor.fittings.find(f=>f.id===editor.selected&&editor.movable.includes(f.id));if(!f)return;
 const handle=new THREE.Mesh(new THREE.SphereGeometry(17,20,12),new THREE.MeshBasicMaterial({color:'#168f9a',wireframe:true,depthTest:false,transparent:true,opacity:.8}));
 handle.position.set(...f.center);handle.renderOrder=20;handle.userData.editId=f.id;editOverlay.add(handle);render();
}
function guides(events,center){
 release(editOverlay);clearLabels('snap');
 for(const event of events){
  const length=Math.max(90,vec(event.target).distanceTo(vec(event.point))+35),axes=[0,1,2].filter(k=>k!==event.axis);
  for(const axis of axes){const a=[...event.point],b=[...event.point];a[axis]-=length;b[axis]+=length;
   const line=new THREE.Line(new THREE.BufferGeometry().setFromPoints([vec(a),vec(b)]),new THREE.LineDashedMaterial({color:'#078b93',dashSize:6,gapSize:4,depthTest:false,transparent:true,opacity:.85}));line.computeLineDistances();line.renderOrder=21;editOverlay.add(line);
  }
  const line=new THREE.Line(new THREE.BufferGeometry().setFromPoints([vec(event.target),vec(event.point)]),new THREE.LineBasicMaterial({color:'#078b93',depthTest:false}));line.renderOrder=21;editOverlay.add(line);
  addLabel(`${event.target_id} · ${'XYZ'[event.axis]}=${event.value.toFixed(1)}`,vec(event.point),'snap',22+events.indexOf(event)*16);
 }
}
listen(canvas,'pointerdown',event=>{
 if(!editor?.enabled||event.button!==0)return;
 setRay(event);
 const hit=raycaster.intersectObjects([...editOverlay.children,...equipment.children],true).find(h=>h.object.userData.editId||h.object.userData.category==='fitting');
 if(!hit)return;const d=hit.object.userData;
 const id=d.editId||editor.movable.filter(id=>d.partId===id||d.partId?.startsWith(id+'/')).sort((a,b)=>b.length-a.length)[0];
 const fitting=editor.fittings.find(f=>f.id===id);if(!fitting||!editor.movable.includes(id))return;
 const axes=editor.axes||[0,2],normal=new THREE.Vector3();
 if(axes.length===2)normal.setComponent([0,1,2].find(k=>!axes.includes(k)),1);
 else {camera.getWorldDirection(normal);normal.setComponent(axes[0],0);if(normal.length()<.01)return;normal.normalize();}
 const plane=new THREE.Plane().setFromNormalAndCoplanarPoint(normal,vec(fitting.center)),start=new THREE.Vector3();
 if(!raycaster.ray.intersectPlane(plane,start))return;
 event.preventDefault();event.stopImmediatePropagation();controls.enabled=false;pointerOrigin=null;suppressClick=true;
 canvas.setPointerCapture(event.pointerId);editor.selected=id;
 drag={id,fitting,plane,start,axes,center:[...fitting.center],result:null,moved:false,
  objects:equipment.children.filter(o=>o.userData.partId===id||o.userData.partId?.startsWith(id+'/')).map(o=>[o,o.position.clone()])};
 options.onFittingDragStart?.({id});highlight(id);
},true);
listen(canvas,'pointermove',event=>{
 if(!drag)return;event.preventDefault();event.stopImmediatePropagation();setRay(event);const point=new THREE.Vector3();
 if(!raycaster.ray.intersectPlane(drag.plane,point))return;
 const delta=point.sub(drag.start),proposed=drag.center.map((v,k)=>v+(drag.axes.includes(k)?delta.getComponent(k):0));
 const result=snapFitting(drag.fitting,proposed,editor.ports,editor.connections,{...editor.snap,axes:drag.axes});
 const shift=vec(result.center).sub(vec(drag.center));drag.moved=drag.moved||shift.length()>1e-6;drag.result=result;
 for(const [object,start] of drag.objects)object.position.copy(start).add(shift);
 if(drag.moved){route.visible=false;for(const x of labels)if(x.kind==='part')x.el.hidden=true;}
 guides(result.events,result.center);options.onFittingDragMove?.({id:drag.id,...result});render();
},true);
function finishDrag(event,cancelled=false){
 if(!drag)return;event.preventDefault();event.stopImmediatePropagation();
 const value=drag;drag=null;controls.enabled=true;if(canvas.hasPointerCapture(event.pointerId))canvas.releasePointerCapture(event.pointerId);
 clearLabels('snap');release(editOverlay);
 if(cancelled||!value.moved){for(const [object,start] of value.objects)object.position.copy(start);route.visible=true;editorHandle();}
 options.onFittingDragEnd?.({id:value.id,center:cancelled?value.center:(value.result?.center||value.center),events:value.result?.events||[],changed:value.moved&&!cancelled,cancelled});render();
}
listen(canvas,'pointerup',event=>finishDrag(event),true);
listen(canvas,'pointercancel',event=>finishDrag(event,true),true);
listen(canvas,'click',event=>{if(suppressClick){event.stopImmediatePropagation();suppressClick=false;}},true);
let pointerOrigin=null;
listen(canvas,'pointerdown',e=>pointerOrigin=[e.clientX,e.clientY]);
listen(canvas,'pointerup',e=>{
 if(!pointerOrigin||Math.hypot(e.clientX-pointerOrigin[0],e.clientY-pointerOrigin[1])>5)return;
 const rect=canvas.getBoundingClientRect();mouse.set((e.clientX-rect.left)/rect.width*2-1,-(e.clientY-rect.top)/rect.height*2+1);
 raycaster.setFromCamera(mouse,camera);const hit=raycaster.intersectObjects([...route.children,...equipment.children],true).find(h=>h.object.visible&&(h.object.userData.tubeId||h.object.userData.category==='fitting'));
 if(hit){const d=hit.object.userData,partId=d.tubeId||(options.fittingIds||[]).filter(id=>d.partId===id||d.partId.startsWith(id+'/')).sort((a,b)=>b.length-a.length)[0];
  if(partId){highlight(partId);options.onSelect?.({part_id:partId,point:hit.point.toArray(),camera:getCamera()});}
 }

});
listen(canvas,'pointermove',e=>{
 if(e.buttons){hint.hidden=true;return;}const rect=canvas.getBoundingClientRect();mouse.set((e.clientX-rect.left)/rect.width*2-1,-(e.clientY-rect.top)/rect.height*2+1);
 raycaster.setFromCamera(mouse,camera);const hit=raycaster.intersectObjects([...equipment.children,...route.children],true).find(h=>h.object.userData.label);
 hint.hidden=!hit;if(hit)hint.textContent=hit.object.userData.label;
});listen(canvas,'pointerleave',()=>hint.hidden=true);hint.hidden=true;
controls.addEventListener('change',cameraChanged);
const observer=new ResizeObserver(render);observer.observe(host);
for(const id of ['show-envelopes','show-broadphase','ghost-equipment','show-part-names'])listen(ui(id),'change',()=>{proxies.visible=ui('show-envelopes').checked;broadphase.visible=ui('show-broadphase').checked;setTransparency();render();});
listen(portNames,'change',()=>{try{localStorage.setItem('bending-show-port-names',String(portNames.checked));}catch{}render();});

function getCamera(){return {position:camera.position.toArray(),target:controls.target.toArray(),up:camera.up.toArray(),scene_up_axis:upAxis,fov:camera.fov,near:camera.near,far:camera.far};}
function setCamera(value){if(!value?.position||!value?.target)return;syncing=true;if(UP_AXES.includes(value.scene_up_axis))applyUpAxis(value.scene_up_axis);else if(value.up){const axis=UP_AXES.find(a=>vec(viewFrame(a).up).distanceTo(vec(value.up))<1e-7);if(axis)applyUpAxis(axis);}camera.position.set(...value.position);controls.target.set(...value.target);camera.fov=value.fov||38;camera.near=value.near||.5;camera.far=value.far||50000;controls.update();render();syncing=false;}
function fit(points,view='iso'){fitBox.makeEmpty();for(const p of points)fitBox.expandByPoint(vec(p));setView(view);needRouteFit=false;}
function highlight(id){for(const group of [route,equipment])group.traverse(o=>{if(!o.isMesh||!o.material?.emissive)return;const d=o.userData,chosen=d.tubeId===id||d.partId===id||d.partId?.startsWith(id+'/');o.material.emissive.set(chosen?'#914200':'#000000');o.material.emissiveIntensity=chosen?.5:0;});render();}
 Object.assign(viewer,{update,setView,setUpAxis,canvas,modelHash:null,initialized:false,render,getCamera,setCamera,fit,highlight,focusScene,focusRoute,focusPort,setCloudOpacity,
 setFittingEditor(value){editor=value;route.visible=!value?.hideRoutes;clearLabels('snap');editorHandle();},
 whenReady(){const token=meshRevision;return Promise.all([...currentResources]).then(()=>{if(disposed||token!==meshRevision)throw Error('场景已切换，忽略旧模型就绪回调');render();return token;});},
 resetFraming(){viewer.initialized=false;needRouteFit=true;geometryKey='';},
 onCameraChange(fn){cameraListeners.add(fn);return ()=>cameraListeners.delete(fn);},
 diagnostics(){return {disposed,geometry_count:renderer.info.memory.geometries,texture_count:renderer.info.memory.textures,ui_listeners:listeners.length,cached_meshes:meshCache.size};},
 setGroups(groups){visibleGroups=groups;render();},
 setFittingIds(ids){options.fittingIds=ids;},
 screenshot(){render();return canvas.toDataURL('image/png');},
 dispose(){if(disposed)return;disposed=true;meshRevision++;observer.disconnect();for(const off of listeners)off();listeners.length=0;cameraListeners.clear();controls.dispose();release(equipment);release(route);release(proxies);release(broadphase);release(markers);release(editOverlay);if(grid){scene.remove(grid);grid.geometry.dispose();grid.material.dispose();}for(const promise of meshCache.values())promise.then(g=>g.dispose()).catch(()=>{});meshCache.clear();renderer.dispose();renderer.forceContextLoss?.();canvas.remove();hint.remove();labelLayer.remove();frameBar.remove();}
});
return viewer;
}
