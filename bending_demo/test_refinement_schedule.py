"""First-complete scheduling and safe reuse of exhausted local search contexts."""
import copy
import unittest
from unittest.mock import patch

import network_planner as network
from evaluation import config
from planner import fillet,solve,GeometryError
from test_spatial_refinement import screenshot


class RefinementScheduleTests(unittest.TestCase):
    def test_fine_improvement_reopens_coarse_neighbourhood(self):
        # A small feasible move exposes a larger improving move. Declaring the
        # new shape exhausted without that move would suppress useful reuse.
        from tube_optimization import refine_spatial
        vertices=[[0,0,0],[10,0,0],[20,10,0],[30,0,0],[40,0,0]]
        def candidate(y):
            path=copy.deepcopy(vertices);path[2][1]=y
            return dict(vertices=path,developed_length_mm=100+y,bend_count=3,rows=[{'C_deg':90}],cost={10:3,6:2,-2:1}[y])
        def feasible(path,p):
            if len(path)!=5 or any(list(path[i])!=vertices[i] for i in (0,1,3,4)):
                raise GeometryError('TEST_INFEASIBLE','Outside fixture')
            x,y,z=path[2]
            if x!=20 or z!=0 or y not in (10,6,-2):
                raise GeometryError('TEST_INFEASIBLE','Outside fixture')
            return candidate(y)
        p=dict(radius_mm=8,start_direction=[1,0,0],end_direction=[1,0,0],_prepared_collision=True)
        with patch('planner.fillet',side_effect=feasible),patch('tube_optimization.refinement_key',side_effect=lambda c,p:c['cost']):
            improved,meta=refine_spatial(candidate(10),p,budget_s=2,max_checks=2000)
        self.assertEqual(improved[-1]['vertices'][2],[20,-2,0])
        self.assertEqual(meta['accepted_steps'],2)
        self.assertEqual(meta['termination'],'local_neighbourhood_exhausted')

    def setup_route(self):
        _,p,solution,tube,_=screenshot()
        occupied=[]
        for other in solution['tubes']:
            if other is not tube:occupied+=network.tube_capsules(other,p['diameter_mm']/2,other['id'])
        return p,solution,tube,occupied

    def meta(self,termination):
        return dict(checks=1,accepted_steps=0,termination=termination,elapsed_ms=1)

    def test_first_complete_and_unselected_routes_skip_refinement_but_verify(self):
        p,s,tube,occupied=self.setup_route()
        for extra in ({'_first_feasible':True},{'_spatial_refinement':False}):
            with self.subTest(extra=extra),patch('tube_optimization.refine_spatial',side_effect=AssertionError('Must defer')),patch('network_planner.solve',side_effect=AssertionError('Reuse must stay available')):
                routes,info=network.route_edge(tube['connection'],{**p,**extra},s['fittings'],occupied,{},17,[tube])
            self.assertEqual(info['code'],'OK')
            self.assertEqual(len(routes),1)
            self.assertTrue(routes[0]['execution']['reused_verified'])
            self.assertFalse(routes[0]['execution']['spatial_refinement_schedule']['enabled'])

    def test_targets_use_current_cost_and_cap_at_two(self):
        edges=[['a','b'],['c','d'],['e','f']]
        endpoints={key:dict(seat=[i*10,0,0]) for i,key in enumerate('abcdef')}
        base=dict(length_mm=10,bend_count=0,fitting_count=0,connection_count=2,
                  total_c_deg=0,max_c_deg=0,large_c_burden=0,large_b_burden=0)
        item={'reuse':[dict(connection=edge,metrics={**base,'bend_count':bends}) for edge,bends in zip(edges,[1,4,2])]}
        p=dict(evaluation=config(dict(profile='bends')));ref=dict(length_mm=100,count_scale=3)
        selected=network.refinement_targets(item,edges,endpoints,p,ref)
        self.assertEqual(selected,{('c','d'),('e','f')})
        self.assertFalse(network.refinement_targets(item,edges,endpoints,{**p,'_first_feasible':True},ref))

    def test_unmeasured_targets_use_endpoint_distance(self):
        edges=[['a','b'],['a','c'],['a','d']]
        endpoints={key:dict(seat=[i*10,0,0]) for i,key in enumerate('abcd')}
        selected=network.refinement_targets({},edges,endpoints,dict(evaluation=config()),dict(length_mm=100,count_scale=3))
        self.assertEqual(selected,{('a','c'),('a','d')})

    def test_only_exhausted_identical_context_skips_a_repeat(self):
        p,s,tube,occupied=self.setup_route();cache={}
        with patch('tube_optimization.refine_spatial',return_value=([],self.meta('local_neighbourhood_exhausted'))) as refine:
            network.route_edge(tube['connection'],p,s['fittings'],occupied,cache,17,[tube])
            routes,_=network.route_edge(tube['connection'],p,s['fittings'],occupied,cache,17,[tube])
            self.assertEqual(refine.call_count,1)
            self.assertEqual(routes[0]['execution']['spatial_refinement']['termination'],'unchanged_exhausted_context')
            changed={**p,'evaluation':config(dict(profile='angles'))}
            network.route_edge(tube['connection'],changed,s['fittings'],occupied,cache,17,[tube])
            self.assertEqual(refine.call_count,2)
            changed={**p,'obstacles':p['obstacles']+[dict(id='remote',min=[900,900,900],max=[910,910,910])]}
            network.route_edge(tube['connection'],changed,s['fittings'],occupied,cache,17,[tube])
            self.assertEqual(refine.call_count,3)

    def test_time_work_and_sweep_limits_are_not_stagnation(self):
        p,s,tube,occupied=self.setup_route()
        for reason in ('time_limit','work_limit','sweep_limit'):
            cache={}
            with self.subTest(reason=reason),patch('tube_optimization.refine_spatial',return_value=([],self.meta(reason))) as refine:
                for _ in range(2):network.route_edge(tube['connection'],p,s['fittings'],occupied,cache,17,[tube])
                self.assertEqual(refine.call_count,2)
                self.assertFalse(cache)

    def test_exhausted_route_still_rejects_new_physical_collision(self):
        p,s,tube,occupied=self.setup_route();cache={}
        with patch('tube_optimization.refine_spatial',return_value=([],self.meta('local_neighbourhood_exhausted'))):
            network.route_edge(tube['connection'],p,s['fittings'],occupied,cache,17,[tube])
        point=tube['vertices'][2]
        blocked={**p,'obstacles':p['obstacles']+[dict(id='new-wall',min=[v-12 for v in point],max=[v+12 for v in point])]}
        failed=dict(candidates=[],rejections={},execution=dict(actual_algorithm=p['algorithm'],attempts=[]))
        with patch('network_planner.solve',return_value=failed),patch('tube_optimization.refine_spatial',side_effect=AssertionError('Collision must reject before refinement')):
            routes,info=network.route_edge(tube['connection'],blocked,s['fittings'],occupied,cache,17,[tube])
        self.assertFalse(routes);self.assertEqual(info['code'],'NO_VALID_PIPE')

    def test_single_entry_can_defer_without_losing_backend_candidate(self):
        task=dict(start=[0,0,0],end=[200,100,0],start_direction=[1,0,0],end_direction=[1,0,0],
            diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2,
            obstacles=[],capsules=[],end_straight_mm=[25,25],algorithm='eit_star',
            planner_options=dict(seed=17,time_limit_s=.6,max_iterations=12000,attempts=1))
        path=[[0,0,0],[40,0,0],[100,-60,50],[160,100,0],[200,100,0]]
        def backend(algorithm,p,q,examine,execution=None):
            examine('known backend path',path)
            if execution is not None:execution.update(actual_algorithm=algorithm,attempts=[])
        original=copy.deepcopy(task)
        with patch('algorithms.run',side_effect=backend),patch('tube_optimization.refine_spatial',side_effect=AssertionError('Disabled')):
            result=solve(task,spatial_refinement=False)
        self.assertTrue(result['candidates']);self.assertEqual(task,original)
        self.assertFalse(result['execution']['spatial_refinement_enabled'])
        self.assertEqual(result['candidate_count'],1)


if __name__=='__main__':unittest.main()
