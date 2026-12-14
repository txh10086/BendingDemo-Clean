"""Template routes keep equipment-axis straights, including short branches."""
import copy,unittest
from unittest.mock import patch
from planner import solve,validate,template_paths,fillet,GeometryError,InputError
from actuator_networks import clean_examples
from network_planner import solve_network,normalize,verify_solution

def offset_task():
    return dict(start=[-34,-184,174],end=[0,-260,220],
        start_direction=[0,-1,0],end_direction=[0,-1,0],
        diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2,
        end_straight_mm=[25,25],algorithm='templates',
        planner_options=dict(time_limit_s=.3,attempts=1),evaluation=dict(profile='balanced'))

class ShortBranchTests(unittest.TestCase):
    def assert_orthogonal(self,candidate):
        for a,b in zip(candidate['vertices'],candidate['vertices'][1:]):
            self.assertEqual(sum(abs(x-y)>1e-7 for x,y in zip(a,b)),1)
        self.assertTrue(all(abs(abs(r['C_deg'])-90)<1e-6 for r in candidate['rows'][:-1]))

    def test_spatial_offset_uses_three_axial_bends_with_required_end_straights(self):
        raw=offset_task();result=solve(raw);best=result['candidates'][0]
        self.assertEqual(best['bend_count'],3)
        self.assertLess(best['developed_length_mm'],150)
        for c in result['candidates']:self.assert_orthogonal(c)
        self.assertGreaterEqual(min(best['rows'][0]['Y_mm'],best['rows'][-1]['Y_mm']),25)
        self.assertAlmostEqual(best['roundtrip_position_error_mm'],0)
        self.assertFalse(result['machine_ready'])

    def test_two_right_angle_offset_keeps_both_end_requirements(self):
        raw=offset_task();raw['end'][2]=raw['start'][2]
        p=validate(raw);found=[]
        for label,path in template_paths(p):
            if label!='轴向双90度偏置模板':continue
            c=fillet(path,p);found.append(c)
            self.assertEqual(c['bend_count'],2)
            self.assert_orthogonal(c)
            self.assertGreaterEqual(min(c['rows'][0]['Y_mm'],c['rows'][-1]['Y_mm']),25-1e-6)
        self.assertTrue(found)

    def test_shorter_template_still_respects_process_constraints(self):
        raw=offset_task();raw['min_straight_mm']=30;raw['radius_mm']=15
        result=solve(raw)
        for c in result['candidates']:
            self.assertTrue(all(row['Y_mm']>=30-1e-6 for row in c['rows']))
            fillet(c['vertices'],validate(raw))

    def test_actual_device_branch_and_whole_network_remain_valid(self):
        raw=copy.deepcopy(clean_examples()[0]);raw['algorithm']='templates'
        raw['locked_fittings']=[dict(id='T',kind='tee',group='SUPPLY',center=[0,-280,220],orientation=0)]
        for port in raw['ports']:port['adapter']='direct'
        raw['planner_options'].update(time_limit_s=.3,attempts=1)
        raw['network_options'].update(layout_strategy='baseline',max_layouts=1,beam_width=1,
            time_limit_s=8,stop_after_first_solution=True)
        result=solve_network(raw);self.assertTrue(result['solutions'])
        best=result['solutions'][0]
        branch=next(t for t in best['tubes'] if 'SV-P' in t['connection'])
        self.assertEqual(branch['bend_count'],3)
        self.assertLess(branch['developed_length_mm'],150)
        for c in best['tubes']:self.assert_orthogonal(c)
        self.assertTrue(verify_solution(copy.deepcopy(best),normalize(raw)[0]))

    def test_rotated_plane_double_90_is_rejected_even_with_no_regularity_weight(self):
        raw=offset_task();raw['evaluation']['regularity_weight']=0
        path=[raw['start'],[-34,-222,174],[0,-222,220],raw['end']]
        # Both bends are 90 degrees, but the middle straight is diagonal in X/Z.
        old=fillet(path,validate({**raw,'algorithm':'auto'}))
        self.assertEqual(old['bend_count'],2)
        self.assertTrue(all(abs(abs(r['C_deg'])-90)<1e-6 for r in old['rows'][:-1]))
        with self.assertRaises(GeometryError) as caught:fillet(path,validate(raw))
        self.assertEqual(caught.exception.code,'TEMPLATE_ORTHOGONAL')
        with patch('planner.template_paths',return_value=iter([('injected diagonal',path)])):
            result=solve(raw)
        self.assertFalse(result['candidates'])
        self.assertIn('TEMPLATE_ORTHOGONAL',result['rejections'])

    def test_diagonal_endpoint_tangents_report_template_limit(self):
        raw=offset_task();raw.update(start_direction=[1,1,0],end_direction=[1,1,0],end=[100,-50,174])
        result=solve(raw)
        self.assertFalse(result['candidates'])
        self.assertIn('TEMPLATE_DIRECTION',result['rejections'])
        self.assertFalse(result['execution']['fallback_used'])

    def test_other_algorithms_retain_freeform_short_branch_seeds(self):
        for algorithm in ('auto','slsqp'):
            with self.subTest(algorithm=algorithm):
                raw=offset_task();raw['algorithm']=algorithm
                best=solve(raw)['candidates'][0]
                self.assertEqual(best['bend_count'],2)
                self.assertLess(best['developed_length_mm'],120)

    def test_prescribed_and_saved_network_routes_cannot_bypass_template_contract(self):
        raw=offset_task();path=[raw['start'],[-34,-222,174],[0,-222,220],raw['end']]
        raw['centerline']=path
        with self.assertRaises(InputError):solve(raw)
        self.assertTrue(solve({**raw,'algorithm':'auto'})['candidates'])
        network={k:raw[k] for k in ('algorithm','diameter_mm','wall_mm','radius_mm','min_straight_mm','clearance_mm')}
        network['ports']=[dict(id='S',position=raw['start'],axis=[0,-1,0],min_straight_mm=25),
                          dict(id='E',position=raw['end'],axis=[0,1,0],min_straight_mm=25)]
        tube=fillet(path,validate({**raw,'algorithm':'auto'}));tube.update(id='P1',connection=['S','E'])
        solution=dict(fittings=[],connections=[['S','E']],tubes=[tube])
        self.assertTrue(verify_solution(copy.deepcopy(solution),normalize({**network,'algorithm':'auto'})[0]))
        with self.assertRaises(GeometryError) as caught:verify_solution(solution,normalize(network)[0])
        self.assertEqual(caught.exception.code,'TEMPLATE_ORTHOGONAL')

if __name__=='__main__':unittest.main()
