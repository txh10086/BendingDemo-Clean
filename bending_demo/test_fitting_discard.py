import copy, json, tempfile, unittest, uuid
from pathlib import Path
from fitting_editor import FittingEditor
from review_store import Conflict

class DiscardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = FittingEditor(self.temp.name)
        fixture = Path(__file__).parent.parent / 'bending_demo/test_fixtures/editor.json'
        result = json.loads(fixture.read_text('utf-8'))
        self.item = self.store.register_job(dict(id='qa-discard', state='completed', result=result), result['solutions'][0]['id'])
        self.key = self.item['id']

    def request(self, revision, **values):
        return dict(expected_revision=revision, request_id=uuid.uuid4().hex, **values)

    def draft(self, revision):
        changes = copy.deepcopy(self.item['state']['poses'])
        changes[self.item['movable_ids'][0]]['center'][0] += 5
        return self.store.draft(self.key, self.request(revision, poses=changes))

    def test_discard_is_append_only_and_restores_original_without_adoption(self):
        self.draft(0)
        restored = self.store.discard(self.key, self.request(1))
        self.assertEqual(restored['revision'], 2)
        self.assertEqual(restored['state']['event'], 'discard')
        self.assertEqual(restored['state']['action'], 'original')
        self.assertEqual(restored['state']['poses'], self.item['state']['poses'])
        self.assertIsNone(restored['applied_revision'])
        self.assertEqual([x['event'] for x in self.store.export()['edits']], ['draft', 'discard'])
        with self.assertRaises(Conflict): self.store.discard(self.key, self.request(1))

    def test_latest_applied_revision_stays_pinned_across_note_draft_discard(self):
        self.store.adopt(self.key, self.request(0))
        self.store.note(self.key, self.request(1, note='applied note'))
        self.draft(2)
        self.assertEqual(self.store.item(self.key)['applied_revision'], 1)
        pinned = self.store.workbench_result(self.key, revision=1)
        restored = self.store.discard(self.key, self.request(3))
        self.assertEqual(restored['state']['action'], 'adopted')
        self.assertEqual(restored['state']['event'], 'discard')
        self.assertEqual(restored['applied_revision'], 1)
        self.assertEqual(self.store.workbench_result(self.key)['solutions'], pinned['solutions'])
        self.assertEqual(len(self.store.export()['edits']), 4)

if __name__ == '__main__': unittest.main()
