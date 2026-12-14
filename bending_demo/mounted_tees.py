"""Device-mounted tee candidates in the existing bounded layout queue.

Collapse one existing device-to-tee edge. Two tube outlets and all remaining
edges retain the original pneumatic tree; there is no zero-length substitute
tube, added optimizer, relaxed clearance or inferred threaded connection.
"""
import contextvars,copy,functools,itertools
from collections import OrderedDict
from fitting_catalog import VERSION,mounted
from fittings import fitting_layout_valid,check_topology
from planning_control import check,count

_session=contextvars.ContextVar('direct_tee_mounts',default=None)


def scoped(fn):
    """Only reuse fixed installations within one normalized network solve.

    All ports, obstacles and clearances remain fixed during that call. Changed
    inputs always receive a fresh context, also on parallel job threads. Sixteen
    (device, fitting-id) entries bound the large meshes; no process-wide cache.
    """
    @functools.wraps(fn)
    def wrapped(*args,**kwargs):
        state=dict(cache=OrderedDict(),checks=[]);token=_session.set(state)
        try:
            result=fn(*args,**kwargs)
            if state['checks']:result.setdefault('execution',{})['direct_mount_tee_checks']=state['checks']
            return result
        finally:_session.reset(token)
    return wrapped


def fixed_mounts(port,p,catalogue,id_):
    state=_session.get();key=(port['id'],id_)
    if state is not None and key in state['cache']:
        state['cache'].move_to_end(key);count('direct_tee_mount_reuse')
        return [copy.deepcopy(f) for f in state['cache'][key]]
    out=[]
    for f in mounted(port,catalogue,'tee',id_):
        check();valid=fitting_layout_valid([f],p)
        if state is not None and len(state['checks'])<256:
            state['checks'].append(dict(device_port=port['id'],part_number=f['part_number'],orientation=f['orientation'],
                installation_valid=valid,reason='installation_geometry_pass' if valid else 'installation_geometry_rejected'))
        if valid:out.append(f)
    if state is not None:
        state['cache'][key]=out
        if len(state['cache'])>16:state['cache'].popitem(last=False)
    return [copy.deepcopy(f) for f in out]


def eligible(port,p):
    return (p.get('fitting_catalog')==VERSION and p['network_options'].get('direct_mount_tees',False)
        and not p['connections'] and 'tee' in p['network_options']['allow_kinds']
        and p['diameter_mm']==8 and port.get('port_thread')=='Rc1/4'
        and port.get('adapter')!='required' and port.get('scan_contact_mode') not in ('existing_fitting','installed_outlet'))


def collapsed_layouts(layout,ports,p,catalogue):
    locked={x['id'] for x in p.get('locked_fittings',[])}
    fits=layout['fittings'];edges=layout['edges']
    mounted_by_port={f['mount']['device_port']:f for f in fits if f.get('mount')}
    by_socket={s['id']:f for f in fits for s in f.get('ports',[])}
    for port in ports:
        if not eligible(port,p):continue
        adapter=mounted_by_port.get(port['id'])
        if adapter and (adapter['kind']=='tee' or adapter.get('locked') or adapter['id'] in locked):continue
        terminal=adapter['ports'][1]['id'] if adapter else port['id']
        connections=[e for e in edges if terminal in e]
        if len(connections)!=1:continue
        stem=connections[0];socket=next(v for v in stem if v!=terminal);tee=by_socket.get(socket)
        if not tee or tee['kind']!='tee' or tee.get('mount') or tee.get('locked') or tee['id'] in locked:continue
        outlets=[s['id'] for s in tee['ports'] if s['id']!=socket]
        if len(outlets)!=2 or any(sum(s in e for e in edges)!=1 for s in outlets):continue
        removed={tee['id']}|({adapter['id']} if adapter else set())
        kept=[f for f in fits if f['id'] not in removed]
        for replacement in fixed_mounts(port,p,catalogue,tee['id']):
            for order in itertools.permutations(replacement['ports'][1:]):
                check();count('layout_proposals')
                mapping={old:new['id'] for old,new in zip(outlets,order)}
                new_edges=[[mapping.get(v,v) for v in e] for e in edges if e is not stem]
                new_fits=kept+[replacement]
                if not fitting_layout_valid(new_fits,p):count('layout_proposals_rejected');continue
                yield {**layout,'fittings':new_fits,'edges':new_edges,
                    'layout_method':layout['layout_method']+' + direct mounted tee',
                    'direct_tee_device':port['id'],'direct_tee_replaced':sorted(removed)}


def collapsed_neighbours(combo,p,catalogue,seen):
    from layout_search import signature,proxy,pose_estimate
    out=[]
    for i,layout in enumerate(combo):
        groups={f['group'] for f in layout['fittings']}
        ports=[port for port in p['ports'] if port['group'] in groups]
        for replacement in collapsed_layouts(layout,ports,p,catalogue):
            proposal=list(combo);proposal[i]=replacement;key=signature(proposal)
            if key in seen:continue
            seen.add(key);fits=[f for item in proposal for f in item['fittings']]
            if not fitting_layout_valid(fits,p):continue
            check_topology(p,fits,[edge for item in proposal for edge in item['edges']])
            out.append(dict(combo=proposal,signature=key,action='change_port_adapter',
                change=dict(device_port=replacement['direct_tee_device'],after=dict(kind='tee'),
                    removed=replacement['direct_tee_replaced']),reason='compare_direct_mounted_tee',
                repair_priority=-3,alignment_gain=0,proxy=proxy(proposal,p),predicted_cost=pose_estimate(proposal,p)))
    return sorted(out,key=lambda item:(item['predicted_cost'],item['signature']))[:2]
