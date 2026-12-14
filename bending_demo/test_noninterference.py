"""Independent pipe/equipment spacing and the zero-length tangent boundary."""
import unittest

from collision import tube_capsules
from evaluation import tube_metrics
from planner import GeometryError, InputError, fillet, validate
from point_cloud_contact import terminal_scan_contacts


class NoninterferenceTests(unittest.TestCase):
    def task(self, **changes):
        raw = dict(start=[0, 0, 0], end=[100, 0, 0], start_direction=[1, 0, 0],
                   end_direction=[1, 0, 0], diameter_mm=8, wall_mm=1, radius_mm=25,
                   min_straight_mm=0, clearance_mm=1, pipe_clearance_mm=0)
        return validate({**raw, **changes})

    def test_pipe_touch_separation_and_interference(self):
        for gap, spacing, passes in [(0, 8, True), (0, 8.35, True), (0, 7.98, False),
                                      (1, 8.35, False), (1, 9, True)]:
            with self.subTest(gap=gap, spacing=spacing):
                p=self.task(clearance_mm=0 if gap else 1, pipe_clearance_mm=gap,
                            capsules=[dict(a=[0, spacing, 0], b=[100, spacing, 0], radius=4)])
                if passes:
                    curve=fillet([p['start'], p['end']], p)
                    self.assertAlmostEqual(tube_metrics(curve,p,clearance=True)['min_pipe_clearance_mm'],spacing-8)
                    self.assertEqual(tube_capsules(curve,4)[0]['radius'],4)
                else:
                    with self.assertRaises(GeometryError) as e:fillet([p['start'],p['end']],p)
                    self.assertEqual(e.exception.code,'TUBE_COLLISION')

    def test_wall_spacing_and_legacy_inheritance(self):
        for gap,y,passes in [(1,4.4,False),(1,5,True),(0,4,True),(0,3.99,False)]:
            p=self.task(clearance_mm=gap,obstacles=[dict(id='body',min=[0,y,-20],max=[100,20,20])])
            if passes:
                curve=fillet([p['start'],p['end']],p)
                self.assertAlmostEqual(tube_metrics(curve,p,clearance=True)['min_equipment_clearance_mm'],y-4)
            else:
                with self.assertRaises(GeometryError):fillet([p['start'],p['end']],p)
        p=self.task(min_straight_mm=10,capsules=[dict(a=[0,8.35,0],b=[100,8.35,0],radius=4)])
        p.pop('pipe_clearance_mm')
        with self.assertRaises(GeometryError):fillet([p['start'],p['end']],p)
        for change in [dict(pipe_clearance_mm=-.1),dict(min_straight_mm=-.1)]:
            with self.assertRaises(InputError):self.task(**change)

    def test_two_tangent_arcs_with_no_straights(self):
        points=[[0,0,0],[25,0,0],[25,50,0],[50,50,0]]
        p=self.task(end=points[-1])
        curve=fillet(points,p)
        self.assertEqual(len(curve['bends']),2)
        self.assertTrue(all(abs(row['Y_mm'])<1e-8 for row in curve['rows']))
        self.assertTrue(all(e>0 for e in curve['chord_error_bounds_mm']))
        contacts=[dict(seat=q,scan_contact_region={'radius_mm':10}) for q in [points[0],points[-1]]]
        self.assertEqual(terminal_scan_contacts(curve['points'],contacts,curve['bends']),{})
        for bad,params in [(points,{**p,'min_straight_mm':1}),
                           ([points[0],points[1],[25,49.9,0],[50,49.9,0]],p)]:
            with self.assertRaises(GeometryError) as e:fillet(bad,params)
            self.assertEqual(e.exception.code,'SHORT_STRAIGHT')


    def test_network_verifies_equipment_and_neighbor_separately(self):
        from network_planner import normalize,verify_solution
        def port(i,position,axis,group):
            return dict(id='P'+str(i),position=position,axis=axis,group=group,min_straight_mm=0,adapter='direct')
        ports=[port(1,[0,0,0],[1,0,0],'A'),port(2,[100,0,0],[-1,0,0],'A'),
               port(3,[0,8.35,0],[1,0,0],'B'),port(4,[100,8.35,0],[-1,0,0],'B')]
        raw=dict(ports=ports,diameter_mm=8,radius_mm=25,wall_mm=1,min_straight_mm=0,clearance_mm=1,
                 pipe_clearance_mm=0,obstacles=[dict(id='body',min=[0,-15,-15],max=[100,-5.2,15])])
        p,_=normalize(raw)
        tubes=[]
        for i in (0,2):
            a,b=p['ports'][i:i+2];local={**p,'start_direction':[1,0,0],'end_direction':[1,0,0]}
            curve=fillet([a['seat'],b['seat']],local);curve.update(id='T'+str(i),group=a['group'],connection=[a['id'],b['id']])
            tubes.append(curve)
        sol=dict(tubes=tubes,connections=[t['connection'] for t in tubes],fittings=[])
        self.assertTrue(verify_solution(sol,p))
        self.assertAlmostEqual(tubes[1]['metrics']['min_pipe_clearance_mm'],.35)
        self.assertAlmostEqual(tubes[0]['metrics']['min_equipment_clearance_mm'],1.2)
        with self.assertRaises(GeometryError):verify_solution(sol,{**p,'pipe_clearance_mm':1})

    def test_socket_boundary_and_zero_are_both_search_proposals(self):
        from endpoint_geometry import candidates
        p=self.task(end=[150,105,25],end_direction=[0,1,0])
        p['_contacts']=[dict(seat=point,socket=s,contact_length=20,scan_contact_region={'length':20})
                        for point,s in [(p['start'],'P1'),(p['end'],'P2')]]
        details=dict(trim_steps=0,unconstructed=0)
        options=candidates(p,details)
        first=next(options)[1];second=next(options)[1]
        self.assertEqual(first['extra_straights_mm'],[20,20])
        self.assertEqual(second['extra_straights_mm'],[0,0])
        self.assertEqual(details['minimum_straights_mm'],[0,0])
