"""Integration and boundary tests, using actual upstream backends."""
import copy
import json
import math
from pathlib import Path
import unittest
from unittest.mock import patch
from planner import EXAMPLES,solve,fillet,validate,InputError
from algorithms import OMPL_IDS,catalog

class OpenPlannerTests(unittest.TestCase):
    def task(self,algorithm):
        return {**EXAMPLES[3],'algorithm':algorithm,'planner_options':{'seed':7,'time_limit_s':3,'max_iterations':2000,'attempts':1}}

    def test_all_registered_backends_available(self):
        self.assertEqual(len(catalog()),15)
        self.assertTrue(all(x['available'] for x in catalog()))

    def test_forced_search_never_calls_templates(self):
        # A feasible template must not mask the selected backend.
        for algorithm in ('astar','theta_star','lazy_theta_star','state_lattice',*OMPL_IDS):
            with self.subTest(algorithm=algorithm),patch('planner.template_paths',side_effect=AssertionError('unrequested fallback')):
                result=solve(self.task(algorithm))
                self.assertEqual(result['execution']['actual_algorithm'],algorithm)
                self.assertFalse(result['execution']['fallback_used'])
                if algorithm in OMPL_IDS:
                    self.assertEqual(result['execution']['attempts'][0]['backend'],'OMPL')
                    self.assertEqual(result['execution']['attempts'][0]['algorithm'],algorithm)
                for c in result['candidates']:
                    verified=fillet(c['vertices'],validate(result['input']))
                    self.assertLess(verified['roundtrip_position_error_mm'],1e-6)

    def test_collision_never_becomes_success(self):
        for algorithm in ('theta_star','lazy_theta_star','state_lattice',*OMPL_IDS,'slsqp'):
            task={**EXAMPLES[5],'algorithm':algorithm,'planner_options':{'time_limit_s':.2,'max_iterations':100,'attempts':1}}
            with self.subTest(algorithm=algorithm):
                result=solve(task)
                self.assertEqual(result['status'],'NO_VALID_CANDIDATE')
                self.assertFalse(result['candidates'])
                self.assertFalse(result['machine_ready'])

    def test_unknown_and_conflicting_settings(self):
        for patch_ in ({'algorithm':'invented'},{'algorithm':'rrt_star','centerline':[[0,0,0],[500,0,0]]},
                       {'planner_options':{'seed':1.5}},{'planner_options':{'time_limit_s':float('nan')}},
                       {'planner_options':{'iterations_typo':5}}):
            with self.subTest(patch=patch_),self.assertRaises(InputError):solve({**EXAMPLES[3],**patch_})

    def test_missing_worker_does_not_fallback(self):
        with patch('algorithms.WORKER',Path('missing-executable-for-test')),self.assertRaisesRegex(InputError,'依赖不可用'):
            solve(self.task('rrt_connect'))

    def test_grid_memory_is_bounded(self):
        task=self.task('theta_star');task['end']=[9500,9500,9500];task['planner_options']['grid_step_mm']=5
        with self.assertRaisesRegex(InputError,'30万个'):solve(task)

    def test_theta_goal_connector_uses_a_free_voxel(self):
        from algorithms import visible
        from grid_planners import grid_search
        a=(0.,0.,0.);b=(95.,0.,0.)
        boxes=[{'min':(103.,-5.,-5.),'max':(108.,5.,5.)}]
        paths,meta=grid_search('theta_star',a,b,[[-20.,-20.,-20.],[140.,40.,40.]],boxes,
                              {'grid_step_mm':20.,'time_limit_s':3.,'max_iterations':1000})
        self.assertEqual(meta['termination'],'exact_grid_goal')
        self.assertTrue(paths)
        self.assertEqual(paths[0][-1],b)
        self.assertTrue(all(visible(x,y,boxes) for x,y in zip(paths[0],paths[0][1:])))
        # The nearest grid point at x=100 is in an occupied voxel. Use x=80.
        self.assertEqual(paths[0][-2],(80.,0.,0.))

    def test_axis_restrictions_are_explicit(self):
        for algorithm in ('astar','state_lattice'):
            with self.subTest(algorithm=algorithm),self.assertRaisesRegex(InputError,'坐标轴'):
                solve({**self.task(algorithm),'start_direction':[1,1,0]})

    def test_seeded_rrt_connect_backend_is_repeatable_without_refinement(self):
        # This contract concerns the seeded native backend. Wall-clock-bounded
        # vertex refinement may stop at different accepted intermediates.
        a=solve(self.task('rrt_connect'),spatial_refinement=False)
        b=solve(self.task('rrt_connect'),spatial_refinement=False)
        self.assertEqual(a['candidates'],b['candidates'])
        self.assertEqual(a['execution']['worker_sha256'],b['execution']['worker_sha256'])

    def test_slsqp_reports_initialization_and_convergence_separately(self):
        result=solve({**self.task('slsqp'),'planner_options':{'time_limit_s':5}})
        self.assertTrue(result['candidates'])
        runs=result['execution']['attempts'][0]['runs']
        self.assertTrue(runs)
        self.assertTrue(all('initial_vertices' in x and 'optimizer_success' in x for x in runs))
        self.assertTrue(any(x['improved'] for x in runs))

    def test_result_records_are_strict_json(self):
        for algorithm in ('lazy_theta_star','slsqp','rrt_connect'):
            json.dumps(solve(self.task(algorithm)),allow_nan=False)

if __name__=='__main__':unittest.main(verbosity=2)
