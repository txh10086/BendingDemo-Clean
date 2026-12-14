"""Mixed-resolution scan occupancy and terminal-only socket contact regressions."""
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import point_cloud as pc
from fitting_catalog import VERSION
from network_planner import approaches, normalize
from planner import fillet, GeometryError
from solid_geometry import points_distance
from test_point_cloud import ply


class OutletResolutionTests(unittest.TestCase):
    def setUp(self):
        root=self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(pc,'ROOT',Path(root)))
        self.data=ply([[.1,.1,11.35],[3.99,.1,11.35],[4.01,.1,11.35],[100,100,100]])
        self.regions=dict(voxel_mm=.5,radius_mm=5,length_mm=20,regions=[dict(center_mm=[0,0,0],axis=[0,0,1])])

    def cloud(self,settings=None,voxel=4):
        return pc.import_ply(self.data,units='mm',voxel_mm=voxel,padding_mm=0,mode='surface_voxels',outlet_refinement=settings)

    @staticmethod
    def task(ref,height):
        h=math.sqrt(.5)
        ports=pc.parse_poses([[0,0,0,1,0,0,0],[65,0,height,h,0,-h,0]],units='mm',position_reference='installed_fitting_center')
        return dict(ports=ports,point_cloud=ref,fitting_catalog=VERSION,diameter_mm=8,
                    radius_mm=25,wall_mm=1,min_straight_mm=10,clearance_mm=1)

    def test_arc_cannot_inherit_its_endpoints_straight_contact(self):
        self.data=ply([[.1,.1,11.35],[100,100,100]])
        ref=self.cloud(voxel=.5)
        for height,rejected in ((41,True),(46,False)):
            with self.subTest(height=height):
                task,_=normalize(self.task(ref,height));a,b=task['ports']
                local={**task,'start_direction':a['axis'],'end_direction':[-v for v in b['axis']],
                       '_contacts':approaches(a,b,task,[])[1]}
                vertices=[[0,0,0],[0,0,height],[65,0,height]]
                if rejected:
                    with self.assertRaises(GeometryError) as ex:fillet(vertices,local)
                    self.assertEqual(ex.exception.code,'OBSTACLE_COLLISION')
                else:self.assertEqual(len(fillet(vertices,local)['bends']),1)
                reverse={**local,'start_direction':b['axis'],'end_direction':[-v for v in a['axis']],
                         '_contacts':approaches(b,a,task,[])[1]}
                if rejected:
                    with self.assertRaises(GeometryError) as ex:fillet(vertices[::-1],reverse)
                    self.assertEqual(ex.exception.code,'OBSTACLE_COLLISION')
                else:self.assertEqual(len(fillet(vertices[::-1],reverse)['bends']),1)

    def test_boundary_coverage_hash_and_round_trip(self):
        base=self.cloud();ref=self.cloud(self.regions)
        self.assertNotEqual(base['asset_id'],ref['asset_id'])
        self.assertEqual(base['source_sha256'],ref['source_sha256'])
        m=ref['metadata']
        self.assertEqual(m['display_sha256'],base['metadata']['display_sha256'])
        self.assertEqual((m['outlet_points'],m['surrounding_points']),(3,1))
        self.assertEqual(m['occupied_voxels'],m['outlet_cells']+m['surrounding_cells'])
        self.assertEqual(self.cloud(m['outlet_refinement']),ref)
        raw=self.task(ref,46);task,_=normalize(raw)
        near,far=task['obstacles']
        self.assertEqual(far['id'],'point-cloud/surroundings')
        self.assertEqual(far['geometry']['size'],4)
        self.assertTrue(all(d==0 for d in points_distance([[.1,.1,11.35],[3.99,.1,11.35],[4.01,.1,11.35]],near['geometry'])))
        self.assertEqual(points_distance([[100,100,100]],far['geometry'])[0],0)
        self.assertEqual([o['id'] for o in normalize(task)[0]['obstacles']],[near['id'],far['id']])
        with self.assertRaises(ValueError):normalize({**task,'obstacles':[near]})
        nearonly=self.cloud({**self.regions,'radius_mm':250})
        self.assertEqual(nearonly['metadata']['surrounding_cells'],0)
        self.assertEqual(len(normalize(self.task(nearonly,46))[0]['obstacles']),1)

    def test_invalid_or_over_budget_refinement_rejected(self):
        for changes in ({'voxel_mm':.7},{'voxel_mm':4},{'regions':[]},{'regions':[dict(center_mm=[0,0,0],axis=[0,0,0])]}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.cloud({**self.regions,**changes})
        with patch.object(pc,'MAX_CELLS',1),self.assertRaises(ValueError):self.cloud(self.regions)

    def test_peripheral_voxels_block_a_tube_and_do_not_become_user_obstacles(self):
        self.data=ply([[.1,.1,.1],[40.1,.1,46.1],[100,100,100]])
        raw=self.task(self.cloud(self.regions),46)
        raw['extra_obstacles']=[dict(id='fixture',min=[-80,-80,-80],max=[-75,-75,-75])]
        p,_=normalize(raw)
        self.assertEqual([o['id'] for o in normalize(p)[0]['extra_obstacles']],['fixture'])
        a,b=p['ports']
        local={**p,'start_direction':a['axis'],'end_direction':[-v for v in b['axis']],
               '_contacts':approaches(a,b,p,[])[1]}
        with self.assertRaises(GeometryError) as ex:fillet([[0,0,0],[0,0,46],[65,0,46]],local)
        self.assertEqual(ex.exception.code,'OBSTACLE_COLLISION')
        self.assertIn('point-cloud/surroundings',str(ex.exception))

