"""Disk-full regression checks use isolated archives and real HTTP responses."""
import copy
import errno
import json
import sqlite3
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import network_jobs
import server
import storage_io
from fitting_editor import FittingEditor
from review_store import Store
from test_network import simple


def full():
    return OSError(errno.ENOSPC, 'No space left on device')


class StorageFailureTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)

    def manager(self):
        value=network_jobs.JobManager(1,self.root/'jobs')
        self.addCleanup(value.pool.shutdown)
        return value

    def test_preflight_does_not_open_a_file_on_a_full_drive(self):
        with patch('storage_io.capacity',return_value={'free_bytes':0}),patch('storage_io.tempfile.NamedTemporaryFile') as opened:
            with self.assertRaises(OSError):storage_io.atomic_write(self.root/'value.json',b'new')
        opened.assert_not_called()

    def test_flush_failure_keeps_original_and_cleans_partial_temp(self):
        path=self.root/'value.json';path.write_bytes(b'original')
        with patch('storage_io.os.fsync',side_effect=full()):
            with self.assertRaises(OSError):storage_io.atomic_write(path,b'replacement')
        self.assertEqual(path.read_bytes(),b'original')
        self.assertEqual(list(self.root.glob('*.tmp')),[])

    def test_replace_failure_keeps_original_and_cleans_complete_temp(self):
        path=self.root/'value.json';path.write_bytes(b'original')
        with patch('storage_io.os.replace',side_effect=full()):
            with self.assertRaises(OSError):storage_io.atomic_write(path,b'replacement')
        self.assertEqual(path.read_bytes(),b'original')
        self.assertEqual(list(self.root.glob('*.tmp')),[])

    def test_archive_retries_without_changing_existing_objects(self):
        archive=Store(self.root/'archive');key=archive.put({'old':1})
        with patch('storage_io.os.fsync',side_effect=full()):
            with self.assertRaises(OSError):archive.put({'new':2})
        self.assertEqual(archive.get(key),{'old':1})
        self.assertEqual(len(list(archive.blobs.glob('*.json'))),1)
        self.assertEqual(list(archive.blobs.glob('*.tmp')),[])
        self.assertEqual(archive.get(archive.put({'new':2})),{'new':2})

    def test_failed_job_creation_does_not_reserve_a_worker_or_leave_queued_jobs(self):
        manager=self.manager()
        with patch('network_jobs.atomic_write',side_effect=full()),patch.object(manager.pool,'submit') as submitted:
            with self.assertRaises(OSError):manager.create(simple())
        submitted.assert_not_called();self.assertEqual(len(manager.jobs),0)
        self.assertEqual(list(manager.storage.glob('*')),[])

    def test_failed_manual_binding_does_not_start_an_orphan_job(self):
        manager=self.manager()
        def register(_):raise sqlite3.OperationalError('database or disk is full')
        with patch.object(manager.pool,'submit') as submitted:
            with self.assertRaises(sqlite3.Error):manager.create(simple(),before_submit=register)
        submitted.assert_not_called();self.assertEqual(len(manager.jobs),0)
        self.assertEqual(list(manager.storage.glob('*.json')),[])

    def test_finished_result_remains_available_when_final_save_fails(self):
        manager=self.manager();result={'termination':'finished','solutions':[]}
        original=manager._save
        def save(job):
            if job['state']=='completed':raise full()
            original(job)
        with patch.object(manager,'_save',side_effect=save),patch('network_jobs.solve_network',return_value=result),self.assertLogs(level='ERROR'):
            job=manager.create(simple());manager.pool.shutdown(wait=True)
        finished=manager.get(job['id'])
        self.assertEqual(finished['state'],'completed');self.assertEqual(finished['result'],result)
        self.assertFalse(finished['persisted']);self.assertIn('仅在当前服务内存',finished['persistence_error'])
        self.assertEqual(json.loads((manager.storage/(job['id']+'.json')).read_text('utf-8'))['state'],'queued')

    def test_full_and_permission_errors_are_distinguished(self):
        self.assertTrue(storage_io.is_capacity_error(full()))
        self.assertTrue(storage_io.is_capacity_error(sqlite3.OperationalError('database or disk is full')))
        self.assertFalse(storage_io.is_capacity_error(PermissionError(errno.EACCES,'denied')))
        self.assertFalse(storage_io.is_capacity_error(sqlite3.OperationalError('database is locked')))


class StorageHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result=json.loads((Path(__file__).parent.parent/'bending_demo/test_fixtures/editor.json').read_text('utf-8'))

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.previous=(server.JOBS,server.FITTING_EDITS)
        server.JOBS=network_jobs.JobManager(1,Path(self.temp.name)/'jobs')
        server.FITTING_EDITS=FittingEditor(Path(self.temp.name)/'edits')
        self.http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True);self.thread.start()
        self.url='http://127.0.0.1:'+str(self.http.server_port)

    def tearDown(self):
        self.http.shutdown();self.http.server_close();self.thread.join()
        server.JOBS.pool.shutdown(wait=True);server.JOBS,server.FITTING_EDITS=self.previous

    def request(self,path,body=None):
        request=Request(self.url+path,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json'})
        try:
            with urlopen(request,timeout=10) as response:return response.status,json.load(response)
        except HTTPError as response:return response.code,json.load(response)

    def test_network_creation_returns_json_507_and_then_recovers(self):
        with patch('network_jobs.atomic_write',side_effect=full()),self.assertLogs(level='ERROR'):
            status,body=self.request('/api/network/jobs',simple())
        self.assertEqual(status,507);self.assertEqual(body['code'],'storage_full')
        self.assertEqual(len(server.JOBS.jobs),0)
        self.assertEqual(self.request('/api/health')[0],200)
        self.assertEqual(self.request('/api/network/jobs',simple())[0],202)

    def test_entering_manual_editor_reports_storage_failure_without_disconnect(self):
        job=dict(id='a'*32,state='completed',result=copy.deepcopy(self.result))
        with patch.object(server.JOBS,'get',return_value=job),patch('review_store.atomic_write',side_effect=full()),self.assertLogs(level='ERROR'):
            status,body=self.request('/api/fitting-edit/from-job',{'job_id':job['id'],'solution_id':self.result['solutions'][0]['id']})
        self.assertEqual(status,507);self.assertIn('磁盘',body['error'])
        self.assertEqual(server.FITTING_EDITS.listing(),[])
        self.assertEqual(job['result'],self.result)

    def test_synchronization_sqlite_full_returns_json_and_health_stays_available(self):
        with patch.object(server.FITTING_EDITS,'synchronize',side_effect=sqlite3.OperationalError('database or disk is full')),self.assertLogs(level='ERROR'):
            status,body=self.request('/api/fitting-edit/cases')
        self.assertEqual(status,507);self.assertEqual(body['code'],'storage_full')
        self.assertEqual(self.request('/api/health')[0],200)

    def test_failed_manual_draft_keeps_previous_revision_and_can_retry(self):
        editor=server.FITTING_EDITS;item=editor.register_job(dict(id='source',state='completed',result=self.result),self.result['solutions'][0]['id'])
        changes=copy.deepcopy(item['state']['poses']);changes[item['movable_ids'][0]]['center'][0]+=5
        body=dict(expected_revision=0,request_id='storage-retry',poses=changes)
        path='/api/fitting-edit/cases/'+item['id']+'/draft'
        with patch('review_store.atomic_write',side_effect=full()),self.assertLogs(level='ERROR'):
            self.assertEqual(self.request(path,body)[0],507)
        self.assertEqual(editor.item(item['id'])['revision'],0)
        self.assertEqual(self.request(path,body)[0],200)
        self.assertEqual(editor.item(item['id'])['revision'],1)

    def test_other_io_error_is_not_reported_as_disk_full(self):
        with patch.object(server.FITTING_EDITS,'synchronize',side_effect=PermissionError(errno.EACCES,'denied')),self.assertLogs(level='ERROR'):
            status,body=self.request('/api/fitting-edit/cases')
        self.assertEqual(status,500);self.assertEqual(body['code'],'storage_io')


if __name__=='__main__':unittest.main()
