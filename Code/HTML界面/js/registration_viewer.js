'use strict';

const DATA = JSON.parse(document.getElementById('viewer-data').textContent);
const byId = id => document.getElementById(id);
const palette = ['#55b6ff', '#57dcaa', '#ffbd59', '#cb8cff'];
const axisColors = [[1, .12, .12], [.12, 1, .3], [.18, .42, 1]];
const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255);
const add = (a, b) => a.map((v, i) => v + b[i]);
const mul = (a, s) => a.map(v => v * s);
const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
const unit = v => mul(v, 1 / Math.hypot(...v));
const visibleParts = () => selected < 0 ? DATA.parts : [DATA.parts[selected]];
const esc = text => String(text).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const number = (n, digits = 2) => n == null ? '—' : n.toFixed(digits);

function decode(text) {
    const bytes = Uint8Array.from(atob(text), c => c.charCodeAt(0));
    return new Float32Array(bytes.buffer);
}
for (const part of DATA.parts) {
    part.scene = decode(part.scene_data);
    part.model = decode(part.model_data);
    delete part.scene_data;
    delete part.model_data;
}

const canvas = byId('gl');
const gl = canvas.getContext('webgl', {antialias: true, alpha: false});
function showError(message) {
    byId('error').style.display = 'block';
    byId('error').textContent = message;
}
window.addEventListener('error', e => showError('3D 显示错误：' + e.message));
if (!gl) {
    showError('当前浏览器未启用 WebGL，请用支持 WebGL 的 Edge 或 Chrome 打开。');
    throw new Error('WebGL unavailable');
}
function shader(type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
    return shader;
}
const vertexShader = shader(gl.VERTEX_SHADER, `
attribute vec3 position;
attribute vec3 color;
uniform vec3 center;
uniform vec2 pan;
uniform mat3 viewRotation;
uniform mat4 objectTransform;
uniform float depthRange;
uniform float zoom;
uniform float aspect;
uniform float pointSize;
varying vec3 vertexColor;
void main() {
    vec3 p = (objectTransform * vec4(position,1.0)).xyz - center;
    vec3 q = viewRotation * p;
    gl_Position = vec4((q.x + pan.x)*zoom/aspect, (q.y + pan.y)*zoom, -q.z/depthRange, 1.0);
    gl_PointSize = pointSize;
    vertexColor = color;
}`);
const fragmentShader = shader(gl.FRAGMENT_SHADER, `
precision mediump float;
uniform bool roundPoint;
varying vec3 vertexColor;
void main() {
    // gl_PointCoord is valid ONLY for points. Meshes must never use this mask.
    if (roundPoint) {
        vec2 p = gl_PointCoord - vec2(0.5);
        if (dot(p,p) > 0.25) discard;
    }
    gl_FragColor = vec4(vertexColor, 1.0);
}`);
const program = gl.createProgram();
gl.attachShader(program, vertexShader);
gl.attachShader(program, fragmentShader);
gl.linkProgram(program);
if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
gl.useProgram(program);
const attribute = {position: gl.getAttribLocation(program, 'position'), color: gl.getAttribLocation(program, 'color')};
const uniforms = Object.fromEntries(['center','pan','viewRotation','objectTransform','depthRange','zoom','aspect','pointSize','roundPoint'].map(k => [k, gl.getUniformLocation(program, k)]));
gl.enable(gl.DEPTH_TEST);
gl.depthFunc(gl.LEQUAL);
gl.clearColor(.031, .047, .075, 1);
let selected = -1, zoom = 1, pan = [0, 0], rawClouds = [], sourceRawFiles = [], loadToken = 0;
let center = DATA.center.slice(), axisLength = .025, pointSize = 1, pending = false;
let pointLayer, previewPointLayer, poseLayer, labelData = [], checkGlError = true;
let modelLayers=[];
const identityObject=PoseEditing.columnMajor(PoseEditing.identity());
let poseDrag=null,poseHover=null,pendingPosePointer=null;
const previewPointLimit = 250000;
function quaternionUnit(q){const n=Math.hypot(...q);return q.map(v=>v/n);}
function quaternionMultiply(a,b){
    const [x,y,z,w]=a,[u,v,s,t]=b;
    return quaternionUnit([w*u+x*t+y*s-z*v,w*v-x*s+y*t+z*u,w*s+x*v-y*u+z*t,w*t-x*u-y*v-z*s]);
}
function presetRotation(yaw,pitch){
    return quaternionMultiply([Math.sin((Math.PI+pitch)/2),0,0,Math.cos((Math.PI+pitch)/2)],[0,Math.sin(yaw/2),0,Math.cos(yaw/2)]);
}
function quaternionMatrix(q){
    const [x,y,z,w]=q;
    return new Float32Array([1-2*(y*y+z*z),2*(x*y+z*w),2*(x*z-y*w),2*(x*y-z*w),1-2*(x*x+z*z),2*(y*z+x*w),2*(x*z+y*w),2*(y*z-x*w),1-2*(x*x+y*y)]);
}
function quaternionBlend(a,b,t){
    let dot=a.reduce((sum,v,i)=>sum+v*b[i],0),end=b;
    if(dot<0){dot=-dot;end=b.map(v=>-v);}
    if(dot>.9995)return quaternionUnit(a.map((v,i)=>v+(end[i]-v)*t));
    const angle=Math.acos(Math.min(1,dot)),s=Math.sin(angle);
    return a.map((v,i)=>(v*Math.sin((1-t)*angle)+end[i]*Math.sin(t*angle))/s);
}
let rotation=presetRotation(-.35,-.22),targetRotation=rotation.slice(),viewMatrix=quaternionMatrix(rotation);
let targetPan=pan.slice(),targetZoom=zoom,depthRange=10,lastFrameTime=null,interactionUntil=0,drag=null;
function cameraMoving(){
    return Math.abs(1-Math.abs(rotation.reduce((s,v,i)=>s+v*targetRotation[i],0)))>1e-10||Math.abs(zoom/targetZoom-1)>1e-5||Math.hypot(pan[0]-targetPan[0],pan[1]-targetPan[1])*zoom>1e-5;
}
function settleCamera(){rotation=targetRotation.slice();pan=targetPan.slice();zoom=targetZoom;viewMatrix=quaternionMatrix(rotation);}
function advanceCamera(time){
    const dt=lastFrameTime==null?16:Math.min(64,Math.max(1,time-lastFrameTime)),alpha=1-Math.exp(-dt/35);
    lastFrameTime=time;
    rotation=quaternionBlend(rotation,targetRotation,alpha);
    pan=pan.map((v,i)=>v+(targetPan[i]-v)*alpha);
    // Interpolate view span so cursor-centred zoom remains anchored while easing.
    zoom=1/(1/zoom+(1/targetZoom-1/zoom)*alpha);
    if(!cameraMoving())settleCamera();else viewMatrix=quaternionMatrix(rotation);
}
function markInteraction(){interactionUntil=performance.now()+140;schedule();}
function trackballPoint(x,y){
    const rect=canvas.getBoundingClientRect(),radius=Math.max(1,Math.min(rect.width,rect.height)*.45);
    const u=(x-rect.left-rect.width/2)/radius,v=(rect.height/2-y+rect.top)/radius,d=u*u+v*v;
    return unit([u,v,d<=.5?Math.sqrt(1-d):.5/Math.sqrt(d)]);
}
function trackballDelta(a,b){
    const dot=a.reduce((s,v,i)=>s+v*b[i],0);
    if(dot<-.999999){const axis=unit(cross(a,Math.abs(a[0])<.8?[1,0,0]:[0,1,0]));return [...axis,0];}
    return quaternionUnit([...cross(a,b),1+dot]);
}

function makeLayer(positions, colors, mode) {
    checkGlError=true;
    const result = {mode, count: positions.length / 3, position: gl.createBuffer(), color: gl.createBuffer()};
    for (const [key, values] of [['position', positions], ['color', colors]]) {
        gl.bindBuffer(gl.ARRAY_BUFFER, result[key]);
        gl.bufferData(gl.ARRAY_BUFFER, values instanceof Float32Array?values:new Float32Array(values), gl.STATIC_DRAW);
    }
    return result;
}
function discardLayer(layer) {
    if (!layer) return;
    gl.deleteBuffer(layer.position);
    gl.deleteBuffer(layer.color);
}
function rebuildPoints() {
    const chunks=[];
    for(const item of modelLayers)discardLayer(item.layer);modelLayers=[];
    for (const part of visibleParts()) {
        PoseEditing.state(part);
        const sceneColor = rgb(palette[DATA.parts.indexOf(part) % palette.length]);
        for (const [show, values, color] of [
            [byId('showScene').checked, part.scene, sceneColor],
            [byId('showModel').checked, part.model, [1, .76, .55]]
        ]) {
            if (!show) continue;
            if(values===part.model){const colors=new Float32Array(values.length);for(let i=0;i<colors.length;i+=3)colors.set(color,i);modelLayers.push({part,layer:makeLayer(values,colors,gl.POINTS)});continue;}
            chunks.push({positions:values,color});
        }
    }
    if(byId('showRaw').checked)for(const cloud of rawClouds)chunks.push({positions:cloud.positions,colors:cloud.color});
    const size=chunks.reduce((sum,chunk)=>sum+chunk.positions.length,0),positions=new Float32Array(size),colors=new Float32Array(size);
    let offset=0;
    for(const chunk of chunks){
        positions.set(chunk.positions,offset);
        if(chunk.colors)colors.set(chunk.colors,offset);
        else for(let i=offset;i<offset+chunk.positions.length;i+=3)colors.set(chunk.color,i);
        offset+=chunk.positions.length;
    }
    discardLayer(pointLayer);
    discardLayer(previewPointLayer);previewPointLayer=null;
    pointLayer = makeLayer(positions, colors, gl.POINTS);
    const count=size/3;
    if(count>previewPointLimit){
        const p=new Float32Array(previewPointLimit*3),c=new Float32Array(previewPointLimit*3);
        for(let i=0;i<previewPointLimit;i++){
            const source=Math.round(i*(count-1)/(previewPointLimit-1))*3,target=i*3;
            for(let k=0;k<3;k++){p[target+k]=positions[source+k];c[target+k]=colors[source+k];}
        }
        previewPointLayer=makeLayer(p,c,gl.POINTS);
    }
}

// Pose geometry is made from shaded triangle tubes and cones, independent of point size.
function rebuildPoses() {
    const positions = [], colors = [];
    labelData = [];
    byId('labels').replaceChildren();
    function vertex(point, normal, color) {
        positions.push(...point);
        const light = .46 + .54 * Math.max(0, unit(normal).reduce((s, v, i) => s + v * [.3,-.45,.84][i], 0));
        colors.push(...color.map(v => v * light));
    }
    function triangle(a, b, c, normals, color) {
        vertex(a, normals[0], color); vertex(b, normals[1], color); vertex(c, normals[2], color);
    }
    function frustum(a, b, r0, r1, color) {
        const delta = add(b, mul(a, -1)), length = Math.hypot(...delta), direction = unit(delta);
        const u = unit(cross(direction, Math.abs(direction[0]) < .8 ? [1,0,0] : [0,1,0]));
        const v = cross(direction, u), segments = 16;
        function ring(t) { return add(mul(u, Math.cos(t)), mul(v, Math.sin(t))); }
        for (let i = 0; i < segments; i++) {
            const n0 = ring(2*Math.PI*i/segments), n1 = ring(2*Math.PI*(i+1)/segments);
            const a0=add(a,mul(n0,r0)), a1=add(a,mul(n1,r0)), b0=add(b,mul(n0,r1)), b1=add(b,mul(n1,r1));
            const normal0=unit(add(n0,mul(direction,(r0-r1)/length))), normal1=unit(add(n1,mul(direction,(r0-r1)/length)));
            triangle(a0,b0,a1,[normal0,normal0,normal1],color);
            triangle(a1,b0,b1,[normal1,normal0,normal1],color);
            triangle(a,a1,a0,[mul(direction,-1),mul(direction,-1),mul(direction,-1)],color);
        }
    }
    function torus(origin, u, v, color) {
        const radius = axisLength*.72, tube = axisLength*.013;
        const n = unit(cross(u,v)), segments=64, sides=8;
        function point(i,j) {
            const t=2*Math.PI*i/segments, a=2*Math.PI*j/sides;
            const radial=add(mul(u,Math.cos(t)),mul(v,Math.sin(t)));
            const normal=add(mul(radial,Math.cos(a)),mul(n,Math.sin(a)));
            return [add(origin,add(mul(radial,radius),mul(normal,tube))),normal];
        }
        for(let i=0;i<segments;i++) for(let j=0;j<sides;j++) {
            const a=point(i,j),b=point(i+1,j),c=point(i,j+1),d=point(i+1,j+1);
            triangle(a[0],b[0],c[0],[a[1],b[1],c[1]],color);
            triangle(c[0],b[0],d[0],[c[1],b[1],d[1]],color);
        }
    }
    function sphere(origin,radius,color) {
        const latitudes=14,longitudes=20;
        function point(i,j) {
            const phi=Math.PI*i/latitudes,theta=2*Math.PI*j/longitudes;
            const normal=[Math.sin(phi)*Math.cos(theta),Math.cos(phi),Math.sin(phi)*Math.sin(theta)];
            return [add(origin,mul(normal,radius)),normal];
        }
        for(let i=0;i<latitudes;i++)for(let j=0;j<longitudes;j++){
            const a=point(i,j),b=point(i+1,j),c=point(i,j+1),d=point(i+1,j+1);
            triangle(a[0],b[0],c[0],[a[1],b[1],c[1]],color);
            triangle(c[0],b[0],d[0],[c[1],b[1],d[1]],color);
        }
    }
    function frame(matrix, rings, part=null) {
        const origin=[matrix[3],matrix[7],matrix[11]];
        const basis=[0,1,2].map(i=>[matrix[i],matrix[4+i],matrix[8+i]]);
        sphere(origin,axisLength*.13,[.82,.86,.94]);
        for(let k=0;k<3;k++) {
            const active=poseDrag||poseHover;
            const axisColor=active?.part===part&&active.axis===k&&active.kind==='translate'?[1,1,0]:axisColors[k];
            const ringColor=active?.part===part&&active.axis===k&&active.kind==='rotate'?[1,1,0]:axisColors[k];
            const end=add(origin,mul(basis[k],axisLength));
            frustum(origin,add(origin,mul(basis[k],axisLength*.82)),axisLength*.018,axisLength*.018,axisColor);
            frustum(add(origin,mul(basis[k],axisLength*.8)),end,axisLength*.065,0,axisColor);
            if(rings) torus(origin,basis[(k+1)%3],basis[(k+2)%3],ringColor);
        }
    }
    for (const part of visibleParts()) {
        if (byId('showAxes').checked) frame(part.geo_matrix,byId('showRings').checked,part);
        labelData.push({text:part.name,position:[part.geo_matrix[3],part.geo_matrix[7],part.geo_matrix[11]],color:palette[DATA.parts.indexOf(part)%palette.length],axis:false});
    }
    if(byId('showGlobal').checked) frame([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1],false);
    discardLayer(poseLayer);
    poseLayer=makeLayer(positions,colors,gl.TRIANGLES);
}

function rotate(point) {
    const [x,y,z]=point.map((v,i)=>v-center[i]),m=viewMatrix;
    return [m[0]*x+m[3]*y+m[6]*z,m[1]*x+m[4]*y+m[7]*z,m[2]*x+m[5]*y+m[8]*z];
}
function screenPoint(point){
    const q=rotate(point),scale=zoom*canvas.clientHeight/2;
    return [canvas.clientWidth/2+(q[0]+pan[0])*scale,canvas.clientHeight/2-(q[1]+pan[1])*scale];
}
function pointerPoint(e){const rect=canvas.getBoundingClientRect();return [e.clientX-rect.left,e.clientY-rect.top];}
function distanceToSegment(point,a,b){
    const dx=b[0]-a[0],dy=b[1]-a[1],length=dx*dx+dy*dy;
    const t=length?Math.max(0,Math.min(1,((point[0]-a[0])*dx+(point[1]-a[1])*dy)/length)):0;
    return {distance:Math.hypot(point[0]-a[0]-dx*t,point[1]-a[1]-dy*t),t};
}
function pickPoseHandle(point){
    const part=DATA.parts[selected];if(!part||!byId('showAxes').checked)return null;
    const m=part.geo_matrix,origin=[m[3],m[7],m[11]],basis=[0,1,2].map(k=>[m[k],m[4+k],m[8+k]]);
    let hit=null;
    function consider(kind,axis,a,b,angle){
        const measure=distanceToSegment(point,a,b);
        if(measure.distance>9||hit&&measure.distance>=hit.distance)return;
        hit={part,kind,axis,distance:measure.distance,angle:angle==null?null:angle+measure.t*2*Math.PI/96};
    }
    for(let axis=0;axis<3;axis++){
        consider('translate',axis,screenPoint(add(origin,mul(basis[axis],axisLength*.18))),screenPoint(add(origin,mul(basis[axis],axisLength))));
        if(!byId('showRings').checked)continue;
        const u=basis[(axis+1)%3],v=basis[(axis+2)%3],radius=axisLength*.72;
        const ring=angle=>screenPoint(add(origin,add(mul(u,Math.cos(angle)*radius),mul(v,Math.sin(angle)*radius))));
        for(let i=0;i<96;i++)consider('rotate',axis,ring(i*2*Math.PI/96),ring((i+1)*2*Math.PI/96),i*2*Math.PI/96);
    }
    return hit;
}
function setPoseHover(hit){
    if(poseHover?.part===hit?.part&&poseHover?.axis===hit?.axis&&poseHover?.kind===hit?.kind)return;
    poseHover=hit;canvas.style.cursor=hit?'pointer':'';rebuildPoses();schedule();
}
function startPoseHandle(e){
    settleCamera();
    const start=pointerPoint(e),hit=pickPoseHandle(start);
    if(!hit){byId('poseEditStatus').textContent='请先选中工件，再按 Ctrl 点击坐标轴或已显示的旋转环。';return false;}
    const matrix=hit.part.geo_matrix.slice(),origin=[matrix[3],matrix[7],matrix[11]],o=screenPoint(origin);
    const basis=[0,1,2].map(k=>[matrix[k],matrix[4+k],matrix[8+k]]);
    const end=screenPoint(add(origin,mul(basis[hit.axis],axisLength))),axisScreen=[(end[0]-o[0])/axisLength,(end[1]-o[1])/axisLength];
    const ringU=screenPoint(add(origin,mul(basis[(hit.axis+1)%3],axisLength*.72))),ringV=screenPoint(add(origin,mul(basis[(hit.axis+2)%3],axisLength*.72)));
    const u=[ringU[0]-o[0],ringU[1]-o[1]],v=[ringV[0]-o[0],ringV[1]-o[1]],det=u[0]*v[1]-u[1]*v[0];
    const tangent=[-Math.sin(hit.angle||0)*u[0]+Math.cos(hit.angle||0)*v[0],-Math.sin(hit.angle||0)*u[1]+Math.cos(hit.angle||0)*v[1]];
    if(hit.kind==='translate'&&Math.hypot(...axisScreen)*axisLength<5||hit.kind==='rotate'&&Math.hypot(...tangent)<2){byId('poseEditStatus').textContent='当前方向投影太短，请转动视角后再拖拽。';return false;}
    PoseEditing.state(hit.part);
    poseDrag={...hit,pointer:e.pointerId,start,before:PoseEditing.snapshot(hit.part),matrix,origin:o,axisScreen,u,v,det,tangent,angle:0,lastAngle:null};
    if(hit.kind==='rotate'&&Math.abs(det)>Math.hypot(...u)*Math.hypot(...v)*.08){
        poseDrag.useEllipse=true;poseDrag.lastAngle=ringPointerAngle(poseDrag,start);
    }
    e.preventDefault();canvas.setPointerCapture(e.pointerId);poseHover=null;rebuildPoses();markInteraction();
    byId('poseEditStatus').textContent='正在'+(hit.kind==='translate'?'沿':'绕')+['X','Y','Z'][hit.axis]+'轴'+(hit.kind==='translate'?'平移':'旋转')+'；松开左键保存，Esc 取消。';
    return true;
}
function ringPointerAngle(state,point){
    const x=point[0]-state.origin[0],y=point[1]-state.origin[1];
    return Math.atan2((state.u[0]*y-state.u[1]*x)/state.det,(x*state.v[1]-y*state.v[0])/state.det);
}
function movePoseHandle(point){
    const s=poseDrag;if(!s)return;
    const dx=point[0]-s.start[0],dy=point[1]-s.start[1];let matrix,value;
    if(s.kind==='translate'){
        const [x,y]=s.axisScreen;value=(dx*x+dy*y)/(x*x+y*y);matrix=PoseEditing.translate(s.matrix,s.axis,value);
    }else{
        if(s.useEllipse){const angle=ringPointerAngle(s,point),delta=angle-s.lastAngle;s.angle+=Math.atan2(Math.sin(delta),Math.cos(delta));s.lastAngle=angle;}
        else{s.angle=(dx*s.tangent[0]+dy*s.tangent[1])/(s.tangent[0]**2+s.tangent[1]**2);}
        value=s.angle;matrix=PoseEditing.rotate(s.matrix,s.axis,value);
    }
    if(!PoseEditing.changed({geo_matrix:matrix},s.before))PoseEditing.restore(s.part,s.before);else PoseEditing.apply(s.part,matrix);
    rebuildPoses();showDetails();
    byId('poseEditStatus').textContent=['X','Y','Z'][s.axis]+(s.kind==='translate'?' 平移 '+(value*1000).toFixed(2)+' mm':' 旋转 '+(value*180/Math.PI).toFixed(2)+'°')+'；松开保存，Esc 取消。';
}
function notifyPoseEdit(part){
    refreshRegistrationParts();document.querySelectorAll('[data-card]').forEach(c=>c.classList.toggle('sel',Number(c.dataset.card)===selected));
    showDetails();rebuildPoses();schedule();
    window.dispatchEvent(new CustomEvent('viewer-pose-edited',{detail:{name:part.name,manual_adjusted:!!part.manual_adjusted}}));
}
function finishPoseHandle(cancel=false){
    const s=poseDrag;if(!s)return;
    if(!cancel&&pendingPosePointer)movePoseHandle(pendingPosePointer);
    pendingPosePointer=null;poseDrag=null;poseHover=null;
    if(cancel)PoseEditing.restore(s.part,s.before);
    const committed=!cancel&&PoseEditing.commit(s.part,s.before);
    if(canvas.hasPointerCapture(s.pointer))canvas.releasePointerCapture(s.pointer);
    canvas.style.cursor='';
    if(committed)notifyPoseEdit(s.part);else{showDetails();rebuildPoses();schedule();}
    byId('poseEditStatus').textContent=cancel?'已取消本次拖拽。':committed?'位姿已手动调整，CSV / 复制 JSON 使用最新位姿；配准指标待重新验证。':'位姿未改变。';
    markInteraction();
}
function fit(resetRotation=true) {
    if(poseDrag)finishPoseHandle(true);
    drag=null;interactionUntil=0;
    if(resetRotation)targetRotation=presetRotation(-.35,-.22);
    settleCamera();
    const lows=[Infinity,Infinity,Infinity], highs=[-Infinity,-Infinity,-Infinity];
    function include(p){for(let k=0;k<3;k++){lows[k]=Math.min(lows[k],p[k]);highs[k]=Math.max(highs[k],p[k]);}}
    function includePoints(values){for(let i=0;i<values.length;i+=3)for(let k=0;k<3;k++){lows[k]=Math.min(lows[k],values[i+k]);highs[k]=Math.max(highs[k],values[i+k]);}}
    for(const p of visibleParts()) {
        if(byId('showScene').checked)includePoints(p.scene);
        if(byId('showModel').checked){if(p.manual_adjusted){const transform=PoseEditing.modelTransform(p);for(let i=0;i<p.model.length;i+=3)include(PoseEditing.transform(transform,[p.model[i],p.model[i+1],p.model[i+2]]));}else includePoints(p.model);}
        const o=[p.geo_matrix[3],p.geo_matrix[7],p.geo_matrix[11]];
        if(byId('showAxes').checked) for(let k=0;k<3;k++){const d=[0,0,0];d[k]=axisLength*1.13;include(add(o,d));include(add(o,mul(d,-1)));}
    }
    if(byId('showRaw').checked)for(const cloud of rawClouds)includePoints(cloud.positions);
    if(byId('showGlobal').checked){include([0,0,0]);include([axisLength,axisLength,axisLength]);}
    if(!Number.isFinite(lows[0])){center=[0,0,0];targetPan=[0,0];targetZoom=1;depthRange=10;settleCamera();schedule();return;}
    center=lows.map((v,i)=>(v+highs[i])/2);pan=[0,0];
    depthRange=Math.max(.1,Math.hypot(...highs.map((v,i)=>v-lows[i]))*1.2);
    let mx=0,my=0;
    for(const x of [lows[0],highs[0]])for(const y of [lows[1],highs[1]])for(const z of [lows[2],highs[2]]){
        const p=rotate([x,y,z]);mx=Math.max(mx,Math.abs(p[0]));my=Math.max(my,Math.abs(p[1]));
    }
    const aspect=canvas.clientWidth/Math.max(canvas.clientHeight,1);
    targetPan=[0,0];targetZoom=.82/Math.max(mx/aspect,my,.005);settleCamera();
    schedule();
}
function resize() {
    const dpr=Math.min(devicePixelRatio||1,2);
    const width=Math.max(1,Math.round(canvas.clientWidth*dpr)),height=Math.max(1,Math.round(canvas.clientHeight*dpr));
    if(canvas.width!==width||canvas.height!==height){canvas.width=width;canvas.height=height;}
    gl.viewport(0,0,width,height);
}
function drawLayer(layer, round,transform=identityObject) {
    if(!layer||!layer.count)return;
    gl.uniform1i(uniforms.roundPoint,round?1:0);
    gl.uniformMatrix4fv(uniforms.objectTransform,false,transform);
    for(const key of ['position','color']){
        gl.bindBuffer(gl.ARRAY_BUFFER,layer[key]);gl.enableVertexAttribArray(attribute[key]);gl.vertexAttribPointer(attribute[key],3,gl.FLOAT,false,0,0);
    }
    gl.drawArrays(layer.mode,0,layer.count);
}
function render(time=performance.now()) {
    pending=false;advanceCamera(time);
    if(pendingPosePointer&&poseDrag){const point=pendingPosePointer;pendingPosePointer=null;movePoseHandle(point);}
    resize();gl.useProgram(program);
    gl.uniform3fv(uniforms.center,center);gl.uniform2fv(uniforms.pan,pan);gl.uniformMatrix3fv(uniforms.viewRotation,false,viewMatrix);gl.uniform1f(uniforms.depthRange,depthRange);
    gl.uniform1f(uniforms.zoom,zoom);gl.uniform1f(uniforms.aspect,canvas.width/canvas.height);
    gl.uniform1f(uniforms.pointSize,pointSize*Math.min(devicePixelRatio||1,2));
    gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    const interacting=!!drag||!!poseDrag||cameraMoving()||time<interactionUntil;
    drawLayer(interacting&&previewPointLayer?previewPointLayer:pointLayer,true);
    for(const item of modelLayers)drawLayer(item.layer,true,PoseEditing.columnMajor(PoseEditing.modelTransform(item.part)));
    if(byId('axesOnTop').checked)gl.clear(gl.DEPTH_BUFFER_BIT);
    drawLayer(poseLayer,false);
    const labels=byId('labels');
    for(const label of labelData){
        if(!label.axis&&!byId('showLabels').checked){if(label.element)label.element.hidden=true;continue;}
        const q=rotate(label.position),scale=zoom*canvas.clientHeight/2;
        const x=canvas.clientWidth/2+(q[0]+pan[0])*scale,y=canvas.clientHeight/2-(q[1]+pan[1])*scale;
        if(!label.element){const e=document.createElement('div');e.className='label'+(label.axis?' axis':'');e.textContent=label.text;e.style.borderColor=label.color;if(label.axis)e.style.color=label.color;labels.appendChild(e);label.element=e;}
        const e=label.element;e.hidden=x<0||y<0||x>canvas.clientWidth||y>canvas.clientHeight;e.style.left=x+'px';e.style.top=y+'px';
    }
    if(checkGlError){checkGlError=false;const error=gl.getError();if(error!==gl.NO_ERROR)showError('WebGL 绘制失败，错误码 '+error);}
    if(cameraMoving()||time<interactionUntil)schedule();else lastFrameTime=null;
}
function schedule(){if(!pending){pending=true;requestAnimationFrame(render);}}
function poseCsvCell(value){
    if(value==null)return '';
    if(typeof value==='number')return Number.isFinite(value)?String(value):'';
    let text=String(value);
    // Keep names/metadata as text when opened in Excel, including formula-like names.
    if(/^[\s\uFEFF]*[=+@-]/.test(text)||/^[\t\r\n]/.test(text))text="'"+text;
    return '"'+text.replace(/"/g,'""')+'"';
}
function buildPoseCsv(parts,frame){
    const header=['工件名称','场景坐标系','位姿方向','质量状态','quality_passed','X_mm','Y_mm','Z_mm','qw','qx','qy','qz','roll_deg','pitch_deg','yaw_deg','HALCON分数','场景覆盖率_0到1','模板支持率_0到1','匹配点RMSE_mm','manual_adjusted'];
    const rows=parts.map(p=>[
        p.name,frame,'几何中心→场景',p.manual_adjusted?'手动调整，待验证':p.quality_passed?'指标通过':'待确认',p.quality_passed===true,
        ...[0,1,2].map(i=>p.tmm?.[i]),...[0,1,2,3].map(i=>p.q?.[i]),
        ...[0,1,2].map(i=>p.rpy?.[i]),p.score,p.fit,p.support,p.rmse,!!p.manual_adjusted
    ]);
    // UTF-8 BOM and CRLF allow Excel to open Chinese column names directly.
    return '\uFEFF'+[header,...rows].map(row=>row.map(poseCsvCell).join(',')).join('\r\n')+'\r\n';
}
function exportPoseCsv(selectedOnly){
    const parts=selectedOnly?(DATA.parts[selected]?[DATA.parts[selected]]:[]):DATA.parts;
    const status=byId('exportPoseStatus');
    if(!parts.length){status.textContent=selectedOnly?'请先选择一个有配准结果的工件。':'当前没有可导出的配准位姿。';return;}
    try{
        const blob=new Blob([buildPoseCsv(parts,DATA.frame)],{type:'text/csv;charset=utf-8'});
        const url=URL.createObjectURL(blob),link=document.createElement('a');
        link.href=url;
        link.download='registration_poses_'+(selectedOnly?'selected_':'all_')+new Date().toISOString().replace(/[:.]/g,'-')+'.csv';
        try{document.body.appendChild(link);link.click();}
        finally{link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}
        status.textContent='已导出 '+parts.length+' 个工件位姿（位置 mm，角度 °），包含质量状态。';
    }catch(error){status.textContent='导出失败：'+error.message;}
}
function showDetails(){
    const details=byId('details');byId('copyPose').disabled=selected<0;
    byId('exportAllPoses').disabled=DATA.parts.length===0;
    byId('exportSelectedPose').disabled=!DATA.parts[selected];
    byId('exportPoseStatus').textContent='';
    const part=DATA.parts[selected];
    byId('undoPoseEdit').disabled=!part||!PoseEditing.state(part).history.length;
    byId('resetPoseEdit').disabled=!part?.manual_adjusted;
    if(selected<0){details.innerHTML='<span class="muted">总览显示所有工件的几何中心坐标系。选择一个工件可放大并查看数值位姿。</span>';return;}
    const p=DATA.parts[selected];
    details.innerHTML=`<b>${esc(p.name)}</b><div class="hint">几何中心 → 场景 · x/y/z（mm）</div><code>${p.tmm.map(v=>number(v)).join(' · ')}</code><div class="hint">qw,qx,qy,qz</div><code>${p.q.map(v=>number(v,4)).join(' · ')}</code><div class="hint">固定轴 XYZ RPY（度）</div><code>${p.rpy.map(v=>number(v)).join(' · ')}</code><div class="hint">${esc(DATA.frame)} · ${p.manual_adjusted?'手动调整，配准质量待重新验证':p.quality_passed?'达到当前质量阈值':'候选位姿，尚未通过质量检查'}</div>`;
}
function selectPart(value){
    if(poseDrag)finishPoseHandle(true);poseHover=null;pendingPosePointer=null;canvas.style.cursor='';
    selected=Number(value);byId('part').value=String(selected);
    document.querySelectorAll('[data-card]').forEach(c=>c.classList.toggle('sel',Number(c.dataset.card)===selected));
    showDetails();rebuildPoints();rebuildPoses();fit();
    byId('viewTitle').textContent=selected<0?'全部工件 · 独立几何中心坐标轴':DATA.parts[selected].name+' · 几何中心位姿';
    byId('copyStatus').textContent='';
}
const plyType={char:['i',1],int8:['i',1],uchar:['u',1],uint8:['u',1],short:['i',2],int16:['i',2],ushort:['u',2],uint16:['u',2],int:['i',4],int32:['i',4],uint:['u',4],uint32:['u',4],float:['f',4],float32:['f',4],double:['f',8],float64:['f',8]};
function readScalar(view,offset,type,littleEndian){
    switch(type){case 'char':case 'int8':return view.getInt8(offset);case 'uchar':case 'uint8':return view.getUint8(offset);case 'short':case 'int16':return view.getInt16(offset,littleEndian);case 'ushort':case 'uint16':return view.getUint16(offset,littleEndian);case 'int':case 'int32':return view.getInt32(offset,littleEndian);case 'uint':case 'uint32':return view.getUint32(offset,littleEndian);case 'float':case 'float32':return view.getFloat32(offset,littleEndian);case 'double':case 'float64':return view.getFloat64(offset,littleEndian);default:throw new Error('不支持的 PLY 字段类型：'+type);}
}
async function parsePlyFile(file,unitScale){
    const buffer=await file.arrayBuffer(),bytes=new Uint8Array(buffer);let end=-1;
    for(let i=0;i<Math.min(bytes.length,1024*1024)-10;i++)if(bytes[i]===101&&bytes[i+1]===110&&bytes[i+2]===100&&bytes[i+3]===95&&bytes[i+4]===104&&bytes[i+5]===101&&bytes[i+6]===97&&bytes[i+7]===100&&bytes[i+8]===101&&bytes[i+9]===114){end=i+10;while(end<bytes.length&&bytes[end]!==10)end++;if(end<bytes.length)end++;break;}
    if(end<0)throw new Error(file.name+'：找不到 end_header');
    const header=new TextDecoder('ascii').decode(bytes.subarray(0,end));
    const format=(header.match(/^format\s+(\S+)/m)||[])[1],count=Number((header.match(/^element\s+vertex\s+(\d+)/m)||[])[1]);
    if(!['ascii','binary_little_endian','binary_big_endian'].includes(format)||!Number.isSafeInteger(count)||count<1)throw new Error(file.name+'：PLY 格式或顶点数不支持');
    let inVertex=false,vertexElementIndex=-1,elementIndex=0,properties=[];
    for(const line of header.split(/\r?\n/)){
        const p=line.trim().split(/\s+/);
        if(p[0]==='element'){inVertex=p[1]==='vertex';if(inVertex)vertexElementIndex=elementIndex;elementIndex++;}
        else if(p[0]==='property'&&inVertex){if(p[1]==='list'||p.length!==3)throw new Error(file.name+'：不支持 vertex list 属性');if(!plyType[p[1]])throw new Error(file.name+'：不支持字段类型 '+p[1]);properties.push({type:p[1],name:p[2]});}
    }
    if(vertexElementIndex!==0)throw new Error(file.name+'：要求 PLY vertex 是第一个元素');
    const index=Object.fromEntries(properties.map((p,i)=>[p.name,i]));
    if(!['x','y','z'].every(n=>n in index))throw new Error(file.name+'：缺少 x/y/z 坐标');
    const scale=unitScale,positions=new Float32Array(count*3);let color=null;
    const colorNames=['red','green','blue'];if(colorNames.every(n=>n in index))color=new Float32Array(count*3);
    if(format==='ascii'){
        const rows=new TextDecoder().decode(bytes.subarray(end)).trim().split(/\r?\n/);
        if(rows.length<count)throw new Error(file.name+'：顶点数据不完整');
        for(let i=0;i<count;i++){
            const values=rows[i].trim().split(/\s+/);if(values.length<properties.length)throw new Error(file.name+'：顶点行格式错误 '+i);
            for(let k=0;k<3;k++){const value=Number(values[index[['x','y','z'][k]]])*scale;if(!Number.isFinite(value))throw new Error(file.name+'：坐标含无效值');positions[i*3+k]=value;}
            if(color)for(let k=0;k<3;k++){let v=Number(values[index[colorNames[k]]]);if(v>1.2)v/=255;color[i*3+k]=Math.max(0,Math.min(1,v));}
        }
    }else{
        const littleEndian=format==='binary_little_endian',view=new DataView(buffer),offsets=[],stride=properties.reduce((sum,p)=>{offsets.push(sum);return sum+plyType[p.type][1];},0);
        if(end+stride*count>buffer.byteLength)throw new Error(file.name+'：二进制顶点数据不完整');
        for(let i=0;i<count;i++){
            const base=end+i*stride;
            for(let k=0;k<3;k++){const prop=properties[index[['x','y','z'][k]]];const value=readScalar(view,base+offsets[index[prop.name]],prop.type,littleEndian)*scale;if(!Number.isFinite(value))throw new Error(file.name+'：坐标含无效值');positions[i*3+k]=value;}
            if(color)for(let k=0;k<3;k++){const prop=properties[index[colorNames[k]]];let value=readScalar(view,base+offsets[index[prop.name]],prop.type,littleEndian);if(value>1.2)value/=255;color[i*3+k]=Math.max(0,Math.min(1,value));}
        }
    }
    if(!color){color=new Float32Array(count*3);for(let i=0;i<count;i++)color.set([.78,.86,.96],i*3);}
    return {name:file.name,count,positions,color};
}
const parsedRawCache=new WeakMap();
let cropRawSource=null,cropRawLoaded=null;
function cachedRawCloud(file,scale){
    let scales=parsedRawCache.get(file);if(!scales){scales=new Map();parsedRawCache.set(file,scales);}
    if(!scales.has(scale))scales.set(scale,parsePlyFile(file,scale).catch(error=>{scales.delete(scale);throw error;}));
    return scales.get(scale);
}
function setCropRawSource(file){
    if(file===cropRawSource)return;
    cropRawSource=file;cropRawLoaded=null;++loadToken;
    rawClouds=[];sourceRawFiles=[];showRawList();rebuildPoints();schedule();
    byId('rawStatus').textContent=file?'已关联裁剪原始点云 '+file.name+'，进入 3D 配准时自动从缓存加载。':'请在点云裁剪页选择原始融合点云，或手动加载 PLY。';
}
async function syncCropRawCloud(){
    const file=cropRawSource;if(!file||cropRawLoaded===file)return;
    cropRawLoaded=file;byId('rawUnits').value='m';
    const ok=await loadRawFiles([file]);
    if(!ok&&cropRawSource===file)cropRawLoaded=null;
}
async function loadRawFiles(files){
    if(poseDrag)finishPoseHandle(true);
    const token=++loadToken,scale=byId('rawUnits').value==='mm'?.001:1;
    sourceRawFiles=files.slice();
    byId('rawStatus').textContent='正在本地读取 '+files.length+' 个 PLY…';
    try{
        const clouds=[];for(const file of files)clouds.push(await cachedRawCloud(file,scale));
        if(token!==loadToken)return false;
        rawClouds=clouds;byId('showRaw').checked=true;selected=-1;byId('part').value='-1';
        showDetails();document.querySelectorAll('[data-card]').forEach(card=>card.classList.remove('sel'));
        byId('rawList').innerHTML=clouds.map((cloud,i)=>`<div class="card"><b>${esc(cloud.name)}</b><span class="value">${cloud.count.toLocaleString()} 点</span><div class="hint">XYZ · ${scale===1?'m':'mm → m'}</div><button data-remove-raw="${i}" type="button">移除</button></div>`).join('');
        byId('rawList').querySelectorAll('[data-remove-raw]').forEach(button=>button.onclick=()=>{rawClouds.splice(Number(button.dataset.removeRaw),1);showRawList();rebuildPoints();fit(false);});
        rebuildPoints();rebuildPoses();fit();byId('viewTitle').textContent='原始点云 + 全部配准工件';
        byId('rawStatus').textContent=`已加载 ${clouds.length} 个原始点云，共 ${clouds.reduce((s,c)=>s+c.count,0).toLocaleString()} 点；与配准结果共用场景坐标系。`;
        return true;
    }catch(error){if(token===loadToken)byId('rawStatus').textContent='加载失败：'+error.message;return false;}
}
function showRawList(){
    const scale=byId('rawUnits').value==='mm'?.001:1;
    byId('rawList').innerHTML=rawClouds.map((cloud,i)=>`<div class="card"><b>${esc(cloud.name)}</b><span class="value">${cloud.count.toLocaleString()} 点</span><div class="hint">XYZ · ${scale===1?'m':'mm → m'}</div><button data-remove-raw="${i}" type="button">移除</button></div>`).join('');
    byId('rawList').querySelectorAll('[data-remove-raw]').forEach(button=>button.onclick=()=>{rawClouds.splice(Number(button.dataset.removeRaw),1);showRawList();rebuildPoints();fit(false);});
}
function refreshRegistrationParts(){
byId('part').innerHTML='<option value="-1">全部工件 · 总览</option>'+DATA.parts.map((p,i)=>`<option value="${i}">${esc(p.name)}</option>`).join('');
byId('cards').innerHTML=DATA.parts.map((p,i)=>`<div class="card" data-card="${i}" tabindex="0" role="button" aria-label="查看 ${esc(p.name)}"><div class="cardtitle"><span><i class="dot" style="background:${palette[i%palette.length]}"></i>${esc(p.name)}</span><span class="badge${p.quality_passed?'':' warn'}">${p.manual_adjusted?'手动调整 · 待验证':p.quality_passed?'指标通过':'待确认'}</span></div><div class="metric"><span>HALCON 分数</span><b>${number(p.score,3)}</b><span>场景覆盖率</span><b>${p.fit==null?'—':number(p.fit*100,1)+'%'}</b><span>模板支持率</span><b>${p.support==null?'—':number(p.support*100,1)+'%'}</b><span>匹配点 RMSE</span><b>${number(p.rmse,3)} mm</b></div></div>`).join('');
byId('part').onchange=e=>selectPart(e.target.value);
document.querySelectorAll('[data-card]').forEach(card=>{card.onclick=()=>selectPart(card.dataset.card);card.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();card.click();}};});
}
refreshRegistrationParts();
for(const id of ['showScene','showModel'])byId(id).onchange=()=>{rebuildPoints();schedule();};
byId('showRaw').onchange=()=>{rebuildPoints();if(byId('showRaw').checked)fit(false);else schedule();};
byId('loadRaw').onclick=()=>byId('rawFiles').click();
byId('rawFiles').onchange=e=>{if(e.target.files.length)loadRawFiles([...e.target.files]);e.target.value='';};
byId('rawUnits').onchange=()=>{if(sourceRawFiles.length)loadRawFiles(sourceRawFiles);};
for(const id of ['showAxes','showRings','showGlobal'])byId(id).onchange=()=>{rebuildPoses();if(id==='showGlobal')fit(false);else schedule();};
for(const id of ['showLabels','axesOnTop'])byId(id).onchange=schedule;
byId('axisLength').oninput=e=>{axisLength=Number(e.target.value)/1000;byId('axisValue').textContent=e.target.value+' mm';rebuildPoses();schedule();};
byId('pointSize').oninput=e=>{pointSize=Number(e.target.value);byId('pointValue').textContent=pointSize+' px';schedule();};
byId('fit').onclick=()=>fit(false);canvas.ondblclick=e=>{if(!e.ctrlKey&&!poseDrag)fit();};
document.querySelectorAll('[data-view]').forEach(button=>button.onclick=()=>{
    if(button.dataset.view==='front')targetRotation=presetRotation(0,0);else if(button.dataset.view==='top')targetRotation=presetRotation(0,-Math.PI/2);else targetRotation=presetRotation(-.35,-.22);
    fit(false);
});
byId('copyPose').onclick=async()=>{
    if(selected<0)return;
    const p=DATA.parts[selected];
    const value=JSON.stringify({name:p.name,scene_coordinate_frame:DATA.frame,quality_passed:p.quality_passed,manual_adjusted:!!p.manual_adjusted,geo_center_to_scene:p.geo_pose},null,2);
    try{await navigator.clipboard.writeText(value);byId('copyStatus').textContent='已复制，平移单位为米。';}
    catch(error){byId('copyStatus').textContent='浏览器未允许复制。请从该工件的 best_pose.json 读取位姿。';}
};
byId('exportAllPoses').onclick=()=>exportPoseCsv(false);
byId('exportSelectedPose').onclick=()=>exportPoseCsv(true);
byId('undoPoseEdit').onclick=()=>{const part=DATA.parts[selected];if(part&&PoseEditing.undo(part)){notifyPoseEdit(part);byId('poseEditStatus').textContent='已撤销一次位姿调整。';}};
byId('resetPoseEdit').onclick=()=>{const part=DATA.parts[selected];if(part&&PoseEditing.reset(part)){notifyPoseEdit(part);byId('poseEditStatus').textContent='已恢复该工件原始 HALCON 配准位姿。';}};
canvas.oncontextmenu=e=>e.preventDefault();
canvas.onpointerdown=e=>{
    if(drag||poseDrag||![0,1,2].includes(e.button))return;
    if(e.ctrlKey&&e.button===0){e.preventDefault();startPoseHandle(e);return;}
    e.preventDefault();canvas.setPointerCapture(e.pointerId);
    drag={pointer:e.pointerId,x:e.clientX,y:e.clientY,pan:e.button===1||e.button===2||e.shiftKey,ball:trackballPoint(e.clientX,e.clientY)};
    markInteraction();
};
function endDrag(e){if(poseDrag?.pointer===e.pointerId){finishPoseHandle(e.type!=='pointerup');return;}if(!drag||drag.pointer!==e.pointerId)return;drag=null;if(canvas.hasPointerCapture(e.pointerId))canvas.releasePointerCapture(e.pointerId);markInteraction();}
canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=endDrag;
canvas.onpointermove=e=>{
    if(poseDrag?.pointer===e.pointerId){pendingPosePointer=pointerPoint(e);schedule();return;}
    if(!drag){setPoseHover(e.ctrlKey?pickPoseHandle(pointerPoint(e)):null);return;}
    if(drag.pointer!==e.pointerId)return;
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;drag.x=e.clientX;drag.y=e.clientY;
    if(drag.pan){const scale=targetZoom*Math.max(canvas.clientHeight,1)/2;targetPan[0]+=dx/scale;targetPan[1]-=dy/scale;}
    else{const ball=trackballPoint(e.clientX,e.clientY);targetRotation=quaternionMultiply(trackballDelta(drag.ball,ball),targetRotation);drag.ball=ball;}
    markInteraction();
};
canvas.addEventListener('wheel',e=>{
    e.preventDefault();
    if(poseDrag)return;
    setPoseHover(null);
    const rect=canvas.getBoundingClientRect(),h=Math.max(rect.height,1),old=targetZoom;
    const delta=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?h:1);
    targetZoom=Math.max(.01,Math.min(100000,targetZoom*Math.exp(-Math.max(-500,Math.min(500,delta))*.0015)));
    const anchor=[(e.clientX-rect.left-rect.width/2)*2/h,(rect.height/2-e.clientY+rect.top)*2/h];
    targetPan=targetPan.map((v,i)=>v+anchor[i]*(1/targetZoom-1/old));
    markInteraction();
},{passive:false});
window.addEventListener('keydown',e=>{if(e.key==='Escape'&&poseDrag){e.preventDefault();finishPoseHandle(true);}});
window.addEventListener('keyup',e=>{if(e.key==='Control'&&!poseDrag)setPoseHover(null);});
canvas.onpointerleave=()=>{if(!poseDrag&&!drag)setPoseHover(null);};
window.addEventListener('blur',()=>{if(poseDrag)finishPoseHandle(true);setPoseHover(null);drag=null;markInteraction();});
window.addEventListener('resize',schedule);
canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();showError('WebGL 上下文丢失，请刷新页面恢复。');});
if(byId('subtitle'))byId('subtitle').textContent=`HALCON ${DATA.halcon} · ${DATA.parts.length} 组结果 · 场景坐标系 ${DATA.frame}`;
selectPart(-1);

function applyRegistrationResults(data){
    if(poseDrag)finishPoseHandle(true);poseHover=null;
    const parts=data.parts.map(part=>({...part,scene:decode(part.scene_data),model:decode(part.model_data)}));
    DATA.parts=parts;DATA.frame=data.frame;DATA.halcon=data.halcon;
    DATA.center=data.center;DATA.extent=data.extent;
    DATA.registration_items=data.registration_items||[];DATA.unmatched_crops=data.unmatched_crops||[];
    byId('error').style.display='none';
    refreshRegistrationParts();
    if(byId('subtitle'))byId('subtitle').textContent=`HALCON ${DATA.halcon} | ${DATA.parts.length} results | ${DATA.frame}`;
    selectPart(-1);
}
