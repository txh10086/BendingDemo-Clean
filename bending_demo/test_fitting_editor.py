import copy,json,tempfile,unittest,uuid
from pathlib import Path
from fitting_editor import FittingEditor,poses,prepare,movable
from review_store import Conflict
from network_planner import normalize,solve_network,group_layouts
from fittings import mounted_elbows,mounting_edges


class EditingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result=json.loads((Path(__file__).parent.parent/'bending_demo/test_fixtures/editor.json').read_text('utf-8'))

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=FittingEditor(self.temp.name)
        self.key=self.store.register(self.result['input'],self.result['solutions'][0],{'actor':'qa'})
        self.source=self.store.source(self.key)

    def request(self,revision=0,**kwargs):return dict(expected_revision=revision,request_id=uuid.uuid4().hex,**kwargs)

    def test_draft_restore_stale_and_no_false_adoption(self):
        changes=poses(self.source['solution']);fid=movable(self.source)[0];changes[fid]['center'][0]+=9
        raw=self.request(poses=changes,snap=[{'axis':2,'target':'REG'}],note='test')
        self.store.draft(self.key,raw)
        recovered=FittingEditor(self.temp.name).item(self.key)
        self.assertEqual(recovered['state']['poses'],changes);self.assertIsNone(recovered['quality'])
        self.assertEqual(self.store.draft(self.key,raw)['revision'],1)
        with self.assertRaises(Conflict):self.store.draft(self.key,self.request(poses=changes))
        with self.assertRaises(ValueError):self.store.adopt(self.key,self.request(1))
        data=self.store.export();self.assertEqual(len(data['edits']),1);self.assertEqual(data['cases'][0]['metadata']['actor'],'qa')
        self.assertEqual(self.store.listing(),[])

    def test_zones_cannot_be_bypassed_by_locking(self):
        changes=poses(self.source['solution']);fid=movable(self.source)[0];changes[fid]['center']=[0,-340,220]
        self.store.draft(self.key,self.request(poses=changes))
        with self.assertRaisesRegex(ValueError,'安装区'):self.store.planning_input(self.key,1)
        self.assertIsNone(self.store.item(self.key)['quality'])

    def test_fixed_layout_replan_and_adoption(self):
        changes=poses(self.source['solution']);fid=movable(self.source)[0];changes[fid]['center'][0]+=5
        self.store.draft(self.key,self.request(poses=changes))
        task=self.store.planning_input(self.key,1);result=solve_network(task)
        self.assertTrue(result['solutions']);self.assertEqual(poses(result['solutions'][0]),changes)
        item=self.store.validate(self.key,self.request(1),dict(id='qa-job',state='completed',result=result))
        self.assertEqual(item['state']['action'],'validated');self.assertIsNotNone(item['quality'])
        adopted=self.store.adopt(self.key,self.request(2,note='QA only'))
        self.assertEqual(adopted['state']['action'],'adopted')
        self.assertEqual(self.store.complete()['adopted'],0)

    def test_replanning_inherits_original_tube_and_network_budgets(self):
        source=copy.deepcopy(self.source)
        source['input']['planner_options'].update(time_limit_s=.6,seed=17,max_iterations=2345,attempts=2)
        source['input']['network_options'].update(time_limit_s=73,max_layouts=31,beam_width=3)
        before=copy.deepcopy(source)
        task,_=prepare(source,poses(source['solution']),strict=True)
        self.assertEqual(task['planner_options'],normalize(source['input'])[0]['planner_options'])
        for key in ('time_limit_s','max_layouts','beam_width','layout_step_mm','effort_policy'):
            self.assertEqual(task['network_options'][key],normalize(source['input'])[0]['network_options'][key])
        self.assertTrue(task['network_options']['stop_after_first_solution'])
        self.assertFalse(task['network_options']['joint_pose_search'])
        self.assertEqual(source,before)

    def test_other_job_is_not_accepted(self):
        self.store.draft(self.key,self.request(poses=poses(self.source['solution'])))
        with self.assertRaisesRegex(ValueError,'不一致'):
            self.store.validate(self.key,self.request(1),dict(id='unbound',state='completed',result=self.result))

    def test_cancelled_attempt_survives_reload_with_version_and_result(self):
        import threading
        self.store.draft(self.key,self.request(poses=poses(self.source['solution'])))
        task=self.store.planning_input(self.key,1);cancel=threading.Event();cancel.set()
        result=solve_network(task,cancel)
        job=dict(id='cancelled-qa-job',state='cancelled',result=result,request=task,error=None)
        self.store.record_attempt(self.key,1,job)
        self.store.record_attempt(self.key,1,job)
        reopened=FittingEditor(self.temp.name)
        self.assertEqual(reopened.item(self.key)['attempt']['state'],'cancelled')
        self.assertIsNone(reopened.item(self.key)['quality'])
        exported=reopened.export()['attempts']
        self.assertEqual(len(exported),1);self.assertEqual(exported[0]['revision'],1)
        self.assertEqual(exported[0]['body']['result']['termination'],'cancelled')
        wrong=copy.deepcopy(job);wrong['id']='wrong-job';wrong['request']['planner_options']['seed']+=1
        with self.assertRaisesRegex(ValueError,'不一致'):self.store.record_attempt(self.key,1,wrong)

    def test_rejection_and_note_are_not_new_adoption_events(self):
        self.store.adopt(self.key,self.request())
        self.store.note(self.key,self.request(1,note='QA annotation'))
        events=self.store.export()['edits']
        self.assertEqual([e['event'] for e in events],['adopt','note'])
        self.assertEqual(events[-1]['action'],'adopted')
        self.store.record_rejection(self.key,2,'QA installation zone rejection')
        self.assertIn('installation zone',self.store.item(self.key)['attempt']['error'])

    def test_background_result_is_archived_without_browser_polling(self):
        from network_jobs import JobManager
        manager=JobManager(workers=1,storage=Path(self.temp.name)/'jobs')
        self.addCleanup(manager.pool.shutdown)
        self.store.draft(self.key,self.request(poses=poses(self.source['solution'])))
        job=self.store.start_job(self.key,1,manager)
        # No /attempt or frontend polling: the worker completion callback must archive.
        manager.pool.shutdown(wait=True)
        reopened=FittingEditor(self.temp.name)
        attempts=reopened.export()['attempts']
        self.assertEqual(len(attempts),1);self.assertEqual(attempts[0]['id'],job['id'])
        self.assertEqual(attempts[0]['body']['state'],'completed')
        self.assertTrue(attempts[0]['body']['result']['solutions'])
        self.assertIsNone(reopened.item(self.key)['quality'])  # no fabricated human adoption

    def test_interrupted_bound_job_is_recovered_on_export_sync(self):
        from network_jobs import JobManager
        self.store.draft(self.key,self.request(poses=poses(self.source['solution'])))
        task=self.store.planning_input(self.key,1);jobid=uuid.uuid4().hex
        folder=Path(self.temp.name)/'jobs';folder.mkdir()
        record=dict(id=jobid,state='running',result=None,request=task,updated=1,progress={})
        (folder/(jobid+'.json')).write_text(json.dumps(record),'utf-8')
        with self.store.archive.connect() as db:
            db.execute('INSERT INTO fe_jobs VALUES(?,?,?,?,?)',(jobid,self.key,1,self.store.archive.put(task),1))
        manager=JobManager(storage=folder);self.addCleanup(manager.pool.shutdown)
        reopened=FittingEditor(self.temp.name);reopened.synchronize(manager)
        attempts=reopened.export()['attempts']
        self.assertEqual(attempts[0]['body']['state'],'interrupted')
        self.assertEqual(attempts[0]['revision'],1)

    def test_immutable_and_invalid_pose(self):
        source=copy.deepcopy(self.source);fid=movable(source)[0]
        source['input']['locked_fittings']=[{k:source['solution']['fittings'][0][k] for k in ('id','kind','center','orientation','group')}]
        changes=poses(source['solution']);changes[fid]['center'][0]+=1
        with self.assertRaisesRegex(ValueError,'不能移动'):prepare(source,changes)
        changes=poses(self.source['solution']);changes[fid]['center'][0]=float('nan')
        with self.assertRaises(ValueError):prepare(self.source,changes)

    def test_mounted_contacts_survive_normalization_and_explicit_layout(self):
        p=copy.deepcopy(self.result['input']);solution=copy.deepcopy(self.result['solutions'][0])
        p,catalogue=normalize(p);port=p['ports'][0];elbow=next(mounted_elbows(port,catalogue))
        fits=solution['fittings']+[elbow]
        edges=[[elbow['ports'][1]['id'] if v==port['id'] else v for v in e] for e in solution['connections']]
        p['locked_fittings']=[{k:f[k] for k in ('id','kind','center','orientation','group')}|({'mount':f['mount']} if f.get('mount') else {}) for f in fits]
        p['connections']=edges;p,catalogue=normalize(p)
        layout=next(group_layouts(p['ports'],p,catalogue,port['group']))
        self.assertEqual(mounting_edges(p,layout['fittings']),[[port['id'],elbow['ports'][0]['id']]])
        self.assertFalse(any(f.get('sealed_port')==elbow['ports'][0]['id'] for f in layout['fittings']))
        source=dict(input=self.result['input'],solution=dict(fittings=fits,connections=edges))
        changes=poses(source['solution']);changes[elbow['id']]['center'][0]+=2
        with self.assertRaisesRegex(ValueError,'不能移动'):prepare(source,changes)


if __name__=='__main__':unittest.main()
