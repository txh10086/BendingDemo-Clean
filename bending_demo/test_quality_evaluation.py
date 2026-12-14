"""Quality objectives: monotonicity, concentration, legacy records and UI parity."""
import copy
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from evaluation import c_angle_cost, compactness_cost, config, frontier, score


class QualityEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.cfg=config()
        self.ref=dict(length_mm=100,count_scale=4)
        self.metrics=dict(length_mm=100,bend_count=3,fitting_count=1,routing_fitting_count=1,
            connection_count=6,total_c_deg=240,max_c_deg=100,large_c_burden=1.111111,
            large_b_burden=0,straight_margin_mm=5)

    def cost(self,**changes):
        return score({**self.metrics,**changes},self.cfg,self.ref)['contributions']['large_c']

    def test_total_and_peak_are_monotone(self):
        self.assertLess(self.cost(total_c_deg=230),self.cost())
        self.assertLess(self.cost(max_c_deg=90),self.cost())
        self.assertEqual(self.cost(bend_count=20),self.cost())

    def test_cost_is_continuous_at_old_threshold(self):
        low=self.cost(total_c_deg=89.99999,max_c_deg=89.99999,large_c_burden=0)
        high=self.cost(total_c_deg=90.00001,max_c_deg=90.00001,large_c_burden=1.000001)
        self.assertGreater(high,low)
        self.assertLess(high-low,1e-6)

    def test_concentrated_bends_cost_more_at_equal_total(self):
        self.assertGreater(self.cost(total_c_deg=240,max_c_deg=150),
                           self.cost(total_c_deg=240,max_c_deg=80))

    def test_explicit_zero_angle_weight_stays_zero(self):
        cfg=config(dict(profile='length_bends'))
        a=score(self.metrics,cfg,self.ref)
        b=score({**self.metrics,'total_c_deg':600,'max_c_deg':175},cfg,self.ref)
        self.assertEqual(a['score'],b['score'])
        self.assertEqual(b['contributions']['large_c'],0)

    def test_device_elbow_is_counted_without_changing_bend_metrics(self):
        original=copy.deepcopy(self.metrics)
        a=score(original,self.cfg,self.ref)
        b=score({**original,'fitting_count':2,'port_elbow_count':1},self.cfg,self.ref)
        self.assertGreater(b['contributions']['fittings'],a['contributions']['fittings'])
        self.assertEqual(b['contributions']['large_c'],a['contributions']['large_c'])
        self.assertEqual(b['fitting_count_used'],2)
        self.assertEqual(b['fitting_count_policy'],'all_physical_fittings/2.0')
        self.assertEqual(original,self.metrics)

    def test_frontier_preserves_total_vs_peak_tradeoff(self):
        items=[dict(id='shorter',metrics={**self.metrics,'total_c_deg':200,'max_c_deg':110}),
               dict(id='gentler',metrics={**self.metrics,'total_c_deg':240,'max_c_deg':80}),
               dict(id='dominated',metrics={**self.metrics,'total_c_deg':260,'max_c_deg':120})]
        self.assertEqual({c['id'] for c in frontier(items)},{'shorter','gentler'})

    def test_missing_old_angles_use_labelled_fallback(self):
        old={k:v for k,v in self.metrics.items() if k!='total_c_deg'}
        cost,policy=c_angle_cost(old,self.cfg,self.ref)
        self.assertAlmostEqual(cost,old['large_c_burden']/4)
        self.assertEqual(policy,'legacy_threshold_burden/1.0')
        self.assertEqual(score(old,self.cfg,self.ref)['angle_cost_policy'],policy)

    def test_frontend_matches_server_angle_cost(self):
        # Single-tube rerank now calls the server. The browser must not keep a second formula.
        source=(Path(__file__).parent/'web/network.js').read_text('utf-8')
        self.assertIsNone(re.search(r'function continuousCAngleCost\(',source))
        self.assertIn('/api/plan/rerank',source)
        for total,peak,angle,n in [(0,0,90,4),(90.00001,90.00001,90,4),(650,125,90,4),(140,80,60,1)]:
            expected,policy=c_angle_cost(dict(total_c_deg=total,max_c_deg=peak),
                                         dict(large_c_deg=angle),dict(count_scale=n))
            self.assertEqual(policy,'total_and_peak_c/2.0')
            self.assertGreaterEqual(expected,0)

    def test_compactness_influence_is_bounded_and_monotone(self):
        cfg=config(dict(profile='balanced',compactness_weight=.2))
        values=[]
        for burden in (0,.1,1,10,1000000):
            metrics={**self.metrics,'compactness_available':True,'compactness_burden':burden}
            original=copy.deepcopy(metrics);result=score(metrics,cfg,self.ref)
            values.append(result['contributions']['compactness'])
            self.assertEqual(metrics,original)
            self.assertGreaterEqual(values[-1],0);self.assertLess(values[-1],.2)
            self.assertEqual(result['compactness_policy'],'bounded_burden/2.0')
        self.assertEqual(values,sorted(values))
        self.assertEqual(values[0],0)
        short=score({**self.metrics,'compactness_available':True,'compactness_burden':1000000},cfg,self.ref)
        long=score({**self.metrics,'length_mm':220,'compactness_available':True,'compactness_burden':0},cfg,self.ref)
        self.assertLess(short['score'],long['score'],'Bounded compactness cannot cancel a larger length cost')

    def test_compactness_has_no_effect_without_weight_or_equipment(self):
        for raw,available in [({'compactness_weight':0},True),({'compactness_weight':.2},False)]:
            cfg=config(raw)
            a=score({**self.metrics,'compactness_available':available,'compactness_burden':0},cfg,self.ref)
            b=score({**self.metrics,'compactness_available':available,'compactness_burden':1000},cfg,self.ref)
            self.assertEqual(a['score'],b['score'])

    def test_frontend_matches_server_bounded_compactness(self):
        source=(Path(__file__).parent/'web/network.js').read_text('utf-8')
        self.assertIsNone(re.search(r'function boundedCompactnessCost\(',source))
        for burden in (0,.1864276595,.4445935148,1,10,1000000):
            self.assertAlmostEqual(compactness_cost(burden),burden/(1+burden),places=12)


if __name__=='__main__':unittest.main()
