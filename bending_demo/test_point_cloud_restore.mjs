// Actual point-cloud control event handlers on a DOM double; not visual acceptance.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
const elements=new Map(),events=new Map();
function element(){return {value:'',disabled:false,hidden:false,style:{},files:[],querySelectorAll(){return []},showModal(){this.open=true},close(){this.open=false},addEventListener(){},append(){},prepend(){},scrollIntoView(){}};}
const get=id=>{if(!elements.has(id))elements.set(id,element());return elements.get(id);};
get('pc-group').value='G1';get('pc-groups').value='A,A,B,B';
let editing=false;
const metadata={input_units:'m',voxel_mm:4,padding_mm:1,mode:'surface_voxels',bounds_mm:[[0,0,0],[100,100,100]],
 filename:'test.ply',finite_points:120,display_points:80,occupied_voxels:10,removed_nonfinite_points:0,source_sha256:'a'.repeat(64)};
const pose=i=>({values:[i,0,0,1,0,0,0],position_units:'m',quaternion_order:'wxyz',outward_axis:'+Z'});
let task={point_cloud:{asset_id:'b'.repeat(64),metadata},ports:['A','B','A','B'].map((group,i)=>({id:'P'+i,group,pose_source:pose(i),scan_contact_mode:'existing_fitting'}))};
const before=JSON.stringify(task);
const window={addEventListener(type,fn){if(!events.has(type))events.set(type,[]);events.get(type).push(fn);},
 networkWorkbench:{active:()=>true,readTask:()=>task,editContext:()=>({running:false,editing})}};
const document={body:element(),getElementById:get,createElement:element,querySelector:element};
vm.runInNewContext(fs.readFileSync(new URL('./web/point-cloud.js',import.meta.url),'utf8'),{window,document,console});
const fire=(type,detail)=>{for(const fn of events.get(type)||[])fn({detail});};
fire('network-workbench-change');fire('network-task-loaded',task);
assert.equal(get('pc-groups').value,'A,B,A,B','Restored task must replace stale group text');
assert.deepEqual(JSON.parse(get('pc-poses').value).map(p=>p[0]),[0,1,2,3]);
get('pc-groups').value='C,C,D,D';
fire('network-workbench-change');
assert.equal(get('pc-groups').value,'C,C,D,D','Ordinary redraw must preserve an unfinished import draft');
task={...task,ports:task.ports.map((p,i)=>({...p,group:['B','A','B','A'][i],pose_source:pose(i+10)}))};
fire('network-task-loaded',task);
assert.equal(get('pc-groups').value,'B,A,B,A','Loading another task sharing the same cloud must resync groups');
assert.deepEqual(JSON.parse(get('pc-poses').value).map(p=>p[0]),[10,11,12,13]);
editing=true;fire('network-workbench-change');assert.equal(get('pc-apply').disabled,true);
editing=false;fire('network-workbench-change');assert.equal(get('pc-apply').disabled,false,'Closing editor must enable valid restored import controls');
assert.equal(JSON.stringify({...task,ports:task.ports.map((p,i)=>({...p,group:['A','B','A','B'][i],pose_source:pose(i)}))}),before);
const registeredPorts=task.ports.map((p,i)=>({...p,scan_contact_mode:'installed_outlet',pose_source:{
 ...pose(i),registration:{'工件名称':'件'+i,'质量状态':'待确认',manual_adjusted:i===0?'true':'false','匹配点RMSE_mm':'0.84'}
}}));
fire('network-task-loaded',{...task,ports:registeredPorts});
const restoredRows=get('pc-poses').value.split('\n');
assert.ok(restoredRows[0].includes('"manual_adjusted","匹配点RMSE_mm"'));
assert.ok(restoredRows[1].includes('"true","0.84"'));
assert.equal(get('pc-reference').value,'installed_fitting_center');
console.log('Point-cloud restore: control lifecycle and saved registration metadata passed');
