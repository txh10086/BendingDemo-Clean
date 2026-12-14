"""Regression for the user's fixed fitting and thin native collision layers."""
import copy
import json
import unittest
from pathlib import Path

from algorithms import WORKER,adapt_paths,setup_space,visible
from collision import CollisionList,clear_segment
from planner import fillet,solve,validate,GeometryError
from planning_control import process


class GeometryEnvelopeTests(unittest.TestCase):
    def fixture(self):
        return json.loads((Path(__file__).parent/'experiment_fixtures/manual_envelope.json').read_text('utf-8'))

    def test_search_padding_does_not_veto_a_physical_manufacturable_path(self):
        fixture=self.fixture();p=validate(fixture['input']);raw=fixture['raw_paths']
        _,_,_,search=setup_space(p)
        self.assertFalse(visible(raw[0][0],raw[0][-1],search))
        meta={};paths=list(adapt_paths(raw,p,search,details=meta))
        self.assertTrue(paths);self.assertEqual(meta['rejected_raw_paths'],0)
        accepted=[]
        for path in paths:
            try:accepted.append(fillet(path,p))
            except GeometryError:pass
        self.assertTrue(accepted)
        self.assertEqual(p['clearance_mm'],2)

    def test_physical_collision_is_rejected_with_obstacle_identity(self):
        fixture=self.fixture();p=validate(fixture['input']);raw=fixture['raw_paths']
        middle=[(x+y)/2 for x,y in zip(raw[0][0],raw[0][-1])]
        p['obstacles'].append(dict(id='physical-wall',min=[x-2 for x in middle],max=[x+2 for x in middle]))
        _,_,_,env=setup_space(p);meta={}
        self.assertEqual(list(adapt_paths(raw,p,env,details=meta)),[])
        self.assertGreater(meta['rejected_raw_paths'],0)
        self.assertIn('physical-wall',meta['rejection_examples'][0]['obstacles'])
        self.assertEqual(meta['rejection_examples'][0]['code'],'ADAPTER_PHYSICAL_COLLISION')

    def test_eit_full_edge_uses_continuous_validator_for_thin_wall(self):
        request=dict(algorithm='eit_star',start=[-100,0,0],end=[100,0,0],
            bounds=[[-150,-100,-100],[150,100,100]],
            boxes=[dict(min=[3.141,-100,-100],max=[3.142,100,100])],capsules=[],
            seed=17,time_limit_s=.1,max_iterations=1200,range_mm=20)
        proc=process([str(WORKER)],json.dumps(request),5)
        self.assertEqual(proc.returncode,0,proc.stderr)
        result=json.loads(proc.stdout)
        self.assertFalse(result['exact_solution']);self.assertEqual(result['paths'],[])
        self.assertGreater(result['motion_checks'],0)
        self.assertLessEqual(result['search_work_units'],1200)
        self.assertIn('eitstar-continuous-motion',result['source_patches'])

    def test_fixed_fitting_core_solves_with_unchanged_clearance_and_budget(self):
        task=self.fixture()['input'];original=copy.deepcopy(task)
        result=solve(task)
        self.assertTrue(result['candidates']);self.assertEqual(task,original)
        self.assertEqual(result['input']['clearance_mm'],2)
        for candidate in result['candidates']:fillet(candidate['vertices'],validate(result['input']))
        self.assertTrue(any(a.get('motion_checks',0)>0 for a in result['execution']['attempts']))


if __name__=='__main__':unittest.main()
