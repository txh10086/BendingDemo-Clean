import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {fileURLToPath} from 'node:url';
const source=new URL('./web/point-cloud-groups.js',import.meta.url);
let code;try{code=fs.readFileSync(source,'utf8');}catch{assert.fail('Point-cloud group assignment is not implemented');}
const context={window:{}};vm.runInNewContext(code,context);
const assign=context.window.assignCloudPortGroups;
const ports=Array.from({length:9},(_,i)=>({id:'P'+(i+1),group:'G1',position:[i,0,0]})),snapshot=JSON.stringify(ports);
assert.throws(()=>assign(ports,''),/2.*8/);
const result=assign(ports,'供气,供气,供气,供气,供气,A,A,A,A');
assert.deepEqual(Array.from(result,p=>p.group),['供气','供气','供气','供气','供气','A','A','A','A']);
assert.equal(JSON.stringify(ports),snapshot);
assert.deepEqual(Array.from(assign(ports.slice(0,2),''),p=>p.group),['G1','G1']);
assert.throws(()=>assign(ports,'G1,G2'),/数量/);
assert.throws(()=>assign(ports,'G1,G1,G1,G1,G1,G1,G1,G1,G2'),/2.*8/);
console.log('Point-cloud group assignment: 6 behavior checks passed');
