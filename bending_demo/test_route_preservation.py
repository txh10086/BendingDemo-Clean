"""Seed retention, local replacement, current geometry and bounded retries."""
import copy,json,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
import network_planner as network
from fitting_editor import FittingEditor,poses,prepare
from planner import InputError
from test_ranking_preservation import fixture
from evaluation import score

def exhausted():
    return [],dict(checks=0,accepted_steps=0,termination='local_neighbourhood_exhausted',elapsed_ms=0)

def failed():
    return dict(candidates=[],rejections={},execution=dict(actual_algorithm='eit_star',attempts=[]))

class RoutePreservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p,cls.raw=fixture()
        cls.old=next(s for s in cls.raw['solutions'] if s['id']=='N07')
        cls.compact=next(s for s in cls.raw['solutions'] if s['id']=='N08')

    def setup_source(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        editor=FittingEditor(temp.name)
        key=editor.register(self.p,self.old,dict(actor='qa'))
        return editor,key

    def route_context(self):
        t=next(t for t in self.old['tubes'] if t['id']=='P05')
        occupied=[]
        for other in self.old['tubes']:
            if other is not t:occupied+=network.tube_capsules(other,self.p['diameter_mm']/2,other['id'])
        return t,occupied

    def test_editor_passes_latest_verified_geometry_across_drafts(self):
        editor,key=self.setup_source()
        original=copy.deepcopy(editor.source(key))
        state=dict(poses=poses(self.compact),solution=copy.deepcopy(self.compact),action='validated',event='validate',snap=[],note='')
        editor._write(key,dict(expected_revision=0,request_id=uuid.uuid4().hex),state)
        editor.draft(key,dict(expected_revision=1,request_id=uuid.uuid4().hex,poses=state['poses']))
        task=editor.planning_input(key,2)
        self.assertEqual([t['vertices'] for t in task['initial_tubes']],[t['vertices'] for t in self.compact['tubes']])
        self.assertEqual(editor.source(key),original)
        self.assertEqual(task['planner_options'],self.p['planner_options'])
        self.assertEqual(task['network_options']['time_limit_s'],self.p['network_options']['time_limit_s'])

    def test_old_complete_network_survives_failed_fresh_search(self):
        editor,key=self.setup_source();task=editor.planning_input(key,0)
        with patch('tube_optimization.refine_spatial',return_value=exhausted()),patch('network_planner.solve',return_value=failed()):
            result=network.solve_network(task)
        self.assertTrue(result['solutions']);self.assertEqual(result['solution_count'],1)
        best=result['solutions'][0]
        self.assertEqual({tuple(t['connection']):list(map(tuple,t['vertices'])) for t in best['tubes']},
                         {tuple(t['connection']):list(map(tuple,t['vertices'])) for t in self.old['tubes']})
        self.assertTrue(network.verify_solution(copy.deepcopy(best),network.normalize(task)[0]))
        self.assertEqual(len(result['execution']['attempts'][0]['route_comparisons']),2)
        self.assertTrue(all(r['outcome']=='retained' for r in result['execution']['attempts'][0]['route_comparisons']))

    def test_better_purple_replaces_only_purple_after_whole_network_verification(self):
        editor,key=self.setup_source();task=editor.planning_input(key,0)
        purple=next(t for t in self.compact['tubes'] if t['id']=='P05')
        fresh=dict(candidates=[dict(vertices=purple['vertices'][1:-1])],rejections={},
                   execution=dict(actual_algorithm='eit_star',attempts=[]))
        with patch('tube_optimization.refine_spatial',return_value=exhausted()),patch('network_planner.solve',return_value=fresh):
            result=network.solve_network(task)
        best=result['solutions'][0];before=result['initial_solution']
        self.assertLess(best['evaluation']['score'],before['evaluation']['score'])
        changed=[t['id'] for t in best['tubes'] if list(map(tuple,t['vertices']))!=list(map(tuple,next(x for x in self.old['tubes'] if x['id']==t['id'])['vertices']))]
        self.assertEqual(changed,['P05'])
        self.assertEqual(best['route_improvement']['connection'],purple['connection'])
        self.assertTrue(network.verify_solution(copy.deepcopy(best),network.normalize(task)[0]))

    def test_repeated_exact_context_gets_only_one_fresh_search_with_original_limits(self):
        tube,occupied=self.route_context();p={**self.p,'_fresh_search':True};cache={}
        with patch('tube_optimization.refine_spatial',return_value=exhausted()),patch('network_planner.solve',return_value=failed()) as solve:
            first,info=network.route_edge(tube['connection'],p,self.old['fittings'],occupied,cache,17,[tube])
            second,again=network.route_edge(tube['connection'],p,self.old['fittings'],occupied,cache,17,[tube])
        self.assertTrue(first and second);self.assertEqual(solve.call_count,1)
        q=solve.call_args.args[0]['planner_options']
        self.assertLessEqual(q['time_limit_s'],self.p['planner_options']['time_limit_s'])
        self.assertEqual(q['max_iterations'],self.p['planner_options']['max_iterations'])
        self.assertEqual(again['fresh_search']['reason'],'same_context_already_tried')
        self.assertTrue(info['fresh_search']['search_called'])

    def test_no_fresh_search_when_insufficient_time_or_not_selected(self):
        tube,occupied=self.route_context()
        for extra in ({'_fresh_search':False},{'_fresh_search':True,'planner_options':{**self.p['planner_options'],'time_limit_s':.1}}):
            with self.subTest(extra=extra),patch('tube_optimization.refine_spatial',return_value=exhausted()),patch('network_planner.solve',side_effect=AssertionError('No new search')):
                routes,_=network.route_edge(tube['connection'],{**self.p,**extra},self.old['fittings'],occupied,{},17,[tube])
            self.assertTrue(routes)

    def test_changed_fitting_invalidates_only_affected_old_connections(self):
        source=dict(input=self.p,solution=self.old)
        changes=poses(self.old);changes['SUPPLY-F1']['center'][2]+=1
        p,fits=prepare(source,changes,strict=True);em=network.endpoint_map(p,fits)
        kept=network.preserved_edges(self.old['tubes'],self.old['connections'],p,fits,em)
        self.assertIn(['SV-A','ACT-A'],kept);self.assertIn(['SV-B','ACT-B'],kept)
        for edge in kept:self.assertFalse(any(v.startswith('SUPPLY-F1') for v in edge))

    def test_new_collision_is_checked_before_any_old_route_is_retained(self):
        tube,_=self.route_context();point=tube['vertices'][2]
        p={**self.p,'obstacles':self.p['obstacles']+[dict(id='new-wall',min=[v-12 for v in point],max=[v+12 for v in point])]}
        kept=network.preserved_edges(self.old['tubes'],self.old['connections'],p,self.old['fittings'],network.endpoint_map(p,self.old['fittings']))
        self.assertNotIn(tube['connection'],kept)

    def test_reversed_seed_is_rebuilt_with_current_socket_orientation(self):
        tube,occupied=self.route_context();back=copy.deepcopy(tube)
        back['connection']=list(reversed(back['connection']));back['vertices']=list(reversed(back['vertices']))
        with patch('network_planner.solve',side_effect=AssertionError('Must reuse')):
            routes,_=network.route_edge(tube['connection'],{**self.p,'_first_feasible':True},self.old['fittings'],occupied,{},17,[back])
        self.assertEqual(list(map(tuple,routes[0]['vertices'])),list(map(tuple,tube['vertices'])))

    def test_initial_routes_are_geometry_hints_with_strict_structure_validation(self):
        editor,key=self.setup_source();task=editor.planning_input(key,0)
        self.assertEqual(network.normalize(task)[0],task)
        for change in ('duplicate','unknown','vertices','connections'):
            bad=copy.deepcopy(task)
            if change=='duplicate':bad['initial_tubes']=[bad['initial_tubes'][0],bad['initial_tubes'][0]]
            elif change=='unknown':bad['initial_tubes'][0]['connection']=['missing','ACT-A']
            elif change=='vertices':bad['initial_tubes'][0]['vertices']=[[float('nan'),0,0],[1,0,0]]
            else:bad['connections']=[]
            with self.subTest(change=change),self.assertRaises(InputError):network.normalize(bad)

    def test_seed_without_metrics_can_be_used_when_first_solution_stop_is_off(self):
        from test_tube_budget import small_task
        task=small_task();task['algorithm']='templates'
        initial=network.solve_network(task)['solutions'][0]
        task['initial_tubes']=[{k:t[k] for k in ('connection','vertices','execution')} for t in initial['tubes']]
        task['network_options'].update(layout_strategy='baseline',stop_after_first_solution=False,
            mounting_zones=[dict(name='test',min=[-20,-20,-20],max=[120,120,20])])
        result=network.solve_network(task)
        self.assertTrue(result['solutions'])
        self.assertTrue(network.verify_solution(copy.deepcopy(result['solutions'][0]),network.normalize(task)[0]))

    def test_baseline_seed_improvement_does_not_depend_on_first_solution_stop(self):
        editor,key=self.setup_source();task=editor.planning_input(key,0)
        task['network_options'].update(layout_strategy='baseline',stop_after_first_solution=False,
                                       max_layouts=1,time_limit_s=5.)
        with patch('tube_optimization.refine_spatial',return_value=exhausted()),patch('network_planner.solve',return_value=failed()):
            result=network.solve_network(task)
        self.assertTrue(result['solutions'])
        comparisons=result['execution']['attempts'][0]['route_comparisons']
        self.assertEqual(len(comparisons),2)
        self.assertTrue(all(row['outcome']=='retained' for row in comparisons))
        self.assertTrue(result['execution']['attempts'][0]['initial_routes_compared'])

if __name__=='__main__':unittest.main()
