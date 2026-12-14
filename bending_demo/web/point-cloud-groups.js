/* Input feedback only; network normalization remains authoritative for circuit constraints. */
(() => {
 window.assignCloudPortGroups=(ports,text)=>{
  const names=(text||'').trim().split(/[\s,，]+/u).filter(Boolean);
  if(names.length&&names.length!==ports.length)throw Error('逐口气路组数量需与气口位姿数量一致。');
  const result=ports.map((port,i)=>({...port,group:names.length?names[i]:port.group}));
  const counts=new Map();
  for(const port of result)counts.set(port.group,(counts.get(port.group)||0)+1);
  const invalid=[...counts].filter(([,n])=>n<2||n>8);
  if(invalid.length)throw Error('每条气路必须有2至8个气口：'+invalid.map(([name,n])=>name+' 有'+n+'口').join('；')+'。请在逐口气路组中明确分组。');
  return result;
 };
})();
