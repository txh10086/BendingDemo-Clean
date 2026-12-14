"""Field registration centers are fixed tube ends with pair-specific scan contact."""
import copy
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import point_cloud as pc
from collision import contact_allows
from fitting_catalog import mounted, VERSION
from fittings import check_topology
from network_planner import approaches, normalize, solve_network, verify_solution
from planner import expanded, InputError, segment_hits_box
from test_point_cloud import ply


class InstalledOutletTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.object(pc, 'ROOT', Path(directory.name)))
        self.points = [[0, 0, 0], [120, 0, 0], [50, 40, 4]]
        h = math.sqrt(.5)
        self.csv = ('\ufeff"工件名称","场景坐标系","位姿方向","质量状态","quality_passed",'
                    '"X_mm","Y_mm","Z_mm","qw","qx","qy","qz"\r\n'
                    f'"A,直通",camera,几何中心→场景,待确认,false,0,0,0,{h},0,{h},0\r\n'
                    f'B,camera,几何中心→场景,待确认,false,120,0,0,{h},0,{-h},0\r\n')
        self.raw = dict(ports=pc.parse_poses(self.csv,position_reference='installed_fitting_center'),
                        fitting_catalog=VERSION,diameter_mm=8,min_straight_mm=20,clearance_mm=1,
                        algorithm='network_baseline',network_options=dict(max_layouts=1,time_limit_s=12,stop_after_first_solution=True))
        self.set_cloud()

    def set_cloud(self):
        self.raw['point_cloud'] = pc.import_ply(ply(self.points),units='mm',mode='surface_voxels',voxel_mm=2,padding_mm=1)

    def test_csv_named_fields_preserve_axis_center_label_and_quality(self):
        p,_=normalize(self.raw)
        a,b=p['ports']
        self.assertEqual(a['label'],'A,直通')
        self.assertEqual(b['seat'],[120,0,0])
        self.assertEqual(b['pose_source']['registration']['quality_passed'],'false')
        self.assertEqual(b['pose_source']['position_units'],'mm')
        np.testing.assert_allclose([a['axis'],b['axis']],[[1,0,0],[-1,0,0]],atol=1e-12)
        self.assertEqual(a['adapter'],'direct')
        self.assertNotIn('port_thread',a)
        self.assertEqual(normalize(p)[0]['ports'],p['ports'])
        with self.assertRaises(ValueError):
            pc.parse_poses(self.csv.replace('B,camera,','B,other,'),position_reference='installed_fitting_center')
        with self.assertRaises(ValueError):
            pc.parse_poses(self.csv,position_reference='installed_fitting_center',outward='-Z')
        with self.assertRaises(ValueError):
            pc.parse_poses(self.csv)
        task=copy.deepcopy(self.raw);task['ports'][0]['axis']=[-1,0,0]
        with self.assertRaises(InputError):
            normalize(task)

    def test_registration_export_keeps_manual_adjustment_and_quality_metrics(self):
        lines=self.csv.splitlines()
        suffix=',manual_adjusted,HALCON分数,场景覆盖率_0到1,模板支持率_0到1,匹配点RMSE_mm'
        sample='\n'.join([lines[0]+suffix,lines[1]+',true,0.24,0.37,0.61,1.08',lines[2]+',false,0,0,0,'])
        ports=pc.parse_poses(sample,position_reference='installed_fitting_center')
        meta=ports[0]['pose_source']['registration']
        self.assertEqual((meta['manual_adjusted'],meta['HALCON分数'],meta['场景覆盖率_0到1'],
                          meta['模板支持率_0到1'],meta['匹配点RMSE_mm']),('true','0.24','0.37','0.61','1.08'))
        self.assertEqual(ports[1]['pose_source']['registration']['HALCON分数'],'0')
        self.assertEqual(normalize({**self.raw,'ports':ports})[0]['ports'][0]['pose_source'],ports[0]['pose_source'])

    def test_only_this_end_can_share_its_own_finite_axial_contact(self):
        self.points.append([24,0,0]);self.set_cloud()
        p,_=normalize(self.raw);a,b=p['ports']
        original=pc.asset_bytes(p['point_cloud']['asset_id'],'collision.json')
        contacts=approaches(a,b,p,[])[1]
        box={**expanded(p['obstacles'][0],5.01),'id':'point-cloud/body'}
        self.assertTrue(segment_hits_box([0,0,0],[8,0,0],box))
        self.assertTrue(contact_allows([0,0,0],[8,0,0],box,contacts))
        self.assertFalse(contact_allows([0,0,0],[8,0,0],box,[c for c in contacts if c['socket']==b['id']]))
        self.assertFalse(contact_allows([0,-5,0],[0,5,0],box,contacts))
        self.assertFalse(contact_allows([0,0,0],[25,0,0],box,contacts))
        self.assertFalse(contact_allows([0,0,0],[8,0,0],{**box,'id':'external/body'},contacts))
        result=solve_network(self.raw)
        self.assertFalse(result['solutions'])
        self.assertIn('OUTLET_LEAD_COLLISION',result['failures'])
        self.assertEqual(pc.asset_bytes(p['point_cloud']['asset_id'],'collision.json'),original)

    def test_complete_route_and_mixed_threaded_topology(self):
        p,_=normalize(self.raw);r=solve_network(self.raw)
        self.assertTrue(r['solutions'])
        s=r['solutions'][0]
        self.assertEqual(s['fittings'],[])
        self.assertTrue(verify_solution(s,p))
        tube=s['tubes'][0]
        self.assertEqual(tube['connection'],['P1','P2'])
        self.assertAlmostEqual(tube['metrics']['length_mm'],120)
        mixed=copy.deepcopy(self.raw)
        legacy=mixed['ports'][1]
        for field in ('pose_source','scan_contact_mode','socket_contact_mm'):
            legacy.pop(field)
        m,catalogue=normalize(mixed)
        b=next(mounted(m['ports'][1],catalogue,'union'))
        check_topology(m,[b],[['P1',b['ports'][1]['id']]])
        with self.assertRaises(InputError):
            check_topology(m,[],[['P1','P2']])
        duplicate=copy.deepcopy(b);duplicate['mount']['device_port']='P1'
        with self.assertRaises(InputError):
            check_topology(m,[b,duplicate],[['P1',b['ports'][1]['id']]])


if __name__=='__main__':
    unittest.main()
