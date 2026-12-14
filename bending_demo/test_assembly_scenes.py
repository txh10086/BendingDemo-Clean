"""Assembly geometry, provenance and collision integration regression tests."""
import copy,hashlib,json,math,unittest
from pathlib import Path
from scenes import SPECS,build_scene
from planner import EXAMPLES,validate,fillet,solve,InputError,GeometryError

class AssemblySceneTests(unittest.TestCase):
    def test_six_distinct_assemblies_have_feasible_witnesses(self):
        hashes=set()
        for spec in SPECS:
            with self.subTest(scene=spec[0]):
                data=build_scene({'id':spec[0]});p=validate(data['task']);model=data['model']
                self.assertGreater(len(model['parts']),35);self.assertGreater(len(p['obstacles']),20)
                hashes.add(model['geometry_sha256'])
                verified=fillet(data['validation_witness'],p)
                self.assertLess(verified['roundtrip_position_error_mm'],1e-6)
        self.assertEqual(len(hashes),6);self.assertEqual(len(EXAMPLES),26)

    def test_model_components_are_enclosed_by_collision_proxies(self):
        for spec in SPECS:
            m=build_scene({'id':spec[0]})['model'];boxes=m['obstacles']
            def encloses(lo,hi):
                return any(all(lo[k]>=b['min'][k]-1e-4 and hi[k]<=b['max'][k]+1e-4 for k in range(3)) for b in boxes)
            for part in m['parts']:
                if part['category']=='connection':continue
                with self.subTest(scene=spec[0],part=part['id']):
                    if part['shape'] in ('box','mesh'):
                        lo=[x-part['size'][k]/2 for k,x in enumerate(part['center'])];hi=[x+part['size'][k]/2 for k,x in enumerate(part['center'])]
                        self.assertTrue(encloses(lo,hi))
                    elif part['shape']=='cylinder':
                        a,b=part['a'],part['b'];axis=max(range(3),key=lambda k:abs(a[k]-b[k]));r=part['radius']
                        lo=[min(a[k],b[k])-(0 if k==axis else r) for k in range(3)];hi=[max(a[k],b[k])+(0 if k==axis else r) for k in range(3)]
                        self.assertTrue(encloses(lo,hi))
                    elif part['shape']=='tube':
                        r=part['radius']
                        for a,b in zip(part['points'],part['points'][1:]):
                            self.assertTrue(encloses([min(a[k],b[k])-r for k in range(3)],[max(a[k],b[k])+r for k in range(3)]))

    def test_existing_tube_changes_actual_collision_result(self):
        bare=build_scene({'id':'compact_front'})['task']
        occupied=build_scene({'id':'compact_front','parameters':{'existing_tube':True}})['task']
        self.assertGreater(len(validate(occupied)['obstacles']),len(validate(bare)['obstacles']))
        # Fixed collision witness: a better template can change candidate[0] and
        # avoid this installed tube even when it was absent during planning.
        crossing=[[103,-202,219],[103,-247,219],[-205,-247,219],[-205,-113,219]]
        fillet(crossing,validate(bare))
        with self.assertRaises(GeometryError) as caught:fillet(crossing,validate(occupied))
        self.assertEqual(caught.exception.code,'OBSTACLE_COLLISION')
        self.assertIn('installed-tube',str(caught.exception))
        result=solve(occupied);self.assertTrue(result['candidates'])
        for c in result['candidates']:fillet(c['vertices'],validate(occupied))

    def test_layout_updates_ports_envelopes_and_identity(self):
        a=build_scene({'id':'compact_front'});b=build_scene({'id':'compact_front','parameters':{'accessory_forward_mm':20,'accessory_lift_mm':15,'maintenance_margin_mm':10}})
        self.assertNotEqual(a['model']['geometry_sha256'],b['model']['geometry_sha256'])
        self.assertEqual(b['task']['start'][1],a['task']['start'][1]-20)
        self.assertEqual(b['task']['start'][2],a['task']['start'][2]+15)
        self.assertEqual(a['task']['end'],b['task']['end'])
        self.assertTrue(any('maintenance-zone' in x['id'] for x in b['model']['obstacles']))

    def test_scene_result_input_replays_without_duplicate_obstacles(self):
        task=build_scene({'id':'compact_front'})['task'];p=validate(task);again=validate(p)
        self.assertEqual(p,again)
        self.assertEqual(len(p['obstacles']),len(build_scene(task['scene'])['model']['obstacles']))

    def test_caller_cannot_remove_model_obstacles(self):
        task=build_scene({'id':'compact_front'})['task']
        with self.assertRaisesRegex(InputError,'extra_obstacles'):validate({**task,'obstacles':[]})
        p=validate(task);p['obstacles'][0]['max']=(0,0,0)
        with self.assertRaises(InputError):validate(p)

    def test_extra_obstacle_can_block_an_interface(self):
        task=build_scene({'id':'compact_front'})['task'];s=task['start']
        task['extra_obstacles']=[{'id':'blocked-port','min':[v-20 for v in s],'max':[v+20 for v in s]}]
        result=solve(task)
        self.assertEqual(result['status'],'NO_VALID_CANDIDATE');self.assertFalse(result['machine_ready'])

    def test_invalid_or_stale_scene_inputs_are_rejected(self):
        task=build_scene({'id':'compact_front'})['task']
        for descriptor in ({'id':'missing'},{'id':'compact_front','parameters':{'existing_tube':'false'}},
                           {'id':'compact_front','parameters':{'accessory_lift_mm':float('nan')}},
                           {'id':'compact_front','parameters':{'accessory_forward_mm':500}},
                           {'id':'compact_front','version':'unknown'}):
            with self.subTest(descriptor=descriptor),self.assertRaises(InputError):validate({**task,'scene':descriptor})
        with self.assertRaisesRegex(InputError,'场景模型已变更'):validate({**task,'scene_geometry_sha256':'stale'})

    def test_cad_mesh_matches_source_and_stays_in_reference_envelope(self):
        root=Path(__file__).parent/'assets/actuator';data=json.loads((root/'gta143.mesh.json').read_text())
        self.assertEqual(hashlib.sha256((root/'GTA-143x90.stp').read_bytes()).hexdigest(),data['metadata']['source_sha256'])
        self.assertEqual(len(data['indices'])//3,data['metadata']['triangles'])
        self.assertTrue(all(0<=i<len(data['positions'])//3 for i in data['indices']))
        bounds=data['metadata']['bounds']
        for i,v in enumerate(data['positions']):self.assertGreaterEqual(v,bounds[i%3]-1e-4);self.assertLessEqual(v,bounds[i%3+3]+1e-4)

if __name__=='__main__':unittest.main(verbosity=2)
