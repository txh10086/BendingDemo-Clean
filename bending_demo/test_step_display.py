"""Display uses the existing compact geometry without replacing CAD evidence."""
import hashlib,json,unittest
import fitting_catalog as fc
from planner import InputError

class StepDisplayTests(unittest.TestCase):
    def test_all_display_meshes_match_original_planning_coordinates_and_indices(self):
        for row in fc.registry()['models']:
            with self.subTest(sku=row['part_number']):
                original=json.loads(fc.model_bytes(row['part_number']))['geometry']
                shown=json.loads(fc.display_bytes(row['part_number'],mesh='planning'))
                # Independently flatten the assembly; no production helper is
                # used to construct the expected placement or index offsets.
                children=original.get('children',[original]);vertices=[];faces=[]
                for child in children:
                    offset=len(vertices);vertices.extend(child['vertices'])
                    faces.extend([[i+offset for i in tri] for tri in child['triangles']])
                self.assertEqual(shown['positions'],[v for p in vertices for v in p])
                self.assertEqual(shown['indices'],[v for p in faces for v in p])
                self.assertEqual(shown['metadata']['source_mesh_sha256'],row['mesh_sha256'])
                self.assertEqual(len(shown['indices'])//3,row['mesh_triangles'])

    def test_fine_validation_and_original_step_are_still_hash_matched(self):
        for row in fc.registry()['models']:
            sku=row['part_number']
            self.assertEqual(hashlib.sha256(fc.validation_bytes(sku)).hexdigest(),row['validation_sha256'])
            self.assertEqual(hashlib.sha256(fc.step_bytes(sku)).hexdigest(),row['step_sha256'])
            self.assertEqual(hashlib.sha256(fc.display_bytes(sku)).hexdigest(),row['display_sha256'])

    def test_unknown_representation_is_rejected(self):
        with self.assertRaises(InputError):fc.display_bytes('SS-8M0-2-4RT',mesh='unknown')

if __name__=='__main__':unittest.main()
