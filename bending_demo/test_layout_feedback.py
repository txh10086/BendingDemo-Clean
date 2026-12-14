"""Geometry and lifecycle regressions for the feedback strategy and AORRTC adapter."""
import copy,io,json,subprocess,threading,time,unittest,zipfile
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from algorithms import WORKER
from collision import capsule,CollisionList,clear_segment
from fittings import digest
from layout_search import LayoutSearch,replace_fitting,signature
from network_planner import normalize,solve_network,group_layouts,route_edge,verify_solution
from network_jobs import export_zip
from planner import InputError,EXAMPLES,solve
from planning_control import scope,process,SearchStopped
from test_network import simple


def placement_fixture():
    p=simple();p.pop('connections');p['locked_fittings']=[]
    p.update(name='接头反馈验证 · 受限安装区',radius_mm=5,min_straight_mm=2,clearance_mm=2,algorithm='templates')
    p['network_options'].update(time_limit_s=40,max_layouts=6,beam_width=1,allow_kinds=['tee'],
        mounting_zones=[{'name':'安装区','group':'A','min':[-40,40,-10],'max':[40,180,10]}])
    return p


class FeedbackTests(unittest.TestCase):
    def test_legacy_mode_and_unknown_strategy(self):
        self.assertEqual(normalize(simple())[0]['network_options']['layout_strategy'],'baseline')
        for v in ('invented',[],None):
            p=simple();p['network_options']['layout_strategy']=v
            with self.subTest(value=v),self.assertRaises(InputError):normalize(p)

    def test_actual_routes_improve_after_fitting_movement(self):
        p=placement_fixture();baseline=solve_network(p)
        p['network_options']['layout_strategy']='feedback';result=solve_network(p)
        self.assertTrue(baseline['solutions']);self.assertTrue(result['solutions'])
        self.assertLess(result['solutions'][0]['evaluation']['score'],baseline['solutions'][0]['evaluation']['score']-1e-4)
        self.assertTrue(any(a['action']=='move' and a['score'] is not None for a in result['execution']['attempts']))
        self.assertLessEqual(len(result['execution']['attempts']),6)
        normalized,_=normalize(p)
        for s in result['solutions']:self.assertTrue(verify_solution(copy.deepcopy(s),normalized))
        data=export_zip(result)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(json.loads(z.read('layout_trace.json')),json.loads(json.dumps(result['execution']['attempts'])))
            self.assertEqual(json.loads(z.read('profile.json')),result['execution']['profile'])
            self.assertEqual(digest(normalize(json.loads(z.read('task.json')))[0]),result['input_sha256'])

    def test_locked_poses_and_explicit_connections_survive_feedback(self):
        p=simple();p['network_options'].update(layout_strategy='feedback',max_layouts=8)
        r=solve_network(p);self.assertTrue(r['solutions']);self.assertEqual(len(r['execution']['attempts']),1)
        f=r['solutions'][0]['fittings'][0]
        self.assertEqual((f['center'],f['orientation'],f['locked']),([0.,0.,0.],0,True))
        self.assertEqual(r['solutions'][0]['connections'],p['connections'])

    def test_neighbours_cannot_leave_zone_or_change_locked_fitting(self):
        p,c=normalize(placement_fixture());combo=(next(group_layouts(p['ports'],p,c,'A')),)
        f=combo[0]['fittings'][0]
        self.assertIsNone(replace_fitting(combo,f['id'],[0,0,0],0,p,c))
        changed=replace_fitting(combo,f['id'],[0,80,0],0,p,c)
        self.assertIsNotNone(changed);self.assertNotEqual(signature(combo),signature(changed))
        frozen=copy.deepcopy(combo);frozen[0]['fittings'][0]['locked']=True
        self.assertIsNone(replace_fitting(frozen,f['id'],[0,80,0],0,p,c))

    def test_failure_is_not_cached_as_infeasible(self):
        p,c=normalize(placement_fixture());layout=next(group_layouts(p['ports'],p,c,'A'));cache={}
        failed={'candidates':[],'rejections':{},'execution':{'actual_algorithm':'templates','attempts':[]}}
        with patch('network_planner.solve',return_value=failed) as run:
            for _ in range(2):route_edge(layout['edges'][0],p,layout['fittings'],[],cache,1)
        self.assertEqual(run.call_count,2);self.assertFalse(cache)

    def test_exhausted_neighbour_queue_skips_already_visited_seed(self):
        p,c=normalize(placement_fixture());p['network_options']['layout_strategy']='feedback'
        first=(next(group_layouts(p['ports'],p,c,'A')),)
        f=first[0]['fittings'][0]
        second=replace_fitting(first,f['id'],[0,80,0],0,p,c)
        self.assertIsNotNone(second);self.assertNotEqual(signature(first),signature(second))
        search=LayoutSearch(p,c,[[first[0]]]);search.seeds=[first,second]
        search.issued=1;search.initial_seeds=1;search.seen.add(signature(first))
        search.pending=[dict(combo=first,signature=signature(first),parent_rank=(0,1),proxy=1)]
        proposal=search.next()
        self.assertEqual(signature(proposal['combo']),signature(second))
        self.assertIsNone(search.next())

    def test_parent_reuse_is_rejected_when_new_obstacle_blocks_tube(self):
        r=solve_network(simple());s=r['solutions'][0];tube=s['tubes'][0];p,_=normalize(simple())
        a,b=tube['vertices'][0],tube['vertices'][-1];mid=[(x+y)/2 for x,y in zip(a,b)]
        p['obstacles'].append({'id':'new-block','min':[v-9 for v in mid],'max':[v+9 for v in mid]})
        failed={'candidates':[],'rejections':{},'execution':{'actual_algorithm':'rrt_connect','attempts':[]}}
        with patch('network_planner.solve',return_value=failed):
            pipes,_=route_edge(tube['connection'],p,s['fittings'],[],{},0,[tube])
        self.assertFalse(pipes)

    def test_cancel_keeps_previously_verified_network(self):
        event=threading.Event();p=simple();p['network_options']['layout_strategy']='feedback'
        def progress(row):
            if row['valid_networks']:event.set()
        r=solve_network(p,event,progress)
        self.assertTrue(r['solutions']);self.assertEqual(r['termination'],'cancelled')
        self.assertTrue(verify_solution(copy.deepcopy(r['solutions'][0]),normalize(p)[0]))

    def test_budget_and_pre_cancel_return_diagnostics(self):
        p=placement_fixture();p['network_options'].update(layout_strategy='feedback',time_limit_s=.1,max_layouts=48)
        event=threading.Event();event.set();r=solve_network(p,event)
        self.assertEqual(r['termination'],'cancelled');self.assertFalse(r['solutions'])
        start=time.monotonic();r=solve_network(p)
        self.assertLess(time.monotonic()-start,2)
        self.assertIn(r['termination'],('budget_exhausted','layout_budgets_exhausted'));self.assertIn('profile',r['execution'])

    def test_profile_is_thread_local_and_exclusive_times_add_up(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(solve_network,[simple(),simple()]))
        for r in results:
            stats=r['execution']['profile']['stages']
            self.assertEqual(stats['network_normalize']['calls'],1)
            self.assertAlmostEqual(sum(s['exclusive_ms'] for s in stats.values()),stats['total']['inclusive_ms'],delta=.05)


class AORRTCRegressionTests(unittest.TestCase):
    def request(self,**kwargs):
        return dict(algorithm='aorrtc',start=[-100,0,0],end=[100,0,0],bounds=[[-150,-100,-100],[150,100,100]],
            boxes=[],capsules=[],seed=17,time_limit_s=.3,max_iterations=3000,range_mm=20)|kwargs
    def run_native(self,req):
        r=process([str(WORKER)],json.dumps(req),4)
        self.assertEqual(r.returncode,0,r.stderr)
        return json.loads(r.stdout)

    def test_initial_direct_connection_has_correct_endpoints(self):
        r=self.run_native(self.request(range_mm=400))
        self.assertTrue(r['exact_solution']);self.assertTrue(r['paths'])
        for path in r['paths']:
            self.assertEqual(path[0],[-100,0,0]);self.assertEqual(path[-1],[100,0,0])
        self.assertIn('aorrtc-numerical-guards',r['source_patches'])

    def test_millimetre_costs_capsule_and_repeatable_seed(self):
        req=self.request(capsules=[capsule([0,-30,0],[0,30,0],20)],time_limit_s=5,max_iterations=2000)
        a=self.run_native(req);b=self.run_native(req)
        self.assertTrue(a['exact_solution']);self.assertEqual(a['paths'],b['paths'])
        env=CollisionList([],req['capsules'])
        for path in a['paths']:
            self.assertTrue(all(clear_segment(x,y,env) for x,y in zip(path,path[1:])))
        self.assertLessEqual(a['collision_elapsed_s'],a['backend_elapsed_s'])

    def test_aorrtc_is_really_used_by_network(self):
        p=placement_fixture();p['algorithm']='aorrtc';p['network_options'].update(max_layouts=1,time_limit_s=10,stop_after_first_solution=True)
        p['planner_options']=dict(seed=17,time_limit_s=.4,attempts=1,max_iterations=5000)
        # Exercise the backend adapter after the shared analytic precheck declines.
        # The short-connector integration is covered by test_initial_endpoints.
        with patch('endpoint_geometry.enabled',return_value=False):r=solve_network(p)
        self.assertTrue(r['solutions'])
        self.assertIn('aorrtc',{t['execution']['actual_algorithm'] for t in r['solutions'][0]['tubes']})
        self.assertFalse(r['machine_ready'])

if __name__=='__main__':unittest.main(verbosity=2)
