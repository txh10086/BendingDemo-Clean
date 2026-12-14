// Pure coordinate snapping. It is a design aid, not a geometry feasibility test.
export function snapFitting(fitting, proposed, targets, connections, settings={}) {
  const center=[...proposed], events=[];
  if(settings.enabled===false)return {center,events};
  const axes=settings.axes||[0,1,2], tolerance=Math.max(0,Number(settings.tolerance??8));
  const sockets=settings.mode==='center'?[{id:fitting.id+'/center',position:fitting.center}]:fitting.ports;
  const ports=targets.filter(p=>settings.target?p.id===settings.target:p.group===fitting.group);
  for(const axis of axes){
    const candidates=[];
    for(const socket of sockets)for(const target of ports){
      const offset=socket.position[axis]-fitting.center[axis], delta=target.position[axis]-(proposed[axis]+offset);
      if(Math.abs(delta)>tolerance+1e-9)continue;
      const connected=connections.some(e=>e.includes(socket.id)&&e.includes(target.id));
      candidates.push({axis,target_id:target.id,socket_id:socket.id,value:target.position[axis],delta,
        connected,target:[...target.position],offset:socket.position.map((x,i)=>x-fitting.center[i])});
    }
    candidates.sort((a,b)=>Number(b.connected)-Number(a.connected)||Math.abs(a.delta)-Math.abs(b.delta)||a.target_id.localeCompare(b.target_id)||a.socket_id.localeCompare(b.socket_id));
    if(candidates.length){center[axis]+=candidates[0].delta;events.push(candidates[0]);}
  }
  for(const event of events)event.point=center.map((x,i)=>x+event.offset[i]);
  return {center,events};
}
