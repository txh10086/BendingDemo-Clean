"""A weak complete parent must not hide an already retained promising child."""
import copy,unittest
from unittest.mock import patch
from layout_search import LayoutSearch
from network_planner import normalize,group_layouts
from test_layout_feedback import placement_fixture

class ChildCandidatePriorityTests(unittest.TestCase):
    def search(self,**overrides):
        raw=placement_fixture();raw.update(dict(algorithm='astar',routing_style='equipment_axes_90deg')|overrides)
        raw['network_options'].update(layout_strategy='feedback',max_layouts=32)
        p,cat=normalize(raw);c=(next(group_layouts(p['ports'],p,cat,'A')),)
        s=LayoutSearch(p,cat,[[c[0]]]);s.seeds=[];s.initial_seeds=0;s.issued=2
        return s,c

    def add(self,s,c,name,parent_score,predicted,action='joint_pose',parent_prediction=.85):
        proposal=dict(combo=copy.deepcopy(c),signature=name,action=action,change=None,reason='test',
                      proxy=0,predicted_cost=predicted,repair_priority=-1)
        obs=dict(tubes=[{'connection':name}],completed=1)
        if parent_score is not None:obs['score']=parent_score
        with patch('layout_search.neighbours',return_value=[proposal]),patch('layout_search.pose_estimate',return_value=parent_prediction):
            s.observe(dict(combo=c,index=1,action='seed'),obs)

    def test_better_child_of_worse_complete_parent_is_tried_first(self):
        s,c=self.search();self.add(s,c,'incumbent_child',.8,.9)
        self.add(s,c,'promising_child',1.1,.5)
        self.assertEqual(len(s.pending),2)
        selected=s.next();self.assertEqual(selected['signature'],'promising_child')
        self.assertEqual(selected['reuse'],[{'connection':'promising_child'}])
        self.assertEqual(s.next()['signature'],'incumbent_child')

    def test_complete_parent_stays_ahead_of_optimistic_partial_child(self):
        s,c=self.search();self.add(s,c,'complete',1.1,.7)
        self.add(s,c,'partial',None,.1)
        self.assertEqual(s.next()['signature'],'complete')

    def test_existing_removal_and_fifo_slots_still_take_precedence(self):
        s,c=self.search();self.add(s,c,'old',1.1,.99)
        self.add(s,c,'promising',1.1,.1)
        self.add(s,c,'remove',1.1,.9,action='remove_port_elbow')
        self.assertEqual(s.next()['signature'],'remove')
        s.feedback_selected=3
        self.assertEqual(s.next()['signature'],'old')
        self.assertEqual(s.next()['signature'],'promising')

    def test_other_route_modes_keep_parent_priority(self):
        for changes in [dict(algorithm='templates'),dict(algorithm='eit_star',routing_style='algorithm_default'),dict(local_spatial_bends=True)]:
            with self.subTest(changes=changes):
                s,c=self.search(**changes);self.add(s,c,'incumbent_child',.8,.9)
                self.add(s,c,'promising_child',1.1,.6)
                self.assertEqual(s.next()['signature'],'incumbent_child')

    def test_already_preferred_resume_is_not_displaced(self):
        s,c=self.search();self.add(s,c,'resume',.7,.95,action='resume')
        self.add(s,c,'promising_child',1.1,.1)
        self.assertEqual(s.next()['signature'],'resume')

    def test_predicted_improving_children_keep_raw_cost_order(self):
        s,c=self.search()
        self.add(s,c,'good',1.0615988482948784,.7936175019023887,parent_prediction=.8509664308481949)
        self.add(s,c,'optimistic_pair',1.228042626242125,.7846387322285392,action='joint_pair',parent_prediction=.9760454992148757)
        self.assertEqual(s.next()['signature'],'optimistic_pair')
        self.assertEqual(s.next()['signature'],'good')

    def test_flat_descendant_uses_its_actual_parent_quality(self):
        s,c=self.search()
        self.add(s,c,'flat',1.0837567390463603,.7846387322285392,action='move',parent_prediction=.7846387322285392)
        self.add(s,c,'improving',1.0615988482948784,.7936175019023887,parent_prediction=.8509664308481949)
        flat=next(v for v in s.pending if v['signature']=='flat')
        self.assertAlmostEqual(flat['predicted_gain'],0.)
        self.assertEqual(s.next()['signature'],'improving')

    def test_flat_move_cannot_underbid_a_predicted_improvement(self):
        s,c=self.search()
        self.add(s,c,'flat',.3,.2,action='move',parent_prediction=.2)
        self.add(s,c,'improving',1.,.8,parent_prediction=.9)
        self.assertEqual(s.next()['signature'],'improving')
        self.assertEqual(s.next()['signature'],'flat')

    def test_nonimproving_candidates_remain_eligible(self):
        s,c=self.search()
        self.add(s,c,'worse',.3,.3,action='joint_pair',parent_prediction=.2)
        self.add(s,c,'flat',1.,.2,action='move',parent_prediction=.2)
        self.assertEqual(s.next()['signature'],'flat')
        self.assertEqual(s.next()['signature'],'worse')

    def test_parent_estimate_computed_once_and_only_in_supported_scope(self):
        for overrides,score,predictions,expected in [({},1.,True,1),({},None,True,0),({},1.,False,0),
                ({'algorithm':'templates'},1.,True,0),({'local_spatial_bends':True},1.,True,0)]:
            with self.subTest(overrides=overrides,score=score,predictions=predictions):
                s,c=self.search(**overrides)
                options=[dict(combo=copy.deepcopy(c),signature=str(i),action='move',proxy=0,
                              repair_priority=0,**({'predicted_cost':.8+i/10} if predictions else {})) for i in range(2)]
                obs=dict(tubes=[{'connection':['a','b']}],completed=1,score=score)
                with patch('layout_search.neighbours',return_value=options),patch('layout_search.pose_estimate',return_value=.9) as estimate:
                    s.observe(dict(combo=c,index=1,action='seed'),obs)
                self.assertEqual(estimate.call_count,expected)
                self.assertEqual(all('predicted_gain' in v for v in s.pending),bool(expected))

    def test_selection_trace_retains_raw_cost_and_predicted_gain(self):
        s,c=self.search();events=[];s.trace=events.append
        self.add(s,c,'child',1.2,.7,parent_prediction=.9)
        s.next();row=next(v for v in events if v['event']=='selection_comparison')
        self.assertEqual(row['selection_reason'],'child_predicted_improvement')
        self.assertAlmostEqual(row['predicted_gain'],.2)
        self.assertEqual(row['predicted_cost'],.7)
        self.assertEqual(row['parent_predicted_cost'],.9)
        self.assertAlmostEqual(row['available'][0]['predicted_gain'],.2)

    def timeout_selected(self,s,c,**changes):
        self.add(s,c,'selected',1.,.7,parent_prediction=.9)
        item=s.next()
        observation=dict(tubes=[{'connection':['A','B']}],completed=1,score=None,
                         failed_edges=[['B','C']],tube_budget_exhausted=True)
        observation.update(changes)
        with patch('layout_search.neighbours',return_value=[]):s.observe(item,observation)
        return item,observation

    def test_promising_pipe_timeout_keeps_one_existing_continuation_per_progress_level(self):
        s,c=self.search();item,observation=self.timeout_selected(s,c)
        with patch('layout_search.neighbours',return_value=[]):s.observe(item,observation)
        resumes=[v for v in s.pending if v['action']=='resume']
        self.assertEqual(len(resumes),1)
        self.assertEqual(resumes[0]['combo'],item['combo'])
        self.assertEqual(resumes[0]['reuse'],observation['tubes'])
        self.assertAlmostEqual(resumes[0]['continuation_prediction']['predicted_gain'],.2)
        self.assertNotIn('predicted_cost',resumes[0]) # Existing capacity ordering stays intact.
        self.assertEqual(s.limit,32)

    def test_promising_continuation_uses_an_ordinary_slot_after_fifo_and_removal(self):
        s,c=self.search();self.add(s,c,'older',1.,.9,parent_prediction=.9)
        item,observation=self.timeout_selected(s,c)
        self.add(s,c,'another_child',1.,.1,parent_prediction=.9)
        self.add(s,c,'remove',1.,.9,action='remove_port_elbow')
        s.feedback_selected=3
        self.assertEqual(s.next()['signature'],'older')
        self.assertEqual(s.next()['signature'],'remove')
        events=[];s.trace=events.append
        self.assertEqual(s.next()['action'],'resume')
        self.assertEqual(next(e for e in events if e['event']=='selection_comparison')['selection_reason'],
                         'promising_timeout_resume')

    def test_pipe_timeout_continuation_does_not_expand_other_modes_or_nonprogress(self):
        cases=[({'algorithm':'templates'},{}),({'local_spatial_bends':True},{}),
               ({},{'tube_budget_exhausted':False}),({},{'tubes':[],'completed':0}),
               ({},{'score':1.})]
        for mode,changes in cases:
            with self.subTest(mode=mode,changes=changes):
                s,c=self.search(**mode);self.timeout_selected(s,c,**changes)
                self.assertFalse(any(v['action']=='resume' for v in s.pending))

    def test_flat_child_does_not_gain_pipe_timeout_continuation(self):
        s,c=self.search();self.add(s,c,'flat',1.,.7,parent_prediction=.7);item=s.next()
        with patch('layout_search.neighbours',return_value=[]):
            s.observe(item,dict(tubes=[{'connection':['A','B']}],completed=1,score=None,
                               failed_edges=[['B','C']],tube_budget_exhausted=True))
        self.assertFalse(any(v['action']=='resume' for v in s.pending))

    def test_promising_continuation_survives_the_existing_global_capacity(self):
        s,c=self.search();s.issued=18
        for parent in range(16):
            for child in range(4):
                s.enqueue(dict(combo=c,signature=f'old-{parent}-{child}',action='joint_pose',
                    parent=parent+1,parent_rank=(0,1.),proxy=0,predicted_cost=.1,repair_priority=-1))
        item=dict(combo=c,signature='selected',index=17,action='joint_pose',parent=8,
                  predicted_cost=.7,parent_predicted_cost=.9,predicted_gain=.2)
        proposals=[dict(combo=c,signature=f'new-{i}',action='align',proxy=0,
                        repair_priority=-1,alignment_gain=1) for i in range(4)]
        with patch('layout_search.neighbours',return_value=proposals):
            s.observe(item,dict(tubes=[{'connection':['A','B']}],completed=1,score=None,
                               failed_edges=[['B','C']],tube_budget_exhausted=True))
        self.assertEqual(len(s.pending),64)
        self.assertEqual(sum(v['action']=='resume' for v in s.pending),1)
        s.feedback_selected=3
        self.assertEqual(s.next()['signature'],'old-0-0')
        self.assertEqual(s.next()['action'],'resume')

if __name__=='__main__':unittest.main()
