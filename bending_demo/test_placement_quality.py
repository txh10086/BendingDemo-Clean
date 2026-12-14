"""Physical fixture corrections, bounded broad search, elbows and compactness."""
import copy,itertools,unittest
from actuator_networks import realistic_examples,assembly_examples,SCENE_IDS
from complex_scenes import SCENE_IDS as COMPLEX_IDS
from scenes import SPECS,build_scene
from planner import InputError
from network_planner import normalize,group_layouts,solve_network,verify_solution
from layout_search import LayoutSearch,signature,adapter_layouts,coverage
from evaluation import equipment_reference,compact_metrics,network_compactness,config,rank,score
from fittings import instance
from test_assembly_planning import fixture


class PlacementQualityTests(unittest.TestCase):
    def test_gauge_face_port_removed_from_every_current_scene(self):
        for key in [x[0] for x in SPECS]+list(SCENE_IDS)+list(COMPLEX_IDS):
            with self.subTest(scene=key):
                model=build_scene({'id':key})['model']
                self.assertFalse(any(p['id']=='TEST' for p in model['ports']))
                self.assertFalse(any(p['id'].startswith('port-TEST') for p in model['parts']+model['obstacles']))
                self.assertTrue(any(p['id']=='accessory-gauge' for p in model['parts']))

    def test_legacy_false_gauge_port_is_not_silently_redrawn(self):
        raw=realistic_examples()[0];old=copy.deepcopy(raw['ports'][0]);old.update(id='TEST',owner='port-TEST')
        raw['ports'].append(old)
        with self.assertRaisesRegex(InputError,'TEST'):normalize(raw)

    def test_keepout_and_existing_tubes_cannot_make_a_route_appear_close(self):
        model={'parts':[dict(id='body',shape='box',center=[0,0,0],size=[100,40,40],category='equipment',collision=True),
                        dict(id='service',shape='box',center=[0,100,0],size=[1000,1000,1000],category='keepout',collision=True),
                        dict(id='pipe',shape='tube',points=[[0,0,0],[1000,0,0]],radius=4,category='installed_tube',collision=True)]}
        ref=equipment_reference(model)
        self.assertEqual([b['id'] for b in ref['boxes']],['body']);self.assertEqual(ref['max'],[50,20,20])

    def test_compactness_measures_outer_wall_and_length_weighted_standoff(self):
        ref=equipment_reference(boxes=[dict(id='body',min=[-50,-20,-20],max=[50,20,20])])
        p={'diameter_mm':8,'equipment_reference':ref}
        near=compact_metrics({'points':[[-40,30,0],[40,30,0]]},p)
        self.assertAlmostEqual(near['max_protrusion_mm'],14)
        self.assertAlmostEqual(near['mean_standoff_mm'],6)
        self.assertAlmostEqual(near['compactness_burden'],.4)
        far=compact_metrics({'points':[[-40,40,0],[40,40,0]]},p)
        self.assertGreater(far['compactness_burden'],near['compactness_burden'])
        # Changing chord subdivision alone cannot bias a length-weighted mean.
        split=compact_metrics({'points':[[-40,30,0],[-39,30,0],[0,30,0],[40,30,0]]},p)
        self.assertAlmostEqual(split['mean_standoff_mm'],near['mean_standoff_mm'])

    def test_same_translation_preserves_equipment_relative_metrics(self):
        raw=realistic_examples()[0];p,_=normalize(raw)
        line={'points':[[-150,-300,200],[100,-300,200]]}
        before=compact_metrics(line,p);shift=[350,-120,50]
        q=copy.deepcopy(p);r=q['equipment_reference']
        for box in [r]+r['boxes']:
            for key in ('min','max'):box[key]=[a+b for a,b in zip(box[key],shift)]
            if 'geometry' in box:
                from solid_geometry import translated_geometry
                box['geometry']=translated_geometry(box['geometry'],shift)
        line['points']=[[a+b for a,b in zip(v,shift)] for v in line['points']]
        after=compact_metrics(line,q)
        self.assertEqual(before.keys(),after.keys())
        for key,value in before.items():
            if isinstance(value,float):self.assertAlmostEqual(value,after[key],places=8,msg=key)
            else:self.assertEqual(value,after[key],key)

    def test_remote_fitting_also_increases_protrusion(self):
        p,c=normalize(realistic_examples()[0]);base=dict(max_protrusion_mm=0,mean_standoff_mm=0)
        near=network_compactness(base.copy(),[instance('tee','T',[0,-240,220],0,c['tee'],'SUPPLY')],p)
        far=network_compactness(base.copy(),[instance('tee','T',[0,-400,220],0,c['tee'],'SUPPLY')],p)
        self.assertGreater(far['max_protrusion_mm'],near['max_protrusion_mm'])
        self.assertGreater(far['compactness_burden'],near['compactness_burden'])

    def test_compact_preference_can_trade_a_little_length_for_closer_placement(self):
        m=dict(length_mm=100,bend_count=1,fitting_count=1,connection_count=4,large_c_burden=0,large_b_burden=0,straight_margin_mm=0,
               compactness_available=True,compactness_burden=.2)
        near=dict(id='near',metrics=m);far=dict(id='far',metrics={**m,'length_mm':90,'compactness_burden':2})
        ref=dict(length_mm=100,count_scale=2)
        self.assertEqual(rank([near,far],config(),ref)[0]['id'],'far')
        self.assertEqual(rank([near,far],config({'profile':'compact'}),ref)[0]['id'],'near')
        original=score({**m,'compactness_available':False},config(),ref)['score']
        self.assertEqual(original,score({**m,'compactness_available':False},config({'profile':'compact'}),ref)['score'])
        with self.assertRaises(InputError):config(dict(regularity_weight=.5,compactness_weight=.5))

    def test_adapter_pool_keeps_all_four_feasible_outlet_directions(self):
        raw=fixture();p,c=normalize(raw);base=next(group_layouts(p['ports'],p,c,'G'))
        variants=adapter_layouts(base,p['ports'],p,c)
        axes={tuple(next(f for f in v['fittings'] if f.get('mount'))['ports'][1]['axis']) for v in variants}
        self.assertEqual(axes,{(0,1,0),(0,-1,0),(0,0,1),(0,0,-1)})

    def test_required_elbows_are_real_assembly_constraints(self):
        raw=fixture();raw['ports'][0]['adapter']='required'
        result=solve_network(raw);p,_=normalize(raw)
        self.assertTrue(result['solutions'])
        for solution in result['solutions']:
            self.assertIn(['S','S-E/0'],solution['mount_connections'])
            self.assertEqual(len(solution['tubes']),3)
            self.assertTrue(verify_solution(copy.deepcopy(solution),p))
        raw['network_options']['allow_kinds']=['tee']
        with self.assertRaises(InputError):normalize(raw)

    def test_seed_pool_is_repeatable_broad_and_seed_sensitive(self):
        raw=realistic_examples()[0];raw['network_options']['max_layouts']=24
        def pool(t):
            p,c=normalize(t);ls=list(itertools.islice(group_layouts(p['ports'],p,c,'SUPPLY'),64))
            return p,c,ls
        p,c,ls=pool(raw);again=pool(raw)[2]
        self.assertEqual([signature((x,)) for x in ls],[signature((x,)) for x in again])
        raw['planner_options']['seed']+=1;changed=pool(raw)[2]
        self.assertNotEqual([signature((x,)) for x in ls],[signature((x,)) for x in changed])
        search=LayoutSearch(p,c,[ls]);prefix=[search.next()['combo'] for _ in range(9)]
        self.assertEqual({x[0]['mounting_zone'] for x in prefix[:5]}, {z['name'] for z in p['network_options']['mounting_zones']})
        self.assertTrue(any(l.get('sample_method')=='scipy.sobol' for combo in prefix for l in combo))
        self.assertFalse(coverage(search,[],p)['global_optimality_proven'])
        self.assertFalse(coverage(search,[],p)['local_optimality_proven'])

    def test_device_elbow_coverage_does_not_starve_supply_behind_work_ports(self):
        p,c=normalize(realistic_examples()[1]);lists=[]
        for group in p['groups']:
            ports=[x for x in p['ports'] if x['group']==group]
            lists.append(list(itertools.islice(group_layouts(ports,p,c,group),48)))
        search=LayoutSearch(p,c,lists)
        prefix=[search.next()['combo'] for _ in range(8)]
        actual={f['mount']['device_port'] for combo in prefix for l in combo for f in l['fittings'] if f.get('mount')}
        self.assertEqual(actual,{'REG','ACT-A','ACT-B'})


if __name__=='__main__':unittest.main()
