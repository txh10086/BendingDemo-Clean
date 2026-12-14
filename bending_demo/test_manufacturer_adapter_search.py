"""Automatic real elbows must receive a route attempt without changing user constraints."""
import copy,unittest
import fitting_catalog as fc
from fittings import fitting_layout_valid,check_topology
from layout_search import LayoutSearch,manufacturer_adapter_neighbours,signature
from network_planner import normalize
from test_port_adapter_edit import fixture

class ManufacturerAdapterSearchTests(unittest.TestCase):
    def setup_layout(self):
        raw=fixture();raw['fitting_catalog']=fc.VERSION
        raw['ports'][0]['adapter']='auto';raw['ports'][1].update(position=[160,130,0],axis=[0,-1,0])
        raw['network_options'].update(layout_strategy='feedback',max_layouts=24,stop_after_first_solution=False)
        p,c=normalize(raw)
        layouts=fc.adapter_layouts(dict(fittings=[],edges=[['A','B']],layout_method='direct'),p['ports'],p,c)
        return p,c,layouts

    def test_real_straight_does_not_satisfy_elbow_seed_coverage(self):
        p,c,layouts=self.setup_layout();s=LayoutSearch(p,c,[layouts])
        mandatory=s.seeds[:s.initial_seeds]
        self.assertTrue(any(f['kind']=='elbow' for combo in mandatory for l in combo for f in l['fittings']))

    def test_verified_layout_can_add_elbow_and_keeps_other_hardware_and_edges(self):
        p,c,ls=self.setup_layout();combo=(ls[0],);before=copy.deepcopy(combo)
        options=manufacturer_adapter_neighbours(combo,dict(score=1),p,c)
        self.assertTrue(options);self.assertEqual(combo,before)
        for item in options:
            fits=item['combo'][0]['fittings']
            self.assertEqual(item['combo'][0]['edges'],combo[0]['edges'])
            self.assertEqual(fits[1],combo[0]['fittings'][1])
            self.assertEqual(fits[0]['part_number'],'SS-8M0-2-4RT')
            self.assertTrue(fitting_layout_valid(fits,p));check_topology(p,fits,item['combo'][0]['edges'])

    def test_direct_locked_and_explicit_connections_are_preserved(self):
        for mode in ('direct','locked','explicit'):
            p,c,ls=self.setup_layout();combo=(ls[0],)
            if mode=='direct':p['ports'][0]['adapter']='direct'
            if mode=='locked':combo[0]['fittings'][0]['locked']=True
            if mode=='explicit':p['connections']=combo[0]['edges']
            with self.subTest(mode=mode):self.assertEqual(manufacturer_adapter_neighbours(combo,dict(score=1),p,c),[])

    def test_required_elbow_can_rotate_but_cannot_be_removed(self):
        p,c,ls=self.setup_layout();p['ports'][0]['adapter']='required'
        combo=(next(l for l in ls if l['fittings'][0]['kind']=='elbow'),)
        options=manufacturer_adapter_neighbours(combo,dict(score=1),p,c)
        self.assertTrue(options)
        self.assertTrue(all(v['combo'][0]['fittings'][0]['kind']=='elbow' for v in options))
        self.assertTrue(all(signature(v['combo'])!=signature(combo) for v in options))

    def test_colliding_adapter_never_enters_feedback(self):
        p,c,ls=self.setup_layout();combo=(ls[0],)
        # A wall covering all proposed hardware; reject rather than waive contact.
        p['obstacles']=[dict(id='other-device',min=[-100,-100,-100],max=[400,400,100])]
        self.assertEqual(manufacturer_adapter_neighbours(combo,dict(score=1),p,c),[])

    def test_existing_feedback_slot_can_compare_outlets_before_all_regions(self):
        p,c,ls=self.setup_layout();combo=(ls[0],);s=LayoutSearch(p,c,[ls])
        s.issued=2;s.seed_index=0;s.initial_seeds=len(s.seeds);s.has_solution=True
        option=manufacturer_adapter_neighbours(combo,dict(score=1),p,c)[0]
        option.update(parent_rank=(0,1),parent=1,reuse=[]);s.enqueue(option)
        self.assertEqual(s.next()['action'],'change_port_adapter')

    def test_second_local_slot_after_complete_keeps_shorter_tee_candidate_eligible(self):
        p,c,ls=self.setup_layout();s=LayoutSearch(p,c,[ls]);s.issued=3;s.has_solution=True
        elbow=manufacturer_adapter_neighbours((ls[0],),dict(score=1),p,c)[0]
        elbow.update(parent_rank=(0,1),parent=1,reuse=[])
        tee={**elbow,'action':'align','signature':'aligned-tee',
             'predicted_cost':elbow['predicted_cost']-.1,'repair_priority':-1}
        s.enqueue(elbow);s.enqueue(tee)
        self.assertEqual(s.next()['signature'],'aligned-tee')

if __name__=='__main__':unittest.main()
