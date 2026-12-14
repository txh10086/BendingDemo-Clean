"""Lossless opt-in geometry transfer; planning objects remain expanded."""
import copy
import hashlib
import json

SCHEMA = 'bending-transfer/1.0'

def geometry_hash(value):
    data=json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    return hashlib.sha256(data.encode('utf-8')).hexdigest()

def pack(value):
    geometries={};references=[];known={}
    def visit(item,path):
        if isinstance(item,dict):
            if item.get('type') in ('mesh','voxel_grid'):
                key=known.get(id(item))
                if key is None:
                    key=geometry_hash(item);known[id(item)]=key;geometries.setdefault(key,item)
                references.append([path,key])
                return None
            return {k:visit(v,path+[k]) for k,v in item.items()}
        if isinstance(item,(list,tuple)):return [visit(v,path+[i]) for i,v in enumerate(item)]
        return item
    payload=visit(value,[])
    return dict(schema_version=SCHEMA,payload=payload,geometries=geometries,references=references)

def unpack(value):
    if not isinstance(value,dict) or value.get('schema_version')!=SCHEMA:return value
    assets=value.get('geometries');refs=value.get('references')
    if not isinstance(assets,dict) or not isinstance(refs,list) or 'payload' not in value:
        raise ValueError('Invalid compact transfer envelope')
    for key,geometry in assets.items():
        if not isinstance(geometry,dict) or geometry_hash(geometry)!=key:
            raise ValueError('Compact geometry hash mismatch')
    payload=copy.deepcopy(value['payload'])
    for ref in refs:
        if not isinstance(ref,list) or len(ref)!=2:raise ValueError('Invalid geometry reference')
        path,key=ref
        if not isinstance(path,list) or not isinstance(key,str) or key not in assets:
            raise ValueError('Unknown geometry reference')
        if not path:
            if payload is not None:raise ValueError('Invalid root placeholder')
            payload=assets[key];continue
        parent=payload
        for step in path[:-1]:
            if isinstance(parent,list) and type(step) is int and 0<=step<len(parent):parent=parent[step]
            elif isinstance(parent,dict) and isinstance(step,str) and step in parent:parent=parent[step]
            else:raise ValueError('Invalid geometry path')
        last=path[-1]
        valid=(isinstance(parent,list) and type(last) is int and 0<=last<len(parent)
               or isinstance(parent,dict) and isinstance(last,str) and last in parent)
        if not valid or parent[last] is not None:raise ValueError('Invalid geometry placeholder')
        parent[last]=assets[key]
    return payload
