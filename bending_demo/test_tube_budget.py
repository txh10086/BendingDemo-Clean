"""Timeout semantics, bounded retries, and the adopted real-layout regression."""
import copy
import json
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import network_planner as network
from graph_search import shortest_path
from planner import GeometryError
from planning_control import SearchStopped


def small_task():
    return dict(name='单管时间预算测试',algorithm='astar',diameter_mm=8,wall_mm=1,
        radius_mm=5,min_straight_mm=2,clearance_mm=2,
        ports=[dict(id='P',group='G',position=[0,0,0],axis=[1,0,0]),
               dict(id='Q',group='G',position=[100,100,0],axis=[0,-1,0])],
        connections=[['P','Q']],locked_fittings=[],
        planner_options=dict(seed=17,time_limit_s=.6,max_iterations=12000,attempts=1),
        network_options=dict(time_limit_s=10,max_layouts=1,beam_width=1,
                             layout_strategy='feedback',stop_after_first_solution=True))


def failure(edge,reason='time_limit'):
    return [],dict(code='NO_VALID_PIPE',connection=edge,time_budget_exhausted=reason=='time_limit',
                   backend_attempts=[dict(termination='budget_exhausted',budget_reason=reason)])


class TubeBudgetTests(unittest.TestCase):
    def test_time_iteration_and_work_exhaustion_are_distinct(self):
        def neighbours(node):
            yield node+1,1,[],None
            yield node+2,3,[],None
        for change,expected in [({'time_limit_s':0},'time_limit'),
                                ({'max_iterations':1},'iteration_limit'),
                                ({'max_search_work':1},'work_limit')]:
            with self.subTest(reason=expected):
                q=dict(time_limit_s=10,max_iterations=100,**{})
                q.update(change)
                path,meta=shortest_path(0,100,neighbours,lambda node:0,q)
                self.assertIsNone(path)
                self.assertEqual(meta['budget_reason'],expected)

    def test_timeout_retries_same_geometry_seed_and_limits_then_verifies(self):
        original=network.route_edge;calls=[]
        def route(edge,p,fittings,occupied,cache,offset,reuse=()):
            calls.append(dict(edge=copy.deepcopy(edge),p=copy.deepcopy(p),fittings=copy.deepcopy(fittings),
                              occupied=copy.deepcopy(occupied),offset=offset,reuse=copy.deepcopy(reuse)))
            if len(calls)==1:return failure(edge)
            return original(edge,p,fittings,occupied,cache,offset,reuse)
        with patch('network_planner.route_edge',side_effect=route):
            result=network.solve_network(small_task())
        self.assertTrue(result['solutions'])
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[0]['p']['planner_options']['time_limit_s'],.6)
        self.assertEqual(calls[1]['p']['planner_options']['time_limit_s'],1)
        expected=copy.deepcopy(calls[0]);expected['p']['planner_options']['time_limit_s']=1
        self.assertEqual(calls[1],expected)
        row=result['execution']['attempts'][0]['tube_retries'][0]
        self.assertEqual(row['outcome'],'complete')
        solution=result['solutions'][0]
        self.assertEqual(solution['tubes'][0]['execution']['budget_retry'],row)
        self.assertTrue(network.verify_solution(copy.deepcopy(solution),network.normalize(result['input'])[0]))

    def test_same_failed_route_context_gets_at_most_one_retry(self):
        calls=[]
        def fail(edge,p,*args):
            calls.append(p['planner_options']['time_limit_s']);return failure(edge)
        with patch('network_planner.route_edge',side_effect=fail):result=network.solve_network(small_task())
        self.assertFalse(result['solutions'])
        self.assertEqual(calls.count(1),1)
        rows=result['execution']['attempts'][0]['tube_retries']
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['outcome'],'failed')

    def test_baseline_scheduled_orders_share_one_retry_per_layout(self):
        task=small_task();calls=[]
        task['network_options'].update(layout_strategy='baseline',
            mounting_zones=[dict(name='安装区',min=[-20,-20,-20],max=[120,120,20])])
        def fail(edge,p,*args):
            calls.append(p['planner_options']['time_limit_s']);return failure(edge)
        with patch('network_planner.route_edge',side_effect=fail):result=network.solve_network(task)
        self.assertFalse(result['solutions']);self.assertEqual(calls,[.6,1,.6])
        attempts=result['execution']['attempts'];self.assertEqual(len(attempts),1)
        self.assertEqual(attempts[0]['completed_orders'],2)
        self.assertEqual(len(attempts[0]['tube_retries']),1)

    def test_slsqp_internal_timeout_reason_reaches_network_retry_gate(self):
        from planner import EXAMPLES,validate
        from tube_optimization import optimize
        clock=[0.]
        def minimize(fun,x0,**kwargs):
            clock[0]=2.;fun(x0)
            self.fail('SLSQP objective must stop at its deadline')
        with patch('planner.template_paths',return_value=iter([
                ('known valid',[[0,0,0],[240,0,0],[240,160,0]])])),\
             patch('tube_optimization.time.perf_counter',side_effect=lambda:clock[0]),\
             patch('scipy.optimize.minimize',side_effect=minimize):
            meta=optimize(validate(EXAMPLES[0]),dict(time_limit_s=.6,max_iterations=12000),lambda *args:None)
        self.assertEqual(meta['termination'],'budget_exhausted')
        self.assertEqual(meta['budget_reason'],'time_limit')
        self.assertEqual(meta['runs'][0]['optimizer_status'],'time_limit')
        failed=dict(candidates=[],rejections={},execution=dict(actual_algorithm='slsqp',attempts=[meta]))
        p,_=network.normalize(small_task())
        with patch('network_planner.solve',return_value=failed):
            tubes,info=network.route_edge(['P','Q'],p,[],[],{},17)
        self.assertFalse(tubes);self.assertTrue(info['time_budget_exhausted'])
        self.assertEqual(info['backend_attempts'][0]['budget_reason'],'time_limit')

    def test_no_time_retry_for_iteration_work_or_geometry_failure(self):
        for reason in ('iteration_limit','work_limit','no_route'):
            with self.subTest(reason=reason),patch('network_planner.route_edge',side_effect=lambda e,*args:failure(e,reason)):
                result=network.solve_network(small_task())
                self.assertFalse(any(a.get('tube_retries') for a in result['execution']['attempts']))

    def test_valid_tube_does_not_retry_even_if_search_reached_its_clock(self):
        original=network.route_edge;calls=[]
        def route(*args):
            calls.append(True);pipes,info=original(*args);info['time_budget_exhausted']=True;return pipes,info
        with patch('network_planner.route_edge',side_effect=route):result=network.solve_network(small_task())
        self.assertTrue(result['solutions']);self.assertEqual(len(calls),1)
        self.assertNotIn('tube_retries',result['execution']['attempts'][0])

    def test_retry_obeys_remaining_layout_and_network_clock(self):
        for budget,expect_retry in ((.2,False),(1,True)):
            task=small_task();task['network_options']['time_limit_s']=budget
            with self.subTest(budget=budget),patch('network_planner.route_edge',side_effect=lambda e,*args:failure(e)):
                result=network.solve_network(task)
            rows=[r for a in result['execution']['attempts'] for r in a.get('tube_retries',[])]
            self.assertEqual(bool(rows),expect_retry)
            for row in rows:
                self.assertGreater(row['retry_time_limit_s'],.6)
                self.assertLess(row['retry_time_limit_s'],budget)

    def test_cancel_before_retry_is_not_reclassified_as_timeout(self):
        event=threading.Event();calls=[]
        def fail(edge,*args):
            calls.append(True);event.set();return failure(edge)
        with patch('network_planner.route_edge',side_effect=fail):result=network.solve_network(small_task(),event)
        self.assertEqual(result['termination'],'cancelled');self.assertEqual(len(calls),1)
        self.assertFalse(any(a.get('tube_retries') for a in result['execution']['attempts']))

    def test_cancel_during_retry_preserves_interrupted_receipt(self):
        calls=[]
        def route(edge,*args):
            calls.append(True)
            if len(calls)>1:raise SearchStopped('cancelled')
            return failure(edge)
        with patch('network_planner.route_edge',side_effect=route):result=network.solve_network(small_task())
        self.assertEqual(result['termination'],'cancelled')
        row=result['execution']['attempts'][0]['tube_retries'][0]
        self.assertEqual(row['outcome'],'interrupted');self.assertIn('elapsed_ms',row)

    def test_full_socket_rejection_is_not_cached_for_a_longer_attempt(self):
        p,_=network.normalize(small_task());cache={}
        failed=dict(candidates=[dict(vertices=[[25,0,0],[100,0,0],[100,75,0]])],rejections={},
                    execution=dict(actual_algorithm='astar',attempts=[dict(termination='budget_exhausted',budget_reason='time_limit')]))
        with patch('network_planner.solve',return_value=failed) as solve,patch('network_planner.fillet',side_effect=GeometryError('COLLISION','fixture')):
            for _ in range(2):
                tubes,info=network.route_edge(['P','Q'],p,[],[],cache,17)
                self.assertFalse(tubes);self.assertTrue(info['time_budget_exhausted'])
        self.assertEqual(solve.call_count,2);self.assertFalse(cache)

    def test_adopted_real_layout_routes_with_original_point_six_budget(self):
        fixture=json.loads((Path(__file__).parent/'experiment_fixtures/tube_timeout_retry.json').read_text('utf-8'))
        task=fixture['input'];self.assertEqual(task['planner_options']['time_limit_s'],.6)
        result=network.solve_network(task)
        self.assertTrue(result['solutions']);self.assertFalse(result['machine_ready'])
        solution=result['solutions'][0]
        self.assertLessEqual(solution['metrics']['length_mm'],fixture['expected']['max_length_mm'])
        self.assertLessEqual(solution['metrics']['bend_count'],fixture['expected']['max_bends'])
        # Envelope repair may now succeed on the first attempt. The contract
        # requires the original limits and a valid result, not a forced retry.
        self.assertEqual(result['input']['planner_options']['time_limit_s'],.6)
        self.assertEqual(result['input']['network_options']['time_limit_s'],task['network_options']['time_limit_s'])
        self.assertTrue(network.verify_solution(copy.deepcopy(solution),network.normalize(result['input'])[0]))


if __name__=='__main__':unittest.main()
