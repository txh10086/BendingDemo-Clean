"""Real screenshot regression and shared spatial-refinement contracts."""
import copy
import json
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from planner import fillet, mul, solve
from collision import prepared
from evaluation import score
from fittings import check_topology
from network_planner import normalize, verify_solution, network_metrics, approaches, fitting_boxes, tube_capsules
from planning_control import scope, SearchStopped
from tube_optimization import refine_spatial, refinement_key
import network_planner as network


def screenshot():
    fixture = json.loads((Path(__file__).parent/'experiment_fixtures/spatial_corner.json').read_text('utf-8'))
    p, _ = normalize(fixture['input'])
    solution = fixture['solution']
    tube = next(t for t in solution['tubes'] if t['id']=='P05')
    endpoints = check_topology(p, solution['fittings'], solution['connections'])
    a, b = map(endpoints.get, tube['connection'])
    occupied = list(p.get('capsules', []))
    for other in solution['tubes']:
        if other is not tube:
            occupied += tube_capsules(other, p['diameter_mm']/2, other['id'])
    full = {**p, 'start':a['seat'], 'end':b['seat'], 'start_direction':a['axis'],
            'end_direction':mul(b['axis'],-1), 'end_straight_mm':[a['min_straight_mm'],b['min_straight_mm']],
            'obstacles':p['obstacles']+fitting_boxes(solution['fittings']), 'capsules':occupied,
            '_contacts':approaches(a,b,p,solution['fittings'])[1]}
    return fixture, p, solution, tube, prepared(full)


class SpatialRefinementTests(unittest.TestCase):
    def test_reused_tube_is_improved_without_restarting_backend(self):
        _,p,solution,tube,full=screenshot();original=copy.deepcopy(tube)
        occupied=[]
        for other in solution['tubes']:
            if other is not tube:occupied+=tube_capsules(other,p['diameter_mm']/2,other['id'])
        with patch('network_planner.solve',side_effect=AssertionError('Reused route must not restart backend')):
            candidates,info=network.route_edge(tube['connection'],p,solution['fittings'],occupied,{},17,[tube])
        self.assertEqual(info['code'],'OK');self.assertGreater(len(candidates),1)
        self.assertEqual(tube,original)
        self.assertTrue(any(c['vertices']==fillet(tube['vertices'],full)['vertices'] for c in candidates))
        best=min(candidates,key=lambda c:refinement_key(c,full))
        self.assertLess(best['developed_length_mm'],tube['developed_length_mm'])
        meta=best['execution']['spatial_refinement']
        self.assertTrue(meta['selected_improvement']);self.assertEqual(meta['reuse_passes'],1)
        retained={**best,'connection':tube['connection']}
        with patch('network_planner.solve',side_effect=AssertionError('No additional backend')):
            next_candidates,_=network.route_edge(tube['connection'],p,solution['fittings'],occupied,{},17,[retained])
        next_best=min(next_candidates,key=lambda c:refinement_key(c,full))
        self.assertLessEqual(refinement_key(next_best,full),refinement_key(best,full))
        self.assertEqual(next_best['execution']['spatial_refinement']['reuse_passes'],2)
        tube.update(next_best)
        self.assertTrue(verify_solution(solution,p))

    def test_screenshot_corner_improves_in_complete_fixed_network(self):
        fixture,p,solution,tube,full=screenshot();original=copy.deepcopy(solution)
        improvements,meta=refine_spatial(tube,full,budget_s=2,max_checks=320)
        self.assertTrue(improvements)
        best=min(improvements,key=lambda c:refinement_key(c,full))
        self.assertLess(best['developed_length_mm'],tube['developed_length_mm']-20)
        self.assertLess(max(abs(r['C_deg']) for r in best['rows']),tube['metrics']['max_c_deg']-10)
        self.assertLessEqual(meta['checks'],320)
        self.assertEqual(solution,original)
        tube.update(best)
        self.assertTrue(verify_solution(solution,p))
        metrics=network_metrics(solution['tubes'],solution['fittings'],p)
        evaluation=score(metrics,p['evaluation'],fixture['evaluation_reference'])
        # The historical fixture lacks per-bend sharpness. Recompute both sides
        # from their YBC/geometry under the same current metric definition.
        self.assertTrue(verify_solution(original,p))
        original_metrics=network_metrics(original['tubes'],original['fittings'],p)
        original_evaluation=score(original_metrics,p['evaluation'],fixture['evaluation_reference'])
        self.assertLess(evaluation['score'],original_evaluation['score'])
        for a,b in zip(solution['tubes'],original['tubes']):
            if a['id']=='P05':continue
            self.assertEqual(a['vertices'],b['vertices']);self.assertEqual(a['rows'],b['rows'])
        self.assertEqual(solution['fittings'],original['fittings'])

    def test_axial_templates_and_prescribed_geometry_are_not_refined(self):
        _,_,_,tube,full=screenshot()
        for extra in ({'routing_style':'equipment_axes_90deg'},
                      {'routing_style':'equipment_axes_90deg','local_spatial_bends':True},
                      {'algorithm':'templates'}, {'centerline':tube['vertices']}):
            with self.subTest(extra=extra):
                out,meta=refine_spatial(tube,{**full,**extra})
                self.assertFalse(out);self.assertEqual(meta['checks'],0)

    def test_work_limit_and_parent_deadline_keep_original_available(self):
        _,_,_,tube,full=screenshot();original=copy.deepcopy(tube)
        out,meta=refine_spatial(tube,full,budget_s=1,max_checks=1)
        self.assertLessEqual(meta['checks'],1);self.assertEqual(tube,original)
        began=time.monotonic()
        with scope(deadline=began+.015):
            out,meta=refine_spatial(tube,full,budget_s=2,max_checks=10000)
        self.assertLess(time.monotonic()-began,.15)
        self.assertEqual(tube,original)
        for candidate in out:fillet(candidate['vertices'],full)

    def test_cancel_is_propagated(self):
        _,_,_,tube,full=screenshot();event=threading.Event();event.set()
        with scope(event),self.assertRaises(SearchStopped) as caught:
            refine_spatial(tube,full)
        self.assertEqual(caught.exception.reason,'cancelled')

    def test_single_entry_refines_backend_path_and_keeps_original(self):
        _,_,_,tube,full=screenshot()
        task={k:v for k,v in full.items() if not k.startswith('_')}
        task.update(algorithm='eit_star',planner_options=dict(seed=17,time_limit_s=2,max_iterations=12000,attempts=1))
        # A small isolated version lets the real common examiner check endpoint
        # and manufactured geometry without test-only contact exemptions.
        task.update(start=[0,0,0],end=[200,100,0],start_direction=[1,0,0],end_direction=[1,0,0],
                    obstacles=[],capsules=[],end_straight_mm=[25,25])
        task.pop('scene',None);task.pop('scene_geometry_sha256',None)
        path=[[0,0,0],[40,0,0],[100,-60,50],[160,100,0],[200,100,0]]
        original=fillet(path,{**task,'machine_limits':{}})
        def backend(algorithm,p,q,examine,execution=None):
            examine('known backend path',path)
            if execution is not None:execution.update(actual_algorithm=algorithm,attempts=[])
        with patch('algorithms.run',side_effect=backend):result=solve(task)
        self.assertTrue(result['candidates'])
        self.assertGreater(result['execution']['spatial_refinement']['checks'],0)
        self.assertLess(result['candidates'][0]['developed_length_mm'],original['developed_length_mm'])
        self.assertGreater(result['candidate_count'],1)


if __name__=='__main__':unittest.main()
