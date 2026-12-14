import assert from 'node:assert/strict';
import {UP_AXES,viewFrame,floorPosition} from './web/scene-view-frame.js';
import * as THREE from './web/vendor/three/three.module.js';

const lo=[-250.363469,-152.898565,508.020759],hi=[220.961466,166.882128,706.417501];
const center=new THREE.Vector3(...lo.map((x,k)=>(x+hi[k])/2));
for(const axis of UP_AXES){
 const f=viewFrame(axis),up=new THREE.Vector3(...f.up);
 const matrix=new THREE.Matrix4().makeBasis(new THREE.Vector3(...f.right),new THREE.Vector3(...f.back),up);
 assert.ok(Math.abs(matrix.determinant()-1)<1e-12,'display frame must not mirror geometry');
 const floor=new THREE.Vector3(...floorPosition(lo,hi,axis));
 for(let bits=0;bits<8;bits++){
  const p=new THREE.Vector3(...lo.map((v,k)=>bits&(1<<k)?hi[k]:v));
  assert.ok(p.sub(floor).dot(up)>=12-1e-8,axis+' floor is below every scene corner');
 }
 const camera=new THREE.PerspectiveCamera(38,1.6,.5,50000);camera.up.copy(up);
 const direction=new THREE.Vector3(.85,-1.6,.85).normalize().applyMatrix4(matrix);
 camera.position.copy(center).addScaledVector(direction,1000);camera.lookAt(center);camera.updateMatrixWorld();
 const origin=center.clone().project(camera),above=center.clone().addScaledVector(up,20).project(camera);
 assert.ok(above.y>origin.y,axis+' selected up must project upward');
}
assert.deepEqual(viewFrame('+Z').up,[0,0,1]);
assert.deepEqual(floorPosition(lo,hi,'+Z'),[(lo[0]+hi[0])/2,(lo[1]+hi[1])/2,lo[2]-12]);
assert.equal(floorPosition(lo,hi,'-Z')[2],hi[2]+12);
assert.throws(()=>viewFrame('invalid'));
console.log('PASS: six proper display frames, floor below all corners, screen-up projection, +Z compatibility, -Z site floor, invalid axis');
