"""Geometry-level checks for spatial projections and coupled fitting proposals."""
import copy, math, unittest
from fittings import instance, endpoint_map, fitting_layout_valid, check_topology
from layout_search import one_bend_center, one_bend_metrics, neighbours, signature
from network_planner import normalize
from planner import add, mul, sub, fillet, unit

class ComplexFittingTests(unittest.TestCase):
    def parameters(self):
        p,_=normalize(dict(algorithm='eit_star',radius_mm=18,min_straight_mm=10,clearance_mm=3,
            ports=[dict(id='A',position=[-300,0,0],axis=[1,0,0]),dict(id='B',position=[300,0,0],axis=[-1,0,0])]))
        return p

    def test_spatial_projection_forms_actual_one_bend_with_required_straights(self):
        p=self.parameters()
        fcenter=[15,30,90]
        outlet=dict(seat=[35,30,90],axis=[1,0,0],min_straight_mm=25)
        target=dict(seat=[240,170,120],axis=[-.6,-.8,0],min_straight_mm=30)
        for anchor in ([0,0,0],[200,180,150],[260,140,120]):
            center=one_bend_center(outlet,target,fcenter,anchor,p)
            shifted={**outlet,'seat':add(outlet['seat'],sub(center,fcenter))}
            measured=one_bend_metrics(shifted,target,p)
            self.assertIsNotNone(measured)
            u,v=shifted['axis'],target['axis'];d=sub(target['seat'],shifted['seat'])
            cosine=sum(a*b for a,b in zip(u,v));den=1-cosine*cosine
            d0=sum(a*b for a,b in zip(d,u));d1=-sum(a*b for a,b in zip(d,v))
            lead=(d0+cosine*d1)/den
            corner=add(shifted['seat'],mul(u,lead))
            local={**p,'start':shifted['seat'],'end':target['seat'],'start_direction':u,
                   'end_direction':mul(v,-1),'end_straight_mm':[25,30]}
            real=fillet([shifted['seat'],corner,target['seat']],local)
            self.assertEqual(real['bend_count'],1)
            self.assertAlmostEqual(real['developed_length_mm'],measured[0],places=6)
            self.assertGreaterEqual(real['rows'][0]['Y_mm'],25-1e-6)
            self.assertGreaterEqual(real['rows'][-1]['Y_mm'],30-1e-6)

    def test_axis_contract_and_straight_limits_are_not_softened(self):
        p=self.parameters();a=dict(seat=[0,0,0],axis=unit([1,1,0]),min_straight_mm=25)
        b=dict(seat=mul(a['axis'],50),axis=mul(a['axis'],-1),min_straight_mm=30)
        value=one_bend_metrics(a,b,p)
        self.assertAlmostEqual(value[0],50)
        self.assertEqual(value[1],0)
        self.assertIsNone(one_bend_metrics(a,b,{**p,'routing_style':'equipment_axes_90deg'}))
        b['seat']=mul(a['axis'],29)
        self.assertIsNone(one_bend_metrics(a,b,p))

    def test_spatial_projection_respects_installation_domain(self):
        p=self.parameters();center=[15,30,90]
        outlet=dict(seat=[35,30,90],axis=[1,0,0],min_straight_mm=25)
        target=dict(seat=[240,170,120],axis=[-.6,-.8,0],min_straight_mm=30)
        domain=([-10,30,110],[40,80,130])
        value=one_bend_center(outlet,target,center,[220,180,200],p,domain)
        self.assertIsNotNone(value)
        self.assertTrue(all(a-1e-6<=x<=b+1e-6 for a,x,b in zip(domain[0],value,domain[1])))
        shifted={**outlet,'seat':add(outlet['seat'],sub(value,center))}
        self.assertIsNotNone(one_bend_metrics(shifted,target,p))
        self.assertIsNone(one_bend_center(outlet,target,center,[0,0,0],p,([-10,30,0],[40,80,10])))

    def test_straight_projection_cannot_cross_a_disjoint_installation_plane(self):
        p=self.parameters();a=dict(seat=[20,0,0],axis=[1,0,0],min_straight_mm=25)
        b=dict(seat=[200,0,0],axis=[-1,0,0],min_straight_mm=25)
        self.assertIsNone(one_bend_center(a,b,[0,0,0],[80,40,0],p,([0,20,-10],[120,50,10])))
        value=one_bend_center(a,b,[0,0,0],[250,0,0],p,([0,-10,-10],[120,10,10]))
        self.assertEqual(value,(120.0,0.0,0.0))

    def chain(self):
        raw=dict(algorithm='templates',radius_mm=12,min_straight_mm=10,clearance_mm=3,
            ports=[dict(id='P1',position=[-330,0,100],axis=[1,0,0]),
                   dict(id='P2',position=[-100,280,100],axis=[0,-1,0]),
                   dict(id='P3',position=[480,20,230],axis=[-1,0,0]),
                   dict(id='P4',position=[160,280,230],axis=[0,-1,0])],
            network_options=dict(layout_strategy='feedback',joint_pose_search=True,
                                 bounds=[[-600,-200,-100],[650,550,500]],max_layouts=8))
        p,c=normalize(raw)
        fits=[instance('tee','J1',[-100,-30,140],0,c['tee'],'G1'),
              instance('tee','J2',[160,10,270],0,c['tee'],'G1')]
        combo=(dict(fittings=fits,edges=[['P1','J1/0'],['P2','J1/2'],['J1/1','J2/0'],
                    ['P3','J2/1'],['P4','J2/2']],layout_method='tee + tee',topology_source='test'),)
        return p,c,combo

    def test_coupled_proposals_change_two_junctions_with_valid_topology(self):
        p,c,combo=self.chain()
        candidates=neighbours(combo,{'tubes':[]},p,c)
        pairs=[v for v in candidates if v['action']=='joint_pair']
        self.assertTrue(pairs)
        self.assertLessEqual(len(pairs),2)
        for item in pairs:
            self.assertEqual(len(item['change']['fittings']),2)
            self.assertEqual({x['fitting'] for x in item['change']['fittings']},{'J1','J2'})
            fittings=[f for layout in item['combo'] for f in layout['fittings']]
            edges=[e for layout in item['combo'] for e in layout['edges']]
            self.assertTrue(fitting_layout_valid(fittings,p))
            check_topology(p,fittings,edges)
            self.assertNotEqual(signature(combo),signature(item['combo']))

    def test_locked_junction_cannot_enter_a_coupled_move(self):
        p,c,combo=self.chain();combo[0]['fittings'][0]['locked']=True
        candidates=neighbours(combo,{'tubes':[]},p,c)
        self.assertFalse(any(v['action']=='joint_pair' for v in candidates))
        for item in candidates:
            f=next(f for layout in item['combo'] for f in layout['fittings'] if f['id']=='J1')
            self.assertEqual(f['center'],combo[0]['fittings'][0]['center'])
            self.assertEqual(f['orientation'],combo[0]['fittings'][0]['orientation'])

if __name__=='__main__':unittest.main()
