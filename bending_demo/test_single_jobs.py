import tempfile,threading,time,unittest,json
from unittest.mock import patch
from pathlib import Path
from network_jobs import JobManager

TASK={'start':[0,0,0],'end':[120,80,0],'start_direction':[1,0,0],'end_direction':[0,1,0],
      'diameter_mm':8,'wall_mm':1,'radius_mm':20,'min_straight_mm':10,'clearance_mm':2,
      'obstacles':[],'algorithm':'templates','planner_options':{'time_limit_s':.3,'max_iterations':200}}

class SingleJobs(unittest.TestCase):
    def wait(self,manager,id_):
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            status=manager.status(id_)
            if status['state'] not in ('queued','running'):return status
            time.sleep(.01)
        self.fail('job did not stop')
    def test_single_uses_real_solver_and_survives_reload(self):
        with tempfile.TemporaryDirectory() as d:
            m=JobManager(workers=1,storage=d)
            try:
                j=m.create(TASK,kind='single');s=self.wait(m,j['id'])
                self.assertEqual(s['state'],'completed')
                r=m.result(j['id']);self.assertTrue(r['candidates']);self.assertFalse(r['machine_ready'])
                self.assertEqual(r['input']['radius_mm'],20)
                reloaded=JobManager(storage=d)
                try:self.assertEqual(reloaded.result(j['id']),json.loads(json.dumps(r)))
                finally:reloaded.pool.shutdown()
            finally:m.pool.shutdown()
    def test_queued_single_cancel_does_not_run_solver(self):
        gate=threading.Event();started=threading.Event()
        with tempfile.TemporaryDirectory() as d:
            m=JobManager(workers=1,storage=d)
            try:
                def block():started.set();gate.wait(4)
                m.pool.submit(block);started.wait(1)
                j=m.create(TASK,kind='single');m.cancel(j['id'])
                self.assertEqual(m.status(j['id'])['state'],'cancelled')
                self.assertEqual(m.result(j['id'])['candidates'],[])
                self.assertEqual(m.result(j['id'])['termination'],'cancelled')
            finally:gate.set();m.pool.shutdown()
    def test_running_single_cancel_inherits_real_control_scope(self):
        from planning_control import check
        started=threading.Event()
        def slow(raw):
            started.set()
            while True:check();time.sleep(.01)
        m=JobManager(workers=1)
        try:
            with patch('planner.solve',slow):
                j=m.create(TASK,kind='single');self.assertTrue(started.wait(2));m.cancel(j['id'])
                self.assertEqual(self.wait(m,j['id'])['state'],'cancelled')
        finally:m.pool.shutdown()
    def test_restart_interrupts_unfinished_single_and_retains_input(self):
        with tempfile.TemporaryDirectory() as d:
            gate=threading.Event();m=JobManager(workers=1,storage=d)
            try:
                m.pool.submit(lambda:gate.wait(3));j=m.create(TASK,kind='single')
                reloaded=JobManager(storage=d)
                try:
                    self.assertEqual(reloaded.status(j['id'])['state'],'interrupted')
                    self.assertEqual(reloaded.get(j['id'],include_request=True)['request'],TASK)
                finally:reloaded.pool.shutdown()
                m.cancel(j['id'])
            finally:gate.set();m.pool.shutdown()
if __name__=='__main__':unittest.main()
