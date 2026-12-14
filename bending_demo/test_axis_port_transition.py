"""Inclined physical sockets remain fixed while the trunk stays on scene XYZ."""
import copy,json,threading,unittest
from unittest.mock import patch
from planner import validate,fillet,axis_aligned_path,unit,sub,dot,GeometryError
from axis_port_transition import search,trunk_context,needed
from local_spatial import inspect
from planning_control import scope,SearchStopped
from network_planner import solve_network,normalize,verify_solution

def task():
    return dict(ports=[dict(id='A',position=[0,0,0],axis=[.1,0,1]),
                       dict(id='B',position=[220,150,40],axis=[0,.15,1])],connections=[['A','B']],
        diameter_mm=8,wall_mm=1,radius_mm=25,min_straight_mm=20,clearance_mm=6,
        algorithm='astar',routing_style='equipment_axes_90deg',local_spatial_bends=True,
        planner_options=dict(time_limit_s=1.5,max_iterations=24000),
        network_options=dict(time_limit_s=10,max_layouts=1,layout_strategy='feedback'))

def physical():
    p=validate(dict(start=[0,0,0],end=[220,150,40],start_direction=[.1,0,1],end_direction=[0,-.15,-1],
        diameter_mm=8,wall_mm=1,radius_mm=25,min_straight_mm=20,end_straight_mm=[25,25],clearance_mm=6,
        algorithm='astar',routing_style='equipment_axes_90deg',local_spatial_bends=True,
        planner_options=dict(time_limit_s=1.5,max_iterations=24000)))
    p.update(algorithm='astar',planner_options=dict(time_limit_s=1.5,max_iterations=24000,max_search_work=0))
    return p

class AxisPortTransitionTests(unittest.TestCase):
    def test_complete_network_keeps_fixed_poses_radius_and_axial_trunk(self):
        raw=task();original=copy.deepcopy(raw);result=solve_network(raw)
        self.assertTrue(result['solutions']);self.assertEqual(raw,original)
        self.assertTrue(verify_solution(copy.deepcopy(result['solutions'][0]),normalize(raw)[0]))
        tube=result['solutions'][0]['tubes'][0];points=tube['vertices']
        self.assertTrue(axis_aligned_path(points[1:-1]))
        self.assertAlmostEqual(dot(unit(sub(points[1],points[0])),unit(raw['ports'][0]['axis'])),1)
        self.assertAlmostEqual(dot(unit(sub(points[-2],points[-1])),unit(raw['ports'][1]['axis'])),1)
        self.assertTrue(all(r['R_mm']==25 for r in tube['rows'] if r['kind']=='BEND'))
        self.assertEqual(tube['local_spatial_transition']['transition_count'],2)
        self.assertTrue(all(t['kind']=='inclined_port' for t in tube['local_spatial_transition']['transitions']))
        restored=json.loads(json.dumps(result));self.assertTrue(verify_solution(restored['solutions'][0],normalize(restored['input'])[0]))

    def test_strict_mode_returns_explicit_failure_without_moving_ports(self):
        raw=task();raw['local_spatial_bends']=False
        result=solve_network(raw);self.assertFalse(result['solutions'])
        self.assertIn('INCLINED_PORT_REQUIRES_LOCAL_TRANSITION',json.dumps(result['execution']))

    def test_axial_ports_do_not_enter_transition_path(self):
        p=physical();p.update(start_direction=[0,0,1],end_direction=[0,0,-1])
        self.assertFalse(needed(p))
        candidates,receipt=search(p,p['planner_options'],solve_core=lambda *a,**k:None)
        self.assertFalse(candidates);self.assertEqual(receipt['checks'],0)

    def test_long_adjacent_or_all_diagonal_segments_are_rejected(self):
        p=physical()
        for points in ([[0,0,0],[40,0,400],[200,0,400],[220,150,40]],
                       [[0,0,0],[2,0,20],[12,5,40],[220,150,40]],[[0,0,0],[220,150,40]]):
            with self.assertRaises(GeometryError):inspect(points,p)

    def test_template_fallback_never_calls_astar_and_combined_budget_is_bounded(self):
        p=physical();p['algorithm']='templates';options={**p['planner_options'],'max_iterations':100,'max_search_work':60}
        calls=[]
        def backend(raw,**kwargs):
            calls.append(raw);return dict(candidates=[],execution={})
        with patch('axis_geometry.proposals',return_value=iter(())):
            candidates,receipt=search(p,options,solve_core=backend)
        self.assertTrue(calls);self.assertFalse(candidates)
        self.assertTrue(all(c['algorithm']=='templates' for c in calls))
        self.assertLessEqual(receipt['construction_units']+receipt['backend_iterations_reserved'],100)
        self.assertLessEqual(receipt['construction_units']+receipt['backend_work_reserved'],60)

    def test_tiny_work_limit_stops_and_cancellation_propagates(self):
        p=physical();options={**p['planner_options'],'max_search_work':1}
        result,receipt=search(p,options,solve_core=lambda *a,**k:self.fail('budget already exhausted'))
        self.assertFalse(result);self.assertLessEqual(receipt['construction_units'],1)
        cancelled=threading.Event();cancelled.set()
        with scope(cancelled),self.assertRaises(SearchStopped):search(p,p['planner_options'],solve_core=lambda *a,**k:None)

    def test_core_reserve_pays_one_port_arc_trim_and_keeps_original_minimum(self):
        p=physical();core,leads=trunk_context(p,(0,0))
        for index,lead in enumerate(leads):
            self.assertAlmostEqual(lead['corner_distance_mm']-lead['arc_trim_mm'],25.00001)
            self.assertAlmostEqual(core['end_straight_mm'][index]-lead['arc_trim_mm'],20.00001)

if __name__=='__main__':unittest.main()
