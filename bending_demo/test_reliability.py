"""Regressions from R5/diameter8 network failures, not search score snapshots."""
import copy,math,unittest
from unittest.mock import patch
from planner import validate,fillet,GeometryError,unit,sub,rotate,add

def task_for(vertices,diameter=8,radius=5):
    return validate(dict(start=vertices[0],end=vertices[-1],
        start_direction=unit(sub(vertices[1],vertices[0])),end_direction=unit(sub(vertices[-1],vertices[-2])),
        diameter_mm=diameter,wall_mm=1,radius_mm=radius,min_straight_mm=2,clearance_mm=2,obstacles=[]))

class TubeSelfContactTests(unittest.TestCase):
    def test_single_tight_bend_is_an_embedded_torus_section(self):
        for deg in (90,100,110,120,135,150,170):
            a=math.radians(deg);v=[[0,0,0],[300,0,0],[300+300*math.cos(a),300*math.sin(a),0]]
            with self.subTest(angle=deg):
                c=fillet(v,task_for(v))
                self.assertEqual(c['bend_count'],1)
                self.assertAlmostEqual(abs(c['rows'][0]['C_deg']),deg)
                self.assertAlmostEqual(c['developed_length_mm'],600-10*math.tan(a/2)+5*a)

    def test_tight_bend_remains_valid_after_rigid_rotation(self):
        a=math.radians(135);v=[[0,0,0],[100,0,0],[100+100*math.cos(a),100*math.sin(a),0]]
        axis=unit([1,2,3]);v=[add(rotate(x,axis,.72),[31,-41,55]) for x in v]
        self.assertEqual(fillet(v,task_for(v))['bend_count'],1)

    def test_remote_crossing_and_parallel_overlap_still_rejected(self):
        cases=[[[0,0,0],[100,0,0],[100,80,0],[60,80,0],[60,-50,0]],
               [[0,0,0],[100,0,0],[100,80,0],[-30,80,0],[-30,6,0],[80,6,0]]]
        for v in cases:
            with self.subTest(v=v),self.assertRaisesRegex(GeometryError,'自干涉'):
                fillet(v,task_for(v))

    def test_remote_parallel_sections_with_clear_gap_remain_valid(self):
        v=[[0,0,0],[100,0,0],[100,80,0],[-30,80,0],[-30,12,0],[80,12,0]]
        self.assertEqual(fillet(v,task_for(v))['bend_count'],4)

    def test_tight_bend_still_checks_device_obstacles(self):
        a=math.radians(120);v=[[0,0,0],[100,0,0],[50,100*math.sin(a),0]]
        p=task_for(v);trim=5*math.tan(a/2);cx=100-trim
        # Point on the outside half of the arc, away from its theoretical vertex.
        x,y=cx+5*math.sin(a/2),5-5*math.cos(a/2)
        p['obstacles']=[dict(id='arc-obstruction',min=[x-.1,y-.1,-.1],max=[x+.1,y+.1,.1])]
        with self.assertRaisesRegex(GeometryError,'障碍物'):fillet(v,p)

class PlacementEvidenceTests(unittest.TestCase):
    def test_position_comparison_counts_depth_axis_and_type_changes(self):
        from layout_search import placement_comparison
        def f(id_,kind,center):return dict(id=id_,kind=kind,center=center,orientation=0,group='G',locked=False)
        a=dict(id='before',fittings=[f('T','tee',[0,0,0]),f('X','cross',[100,0,0])],
            metrics=dict(length_mm=600,bend_count=4,fitting_count=2,connection_count=8),evaluation=dict(score=2))
        b=copy.deepcopy(a);b['id']='after';b['fittings'][0]['center']=[0,40,0];b['fittings'][0]['orientation']=1
        b['fittings'][1]['kind']='tee';b['metrics']['length_mm']=550;b['evaluation']['score']=1.5
        r=placement_comparison(a,b)
        self.assertEqual(r['moved_count'],1);self.assertEqual(r['score_improvement_pct'],25)
        t=next(x for x in r['fittings'] if x['id']=='T');self.assertEqual(t['delta_mm'],[0,40,0]);self.assertEqual(t['distance_mm'],40)
        self.assertTrue(t['orientation_changed']);self.assertEqual(next(x for x in r['fittings'] if x['id']=='X')['status'],'replaced')
        self.assertEqual(a['fittings'][0]['center'],[0,0,0])

    def test_failed_local_proposals_do_not_displace_first_feasible_seed_search(self):
        from test_layout_feedback import placement_fixture
        from network_planner import normalize,group_layouts
        from layout_search import LayoutSearch,signature,replace_fitting
        p,c=normalize(placement_fixture());p['network_options']['layout_strategy']='feedback'
        first=(next(group_layouts(p['ports'],p,c,'A')),);f=first[0]['fittings'][0]
        second=replace_fitting(first,f['id'],[0,80,0],0,p,c)
        search=LayoutSearch(p,c,[[first[0],second[0]]]);item=search.next()
        with patch('layout_search.neighbours') as local:
            search.observe(item,dict(tubes=[],completed=0,score=None,failed_edges=[['S','T/0']]))
            local.assert_not_called()
        self.assertEqual(search.next()['action'],'seed')
        self.assertEqual(len(search.seen),2)

if __name__=='__main__':unittest.main()
