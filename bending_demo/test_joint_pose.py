"""Joint position/orientation proposals must reach a real lower-bend route."""
import copy,unittest
from unittest.mock import patch
from test_fitting_alignment import fixture
from layout_search import neighbours,simple_pair_score
from network_planner import normalize,solve_network,verify_solution
from fittings import fitting_layout_valid
from planner import InputError


class JointPoseTests(unittest.TestCase):
    def setup_case(self,shift=(0,0,0)):
        raw,_,_,combo=fixture(shift)
        raw['network_options']['joint_pose_search']=True
        raw['network_options']['mounting_zones'][0]['min'][2]=150+shift[2]
        p,c=normalize(raw)
        return raw,p,c,combo

    def test_joint_move_can_reach_off_grid_socket_with_rotated_branch(self):
        for shift in ((0,0,0),(13,7,11)):
            raw,p,c,combo=self.setup_case(shift)
            proposals=neighbours(combo,{'tubes':[]},p,c)
            joint=[v for v in proposals if v['action']=='joint_pose']
            expected=[a+b for a,b in zip([-34,-260,174],shift)]
            self.assertTrue(any(v['change']['after']['center']==expected and v['change']['after']['orientation']!=4 for v in joint))
            self.assertLessEqual(len(joint),6)
            self.assertTrue(all(fitting_layout_valid([f for l in v['combo'] for f in l['fittings']],p) for v in joint))

    def test_joint_neighbourhood_respects_locked_and_mounting_constraints(self):
        raw,p,c,combo=self.setup_case()
        p['network_options']['mounting_zones'][0]['min'][2]=200
        self.assertTrue(all(v['change']['after']['center'][2]>=200 for v in neighbours(combo,{'tubes':[]},p,c)))
        combo[0]['fittings'][0]['locked']=True
        self.assertEqual(neighbours(combo,{'tubes':[]},p,c),[])

    def test_real_network_joint_candidate_reduces_bends_and_length(self):
        raw,p,c,combo=self.setup_case()
        with patch('network_planner.group_layouts',return_value=iter(combo)):
            result=solve_network(raw)
        self.assertTrue(result['solutions'])
        first,best=result['initial_solution'],result['solutions'][0]
        self.assertEqual(first['metrics']['bend_count'],7)
        self.assertEqual(best['metrics']['bend_count'],4)
        self.assertLess(best['metrics']['length_mm'],633)
        self.assertTrue(verify_solution(copy.deepcopy(best),p))
        self.assertTrue(any(a['action']=='joint_pose' for a in result['execution']['attempts']))
        self.assertFalse(result['machine_ready'])

    def test_hint_never_calls_a_too_short_connection_straight(self):
        raw,p,c,combo=self.setup_case()
        a=dict(seat=[0,0,0],axis=[1,0,0],min_straight_mm=25)
        b=dict(seat=[20,0,0],axis=[-1,0,0],min_straight_mm=25)
        self.assertEqual(simple_pair_score(a,b,p),0)
        b['seat'][0]=25
        self.assertEqual(simple_pair_score(a,b,p),2)
        raw['network_options']['joint_pose_search']='yes'
        with self.assertRaises(InputError):normalize(raw)


if __name__=='__main__':unittest.main()
