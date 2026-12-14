import copy,io,json,tempfile,unittest,uuid,zipfile
from pathlib import Path
from fitting_editor import FittingEditor,poses,movable
from network_planner import solve_network,normalize,verify_solution
from network_jobs import export_zip,rerank_result


class MainFittingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result=json.loads((Path(__file__).parent.parent/'bending_demo/test_fixtures/editor.json').read_text('utf-8'))

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=FittingEditor(self.temp.name)
        self.job=dict(id='a'*32,state='completed',result=copy.deepcopy(self.result))
        self.selected=self.result['solutions'][0]['id']

    def request(self,revision=0,**extra):return dict(expected_revision=revision,request_id=uuid.uuid4().hex,**extra)

    def test_selected_server_result_and_display_preference_are_bound_and_reused(self):
        item=self.store.register_job(self.job,self.selected,{'profile':'length_bends'})
        self.assertEqual(item['source']['input']['evaluation']['profile'],'length_bends')
        self.assertEqual(item['source']['solution']['id'],self.selected)
        self.assertEqual(item['source']['metadata']['source_job_id'],self.job['id'])
        self.assertEqual(self.store.register_job(self.job,self.selected,{'profile':'length_bends'})['id'],item['id'])
        self.assertEqual(len(self.store.listing()),1)
        self.assertEqual(item['state']['action'],'original')

    def test_running_or_missing_selected_result_is_rejected(self):
        for state in ('running','queued','failed'):
            with self.assertRaises(ValueError):self.store.register_job({**self.job,'state':state},self.selected)
        with self.assertRaises(ValueError):self.store.register_job(self.job,'missing')
        self.assertEqual(self.store.register_job({**self.job,'state':'cancelled'},self.selected)['state']['action'],'original')

    def test_initial_solution_is_selectable_outside_retained_archive(self):
        job=copy.deepcopy(self.job);initial=copy.deepcopy(job['result']['solutions'][0]);initial['id']='initial-only'
        job['result']['initial_solution']=initial
        item=self.store.register_job(job,'initial-only')
        self.assertEqual(item['source']['solution']['id'],'initial-only')

    def test_draft_cannot_be_exported_as_a_valid_result_but_original_is_preserved(self):
        item=self.store.register_job(self.job,self.selected);key=item['id'];changes=copy.deepcopy(item['state']['poses'])
        fid=item['movable_ids'][0];changes[fid]['center'][0]+=5
        self.store.draft(key,self.request(poses=changes))
        with self.assertRaisesRegex(ValueError,'待验证'):self.store.workbench_result(key)
        original=self.store.workbench_result(key,original=True)
        self.assertEqual(poses(original['solutions'][0]),poses(item['source']['solution']))
        self.assertFalse(original['manual_edit']['changed'])
        self.assertEqual(self.store.item(key)['state']['action'],'draft')

    def test_reopened_edit_replans_with_current_preference_without_rewriting_source(self):
        from network_jobs import JobManager
        from network_examples import examples
        simple=examples()[0];simple['algorithm']='templates'
        simple['network_options'].update(max_layouts=1,stop_after_first_solution=True)
        result=solve_network(simple);self.assertTrue(result['solutions'])
        item=self.store.register_job(dict(id='simple-fixture',state='completed',result=result),result['solutions'][0]['id'],{'profile':'length_bends'});key=item['id']
        manager=JobManager(workers=1,storage=Path(self.temp.name)/'jobs')
        self.addCleanup(manager.pool.shutdown)
        job=self.store.start_job(key,0,manager,{'profile':'shortest'})
        manager.pool.shutdown(wait=True)
        finished=manager.get(job['id'],include_request=True)
        self.assertEqual(finished['state'],'completed')
        self.assertEqual(finished['request']['evaluation']['profile'],'shortest')
        restored=FittingEditor(self.temp.name)
        self.assertEqual(restored.source(key)['input']['evaluation']['profile'],'length_bends')
        validated=restored.validate(key,self.request(),finished)
        self.assertEqual(validated['state']['action'],'validated')
        self.assertEqual(restored.workbench_result(key)['input']['evaluation']['profile'],'shortest')

    def test_applied_result_keeps_fixed_poses_and_supports_archive_exports(self):
        item=self.store.register_job(self.job,self.selected);key=item['id'];changes=copy.deepcopy(item['state']['poses'])
        fid=item['movable_ids'][0];changes[fid]['center'][0]+=5
        self.store.draft(key,self.request(poses=changes))
        task=self.store.planning_input(key,1);result=solve_network(task);self.assertTrue(result['solutions'])
        self.store.validate(key,self.request(1),dict(id='manual-job',state='completed',result=result))
        self.store.adopt(key,self.request(2,note='QA isolated archive'))
        reopened=FittingEditor(self.temp.name);restored=reopened.workbench_result(key)
        self.assertEqual(poses(restored['solutions'][0]),changes)
        self.assertEqual(poses(restored['initial_solution']),poses(item['source']['solution']))
        self.assertNotEqual(restored['solutions'][0]['id'],restored['initial_solution']['id'])
        self.assertEqual(restored['manual_edit']['case_id'],key)
        self.assertEqual(restored['input']['network_options']['joint_pose_search'],False)
        self.assertTrue(verify_solution(copy.deepcopy(restored['solutions'][0]),normalize(restored['input'])[0]))
        reranked=rerank_result(restored,{'profile':'length_bends'})
        self.assertEqual(reranked['display_evaluation']['profile'],'length_bends')
        with zipfile.ZipFile(io.BytesIO(export_zip(reranked,'M01'))) as archive:
            exported=json.loads(archive.read('task.json'))
            self.assertEqual({f['id']:dict(center=f['center'],orientation=f['orientation']) for f in exported['locked_fittings']},changes)
        self.assertEqual(movable(reopened.source(key)),item['movable_ids'])
        later=copy.deepcopy(changes);later[fid]['center'][0]+=8
        reopened.draft(key,self.request(3,poses=later))
        with self.assertRaisesRegex(ValueError,'待验证'):reopened.workbench_result(key)
        pinned=reopened.workbench_result(key,revision=3)
        self.assertEqual(poses(pinned['solutions'][0]),changes)
        self.assertEqual(pinned['manual_edit']['revision'],3)
        original=reopened.workbench_result(key,original=True,revision=3)
        self.assertEqual(original['input']['locked_fittings'],item['source']['input']['locked_fittings'])


if __name__=='__main__':unittest.main()
