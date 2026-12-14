"""Clean equipment presets must remove both rendered and blocking test geometry."""
import copy,unittest
from actuator_networks import CLEAN_SCENE_IDS,clean_examples,realistic_examples
from network_planner import normalize,model_for
from scenes import build_scene
from evaluation import config
from network_baseline import EVALUATION, PLANNER, NETWORK


class CleanSceneTests(unittest.TestCase):
    def test_only_equipment_accessories_and_attached_ports_remain(self):
        forbidden=('lower-rail','rail-support','front-stay','screen-service','knob-service',
                   'maintenance-zone','installed-tube','tube-clamp','start-fitting','end-fitting','port-TEST')
        for task in clean_examples():
            p,_=normalize(task);model=model_for(p,[])
            self.assertFalse(p['capsules']);self.assertFalse(task['extra_obstacles'])
            self.assertEqual(build_scene(task['scene'])['model']['source']['environment'],'clean_equipment_only')
            for item in model['parts']+p['obstacles']:
                self.assertFalse(item['id'].startswith(forbidden),item['id'])
            self.assertFalse(any(part['category'] in ('keepout','existing_tube') for part in model['parts']))
            ids={part['id'] for part in model['parts']}
            self.assertTrue({'valve-body','actuator-body','bracket-base','bracket-top','accessory-plate',
                             'filter-head','solenoid-body','positioner','filter-gauge','accessory-gauge'}<=ids)
            self.assertNotIn('TEST',{port['id'] for port in p['ports']})

    def test_existing_equipment_and_circuits_are_preserved(self):
        for clean,original in zip(clean_examples(),realistic_examples()):
            a=build_scene(clean['scene'])['model'];b=build_scene(original['scene'])['model']
            self.assertEqual(clean['ports'],original['ports'])
            retained={part['id']:part for part in a['parts']}
            for part in b['parts']:
                if not part['id'].startswith(('lower-rail','rail-support')):
                    self.assertEqual(part,retained[part['id']])
            self.assertNotEqual(a['geometry_sha256'],b['geometry_sha256'])

    def test_backplate_mounts_bridge_to_body_when_accessories_are_edited(self):
        for forward,lift in ((0,0),(80,80),(-20,-30)):
            model=build_scene({'id':CLEAN_SCENE_IDS[1],
                'parameters':{'accessory_forward_mm':forward,'accessory_lift_mm':lift}})['model']
            parts={p['id']:p for p in model['parts']};plate=parts['accessory-plate'];body=parts['actuator-body']
            mounts=[p for p in model['parts'] if p['id'].startswith('plate-mount-')]
            gap=(body['center'][1]-body['size'][1]/2)-(plate['center'][1]+plate['size'][1]/2)
            self.assertEqual(len(mounts),4 if gap>0 else 0)
            for part in mounts:
                self.assertAlmostEqual(part['center'][1]-part['size'][1]/2,plate['center'][1]+plate['size'][1]/2)
                self.assertAlmostEqual(part['center'][1]+part['size'][1]/2,body['center'][1]-body['size'][1]/2)
                for host in (plate,body):
                    for axis in (0,2):
                        self.assertLessEqual(abs(part['center'][axis]-host['center'][axis])+part['size'][axis]/2,
                                             host['size'][axis]/2)
                self.assertTrue(any(o['id']==part['id']+'/body' for o in model['obstacles']))

    def test_clean_scene_does_not_silently_accept_hidden_challenge_geometry(self):
        for scene in CLEAN_SCENE_IDS:
            for parameters in ({'existing_tube':True},{'maintenance_margin_mm':10}):
                with self.assertRaisesRegex(ValueError,'干净实景'):
                    build_scene({'id':scene,'parameters':parameters})

    def test_clean_task_replays_without_duplicate_obstacles(self):
        for task in clean_examples():
            p,_=normalize(task);again,_=normalize(copy.deepcopy(p))
            self.assertEqual(p,again)
            self.assertEqual(model_for(p,[])['geometry_sha256'],model_for(again,[])['geometry_sha256'])

    def test_baseline_resolves_style_and_replay_keeps_the_concrete_algorithm(self):
        for style,algorithm in (('algorithm_default','eit_star'),('equipment_axes_90deg','astar')):
            task=clean_examples()[0];task['routing_style']=style;before=copy.deepcopy(task)
            p,_=normalize(task)
            self.assertEqual(p['algorithm'],algorithm)
            self.assertEqual(task,before)
            self.assertEqual(p['network_options']['joint_pose_search'],task['network_options']['joint_pose_search'])
            self.assertEqual(p['evaluation'],config(task['evaluation']))
            self.assertEqual(p,normalize(copy.deepcopy(p))[0])

    def test_baseline_respects_overrides_without_changing_explicit_legacy_algorithms(self):
        task=clean_examples()[0]
        task['network_options'].update(joint_pose_search=False,layout_strategy='baseline',time_limit_s=3)
        task['planner_options']['seed']=29;task['evaluation']={'profile':'compact'}
        p,_=normalize(task)
        self.assertFalse(p['network_options']['joint_pose_search'])
        self.assertEqual(p['network_options']['layout_strategy'],'baseline')
        self.assertEqual(p['network_options']['time_limit_s'],3)
        self.assertEqual(p['planner_options']['seed'],29)
        self.assertEqual(p['evaluation']['profile'],'compact')
        self.assertEqual(p['evaluation']['compactness_weight'],.4)
        legacy,_=normalize(realistic_examples()[0])
        self.assertEqual(legacy['algorithm'],'rrt_connect')
        self.assertFalse(legacy['network_options'].get('joint_pose_search',False))
        from algorithms import options
        from planner import InputError
        with self.assertRaises(InputError):options({'algorithm':'network_baseline'})

    def test_partial_baseline_evaluation_does_not_change_the_objective(self):
        for evaluation in ({},{'large_c_deg':100},None):
            task=clean_examples()[0];task['evaluation']=evaluation
            p,_=normalize(task)
            self.assertEqual(p['evaluation']['profile'],config(EVALUATION)['profile'])
            self.assertEqual(p['evaluation']['weights'],config(EVALUATION)['weights'])
            if evaluation:self.assertEqual(p['evaluation']['large_c_deg'],100)

    def test_network_with_no_algorithm_uses_the_current_baseline(self):
        task=clean_examples()[0]
        for key in ('algorithm','network_options','planner_options','evaluation'):task.pop(key,None)
        p,_=normalize(task)
        self.assertEqual(p['algorithm'],'eit_star')
        self.assertEqual(p['network_options']['joint_pose_search'],NETWORK['joint_pose_search'])
        self.assertEqual(p['network_options']['layout_strategy'],NETWORK['layout_strategy'])
        self.assertEqual(p['planner_options']['seed'],PLANNER['seed'])
        self.assertEqual(p['evaluation'],config(EVALUATION))


if __name__=='__main__':unittest.main(verbosity=2)
