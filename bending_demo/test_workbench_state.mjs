import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
const sandbox={window:{},console};
vm.runInNewContext(fs.readFileSync(new URL('./web/workbench-state.js',import.meta.url),'utf8'),sandbox);
const {WorkbenchState}=sandbox.window;
let cases=0;
function test(name,fn){fn();cases++;console.log('PASS '+name);}
test('late create cannot bind job after importing another task',()=>{
 const s=new WorkbenchState();const a=s.begin({start:[0,0,0]},'single');s.replace('network');
 assert.equal(s.bindJob(a,'job-a'),false);assert.equal(s.value.jobId,null);
});
test('same input A cannot overwrite later run B or clear its busy state',()=>{
 const s=new WorkbenchState();const a=s.begin({x:1},'single'),b=s.begin({x:1},'single');
 assert.equal(s.finish(a,{verified:true,sha:'a'}),false);assert.equal(s.fail(a,'old error'),false);
 assert.equal(s.value.lifecycle,'queued');assert.equal(s.bindJob(b,'b'),true);
});
test('final cannot be replaced by a late preview',()=>{
 const s=new WorkbenchState(),t=s.begin({},'single');s.bindJob(t,'a');s.finish(t,{verified:true,sha:'a'});
 assert.equal(s.progress(t,{state:'running',preview_version:1}),false);assert.equal(s.value.validity,'valid');
});
test('latest rank and cloud requests win independently',()=>{
 const s=new WorkbenchState(),r1=s.request('rank'),c=s.request('cloud'),r2=s.request('rank');
 assert.equal(s.accept(r1),false);assert.equal(s.accept(r2),true);assert.equal(s.accept(c),true);
 s.replace('single');assert.equal(s.accept(c),false);
});
test('input change blocks every pending export and preserves old result status as stale',()=>{
 const s=new WorkbenchState(),t=s.begin({clearance:6},'network');s.finish(t,{verified:true,sha:'sha'});
 const e=s.capture();assert.equal(s.canExport(),true);s.invalidate('间隙 6 → 8 mm');
 assert.equal(s.canExport(),false);assert.equal(s.accept(e),false);assert.equal(s.value.validity,'stale');
});
test('cancelling is not cancelled until server reports terminal state',()=>{
 const s=new WorkbenchState(),t=s.begin({},'network');s.bindJob(t,'a');s.progress(t,{state:'running'});
 s.cancelRequested();s.progress(t,{state:'running'});assert.equal(s.value.lifecycle,'cancelling');
 s.finish(t,{verified:true,sha:'a',state:'cancelled'});assert.equal(s.value.lifecycle,'cancelled');assert.equal(s.canExport(),true);
});
test('unverified and empty results cannot open engineering exports',()=>{
 const s=new WorkbenchState(),t=s.begin({},'single');s.finish(t,{verified:false,sha:'a'});assert.equal(s.canExport(),false);
});
test('display changes and rank inputs do not alter geometry ownership',()=>{
 const s=new WorkbenchState(),t=s.begin({evaluation:{weight:0},diameter:8},'single');s.finish(t,{verified:true,sha:'s'});
 const before=s.capture();s.view({panel:'parameters',compare:true});s.request('rank');assert.equal(s.accept(before),true);assert.equal(s.canExport(),true);
});
test('partial check dictionaries never authorize engineering output',()=>{
 assert.equal(sandbox.window.workbenchVerified({checks:{ybc_roundtrip:'PASS'}}),false);
 const checks=Object.fromEntries(['endpoint_tangents','radius_and_straight','finished_tube_obstacles','self_interference','axis_ranges','ybc_roundtrip'].map(k=>[k,'PASS']));
 assert.equal(sandbox.window.workbenchVerified({checks}),true);
 assert.equal(sandbox.window.workbenchVerified({checks:{...checks,self_interference:'FAIL'}}),false);
});
console.log(`${cases} ownership contracts passed`);
