"""Short physical endpoint search precedes backend routing and never retracts."""
import copy
import threading
import time
import unittest
from unittest.mock import patch

from endpoint_geometry import short_lead_search
from planner import validate,fillet
from planning_control import SearchStopped,scope
from network_planner import solve_network,normalize,verify_solution,route_edge


def isolated(obstacles=()):
    return validate(dict(start=[0,0,0],end=[200,0,0],start_direction=[0,0,1],end_direction=[0,0,-1],
                         diameter_mm=8,wall_mm=1,radius_mm=25,min_straight_mm=20,clearance_mm=6,
                         algorithm='eit_star',end_straight_mm=[25,25],obstacles=list(obstacles)))


def network_task():
    return dict(ports=[dict(id='A',position=[0,0,0],axis=[0,0,1]),
                       dict(id='B',position=[220,0,40],axis=[0,0,1])],connections=[['A','B']],
                algorithm='eit_star',radius_mm=25,min_straight_mm=20,clearance_mm=6,diameter_mm=8,
                planner_options=dict(time_limit_s=1.5,seed=7,max_iterations=24000),
                network_options=dict(max_layouts=1,time_limit_s=10,layout_strategy='feedback'))


class InitialEndpointTests(unittest.TestCase):
    def test_starts_at_actual_straight_limit_and_pays_radius_trim(self):
        p=isolated();before=copy.deepcopy(p)
        candidate,receipt=short_lead_search(p,budget_s=1)
        self.assertIsNotNone(candidate);self.assertEqual(receipt['checks'],1)
        self.assertAlmostEqual(candidate['rows'][0]['Y_mm'],25,places=4)
        self.assertAlmostEqual(candidate['rows'][-1]['Y_mm'],25,places=4)
        self.assertAlmostEqual(candidate['vertices'][1][2],50,places=4)
        self.assertEqual(candidate['bend_count'],2)
        self.assertEqual(p,before)
        self.assertTrue(all(r['R_mm']==25 for r in candidate['rows'] if r['kind']=='BEND'))

    def test_obstacle_requires_extension_and_all_prior_candidates_are_rejected(self):
        p=isolated([dict(id='wall',min=[70,-20,30],max=[130,20,90])])
        candidate,receipt=short_lead_search(p,budget_s=2,max_checks=81)
        self.assertIsNotNone(candidate);self.assertGreater(receipt['checks'],1)
        self.assertTrue(all(r['outcome']!='PASS' for r in receipt['attempts'][:-1]))
        extras=[sum(r['extra_straights_mm']) for r in receipt['attempts']]
        self.assertEqual(extras,sorted(extras))
        self.assertGreater(max(v[2] for v in candidate['vertices']),100)
        fillet(candidate['vertices'],p)

    def test_single_bend_ray_intersection_uses_original_finished_validator(self):
        p=isolated();p.update(end=[240,160,0],start_direction=[1,0,0],end_direction=[0,1,0])
        candidate,receipt=short_lead_search(p,budget_s=1)
        self.assertEqual(candidate['bend_count'],1)
        self.assertEqual(receipt['attempts'][0]['family'],'one_bend_ray_intersection')
        self.assertEqual(candidate['rows'][0]['Y_mm'],215)

    def test_manufacturing_limits_cannot_be_bypassed_by_extension(self):
        p=isolated();p['machine_limits']={'max_length_mm':50}
        candidate,receipt=short_lead_search(p,budget_s=1,max_checks=8)
        self.assertIsNone(candidate);self.assertLessEqual(receipt['checks'],8)
        self.assertTrue(receipt['rejections'])

    def test_axial_template_and_prescribed_modes_do_not_enter_spatial_initializer(self):
        for extra in ({'algorithm':'templates'},{'algorithm':'astar'},{'algorithm':'state_lattice'},
                      {'routing_style':'equipment_axes_90deg','local_spatial_bends':True},
                      {'centerline':[[0,0,0],[200,0,0]]}):
            candidate,receipt=short_lead_search({**isolated(),**extra})
            self.assertIsNone(candidate);self.assertEqual(receipt['checks'],0)

    def test_iteration_clock_and_cancellation_are_bounded(self):
        p=isolated([dict(min=[70,-20,30],max=[130,20,90])])
        candidate,receipt=short_lead_search(p,budget_s=1,max_checks=1)
        self.assertIsNone(candidate);self.assertEqual(receipt['checks'],1)
        event=threading.Event();event.set()
        with scope(event),self.assertRaises(SearchStopped) as caught:short_lead_search(p)
        self.assertEqual(caught.exception.reason,'cancelled')
        started=time.monotonic()
        with scope(deadline=started+.005):short_lead_search(p,budget_s=1)
        self.assertLess(time.monotonic()-started,.1)

    def test_network_first_archive_is_short_without_backend_or_post_retraction(self):
        raw=network_task();archived=[]
        with patch('network_planner.solve',side_effect=AssertionError('no backend needed')),\
             patch('tube_optimization.refine_spatial',side_effect=AssertionError('no post retraction')):
            result=solve_network(raw,candidate_sink=lambda solution,p:archived.append(copy.deepcopy(solution)))
        self.assertEqual(len(archived),1)
        best=result['solutions'][0]
        self.assertEqual(best['fingerprint'],result['initial_solution']['fingerprint'])
        self.assertLess(best['tubes'][0]['rows'][0]['Y_mm'],30)
        self.assertTrue(verify_solution(copy.deepcopy(best),normalize(raw)[0]))
        self.assertFalse(any(a.get('route_comparisons') for a in result['execution']['attempts']))
        self.assertEqual(result['input']['radius_mm'],25);self.assertEqual(result['input']['clearance_mm'],6)

    def test_failed_short_family_falls_back_with_remaining_original_limits(self):
        raw=network_task();p=normalize(raw)[0];calls=[]
        def backend(task,**kwargs):
            calls.append(task)
            return dict(candidates=[dict(vertices=[[0,0,110],[220,0,110]])],rejections={},
                        execution=dict(actual_algorithm='eit_star',attempts=[]))
        with patch('endpoint_geometry.short_lead_search',return_value=(None,dict(checks=4,termination='bounded_family_exhausted'))),\
             patch('network_planner.solve',side_effect=backend):
            tubes,info=route_edge(['A','B'],p,[],[],{},7)
        self.assertTrue(tubes);self.assertEqual(len(calls),1)
        self.assertEqual(calls[0]['planner_options']['max_iterations'],23996)
        self.assertLessEqual(calls[0]['planner_options']['time_limit_s'],1.5)
        for key in ('radius_mm','clearance_mm','min_straight_mm'):
            self.assertEqual(calls[0][key],p[key])
        self.assertIn('initial_endpoint_search',info)


if __name__=='__main__':unittest.main()
