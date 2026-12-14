"""Installed route length, seat boundaries and old-record reconstruction."""
import copy,io,json,tempfile,unittest,zipfile
from pathlib import Path
from fittings import connection_length_metrics,instance,mounted_elbows,plug_for,specs
from evaluation import config,frontier,score

class ConnectionLengthTests(unittest.TestCase):
    def port(self,insertion=12):
        return dict(id='A',group='G',position=[0,0,0],axis=[1,0,0],insertion_mm=insertion,
                    seat=[-insertion,0,0])

    def length(self,fits,**kw):return connection_length_metrics(100,fits,**kw)

    def test_inline_elbow_uses_two_arms_and_does_not_repeat_insertions(self):
        f=instance('elbow','E',[0,0,0]);m=self.length([f])
        self.assertEqual(m['fitting_length_mm'],2*(32-12))
        self.assertEqual(m['connection_length_mm'],140)
        self.assertEqual(m['tube_length_mm'],100)

    def test_device_elbow_uses_the_same_device_seat_as_direct_tube(self):
        for insertion in (0,12,19):
            p=self.port(insertion);f=next(mounted_elbows(p,specs()))
            m=self.length([f],device_ports=[p],edges=[['A-E/1','B']])
            self.assertEqual(m['fitting_length_mm'],32+20+insertion)
            self.assertEqual(m['fitting_length_breakdown'][0]['device_seat_extension_mm'],insertion)

    def test_missing_device_boundary_is_not_silently_zero(self):
        with self.assertRaises(ValueError):self.length([next(mounted_elbows(self.port(),specs()))])

    def test_translation_rotation_and_custom_dimensions(self):
        custom=specs(8,{'elbow':dict(arm_mm=40,insertion_mm=15)})['elbow']
        for orientation in range(24):
            f=instance('elbow','E',[23,-81,34],orientation,custom)
            self.assertAlmostEqual(self.length([f])['fitting_length_mm'],50)

    def test_tee_shared_junction_is_counted_once(self):
        f=instance('tee','T',[0,0,0])
        self.assertEqual(self.length([f])['fitting_length_mm'],60)
        m=self.length([f,plug_for(f,f['ports'][2])],edges=[['A','T/0'],['T/1','B']])
        self.assertEqual(m['fitting_length_mm'],40)

    def test_manifold_shared_trunk_and_unused_branches(self):
        f=instance('manifold4','M',[0,0,0])
        self.assertEqual(self.length([f])['fitting_length_mm'],5*20+3*70)
        m=self.length([f],edges=[['A','M/0'],['M/1','B'],['M/4','C']])
        self.assertEqual(m['fitting_length_mm'],3*20+3*70)
        self.assertEqual(m['fitting_length_breakdown'][0]['shared_trunk_mm'],210)

    def test_empty_and_unused_fittings_have_no_phantom_length(self):
        self.assertEqual(self.length([])['connection_length_mm'],100)
        self.assertEqual(self.length([instance('tee','T',[0,0,0])],edges=[])['fitting_length_mm'],0)

    def test_shorter_tube_is_not_a_free_fitting_in_score_or_frontier(self):
        base=dict(length_mm=100,bend_count=0,fitting_count=0,connection_count=2,
                  large_c_burden=0,large_b_burden=0,straight_margin_mm=0)
        direct={**base,**connection_length_metrics(100,[])}
        adapted={**base,'length_mm':80,'fitting_count':1,
                 **connection_length_metrics(80,[instance('elbow','E',[0,0,0])])}
        cfg=config({'profile':'shortest'});ref=dict(length_mm=100,count_scale=1)
        self.assertLess(score(direct,cfg,ref)['score'],score(adapted,cfg,ref)['score'])
        both=[dict(id='direct',metrics=direct),dict(id='elbow',metrics=adapted)]
        self.assertEqual([s['id'] for s in frontier(both)],['direct'])

    def test_legacy_metric_only_input_has_an_explicit_fallback(self):
        old=dict(length_mm=100,bend_count=0,fitting_count=0,connection_count=2,
                 large_c_burden=0,large_b_burden=0)
        result=score(old,config({'profile':'shortest'}),dict(length_mm=100,count_scale=1))
        self.assertEqual(result['score'],1)
        self.assertEqual(result['length_cost_policy'],'tube_developed_length/1.0')

    def test_screenshot_case_corrected_ranking_and_export_keep_tube_ybc(self):
        from network_jobs import rerank_result,export_zip
        root=Path(__file__).resolve().parent.parent/'bending_demo/test_fixtures'
        item=json.loads((root/'connection_geometry.json').read_text('utf-8'))
        result=json.loads((root/'connection_evaluation.json').read_text('utf-8'))
        before=copy.deepcopy(result)
        original=copy.deepcopy(item['source']['solution']);original['id']='with-elbow'
        direct=copy.deepcopy(item['state']['solution']);direct['id']='direct'
        result['solutions']=[original,direct];result['initial_solution']=None
        ybc={s['id']:[t['rows'] for t in s['tubes']] for s in result['solutions']}
        ranked=rerank_result(result,item['source']['input']['evaluation'])
        self.assertEqual(ranked['solutions'][0]['id'],'direct')
        self.assertAlmostEqual(original['metrics']['fitting_length_mm'],124)
        self.assertAlmostEqual(direct['metrics']['fitting_length_mm'],60)
        self.assertAlmostEqual(direct['metrics']['connection_length_mm']-original['metrics']['connection_length_mm'],2.1460183660254)
        for s in ranked['solutions']:self.assertEqual([t['rows'] for t in s['tubes']],ybc[s['id']])
        with zipfile.ZipFile(io.BytesIO(export_zip(ranked,'direct'))) as z:
            lengths=json.loads(z.read('connection_lengths.json'))
            self.assertAlmostEqual(lengths['connection_length_mm'],1386.7039562836387)
            self.assertAlmostEqual(lengths['tube_length_mm'],1326.7039562836387)

    def test_editor_reads_derive_current_lengths_without_rewriting_original(self):
        from fitting_editor import FittingEditor
        root=Path(__file__).resolve().parent.parent/'bending_demo/test_fixtures'
        item=json.loads((root/'connection_geometry.json').read_text('utf-8'))
        with tempfile.TemporaryDirectory() as directory:
            store=FittingEditor(directory)
            key=store.register(item['source']['input'],item['source']['solution'],{'actor':'qa'})
            old=copy.deepcopy(store.source(key));revision=store.latest(key)[0]
            current=store.item(key)
            self.assertAlmostEqual(current['quality']['fitting_length_mm'],124)
            self.assertEqual(store.source(key),old)
            self.assertEqual(store.latest(key)[0],revision)

    def test_optional_adapter_removal_keeps_other_poses_and_connections(self):
        from layout_search import adapter_removal_neighbours,proposal_key
        from network_planner import normalize
        root=Path(__file__).resolve().parent.parent/'bending_demo/test_fixtures'
        item=json.loads((root/'connection_geometry.json').read_text('utf-8'));s=item['source']['solution']
        p,_=normalize(item['source']['input'])
        combo=[dict(fittings=s['fittings'],edges=s['connections'],layout_method='tee + port elbow')]
        original=copy.deepcopy(combo)
        proposals=adapter_removal_neighbours(combo,{'score':1},p)
        self.assertEqual(len(proposals),1)
        new=proposals[0];self.assertEqual(new['action'],'remove_port_elbow')
        self.assertEqual(new['combo'][0]['fittings'],[s['fittings'][0]])
        self.assertEqual(new['combo'][0]['edges'],item['state']['solution']['connections'])
        self.assertEqual(combo,original)
        # A declared requirement, fixed fitting or explicit topology is retained.
        required=copy.deepcopy(p);next(x for x in required['ports'] if x['id']=='ACT-A')['adapter']='required'
        self.assertFalse(adapter_removal_neighbours(combo,{'score':1},required))
        self.assertFalse(adapter_removal_neighbours(combo,{},p))
        self.assertFalse(adapter_removal_neighbours(combo,{'score':1},{**p,'connections':s['connections']}))
        fixed=copy.deepcopy(combo);fixed[0]['fittings'][1]['locked']=True
        self.assertFalse(adapter_removal_neighbours(fixed,{'score':1},p))

    def test_adapter_only_network_also_compares_a_direct_connection(self):
        from layout_search import neighbours
        from network_planner import normalize
        from test_port_adapter_edit import fixture
        raw=fixture();raw['ports'][0]['adapter']='auto';p,cat=normalize(raw)
        f=next(mounted_elbows(p['ports'][0],cat))
        combo=[dict(fittings=[f],edges=[['A-E/1','B']],layout_method='direct + port elbow')]
        proposals=neighbours(combo,{'score':1},p,cat)
        self.assertEqual(len(proposals),1)
        self.assertEqual(proposals[0]['combo'][0]['fittings'],[])
        self.assertEqual(proposals[0]['combo'][0]['edges'],[['A','B']])

if __name__=='__main__':unittest.main()
