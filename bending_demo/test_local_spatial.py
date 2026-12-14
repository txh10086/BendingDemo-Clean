"""Local relief remains bounded and passes the complete manufacturing check."""
import copy,json,unittest
from pathlib import Path
from unittest.mock import patch
from planner import validate,fillet,solve,GeometryError,InputError,axis_aligned_path
from local_spatial import variants,improves,span_limit


def task():
    return dict(start=[128,-185,190],end=[-14,-260,174],start_direction=[0,-1,0],end_direction=[-1,0,0],
        diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2,
        end_straight_mm=[25,25],algorithm='templates',routing_style='equipment_axes_90deg',
        local_spatial_bends=True,planner_options=dict(time_limit_s=.5,attempts=1))


PATH=[[128,-185,190],[128,-260,190],[128,-260,174],[-14,-260,174]]


class LocalSpatialTests(unittest.TestCase):
    def test_screenshot_corner_relief_is_bounded_and_keeps_both_seat_tangents(self):
        p=validate(task());original=fillet(PATH,p);good=[]
        for path in variants(PATH,p):
            try:candidate=fillet(path,p)
            except GeometryError:continue
            if improves(original,candidate):good.append(candidate)
        self.assertTrue(good)
        best=min(good,key=lambda c:c['developed_length_mm'])
        self.assertEqual(best['bend_count'],2)
        self.assertLess(best['developed_length_mm'],original['developed_length_mm'])
        self.assertLess(sum(abs(row['C_deg']) for row in best['rows']),180)
        self.assertLess(best['roundtrip_position_error_mm'],1e-6)
        self.assertGreaterEqual(min(best['rows'][0]['Y_mm'],best['rows'][-1]['Y_mm']),25)
        self.assertLessEqual(max(best['local_spatial_transition']['span_mm']),span_limit(p))
        self.assertTrue(axis_aligned_path(best['vertices'][:2]))
        self.assertTrue(axis_aligned_path(best['vertices'][-2:]))
        with self.assertRaises(GeometryError):fillet(best['vertices'],validate({**task(),'local_spatial_bends':False}))

    def test_three_nearby_axial_bends_can_reduce_to_two_actual_bends(self):
        raw=task();raw.update(start=[0,0,0],end=[80,12,16],start_direction=[1,0,0],end_direction=[1,0,0])
        p=validate(raw);path=[[0,0,0],[40,0,0],[40,12,0],[40,12,16],[80,12,16]]
        original=fillet(path,p);found=[]
        for points in variants(path,p):
            try:c=fillet(points,p)
            except GeometryError:continue
            if improves(original,c):found.append(c)
        self.assertTrue(any(c['bend_count']==2 for c in found))

    def test_long_or_adjacent_diagonals_cannot_bypass_axial_contract(self):
        p=validate(task())
        for path in (
            [PATH[0],[128,-220,190],[20,-260,174],PATH[-1]],
            [[128,-185,190],[128,-220,190],[120,-230,180],[90,-250,174],[-14,-250,174],PATH[-1]],
        ):
            with self.assertRaises(GeometryError) as caught:fillet(path,p)
            self.assertEqual(caught.exception.code,'LOCAL_SPATIAL_LIMIT')

    def test_separate_groups_include_screenshot_28mm_offset_in_shared_solver(self):
        raw={**task(),'end':[-14,-280,174],'planner_options':dict(time_limit_s=2,attempts=1)}
        path=[[128,-185,190],[128,-224,190],[128,-224,162],[128,-280,162],[128,-280,174],[-14,-280,174]]
        with patch('planner.template_paths',return_value=iter([('screenshot',path)])):
            result=solve(raw)
        both=[c for c in result['candidates'] if c.get('local_spatial_transition',{}).get('transition_count')==2]
        self.assertTrue(both,'Both independent small-bend groups must be simplified')
        best=min(both,key=lambda c:c['developed_length_mm'])
        self.assertEqual(best['bend_count'],4)
        self.assertLess(max(abs(row['C_deg']) for row in best['rows'][:2]),90)
        self.assertLess(best['developed_length_mm'],fillet(path,validate(raw))['developed_length_mm'])
        self.assertGreaterEqual(best['rows'][0]['Y_mm'],25)
        self.assertGreaterEqual(best['rows'][-1]['Y_mm'],25)
        self.assertLess(best['roundtrip_position_error_mm'],1e-6)
        with self.assertRaises(GeometryError):fillet(best['vertices'],validate({**raw,'local_spatial_bends':False}))

    def test_coplanar_three_bends_can_be_one_actual_arc(self):
        raw={**task(),'start':[0,0,0],'end':[48,80,0],
             'start_direction':[1,0,0],'end_direction':[0,1,0],
             'planner_options':dict(time_limit_s=1,attempts=1)}
        path=[[0,0,0],[60,0,0],[60,12,0],[48,12,0],[48,80,0]]
        p=validate(raw);self.assertEqual(fillet(path,p)['bend_count'],3)
        with patch('planner.template_paths',return_value=iter([('one-arc',path)])):
            result=solve(raw)
        best=result['candidates'][0]
        self.assertEqual(best['bend_count'],1)
        self.assertEqual(sum(row['kind']=='BEND' for row in best['rows']),1)
        self.assertTrue(axis_aligned_path(best['vertices']))
        self.assertLess(best['roundtrip_position_error_mm'],1e-6)

    def test_multiple_short_transitions_still_check_the_second_group_collision(self):
        raw={**task(),'end':[-14,-280,174]};p=validate(raw)
        path=[[128,-185,190],[128,-217,190],[128,-241,162],[128,-268,162],[116,-280,174],[-14,-280,174]]
        candidate=fillet(path,p)
        self.assertEqual(candidate['local_spatial_transition']['transition_count'],2)
        box={'min':[120,-276,166],'max':[124,-272,170]}
        with self.assertRaises(GeometryError) as caught:fillet(path,{**p,'obstacles':[box]})
        self.assertEqual(caught.exception.code,'OBSTACLE_COLLISION')
        too_wide=[[128,-185,190],[128,-217,190],[128,-253,162],[128,-268,162],[116,-280,174],[-14,-280,174]]
        with self.assertRaises(GeometryError) as caught:fillet(too_wide,p)
        self.assertEqual(caught.exception.code,'LOCAL_SPATIAL_LIMIT')

    def test_relief_does_not_bypass_obstacles_machine_limits_or_end_straights(self):
        p=validate(task());good=[]
        for points in variants(PATH,p):
            try:c=fillet(points,p)
            except GeometryError:continue
            if improves(fillet(PATH,p),c):good.append(c)
        c=min(good,key=lambda c:c['developed_length_mm']);path=c['vertices']
        i=c['local_spatial_transition']['segment_index'];middle=[(a+b)/2 for a,b in zip(path[i],path[i+1])]
        box={'min':[v-2 for v in middle],'max':[v+2 for v in middle]}
        with self.assertRaises(GeometryError):fillet(path,{**p,'obstacles':[box]})
        with self.assertRaises(GeometryError):fillet(path,{**p,'end_straight_mm':[100,100]})
        with self.assertRaises(GeometryError):fillet(path,{**p,'machine_limits':{'max_bend_deg':10}})

    def test_shared_entry_generates_relief_and_retains_strict_candidates(self):
        with patch('planner.template_paths',return_value=iter([('fixture',PATH)])):
            result=solve(task())
        self.assertTrue(any('local_spatial_transition' in c for c in result['candidates']))
        self.assertTrue(any(axis_aligned_path(c['vertices']) for c in result['candidates']))
        strict=task();strict.pop('local_spatial_bends')
        with patch('planner.template_paths',return_value=iter([('fixture',PATH)])):
            old=solve(strict)
        self.assertTrue(all(axis_aligned_path(c['vertices']) for c in old['candidates']))

    def test_permission_is_typed_and_scoped_to_axial_routing(self):
        for update in ({'local_spatial_bends':'true'},{'routing_style':'algorithm_default'}):
            with self.assertRaises(InputError):validate({**task(),**update})
        legacy=task();legacy.pop('local_spatial_bends')
        self.assertNotIn('local_spatial_bends',validate(legacy))

    def test_prescribed_centerline_is_validated_without_automatic_rewriting(self):
        raw={**task(),'algorithm':'auto','centerline':PATH}
        result=solve(raw)
        self.assertEqual(len(result['candidates']),1)
        self.assertEqual(result['candidates'][0]['vertices'],[tuple(p) for p in PATH])
        self.assertEqual(result['execution']['actual_algorithm'],'prescribed_centerline')

    def test_native_spatial_seed_cannot_split_one_axial_corner(self):
        from planner import EXAMPLES
        raw={**copy.deepcopy(EXAMPLES[0]),'algorithm':'auto','routing_style':'equipment_axes_90deg',
             'local_spatial_bends':True,'planner_options':dict(time_limit_s=.5,attempts=1)}
        result=solve(raw)
        best=result['candidates'][0]
        self.assertEqual(best['bend_count'],1)
        self.assertTrue(axis_aligned_path(best['vertices']))
        self.assertIn('LOCAL_SPATIAL_SEED',result['rejections'])

    def test_network_propagates_permission_and_rechecks_saved_geometry(self):
        from network_planner import normalize,solve_network,verify_solution
        raw={k:v for k,v in task().items() if k not in ('start','end','start_direction','end_direction','end_straight_mm')}
        raw['ports']=[dict(id='S',position=task()['start'],axis=[0,-1,0],min_straight_mm=25),
                      dict(id='E',position=task()['end'],axis=[1,0,0],min_straight_mm=25)]
        raw['network_options']=dict(time_limit_s=3,max_layouts=1,beam_width=1,stop_after_first_solution=True)
        result=solve_network(raw)
        self.assertTrue(result['solutions'])
        solution=result['solutions'][0]
        self.assertTrue(any('local_spatial_transition' in t for t in solution['tubes']))
        self.assertIn('equipment_axes_with_local_spatial_bends',solution['checks'])
        self.assertNotIn('equipment_axes_90deg',solution['checks'])
        self.assertTrue(verify_solution(copy.deepcopy(solution),normalize(raw)[0]))
        with self.assertRaises(GeometryError):verify_solution(copy.deepcopy(solution),normalize({**raw,'local_spatial_bends':False})[0])


if __name__=='__main__':unittest.main(verbosity=2)
