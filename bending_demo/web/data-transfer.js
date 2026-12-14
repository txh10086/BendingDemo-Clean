/* Compact transport only; no geometry or ranking policy. */
(() => {
 const schema='bending-transfer/1.0',own=(value,key)=>Object.prototype.hasOwnProperty.call(value,key);
 function unpack(data){
  if(!data||data.schema_version!==schema)return data;
  if(!data.geometries||!Array.isArray(data.references)||!own(data,'payload'))throw Error('结果传输格式无效，请刷新后重试。');
  let payload=structuredClone(data.payload);
  for(const ref of data.references){
   if(!Array.isArray(ref)||ref.length!==2||!Array.isArray(ref[0])||!own(data.geometries,ref[1]))throw Error('结果几何引用缺失，请重新载入。');
   const [path,key]=ref;
   if(!path.length){if(payload!==null)throw Error('结果几何占位无效。');payload=data.geometries[key];continue;}
   let parent=payload;
   for(const part of path.slice(0,-1)){
    if(!parent||typeof parent!=='object'||!own(parent,part))throw Error('结果几何路径无效。');
    parent=parent[part];
   }
   const last=path.at(-1);
   if(!parent||typeof parent!=='object'||!own(parent,last)||parent[last]!==null)throw Error('结果几何占位无效。');
   parent[last]=data.geometries[key];
  }
  return payload;
 }
 async function request(url,body){
  const target=/\/status(?:\?|$)/.test(url)?url:url+(url.includes('?')?'&':'?')+'compact=1';
  const response=await fetch(target,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const data=await response.json();
  if(!response.ok){const error=Error(data.error||'请求失败，请重试。');error.status=response.status;error.data=data;throw error;}
  return unpack(data);
 }
 window.bendingData={unpack,request};
})();
