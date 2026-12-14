import copy,tempfile,unittest
from pathlib import Path
from auto_experiment import initialize,plan,write,summarize,COSTS
from evaluation import config,score

class AutomaticExperimentTests(unittest.TestCase):
    def test_both_styles_same_physical_inputs_without_human_gate(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);protocol=initialize(root);specs=plan(root,'screen')
            self.assertFalse(protocol['human_evaluation']);self.assertEqual(len(specs),120)
            grouped={}
            for s in specs:grouped.setdefault((s['scene'],s['algorithm'],s['seed']),{})[s['style']]=s
            for pair in grouped.values():
                a=copy.deepcopy(pair['spatial']['input']);b=copy.deepcopy(pair['orthogonal']['input'])
                self.assertEqual(a.pop('routing_style'),'algorithm_default')
                self.assertEqual(b.pop('routing_style'),'equipment_axes_90deg');self.assertEqual(a,b)
    def test_shortest_has_no_implicit_bend_or_regularity_penalty(self):
        from network_examples import EXAMPLES
        from network_planner import normalize
        from evaluation import reference
        p,_=normalize(EXAMPLES[0]);cfg=config({'profile':'shortest'})
        self.assertEqual(cfg['weights']['length'],1);self.assertEqual(sum(cfg['weights'].values()),1)
        a=dict(length_mm=100,bend_count=6,fitting_count=1,connection_count=6,large_c_burden=0,large_b_burden=0)
        b={**a,'length_mm':110,'bend_count':1}
        ref=reference([[x['position'] for x in p['ports']]])
        self.assertLess(score(a,cfg,ref)['score'],score(b,cfg,ref)['score'])
        self.assertEqual(cfg['regularity_weight'],0);self.assertEqual(config({'profile':'length_bends'})['weights'],COSTS['length_bends']['weights'])
    def test_failed_runs_preserved_without_invented_quality(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);initialize(root)
            row=dict(id='test',stage='screen',scene='test',style='spatial',algorithm='templates',variant='baseline',cost='length_bends',valid=False,metrics=None)
            write(root/'runs'/'screen'/'test'/'record.json',row)
            out=summarize(root);self.assertEqual(len(out['runs']),1)
            self.assertEqual(out['tables'][0]['delivered'],0);self.assertIsNone(out['tables'][0]['mean_cost_on_delivered'])

if __name__=='__main__':unittest.main()
