import * as THREE from 'three';

// Display normals only. Positions and triangle topology stay exactly as supplied.
// Smooth the circular tessellation while preserving nut flats and shoulders.
export function cadDisplayGeometry(positions,indices,creaseDegrees=30){
 const adjacent=Array.from({length:positions.length/3},()=>[]),faces=[];
 const point=i=>new THREE.Vector3(...positions.slice(i*3,i*3+3));
 for(let i=0;i<indices.length;i+=3){
  const a=point(indices[i]),b=point(indices[i+1]),c=point(indices[i+2]);
  const area=b.sub(a).cross(c.sub(a)),normal=area.clone().normalize();
  const face={area,normal};faces.push(face);
  for(let j=0;j<3;j++)adjacent[indices[i+j]].push(face);
 }
 const vertices=new Float32Array(indices.length*3),normals=new Float32Array(indices.length*3);
 const threshold=Math.cos(THREE.MathUtils.degToRad(creaseDegrees));
 for(let i=0;i<indices.length;i++){
  const source=indices[i],normal=new THREE.Vector3(),face=faces[Math.floor(i/3)];
  for(const neighbour of adjacent[source])if(face.normal.dot(neighbour.normal)>=threshold)normal.add(neighbour.area);
  normal.normalize().toArray(normals,i*3);
  for(let k=0;k<3;k++)vertices[i*3+k]=positions[source*3+k];
 }
 const geometry=new THREE.BufferGeometry();
 geometry.setAttribute('position',new THREE.BufferAttribute(vertices,3));
 geometry.setAttribute('normal',new THREE.BufferAttribute(normals,3));
 return geometry;
}
