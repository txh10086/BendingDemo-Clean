"""Production boundaries for the six verified acceleration components."""
import copy, math, random, threading, time, unittest
from unittest.mock import patch
import axis_connector, axis_geometry, collision, graph_collision
from layout_search import proposal_key
from network_planner import normalize, route_edge, verify_solution, solve_network
from planner import AXES, expanded, segment_hits_box, segment_distance, validate
from planning_control import scope, search_work_scope, SearchStopped, SearchWorkExhausted
from tube_astar import AdaptiveTubeGraph
from tube_bound import fast_bound, manufacturing_bound


def raw(end=(260,180,0),ed=0):
    return dict(ports=[dict(id='A',position=[0,0,0],axis=[1,0,0],min_straight_mm=25),
                      dict(id='B',position=list(end),axis=[-v for v in AXES[ed]],min_straight_mm=25)],
        connections=[['A','B']],diameter_mm=8,wall_mm=1,radius_mm=15,min_straight_mm=15,
        clearance_mm=2,obstacles=[],algorithm='astar',routing_style='equipment_axes_90deg',
        evaluation=dict(profile='length_bends'),
        planner_options=dict(seed=7,time_limit_s=1.5,max_iterations=24000,attempts=1),
        network_options=dict(time_limit_s=5,max_layouts=1,beam_width=2,stop_after_first_solution=True))


def reference_clearance(candidate,p):
    # Original scalar query order and independently calculated broad phase.
    best=float('inf');radius=p['diameter_mm']/2+.01
    for a,b in zip(candidate['points'],candidate['points'][1:]):
        lo,hi=collision.bounds(a,b)
        for ob in p['obstacles']:
            if p.get('_contacts'):
                ex={**expanded(ob,radius+p['clearance_mm']),'id':ob['id']}
                if segment_hits_box(a,b,ex) and collision.contact_allows(a,b,ex,p['_contacts']):continue
            if collision.bbox_distance(lo,hi,ob['min'],ob['max'])>=best:continue
            best=min(best,collision.segment_box_distance(a,b,ob))
        for cap in p.get('capsules',[]):
            if collision.bbox_distance(lo,hi,cap['min'],cap['max'])>=best:continue
            best=min(best,segment_distance(a,b,cap['a'],cap['b'])-cap['radius'])
    return None if not math.isfinite(best) else best-radius


class ReleaseAccelerationTests(unittest.TestCase):
    def test_layout_priority_stays_in_confirmed_algorithm_scope(self):
        low=dict(parent_rank=(0,1),predicted_cost=1,proxy=1,signature='a',alignment_gain=0,action='joint_pose')
        aligned=dict(parent_rank=(0,1),predicted_cost=9,proxy=2,signature='b',alignment_gain=2,action='align')
        cases=[('astar','equipment_axes_90deg',False,low),('templates','equipment_axes_90deg',False,aligned),
            ('eit_star','algorithm_default',False,aligned),('astar','equipment_axes_90deg',True,aligned),
            ('astar','algorithm_default',False,aligned)]
        for algorithm,style,local,expected in cases:
            p=dict(algorithm=algorithm,routing_style=style,local_spatial_bends=local)
            with self.subTest(algorithm=algorithm,style=style,local=local):
                self.assertIs(min([low,aligned],key=lambda x:proposal_key(x,p)),expected)

    def test_repairs_and_partials_keep_original_priority(self):
        p=dict(algorithm='astar',routing_style='equipment_axes_90deg')
        for action,rank in [('reroute',(0,1)),('resume',(0,1)),('align',(1,-2))]:
            row=dict(parent_rank=rank,predicted_cost=999,proxy=1,signature='x',action=action,
                     repair_priority=-2,alignment_gain=3)
            self.assertEqual(proposal_key(row,p),(rank,-2,-3,1,'x'))

    def test_bound_arithmetic_matches_reference_for_real_graph_states(self):
        rng=random.Random(19431)
        for evaluation in ({'profile':'length_bends'},{'profile':'shortest'},{'profile':'angles'},{'profile':'bends'}):
            p=validate(dict(start=[0,0,0],end=[240,160,90],start_direction=[1,0,0],end_direction=[0,0,1],
                diameter_mm=8,wall_mm=1,radius_mm=15,min_straight_mm=15,clearance_mm=2,obstacles=[],
                algorithm='astar',evaluation=evaluation))
            p['evaluation']=evaluation  # Geometry validate() intentionally omits scoring settings.
            graph=AdaptiveTubeGraph(p)
            states=[graph.source,graph.target]+[(tuple(rng.randrange(len(x)) for x in graph.coords),
                rng.randrange(6),rng.choice([0.,15.,30.,45.,70.]),rng.randrange(6),rng.choice([True,False])) for _ in range(500)]
            for state in states:
                expected=manufacturing_bound(graph,state)
                self.assertEqual(fast_bound(graph,state),expected,(evaluation,state))

    def test_native_predicates_match_python_including_tangency(self):
        rng=random.Random(19432)
        env=collision.CollisionList([dict(id='box',min=[-5,-6,-7],max=[5,6,7])],
            [collision.capsule([-15,20,0],[25,20,0],3,'tube'),collision.capsule([30,0,0],[30,0,0],2,'point')])
        native=graph_collision.NativeEnvironment(env)
        samples=[([-30,23+d,0],[30,23+d,0]) for d in [-2e-8,0,1e-8,2e-8]]
        samples += [([rng.uniform(-40,40) for _ in range(3)],[rng.uniform(-40,40) for _ in range(3)]) for _ in range(2000)]
        for a,b in samples:
            self.assertEqual(native.clear(a,b),collision.clear_segment(a,b,env),(a,b))

    def test_native_environment_is_owned_by_one_graph(self):
        env=collision.CollisionList([dict(id='a',min=[-1,-1,-1],max=[1,1,1])])
        native=graph_collision.NativeEnvironment(env)
        env[0]['min'][1]=100;env[0]['max'][1]=110
        self.assertFalse(native.clear([-2,0,0],[2,0,0]))
        self.assertTrue(graph_collision.NativeEnvironment(env).clear([-2,0,0],[2,0,0]))

    def test_native_unavailable_uses_original_python_checker(self):
        env=collision.CollisionList([dict(id='a',min=[-1,-1,-1],max=[1,1,1])])
        with patch('graph_collision.library',side_effect=OSError('test missing binary')):
            query,name=graph_collision.checker(env)
            self.assertTrue(name.startswith('python:'))
            self.assertFalse(query([-2,0,0],[2,0,0]))
            self.assertTrue(query([-2,3,0],[2,3,0]))

    def test_native_query_charges_work_and_obeys_cancellation(self):
        native=graph_collision.NativeEnvironment(collision.CollisionList())
        with search_work_scope(1) as work:
            self.assertTrue(native.clear([0,0,0],[1,0,0]));self.assertEqual(work['used'],1)
            with self.assertRaises(SearchWorkExhausted):native.clear([0,0,0],[1,0,0])
        event=threading.Event();event.set()
        with scope(cancel=event),self.assertRaises(SearchStopped):native.clear([0,0,0],[1,0,0])

    def test_batched_clearance_matches_scalar_with_contacts_and_capsules(self):
        rng=random.Random(19433)
        for case in range(100):
            p=dict(diameter_mm=8,clearance_mm=2,obstacles=[dict(id='device/x',min=[-5,-5,-5],max=[5,5,5])],
                capsules=[collision.capsule([30,-10,0],[30,10,0],3,'occupied')])
            if case%2:p['_contacts']=[dict(owner='device',seat=[0,0,0],axis=[1,0,0],contact_length=20)]
            candidate=dict(points=[[0,0,0],[20,0,0]]+[[rng.uniform(-40,40) for _ in range(3)] for _ in range(40)])
            self.assertEqual(collision.pipe_clearance(candidate,p),reference_clearance(candidate,p))
        self.assertIsNone(collision.pipe_clearance(dict(points=[[0,0,0],[1,0,0]]),dict(diameter_mm=8,clearance_mm=2,obstacles=[])))

    def test_clearance_obeys_parent_cancellation(self):
        event=threading.Event();event.set()
        with scope(cancel=event),self.assertRaises(SearchStopped):
            collision.pipe_clearance(dict(points=[]),dict(diameter_mm=8,clearance_mm=2,obstacles=[]))

    def test_certified_one_two_three_bend_networks_pass_full_validator(self):
        for end,ed,bends in [((200,200,0),2,1),((260,180,0),0,2),((260,180,140),0,3)]:
            with self.subTest(bends=bends):
                task=raw(end,ed);p,_=normalize(task);result=solve_network(task)
                self.assertTrue(result['solutions']);best=result['solutions'][0]
                self.assertTrue(verify_solution(copy.deepcopy(best),p));self.assertFalse(result['machine_ready'])
                tube=best['tubes'][0];self.assertEqual(tube['bend_count'],bends)
                self.assertEqual(tube['execution']['actual_algorithm'],'analytic_axis_connector')
                cert=tube['execution']['axis_certificate']
                self.assertAlmostEqual(cert['actual_additive_cost'],cert['bound']['value'],delta=1e-9)

    def test_direct_and_reused_routes_keep_original_policy(self):
        task=raw((260,0,0),0);p,_=normalize(task)
        tubes,_=route_edge(['A','B'],p,[],[],{},0)
        self.assertEqual(tubes[0]['execution']['actual_algorithm'],'analytic_straight')
        p,_=normalize(raw())  # A bent tube exercises reuse independently of direct delegation.
        tubes,_=route_edge(['A','B'],p,[],[],{},0)
        self.assertGreater(tubes[0]['bend_count'],0)
        tube={**tubes[0],'connection':['A','B']}
        with patch('network_planner._route_edge_search',return_value=([],{'code':'reuse delegated'})) as old:
            self.assertEqual(route_edge(['A','B'],p,[],[],{},0,[tube])[1]['code'],'reuse delegated')
            old.assert_called_once()

    def test_unsupported_modes_delegate_without_a_certificate(self):
        for changes in [dict(algorithm='templates'),dict(algorithm='eit_star'),dict(routing_style='algorithm_default')]:
            p,_=normalize({**raw(),**changes})
            with patch('network_planner._route_edge_search',return_value=([],{'code':'delegated'})) as old:
                self.assertEqual(route_edge(['A','B'],p,[],[],{},0)[1]['code'],'delegated');old.assert_called_once()

    def test_local_spatial_candidate_passes_network_validation_without_axis_certificate(self):
        task={**raw(), 'local_spatial_bends':True}
        p,_=normalize(task)
        result=solve_network(task)
        self.assertTrue(result['solutions'])
        best=result['solutions'][0]
        self.assertTrue(verify_solution(copy.deepcopy(best),p))
        self.assertFalse(result['machine_ready'])
        tube=best['tubes'][0]
        self.assertEqual(tube['execution']['actual_algorithm'],'local_guide_candidate')
        self.assertNotIn('axis_certificate',tube['execution'])
        self.assertFalse(tube['execution']['local_connector']['certificate'])

    def test_precheck_work_is_deducted_from_fallback(self):
        task=raw((200,200,0),2);task['obstacles']=[dict(id='blocked',min=[90,-20,-20],max=[110,20,20])]
        p,_=normalize(task)
        original=axis_connector.certified
        def measured_precheck(*args):
            time.sleep(.02)  # Make elapsed work observable even on coarse clocks.
            return original(*args)
        with patch('network_planner._route_edge_search',return_value=([],{'code':'fallback'})) as old,\
                patch('axis_connector.certified',side_effect=measured_precheck):
            tubes,info=route_edge(['A','B'],p,[],[],{},0)
        old.assert_called_once();receipt=info['axis_connector'];left=old.call_args.args[1]['planner_options']
        self.assertEqual(left['max_iterations'],p['planner_options']['max_iterations']-receipt['iterations_used'])
        self.assertEqual(left['max_search_work'],64*p['planner_options']['max_iterations']-receipt['search_work_used'])
        self.assertGreater(receipt['search_work_used'],0);self.assertLess(left['time_limit_s'],p['planner_options']['time_limit_s'])
        self.assertFalse(tubes)

    def test_connector_cancellation_and_parent_deadline_propagate(self):
        p,_=normalize(raw());event=threading.Event();event.set()
        with scope(cancel=event),self.assertRaises(SearchStopped):route_edge(['A','B'],p,[],[],{},0)
        with scope(deadline=time.monotonic()-1),self.assertRaises(SearchStopped):route_edge(['A','B'],p,[],[],{},0)

    def test_exhausted_precheck_does_not_reset_search_work(self):
        p,_=normalize(raw());p['planner_options']['max_search_work']=1
        with patch('network_planner._route_edge_search') as old:
            tubes,info=route_edge(['A','B'],p,[],[],{},0)
        old.assert_not_called();self.assertFalse(tubes)
        self.assertEqual(info['axis_connector']['search_work_used'],1)
        self.assertEqual(info['axis_connector']['termination'],'work_limit')


if __name__=='__main__':unittest.main()
