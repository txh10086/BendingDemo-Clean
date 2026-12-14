"""Physical short-offset candidates must retain the original safety/budget path."""
import threading
import unittest
from unittest.mock import patch

from planner import validate, fillet, GeometryError
from network_planner import normalize
from planning_control import scope, SearchStopped
from axis_connector import route_edge
from local_connector import build_candidates, eligible


def raw():
    return dict(start=[-32,-212.5,205], end=[-205,-131.5,190],
        start_direction=[0,-1,0], end_direction=[0,1,0], diameter_mm=8,
        wall_mm=1, radius_mm=25, min_straight_mm=2, clearance_mm=2,
        end_straight_mm=[25,25], algorithm='astar',
        routing_style='equipment_axes_90deg', local_spatial_bends=True,
        planner_options=dict(time_limit_s=1,max_iterations=12000))


def network_input():
    r=raw()
    r['ports']=[dict(id='A',group='G',position=r['start'],axis=r['start_direction']),
                dict(id='B',group='G',position=r['end'],axis=[0,-1,0])]
    r['network_options']=dict(time_limit_s=5,max_layouts=1)
    for k in ('start','end','start_direction','end_direction','end_straight_mm'):r.pop(k)
    return normalize(r)[0]


class LocalConnectorTests(unittest.TestCase):
    def test_invalid_orthogonal_guide_can_produce_valid_bounded_final_tube(self):
        p=validate(raw())
        with self.assertRaises(GeometryError):
            fillet([p['start'],[-32,-262.5,205],[-205,-262.5,205],
                    [-205,-262.5,190],p['end']],p)
        candidates,receipt=build_candidates(p,budget_s=.12,max_iterations=12000,max_work=768000)
        self.assertTrue(candidates,receipt)
        for c in candidates:
            checked=fillet(c['vertices'],p)
            self.assertLess(checked['developed_length_mm'],375)
            self.assertLessEqual(checked['bend_count'],3)
            self.assertNotIn('axis_certificate',c.get('execution',{}))
            self.assertGreaterEqual(c['rows'][0]['Y_mm'],25-1e-6)
            self.assertGreaterEqual(c['rows'][-1]['Y_mm'],25-1e-6)

    def test_intrinsic_feasibility_does_not_skip_obstacle_validation(self):
        p=validate({**raw(),'obstacles':[dict(id='wall',min=[-150,-1000,-1000],max=[-140,1000,1000])]})
        candidates,receipt=build_candidates(p,budget_s=.12,max_iterations=12000,max_work=768000)
        self.assertFalse(candidates)
        self.assertGreater(receipt['rejections'].get('OBSTACLE_COLLISION',0),0)

    def test_modes_and_prescribed_geometry_are_excluded(self):
        p=validate(raw())
        for change in ({'local_spatial_bends':False},{'algorithm':'templates'},
                       {'routing_style':'algorithm_default'}, {'start_direction':[.6,.8,0]},
                       {'centerline':[[0,0,0],[1,1,1]]}):
            self.assertFalse(eligible({**p,**change}))

    def test_cancel_is_not_converted_to_fallback(self):
        event=threading.Event();event.set()
        with scope(cancel=event),self.assertRaises(SearchStopped):
            build_candidates(validate(raw()),budget_s=.12,max_iterations=12000,max_work=768000)

    def test_exhaustion_never_returns_unchecked_partial(self):
        for limits in (dict(budget_s=1e-10,max_iterations=12000,max_work=768000),
                       dict(budget_s=.12,max_iterations=1,max_work=1)):
            c,r=build_candidates(validate(raw()),**limits)
            self.assertFalse(c)
            self.assertLessEqual(r['iterations_used'],limits['max_iterations'])
            self.assertLessEqual(r['search_work_used'],limits['max_work'])

    def test_fallback_called_once_and_remaining_budget_is_deducted(self):
        p=network_input();seen=[]
        def fallback(edge,reduced,*args):
            seen.append(reduced['planner_options'])
            return [],dict(code='NO_VALID_PIPE')
        c,info=route_edge(['A','B'],p,[],[],{},0,fallback=fallback)
        self.assertTrue(c,info)
        self.assertEqual(len(seen),1)
        # The Windows monotonic clock can quantize a sub-tick helper to zero.
        self.assertLessEqual(seen[0]['time_limit_s'],p['planner_options']['time_limit_s'])
        self.assertLess(seen[0]['max_iterations'],p['planner_options']['max_iterations'])
        self.assertEqual(info['code'],'OK')

    def test_direct_and_reuse_keep_original_entry(self):
        p=network_input();token=object()
        with patch('local_connector.build_candidates',side_effect=AssertionError('unexpected')):
            reuse=[dict(connection=['A','B'],vertices=[p['ports'][0]['seat'],p['ports'][1]['seat']])]
            self.assertIs(route_edge(['A','B'],p,[],[],{},0,reuse,
                fallback=lambda *args:token),token)

    def test_existing_first_feasible_policy_accepts_verified_seed_without_optimality_claim(self):
        p={**network_input(),'_first_feasible':True}
        with patch('network_planner._route_edge_search',side_effect=AssertionError('unneeded search')) as fallback:
            c,info=route_edge(['A','B'],p,[],[],{},0,fallback=fallback)
        self.assertTrue(c)
        self.assertTrue(info['local_connector']['first_feasible_policy'])
        self.assertFalse(info['local_connector']['fallback'])
        self.assertTrue(all('axis_certificate' not in x['execution'] for x in c))


if __name__=='__main__':unittest.main()
