"""Diagnostics account for candidate loss without changing candidate selection."""
import copy, unittest
from unittest.mock import patch
from layout_search import LayoutSearch
from network_planner import normalize, group_layouts, solve_network
from test_layout_feedback import placement_fixture

class LayoutTraceTests(unittest.TestCase):
    def setup_search(self, sink=None):
        raw=placement_fixture();raw.update(algorithm='astar',routing_style='equipment_axes_90deg')
        raw['network_options'].update(layout_strategy='feedback',max_layouts=32)
        p,c=normalize(raw);layout=next(group_layouts(p['ports'],p,c,'A'))
        s=LayoutSearch(p,c,[[layout]],trace=sink)
        s.seeds=[];s.initial_seeds=0;s.issued=2
        return s,(layout,)

    def candidate(self,c,key,proxy=0):
        return dict(combo=c,signature=key,action='move',proxy=proxy,change=None,reason='test')

    def feed(self,s,c,items):
        obs=dict(tubes=[{'connection':'kept'}],completed=1,score=1)
        with patch('layout_search.neighbours',return_value=copy.deepcopy(items)):
            s.observe(dict(combo=c,index=1,action='seed'),obs)

    def test_retention_reports_dropped_and_selected_candidates(self):
        events=[];s,c=self.setup_search(events.append)
        self.feed(s,c,[self.candidate(c,'c'+str(i),i) for i in range(25)])
        selected=s.next();s.close_trace('budget_exhausted')
        dropped=[x for x in events if x['event']=='queue_drop']
        self.assertTrue(any(x['signature']=='c24' and x['reason']=='bucket_capacity' for x in dropped))
        self.assertEqual(selected['signature'],'c0')
        self.assertTrue(any(x['event']=='layout_selected' and x['signature']=='c0' for x in events))
        self.assertEqual(sum(x['event']=='queue_remaining' for x in events),23)
        self.assertTrue(any(x['event']=='seed_generated' for x in events))

    def test_duplicate_parent_and_seen_loss_are_explicit(self):
        events=[];s,c=self.setup_search(events.append)
        self.feed(s,c,[self.candidate(c,'same',2),self.candidate(c,'same',1)])
        self.assertTrue(any(x['event']=='queue_drop' and x['reason']=='duplicate_parent' for x in events))
        s.next();self.feed(s,c,[self.candidate(c,'same')])
        self.assertTrue(any(x['event']=='queue_drop' and x['reason']=='already_tried' for x in events))

    def test_enabled_logging_keeps_the_same_queue_and_order(self):
        outcomes=[]
        for sink in (None,lambda row:None):
            s,c=self.setup_search(sink)
            self.feed(s,c,[self.candidate(c,'c'+str(i),i) for i in range(25)])
            outcomes.append([s.next()['signature'] for _ in range(10)])
        self.assertEqual(outcomes[0],outcomes[1])

    def test_callback_is_task_local_and_errors_are_not_hidden(self):
        events=[];s,c=self.setup_search(events.append);n=len(events)
        other,_=self.setup_search(None);other.close_trace('finished')
        self.assertEqual(len(events),n)
        def broken(row):raise RuntimeError('trace storage failed')
        with self.assertRaisesRegex(RuntimeError,'trace storage failed'):self.setup_search(broken)

    def test_final_pending_snapshot_excludes_already_tried_items(self):
        events=[];s,c=self.setup_search(events.append)
        self.feed(s,c,[self.candidate(c,'stale'),self.candidate(c,'waiting',1)])
        s.seen.add('stale');s.close_trace('budget_exhausted')
        self.assertEqual([x['signature'] for x in events if x['event']=='queue_remaining'],['waiting'])
        self.assertEqual(events[-1]['pending_count'],1)

    def test_real_solve_emits_start_end_and_final_queue(self):
        raw=placement_fixture();raw['network_options'].update(max_layouts=2,time_limit_s=3)
        events=[];result=solve_network(raw,layout_trace=events.append)
        self.assertTrue(any(x['event']=='layout_start' for x in events))
        self.assertTrue(any(x['event']=='layout_end' for x in events))
        self.assertEqual(events[-1]['event'],'search_end')
        self.assertFalse(result['machine_ready'])

if __name__=='__main__':unittest.main()
