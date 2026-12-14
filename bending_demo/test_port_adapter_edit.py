"""Physical device adapters, immutable originals and reversible topology edits."""
import copy,tempfile,unittest,uuid
from fitting_editor import FittingEditor,poses,prepare,original_adapters
from fittings import mounting_edges
from network_planner import solve_network,verify_solution


def fixture():
    return dict(name='device elbow test',ports=[
        dict(id='A',position=[0,0,0],axis=[1,0,0],group='G',min_straight_mm=10),
        dict(id='B',position=[300,0,0],axis=[-1,0,0],group='G',min_straight_mm=10)],
        obstacles=[],diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2,
        algorithm='templates',planner_options=dict(seed=7,time_limit_s=.4,max_iterations=12000,attempts=1),
        network_options=dict(time_limit_s=4,max_layouts=1,stop_after_first_solution=True),evaluation=dict(profile='balanced'))


class PortAdapterEditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.original=solve_network(fixture())

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.editor=FittingEditor(self.tmp.name)
        self.key=self.editor.register(self.original['input'],self.original['solutions'][0],{'actor':'qa'})
        self.source=copy.deepcopy(self.editor.source(self.key))

    def request(self,**kw):
        return dict(expected_revision=self.editor.latest(self.key)[0],request_id=uuid.uuid4().hex,**kw)

    def direction(self,port='A',axis=(0,1,0)):
        choice=next(x for x in self.editor.item(self.key)['port_adapter_choices'] if x['device_port']==port)
        return next(x['orientation'] for x in choice['orientations'] if x['direction']==list(axis))

    def add(self,port='A',axis=(0,1,0)):
        return self.editor.set_adapter(self.key,self.request(device_port=port,orientation=self.direction(port,axis)))

    def test_add_rotate_remove_restores_connections_without_rewriting_original(self):
        item=self.add();adapter=next(f for f in item['fittings'] if f.get('mount'))
        self.assertEqual(adapter['ports'][0]['position'],[0,0,0])
        self.assertEqual(adapter['ports'][0]['axis'],[-1,0,0])
        self.assertEqual(adapter['ports'][1]['axis'],[0,1,0])
        self.assertEqual(item['connections'],[['A-E/1','B']])
        self.assertEqual(item['state']['action'],'draft');self.assertIsNone(item['quality'])
        with self.assertRaises(ValueError):self.editor.adopt(self.key,self.request())
        rotated=self.add(axis=(0,0,1))
        self.assertEqual(rotated['fittings'][0]['center'],adapter['center'])
        self.assertEqual(rotated['fittings'][0]['ports'][1]['axis'],[0,0,1])
        removed=self.editor.set_adapter(self.key,self.request(device_port='A',orientation=None))
        self.assertEqual(removed['fittings'],[])
        self.assertEqual(removed['connections'],self.source['solution']['connections'])
        self.assertEqual(self.editor.source(self.key),self.source)

    def test_real_recompute_keeps_mating_contact_and_records_validated_result(self):
        self.add();task=self.editor.planning_input(self.key,1)
        self.assertEqual(task['initial_tubes'],[])
        self.assertEqual(task['planner_options'],self.source['input']['planner_options'])
        result=solve_network(task);self.assertTrue(result['solutions'])
        best=result['solutions'][0];self.assertTrue(verify_solution(copy.deepcopy(best),task))
        self.assertEqual(mounting_edges(task,best['fittings']),[['A','A-E/0']])
        self.assertEqual(best['metrics']['port_elbow_count'],1)
        self.assertFalse(any(f.get('sealed_port')=='A-E/0' for f in best['fittings']))
        job=dict(id='port-adapter-test',state='completed',request=task,result=result)
        self.editor.record_attempt(self.key,1,job)
        item=self.editor.validate(self.key,self.request(),job)
        self.assertEqual(item['state']['action'],'validated')
        self.editor.adopt(self.key,self.request())
        reopened=FittingEditor(self.tmp.name).item(self.key)
        self.assertEqual(reopened['state']['action'],'adopted')
        self.assertEqual(reopened['connections'],task['connections'])
        self.assertEqual(self.editor.source(self.key),self.source)

    def test_undo_restores_adapter_choice_and_free_poses_together(self):
        self.add();original=poses(self.source['solution'])
        item=self.editor.draft(self.key,self.request(poses=original,port_adapters=original_adapters(self.source),reason='undo'))
        self.assertEqual(item['connections'],self.source['solution']['connections'])
        self.assertEqual(item['state']['poses'],original)
        self.assertEqual(len(self.editor.planning_input(self.key,2)['initial_tubes']),1)

    def test_generic_pose_edit_cannot_move_mounted_inlet(self):
        item=self.add();changes=copy.deepcopy(item['state']['poses']);changes['A-E']['center'][0]+=1
        with self.assertRaisesRegex(ValueError,'不能移动'):
            self.editor.draft(self.key,self.request(poses=changes))
        self.assertEqual(self.editor.latest(self.key)[0],1)

    def test_invalid_direction_unknown_port_and_collision_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'不存在'):
            self.editor.set_adapter(self.key,self.request(device_port='missing',orientation=0))
        with self.assertRaisesRegex(ValueError,'垂直'):
            self.editor.set_adapter(self.key,self.request(device_port='A',orientation=0))
        with self.assertRaisesRegex(ValueError,'无效'):
            self.editor.set_adapter(self.key,self.request(device_port='A',orientation=True))
        item=self.add();blocked=copy.deepcopy(self.source)
        blocked['input']['obstacles']=[dict(id='blocking-wall',min=[20,-12,-12],max=[45,12,12])]
        with self.assertRaisesRegex(ValueError,'冲突'):
            prepare(blocked,item['state']['poses'],strict=True,port_adapters=item['port_adapters'])

    def test_required_and_explicitly_locked_adapters_keep_their_constraints(self):
        self.add();task=self.editor.planning_input(self.key,1);result=solve_network(task)
        source=dict(input=copy.deepcopy(task),solution=copy.deepcopy(result['solutions'][0]))
        source['input']=copy.deepcopy(self.source['input'])
        source['input']['ports'][0]['adapter']='required'
        with self.assertRaisesRegex(ValueError,'不能移除'):
            prepare(source,{},port_adapters={})
        source['input']=copy.deepcopy(task)
        source['input']['ports'][0]['adapter']='auto'
        with self.assertRaisesRegex(ValueError,'锁定'):
            prepare(source,{},port_adapters={})

    def test_legacy_draft_after_adapter_edit_keeps_the_current_adapter(self):
        item=self.add();again=self.editor.draft(self.key,self.request(poses=item['state']['poses']))
        self.assertEqual(again['port_adapters'],item['port_adapters'])
        self.assertEqual(again['connections'],item['connections'])

    def test_adapter_request_retry_is_idempotent_after_later_edits(self):
        from review_store import Conflict
        request=self.request(device_port='A',orientation=self.direction())
        self.editor.set_adapter(self.key,request)
        self.add(axis=(0,0,1))
        retry=self.editor.set_adapter(self.key,request)
        self.assertEqual(retry['revision'],2)
        self.assertEqual(retry['fittings'][0]['ports'][1]['axis'],[0,0,1])
        with self.assertRaises(Conflict):
            self.editor.set_adapter(self.key,{**request,'orientation':self.direction(axis=(0,-1,0))})
        with self.assertRaises(Conflict):
            self.editor.set_adapter(self.key,{**request,'request_id':uuid.uuid4().hex})

    def test_workbench_export_replays_the_original_and_changed_topology_separately(self):
        import io,json,zipfile
        from network_jobs import rerank_result,export_zip
        original_job=dict(id='qa-port-export',state='completed',request=fixture(),result=copy.deepcopy(self.original))
        item=self.editor.register_job(original_job,self.original['solutions'][0]['id'])
        self.key=item['id'];source=copy.deepcopy(self.editor.source(self.key))
        self.add();task=self.editor.planning_input(self.key,1);result=solve_network(task)
        job=dict(id='qa-port-export-recompute',state='completed',request=task,result=result)
        self.editor.record_attempt(self.key,1,job);self.editor.validate(self.key,self.request(),job)
        adopted=self.editor.adopt(self.key,self.request());adopted_revision=adopted['revision']
        self.add(axis=(0,0,1))
        for original,identifier in ((False,'M01'),(True,'R00')):
            restored=self.editor.workbench_result(self.key,original=original,revision=adopted_revision)
            rerank_result(restored,{'profile':'balanced','compactness_weight':.2})
            with zipfile.ZipFile(io.BytesIO(export_zip(restored,identifier))) as package:
                self.assertIsNone(package.testzip())
                exported=json.loads(package.read('result.json'));p=json.loads(package.read('task.json'))
                candidate=exported['solutions'][0]
                self.assertTrue(verify_solution(copy.deepcopy(candidate),p))
                self.assertEqual(candidate['metrics']['port_elbow_count'],0 if original else 1)
                self.assertEqual(candidate['connections'],source['solution']['connections'] if original else task['connections'])
                self.assertEqual(len([n for n in package.namelist() if n.startswith('YBC/')]),1)
                self.assertFalse(exported['machine_ready'])
        self.assertEqual(self.editor.source(self.key),source)

    def test_oblique_port_is_explicitly_unavailable_in_orthogonal_catalogue(self):
        source=copy.deepcopy(self.source);source['input']['ports'][0]['axis']=[1,1,0]
        row=self.editor.adapter_choices(source)[0]
        self.assertEqual(row['device_port'],'A');self.assertEqual(row['orientations'],[])


if __name__=='__main__':unittest.main()
