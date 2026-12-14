"""The native work cap counts geometry work independently of stop polling."""
import json
import unittest
from algorithms import WORKER
from planning_control import process


class NativeWorkBudgetTests(unittest.TestCase):
    def request(self,**changes):
        return dict(algorithm='eit_star',start=[-100,0,0],end=[100,0,0],
                    bounds=[[-150,-100,-100],[150,100,100]],boxes=[],
                    capsules=[dict(a=[0,-30,0],b=[0,30,0],radius=20)],
                    seed=17,time_limit_s=3,max_iterations=1200,range_mm=20)|changes

    def run_native(self,request):
        result=process([str(WORKER)],json.dumps(request),5)
        self.assertEqual(result.returncode,0,result.stderr)
        return json.loads(result.stdout)

    def test_actual_queries_are_capped_and_polling_is_separate(self):
        result=self.run_native(self.request())
        self.assertEqual(result['search_work_unit'],'state_or_segment_collision_query')
        self.assertEqual(result['search_work_units'],1200)
        self.assertEqual(result['search_work_units'],result['collision_queries'])
        self.assertEqual(result['termination'],'work_limit')
        self.assertEqual(result['budget_reason'],'work_limit')
        self.assertGreater(result['termination_checks'],result['search_work_units'])

    def test_work_bounded_replay_is_repeatable_and_exact_paths_stay_valid(self):
        from collision import CollisionList,clear_segment,capsule
        request=self.request();a=self.run_native(request);b=self.run_native(request)
        self.assertTrue(a['exact_solution']);self.assertEqual(a['paths'],b['paths'])
        env=CollisionList([], [capsule(c['a'],c['b'],c['radius']) for c in request['capsules']])
        for path in a['paths']:
            self.assertEqual(path[0],request['start']);self.assertEqual(path[-1],request['end'])
            self.assertTrue(all(clear_segment(x,y,env) for x,y in zip(path,path[1:])))

    def test_time_limit_does_not_become_work_exhaustion(self):
        result=self.run_native(self.request(time_limit_s=.001,max_iterations=100000))
        self.assertEqual(result['budget_reason'],'time_limit')
        self.assertLess(result['search_work_units'],100000)


    def test_prm_work_cap_keeps_already_connected_path(self):
        request=self.request(algorithm='prm_star',seed=7,start=[0,0,0],end=[100,0,0],
            bounds=[[-10,-10,-10],[110,10,10]],capsules=[],max_iterations=3,time_limit_s=1,range_mm=100)
        result=self.run_native(request)
        self.assertTrue(result['exact_solution'])
        self.assertEqual(result['budget_reason'],'work_limit')
        self.assertEqual(result['search_work_units'],3)
        self.assertEqual(result['paths'][-1],[[0.,0.,0.],[100.,0.,0.]])
        self.assertIn('prm-final-exact-extraction',result['source_patches'])

    def test_prm_disconnected_graph_is_not_exact(self):
        request=self.request(algorithm='prm_star',seed=7,start=[0,0,0],end=[100,0,0],
            bounds=[[-10,-10,-10],[110,10,10]],capsules=[],max_iterations=3,time_limit_s=1,range_mm=100,
            boxes=[dict(min=[40,-20,-20],max=[60,20,20])])
        result=self.run_native(request)
        self.assertFalse(result['exact_solution']);self.assertFalse(result['paths'])
        self.assertEqual(result['search_work_units'],3)



if __name__=='__main__':unittest.main()
