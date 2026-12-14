"""Workbench follow-up: cancel lock, shared rerank, cache observation, page contract."""
import json
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from network_jobs import JobManager, cancelled_job_result, rerank_tube_result
from network_planner import time_truncated_success
from planner import solve
import point_cloud as pc


ROOT = Path(__file__).resolve().parent


class CacheObservationTests(unittest.TestCase):
    def test_only_explicit_time_limit_on_a_success_counts(self):
        self.assertFalse(time_truncated_success(None))
        self.assertFalse(time_truncated_success({'candidates': [{}], 'execution': {}}))
        self.assertFalse(time_truncated_success({'candidates': [{}], 'execution': {'attempts': [{'termination': 'templates_exhausted'}]}}))
        self.assertFalse(time_truncated_success({'candidates': [], 'execution': {'attempts': [{'budget_reason': 'time_limit'}]}}))
        self.assertTrue(time_truncated_success({'candidates': [{}], 'execution': {'attempts': [{'budget_reason': 'time_limit'}]}}))
        self.assertTrue(time_truncated_success({'candidates': [{}], 'execution': {'attempts': [{'termination': 'time_limit'}]}}))


class CancelLockTests(unittest.TestCase):
    def test_queued_cancel_does_not_solve_and_status_stays_available(self):
        manager = JobManager(workers=1)
        started = threading.Event()
        release = threading.Event()

        def blocking(id_, raw):
            with manager.lock:
                manager.jobs[id_]['state'] = 'running'
            started.set()
            release.wait(5)
            with manager.lock:
                manager.jobs[id_].update(state='completed', result={'termination': 'finished', 'solutions': []}, updated=time.time())

        manager._run = blocking
        from test_network import simple
        first = manager.create(simple())
        self.assertTrue(started.wait(3))
        second = manager.create(simple())
        self.assertEqual(second['state'], 'queued')
        began = time.perf_counter()
        cancelled = manager.cancel(second['id'])
        self.assertLess(time.perf_counter() - began, 0.5)
        self.assertEqual(cancelled['state'], 'cancelled')
        stored = manager.get(second['id'])
        self.assertEqual(stored['result']['termination'], 'cancelled')
        self.assertEqual(stored['result']['solutions'], [])
        self.assertFalse(stored['result']['machine_ready'])
        self.assertTrue(stored['result']['execution']['cancelled_before_start'])
        status_began = time.perf_counter()
        status = manager.status(first['id'])
        self.assertLess(time.perf_counter() - status_began, 0.5)
        self.assertEqual(status['state'], 'running')
        self.assertEqual(manager.unsaved_count(), 0)
        release.set()
        manager.pool.shutdown(wait=True)

    def _block_first_job(self, manager):
        from test_network import simple
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        def blocking(id_, raw):
            with manager.lock:
                manager.jobs[id_]['state'] = 'running'
            started.set()
            release.wait(5)
            with manager.lock:
                manager.jobs[id_].update(state='completed', result={'termination': 'finished', 'solutions': []}, updated=time.time())
            finished.set()

        manager._run = blocking
        first = manager.create(simple())
        self.assertTrue(started.wait(3))
        second = manager.create(simple())
        self.assertEqual(second['state'], 'queued')
        return first, second, release, finished

    def test_queued_cancel_stays_unsaved_until_the_file_matches(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        manager = JobManager(1, Path(temp.name))
        first, second, release, finished = self._block_first_job(manager)
        self.assertEqual(manager.unsaved_count(), 0)
        entered = threading.Event()
        gate = threading.Event()
        real_write = __import__('network_jobs').atomic_write

        def slow_write(path, raw):
            entered.set()
            self.assertTrue(gate.wait(3))
            real_write(path, raw)

        def cancel():
            with patch('network_jobs.atomic_write', slow_write):
                manager.cancel(second['id'])

        worker = threading.Thread(target=cancel)
        worker.start()
        self.assertTrue(entered.wait(2))
        self.assertTrue(worker.is_alive())
        began = time.perf_counter()
        other = manager.status(first['id'])
        self.assertLess(time.perf_counter() - began, 0.3)
        self.assertEqual(other['state'], 'running')
        status = manager.status(second['id'])
        self.assertEqual(status['state'], 'cancelled')
        self.assertTrue(status['result_available'])
        self.assertIs(status['persisted'], False)
        self.assertEqual(manager.unsaved_count(), 1)
        on_disk = json.loads((Path(temp.name) / (second['id'] + '.json')).read_text('utf-8'))
        self.assertEqual(on_disk['state'], 'queued')
        release.set()
        self.assertTrue(finished.wait(2))
        self.assertEqual(sum(job['state'] in ('queued', 'running') for job in manager.jobs.values()), 0)
        self.assertEqual(manager.unsaved_count(), 1)
        gate.set()
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertIs(manager.status(second['id'])['persisted'], True)
        self.assertNotIn('persistence_error', manager.status(second['id']))
        self.assertEqual(manager.unsaved_count(), 0)
        saved = json.loads((Path(temp.name) / (second['id'] + '.json')).read_text('utf-8'))
        self.assertEqual(saved['state'], 'cancelled')
        manager.pool.shutdown(wait=True)

    def test_queued_cancel_stays_unsaved_when_the_write_fails(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        manager = JobManager(1, Path(temp.name))
        _first, second, release, _finished = self._block_first_job(manager)
        with patch('network_jobs.atomic_write', side_effect=OSError('denied')):
            cancelled = manager.cancel(second['id'])
        self.assertEqual(cancelled['state'], 'cancelled')
        self.assertIs(cancelled['persisted'], False)
        self.assertIn('仅在当前服务内存', cancelled['persistence_error'])
        self.assertEqual(manager.unsaved_count(), 1)
        on_disk = json.loads((Path(temp.name) / (second['id'] + '.json')).read_text('utf-8'))
        self.assertEqual(on_disk['state'], 'queued')
        release.set()
        manager.pool.shutdown(wait=True)

    def test_cancelled_shape_has_no_solver_fields_required_by_the_page(self):
        value = cancelled_job_result({'algorithm': 'network_baseline', 'ports': [{'id': 'A'}], 'planner_options': {'seed': 7}, 'network_options': {'layout_strategy': 'feedback'}})
        self.assertEqual(value['status'], 'CANCELLED')
        self.assertIn('execution', value)
        self.assertEqual(value['base_model']['ports'][0]['id'], 'A')


class CancelHealthTests(unittest.TestCase):
    """Health is what STOP_DEMO reads. The write stays outside the job lock."""

    def setUp(self):
        import server
        self.server = server
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.previous = server.JOBS
        server.JOBS = JobManager(1, Path(self.temp.name) / 'jobs')
        self.http = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:' + str(self.http.server_port)
        self.addCleanup(self._stop)

    def _block_first_job(self, manager):
        return CancelLockTests._block_first_job(self, manager)

    def _stop(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join()
        self.server.JOBS.pool.shutdown(wait=True)
        self.server.JOBS = self.previous

    def request(self, path, body=None):
        req = Request(self.url + path, data=None if body is None else json.dumps(body).encode(),
                      headers={'Content-Type': 'application/json'})
        try:
            with urlopen(req, timeout=5) as response:
                return json.load(response)
        except HTTPError as response:
            return json.load(response)

    def test_health_sees_unsaved_cancel_until_the_file_matches(self):
        manager = self.server.JOBS
        first, second, release, finished = self._block_first_job(manager)
        before = self.request('/api/health')
        self.assertEqual(before['unsaved_jobs'], 0)
        self.assertGreaterEqual(before['active_jobs'], 1)
        entered = threading.Event()
        gate = threading.Event()
        import network_jobs
        real_write = network_jobs.atomic_write

        def slow_write(path, raw):
            entered.set()
            self.assertTrue(gate.wait(3))
            real_write(path, raw)

        def cancel():
            with patch('network_jobs.atomic_write', slow_write):
                self.returned = self.request('/api/network/jobs/' + second['id'] + '/cancel', {})

        worker = threading.Thread(target=cancel)
        worker.start()
        self.assertTrue(entered.wait(2))
        self.assertTrue(worker.is_alive())
        began = time.perf_counter()
        other = self.request('/api/network/jobs/' + first['id'] + '/status')
        self.assertLess(time.perf_counter() - began, 0.3)
        self.assertEqual(other['state'], 'running')
        mid_status = self.request('/api/network/jobs/' + second['id'] + '/status')
        mid_health = self.request('/api/health')
        self.assertEqual(mid_status['state'], 'cancelled')
        self.assertIs(mid_status['persisted'], False)
        self.assertTrue(mid_status['result_available'])
        self.assertGreaterEqual(mid_health['unsaved_jobs'], 1)
        on_disk = json.loads((Path(self.temp.name) / 'jobs' / (second['id'] + '.json')).read_text('utf-8'))
        self.assertEqual(on_disk['state'], 'queued')
        release.set()
        self.assertTrue(finished.wait(2))
        idle = self.request('/api/health')
        self.assertEqual(idle['active_jobs'], 0)
        self.assertGreaterEqual(idle['unsaved_jobs'], 1)
        gate.set()
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertIs(self.returned['persisted'], True)
        self.assertNotIn('persistence_error', self.returned)
        done = self.request('/api/health')
        self.assertEqual(done['unsaved_jobs'], 0)
        saved = json.loads((Path(self.temp.name) / 'jobs' / (second['id'] + '.json')).read_text('utf-8'))
        self.assertEqual(saved['state'], 'cancelled')

    def test_health_keeps_unsaved_when_cancel_write_fails(self):
        manager = self.server.JOBS
        _first, second, release, finished = self._block_first_job(manager)
        with patch('network_jobs.atomic_write', side_effect=OSError('denied')), self.assertLogs(level='ERROR'):
            cancelled = self.request('/api/network/jobs/' + second['id'] + '/cancel', {})
        self.assertEqual(cancelled['state'], 'cancelled')
        self.assertIs(cancelled['persisted'], False)
        self.assertIn('仅在当前服务内存', cancelled['persistence_error'])
        on_disk = json.loads((Path(self.temp.name) / 'jobs' / (second['id'] + '.json')).read_text('utf-8'))
        self.assertEqual(on_disk['state'], 'queued')
        release.set()
        self.assertTrue(finished.wait(2))
        health = self.request('/api/health')
        self.assertEqual(health['active_jobs'], 0)
        self.assertGreaterEqual(health['unsaved_jobs'], 1)

    def test_pending_cancel_survives_the_memory_cache_turnover(self):
        manager = self.server.JOBS
        _first, second, release, finished = self._block_first_job(manager)
        entered = threading.Event()
        gate = threading.Event()
        self.addCleanup(gate.set)
        import network_jobs
        real_write = network_jobs.atomic_write

        def slow_write(path, raw):
            if Path(path).stem == second['id']:
                entered.set()
                self.assertTrue(gate.wait(8))
            real_write(path, raw)

        def cancel():
            with patch('network_jobs.atomic_write', slow_write):
                self.returned = self.request('/api/network/jobs/' + second['id'] + '/cancel', {})

        worker = threading.Thread(target=cancel)
        worker.start()
        self.assertTrue(entered.wait(2))
        self.assertEqual(self.request('/api/health')['unsaved_jobs'], 1)
        release.set()
        self.assertTrue(finished.wait(2))
        for _ in range(30):
            created = manager.create(__import__('test_network', fromlist=['simple']).simple())
            manager.jobs[created['id']]['future'].result(timeout=3)
        self.assertIn(second['id'], manager.jobs)
        waiting = self.request('/api/health')
        status = self.request('/api/network/jobs/' + second['id'] + '/status')
        on_disk = json.loads((Path(self.temp.name) / 'jobs' / (second['id'] + '.json')).read_text('utf-8'))
        self.assertEqual(waiting['active_jobs'], 0)
        self.assertGreaterEqual(waiting['unsaved_jobs'], 1)
        self.assertEqual(status['state'], 'cancelled')
        self.assertIs(status['persisted'], False)
        self.assertNotEqual(status['state'], 'interrupted')
        self.assertEqual(on_disk['state'], 'queued')
        gate.set()
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertIs(self.returned['persisted'], True)
        self.assertEqual(self.request('/api/health')['unsaved_jobs'], 0)
        saved = json.loads((Path(self.temp.name) / 'jobs' / (second['id'] + '.json')).read_text('utf-8'))
        self.assertEqual(saved['state'], 'cancelled')


class TubeRerankTests(unittest.TestCase):
    def test_server_rerank_uses_shared_score(self):
        task = dict(start=[0, 0, 0], end=[240, 160, 0], start_direction=[1, 0, 0], end_direction=[0, 1, 0],
                    diameter_mm=8, wall_mm=1, radius_mm=25, min_straight_mm=20, clearance_mm=6, obstacles=[],
                    algorithm='templates', evaluation={'profile': 'balanced'},
                    planner_options={'seed': 7, 'time_limit_s': 2, 'max_iterations': 2000, 'grid_step_mm': 20, 'attempts': 1})
        original = solve(task)
        self.assertTrue(original['candidate_archive'])
        ranked = rerank_tube_result(original, {'profile': 'shortest'})
        self.assertEqual(ranked['display_evaluation']['profile'], 'shortest')
        self.assertLessEqual(len(ranked['candidates']), 8)
        scores = [item['evaluation']['score'] for item in ranked['candidates']]
        self.assertEqual(scores, sorted(scores))
        self.assertEqual(ranked['candidates'][0]['evaluation']['score_version'], 'quality/2.4')
        self.assertEqual(original['display_evaluation'] if 'display_evaluation' in original else None, None)


def _pose(x, y, z):
    return [x, y, z, 1, 0, 0, 0]


class PoseUnitTests(unittest.TestCase):
    def test_selected_unit_converts_without_guessing(self):
        millimetres = pc.parse_poses([_pose(0.25, 0, 0), _pose(1.5, 0, 0)], units='mm')
        self.assertAlmostEqual(millimetres[0]['position'][0], 0.25)
        self.assertAlmostEqual(millimetres[1]['position'][0], 1.5)
        self.assertEqual(millimetres[0]['pose_source']['position_units'], 'mm')
        metres = pc.parse_poses([_pose(0.25, 0, 0.5), _pose(0.4, 0, 0.5)], units='m')
        self.assertAlmostEqual(metres[0]['position'][0], 250)
        self.assertAlmostEqual(metres[0]['position'][2], 500)
        shifted = pc.parse_poses([_pose(9000, 0, 0), _pose(9500, 40, -20)], units='mm')
        self.assertAlmostEqual(shifted[0]['position'][0], 9000)
        edge = pc.parse_poses([_pose(10000, 0, 0), _pose(-10000, 10, 0)], units='mm')
        self.assertAlmostEqual(edge[0]['position'][0], 10000)

    def test_existing_coordinate_range_rejects_without_converting_the_other_way(self):
        with self.assertRaises(ValueError) as caught:
            pc.parse_poses([_pose(200, 0, 0), _pose(400, 0, 0)], units='m')
        self.assertIn('±10000 mm', str(caught.exception))
        self.assertIn('不会自动换算', str(caught.exception))

    def test_invalid_pose_text_is_still_rejected(self):
        with self.assertRaises(ValueError):
            pc.parse_poses('not json', units='mm')
        with self.assertRaises(ValueError):
            pc.parse_poses([[True, 0, 0, 1, 0, 0, 0], _pose(10, 0, 0)], units='mm')
        with self.assertRaises(ValueError):
            pc.parse_poses([_pose(10, 0, 0), _pose(10, 0, 0)], units='mm')


class PageContractTests(unittest.TestCase):
    def test_startup_checks_compare_and_rerank_contract(self):
        app = (ROOT / 'web' / 'app.js').read_text(encoding='utf-8')
        network = (ROOT / 'web' / 'network.js').read_text(encoding='utf-8')
        cloud = (ROOT / 'web' / 'point-cloud.js').read_text(encoding='utf-8')
        html = (ROOT / 'web' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('if(!scene)generate()', app)
        self.assertIn('renderCheckList', app)
        self.assertNotIn("textContent='✓ '", app)
        self.assertIn('/api/plan/rerank', network)
        self.assertNotIn('score_version:\'quality/2.4\'', network)
        self.assertIn("['eit_star','astar']", network)
        self.assertNotIn("['rrt_connect','astar']", network)
        self.assertIn('输入指纹', network)
        self.assertIn('route_cache_hits_time_truncated', network)
        self.assertIn('轴向预检', network)
        self.assertIn("inNetwork?($('algorithm').value||'network_baseline'):'network_baseline'", cloud)
        self.assertIn('不会把毫米猜成米', cloud)
        self.assertIn('id="clearance"', html)
        self.assertIn('id="machine-boundary"', html)
        self.assertIn('id="compare-all"', html)
        self.assertIn('X / Y / Z mm', network)
        self.assertIn('machine_ready=false', html)


if __name__ == '__main__':
    unittest.main()
