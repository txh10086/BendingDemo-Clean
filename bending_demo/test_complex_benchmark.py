"""Complex fixture contracts and an explicit successful early-stop policy."""
import copy, unittest
from complex_scenes import single_examples, network_examples
from scenes import build_scene
from planner import validate, InputError
from network_planner import normalize, solve_network, verify_solution
from test_network import simple

class ComplexBenchmarkTests(unittest.TestCase):
    def test_search_anchor_can_leave_extra_padding_without_crossing_solid(self):
        from algorithms import setup_space, visible
        from collision import environment
        fixture=single_examples()[0]
        fixture.update(radius_mm=25,min_straight_mm=20,clearance_mm=6)
        p=validate(fixture)
        a,b,_,boxes=setup_space(p)
        self.assertTrue(visible(a,a,boxes));self.assertTrue(visible(b,b,boxes))
        self.assertTrue(visible(p['end'],b,environment(p,10.02)))
        blocked=copy.deepcopy(p)
        blocked['obstacles'].append(dict(id='sealed-end',min=[-220,-150,200],max=[-190,-125,240]))
        _,goal,_,_=setup_space(blocked)
        self.assertFalse(visible(blocked['end'],goal,environment(blocked,10.02)))

    def test_paired_modes_share_device_geometry_and_clearance(self):
        for single, network in zip(single_examples(), network_examples()):
            a=validate(single); b,_=normalize(network)
            self.assertEqual(a['scene_geometry_sha256'],b['scene_geometry_sha256'])
            self.assertEqual(a['obstacles'],b['obstacles'])
            self.assertEqual(a['capsules'],b['capsules'])
            self.assertEqual(a['clearance_mm'],2)
            self.assertEqual(a['radius_mm'],5)
            self.assertEqual(a['min_straight_mm'],2)
            self.assertNotIn('centerline',single)
            self.assertNotIn('connections',network)
            self.assertGreaterEqual(len(a['obstacles']),38)

    def test_port_counts_and_declared_groups(self):
        tasks=network_examples()
        self.assertEqual([len(t['ports']) for t in tasks],[3,5,7])
        self.assertEqual([len({p['group'] for p in t['ports']}) for t in tasks],[1,2,3])
        for task in tasks:
            model=build_scene(task['scene'])['model']
            parts={p['id']:p for p in model['parts']}
            for port in task['ports']:
                self.assertEqual(parts[port['owner']]['b'],port['position'])

    def test_every_network_port_has_a_clear_installation_straight(self):
        from network_planner import approaches
        from planner import add,mul,fillet
        for task in network_examples():
            p,_=normalize(task)
            for port in p['ports']:
                end=add(port['seat'],mul(port['axis'],port['min_straight_mm']))
                local={**p,'start':port['seat'],'end':end,'start_direction':port['axis'],
                       'end_direction':port['axis'],'_contacts':approaches(port,port,p,[])[1]}
                with self.subTest(scene=task['name'],port=port['id']):
                    fillet([port['seat'],end],local)

    def test_first_solution_is_success_and_independently_valid(self):
        task=simple(); task['network_options']['stop_after_first_solution']=True
        result=solve_network(task)
        self.assertEqual(result['termination'],'first_solution')
        self.assertEqual(result['status'],'NETWORK_GEOMETRY_VALID')
        self.assertEqual(result['solution_count'],1)
        self.assertTrue(verify_solution(copy.deepcopy(result['solutions'][0]),normalize(task)[0]))

    def test_extended_budget_and_stop_flag_validation(self):
        task=simple(); task['network_options']['time_limit_s']=1800
        self.assertEqual(normalize(task)[0]['network_options']['time_limit_s'],1800)
        task['network_options']['stop_after_first_solution']='true'
        with self.assertRaises(InputError):normalize(task)
        task['network_options']['stop_after_first_solution']=False
        task['network_options']['time_limit_s']=1801
        with self.assertRaises(InputError):normalize(task)
