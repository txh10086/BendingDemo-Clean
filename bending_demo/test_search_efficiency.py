"""Independent shortest-path oracle, physical-cost agreement and budget regressions."""
import copy
import math
import random
import unittest
from collections import deque
from unittest.mock import patch
import networkx as nx
from algorithms import options
from graph_search import shortest_path
from planner import validate,fillet,solve,EXAMPLES,InputError
from search_cost import TubeCost
from tube_astar import AdaptiveTubeGraph
from tube_lattice import LatticeGraph
from layout_search import LayoutSearch
from test_layout_feedback import placement_fixture
from network_planner import normalize,group_layouts,verify_solution,solve_network

Q=dict(max_iterations=100000,time_limit_s=20,max_search_work=10000000,search_pruning=True)

def materialize(model):
    graph=nx.DiGraph();todo=deque([model.source]);seen={model.source}
    graph.add_nodes_from([model.source,model.target])
    while todo:
        node=todo.popleft()
        for nxt,cost,data,valid in model.neighbours(node):
            if valid is not None and not valid():continue
            graph.add_edge(node,nxt,weight=cost,data=data)
            if nxt not in seen:
                seen.add(nxt);todo.append(nxt)
        if len(seen)>25000:raise AssertionError('Oracle fixture unexpectedly large')
    return graph

def fixture(**updates):
    return validate(dict(start=[0,0,0],end=[48,24,0],start_direction=[1,0,0],end_direction=[0,1,0],
        diameter_mm=2,wall_mm=.5,radius_mm=5,min_straight_mm=2,clearance_mm=0,obstacles=[],**updates))

class GraphOracleTests(unittest.TestCase):
    def test_random_directed_graphs_match_independent_dijkstra(self):
        # Includes zero edges/cycles, tied routes, disconnected goals, stale entries.
        for seed in range(40):
            rng=random.Random(seed);g=nx.DiGraph();g.add_nodes_from(range(18))
            for a in g:
                for b in g:
                    if a!=b and rng.random()<.13:g.add_edge(a,b,weight=rng.randrange(9))
            def neighbours(a):
                return ((b,d['weight'],None,None) for b,d in g[a].items())
            expected=nx.single_source_dijkstra_path_length(g,0).get(17)
            for prune in (False,True):
                path,meta=shortest_path(0,17,neighbours,lambda _:0.,{**Q,'search_pruning':prune})
                self.assertEqual(meta['graph_cost'],expected,(seed,prune))
                self.assertEqual(path is not None,expected is not None)

    def check_model(self,model):
        g=materialize(model)
        expected,oracle=nx.single_source_dijkstra(g,model.source,model.target)
        to_goal=nx.single_source_dijkstra_path_length(g.reverse(copy=False),model.target)
        for node,value in to_goal.items():self.assertLessEqual(model.heuristic(node),value+1e-7)
        for a,b,d in g.edges(data=True):
            self.assertGreaterEqual(d['weight'],0)
            self.assertLessEqual(model.heuristic(a),d['weight']+model.heuristic(b)+1e-7)
        for method in ('astar','dijkstra'):
            for prune in (False,True):
                chain,meta=shortest_path(model.source,model.target,model.neighbours,model.heuristic,
                    {**Q,'search_method':method,'search_pruning':prune})
                self.assertIsNotNone(chain)
                self.assertAlmostEqual(meta['graph_cost'],expected,places=7)
                tube=fillet(model.vertices(chain),model.p)
                self.assertAlmostEqual(meta['graph_cost'],model.cost.candidate_cost(tube),places=7)

    def test_adaptive_graph_cost_and_heuristic_against_dijkstra(self):
        for evaluation in (None,{'profile':'material'},{'profile':'bends'},{'profile':'length_bends'},
                           {'profile':'shortest'},{'profile':'angles','large_c_deg':60}):
            p=fixture()
            if evaluation:p['evaluation']=evaluation
            self.check_model(AdaptiveTubeGraph(p,[[0,12,24,36,48],[0,12,24],[0]]))

    def test_lattice_graph_cost_and_heuristic_against_dijkstra(self):
        p=fixture();p['min_straight_mm']=5;p['end']=(30.,20.,0.)
        p['evaluation']={'profile':'angles','large_c_deg':60}
        self.check_model(LatticeGraph(p,[[0,0,0],[30,20,0]]))

    def test_spatial_state_planes_against_dijkstra(self):
        p=fixture();p['end']=(24.,24.,24.);p['end_direction']=(0.,0.,1.)
        p['evaluation']={'profile':'angles','large_b_deg':45,'large_c_deg':60}
        self.check_model(AdaptiveTubeGraph(p,[[0,12,24],[0,12,24],[0,12,24]]))

    def test_custom_turn_cost_is_not_silently_ignored(self):
        from planner import astar_path
        p=fixture();a={};b={}
        self.assertIsNotNone(astar_path(p,turn_cost=10,details=a)[0])
        self.assertIsNotNone(astar_path(p,turn_cost=50,details=b)[0])
        self.assertAlmostEqual(b['graph_cost']-a['graph_cost'],40.)

    def test_bound_skips_expensive_edges_without_changing_optimum(self):
        # A verified direct incumbent precedes costly losing branches.
        validations=[]
        def neighbours(node):
            if node==0:
                yield 1,2,None,None
                for n in range(2,20):yield n,10,None,lambda n=n:validations.append(n) or True
        off,baseline=shortest_path(0,1,neighbours,lambda _:0.,{**Q,'search_pruning':False})
        validations.clear()
        on,optimized=shortest_path(0,1,neighbours,lambda _:0.,Q)
        self.assertEqual(optimized['graph_cost'],baseline['graph_cost'])
        self.assertFalse(validations);self.assertEqual(optimized['bound_pruned_edges'],18)

    def test_rejected_goal_never_becomes_pruning_bound(self):
        edges={0:[(1,1),(2,2)],2:[(1,2)]}
        gen=lambda n:((b,w,None,None) for b,w in edges.get(n,[]))
        path,m=shortest_path(0,1,gen,lambda _:0.,Q,lambda chain:len(chain)>1)
        self.assertEqual(m['graph_cost'],4);self.assertEqual(m['rejected_goals'],1)

    def test_failed_work_counts_and_exhaustion_is_not_no_route(self):
        def gen(n):
            for i in range(1,30):yield i,1,None,lambda:False
        path,m=shortest_path(0,30,gen,lambda _:0.,{**Q,'max_search_work':5})
        self.assertIsNone(path);self.assertEqual(m['termination'],'work_budget_exhausted')
        self.assertEqual(m['rejected_edges'],5);self.assertEqual(m['discovered_states'],6)
        self.assertFalse(m['complete_search'])

    def test_incumbent_survives_work_budget(self):
        def gen(n):
            yield 1,2,None,None
            for i in range(2,30):yield i,1,None,lambda:False
        path,m=shortest_path(0,1,gen,lambda _:0.,{**Q,'max_search_work':4})
        self.assertIsNotNone(path);self.assertEqual(m['graph_cost'],2)
        self.assertEqual(m['termination'],'work_budget_exhausted')

class TubeCostTests(unittest.TestCase):
    def test_arc_adjusted_bound_is_exact_for_unobstructed_orthogonal_route(self):
        p=fixture();p['evaluation']={'profile':'length_bends'}
        vertices=[[0,0,0],[48,0,0],[48,24,0]]
        cost=TubeCost(p);tube=fillet(vertices,p)
        bound=cost.lower_bound(p['start'],0,2)
        self.assertAlmostEqual(bound,cost.candidate_cost(tube),places=10)
        self.assertGreater(bound,cost.length*math.dist(p['start'],p['end'])+cost.bends)
        p['evaluation']={'profile':'shortest'};cost=TubeCost(p)
        self.assertAlmostEqual(cost.lower_bound(p['start'],0,2),cost.length*math.dist(p['start'],p['end']))

    def test_axis_graph_cost_matches_current_common_evaluation(self):
        from evaluation import config, score, tube_metrics
        paths=[([[0,0,0],[36,0,0]],[1,0,0]),
               ([[0,0,0],[36,0,0],[36,24,0]],[0,1,0]),
               ([[0,0,0],[36,0,0],[36,24,0],[36,24,24]],[0,0,1])]
        for raw in ({'profile':'angles'}, {'profile':'balanced','large_c_deg':60,'large_b_deg':45},
                    {'profile':'length_bends'}):
            for vertices,end_direction in paths:
                with self.subTest(evaluation=raw,bends=len(vertices)-2):
                    p=fixture();p.update(end=vertices[-1],end_direction=end_direction,evaluation=raw,
                        search_reference=dict(length_mm=200,count_scale=4))
                    tube=fillet(vertices,p);cfg=config(raw);cost=TubeCost(p)
                    result=score(tube_metrics(tube,p,cfg),cfg,cost.ref)
                    fixed=sum(result['contributions'][key] for key in ('fittings','connections'))
                    self.assertAlmostEqual(cost.candidate_cost(tube),result['score']-fixed,places=10)
                    directions=[0,2,4][:len(vertices)-1];plane=cost.initial_plane;charged=0
                    for i,(before,after) in enumerate(zip(directions,directions[1:])):
                        plane,penalty=cost.turn(before,after,plane,i>0);charged+=penalty
                    self.assertAlmostEqual(charged+cost.length*tube['developed_length_mm'],result['score']-fixed,places=10)

    def test_spatial_roll_and_initial_roll_match_finished_ybc(self):
        p=fixture();p['end']=(36.,24.,24.);p['end_direction']=(0.,0.,1.)
        vertices=[[0,0,0],[36,0,0],[36,24,0],[36,24,24]]
        tube=fillet(vertices,p)
        for cfg in (None,{'profile':'angles','large_c_deg':60,'large_b_deg':45}):
            if cfg:p['evaluation']=cfg
            c=TubeCost(p);plane,first=c.turn(0,2,c.initial_plane,False);_,second=c.turn(2,4,plane,True)
            self.assertAlmostEqual(c.length*tube['developed_length_mm']+first+second,c.candidate_cost(tube))

    def test_cost_does_not_reward_negative_edges_under_zero_weights(self):
        p=fixture();p['evaluation']={'weights':dict(length=0,bends=0,fittings=1,connections=0,large_c=0,large_b=0)}
        self.assertEqual(TubeCost(p).length,0)
        g=AdaptiveTubeGraph(p,[[0,12,24,36,48],[0,12,24],[0]])
        path,m=shortest_path(g.source,g.target,g.neighbours,g.heuristic,Q)
        self.assertIsNotNone(path);self.assertEqual(m['graph_cost'],0)

    def test_options_validate_and_roundtrip(self):
        for patch_ in ({'search_method':'invalid'},{'search_pruning':1},{'max_search_work':2.5},{'max_search_work':-1}):
            with self.assertRaises(InputError):options({'planner_options':patch_})
        a,q=options({'planner_options':{'search_method':'dijkstra','search_pruning':False,'max_search_work':50}})
        self.assertEqual(options({'planner_options':q})[1],q)

    def test_search_diagnostics_and_no_machine_claim(self):
        r=solve({**EXAMPLES[0],'algorithm':'astar'})
        self.assertTrue(r['candidates']);self.assertFalse(r['machine_ready'])
        a=r['execution']['attempts'][0]
        self.assertIn('heap_pops',a);self.assertIn('graph_cost',a)
        self.assertAlmostEqual(a['graph_cost'],r['candidates'][0]['score'],places=6)

class EffortTests(unittest.TestCase):
    def fixture(self):
        raw=placement_fixture();raw['network_options'].update(layout_strategy='feedback',max_layouts=6)
        p,c=normalize(raw);layout=next(group_layouts(p['ports'],p,c,'A'))
        return LayoutSearch(p,c,[[layout]]),dict(combo=(layout,))

    def test_costly_failures_reduce_share_without_blacklisting(self):
        s,item=self.fixture();failure=dict(score=None,completed=0,work={'segment_collision_rejections':300})
        self.assertEqual(s.effort_factor(item),1)
        s.observe_effort(item,failure);self.assertEqual(s.effort_factor(item),1)
        s.observe_effort(item,failure);self.assertEqual(s.effort_factor(item),.75)
        for _ in range(10):s.observe_effort(item,failure)
        self.assertEqual(s.effort_factor(item),.5);self.assertIsNotNone(s.next())
        s.observe_effort(item,dict(score=.7,completed=3))
        self.assertEqual(s.effort_factor(item),1)
        s.p['network_options']['effort_policy']='fixed'
        s.observe_effort(item,failure);s.observe_effort(item,failure)
        self.assertEqual(s.effort_factor(item),1)

    def test_network_reference_replay_and_work_trace(self):
        from test_network import simple
        raw=simple();raw['algorithm']='templates'
        result=solve_network(raw);self.assertTrue(result['solutions'])
        p,_=normalize(result['input'])
        self.assertEqual(p['search_reference'],result['evaluation_reference'])
        self.assertTrue(verify_solution(copy.deepcopy(result['solutions'][0]),p))
        self.assertIn('segment_collision_queries',result['execution']['attempts'][0]['work'])
        self.assertFalse(result['machine_ready'])

if __name__=='__main__':unittest.main(verbosity=2)
