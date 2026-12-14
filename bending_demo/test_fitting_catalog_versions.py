"""Protect saved VRML tasks while new tasks use the official STEP catalogue."""
import copy,hashlib,io,json,tempfile,unittest,uuid,zipfile
import fitting_catalog as fc
from fittings import specs,digest,locked_instance
from network_planner import normalize,solve_network,verify_solution
from network_jobs import export_zip
from test_manufacturer_fittings import task

FROZEN_PREVIEW_DIGESTS={
    8:'a2da7c53e1b171f0ed3e31540510957b721be66c9842fb84f62f68b2f8c7d61d',
    10:'0052a699c5436093d4f0c7265c908add935b67512238883d3e953e0eb41dc19e',
    12:'674018f43b0e20dc4e44fe996b448485690461bd450495e0cbf5767ca93f18d4'}

class FittingCatalogueVersionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        old=task();old['fitting_catalog']=fc.PREVIEW_VERSION
        cls.old=solve_network(old);cls.new=solve_network(task())

    def test_preview_catalogue_matches_frozen_original_dimensions_and_hashes(self):
        for diameter,expected in FROZEN_PREVIEW_DIGESTS.items():
            self.assertEqual(digest(specs(diameter,profile=fc.PREVIEW_VERSION)),expected)

    def test_saved_preview_input_is_replayable_without_upgrade(self):
        result=copy.deepcopy(self.old);p,c=normalize(result['input'])
        self.assertEqual(p['fitting_catalog'],fc.PREVIEW_VERSION)
        # This saved task has explicit min-straight overrides; its frozen v1
        # digest is distinct from the unmodified catalogue digests above.
        self.assertEqual(p['fitting_catalog_sha256'],'34bcd99ebbc4b6420a5d899fe4478ac3bc59d778d05323ff2dec5457690ab4ff')
        self.assertTrue(verify_solution(result['solutions'][0],p))
        for f in result['solutions'][0]['fittings']:
            restored=locked_instance(f,c)
            self.assertEqual(restored['spec']['model_sha256'],f['spec']['model_sha256'])
            self.assertEqual(restored['ports'],f['ports'])

    def test_preview_export_keeps_old_mesh_and_has_no_step_substitution(self):
        with zipfile.ZipFile(io.BytesIO(export_zip(self.old))) as z:
            self.assertFalse(any(n.endswith('.stp') for n in z.namelist()))
            for f in self.old['solutions'][0]['fittings']:
                payload=z.read('manufacturer_models/'+f['part_number']+'.json')
                self.assertEqual(hashlib.sha256(payload).hexdigest(),f['spec']['model_sha256'])
                self.assertEqual(payload,fc.model_bytes(f['part_number'],fc.PREVIEW_VERSION))

    def test_step_exports_original_source_and_matched_mesh_byte_for_byte(self):
        with zipfile.ZipFile(io.BytesIO(export_zip(self.new))) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(json.loads(z.read('geometry_validation.json'))['status'],'PASS')
            self.assertEqual(len(json.loads(z.read('fitting_instances.json'))),len(self.new['solutions'][0]['fittings']))
            for f in self.new['solutions'][0]['fittings']:
                sku=f['part_number'];row=next(x for x in fc.registry()['models'] if x['part_number']==sku)
                payload=z.read('manufacturer_models/'+row['step_file'])
                self.assertTrue(payload.startswith(b'ISO-10303-21;'))
                self.assertEqual(hashlib.sha256(payload).hexdigest(),row['step_sha256'])
                self.assertEqual(payload,fc.step_bytes(sku))
                self.assertEqual(hashlib.sha256(z.read('manufacturer_models/'+row['mesh_file'])).hexdigest(),f['spec']['model_sha256'])
                self.assertEqual(hashlib.sha256(z.read('manufacturer_models/'+row['display_file'])).hexdigest(),row['display_sha256'])
                self.assertEqual(hashlib.sha256(z.read('manufacturer_models/'+row['validation_file'])).hexdigest(),row['validation_sha256'])

    def test_step_placement_transforms_source_openings_to_saved_world_ports(self):
        from fittings import ROTATIONS,instance
        for kind in ('tee','union','elbow'):
            spec=fc.spec_for(kind,8);model=fc.model(spec['part_number']);t=model['transform']
            for orientation in range(len(ROTATIONS)):
                fitting=instance(kind,'F',[17,-31,63],orientation,spec,'G1')
                placement=fc.step_instances([fitting])[0]['native_to_world']
                for local,world in zip(model['ports'],fitting['ports']):
                    native=[t['origin'][k]+sum(t['rotation'][j][k]*local['position'][j] for j in range(3)) for k in range(3)]
                    mapped=[sum(placement[k][j]*native[j] for j in range(3))+placement[k][3] for k in range(3)]
                    for actual,expected in zip(mapped,world['position']):self.assertAlmostEqual(actual,expected,places=5)

    def test_final_fine_check_reconstructs_fittings_and_rejects_missing_coarse_body(self):
        from fittings import fitting_layout_valid
        from planner import GeometryError
        solution=copy.deepcopy(self.new['solutions'][0]);p=copy.deepcopy(self.new['input'])
        fitting=solution['fittings'][0];fine=fc.validation_fittings([fitting])[0]
        vertex=fine['obstacles'][0]['geometry']['vertices'][0]
        p['obstacles'].append(dict(id='fine-check-test',min=[v-.05 for v in vertex],max=[v+.05 for v in vertex]))
        fitting['obstacles']=[]
        self.assertTrue(fitting_layout_valid(solution['fittings'],p))
        with self.assertRaises(GeometryError):verify_solution(solution,p)
        result={**self.new,'input':p,'solutions':[solution]}
        with self.assertRaises(GeometryError):export_zip(result)

    def test_export_rejects_result_with_substituted_model_hash(self):
        result=copy.deepcopy(self.new)
        result['solutions'][0]['fittings'][0]['spec']['model_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'哈希'):export_zip(result)

    def test_fine_check_cannot_be_bypassed_by_relabelling_one_catalogue_version(self):
        result=copy.deepcopy(self.new)
        result['solutions'][0]['fittings'][0]['spec']['fitting_catalog']=fc.PREVIEW_VERSION
        with self.assertRaisesRegex(ValueError,'目录版本'):verify_solution(result['solutions'][0],result['input'])
        with self.assertRaisesRegex(ValueError,'目录版本'):export_zip(result)

    def test_manual_adapter_edit_keeps_the_saved_catalogue_version(self):
        from fitting_editor import FittingEditor
        with tempfile.TemporaryDirectory() as folder:
            editor=FittingEditor(folder);key=editor.register(self.old['input'],self.old['solutions'][0],{'qa':True})
            source=editor.source(key);item=editor.item(key)
            choice=next(x['orientation'] for x in item['port_adapter_choices'][0]['orientations'] if x['direction']==[0,1,0])
            changed=editor.set_adapter(key,dict(expected_revision=0,request_id=uuid.uuid4().hex,device_port='A',orientation=choice))
            for f in changed['fittings']:
                self.assertEqual(f['spec']['fitting_catalog'],fc.PREVIEW_VERSION)
                self.assertEqual(f['spec']['model_sha256'],hashlib.sha256(fc.model_bytes(f['part_number'],fc.PREVIEW_VERSION)).hexdigest())
            self.assertEqual(editor.source(key),source)

if __name__=='__main__':unittest.main()
