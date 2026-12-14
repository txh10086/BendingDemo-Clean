"""Physical SKU matching, mounting contacts, replay and exports for the CAD library."""
import copy
import csv
import hashlib
import io
import json
import tempfile
import unittest
import uuid
import zipfile
import fitting_catalog as fc
from fittings import specs,instance,mounting_edges,fitting_layout_valid,check_topology,connection_length_metrics
from network_planner import normalize,solve_network,verify_solution
from planner import InputError
from test_port_adapter_edit import fixture


def task():
    p=fixture();p['fitting_catalog']=fc.VERSION;p['network_options']['time_limit_s']=8
    return p


class ManufacturerFittingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.simple=solve_network(task())

    def test_all_22_skus_load_as_closed_native_geometry(self):
        from solid_geometry import native
        self.assertEqual(len(fc.registry()['models']),22)
        for row in fc.registry()['models']:
            with self.subTest(sku=row['part_number']):
                value=fc.model(row['part_number'])
                self.assertTrue(native(value['geometry']).pointer)
                if row.get('thread'):self.assertTrue(native(value['mount_body_geometry']).pointer)

    def test_all_tube_thread_combinations_have_distinct_matching_skus(self):
        for diameter in (8,10,12):
            for thread,code in fc.THREADS.items():
                for kind,n in [('union',1),('elbow',2)]:
                    spec=fc.spec_for(kind,diameter,thread)
                    self.assertEqual(spec['part_number'],f'SS-{diameter}M0-{n}-{code}RT')
                    self.assertEqual(spec['thread']['equipment_thread'],thread)
            self.assertEqual(fc.spec_for('tee',diameter)['part_number'],f'SS-{diameter}M0-3')

    def test_tee_uses_individual_socket_positions_and_catalogue_insertion(self):
        for diameter in (8,10,12):
            spec=fc.spec_for('tee',diameter);f=instance('tee','T',[0,0,0],0,spec,'G')
            self.assertAlmostEqual(f['ports'][1]['position'][0]-f['ports'][0]['position'][0],spec['catalogue_dimensions_mm']['A'],places=6)
            for p in f['ports']:self.assertAlmostEqual(p['insertion_mm'],spec['catalogue_dimensions_mm']['D'])

    def test_straight_pair_has_real_hardware_and_common_total_length(self):
        r=self.simple;self.assertEqual(len(r['solutions']),1);s=r['solutions'][0]
        self.assertEqual([f['part_number'] for f in s['fittings']],['SS-8M0-1-4RT']*2)
        self.assertAlmostEqual(s['metrics']['length_mm'],267)
        self.assertAlmostEqual(s['metrics']['fitting_length_mm'],33)
        self.assertAlmostEqual(s['metrics']['connection_length_mm'],300)
        self.assertEqual(s['metrics']['routing_fitting_count'],0)
        self.assertEqual(s['metrics']['port_straight_count'],2)
        self.assertTrue(verify_solution(copy.deepcopy(s),r['input']))

    def test_mixed_equipment_threads_are_independent_of_tube_od(self):
        raw=task();raw['ports'][0]['port_thread']='Rc1/2';raw['ports'][1]['port_thread']='Rc3/8'
        r=solve_network(raw);self.assertTrue(r['solutions']);s=r['solutions'][0]
        self.assertEqual([f['part_number'] for f in s['fittings']],['SS-8M0-1-8RT','SS-8M0-1-6RT'])
        self.assertAlmostEqual(s['metrics']['connection_length_mm'],300)

    def test_thread_reference_is_editable_but_bounded_by_the_model_neck(self):
        raw=task();raw['ports'][0]['thread_engagement_mm']=8
        r=solve_network(raw);s=r['solutions'][0]
        self.assertAlmostEqual(s['fittings'][0]['ports'][0]['position'][0],-8)
        self.assertAlmostEqual(s['metrics']['connection_length_mm'],300)
        raw['ports'][0]['thread_engagement_mm']=30
        with self.assertRaises(InputError):normalize(raw)

    def test_unknown_size_thread_or_dimension_override_rejected(self):
        for change in [dict(diameter_mm=9),dict(fitting_specs={'tee':{'arm_mm':20}})]:
            with self.subTest(change=change),self.assertRaises(InputError):normalize({**task(),**change})
        raw=task();raw['ports'][0]['port_thread']='1/4 NPT'
        with self.assertRaises(InputError):normalize(raw)

    def test_old_task_remains_illustrative(self):
        p,c=normalize(fixture())
        self.assertNotIn('fitting_catalog',p);self.assertEqual(c['tee']['dimension_status'],'illustrative')
        self.assertEqual(c['tee']['arm_mm'],32)

    def test_mating_neck_only_is_exempt_for_its_own_device(self):
        raw=task();raw['ports'][0]['owner']='device';raw['obstacles']=[dict(id='device/body',min=[-50,-50,-50],max=[0,50,50])]
        p,c=normalize(raw);f=next(fc.mounted(p['ports'][0],c,'union'))
        self.assertTrue(fitting_layout_valid([f],p))
        p['obstacles'][0]['id']='other/body'
        self.assertFalse(fitting_layout_valid([f],p))

    def test_protruding_owner_or_neighbor_is_not_exempt(self):
        raw=task();raw['ports'][0]['owner']='device';raw['obstacles']=[dict(id='device/body',min=[-50,-50,-50],max=[12,50,50])]
        p,c=normalize(raw);f=next(fc.mounted(p['ports'][0],c,'union'))
        self.assertFalse(fitting_layout_valid([f],p))
        p['obstacles']=[dict(id='device/protrusion',min=[18,-3,-3],max=[21,12,12])]
        self.assertFalse(fitting_layout_valid([f],p))

    def test_incorrect_mount_pose_or_part_cannot_replay(self):
        r=self.simple;raw=copy.deepcopy(r['input']);s=r['solutions'][0]
        raw['connections']=s['connections'];raw['locked_fittings']=[]
        for f in s['fittings']:
            raw['locked_fittings'].append({k:copy.deepcopy(f[k]) for k in ('id','kind','center','orientation','group','mount','part_number')})
        raw['locked_fittings'][0]['center'][0]+=1
        with self.assertRaises(InputError):normalize(raw)
        raw['locked_fittings'][0]['center'][0]-=1;raw['locked_fittings'][0]['part_number']='SS-8M0-1-8RT'
        with self.assertRaises(InputError):normalize(raw)

    def test_threaded_device_cannot_be_left_bare(self):
        p,_=normalize(task())
        with self.assertRaises(InputError):check_topology(p,[],[['A','B']])

    def test_cad_void_remains_available_to_collision_queries(self):
        from solid_geometry import segment_distance
        from collision import segment_box_distance
        f=instance('union','F',[0,0,0],0,fc.spec_for('union',8),'G')
        a,b=[-18,0,0],[18,0,0]
        self.assertGreater(segment_distance(a,b,f['obstacles'][0]['geometry']),2.5)
        self.assertEqual(segment_box_distance(a,b,{k:v for k,v in f['obstacles'][0].items() if k!='geometry'}),0)

    def test_edit_straight_to_elbow_and_back_restores_model_and_topology(self):
        from fitting_editor import FittingEditor
        with tempfile.TemporaryDirectory() as tmp:
            editor=FittingEditor(tmp);key=editor.register(self.simple['input'],self.simple['solutions'][0],{'qa':True})
            original=editor.source(key);item=editor.item(key)
            orientation=next(x['orientation'] for x in item['port_adapter_choices'][0]['orientations'] if x['direction']==[0,1,0])
            item=editor.set_adapter(key,dict(expected_revision=0,request_id=uuid.uuid4().hex,device_port='A',orientation=orientation))
            self.assertEqual(item['fittings'][0]['part_number'],'SS-8M0-2-4RT')
            planned=solve_network(editor.planning_input(key,1));self.assertTrue(planned['solutions'])
            item=editor.set_adapter(key,dict(expected_revision=1,request_id=uuid.uuid4().hex,device_port='A',orientation=None))
            self.assertEqual(item['fittings'][0]['part_number'],'SS-8M0-1-4RT')
            self.assertEqual(item['connections'],original['solution']['connections'])
            self.assertEqual(editor.source(key),original)

    def test_export_contains_matched_models_bom_and_replayable_task(self):
        from network_jobs import export_zip
        r=self.simple
        with zipfile.ZipFile(io.BytesIO(export_zip(r,r['solutions'][0]['id']))) as z:
            self.assertIsNone(z.testzip())
            rows=list(csv.DictReader(io.StringIO(z.read('fittings_BOM.csv').decode('utf-8-sig'))))
            self.assertEqual([x['part_number'] for x in rows],['SS-8M0-1-4RT']*2)
            self.assertIn('manufacturer_models/SS-8M0-1-4RT.json',z.namelist())
            p,_=normalize(json.loads(z.read('task.json')))
            self.assertEqual(p['fitting_catalog'],fc.VERSION)
            model=json.loads(z.read('manufacturer_models/SS-8M0-1-4RT.json'))
            self.assertEqual(model['part_number'],'SS-8M0-1-4RT')
            manifest=json.loads(z.read('fittings_manifest.json'))
            for item in manifest['models']:
                self.assertEqual(hashlib.sha256(z.read('manufacturer_models/'+item['mesh_file'])).hexdigest(),item['mesh_sha256'])


if __name__=='__main__':unittest.main()
