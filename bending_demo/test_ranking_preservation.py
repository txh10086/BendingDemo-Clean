"""Preference calibration on real alternatives and continuous physical metrics."""
import copy,json,unittest
from pathlib import Path
from evaluation import config,score,rank,frontier,tube_metrics,compact_metrics
from network_planner import normalize,verify_solution,network_metrics

def fixture():
    raw=json.loads((Path(__file__).parent/'experiment_fixtures/ranking_routes.json').read_text('utf-8'))
    p,_=normalize(raw['input'])
    return p,raw

class RankingPreservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p,cls.raw=fixture()
        cls.items=copy.deepcopy(cls.raw['solutions'])
        for s in cls.items:
            verify_solution(s,cls.p)
            s['metrics']=network_metrics(s['tubes'],s['fittings'],cls.p)

    def test_same_pose_compact_candidate_is_preferred_and_original_is_unchanged(self):
        before=copy.deepcopy(self.raw)
        ordered=rank(copy.deepcopy(self.items),self.p['evaluation'],self.p['search_reference'])
        self.assertEqual(ordered[0]['id'],'N08')
        self.assertEqual(self.raw,before)
        self.assertEqual(ordered[0]['evaluation']['score_version'],'quality/2.4')
        self.assertLess(ordered[0]['metrics']['length_mm'],ordered[1]['metrics']['length_mm'])
        self.assertGreater(ordered[0]['metrics']['bend_count'],ordered[1]['metrics']['bend_count'])

    def test_bend_equivalent_uses_radius_and_straight_not_number_of_other_ports(self):
        cfg=self.p['evaluation'];r=self.p['search_reference']
        a=copy.deepcopy(self.items[0]['metrics']);b={**a,'bend_count':a['bend_count']+1,'bend_effort_mm':a['bend_effort_mm']+12}
        for n in (1,4,20):
            delta=score(b,cfg,{**r,'count_scale':n})['contributions']['bends']-score(a,cfg,{**r,'count_scale':n})['contributions']['bends']
            length_unit=cfg['weights']['length']*(1-cfg['compactness_weight'])/r['length_mm']
            self.assertAlmostEqual(delta/length_unit,12*.25/.35,places=9)

    def test_b_threshold_is_continuous_and_first_loading_angle_is_excluded(self):
        t=copy.deepcopy(self.raw['manual']['tubes'][0])
        rows=[row for row in t['rows'] if row['kind']=='BEND']
        self.assertGreaterEqual(len(rows),2)
        for row in rows:row['B_deg']=0
        vals=[]
        for b in (59.99999,60,60.00001,90,120):
            rows[0]['B_deg']=179;rows[1]['B_deg']=b
            vals.append(tube_metrics(t,self.p)['large_b_continuous_burden'])
        self.assertEqual(vals[:2],[0,0]);self.assertLess(vals[2],1e-10)
        self.assertEqual(vals[3:], [.25,1.])

    def test_sharp_penalty_strength_and_explicit_weights_are_preserved(self):
        m=self.items[0]['metrics'];cfg=self.p['evaluation'];before=copy.deepcopy(cfg)
        a=score(m,cfg,self.p['search_reference'])
        self.assertAlmostEqual(a['contributions']['sharp_bends'],m['sharp_bend_burden']/4*.25*.8)
        self.assertEqual(cfg,before)
        pure=config({'profile':'shortest'})
        alternate={**m,'bend_effort_mm':10000,'large_b_continuous_burden':200,'sharp_bend_burden':30,'local_detour_burden':50}
        self.assertEqual(score(m,pure,self.p['search_reference'])['score'],score(alternate,pure,self.p['search_reference'])['score'])

    def test_local_excursion_is_soft_endpoint_relative_and_candidate_independent(self):
        p={**self.p,'equipment_reference':dict(boxes=[dict(min=[-100,-10,-10],max=[100,0,10])],min=[-100,-10,-10],max=[100,0,10],scale_mm=25)}
        a=dict(points=[[-50,10,0],[0,20,0],[50,10,0]])
        b=dict(points=[[-50,10,0],[0,70,0],[50,10,0]])
        self.assertLess(compact_metrics(a,p)['local_detour_mm'],compact_metrics(b,p)['local_detour_mm'])
        # An elevated endpoint corridor is not treated as a free-to-remove loop.
        high=dict(points=[[-50,70,0],[0,70,0],[50,70,0]])
        self.assertEqual(compact_metrics(high,p)['local_detour_mm'],0)
        self.assertEqual(compact_metrics(b,{**p,'equipment_reference':None})['local_detour_burden'],0)

    def test_total_compactness_influence_is_bounded(self):
        m=self.items[0]['metrics'];cfg=self.p['evaluation'];r=self.p['search_reference']
        a=score({**m,'compactness_burden':1e9,'local_detour_burden':1e9},cfg,r)
        self.assertLess(a['contributions']['compactness']+a['contributions']['local_detour'],.2)
        zero={**cfg,'compactness_weight':0}
        self.assertEqual(score(m,zero,r)['score'],score({**m,'local_detour_burden':1e9},zero,r)['score'])

    def test_legacy_metrics_keep_labelled_fallback(self):
        m={k:v for k,v in self.items[0]['metrics'].items() if k not in ('bend_effort_mm','large_b_continuous_burden','local_detour_burden')}
        s=score(m,self.p['evaluation'],self.p['search_reference'])
        self.assertEqual(s['bend_cost_policy'],'legacy_count/1.0')
        self.assertEqual(s['b_angle_cost_policy'],'legacy_threshold_burden/1.0')
        self.assertEqual(s['local_detour_policy'],'not_provided')

    def test_current_pareto_uses_continuous_b_instead_of_the_old_threshold_jump(self):
        base=self.items[0]['metrics']
        mild=dict(id='two_small_excesses',metrics={**base,'large_b_burden':2.03,'large_b_continuous_burden':.0005})
        steep=dict(id='one_large_excess',metrics={**base,'large_b_burden':1.5,'large_b_continuous_burden':.25})
        self.assertEqual([s['id'] for s in frontier([mild,steep])],['two_small_excesses'])

    def test_json_restored_scoring_reuses_solids_without_changing_scores_or_input(self):
        from unittest.mock import patch
        from solid_geometry import NativeSolid,freeze
        from network_jobs import rerank_result
        from network_planner import digest
        p=copy.deepcopy(self.p);solution=copy.deepcopy(self.items[0])
        # Use a fixed verified route rather than a fresh wall-clock-limited solve.
        # The solid has exactly the same physical box as its original obstacle.
        for f in solution['fittings']:
            for o in f['obstacles']:
                o['geometry']=freeze(dict(type='box',min=o['min'],max=o['max']))
        base=dict(input=p,solutions=[solution],initial_solution=None,
                  input_sha256=digest(p),evaluation_reference=p['search_reference'])
        restored=json.loads(json.dumps(base))
        expected=rerank_result(copy.deepcopy(base),p['evaluation'])
        before=json.dumps(restored['input'],sort_keys=True)
        with patch('solid_geometry.NativeSolid',wraps=NativeSolid) as build:
            actual=rerank_result(restored,p['evaluation']);builds=build.call_count
            self.assertGreater(builds,0)
            again=rerank_result(restored,p['evaluation'])
            self.assertEqual(build.call_count,builds)
        self.assertEqual(json.dumps(actual['input'],sort_keys=True),before)
        self.assertEqual(actual['input_sha256'],expected['input_sha256'])
        self.assertEqual(again['solutions'][0]['metrics'],expected['solutions'][0]['metrics'])
        self.assertEqual(again['solutions'][0]['evaluation'],expected['solutions'][0]['evaluation'])

if __name__=='__main__':unittest.main()
