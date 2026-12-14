"""Optional offline asset build: cadquery-ocp==7.8.1.1.post1 (Open CASCADE).

Converts the manufacturer STEP at its original millimetre scale; no runtime CAD
dependency is needed. Geometry is rigidly placed by scenes.py for display.
"""
import hashlib,json,math
from pathlib import Path
from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRep import BRep_Tool
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE,TopAbs_REVERSED,TopAbs_SOLID
from OCP.TopoDS import TopoDS
from OCP.TopLoc import TopLoc_Location

def main():
    root=Path(__file__).resolve().parent;path=root/'GTA-143x90.stp'
    reader=STEPControl_Reader();assert reader.ReadFile(str(path))==IFSelect_RetDone
    reader.TransferRoots();shape=reader.OneShape()
    box=Bnd_Box();BRepBndLib.Add_s(shape,box);bounds=list(box.Get())
    BRepMesh_IncrementalMesh(shape,.45,False,.25,True)
    vertices=[];indices=[];faces=0
    exp=TopExp_Explorer(shape,TopAbs_FACE)
    while exp.More():
        face=TopoDS.Face_s(exp.Current());location=TopLoc_Location()
        mesh=BRep_Tool.Triangulation_s(face,location)
        if mesh:
            offset=len(vertices)//3;transform=location.Transformation()
            for i in range(1,mesh.NbNodes()+1):
                v=mesh.Node(i).Transformed(transform)
                vertices.extend(round(x,5) for x in (v.X(),v.Y(),v.Z()))
            for i in range(1,mesh.NbTriangles()+1):
                tri=list(mesh.Triangle(i).Get())
                if face.Orientation()==TopAbs_REVERSED:tri[1],tri[2]=tri[2],tri[1]
                indices.extend(offset+n-1 for n in tri)
            faces+=1
        exp.Next()
    solids=[];exp=TopExp_Explorer(shape,TopAbs_SOLID)
    while exp.More():
        b=Bnd_Box();BRepBndLib.Add_s(exp.Current(),b);solids.append(list(b.Get()));exp.Next()
    meta={'source':'GTA-143x90.stp','source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
          'units':'mm','bounds':bounds,'solid_bounds':solids,'faces':faces,'triangles':len(indices)//3,
          'conversion':'Open CASCADE 7.8.1 via cadquery-ocp 7.8.1.1.post1',
          'linear_deflection_mm':.45,'angular_deflection_rad':.25,
          'reader_note':'Open CASCADE reported one unresolved STEP reference during this source import.',
          'geometry_note':'Imported as surfaces, with no closed solids; display reference only. Collision uses a conservative enclosing box.'}
    (root/'gta143.mesh.json').write_text(json.dumps({'metadata':meta,'positions':vertices,'indices':indices},separators=(',',':')),encoding='utf-8')
    (root/'gta143.meta.json').write_text(json.dumps(meta,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(meta,indent=2))
if __name__=='__main__':main()
