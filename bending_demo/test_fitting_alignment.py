"""Exact socket alignment must be reachable without weakening manufacturing rules."""
import copy,unittest
from unittest.mock import patch
from fittings import instance,endpoint_map
from network_planner import normalize,solve_network,verify_solution
from layout_search import alignment_centers,neighbours,simple_connection_score,replace_fitting
from planner import fillet,GeometryError

def fixture(shift=(0,0,0)):
    def point(q):return [a+b for a,b in zip(q,shift)]
    raw=dict(algorithm='templates',diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2,
        ports=[dict(id='REG',group='G',position=point([-212,-149,232]),axis=[0,-1,0],min_straight_mm=25),
               dict(id='SV',group='G',position=point([-34,-184,174]),axis=[0,-1,0],min_straight_mm=25),
               dict(id='POS',group='G',position=point([128,-185,190]),axis=[0,-1,0],min_straight_mm=25)],
        planner_options=dict(seed=17,time_limit_s=.4,attempts=1),
        network_options=dict(layout_strategy='feedback',time_limit_s=5,max_layouts=2,beam_width=1,layout_step_mm=20,
            bounds=[point([-400,-500,0]),point([400,0,400])],
            mounting_zones=[dict(name='front',group='G',min=point([-100,-300,200]),max=point([100,-240,250]))]))
    p,c=normalize(raw)
    f=instance('tee','T',point([-20,-260,220]),4,c['tee'],'G')
    combo=(dict(fittings=[f],edges=[['REG','T/1'],['SV','T/2'],['POS','T/0']],layout_method='tee',topology_source='fixture',mounting_zone='front'),)
    return raw,p,c,combo

class FittingAlignmentTests(unittest.TestCase):
    def test_exact_planes_and_combined_move_survive_off_grid(self):
        for shift in ((0,0,0),(13,7,11)):
            with self.subTest(shift=shift):
                raw,p,c,combo=fixture(shift);f=combo[0]['fittings'][0]
                em=endpoint_map(p,combo[0]['fittings']);expected=tuple(a+b for a,b in zip([-34,-260,232],shift))
                self.assertIn(expected,alignment_centers(f,combo[0]['edges'],em))
                proposals=neighbours(combo,dict(tubes=[],failed_edges=[['SV','T/2']]),p,c)
                aligned=[v for v in proposals if v['action']=='align']
                self.assertLessEqual(len(aligned),6)
                self.assertEqual(tuple(aligned[0]['change']['after']['center']),expected)
                self.assertEqual(aligned[0]['alignment_gain'],2)

    def test_alignment_estimate_respects_endpoint_net_straight(self):
        raw,p,c,combo=fixture()
        left=replace_fitting(combo,'T',[-34,-260,220],4,p,c)
        both=replace_fitting(combo,'T',[-34,-260,232],4,p,c)
        self.assertEqual(simple_connection_score(left,p),0)
        self.assertEqual(simple_connection_score(both,p),2)
        geometry={**p,'start':[-34,-184,174],'end':[-34,-260,200],
            'start_direction':[0,-1,0],'end_direction':[0,0,1],'end_straight_mm':[25,25]}
        with self.assertRaises(GeometryError) as caught:
            fillet([geometry['start'],[-34,-260,174],geometry['end']],geometry)
        self.assertEqual(caught.exception.code,'SHORT_STRAIGHT')
        geometry['end']=[-34,-260,212]
        tube=fillet([geometry['start'],[-34,-260,174],geometry['end']],geometry)
        self.assertEqual(tube['bend_count'],1)
        self.assertAlmostEqual(tube['rows'][-1]['Y_mm'],33)

    def test_locked_and_installation_limits_still_apply(self):
        raw,p,c,combo=fixture();combo[0]['fittings'][0]['locked']=True
        self.assertEqual(neighbours(combo,dict(tubes=[]),p,c),[])
        combo[0]['fittings'][0]['locked']=False
        p['network_options']['mounting_zones'][0]['max'][2]=225
        proposals=neighbours(combo,dict(tubes=[]),p,c)
        self.assertFalse(any(v['action']=='align' and v['change']['after']['center'][2]>225 for v in proposals))

    def test_existing_network_loop_reduces_seven_bends_to_four(self):
        raw,p,c,combo=fixture()
        # Only the starting pose is fixed; alignment, routing and final checks run.
        with patch('network_planner.group_layouts',return_value=iter(combo)):
            result=solve_network(raw)
        self.assertTrue(result['solutions'])
        self.assertEqual(result['initial_solution']['metrics']['bend_count'],7)
        best=result['solutions'][0]
        self.assertEqual(best['metrics']['bend_count'],4)
        self.assertEqual(best['fittings'][0]['center'],[-34,-260,232])
        self.assertTrue(verify_solution(copy.deepcopy(best),p))
        self.assertTrue(any(a['action']=='align' for a in result['execution']['attempts']))
        for t in best['tubes']:
            self.assertTrue(all(abs(abs(r['C_deg'])-90)<1e-6 for r in t['rows'] if r['kind']=='BEND'))
        self.assertFalse(result['machine_ready'])

if __name__=='__main__':unittest.main(verbosity=2)
