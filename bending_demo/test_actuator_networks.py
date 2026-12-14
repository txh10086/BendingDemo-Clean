"""Mounted ports and installation-region regressions, independent of random search."""
import copy,unittest
from actuator_networks import realistic_examples,clean_examples
from network_examples import EXAMPLES,BASIC_EXAMPLES
from network_planner import normalize,group_layouts,fitting_layout_valid,model_for
from scenes import build_scene
from planner import InputError,add,mul,segment_distance
from fittings import instance

class ActuatorNetworkTests(unittest.TestCase):
    def test_catalogue_keeps_basic_realistic_and_clean_scenes(self):
        self.assertEqual(len(BASIC_EXAMPLES),7);self.assertEqual(len(EXAMPLES),27)
        self.assertEqual([len(t['ports']) for t in realistic_examples()],[3,7,7])
        self.assertEqual([len(t['ports']) for t in clean_examples()],[3,7])
        self.assertEqual({p['group'] for p in realistic_examples()[1]['ports']},{'SUPPLY','A','B'})
    def test_every_device_port_is_attached_to_its_drawn_component(self):
        for task in realistic_examples()+clean_examples():
            model=build_scene(task['scene'])['model'];parts={p['id']:p for p in model['parts']}
            for port in task['ports']:
                with self.subTest(scene=task['name'],port=port['id']):
                    tip=parts[port['owner']];self.assertEqual(tip['b'],port['position']);self.assertTrue(tip['collision'])
                    self.assertTrue(any(o['id']==port['owner']+'/body' for o in model['obstacles']))
                    host=parts['endcap'+('-1' if port['id']=='ACT-A' else '1')] if port['component']=='actuator' else parts[port['component']]
                    point=tip['a']
                    if host['shape']=='box':
                        self.assertTrue(all(abs(point[k]-host['center'][k])<=host['size'][k]/2+1e-7 for k in range(3)))
                    else:
                        # End caps are X cylinders; gauges are Y cylinders.
                        axis=max(range(3),key=lambda k:abs(host['b'][k]-host['a'][k]))
                        self.assertTrue(min(host['a'][axis],host['b'][axis])-1e-7<=point[axis]<=max(host['a'][axis],host['b'][axis])+1e-7)
                        self.assertLessEqual(sum((point[k]-host['a'][k])**2 for k in range(3) if k!=axis),host['radius']**2+1e-7)
    def test_device_minimum_exit_straights_do_not_force_cross_circuit_collisions(self):
        p,_=normalize(realistic_examples()[1])
        for i,a in enumerate(p['ports']):
            for b in p['ports'][:i]:
                aend=add(a['seat'],mul(a['axis'],a['min_straight_mm']))
                bend=add(b['seat'],mul(b['axis'],b['min_straight_mm']))
                self.assertGreater(segment_distance(a['seat'],aend,b['seat'],bend),p['diameter_mm']+p['clearance_mm'])
    def test_initial_layouts_cover_all_five_regions(self):
        import itertools
        p,cat=normalize(realistic_examples()[0])
        layouts=list(itertools.islice(group_layouts(p['ports'],p,cat,'SUPPLY'),6))
        self.assertEqual({x['mounting_zone'] for x in layouts},
            {'前侧贴装区','左侧安装区','右侧安装区','上侧安装区','下侧安装区'})
        self.assertTrue(all(fitting_layout_valid(x['fittings'],p) for x in layouts))
    def test_automatic_fitting_cannot_escape_its_mounting_region(self):
        p,cat=normalize(realistic_examples()[0]);f=instance('tee','T',[0,-280,325],0,cat['tee'],'SUPPLY')
        self.assertFalse(fitting_layout_valid([f],p))
        f=instance('tee','T',[0,-280,80],0,cat['tee'],'SUPPLY');self.assertTrue(fitting_layout_valid([f],p))
    def test_invalid_mounting_inputs_are_rejected(self):
        for value in ([dict(name='bad',group='missing',min=[0,0,0],max=[1,1,1])],
                      [dict(min=[1,0,0],max=[0,1,1])],{'name':'bad'}):
            t=realistic_examples()[0];t['network_options']['mounting_zones']=value
            with self.assertRaises(InputError):normalize(t)
        t=realistic_examples()[0];t['network_options']['port_escape_mm']=-1
        with self.assertRaises(InputError):normalize(t)
    def test_mounted_input_replay_is_exact_and_camera_key_excludes_candidate_fittings(self):
        p,cat=normalize(realistic_examples()[1]);again,_=normalize(copy.deepcopy(p));self.assertEqual(p,again)
        a=model_for(p,[instance('cross','T',[0,-280,80],0,cat['cross'],'SUPPLY')])
        b=model_for(p,[instance('cross','T',[0,-280,400],0,cat['cross'],'SUPPLY')])
        self.assertEqual(a['view_key'],b['view_key']);self.assertNotEqual(a['geometry_sha256'],b['geometry_sha256'])
        self.assertEqual(a['preferred_view'],'front')
        self.assertEqual(len([x for x in a['parts'] if x['id']=='port-REG']),1)
    def test_retrofit_obstacles_have_real_geometry_and_separate_identity(self):
        a,b=realistic_examples()[1:];am=build_scene(a['scene'])['model'];bm=build_scene(b['scene'])['model']
        self.assertNotEqual(am['geometry_sha256'],bm['geometry_sha256'])
        self.assertEqual(sum(x['category']=='keepout' for x in bm['parts']),2)
        self.assertGreaterEqual(len(b['capsules']),10)

if __name__=='__main__':unittest.main(verbosity=2)
