"""Physical sockets, independent circuits, metrics, budget/cancel and replay tests."""
import copy,io,json,math,threading,time,unittest,zipfile
from unittest.mock import patch
from planner import validate,fillet,solve,InputError,GeometryError,segment_distance
from network_planner import normalize,solve_network,verify_solution,check_topology,group_layouts
from network_jobs import export_zip,rerank_result,JobManager
from fittings import specs,instance,ROTATIONS,mv,digest
from evaluation import config,reference,tube_metrics,aggregate,rank,frontier,archive
from collision import capsule,CollisionList,clear_segment,contact_allows,segment_box_distance,paint_capsules
from planning_control import scope,check,SearchStopped,process

def simple():
    return dict(ports=[dict(id='S',group='A',position=[-200,0,0],axis=[1,0,0]),
                      dict(id='U1',group='A',position=[200,0,0],axis=[-1,0,0]),
                      dict(id='U2',group='A',position=[0,200,0],axis=[0,-1,0])],
        locked_fittings=[dict(id='T',kind='tee',center=[0,0,0],orientation=0,group='A')],
        connections=[['S','T/0'],['U1','T/1'],['U2','T/2']],
        radius_mm=25,min_straight_mm=20,diameter_mm=8,clearance_mm=6,algorithm='rrt_connect',
        network_options=dict(time_limit_s=5,max_layouts=1,beam_width=2))

class NetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result=solve_network(simple());cls.solution=cls.result['solutions'][0]
    def test_three_pieces_not_one_branched_tube(self):
        s=self.solution
        self.assertEqual(len(s['tubes']),3);self.assertEqual(len(s['fittings']),1)
        self.assertEqual(self.result['status'],'NETWORK_GEOMETRY_VALID')
        self.assertFalse(self.result['machine_ready']);self.assertTrue(all(v=='PASS' for v in s['checks'].values()))
    def test_insertion_length_and_shared_main_count(self):
        # Seat at 20; mouth at 32. 168 external + 12 insertion, for each piece.
        self.assertAlmostEqual(self.solution['metrics']['length_mm'],3*(168+12))
        self.assertTrue(all(abs(t['metrics']['length_mm']-180)<1e-8 for t in self.solution['tubes']))
        self.assertEqual(self.solution['metrics']['connection_count'],6)
    def test_socket_direction_and_ybc_per_piece(self):
        p,_=normalize(simple());self.assertTrue(verify_solution(copy.deepcopy(self.solution),p))
        self.assertTrue(all(t['roundtrip_position_error_mm']<1e-6 for t in self.solution['tubes']))
        for t in self.solution['tubes']:self.assertEqual(t['execution']['actual_algorithm'],'analytic_straight')
    def test_replay_input_and_fitting_hash(self):
        r=solve_network(json.loads(json.dumps(self.result['input'])))
        self.assertEqual(r['input_sha256'],self.result['input_sha256'])
        self.assertEqual(r['solutions'][0]['fingerprint'],self.solution['fingerprint'])
        changed=copy.deepcopy(r['input']);changed['fitting_specs']={'tee':{'arm_mm':40}}
        with self.assertRaisesRegex(InputError,'接头库'):normalize(changed)
    def test_duplicate_port_and_unsupported_group_size(self):
        for alter in ('duplicate','one','nine'):
            p=simple();p.pop('connections');p['locked_fittings']=[]
            if alter=='duplicate':p['ports'][1]['id']='S'
            if alter=='one':p['ports'][1:]=[]
            if alter=='nine':p['ports']=[dict(id=str(i),position=[i*100,0,0],axis=[1,0,0]) for i in range(9)]
            with self.subTest(alter=alter),self.assertRaises(InputError):normalize(p)
    def test_invalid_dimensions_and_orientation(self):
        for change in ({'axis':[0,0,0]},{'diameter_mm':10},{'connection_spec':'unknown'}):
            p=simple();p['ports'][0].update(change)
            with self.subTest(change=change),self.assertRaises(InputError):normalize(p)
        p=simple();p['locked_fittings'][0]['orientation']=24
        with self.assertRaises(InputError):normalize(p)
    def test_duplicate_socket_rejected(self):
        p=simple();p['connections'][1][1]='T/0'
        with self.assertRaisesRegex(InputError,'孔位重复'):normalize(p)
    def test_unknown_explicit_edge_is_not_silently_dropped(self):
        p=simple();p['connections'].append(['unknown','T/1'])
        with self.assertRaisesRegex(InputError,'未知孔位'):normalize(p)
    def test_circuit_isolation_rejects_cross_connection(self):
        p=simple();p['ports'] += [dict(id='B1',group='B',position=[-200,0,100],axis=[1,0,0]),dict(id='B2',group='B',position=[200,0,100],axis=[-1,0,0])]
        p['connections'].append(['B1','B2']);self.assertEqual(len(solve_network(p)['solutions'][0]['tubes']),4)
        p['connections'][0]=['S','B1']
        with self.assertRaisesRegex(InputError,'不同气路'):normalize(p)
    def test_locked_geometry_preserved(self):
        f=self.solution['fittings'][0]
        self.assertEqual(f['center'],[0,0,0]);self.assertEqual(f['orientation'],0);self.assertTrue(f['locked'])
    def test_auto_placement_can_use_outward_axis_intersection(self):
        p=simple();p.pop('connections');p['locked_fittings']=[];p['network_options']['allow_kinds']=['tee']
        r=solve_network(p);self.assertTrue(r['solutions'])
        self.assertEqual(r['solutions'][0]['metrics']['bend_count'],0)
        self.assertEqual(r['solutions'][0]['fittings'][0]['center'],[0,0,0])
    def test_eight_port_tree_generates_thirteen_independent_pieces(self):
        p=simple();p['ports']=[dict(id='S',group='A',position=[-200,0,0],axis=[1,0,0]),dict(id='E',group='A',position=[1700,0,0],axis=[-1,0,0])]
        p['ports'] += [dict(id='U'+str(i),group='A',position=[300*i,200,0],axis=[0,-1,0]) for i in range(6)]
        p['locked_fittings']=[dict(id='T'+str(i),kind='tee',center=[300*i,0,0],orientation=0,group='A') for i in range(6)]
        p['connections']=[['S','T0/0'],['E','T5/1']]+[['U'+str(i),'T'+str(i)+'/2'] for i in range(6)]+[['T'+str(i)+'/1','T'+str(i+1)+'/0'] for i in range(5)]
        r=solve_network(p);s=r['solutions'][0]
        self.assertEqual(len(s['tubes']),13);self.assertEqual(len(s['fittings']),6)
        self.assertAlmostEqual(s['metrics']['length_mm'],2740)
    def test_all_24_rotations_are_proper_and_transform_seats(self):
        self.assertEqual(len({json.dumps(r) for r in ROTATIONS}),24)
        for i,r in enumerate(ROTATIONS):
            f=instance('tee','T',[10,20,30],i,specs()['tee'])
            for o in f['ports']:
                self.assertAlmostEqual(sum(v*v for v in o['axis']),1)
                delta=[o['position'][j]-o['seat'][j] for j in range(3)]
                self.assertEqual(delta,[12*v for v in o['axis']])
            a,b,c=r;det=a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0])
            self.assertEqual(det,1)
    def test_plugs_and_sealing_points_in_bom(self):
        p=simple();p['ports']=[dict(id='S',position=[0,-300,0],axis=[0,1,0]),dict(id='U1',position=[-105,300,0],axis=[0,-1,0]),dict(id='U2',position=[-35,300,0],axis=[0,-1,0])]
        p['locked_fittings']=[dict(id='M',kind='manifold4',center=[0,0,0],orientation=0,group='G1')]
        p['connections']=[['S','M/0'],['U1','M/1'],['U2','M/2']]
        s=solve_network(p)['solutions'][0]
        self.assertEqual([x['kind'] for x in s['bom']].count('plug'),2)
        self.assertEqual(s['metrics']['connection_count'],8)
    def test_automatic_union_splits_length_limit(self):
        p=dict(ports=[dict(id='S',position=[-500,0,0],axis=[1,0,0]),dict(id='E',position=[500,0,0],axis=[-1,0,0])],
            machine_limits={'max_length_mm':400},network_options={'max_layouts':1,'allow_kinds':['union']})
        r=solve_network(p);s=r['solutions'][0]
        self.assertEqual(len(s['tubes']),3);self.assertEqual([f['kind'] for f in s['fittings']],['union','union'])
        self.assertTrue(all(t['metrics']['length_mm']<=400 for t in s['tubes']))
    def test_socket_contact_is_local_not_whole_fitting(self):
        f=self.solution['fittings'][0];o=f['ports'][0];contact={**o,'contact_length':40}
        box={'id':'T/body','min':[-30,-20,-20],'max':[30,20,20]}
        self.assertTrue(contact_allows([-20,0,0],[-60,0,0],box,[contact]))
        self.assertFalse(contact_allows([-20,4,0],[-60,4,0],box,[contact]))
        self.assertFalse(contact_allows([-20,0,0],[20,0,0],box,[contact]))
        self.assertFalse(contact_allows([-20,0,0],[-60,0,0],{**box,'id':'OTHER/body'},[contact]))
    def test_end_straight_requirement_is_hard(self):
        raw=dict(start=[0,0,0],end=[200,200,0],start_direction=[1,0,0],end_direction=[0,1,0],end_straight_mm=[190,25],radius_mm=25,min_straight_mm=20)
        with self.assertRaisesRegex(GeometryError,'小于'):fillet([[0,0,0],[200,0,0],[200,200,0]],validate(raw))
    def test_existing_tube_blocks_and_fitting_vs_tube(self):
        p=simple();p['capsules']=[dict(a=[-100,-20,0],b=[-100,20,0],radius=70,id='installed')]
        p['network_options']['time_limit_s']=.4
        r=solve_network(p);self.assertFalse(r['solutions'])
        p['capsules']=[dict(a=[-20,-20,0],b=[20,20,0],radius=4,id='through-fitting')]
        r=solve_network(p);self.assertFalse(r['solutions'])
    def test_final_check_does_not_trust_saved_contact_exemption(self):
        p,_=normalize(simple());s=copy.deepcopy(self.solution)
        s['tubes'][0]['contacts']=[{'owner':'anything','seat':[-1000,0,0],'axis':[1,0,0],'contact_length':10000}]
        self.assertTrue(verify_solution(s,p)) # recomputes exactly the assigned socket
    def test_final_check_rejects_changed_seat_or_ybc(self):
        p,_=normalize(simple())
        for change in ('seat','ybc'):
            s=copy.deepcopy(self.solution)
            if change=='seat':s['tubes'][0]['vertices'][0]=[-210,0,0]
            else:s['tubes'][0]['rows'][0]['Y_mm']+=1
            with self.subTest(change=change),self.assertRaises(GeometryError):verify_solution(s,p)
    def test_blocked_branch_never_reports_valid_partial(self):
        p=simple();p['obstacles']=[dict(id='blocked',min=[-30,130,-30],max=[30,220,30])]
        r=solve_network(p);self.assertEqual(r['status'],'NO_COMPLETE_NETWORK');self.assertTrue(r['partial']['missing_connections'])
        self.assertFalse(r['machine_ready']);self.assertGreater(len(r['partial']['tubes']),0)
    def test_precancel_and_expired_budget(self):
        event=threading.Event();event.set();r=solve_network(simple(),event)
        self.assertEqual(r['termination'],'cancelled');self.assertFalse(r['solutions'])
        with scope(deadline=time.monotonic()-1),self.assertRaises(SearchStopped):check()
        # Budget expires in a real task at a deterministic checkpoint.
        from network_planner import topology_seed as original
        def slow(*args):time.sleep(.12);return original(*args)
        p=simple();p['network_options']['time_limit_s']=.1
        with patch('network_planner.topology_seed',side_effect=slow):r=solve_network(p)
        self.assertEqual(r['termination'],'budget_exhausted');self.assertFalse(r['solutions'])
    def test_export_independent_csv_model_bom_and_replay(self):
        data=export_zip(self.result,self.solution['id'])
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip());self.assertEqual(len([n for n in z.namelist() if n.startswith('YBC/')]),3)
            self.assertIn('connections.csv',z.namelist());self.assertIn('fittings_BOM.csv',z.namelist())
            self.assertEqual(json.loads(z.read('task.json'))['fitting_catalog_sha256'],self.result['input']['fitting_catalog_sha256'])
    def test_rerank_retains_original_input_hash(self):
        r=rerank_result(copy.deepcopy(self.result),{'profile':'material','large_b_deg':30})
        self.assertEqual(r['input_sha256'],self.result['input_sha256']);self.assertEqual(r['display_evaluation']['profile'],'material')
    def test_background_job_progress_and_cancel(self):
        manager=JobManager(1);p=simple();j=manager.create(p)
        for _ in range(100):
            snapshot=manager.get(j['id'])
            if snapshot['state'] in ('completed','failed'):break
            time.sleep(.01)
        self.assertEqual(snapshot['state'],'completed');self.assertIsNotNone(snapshot['result'])
        manager.cancel(j['id']);manager.pool.shutdown(wait=True)
    def test_queued_job_can_cancel_without_waiting_for_worker(self):
        manager=JobManager(1);gate=threading.Event();manager.pool.submit(gate.wait)
        try:
            j=manager.create(simple());started=time.monotonic();manager.cancel(j['id'])
            r=manager.get(j['id']);self.assertEqual(r['state'],'cancelled')
            self.assertEqual(r['result']['termination'],'cancelled');self.assertLess(time.monotonic()-started,1)
        finally:gate.set();manager.pool.shutdown(wait=True)

class MetricsTests(unittest.TestCase):
    def candidate(self,length,bends,fittings=0):
        return dict(metrics=dict(length_mm=length,bend_count=bends,fitting_count=fittings,connection_count=2*(fittings+1),
            large_c_burden=0,large_b_burden=0,min_clearance_mm=10,straight_margin_mm=20))
    def test_conflicting_length_vs_bends(self):
        a=self.candidate(600,6);b=self.candidate(1000,1);ref={'length_mm':500,'count_scale':2}
        self.assertIs(rank([a,b],{'profile':'material'},ref)[0],a)
        self.assertIs(rank([a,b],{'profile':'bends'},ref)[0],b)
    def test_conflicting_bends_vs_fittings(self):
        a=self.candidate(600,0,3);b=self.candidate(600,4,0);ref={'length_mm':500,'count_scale':2}
        self.assertIs(rank([a,b],{'profile':'fittings'},ref)[0],b)
        self.assertIs(rank([a,b],{'profile':'bends'},ref)[0],a)
    def test_thresholds_and_initial_b_excluded(self):
        rows=[dict(kind='BEND',C_deg=90,B_deg=179,Y_mm=50),dict(kind='BEND',C_deg=90.001,B_deg=-60,Y_mm=50),dict(kind='BEND',C_deg=-100,B_deg=60.001,Y_mm=50),dict(kind='TAIL',C_deg=0,B_deg=0,Y_mm=50)]
        m=tube_metrics(dict(rows=rows,developed_length_mm=300,bend_count=3),{'min_straight_mm':20})
        self.assertEqual(m['large_c_count'],2);self.assertEqual(m['large_b_count'],1)
        self.assertAlmostEqual(m['total_b_deg'],120.001);self.assertEqual(m['initial_b_deg'],179)
        self.assertAlmostEqual(m['large_c_excess_deg'],10.001)
    def test_rigid_rotation_invariance(self):
        vertices=[[0,0,0],[200,0,0],[200,200,0],[200,200,200],[400,200,200]]
        def measure(v):
            p=validate(dict(start=v[0],end=v[-1],start_direction=[v[1][k]-v[0][k] for k in range(3)],end_direction=[v[-1][k]-v[-2][k] for k in range(3)],radius_mm=25,min_straight_mm=20))
            return tube_metrics(fillet(v,p),p)
        baseline=measure(vertices)
        angle=.73;c,s=math.cos(angle),math.sin(angle)
        rotations=ROTATIONS+[[[c,-s,0],[s,c,0],[0,0,1]]]
        for r in rotations:
            m=measure([[x+37 for x in mv(r,v)] for v in vertices])
            for field in ('length_mm','bend_count','large_b_burden','large_c_burden','total_b_deg'):
                self.assertAlmostEqual(m[field],baseline[field],places=6)
    def test_reference_fixed_across_candidates(self):
        ref=reference([[[0,0,0],[100,0,0],[100,100,0]]])
        self.assertEqual(ref['length_mm'],200);self.assertEqual(ref['count_scale'],2)
        a=self.candidate(300,2);b=self.candidate(10000,200);v=rank([a],config(),ref)[0]['evaluation']['score']
        rank([a,b],config(),ref);self.assertEqual(a['evaluation']['score'],v)
    def test_pareto_evaluated_before_truncation(self):
        a=self.candidate(600,6);b=self.candidate(1000,1);c=self.candidate(1200,8)
        self.assertEqual(len(frontier([a,b,c])),2)
        kept=archive([a,b,c],config(),{'length_mm':500,'count_scale':2})
        self.assertTrue(a['pareto']);self.assertTrue(b['pareto']);self.assertFalse(c['pareto'])
    def test_weight_validation(self):
        for raw in ([],{'profile':'unknown'},{'weights':dict.fromkeys(('length','bends','fittings','connections','large_c','large_b'),0)},{'large_b_deg':0}):
            with self.subTest(raw=raw),self.assertRaises(InputError):config(raw)
        self.assertAlmostEqual(sum(config({'profile':'angles'})['weights'].values()),1)
        self.assertAlmostEqual(config({'profile':'material'})['weights']['length'],.7)
    def test_all_profile_inputs_replay_without_weight_hash_drift(self):
        for profile in ('balanced','material','bends','fittings','angles'):
            p=simple();p['evaluation']={'profile':profile}
            original,_=normalize(p);replayed,_=normalize(json.loads(json.dumps(original,sort_keys=True)))
            self.assertEqual(digest(original),digest(replayed))
    def test_legacy_no_config_preserves_old_score_order(self):
        from planner import EXAMPLES
        r=solve(EXAMPLES[2]);self.assertEqual([c['score'] for c in r['candidates']],sorted(c['score'] for c in r['candidates']))
    def test_retained_single_candidates_have_stable_ids_and_metrics(self):
        from planner import EXAMPLES
        r=solve({**EXAMPLES[3],'evaluation':{'profile':'bends'}})
        ids=[c['id'] for c in r['candidate_archive']]
        self.assertEqual(len(ids),len(set(ids)));self.assertTrue(ids)
        self.assertTrue(all(c['metrics']['min_clearance_mm'] is not None for c in r['candidate_archive']))

class CapsuleTests(unittest.TestCase):
    def test_theta_upstream_budget_exceptions_become_diagnostics(self):
        from grid_planners import grid_search
        from pathfinding3d.finder.finder import ExecutionTimeException,ExecutionRunsException
        for exception in (ExecutionTimeException,ExecutionRunsException):
            with patch('pathfinding3d.finder.theta_star.ThetaStarFinder.find_path',side_effect=exception('test budget')):
                paths,meta=grid_search('theta_star',[0,0,0],[100,0,0],[[-20,-20,-20],[120,40,40]],CollisionList(),{'grid_step_mm':20,'time_limit_s':1,'max_iterations':1000})
                self.assertFalse(paths);self.assertEqual(meta['termination'],'budget_exhausted')
    def test_capsules_intersect_and_near_miss(self):
        env=CollisionList([], [capsule([0,-10,0],[0,10,0],5)])
        self.assertFalse(clear_segment([-20,0,0],[20,0,0],env))
        self.assertTrue(clear_segment([-20,0,5.01],[20,0,5.01],env))
        self.assertAlmostEqual(segment_box_distance([-10,2,0],[10,2,0],{'min':[-1,-1,-1],'max':[1,1,1]}),1)
    def test_theta_occupancy_contains_capsules(self):
        import numpy as np
        matrix=np.ones((11,11,11));paint_capsules(matrix,[0,0,0],10,[capsule([50,0,50],[50,100,50],4)])
        self.assertEqual(matrix[5,5,5],0);self.assertEqual(matrix[0,5,0],1)
    def test_native_worker_checks_capsules(self):
        from algorithms import WORKER
        raw=dict(algorithm='rrt_connect',start=[-100,0,0],end=[100,0,0],bounds=[[-150,-100,-100],[150,100,100]],boxes=[],
            capsules=[capsule([0,-30,0],[0,30,0],20)],seed=7,time_limit_s=.2,max_iterations=3000,range_mm=40)
        p=process([str(WORKER)],json.dumps(raw),3);self.assertEqual(p.returncode,0)
        r=json.loads(p.stdout);self.assertTrue(r['exact_solution'])
        for path in r['paths']:
            self.assertTrue(all(segment_distance(a,b,[0,-30,0],[0,30,0])>=20-1e-6 for a,b in zip(path,path[1:])))
    def test_native_cancellation_kills_only_owned_worker(self):
        import sys
        event=threading.Event();timer=threading.Timer(.12,event.set);timer.start();started=time.monotonic()
        try:
            with scope(event,None),self.assertRaises(SearchStopped):
                process([sys.executable,'-c','import time; time.sleep(10)'],'',12)
        finally:timer.cancel()
        self.assertLess(time.monotonic()-started,2)

if __name__=='__main__':unittest.main(verbosity=2)
