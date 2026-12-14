"""Device elbow accounting and fitting orientation failure-repair regressions."""
import copy,time,unittest
from unittest.mock import patch
from evaluation import aggregate,config,score,frontier,scored_fitting_count
from network_planner import normalize,solve_network,verify_solution
from network_jobs import rerank_result
from test_assembly_planning import fixture
from planner import solve,EXAMPLES,fillet,validate
from fittings import ROTATIONS,mv

def downward_fixture(orientation=0):
    return dict(algorithm='templates',diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2,
        ports=[dict(id='S',group='G',position=[0,-100,-80],axis=[0,1,0]),
               dict(id='L',group='G',position=[-160,0,0],axis=[1,0,0]),
               dict(id='R',group='G',position=[160,0,0],axis=[-1,0,0])],
        obstacles=[dict(id='blocked-positive-y',min=[-12,50,-12],max=[12,65,12])],
        locked_fittings=[dict(id='T',kind='tee',center=[0,0,0],orientation=orientation,group='G')],
        planner_options=dict(time_limit_s=.4,attempts=1),
        network_options=dict(layout_strategy='baseline',time_limit_s=8,max_layouts=1,beam_width=1,allow_kinds=['tee']))

class FittingAccountingTests(unittest.TestCase):
    def test_mounted_device_elbows_remain_separate_bom_category(self):
        from fittings import instance,mounted_elbows,specs
        port=dict(id='S',group='G',position=[0,0,0],axis=[1,0,0],insertion_mm=0)
        fittings=[instance(k,k,[0,0,0]) for k in ('tee','elbow','union')]+[dict(kind='plug'),
                  next(mounted_elbows(port,specs()))]
        m=aggregate([],fittings,9,device_ports=[port])
        self.assertEqual((m['fitting_count'],m['routing_fitting_count'],m['port_elbow_count']),(5,4,1))
        self.assertEqual(m['connection_count'],9)

    def test_score_and_frontier_charge_all_physical_fittings(self):
        m=dict(length_mm=100,bend_count=2,fitting_count=1,connection_count=6,
               large_c_burden=0,large_b_burden=0,straight_margin_mm=0)
        adapter={**m,'fitting_count':2,'routing_fitting_count':1,'port_elbow_count':1}
        ref=dict(length_mm=100,count_scale=2)
        for profile in ('balanced','fittings'):
            c=config(dict(profile=profile))
            self.assertLess(score(m,c,ref)['contributions']['fittings'],score(adapter,c,ref)['contributions']['fittings'])
        self.assertEqual(scored_fitting_count(m),1)
        both=[dict(metrics=m),dict(metrics=adapter)]
        self.assertEqual(len(frontier(both)),1)
        additional={**adapter,'fitting_count':3,'routing_fitting_count':2}
        self.assertGreater(score(additional,config(),ref)['score'],score(adapter,config(),ref)['score'])

    def test_device_elbow_remains_in_bom_connections_and_reranking(self):
        raw=fixture();raw['ports'][0]['adapter']='required'
        result=solve_network(raw);self.assertTrue(result['solutions'])
        for s in result['solutions']:
            self.assertEqual(s['metrics']['fitting_count'],2)
            self.assertEqual(s['metrics']['routing_fitting_count'],1)
            self.assertEqual(s['metrics']['port_elbow_count'],1)
            self.assertEqual(s['metrics']['connection_count'],7)
            self.assertEqual(len(s['bom']),2)
            self.assertIn(['S','S-E/0'],s['mount_connections'])
            self.assertTrue(verify_solution(copy.deepcopy(s),normalize(raw)[0]))
        ranked=rerank_result(copy.deepcopy(result),dict(profile='fittings'))
        self.assertEqual(ranked['solutions'][0]['evaluation']['fitting_count_used'],2)
        self.assertFalse(ranked['machine_ready'])

class OrientationRepairTests(unittest.TestCase):
    def test_downward_tee_routes_when_original_socket_lead_is_blocked(self):
        horizontal=solve_network(downward_fixture(0))
        self.assertFalse(horizontal['solutions'])
        down=next(i for i,r in enumerate(ROTATIONS) if mv(r,[0,1,0])==[0,0,-1] and abs(mv(r,[1,0,0])[0])==1)
        raw=downward_fixture(down);vertical=solve_network(raw)
        self.assertTrue(vertical['solutions'])
        self.assertTrue(verify_solution(copy.deepcopy(vertical['solutions'][0]),normalize(raw)[0]))
        self.assertTrue(all(t['metrics']['min_clearance_mm'] is not None for t in vertical['solutions'][0]['tubes']))

    def test_pose_queue_keeps_downward_choice_at_same_center(self):
        from network_planner import build_assigned
        from layout_search import neighbours
        raw=downward_fixture();raw['locked_fittings']=[];p,c=normalize(raw)
        fits,edges=build_assigned(['tee'],[[0,0,0]],p['ports'],['S','L','R'],c,'G',environment_task=p,orientations=[0])
        combo=(dict(fittings=fits,edges=edges,layout_method='tee',topology_source='fixture'),)
        proposals=neighbours(combo,dict(tubes=[],score=None,repair_edges=[edges[0]],reference=p['search_reference']),p,c)
        rotations=[v for v in proposals if v['action'] in ('rotate','reassign')]
        self.assertGreater(len(rotations),2)
        self.assertTrue(any(tuple(f['ports'][2]['axis'])==(0,0,-1) and f['center']==[0,0,0]
                            for v in rotations for f in v['combo'][0]['fittings']))

    def test_feedback_completes_partial_and_selects_downward_tee(self):
        from fittings import instance
        raw=downward_fixture();raw['locked_fittings']=[]
        raw['network_options'].update(layout_strategy='feedback',max_layouts=12,time_limit_s=8,
            mounting_zones=[dict(name='fixed-center',group='G',min=[-.1,-.1,-.1],max=[.1,.1,.1])])
        p,c=normalize(raw)
        seed=dict(fittings=[instance('tee','T',[0,0,0],0,c['tee'],'G',False)],
            edges=[['L','T/0'],['R','T/1'],['S','T/2']],layout_method='tee',topology_source='regression')
        # Hold only the initial pose fixed. Repair, routing and validation are real.
        with patch('network_planner.group_layouts',return_value=iter([seed])):
            result=solve_network(raw)
        first=result['execution']['attempts'][0]
        self.assertEqual((first['outcome'],first['completed_pipes']),('partial',2))
        best=result['solutions'][0]
        self.assertEqual(best['fittings'][0]['ports'][2]['axis'],[0,0,-1])
        self.assertEqual(best['layout_search']['action'],'rotate')
        self.assertTrue(verify_solution(copy.deepcopy(best),p))

    def test_timed_partial_gets_bounded_continuation_between_seeds(self):
        from network_planner import group_layouts
        from layout_search import LayoutSearch,replace_fitting,signature
        from test_layout_feedback import placement_fixture
        p,c=normalize(placement_fixture());p['network_options'].update(layout_strategy='feedback',max_layouts=12)
        base=next(group_layouts(p['ports'],p,c,'A'));first=(base,);f=base['fittings'][0]
        second=replace_fitting(first,f['id'],[0,80,0],0,p,c)
        self.assertIsNotNone(second)
        search=LayoutSearch(p,c,[[base,second[0]]]);item=search.next()
        m=dict(length_mm=20,bend_count=0,fitting_count=0,connection_count=2,large_c_burden=0,large_b_burden=0)
        obs=dict(tubes=[dict(connection=base['edges'][0],metrics=m)],score=None,completed=1,
                 repair_edges=base['edges'][1:],reference=p['search_reference'],layout_budget_exhausted=True)
        search.observe(item,obs);search.observe(item,obs)
        self.assertEqual(sum(v['action']=='resume' for v in search.pending),1)
        self.assertEqual(search.next()['action'],'seed')
        resumed=search.next();self.assertEqual(resumed['action'],'resume')
        self.assertEqual(signature(resumed['combo']),signature(item['combo']))
        search.observe(resumed,obs)
        self.assertFalse(any(v['action']=='resume' for v in search.pending))
        self.assertLessEqual(len(search.pending),64)

    def test_proxy_exempts_only_legal_socket_contact(self):
        from layout_search import _cost
        p,c=normalize(fixture());outlet=p['ports'][0];target=p['ports'][1]
        legal=_cost(outlet,target,p)
        blocked=copy.deepcopy(p);blocked['obstacles'][0]['id']='unrelated/body'
        self.assertGreater(_cost(outlet,target,blocked)-legal,99999)

class TemplateBudgetTests(unittest.TestCase):
    def test_time_limit_returns_already_valid_candidate(self):
        p=validate(EXAMPLES[0]);path=[p['start'],(p['end'][0],p['start'][1],p['start'][2]),p['end']]
        fillet(path,p)
        def templates(_):
            yield 'first',path
            time.sleep(.12)
            yield 'late',path
        with patch('planner.template_paths',templates):
            r=solve({**EXAMPLES[0],'algorithm':'templates','planner_options':{'time_limit_s':.1}})
        self.assertTrue(r['candidates'])
        self.assertEqual(r['execution']['attempts'][0]['termination'],'budget_exhausted')
        self.assertFalse(r['execution']['attempts'][0]['complete_enumeration'])
        self.assertFalse(r['machine_ready'])

if __name__=='__main__':unittest.main()
