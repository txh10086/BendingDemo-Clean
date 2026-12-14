"""Selection order uses generated proposals without changing geometry or admission."""
import copy,unittest
from unittest.mock import patch
from layout_search import LayoutSearch,signature
from network_planner import normalize,group_layouts
from test_layout_feedback import placement_fixture

class CandidateSelectionTests(unittest.TestCase):
    def search(self,**overrides):
        raw=placement_fixture();raw.update(dict(algorithm='astar',routing_style='equipment_axes_90deg')|overrides)
        raw['network_options'].update(layout_strategy='feedback',max_layouts=32)
        p,c=normalize(raw);combo=(next(group_layouts(p['ports'],p,c,'A')),)
        s=LayoutSearch(p,c,[[combo[0]]]);s.seeds=[];s.initial_seeds=0;s.issued=2
        return s,combo

    def proposal(self,combo,name,action='move',proxy=0):
        return dict(combo=copy.deepcopy(combo),signature=name,action=action,change=None,reason='test',proxy=proxy)

    def add(self,s,combo,proposals,score=1):
        obs=dict(tubes=[{'connection':'kept'}],completed=1)
        if score is not None:obs['score']=score
        with patch('layout_search.neighbours',return_value=copy.deepcopy(proposals)):
            s.observe(dict(combo=combo,index=1,action='seed'),obs)

    def test_complete_removal_is_tried_before_better_proxy(self):
        s,c=self.search();self.add(s,c,[self.proposal(c,'cheap'),self.proposal(c,'direct','remove_port_elbow',100)])
        selected=s.next();self.assertEqual(selected['signature'],'direct')
        self.assertEqual(selected['reuse'],[{'connection':'kept'}])
        self.assertEqual(selected['combo'],c)

    def test_zero_score_complete_parent_still_qualifies(self):
        s,c=self.search();self.add(s,c,[self.proposal(c,'cheap'),self.proposal(c,'direct','remove_port_elbow',100)],score=0)
        self.assertEqual(s.next()['signature'],'direct')

    def test_first_enqueue_order_survives_duplicate_with_new_parent_score(self):
        s,c=self.search();self.add(s,c,[self.proposal(c,'old','remove_port_elbow',100)])
        self.add(s,c,[self.proposal(c,'new','remove_port_elbow',0)],score=.5)
        self.add(s,c,[self.proposal(c,'old','remove_port_elbow',100)],score=.2)
        self.assertEqual(s.next()['signature'],'old')
        self.assertEqual(s.next()['signature'],'new')

    def test_fourth_feedback_tries_oldest_retained_proposal(self):
        s,c=self.search();self.add(s,c,[self.proposal(c,'waiting',proxy=1000)]+[
            self.proposal(c,'direct'+str(i),'remove_port_elbow',i) for i in range(5)])
        self.assertEqual([s.next()['signature'] for _ in range(4)],['direct0','direct1','direct2','waiting'])
        self.assertEqual(s.next()['signature'],'direct3')

    def test_partial_parent_removal_gets_no_special_priority(self):
        s,c=self.search();self.add(s,c,[self.proposal(c,'cheap'),self.proposal(c,'partial','remove_port_elbow',100)],score=None)
        self.assertEqual(s.next()['signature'],'cheap')

    def test_modes_outside_validated_scope_keep_original_order(self):
        for changes in [dict(algorithm='templates'),dict(algorithm='eit_star',routing_style='algorithm_default'),dict(local_spatial_bends=True)]:
            with self.subTest(changes=changes):
                s,c=self.search(**changes);self.add(s,c,[self.proposal(c,'cheap'+str(i),proxy=i) for i in range(5)]+[
                    self.proposal(c,'direct','remove_port_elbow',100)])
                self.assertEqual([s.next()['signature'] for _ in range(5)],['cheap'+str(i) for i in range(5)])

    def test_mandatory_seed_coverage_precedes_feedback_and_does_not_consume_slot(self):
        s,c=self.search();s.seeds=[c];s.initial_seeds=1
        self.add(s,c,[self.proposal(c,'waiting',proxy=1000)]+[self.proposal(c,'d'+str(i),'remove_port_elbow',i) for i in range(4)])
        self.assertEqual(s.next()['action'],'seed')
        self.assertEqual([s.next()['signature'] for _ in range(4)],['d0','d1','d2','waiting'])

    def test_seen_and_retention_dropped_candidates_are_never_resurrected(self):
        s,c=self.search();self.add(s,c,[self.proposal(c,'dropped','remove_port_elbow',99999)]+[
            self.proposal(c,'ordinary'+str(i),proxy=i) for i in range(24)])
        self.assertEqual(len(s.pending),24);self.assertNotIn('dropped',[x['signature'] for x in s.pending])
        self.add(s,c,[self.proposal(c,'seen','remove_port_elbow',-1)])
        s.seen.add('seen');self.assertNotEqual(s.next()['signature'],'seen')
        self.assertNotIn('dropped',[x['signature'] for x in s.pending])

    def test_layout_limit_and_empty_queue_do_not_issue_extra_work(self):
        s,c=self.search();self.add(s,c,[self.proposal(c,'direct','remove_port_elbow',100)])
        s.issued=s.limit;self.assertIsNone(s.next())
        s.issued=2;s.pending=[];self.assertIsNone(s.next())

if __name__=='__main__':unittest.main()
