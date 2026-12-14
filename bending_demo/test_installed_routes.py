"""Cold scan proposals, measured turn windows and scope isolation."""
import copy
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

import point_cloud as pc
from endpoint_geometry import short_lead_search
from fitting_catalog import VERSION
from installed_routes import applicable, axis_probe, breakout, proposals
from network_planner import approaches, normalize, solve_network, verify_solution
from planning_control import SearchStopped, scope
from planner import GeometryError
from solid_geometry import freeze
from test_point_cloud import ply


class InstalledRouteTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(pc, 'ROOT', Path(root)))
        self.cloud = pc.import_ply(ply([[0,0,0], [150,0,240], [60,90,180]]),
            units='mm', voxel_mm=.5, padding_mm=0, mode='surface_voxels')
        ports = pc.parse_poses([[0,0,0,1,0,0,0], [150,0,240,1,0,0,0]],
            units='mm', position_reference='installed_fitting_center')
        for port in ports:
            port['min_straight_mm'] = 0
        self.raw = dict(ports=ports, point_cloud=self.cloud, fitting_catalog=VERSION,
            algorithm='eit_star', diameter_mm=8, radius_mm=25, wall_mm=1, clearance_mm=1,
            min_straight_mm=0, pipe_clearance_mm=0,
            network_options=dict(max_layouts=1, time_limit_s=10, stop_after_first_solution=True),
            planner_options=dict(seed=7,time_limit_s=3,max_iterations=12000))
        scene, _ = normalize(self.raw)
        a,b = scene['ports']
        self.local = dict(scene, start=a['seat'], end=b['seat'], start_direction=a['axis'],
            end_direction=[-v for v in b['axis']], end_straight_mm=[0.,0.],
            _contacts=approaches(a,b,scene,[])[1])

    def test_obstruction_at_end_of_contact_enables_earlier_turn(self):
        def grid(cells):
            return freeze(dict(type='voxel_grid', size=.5, origin=[0.,0.,0.], cells=cells, error_mm=0.))
        seat,axis = np.zeros(3),np.array([0.,0.,1.])
        g = grid([[0,0,0],[9,0,40]])
        first, options = axis_probe(seat,axis,20,[g],5,25)
        self.assertTrue(0 < first < 20)
        self.assertTrue(options)
        self.assertTrue(all(0 < row[1] < 20 for row in options))
        self.assertFalse(axis_probe(seat,axis,20,[grid([[0,0,0]])],5,25)[1])
        self.assertEqual(len(g['cells']),2)

    def test_network_without_hints_or_connections_checks_both_outlets(self):
        original = copy.deepcopy(self.raw)
        result = solve_network(self.raw)
        self.assertEqual(original,self.raw)
        sol = result['solutions'][0]
        self.assertTrue(verify_solution(sol,normalize(self.raw)[0]))
        t = sol['tubes'][0]
        receipt = t['execution']['initial_endpoint_search']
        self.assertEqual(receipt['policy'],'installed_outlet_geometry/1.0')
        self.assertEqual(receipt['attempts'][-1]['outcome'],'PASS')
        self.assertEqual(len(receipt['outlet_probes']),2)
        self.assertTrue(all(b['radius_mm']==25 for b in t['bends']))
        self.assertFalse(result.get('machine_ready'))

    def test_reversed_terminals_and_arbitrary_port_names(self):
        p = copy.deepcopy(self.local)
        for i,c in enumerate(p['_contacts']):
            c['socket'] = 'renamed-'+str(i)
        q = dict(p, start=p['end'],end=p['start'],
            start_direction=[-v for v in p['end_direction']],
            end_direction=[-v for v in p['start_direction']])
        a,_ = next(proposals(p,{}))
        b,_ = next(proposals(q,{}))
        np.testing.assert_allclose(a,b[::-1],atol=1.e-7)

    def test_gentle_release_only_for_a_forward_reachable_corner(self):
        origin, a, b = np.zeros(3), np.array([0.,0.,1.]), np.array([1.,0.,0.])
        window = [(.3,11.,90,np.array([0.,1.,0.]))]
        path, meta = next(breakout(origin,a,np.array([-110.,0.,150.]),b,20.,window))
        self.assertEqual(meta['turn_deg'],15)
        self.assertAlmostEqual(np.linalg.norm(path[2]-path[1]),16)
        self.assertAlmostEqual(path[1][2]-20*np.tan(np.deg2rad(7.5)),11)
        _, meta = next(breakout(origin,a,np.array([110.,0.,150.]),b,20.,window))
        self.assertEqual(meta['turn_deg'],30)

    def test_spatial_mode_and_two_installed_seats_required(self):
        p = self.local
        self.assertTrue(applicable(p))
        for change in (dict(algorithm='templates'),dict(algorithm='state_lattice'),
                       dict(routing_style='equipment_axes_90deg'),dict(centerline=[]),
                       dict(end_straight_mm=[1.,0.]),dict(min_straight_mm=2.),
                       dict(_contacts=p['_contacts'][:1]),dict(point_cloud=None)):
            self.assertFalse(applicable({**p, **change}))

    def test_check_cap_and_cancellation(self):
        p = self.local
        with patch('planner.fillet',side_effect=GeometryError('TEST','rejected')):
            result, receipt = short_lead_search(p,budget_s=1,max_checks=2)
        self.assertIsNone(result)
        self.assertEqual(receipt['checks'],2)
        self.assertEqual(receipt['termination'],'iteration_limit')
        event=threading.Event()
        event.set()
        with scope(event), self.assertRaises(SearchStopped):
            short_lead_search(p,budget_s=1)


if __name__ == '__main__':
    unittest.main()
