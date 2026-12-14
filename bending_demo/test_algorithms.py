import copy,csv,io,json,math,random,sys,unittest
from pathlib import Path
from planner import *
sys.path.insert(0,str(Path(__file__).parent.parent/'benchmark'))
from evaluate import evaluate

class GeometryTests(unittest.TestCase):
    def L(self):return validate(EXAMPLES[0])
    def test_analytic_90_degree(self):
        r=fillet([[0,0,0],[240,0,0],[240,160,0]],self.L())
        self.assertAlmostEqual(r['rows'][0]['Y_mm'],210)
        self.assertAlmostEqual(r['rows'][-1]['Y_mm'],130)
        self.assertAlmostEqual(r['developed_length_mm'],340+15*math.pi)
        self.assertAlmostEqual(r['rows'][0]['C_deg'],90)
        self.assertEqual(r['rows'][0]['bend_dir'],'L')
    def test_planar_right(self):
        p=self.L();p['end']=(240,-160,0);p['end_direction']=(0,-1,0)
        r=fillet([[0,0,0],[240,0,0],[240,-160,0]],p)
        self.assertEqual(r['rows'][0]['bend_dir'],'R');self.assertAlmostEqual(r['rows'][0]['C_deg'],-90)
    def test_spatial_plane_roll(self):
        p=validate(EXAMPLES[2]);r=fillet([[0,0,0],[420,0,0],[420,180,0],[420,180,140]],p)
        self.assertAlmostEqual(abs(r['rows'][1]['B_deg']),90)
        self.assertLess(r['roundtrip_position_error_mm'],1e-6)
    def test_arbitrary_angle_45(self):
        p=self.L();p['end']=(320,80,0);p['end_direction']=unit((1,1,0))
        r=fillet([[0,0,0],[240,0,0],[320,80,0]],p)
        self.assertAlmostEqual(abs(r['rows'][0]['C_deg']),45)
        self.assertAlmostEqual(r['rows'][0]['Y_mm'],240-30*math.tan(math.pi/8))
    def test_short_straight(self):
        p=self.L()
        with self.assertRaisesRegex(GeometryError,'小于'):fillet([[0,0,0],[40,0,0],[40,160,0]],p)
    def test_exact_minimum_straight(self):
        p=self.L();p['end']=(60,60,0)
        r=fillet([[0,0,0],[60,0,0],[60,60,0]],p)
        self.assertAlmostEqual(r['rows'][0]['Y_mm'],30)
    def test_endpoint_direction_mismatch(self):
        p=self.L();p['end_direction']=(1,0,0)
        with self.assertRaises(GeometryError):fillet([[0,0,0],[240,0,0],[240,160,0]],p)
    def test_direct_path_tail_only(self):
        p=self.L();p['end']=(200,0,0);p['end_direction']=(1,0,0)
        r=fillet([[0,0,0],[200,0,0]],p)
        self.assertEqual(r['bend_count'],0);self.assertEqual(len(r['rows']),1);self.assertEqual(r['rows'][0]['kind'],'TAIL')
    def test_duplicate_collinear_points(self):
        self.assertEqual(simplify([[0,0,0],[0,0,0],[50,0,0],[100,0,0]]),[(0,0,0),(100,0,0)])
    def test_segment_box_grazing(self):
        b={'min':(0,0,0),'max':(10,10,10)}
        self.assertTrue(segment_hits_box((-1,0,5),(11,0,5),b))
        self.assertFalse(segment_hits_box((-1,-.001,5),(11,-.001,5),b))
    def test_centerline_inside_tube_clearance(self):
        p=self.L();p['end']=(200,0,0);p['end_direction']=(1,0,0)
        p['obstacles']=[{'id':'O','min':(50,13,-10),'max':(100,30,10)}]
        with self.assertRaisesRegex(GeometryError,'相交'):fillet([[0,0,0],[200,0,0]],p)
    def test_arc_collision_between_vertices(self):
        p=self.L();p['clearance_mm']=0;p['diameter_mm']=1
        # Fillet midpoint of a 90-degree bend at (240,0), R30.
        p['obstacles']=[{'id':'arc','min':(230.5,8.1,-.1),'max':(231.8,9.4,.1)}]
        with self.assertRaisesRegex(GeometryError,'相交'):fillet([[0,0,0],[240,0,0],[240,160,0]],p)
    def test_segments_distance(self):
        self.assertAlmostEqual(segment_distance((0,0,0),(10,0,0),(5,-1,0),(5,1,0)),0)
        self.assertAlmostEqual(segment_distance((0,0,0),(10,0,0),(0,2,0),(10,2,0)),2)
    def test_self_intersection(self):
        p=self.L();p['end']=(200,-150,0);p['end_direction']=(0,-1,0);p['radius_mm']=15;p['min_straight_mm']=10
        with self.assertRaisesRegex(GeometryError,'自干涉'):fillet([[0,0,0],[300,0,0],[300,200,0],[200,200,0],[200,-150,0]],p)
    def test_optional_machine_limits(self):
        p=self.L();p['machine_limits']={'max_feed_mm':100}
        with self.assertRaisesRegex(GeometryError,'送料'):fillet([[0,0,0],[240,0,0],[240,160,0]],p)
    def test_machine_independent_large_part(self):
        p=self.L();p['end']=(2000,0,0);p['end_direction']=(1,0,0);p['diameter_mm']=25;p['radius_mm']=100
        r=fillet([[0,0,0],[2000,0,0]],p);self.assertAlmostEqual(r['developed_length_mm'],2000)
    def test_input_invalid(self):
        variants=[{'start':[0,0]},{'start_direction':[0,0,0]},{'radius_mm':float('nan')},{'diameter_mm':True},{'wall_mm':8},{'radius_mm':2},{'obstacles':[{'min':[2,0,0],'max':[1,1,1]}]}]
        for patch in variants:
            with self.subTest(patch=patch),self.assertRaises(InputError):validate({**EXAMPLES[0],**patch})
    def test_prescribed_centerline(self):
        r=solve({**EXAMPLES[0],'centerline':[[0,0,0],[240,0,0],[240,160,0]]})
        self.assertEqual(r['candidate_count'],1);self.assertEqual(r['status'],'GEOMETRY_VALID')
    def test_csv_precision(self):
        r=fillet([[0,0,0],[240,0,0],[240,160,0]],self.L());rows=list(csv.DictReader(io.StringIO(csv_program(r))))
        for row in rows:
            for k in ['Y_mm','B_deg','C_deg','R_mm']:row[k]=float(row[k])
        end,_=reconstruct(rows,(0,0,0),(1,0,0));self.assertLess(dist(end,(240,160,0)),1e-6)
    def test_astar_obstacle(self):
        p=validate(EXAMPLES[3]);path,n=astar_path(p);self.assertIsNotNone(path);self.assertGreater(n,0)
        r=fillet(path,p);self.assertGreater(r['bend_count'],0)
    def test_bounded_search(self):
        p=validate(EXAMPLES[3]);path,n=astar_path(p,max_expansions=1);self.assertIsNone(path);self.assertEqual(n,1)
    def test_seeded_rotational_invariance(self):
        rng=random.Random(20260912)
        for _ in range(24):
            axis=unit(tuple(rng.uniform(-1,1) for _ in range(3)));t=rng.uniform(-math.pi,math.pi);shift=tuple(rng.uniform(-30,30) for _ in range(3))
            ps=[add(rotate(v,axis,t),shift) for v in [(0,0,0),(240,0,0),(240,160,0)]]
            p=self.L();p.update(start=ps[0],end=ps[-1],start_direction=rotate((1,0,0),axis,t),end_direction=rotate((0,1,0),axis,t))
            r=fillet(ps,p);self.assertLess(r['roundtrip_position_error_mm'],1e-6);self.assertAlmostEqual(r['developed_length_mm'],340+15*math.pi,places=7)
    def test_examples_and_determinism(self):
        for e in EXAMPLES:
            r=solve(e);self.assertEqual(r['status'],'NO_VALID_CANDIDATE' if e['name']=='不可行示例' else 'GEOMETRY_VALID')
        a=solve(EXAMPLES[0]);b=solve(EXAMPLES[0]);self.assertEqual(a['input_sha256'],b['input_sha256']);self.assertEqual(a['candidates'],b['candidates'])

class EvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases=json.loads((Path(__file__).parent.parent/'benchmark/cases.json').read_text(encoding='utf-8'))
        cls.pred=json.loads((Path(__file__).parent.parent/'benchmark/predictions_fixture.json').read_text(encoding='utf-8'))
    def test_40_predeclared_decisions(self):
        for c in self.cases:
            with self.subTest(case=c['case_id']):self.assertEqual(evaluate(c,self.pred[c['case_id']])['decision'],c['expected_decision'])
    def test_expected_label_is_not_input(self):
        c=copy.deepcopy(self.cases[0]);c['expected_decision']='FAIL';self.assertEqual(evaluate(c,self.pred[c['case_id']])['decision'],'PASS')
    def test_invalid_component_types(self):
        for value in [None,{'a':1},[{},'阀座'],True]:
            p=copy.deepcopy(self.pred[self.cases[0]['case_id']]);p['stations'][2]['components']=value
            self.assertEqual(evaluate(self.cases[0],p)['decision'],'FAIL')
    def test_high_score_cannot_override_hard_failure(self):
        p=copy.deepcopy(self.pred[self.cases[0]['case_id']]);p['stations'][6]['interference_check']['result']='FAIL'
        r=evaluate(self.cases[0],p);self.assertGreater(r['score'],90);self.assertEqual(r['decision'],'FAIL')
    def test_missing_prediction(self):self.assertEqual(evaluate(self.cases[0],None)['decision'],'FAIL')
    def test_duplicate_component_not_accepted(self):
        p=copy.deepcopy(self.pred[self.cases[0]['case_id']]);p['stations'][2]['components'].append('阀座');self.assertEqual(evaluate(self.cases[0],p)['decision'],'FAIL')
if __name__=='__main__':unittest.main(verbosity=2)
