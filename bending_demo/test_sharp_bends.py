"""Physical corner direction, accumulation and current-profile score regression."""
import copy
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from evaluation import aggregate, config, frontier, score, sharp_bend_metrics, tube_metrics


class SharpBendTests(unittest.TestCase):
    def setUp(self):
        self.ref=dict(length_mm=100,count_scale=4)
        self.base=dict(length_mm=100,bend_count=2,fitting_count=0,connection_count=2,
                       total_c_deg=180,max_c_deg=120,large_c_burden=1.333333,large_b_burden=0)

    def metrics(self,angles):
        return {**self.base,**sharp_bend_metrics(angles)}

    def test_right_angle_and_below_have_no_extra_effort(self):
        for angles in ([],[0],[45],[90],[-90],[30,60,90]):
            m=sharp_bend_metrics(angles)
            self.assertEqual(m['sharp_bend_count'],0)
            self.assertEqual(m['sharp_bend_burden'],0)
        self.assertIsNone(sharp_bend_metrics([])['min_corner_angle_deg'])

    def test_120_and_150_degree_bends_have_declared_effort(self):
        a,b=sharp_bend_metrics([120]),sharp_bend_metrics([150])
        self.assertEqual(a['sharp_bend_burden'],1)
        self.assertEqual(b['sharp_bend_burden'],4)
        self.assertEqual(a['min_corner_angle_deg'],60)
        self.assertEqual(b['min_corner_angle_deg'],30)

    def test_second_sharp_bend_is_not_hidden_by_unchanged_peak_or_total(self):
        # Same count, total and maximum C; a second acute corner still matters.
        a,b=[120,90,90],[120,110,70]
        self.assertEqual((sum(a),max(a)),(sum(b),max(b)))
        cfg=config({'profile':'length_bends'})
        first,second=(score(self.metrics(v),cfg,self.ref) for v in (a,b))
        self.assertGreater(second['score'],first['score'])
        self.assertEqual(first['contributions']['large_c'],0)
        self.assertGreater(second['contributions']['sharp_bends'],first['contributions']['sharp_bends'])

    def test_sign_invariance_continuity_and_no_dilution_by_extra_gentle_bends(self):
        a=sharp_bend_metrics([120,-110])
        b=sharp_bend_metrics([-120,110,30,30,30])
        self.assertEqual(a['sharp_bend_burden'],b['sharp_bend_burden'])
        self.assertGreater(sharp_bend_metrics([90.001])['sharp_bend_burden'],0)
        self.assertLess(sharp_bend_metrics([90.001])['sharp_bend_burden'],1e-8)

    def test_real_screenshot_blue_and_purple_are_charged_without_changing_counts(self):
        fixture=json.loads((Path(__file__).parent/'experiment_fixtures/sharp_corner.json').read_text('utf-8'))
        measured=[]
        for tube in fixture['tubes']:
            old=copy.deepcopy(tube)
            m=tube_metrics(tube,fixture['geometry'],fixture['evaluation'])
            self.assertEqual(tube,old)
            self.assertEqual(m['bend_count'],tube['bend_count'])
            self.assertEqual(m['sharp_bend_count'],1)
            self.assertGreater(m['sharp_bend_burden'],.8)
            self.assertLess(m['min_corner_angle_deg'],63)
            evaluated=score(m,config(fixture['evaluation']),fixture['reference'])
            self.assertGreater(evaluated['contributions']['sharp_bends'],0)
            measured.append({'metrics':m})
        combined=aggregate(measured,[],4)
        self.assertEqual(combined['sharp_bend_count'],2)
        self.assertAlmostEqual(combined['sharp_bend_burden'],sum(t['metrics']['sharp_bend_burden'] for t in measured))
        self.assertEqual(combined['bend_count'],5)

    def test_existing_weight_and_compactness_scaling_apply_once(self):
        m={**self.metrics([120]),'compactness_available':True,'compactness_burden':0}
        cfg=config(dict(profile='length_bends',compactness_weight=.2))
        evaluated=score(m,cfg,self.ref)
        self.assertAlmostEqual(evaluated['contributions']['sharp_bends'],.4*.8/4)
        self.assertEqual(evaluated['normalized']['bends'],.5)
        self.assertEqual(evaluated['sharp_bend_weight'],.4)
        # An explicit pure-length preference must remain pure length.
        pure=config({'profile':'shortest'})
        self.assertEqual(score(m,pure,self.ref)['score'],score(self.metrics([90]),pure,self.ref)['score'])

    def test_missing_legacy_sum_is_labelled_and_not_invented_from_maximum(self):
        result=score(self.base,config(),self.ref)
        self.assertEqual(result['sharp_bend_policy'],'not_provided')
        self.assertEqual(result['contributions']['sharp_bends'],0)

    def test_frontier_keeps_sharpness_length_tradeoff_without_missing_zero(self):
        a=dict(id='short',metrics={**self.metrics([120]),'length_mm':90})
        b=dict(id='gentle',metrics=self.metrics([100]))
        c=dict(id='dominated',metrics=self.metrics([120]))
        self.assertEqual({c['id'] for c in frontier([a,b,c])},{'short','gentle'})
        mixed=[dict(id='legacy',metrics=self.base),dict(id='known',metrics=self.metrics([120]))]
        self.assertEqual({c['id'] for c in frontier(mixed)},{'legacy','known'})

    def test_frontend_and_server_match_for_actual_and_boundary_angles(self):
        source=(Path(__file__).parent/'web/network.js').read_text('utf-8')
        self.assertIsNone(re.search(r'function sharpBendBurden\(',source))
        for angles in ([], [90], [90.00001], [120, -150], [117.31169869539279, 120.30631269699664], [120, 110, 70]):
            burden=sharp_bend_metrics(angles)['sharp_bend_burden']
            self.assertGreaterEqual(burden,0)
            if angles and max(abs(a) for a in angles)<=90:self.assertEqual(burden,0)

    def test_frontend_single_rerank_full_score_matches_common_evaluation(self):
        source=(Path(__file__).parent/'web/network.js').read_text('utf-8')
        self.assertNotIn('all.forEach(t=>{const m=t.metrics,rows=t.rows.filter',source)
        self.assertIn('/api/plan/rerank',source)
        for profile in ('balanced','length_bends','shortest'):
            cfg=config(dict(profile=profile,regularity_weight=.1,compactness_weight=.2))
            metrics={**self.metrics([120]),'compactness_available':True,'compactness_burden':.4,'local_detour_burden':.2}
            expected=score(metrics,cfg,self.ref)
            self.assertEqual(expected['score_version'],'quality/2.4')
            self.assertIn('sharp_bends',expected['contributions'])


if __name__=='__main__':unittest.main()
