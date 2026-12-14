"""Regression witnesses from the September 29 success-rate audit."""
import copy,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch

class RuntimeEvidenceTests(unittest.TestCase):
    def test_identity_does_not_change_with_disk_content(self):
        import runtime_build as b
        before=b.identity();old=dict(b.HASHES)
        with patch.object(b,'snapshot',return_value={**old,'planner.py':'changed'}):
            self.assertEqual(b.changed_files(),['planner.py'])
            self.assertEqual(before,b.identity())
            self.assertEqual(b.provenance(['planner.py'])['planner.py'],old['planner.py'])

    def test_job_survives_manager_restart_with_raw_input(self):
        from network_jobs import JobManager
        from test_network import simple
        with tempfile.TemporaryDirectory() as folder:
            m=JobManager(1,folder);task=simple();j=m.create(task)
            m.pool.shutdown(wait=True)
            original=m.get(j['id'])
            self.assertEqual(original['state'],'completed')
            saved=json.loads((Path(folder)/(j['id']+'.json')).read_text(encoding='utf-8'))
            self.assertEqual(saved['request'],task)
            n=JobManager(1,folder)
            try:self.assertEqual(n.get(j['id'])['result'],json.loads(json.dumps(original['result'])))
            finally:n.pool.shutdown(wait=True)

    def test_stale_backend_blocks_new_planning_but_allows_export(self):
        from test_network_api import NetworkApiTests
        from urllib.error import HTTPError
        import server
        test=NetworkApiTests();test.setUpClass()
        try:
            j=test.finished()
            with patch.object(server.runtime_build,'changed_files',return_value=['planner.py']):
                self.assertTrue(test.request('/api/health')['restart_required'])
                with self.assertRaises(HTTPError) as ex:test.request('/api/network/jobs',{})
                self.assertEqual(ex.exception.code,409)
                self.assertTrue(test.request('/api/network/jobs/'+j['id']+'/export',{},True))
        finally:test.tearDownClass()

class FailureWitnessTests(unittest.TestCase):
    def test_conflict_repair_only_releases_recorded_blockers(self):
        from network_planner import normalize,group_layouts
        from layout_search import LayoutSearch
        from test_layout_feedback import placement_fixture
        raw=placement_fixture();raw['network_options']['layout_strategy']='feedback'
        p,cat=normalize(raw);layout=next(group_layouts(p['ports'],p,cat,'A'))
        search=LayoutSearch(p,cat,[[layout]]);item=search.next();edges=layout['edges']
        tubes=[dict(id='P1',connection=edges[0],metrics={'score':0}),dict(id='P2',connection=edges[1],metrics={'score':0})]
        observation=dict(completed=2,score=None,tubes=tubes,failed_edges=[edges[2]],
            conflict_repair=dict(failed_edge=edges[2],blocker_edges=[edges[0]],tubes=tubes))
        with patch('layout_search.neighbours',return_value=iter(())):
            search.observe(item,observation)
        repair=next(x for x in search.pending if x['action']=='reroute')
        self.assertEqual(repair['keep_edges'],[edges[1]])
        self.assertEqual(repair['route_priority'],[edges[2],edges[0]])
        self.assertEqual([t['id'] for t in repair['reuse']],['P2'])

    def test_collision_environment_rebuild_handles_changed_occupancy(self):
        from planner import validate,fillet,GeometryError
        from collision import prepared,capsule
        p=validate(dict(start=[0,0,0],end=[100,0,0],radius_mm=5,min_straight_mm=2))
        initial=prepared(p);fillet([p['start'],p['end']],initial)
        p['capsules']=[capsule([50,-30,0],[50,30,0],4,'blocking-pipe')]
        with self.assertRaises(GeometryError):fillet([p['start'],p['end']],prepared(p))

    def test_alternate_prefix_survives_a_rejected_history_at_merged_state(self):
        from graph_search import shortest_path
        edges={0:[(1,1),(2,1)],2:[(1,1)],1:[(3,1)]}
        neighbours=lambda n:((b,w,None,None) for b,w in edges.get(n,[]))
        accept=lambda path:any(n==2 for n,_ in path)
        q=dict(max_iterations=100,time_limit_s=1)
        old,_=shortest_path(0,3,neighbours,lambda _:0.,q,accept)
        new,meta=shortest_path(0,3,neighbours,lambda _:0.,{**q,'_history_labels':2},accept)
        self.assertIsNone(old);self.assertIsNotNone(new);self.assertEqual(meta['graph_cost'],3)

    def test_lattice_reaches_fractional_offset_without_relaxing_geometry(self):
        from planner import solve,fillet,validate
        p=dict(start=[0,0,0],end=[100,17.5,0],start_direction=[1,0,0],end_direction=[1,0,0],
               diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2,obstacles=[],
               algorithm='state_lattice',planner_options=dict(time_limit_s=1,attempts=1))
        r=solve(p);self.assertTrue(r['candidates'])
        self.assertEqual(fillet(r['candidates'][0]['vertices'],validate(p))['bend_count'],2)

    def test_theta_exact_connector_outside_occupied_coarse_voxel(self):
        from grid_planners import grid_search
        from algorithms import visible
        a=(0.,0.,0.);b=(100.,0.,0.)
        boxes=[dict(min=[-8,-30,-30],max=[-2,30,30])]
        paths,meta=grid_search('theta_star',a,b,[[-40,-40,-40],[140,40,40]],boxes,
                              dict(grid_step_mm=20,time_limit_s=1,max_iterations=1000))
        self.assertTrue(paths)
        self.assertTrue(all(visible(x,y,boxes) for x,y in zip(paths[0],paths[0][1:])))
        self.assertEqual(paths[0][0],a)

    def test_slsqp_submits_seed_before_later_budget_interrupt(self):
        from planner import EXAMPLES,solve
        from planning_control import SearchStopped
        from tube_optimization import optimize
        def templates(p):
            yield 'known valid',[[0,0,0],[240,0,0],[240,160,0]]
            raise SearchStopped('budget_exhausted')
        with patch('planner.template_paths',templates):
            r=solve({**EXAMPLES[0],'algorithm':'slsqp','planner_options':{'time_limit_s':.6}})
        self.assertTrue(r['candidates'])
        self.assertFalse(r['machine_ready'])

if __name__=='__main__':unittest.main(verbosity=2)
