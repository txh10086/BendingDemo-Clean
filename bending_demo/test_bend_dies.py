"""Installed tooling is enforced through input, network, and final fillet paths."""
import copy,unittest
from planner import validate,fillet,InputError
from network_planner import solve_network,normalize,verify_solution
from bend_dies import PROFILE_ID

class BendDieTests(unittest.TestCase):
    def raw(self,d=8,r=25):
        return dict(start=[0,0,0],end=[200,200,0],start_direction=[1,0,0],end_direction=[0,1,0],
                    diameter_mm=d,wall_mm=1,radius_mm=r,min_straight_mm=20,clearance_mm=6,bend_die_profile=PROFILE_ID)

    def test_installed_diameters_generate_correct_actual_arc_radii(self):
        for d,r in ((8,25),(10,20),(12,40)):
            p=validate(self.raw(d,r));candidate=fillet([[0,0,0],[200,0,0],[200,200,0]],p)
            self.assertEqual([row['R_mm'] for row in candidate['rows'] if row['kind']=='BEND'],[r])
            self.assertEqual(p['bend_die_profile'],PROFILE_ID)

    def test_mismatched_unsupported_or_unknown_profile_is_rejected(self):
        for raw in (self.raw(8,20),self.raw(10,25),self.raw(12,25),self.raw(6,20),
                    {**self.raw(),'bend_die_profile':'unknown'}):
            with self.assertRaises(InputError):validate(raw)

    def test_final_validator_rechecks_mutated_profile_input(self):
        p=validate(self.raw());p['radius_mm']=30
        with self.assertRaises(InputError):fillet([[0,0,0],[200,0,0],[200,200,0]],p)

    def test_historical_unprofiled_radius_is_preserved(self):
        raw=self.raw(8,30);raw.pop('bend_die_profile');p=validate(raw)
        self.assertEqual(p['radius_mm'],30);self.assertNotIn('bend_die_profile',p)
        self.assertEqual(fillet([[0,0,0],[200,0,0],[200,200,0]],p)['rows'][0]['R_mm'],30)

    def test_network_profile_survives_normalization_and_solution_revalidation(self):
        raw=dict(ports=[dict(id='A',position=[0,0,0],axis=[0,0,1]),dict(id='B',position=[220,0,40],axis=[0,0,1])],
                 connections=[['A','B']],diameter_mm=10,radius_mm=20,min_straight_mm=20,clearance_mm=6,
                 algorithm='eit_star',bend_die_profile=PROFILE_ID,network_options=dict(time_limit_s=5,max_layouts=1))
        result=solve_network(raw);self.assertEqual(result['input']['bend_die_profile'],PROFILE_ID)
        self.assertTrue(verify_solution(copy.deepcopy(result['solutions'][0]),normalize(result['input'])[0]))
        with self.assertRaises(InputError):normalize({**raw,'radius_mm':25})

if __name__=='__main__':unittest.main()
