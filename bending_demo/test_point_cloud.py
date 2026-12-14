"""Point-cloud import contract, conservative occupancy and tilted port regression."""
import copy
import json
import math
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from scipy.spatial.transform import Rotation
import point_cloud as pc
import solid_geometry as solid
from collision import segment_box_distance
from planner import validate,InputError
from network_planner import normalize
from fittings import locked_instance,box_overlap,mounting_edges
from fitting_catalog import mounted,step_instances,validation_fittings


POSES=[[-.07528723716330896,-.1009125512584913,.5788536279827259,.05632085600269042,.6619126715685799,.7474221098882341,-.0077308502953766026],
       [.01088132165086779,.11880127789735534,.5309321228807332,.0032740285603139185,.9440726283439319,.31096170716445637,-.1096310623232884]]


def ply(points,fmt='ascii'):
    header=f'ply\nformat {fmt} 1.0\nelement vertex {len(points)}\nproperty float z\nproperty uchar red\nproperty double x\nproperty double y\nend_header\n'.encode()
    if fmt=='ascii':return header+'\n'.join(f'{z} 128 {x} {y}' for x,y,z in points).encode()
    order='<' if fmt=='binary_little_endian' else '>'
    return header+b''.join(struct.pack(order+'fBdd',z,128,x,y) for x,y,z in points)


class PointCloudTests(unittest.TestCase):
    def test_ply_endian_property_order_units_and_no_recentering(self):
        for fmt in ('ascii','binary_little_endian','binary_big_endian'):
            points,_,info=pc.read_ply(ply([[-.02,.1,.5],[.04,.2,.6]],fmt),'m')
            np.testing.assert_allclose(points,[[-20,100,500],[40,200,600]],atol=.00003)
            self.assertEqual(info['planning_units'],'mm')
            mm,_,_=pc.read_ply(ply([[1,2,3]],fmt),'mm')
            np.testing.assert_allclose(mm,[[1,2,3]])

    def test_invalid_ply_never_creates_empty_obstacle(self):
        for data in (b'not a ply',ply([[1,2,3]],'binary_little_endian')[:-1],ply([[float('nan'),0,0]])):
            with self.assertRaises(ValueError):pc.read_ply(data)
        points,_,info=pc.read_ply(ply([[.001,.002,.003],[float('nan'),0,0]]))
        self.assertEqual(info['removed_nonfinite_points'],1);self.assertEqual(len(points),1)

    def test_wxyz_meters_and_local_z_are_not_xyzw_or_snapped(self):
        result=pc.parse_poses('PoseList:\nSize:2\n'+json.dumps(POSES))
        np.testing.assert_allclose(result[0]['position'],[-75.2872371633,-100.9125512585,578.8536279827])
        np.testing.assert_allclose(result[0]['axis'],[.0739566105035,-.0861153934015,-.9935363902657])
        np.testing.assert_allclose(result[1]['axis'],[-.2049631752905,-.0743639660930,-.9759406218217])
        changed=pc.parse_poses(POSES,order='xyzw')
        self.assertGreater(np.linalg.norm(np.array(changed[0]['axis'])-result[0]['axis']),1.)
        self.assertEqual(result[0]['pose_source']['quaternion_order'],'wxyz')
        self.assertEqual(result[0]['pose_source']['position_reference'],'device_thread_mouth')

    def test_pose_validation_size_zero_quaternion_and_boolean(self):
        for value in ('PoseList: Size:3 '+json.dumps(POSES),[[0,0,0,0,0,0,0],POSES[1]],[[True,0,0,1,0,0,0],POSES[1]]):
            with self.assertRaises(ValueError):pc.parse_poses(value)

    def test_voxel_covers_corners_interior_and_translation(self):
        g=solid.validate_geometry(dict(type='voxel_grid',origin=[0,0,0],size=10,cells=[[0,0,0],[5,0,0]],error_mm=.5))
        for v in ([0,0,0],[9.99,9.99,9.99],[5,5,5],[10.4,0,0]):self.assertEqual(solid.segment_distance(v,v,g),0.)
        self.assertAlmostEqual(solid.segment_distance([12,5,5],[12,5,5],g),1.5,places=5)
        self.assertAlmostEqual(solid.segment_distance([20,5,5],[40,5,5],g),9.5,places=5)
        moved=solid.translated_geometry(g,[0,100,0])
        self.assertEqual(solid.segment_distance([5,105,5],[5,105,5],moved),0.)
        self.assertGreater(solid.segment_distance([5,5,5],[5,5,5],moved),89.)
        part=solid.render_parts({'id':'scan','geometry':g})[0]
        self.assertEqual(part['shape'],'voxel_grid')
        self.assertEqual(part['geometry'],g)

    def test_voxel_tree_matches_analytic_segment_cube_distances(self):
        rng=np.random.default_rng(33);cells=np.unique(rng.integers(-5,6,size=(70,3)),axis=0).tolist();size=3.;pad=.7
        g=solid.validate_geometry(dict(type='voxel_grid',origin=[1,2,3],size=size,cells=cells,error_mm=pad))
        boxes=[dict(min=[[1,2,3][k]+v[k]*size-pad for k in range(3)],
                    max=[[1,2,3][k]+(v[k]+1)*size+pad for k in range(3)]) for v in cells]
        for _ in range(40):
            a,b=rng.uniform(-30,30,(2,3)).tolist()
            expected=min(segment_box_distance(a,b,box) for box in boxes)
            self.assertAlmostEqual(solid.segment_distance(a,b,g),expected,places=5)

    def test_voxel_pair_distance_padding_and_closed_mesh_containment(self):
        from test_solid_geometry import voxel_mesh
        grid=solid.validate_geometry(dict(type='voxel_grid',origin=[2,2,2],size=1,cells=[[0,0,0]]))
        mesh=solid.validate_geometry(voxel_mesh({(0,0,0)},10))
        self.assertEqual(solid.pair_distance({'geometry':grid},{'geometry':mesh}),0.)
        a={'geometry':grid};b={'geometry':solid.freeze(dict(type='sphere',center=[8,2.5,2.5],radius=1,error_mm=.5))}
        self.assertAlmostEqual(solid.pair_distance(a,b),3.5,places=5)
        self.assertAlmostEqual(solid.pair_distance(b,a),3.5,places=5)
        other=solid.translated_geometry(grid,[20,0,0])
        self.assertAlmostEqual(solid.pair_distance(a,{'geometry':other}),19,places=5)

    def test_import_hash_restore_and_obstacle_tampering(self):
        points=np.array([[x,y,z] for x in (0,.03) for y in (0,.03) for z in (0,.03)])
        with tempfile.TemporaryDirectory() as tmp,patch.object(pc,'ROOT',Path(tmp)):
            ref=pc.import_ply(ply(points),filename='../scan.ply')
            self.assertEqual(ref['metadata']['filename'],'scan.ply')
            self.assertEqual(ref['metadata']['collision_points'],8)
            self.assertEqual(ref,pc.import_ply(ply(points)))
            p=validate(dict(start=[-50,0,0],end=[50,0,0],point_cloud=ref))
            self.assertEqual(len(p['obstacles']),1)
            self.assertEqual(validate(p)['point_cloud']['asset_id'],ref['asset_id'])
            with self.assertRaises(ValueError):validate({**p,'obstacles':[]})
            raw=pc.asset_path(ref['asset_id'],'collision.json');raw.write_text('{}')
            with self.assertRaises(ValueError):pc.resolve(ref)
        with self.assertRaises(ValueError):pc.asset_path('../outside','source.ply')

    def test_tilted_manufacturer_mouth_and_four_elbows_restore_export(self):
        ports=pc.parse_poses(POSES)
        p,catalogue=normalize(dict(ports=ports,fitting_catalog='swagelok-316-rt/2.0',diameter_mm=8))
        for port in p['ports']:
            fits=list(mounted(port,catalogue,'elbow'));self.assertEqual(len(fits),4)
            for f in fits+[next(mounted(port,catalogue,'union'))]:
                self.assertIn('rotation_matrix',f)
                expected=np.array(port['position'])-np.array(port['axis'])*port['thread_engagement_mm']
                np.testing.assert_allclose(f['ports'][0]['position'],expected,atol=1e-8)
                np.testing.assert_allclose(f['ports'][0]['axis'],-np.array(port['axis']),atol=1e-8)
                self.assertEqual(mounting_edges(p,[f]),[[port['id'],f['ports'][0]['id']]])
                restored=locked_instance(f,catalogue)
                np.testing.assert_allclose(restored['ports'][1]['seat'],f['ports'][1]['seat'])
                self.assertEqual(restored['rotation_matrix'],f['rotation_matrix'])
                matrix=np.array(step_instances([f])[0]['native_to_world'])
                np.testing.assert_allclose(matrix[:3,:3].T@matrix[:3,:3],np.eye(3),atol=1e-8)
                fine=validation_fittings([f])[0];self.assertEqual(fine['rotation_matrix'],f['rotation_matrix'])

    def test_reflections_and_nonrigid_matrices_rejected(self):
        from fitting_catalog import rigid_rotation
        for matrix in ([[1,0,0],[0,1,0],[0,0,-1]],[[2,0,0],[0,1,0],[0,0,1]]):
            with self.assertRaises(ValueError):rigid_rotation(matrix)


if __name__=='__main__':unittest.main()
