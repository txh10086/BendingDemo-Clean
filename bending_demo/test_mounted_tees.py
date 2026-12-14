"""Physical two-outlet mounts, topology preservation and versioned delivery."""
import copy,hashlib,io,json,tempfile,unittest,uuid,zipfile
import fitting_catalog as fc
from fittings import check_topology,fitting_layout_valid,mounting_edges,locked_instance
from network_planner import normalize,solve_network,verify_solution
from fitting_editor import FittingEditor,poses,original_adapters,prepare
from network_jobs import export_zip
from mounted_tees import collapsed_layouts,eligible


def fixture():
    return dict(name='直装三通 · 三口直线分支检查',fitting_catalog=fc.VERSION,
        ports=[dict(id='S',position=[0,0,0],axis=[1,0,0],group='G',port_thread='Rc1/4',adapter='direct'),
               dict(id='B',position=[18.5,300,0],axis=[0,-1,0],group='G',port_thread='Rc1/4',adapter='direct'),
               dict(id='C',position=[18.5,-300,0],axis=[0,1,0],group='G',port_thread='Rc1/4',adapter='direct')],
        obstacles=[],diameter_mm=8,wall_mm=1,radius_mm=25,min_straight_mm=2,clearance_mm=2,
        algorithm='templates',routing_style='equipment_axes_90deg',local_spatial_bends=False,
        planner_options=dict(seed=7,time_limit_s=1,max_iterations=12000,attempts=1),
        network_options=dict(time_limit_s=30,max_layouts=16,beam_width=2,allow_kinds=['tee','union','elbow'],stop_after_first_solution=True),
        evaluation=dict(profile='balanced'))


def fixed_fixture():
    raw=fixture();p,c=normalize(raw)
    tee=next(f for f in fc.mounted(p['ports'][0],c,'tee','T') if f['ports'][1]['axis']==[0,1,0])
    fits=[tee]+[next(fc.mounted(port,c,'union')) for port in p['ports'][1:]]
    raw['locked_fittings']=[{k:copy.deepcopy(f[k]) for k in ('id','kind','center','orientation','group','part_number','mount')} for f in fits]
    raw['connections']=[['T/1','B-E/1'],['T/2','C-E/1']]
    return raw


class MountedTeeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result=solve_network(fixed_fixture())
        assert cls.result['solutions'],cls.result['failures']

    def test_original_step_catalogue_assets_stay_byte_identical(self):
        self.assertEqual(len(fc.registry(fc.STEP_VERSION)['models']),21)
        for row in fc.registry(fc.STEP_VERSION)['models']:
            n=row['part_number']
            for fetch in (fc.model_bytes,fc.step_bytes,fc.display_bytes,fc.validation_bytes):
                self.assertEqual(fetch(n,fc.VERSION),fetch(n,fc.STEP_VERSION))

    def test_assembly_ports_and_seven_closed_solids(self):
        item=fc.model('CBTM8M-4R-S316');fine=fc.validation_model('CBTM8M-4R-S316')
        self.assertEqual(len(item['geometry']['children']),7)
        self.assertEqual(len(fine['geometry']['children']),7)
        self.assertEqual([p['kind'] for p in item['ports']],['male_thread','tube_socket','tube_socket'])
        self.assertEqual([list(p['position']) for p in item['ports']],[[24.5,0,0],[0,-29,0],[0,29,0]])
        self.assertEqual([p['insertion_mm'] for p in item['ports']],[0,16.2,16.2])
        p,c=normalize(fixture());f=next(fc.mounted(p['ports'][0],c,'tee','T'))
        self.assertEqual(mounting_edges(p,[f]),[['S','T/0']])

    def test_two_routes_pass_fine_geometry_ybc_and_length_accounting(self):
        r=copy.deepcopy(self.result);s=r['solutions'][0]
        self.assertTrue(verify_solution(s,r['input']));self.assertEqual(len(s['tubes']),2)
        self.assertEqual(s['metrics']['port_tee_count'],1)
        self.assertEqual(s['metrics']['fitting_count'],3)
        self.assertAlmostEqual(s['metrics']['connection_length_mm'],618.5,places=5)
        self.assertEqual(s['geometry_validation']['status'],'PASS')
        self.assertFalse(r['machine_ready'])

    def test_wrong_thread_diameter_and_old_catalogue_rejected(self):
        for diameter,thread,version in [(10,'Rc1/4',fc.VERSION),(8,'Rc3/8',fc.VERSION),(8,'Rc1/4',fc.STEP_VERSION)]:
            with self.subTest(diameter=diameter,thread=thread,version=version),self.assertRaises(ValueError):
                fc.spec_for('tee',diameter,thread,version=version)
        raw=fixture();raw['fitting_catalog']=fc.STEP_VERSION;raw['network_options']['direct_mount_tees']=True
        with self.assertRaises(ValueError):normalize(raw)

    def test_original_installation_clearance_is_not_relaxed(self):
        raw=fixture();raw['ports'][0]['owner']='device'
        raw['obstacles']=[dict(id='device/body',min=[-20,-50,-50],max=[0,50,50])]
        p,c=normalize(raw)
        for f in fc.mounted(p['ports'][0],c,'tee','T'):
            self.assertFalse(fitting_layout_valid([f],p))
        # Explicitly different input for a positive installation fixture;
        # never applied as an automatic change to a user's source task.
        raw['ports'][0]['thread_engagement_mm']=4
        p,c=normalize(raw)
        self.assertTrue(all(fitting_layout_valid([f],p) for f in fc.mounted(p['ports'][0],c,'tee','T')))

    def test_locked_explicit_required_and_scanned_hardware_keep_their_semantics(self):
        p,c=normalize(fixture());port=p['ports'][0]
        self.assertTrue(eligible(port,p))
        for change in [dict(adapter='required'),dict(scan_contact_mode='existing_fitting'),dict(port_thread='Rc3/8')]:
            self.assertFalse(eligible({**port,**change},p))
        self.assertFalse(eligible(port,{**p,'connections':[['A','B']]}))
        self.assertFalse(eligible(port,{**p,'network_options':{**p['network_options'],'direct_mount_tees':False}}))
        # A locked free tee must not be collapsed even without explicit wiring.
        from fittings import instance
        f=instance('tee','T',[50,0,0],0,c['tee'],'G',True)
        layout=dict(fittings=[f],edges=[['S','T/0'],['B','T/1'],['C','T/2']],layout_method='fixture')
        self.assertEqual(list(collapsed_layouts(layout,p['ports'],p,c)),[])

    def test_manual_tee_rotation_preserves_two_connections_and_original(self):
        r=copy.deepcopy(self.result);raw=fixture();p,_=normalize(raw)
        # Register this verified geometry as an automatic result so the mount
        # is editable; the explicit fixture used only to construct it stays fixed.
        with tempfile.TemporaryDirectory() as folder:
            ed=FittingEditor(folder);key=ed.register(p,r['solutions'][0],dict(actor='qa'))
            before=ed.source(key);item=ed.item(key);tee=next(f for f in item['fittings'] if f['id']=='T')
            choices=next(x for x in item['port_adapter_choices'] if x['device_port']=='S')
            self.assertEqual(choices['mounted_kind'],'tee');self.assertTrue(choices['required'])
            self.assertEqual(len(choices['orientations']),4)
            orientation=next(x['orientation'] for x in choices['orientations'] if x['orientation']!=tee['orientation'])
            request=lambda **kw:dict(expected_revision=ed.latest(key)[0],request_id=uuid.uuid4().hex,**kw)
            draft=ed.set_adapter(key,request(device_port='S',orientation=orientation))
            self.assertEqual(draft['connections'],before['solution']['connections'])
            self.assertEqual(next(f for f in draft['fittings'] if f['id']=='T')['part_number'],'CBTM8M-4R-S316')
            self.assertIsNone(draft['quality']);self.assertEqual(ed.source(key),before)
            with self.assertRaises(ValueError):ed.adopt(key,request())
            with self.assertRaises(ValueError):ed.set_adapter(key,request(device_port='S',orientation=None))
            restored=ed.set_adapter(key,request(device_port='S',orientation=tee['orientation']))
            task=ed.planning_input(key,restored['revision']);answer=solve_network(task)
            self.assertTrue(answer['solutions']);self.assertTrue(verify_solution(answer['solutions'][0],task))

    def test_export_contains_original_tee_step_and_exact_assembly_pose(self):
        r=self.result
        with zipfile.ZipFile(io.BytesIO(export_zip(r))) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read('manufacturer_models/hylok_CBTM8M-4R-S316.stp'),fc.step_bytes('CBTM8M-4R-S316'))
            self.assertEqual(json.loads(z.read('geometry_validation.json'))['status'],'PASS')
            placements=json.loads(z.read('fitting_instances.json'))
            row=next(x for x in placements if x['part_number']=='CBTM8M-4R-S316')
            fit=next(f for f in r['solutions'][0]['fittings'] if f['id']==row['id'])
            for native,port in zip(([0,-24.5,0],[-29,0,0],[29,0,0]),fit['ports']):
                actual=[sum(row['native_to_world'][i][j]*native[j] for j in range(3))+row['native_to_world'][i][3] for i in range(3)]
                for a,b in zip(actual,port['position']):self.assertAlmostEqual(a,b,places=6)

    def test_old_step_result_still_has_fine_check_and_step_export(self):
        from test_manufacturer_fittings import task
        raw=task();raw['fitting_catalog']=fc.STEP_VERSION
        r=solve_network(raw);self.assertTrue(r['solutions'])
        self.assertEqual(r['solutions'][0]['geometry_validation']['status'],'PASS')
        with zipfile.ZipFile(io.BytesIO(export_zip(r))) as z:self.assertIn('fitting_instances.json',z.namelist())


if __name__=='__main__':unittest.main()
