"""Research integrity, compatibility and service-level regression tests."""
import copy,json,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
from review_store import Store,Conflict,GateError,canonical,digest
from experiment_protocol import synthetic,scenes,matrix,C0,Q0,ALGORITHMS,apply_config
from network_planner import normalize,verify_solution,solve_network

class ReviewArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw,solution=synthetic(0,1);cls.p=normalize(apply_config(raw))[0];cls.solution=solution
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=Store(self.temp.name)
        self.protocol=self.store.register_protocol({'test':True})
        self.run=self.store.begin_run('test','scene',{'algorithm':'SECRET_ALGORITHM'})
        sol=copy.deepcopy(self.solution);sol.update(evaluation={'score':1234},method='SECRET_ALGORITHM',rank=99)
        self.rid=self.store.archive(self.run,self.p,sol,self.protocol)
        self.store.make_queue('test',[self.rid]);self.q=self.store.queue()[0]['id']
    def tearDown(self):self.temp.cleanup()
    def request(self,revision=0,action='submit',**fields):
        return dict(expected_revision=revision,request_id=uuid.uuid4().hex,action=action,
            rating=dict(adoption='minor',score=4,tags=[],note='local test',**fields))
    def test_blind_api_allowlist(self):
        item=self.store.item(self.q);text=canonical(item).decode()
        for forbidden in ('SECRET_ALGORITHM','evaluation','actual_algorithm','planner_options','score":1234','source_lock','found_at_ms'):self.assertNotIn(forbidden,text)
        self.assertNotIn('metrics',item['sides'][0]);self.assertIn('metrics',self.store.item(self.q,True)['sides'][0])
    def test_revision_conflict_and_idempotency(self):
        request=self.request();self.assertEqual(self.store.save(self.q,request)['revision'],1)
        self.assertEqual(self.store.save(self.q,request)['revision'],1)
        with self.assertRaises(Conflict):self.store.save(self.q,self.request())
        self.assertEqual(self.store.item(self.q)['rating']['score'],4)
    def test_undo_appends_and_recovers(self):
        self.store.save(self.q,self.request());self.store.save(self.q,self.request(1,'undo'))
        self.assertEqual(Store(self.temp.name).item(self.q)['action'],'undo')
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM revisions').fetchone()[0],2)
    def test_database_enforces_append_only(self):
        self.store.save(self.q,self.request())
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError):
            with self.store.connect() as c:c.execute('DELETE FROM revisions')
    def test_display_revision_blocks_scores(self):
        with patch('review_store.renderer_hash',return_value='different'):
            self.assertTrue(self.store.item(self.q)['stale'])
            with self.assertRaises(Conflict):self.store.save(self.q,self.request())
    def test_geometry_and_protocol_bound(self):
        other=self.store.register_protocol({'test':2});new=self.store.archive(self.run,self.p,self.solution,other)
        self.assertNotEqual(self.rid,new)
        changed=copy.deepcopy(self.solution);changed['tubes'][0]['rows'][0]['Y_mm']+=1
        self.assertNotEqual(self.rid,self.store.archive(self.run,self.p,changed,self.protocol))
    def test_same_geometry_keeps_each_runs_actual_execution(self):
        other=self.store.begin_run('test','scene',{'algorithm':'another'})
        sol=copy.deepcopy(self.solution);sol['tubes'][0]['execution']={'actual_algorithm':'another_backend'}
        self.assertEqual(self.rid,self.store.archive(other,self.p,sol,self.protocol))
        with self.store.connect() as c:row=c.execute('SELECT candidate_hash FROM run_solutions WHERE run=?',(other,)).fetchone()
        self.assertEqual(self.store.get(row[0])['solution']['tubes'][0]['execution']['actual_algorithm'],'another_backend')
    def test_display_refresh_keeps_old_ratings_without_copy(self):
        from experiment_runner import refresh_display
        self.store.save(self.q,self.request())
        with patch('review_store.renderer_hash',return_value='display-v2'):
            receipt=refresh_display(self.store,'test');new=self.store.queue('test')[0]
            self.assertEqual(receipt['ratings_copied'],0);self.assertNotEqual(new['id'],self.q)
            self.assertEqual(self.store.item(new['id'])['rating'],{})
            self.assertEqual(self.store.item(self.q)['rating']['score'],4)
    def test_annotation_binding(self):
        t=self.solution['tubes'][0];a=dict(side=0,review_id='wrong',part_id=t['id'],point=t['points'][0],note='x')
        with self.assertRaises(ValueError):self.store.save(self.q,self.request(annotations=[a]))
        a['review_id']=self.rid;self.store.save(self.q,self.request(annotations=[a]))
        self.assertEqual(self.store.item(self.q)['rating']['annotations'][0]['part_id'],t['id'])
    def test_diagnostic_cannot_receive_quality_score(self):
        rid=self.store.archive(self.run,self.p,{},self.protocol,False,'no solution');self.store.make_queue('diagnostic',[rid]);q=self.store.queue('diagnostic')[0]['id']
        with self.assertRaises(ValueError):self.store.save(q,self.request())
        r=self.request();r['rating'].update(adoption='information',score=None);self.store.save(q,r)
    def test_backup_restore(self):
        self.store.save(self.q,self.request());backup=self.store.backup()
        restored=Store.restore(backup,Path(self.temp.name)/'restore')
        self.assertEqual(restored.item(self.q)['rating']['score'],4)
        self.assertEqual(restored.review_body(self.rid),self.store.review_body(self.rid))
        with self.assertRaises(ValueError):Store.restore(backup,restored.root)
    def test_repeat_gap_and_no_old_rating(self):
        self.store.save(self.q,self.request());self.store.make_queue('repeat',[self.rid]*30,True)
        with self.store.connect() as c:
            rows=c.execute("SELECT * FROM queue WHERE batch='repeat'").fetchall();positions={r['id']:r['ordinal'] for r in rows}
        reps=[r for r in rows if r['repeat_of']];self.assertEqual(len(reps),3)
        for r in reps:
            self.assertGreaterEqual(r['ordinal']-positions[r['repeat_of']],21)
            self.assertEqual(self.store.item(r['id'])['rating'],{})
    def test_pair_same_scene_and_independent_votes(self):
        self.store.make_queue('pair',[[self.rid,self.rid]])
        q=self.store.queue('pair')[0]['id'];r=self.request(pair_choice='equal');self.store.save(q,r)
        self.assertEqual(self.store.item(q)['rating']['pair_choice'],'equal')
    def test_calibration_gate(self):
        with self.assertRaises(GateError):self.store.calibration(dict(minor_change_boundary='allowed',interaction_confirmed=True))
    def test_csv_formula_safety(self):
        r=self.request();r['rating']['note']='=1+2';self.store.save(self.q,r)
        self.assertIn("'=1+2",self.store.csv_bytes().decode('utf-8-sig'))
    def test_budget_curve_cannot_change_frozen_configs(self):
        from experiment_runner import freeze_selection
        configs=[dict(name='baseline',algorithm='templates',cost=C0,params=Q0)]
        self.store.freeze_gate('final_freeze',dict(selection=dict(final_configs=configs)))
        changed=copy.deepcopy(configs);changed[0]['algorithm']='astar'
        with patch('experiment_runner.require_reviewed'):
            with self.assertRaises(GateError):freeze_selection(self.store,'B52',dict(final_configs=changed,selection_reason='test'))
    def test_formal_pair_queue_requires_formal_sources(self):
        from experiment_runner import make_pair_queue
        other=copy.deepcopy(self.solution);other['tubes'][0]['rows'][0]['Y_mm']+=1
        rid=self.store.archive(self.run,self.p,other,self.protocol)
        with patch.object(self.store,'gate',return_value={'test':True}):
            receipt=make_pair_queue(self.store,'test-ab',[[self.rid,rid]])
        self.assertEqual(receipt['initial_pairs'],1);self.assertEqual(self.store.queue('test-ab')[0]['mode'],'pair')
        with patch.object(self.store,'gate',return_value={'test':True}):
            with self.assertRaises(ValueError):make_pair_queue(self.store,'same-ab',[[self.rid,self.rid]])

class ProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.scenes,cls.witnesses=scenes()
    def test_grouped_sealed_fixture_counts(self):
        self.assertEqual(len(self.scenes),28)
        dev=[s for s in self.scenes if s['split']=='development'];holdout=[s for s in self.scenes if s['split']=='holdout']
        self.assertEqual(len(dev),16);self.assertEqual(len(holdout),8)
        self.assertFalse({s['parent_scene_id'] for s in dev}&{s['parent_scene_id'] for s in holdout})
        for s in holdout:self.assertTrue(s['known_feasible'])
    def test_constructive_witnesses_pass_public_validator(self):
        for scene in self.scenes:
            if scene['scene_id'] in self.witnesses:
                p,_=normalize(scene['input']);verify_solution(copy.deepcopy(self.witnesses[scene['scene_id']]),p)
    def test_matrix_counts_and_budgets(self):
        select=dict(algorithms=['templates','astar','rrt_connect'],costs=[C0,{**C0,'compactness_weight':.1},{**C0,'compactness_weight':.3}])
        self.assertEqual(len(matrix('G00',self.scenes)),60);self.assertEqual(len(matrix('B11',self.scenes)),360)
        self.assertEqual(len(matrix('B12',self.scenes,select)),144);self.assertEqual(len(matrix('B30',self.scenes,select)),216)
        select['algorithms']=select['algorithms'][:2]
        self.assertEqual(len(matrix('B41',self.scenes,select)),192);self.assertEqual(len(matrix('B42',self.scenes,select)),384)
        select['final_configs']=[dict(name=str(i),algorithm=a,cost=C0,params=Q0) for i,a in enumerate(ALGORITHMS[:3])]
        self.assertEqual(len(matrix('B51',self.scenes,select)),120);self.assertEqual(len(matrix('B52',self.scenes,select)),120)
    def test_screening_seed_is_frozen_and_not_best_of_three(self):
        rows=matrix('B11',self.scenes);self.assertEqual(sum(r['review_required'] for r in rows),120)
        self.assertEqual(rows,matrix('B11',self.scenes))
        self.assertEqual({r['budget'] for r in rows},{30})
    def test_duplicate_cost_configs_rejected_before_running(self):
        with self.assertRaises(ValueError):matrix('B30',self.scenes,dict(algorithms=['templates'],costs=[C0,C0]))
    def test_control_isolation_not_in_positive_set(self):
        rows=matrix('G00',self.scenes)
        self.assertTrue(all(r['split']=='control' and not r['review_required'] for r in rows))
    def test_mixture_drop_preserves_all_ratios(self):
        from experiment_analysis import effective,drop_terms,weight_design
        before=effective(C0);after=effective(drop_terms(C0,['bends']))
        self.assertAlmostEqual(after['compactness']/after['length'],before['compactness']/before['length'])
        self.assertEqual(after['bends'],0)
        weights=weight_design(['regularity','large_c']);self.assertEqual(len(weights),96)
        for cfg in weights:self.assertAlmostEqual(sum(effective(cfg).values()),1)
    def test_no_human_no_quality_conclusion(self):
        from experiment_analysis import report
        with tempfile.TemporaryDirectory() as root:
            out=report(Store(root));self.assertIsNone(out['recommendation']);self.assertEqual(out['summaries'],[])

class PlannerContracts(unittest.TestCase):
    def test_style_is_backend_independent_and_default_preserved(self):
        from planner import validate,fillet,GeometryError
        raw=dict(start=[0,0,0],end=[150,150,0],start_direction=[1,1,0],end_direction=[1,1,0],algorithm='rrt_connect')
        self.assertEqual(fillet([raw['start'],raw['end']],validate(raw))['bend_count'],0)
        raw['routing_style']='equipment_axes_90deg'
        for algorithm in ALGORITHMS:
            raw['algorithm']=algorithm
            with self.assertRaises(GeometryError):fillet([raw['start'],raw['end']],validate(raw))
    def test_mechanism_flags_validated(self):
        raw,_=synthetic(0,1);raw['network_options'].update(exact_alignment=False,conflict_reroute=False)
        p,_=normalize(raw);self.assertFalse(p['network_options']['exact_alignment'])
        raw['network_options']['exact_alignment']='false'
        with self.assertRaises(ValueError):normalize(raw)
    def test_alignment_switch_removes_only_alignment_proposals(self):
        from test_fitting_alignment import fixture
        from layout_search import neighbours
        raw,p,c,combo=fixture();observation=dict(tubes=[],failed_edges=[['SV','T/2']])
        enabled=neighbours(combo,observation,p,c);self.assertTrue(any(x['action']=='align' for x in enabled))
        p['network_options']['exact_alignment']=False;disabled=neighbours(combo,observation,p,c)
        self.assertFalse(any(x['action']=='align' for x in disabled));self.assertTrue(any(x['action']=='move' for x in disabled))
    def test_streaming_precedes_final_archive(self):
        from network_examples import EXAMPLES
        import network_planner
        raw=apply_config(EXAMPLES[0],budget=3);raw['network_options'].update(stop_after_first_solution=True,max_layouts=4)
        events=[];original=network_planner.archive
        def archive(*args,**kwargs):events.append('truncation');return original(*args,**kwargs)
        with patch('network_planner.archive',archive):result=solve_network(raw,candidate_sink=lambda s,p:events.append(s['id']))
        self.assertTrue(result['solutions']);self.assertEqual(events[-1],'truncation');self.assertTrue(events[0].startswith('N'))
        self.assertFalse(result['machine_ready'])

class ReviewHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import server,threading
        from http.server import ThreadingHTTPServer
        cls.temp=tempfile.TemporaryDirectory();cls.store=Store(cls.temp.name);cls.previous=server.REVIEWS;server.REVIEWS=cls.store
        raw,solution=synthetic(0,1);p,_=normalize(apply_config(raw));protocol=cls.store.register_protocol({'api-test':True})
        run=cls.store.begin_run('api-test','scene',{});rid=cls.store.archive(run,p,solution,protocol);cls.store.make_queue('api-test',[rid]);cls.q=cls.store.queue()[0]['id']
        cls.http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler);cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True);cls.thread.start()
        cls.url='http://127.0.0.1:'+str(cls.http.server_port)
    @classmethod
    def tearDownClass(cls):
        import server
        cls.http.shutdown();cls.http.server_close();cls.thread.join();server.REVIEWS=cls.previous;cls.temp.cleanup()
    def request(self,path,body=None,headers=None):
        from urllib.request import Request,urlopen
        req=Request(self.url+path,data=canonical(body) if body is not None else None,headers={'Content-Type':'application/json',**(headers or {})})
        with urlopen(req,timeout=5) as response:return response.status,response.read()
    def test_static_and_anonymous_service(self):
        status,data=self.request('/review.html');self.assertEqual(status,200);self.assertIn('单人评审',data.decode())
        status,data=self.request('/api/review/items/'+self.q);self.assertNotIn('actual_algorithm',data.decode())
        self.assertNotIn('planner_options',data.decode());self.assertNotIn('metrics',json.loads(data)['sides'][0])
    def test_post_errors_are_explicit(self):
        from urllib.error import HTTPError
        for body in ({'unexpected':True},dict(expected_revision=0,request_id=uuid.uuid4().hex,action='submit',rating={'dimensions':[]})):
            with self.assertRaises(HTTPError) as caught:self.request('/api/review/items/'+self.q,body)
            self.assertEqual(caught.exception.code,400)
    def test_cross_origin_cannot_write(self):
        from urllib.error import HTTPError
        with self.assertRaises(HTTPError) as caught:self.request('/api/review/backup',{},headers={'Origin':'http://foreign.example'})
        self.assertEqual(caught.exception.code,403)
    def test_submit_and_conflict_status(self):
        from urllib.error import HTTPError
        request=dict(expected_revision=0,request_id=uuid.uuid4().hex,action='submit',rating={'adoption':'minor','score':4})
        status,data=self.request('/api/review/items/'+self.q,request);self.assertEqual(status,200)
        request['request_id']=uuid.uuid4().hex
        with self.assertRaises(HTTPError) as caught:self.request('/api/review/items/'+self.q,request)
        self.assertEqual(caught.exception.code,409)

if __name__=='__main__':unittest.main()
