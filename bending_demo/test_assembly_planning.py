"""Assembly interfaces, physical families, regularity and safe broad phases."""
import copy,unittest
from planner import InputError,solve
from network_planner import normalize,solve_network,verify_solution,group_layouts
from fittings import mounted_elbows,mounting_edges,fitting_layout_valid,check_topology,ROTATIONS,mv
from evaluation import config,rank

def fixture():
    orientation=next(i for i,r in enumerate(ROTATIONS) if mv(r,[0,1,0])==[0,-1,0] and mv(r,[1,0,0])==[1,0,0])
    return dict(schema_version='tube-network/1.0',algorithm='templates',diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2,
        ports=[dict(id='S',group='G',position=[0,0,0],axis=[1,0,0],owner='supply',adapter='auto'),
               dict(id='L',group='G',position=[-140,80,0],axis=[1,0,0]),
               dict(id='R',group='G',position=[200,80,0],axis=[-1,0,0])],
        obstacles=[dict(id='supply/body',min=[-30,-8,-8],max=[0,8,8])],
        locked_fittings=[dict(id='T',kind='tee',center=[32,80,0],orientation=orientation,group='G')],
        network_options=dict(layout_strategy='feedback',time_limit_s=10,max_layouts=6,beam_width=1,allow_kinds=['tee','elbow']),
        evaluation=dict(profile='neat'))

class AssemblyTests(unittest.TestCase):
    def test_mounted_elbow_four_directions_and_face_only_contact(self):
        p,c=normalize(fixture());port=p['ports'][0];fittings=list(mounted_elbows(port,c))
        self.assertEqual(len(fittings),4)
        for f in fittings:
            self.assertTrue(fitting_layout_valid([f],p))
            self.assertEqual(mounting_edges(p,[f]),[['S','S-E/0']])
        q=copy.deepcopy(p);q['obstacles'][0]['max']=[1,8,8]
        self.assertFalse(fitting_layout_valid([fittings[0]],q))
        q=copy.deepcopy(p);q['obstacles'][0]['id']='unrelated/body'
        self.assertFalse(fitting_layout_valid([fittings[0]],q))
        bad=copy.deepcopy(fittings[0]);bad['mount']['device_port']='R'
        with self.assertRaises(InputError):mounting_edges(p,[bad])

    def test_automatic_three_port_network_has_real_tee_and_mounted_elbow(self):
        raw=fixture();result=solve_network(raw);p,_=normalize(raw)
        self.assertTrue(result['solutions'])
        mounted=[s for s in result['solutions'] if s.get('mount_connections')]
        self.assertTrue(mounted)
        s=mounted[0]
        self.assertEqual(sorted(f['kind'] for f in s['fittings']),['elbow','tee'])
        self.assertEqual(len(s['tubes']),3)
        self.assertEqual(s['metrics']['connection_count'],7)
        self.assertTrue(verify_solution(copy.deepcopy(s),p))
        with self.assertRaises(InputError):check_topology(p,s['fittings'],s['connections']+[['S','S-E/0']])
        self.assertTrue(all(t['developed_length_mm']>0 for t in s['tubes']))

    def test_three_physical_planes_and_both_branch_families_survive(self):
        raw=fixture();raw['locked_fittings']=[];raw['obstacles']=[]
        raw['ports'].append(dict(id='U',group='G',position=[32,220,70],axis=[0,-1,0]))
        for port in raw['ports']:port['adapter']='direct'
        raw['network_options'].update(max_layouts=24,allow_kinds=['tee','cross'])
        p,c=normalize(raw);layouts=list(group_layouts(p['ports'],p,c,'G'))[:24]
        kinds={tuple(f['kind'] for f in l['fittings']) for l in layouts}
        self.assertIn(('cross',),kinds);self.assertIn(('tee','tee'),kinds)
        normals={tuple(abs(row[2]) for row in ROTATIONS[f['orientation']]) for l in layouts for f in l['fittings']}
        self.assertEqual(normals,{(1,0,0),(0,1,0),(0,0,1)})

    def test_regularity_is_an_explicit_tradeoff_not_hidden_length_penalty(self):
        base=dict(length_mm=100,bend_count=2,fitting_count=1,connection_count=4,large_c_burden=0,large_b_burden=0,straight_margin_mm=0)
        diagonal=dict(id='short',metrics={**base,'off_axis_length_mm':100,'bend_deviation_burden':1})
        neat=dict(id='regular',metrics={**base,'length_mm':130,'off_axis_length_mm':0,'bend_deviation_burden':0})
        ref=dict(length_mm=100,count_scale=2)
        self.assertEqual(rank([diagonal,neat],config(),ref)[0]['id'],'short')
        self.assertEqual(rank([diagonal,neat],config({'profile':'neat'}),ref)[0]['id'],'regular')

    def test_invalid_regularity_and_adapter_modes(self):
        for x in (-.1,1):
            with self.assertRaises(InputError):config({'regularity_weight':x})
        raw=fixture();raw['ports'][0]['adapter']='invented'
        with self.assertRaises(InputError):normalize(raw)

    def test_adapter_proposals_validate_one_group_without_connecting_other_group(self):
        from layout_search import adapter_layouts
        from actuator_networks import assembly_examples
        p,c=normalize(assembly_examples()[1])
        ports=[x for x in p['ports'] if x['group']=='A']
        layout={'fittings':[],'edges':[[x['id'] for x in ports]],'layout_method':'direct'}
        candidates=adapter_layouts(layout,ports,p,c)
        self.assertTrue(candidates)
        for proposal in candidates:
            self.assertTrue(all(f['group']=='A' for f in proposal['fittings']))
            self.assertTrue(all(not v.startswith('SV-B') and not v.startswith('ACT-B') for e in proposal['edges'] for v in e))

    def test_intermediate_metrics_preserve_tube_geometry(self):
        raw=dict(start=[0,0,0],end=[150,120,0],start_direction=[1,0,0],end_direction=[0,1,0],
                 radius_mm=5,min_straight_mm=2,diameter_mm=8,wall_mm=1,clearance_mm=2,obstacles=[],algorithm='templates',evaluation={'profile':'neat'})
        a=solve(raw);b=solve(raw,detailed_metrics=False)
        self.assertEqual([x['vertices'] for x in a['candidates']],[x['vertices'] for x in b['candidates']])
        self.assertEqual([x['rows'] for x in a['candidates']],[x['rows'] for x in b['candidates']])

    def test_network_seed_budget_does_not_force_changes_in_all_circuits(self):
        import itertools
        from layout_search import LayoutSearch
        from actuator_networks import realistic_examples
        p,c=normalize(realistic_examples()[1])
        lists=[list(itertools.islice(group_layouts([x for x in p['ports'] if x['group']==group],p,c,group),8)) for group in p['groups']]
        search=LayoutSearch(p,c,lists)
        proposals=search.seeds
        # Alternative supply branching must be tried while A and B still have
        # direct terminal connections; the old diagonal-only prefix never did.
        self.assertNotEqual(proposals[0][0]['mounting_zone'],proposals[1][0]['mounting_zone'])
        self.assertEqual([x['layout_method'] for x in proposals[1][1:]],['direct','direct'])
        for group in range(3):
            self.assertTrue(any(combo[group] is lists[group][1] and all(combo[k] is lists[k][0] for k in range(3) if k!=group) for combo in proposals))

    def test_orthogonal_adaptation_keeps_backend_route_and_valid_regular_variant(self):
        from algorithms import adapt_paths,setup_space
        from planner import validate,fillet,GeometryError
        p=validate(dict(start=[0,0,0],end=[150,120,0],start_direction=[1,0,0],end_direction=[0,1,0],
            diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2,obstacles=[]))
        p['evaluation']=config({'profile':'neat'});a,b,_,env=setup_space(p)
        valid=[]
        for vertices in adapt_paths([[a,b]],p,env):
            try:valid.append(fillet(vertices,p))
            except GeometryError:pass
        self.assertTrue(any(all(abs(abs(r['C_deg'])-90)<1e-6 for r in x['rows'] if r['kind']=='BEND') for x in valid))
        self.assertTrue(any(any(abs(abs(r['C_deg'])-90)>1 for r in x['rows'] if r['kind']=='BEND') for x in valid))

    def test_capsule_broad_phase_agrees_with_exact_segment_distance(self):
        import random
        from collision import capsule,CollisionList,clear_segment
        from planner import segment_distance
        rng=random.Random(71)
        for _ in range(200):
            a,b,c,d=[[rng.uniform(-10,10) for _ in range(3)] for i in range(4)];radius=rng.uniform(.1,3)
            env=CollisionList([], [capsule(c,d,radius)])
            self.assertEqual(clear_segment(a,b,env),segment_distance(a,b,c,d)>radius+1e-8)

if __name__=='__main__':unittest.main()
