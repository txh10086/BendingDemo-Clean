"""Diagnostic coverage must account for filtering without changing generation."""
import unittest
from unittest.mock import patch
from layout_search import LayoutSearch,neighbours
from network_planner import normalize,group_layouts,solve_network
import test_complex_fittings
import test_tube_budget
from test_layout_feedback import placement_fixture
from test_network import simple

class TraceCoverageTests(unittest.TestCase):
    def test_paired_generation_accounts_for_internal_limits(self):
        p,c,combo=test_complex_fittings.ComplexFittingTests().chain();events=[]
        plain=neighbours(combo,dict(tubes=[]),p,c)
        logged=neighbours(combo,dict(tubes=[]),p,c,trace=events.append)
        self.assertEqual([x['signature'] for x in plain],[x['signature'] for x in logged])
        self.assertTrue(any(e['event']=='pose_trial' and e.get('generator')=='paired' for e in events))
        trials=[e for e in events if e['event']=='pair_trial']
        self.assertTrue(trials)
        self.assertTrue(any(e['reason']=='pair_trial_limit' for e in trials))
        attempts=[e for e in events if e['event']=='pair_candidate']
        self.assertEqual(len(attempts),sum(e['admitted'] for e in trials))
        ranked=[e for e in events if e['event']=='pair_rank']
        self.assertEqual(len(ranked),sum(e['outcome']=='generated' for e in attempts))
        self.assertEqual({e['signature'] for e in ranked if e['admitted']},
                         {x['signature'] for x in logged if x['action']=='joint_pair'})

    def test_baseline_summary_counts_scheduled_calls_and_unique_seeds(self):
        raw=placement_fixture();raw['network_options']['layout_strategy']='baseline'
        p,c=normalize(raw);combo=next(group_layouts(p['ports'],p,c,'A'));events=[]
        search=LayoutSearch(p,c,[[combo]],trace=events.append)
        selected=[]
        while (item:=search.next()) is not None:selected.append((item['index'],item['scheduled_order']))
        search.close_trace('finished');summary=events[-1]
        self.assertEqual(summary['issued'],len(selected))
        self.assertEqual(summary['remaining_seed_count'],0)
        self.assertEqual(summary['remaining_schedule_count'],0)
        plain=LayoutSearch(p,c,[[combo]]);other=[]
        while (item:=plain.next()) is not None:other.append((item['index'],item['scheduled_order']))
        self.assertEqual(selected,other)
        self.assertEqual(search.issued,plain.issued)

    def test_feedback_trace_exposes_selected_and_competing_priorities(self):
        raw=placement_fixture();raw.update(algorithm='astar',routing_style='equipment_axes_90deg')
        raw['network_options'].update(layout_strategy='feedback',max_layouts=32)
        p,c=normalize(raw);combo=(next(group_layouts(p['ports'],p,c,'A')),);events=[]
        search=LayoutSearch(p,c,[[combo[0]]],trace=events.append);search.seeds=[];search.initial_seeds=0;search.issued=2
        for key,cost in [('less_promising',.9),('promising',.7)]:
            proposal=dict(combo=combo,signature=key,action='joint_pose',change=None,reason='test',proxy=0,predicted_cost=cost)
            with patch('layout_search.neighbours',return_value=[proposal]):
                search.observe(dict(combo=combo,index=1,action='seed'),dict(tubes=[{'connection':['A','B']}],completed=1,score=1))
        picked=search.next();comparison=[e for e in events if e['event']=='selection_comparison'][-1]
        self.assertEqual(comparison['signature'],picked['signature'])
        self.assertEqual({e['signature'] for e in comparison['available']},{'less_promising','promising'})
        self.assertTrue(all('predicted_cost' in e and 'parent_rank' in e for e in comparison['available']))
        self.assertEqual(comparison['predicted_cost'],.7)

    def test_actual_solve_records_reuse_context_and_remaining_time(self):
        raw=placement_fixture();raw['network_options'].update(max_layouts=2,time_limit_s=3)
        events=[];solve_network(raw,layout_trace=events.append)
        start=next(e for e in events if e['event']=='layout_start')
        self.assertIn('reuse_context',start)
        self.assertGreaterEqual(start['remaining_s'],0)
        end=next(e for e in events if e['event']=='layout_end')
        self.assertIn('tube_context',end)

    def test_initial_route_hint_trace_accepts_unknown_bend_count(self):
        raw=simple();previous=solve_network(raw)
        raw['initial_tubes']=previous['solutions'][0]['tubes']
        p,_=normalize(raw)
        self.assertNotIn('bend_count',p['initial_tubes'][0])
        events=[];result=solve_network(raw,layout_trace=events.append)
        self.assertTrue(result['solutions'])
        start=next(e for e in events if e['event']=='layout_start')
        self.assertEqual(len(start['reuse_context']),len(raw['initial_tubes']))
        self.assertTrue(all(t['bend_count'] is None and t['geometry'] for t in start['reuse_context']))

    def test_partial_records_only_unfinished_connection_timeouts(self):
        for timeout,unfinished in [(True,True),(False,True),(True,False)]:
            with self.subTest(timeout=timeout,unfinished=unfinished):
                raw=test_tube_budget.small_task();captured=[]
                def partial(item,p,ref,cache,record,observation,*args):
                    edge=['P','Q']
                    record.update(outcome='partial',failed_connections=[dict(connection=edge,time_budget_exhausted=timeout)])
                    observation.update(fittings=[],connections=[edge] if unfinished else [])
                with patch('network_planner._route_layout',side_effect=partial),\
                     patch.object(LayoutSearch,'observe',side_effect=lambda item,obs:captured.append(obs.copy())):
                    result=solve_network(raw)
                self.assertEqual(captured[0]['tube_budget_exhausted'],timeout and unfinished)
                self.assertFalse(captured[0]['layout_budget_exhausted'])
                self.assertEqual(result['execution']['attempts'][0]['tube_budget_exhausted'],timeout and unfinished)

if __name__=='__main__':unittest.main()
