"""Optional CAD authoring/export helper (not required to run the Demo).

Requires cadquery-ocp==7.8.1.1.post1. Exports a compound of separate primitives
at millimetre scale; JSON preserves component names and editable parameters.
Preinstalled tubing is represented by overlapping segment cylinders and joint
spheres, not a manufacturing sweep or a boolean-unified watertight part.
"""
import argparse,hashlib,json,math,sys
from pathlib import Path
from OCP.BRep import BRep_Builder
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder,BRepPrimAPI_MakeSphere
from OCP.Bnd import Bnd_Box
from OCP.gp import gp_Pnt,gp_Dir,gp_Ax1,gp_Ax2,gp_Trsf,gp_Vec
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader,STEPControl_Writer,STEPControl_AsIs
from OCP.TopAbs import TopAbs_SOLID,TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS_Compound

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parents[1]))
from scenes import SPECS,build_scene

def cylinder(a,b,r):
    delta=[b[i]-a[i] for i in range(3)];length=math.sqrt(sum(x*x for x in delta))
    if length<1e-7:return None
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*a),gp_Dir(*delta)),r,length).Shape()

def read_step(path):
    reader=STEPControl_Reader()
    if reader.ReadFile(str(path))!=IFSelect_RetDone:raise RuntimeError('Cannot read STEP: '+str(path))
    reader.TransferRoots();return reader.OneShape()

def count(shape,kind):
    exp=TopExp_Explorer(shape,kind);n=0
    while exp.More():n+=1;exp.Next()
    return n

def bounds(shape):
    box=Bnd_Box();BRepBndLib.Add_s(shape,box);return list(box.Get())

def export_scene(built,out):
    out.mkdir(parents=True,exist_ok=True);model=built['model'];key=model['scene']['id']
    builder=BRep_Builder();compound=TopoDS_Compound();builder.MakeCompound(compound)
    components=[]
    for part in model['parts']:
        if part['category']=='keepout':continue
        shapes=[];kind=part['shape']
        if kind=='box':
            lo=[c-s/2 for c,s in zip(part['center'],part['size'])]
            shapes=[BRepPrimAPI_MakeBox(gp_Pnt(*lo),*part['size']).Shape()]
        elif kind=='cylinder':shapes=[cylinder(part['a'],part['b'],part['radius'])]
        elif kind=='tube':
            pts=part['points'];shapes=[cylinder(a,b,part['radius']) for a,b in zip(pts,pts[1:])]
            shapes += [BRepPrimAPI_MakeSphere(gp_Pnt(*v),part['radius']).Shape() for v in pts[1:-1]]
        elif kind=='mesh':
            shape=read_step(ROOT/'GTA-143x90.stp')
            shift=gp_Trsf();shift.SetTranslation(gp_Vec(*[-x for x in part['source_center']]))
            shape=BRepBuilderAPI_Transform(shape,shift,True).Shape()
            rotate=gp_Trsf();rotate.SetRotation(gp_Ax1(gp_Pnt(0,0,0),gp_Dir(0,0,1)),part['rotation_z'])
            shape=BRepBuilderAPI_Transform(shape,rotate,True).Shape()
            shift=gp_Trsf();shift.SetTranslation(gp_Vec(*part['center']))
            shapes=[BRepBuilderAPI_Transform(shape,shift,True).Shape()]
        else:raise ValueError('Unsupported component shape: '+kind)
        for shape in shapes:
            if shape is not None:builder.Add(compound,shape)
        components.append({'id':part['id'],'label':part['label'],'shape_count':len(shapes)})
    path=out/(key+'.step');writer=STEPControl_Writer()
    if writer.Transfer(compound,STEPControl_AsIs)!=IFSelect_RetDone:raise RuntimeError('STEP transfer failed')
    if writer.Write(str(path))!=IFSelect_RetDone:raise RuntimeError('STEP write failed')
    readback=read_step(path)
    before=bounds(compound);after=bounds(readback)
    error=max(abs(a-b) for a,b in zip(before,after))
    expected_solids=count(compound,TopAbs_SOLID);solids=count(readback,TopAbs_SOLID)
    if error>1e-4 or expected_solids!=solids:raise RuntimeError('STEP readback differs')
    for suffix,obj in [('model',model),('task',built['task'])]:
        (out/(key+'_'+suffix+'.json')).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    record={'scene':key,'file':path.name,'units':'mm','geometry_sha256':model['geometry_sha256'],
            'step_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'bytes':path.stat().st_size,
            'exporter':'Open CASCADE 7.8.1 via cadquery-ocp==7.8.1.1.post1',
            'components':components,'readback_solids':solids,'readback_faces':count(readback,TopAbs_FACE),
            'readback_bounds':after,'bounds_error_mm':error,
            'scope':'Independent illustrative primitives; tube segments overlap at joints; keepout zones excluded. No manufacturing-solid or assembly-interference acceptance.'}
    (out/(key+'_cad_qa.json')).write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in record.items() if k!='components'},ensure_ascii=False),flush=True)
    return record

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--scene',default='all',choices=['all']+[s[0] for s in SPECS])
    p.add_argument('--parameters',type=Path,help='Optional JSON object with editable scene parameters')
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();params=json.loads(args.parameters.read_text(encoding='utf-8-sig')) if args.parameters else {}
    ids=[s[0] for s in SPECS] if args.scene=='all' else [args.scene]
    records=[export_scene(build_scene({'id':key,'parameters':params}),args.output) for key in ids]
    (args.output/'cad_export_summary.json').write_text(json.dumps(records,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
if __name__=='__main__':main()

