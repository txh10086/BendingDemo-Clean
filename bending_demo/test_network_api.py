"""Exercise real HTTP endpoints on an isolated loopback server."""
import io,json,time,threading,unittest,zipfile
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
import server
from network_jobs import JobManager
from test_network import simple

class NetworkApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.previous=server.JOBS;server.JOBS=JobManager(1)
        cls.http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True);cls.thread.start()
        cls.url='http://127.0.0.1:'+str(cls.http.server_port)
    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();cls.thread.join()
        server.JOBS.pool.shutdown(wait=True);server.JOBS=cls.previous
    def request(self,path,body=None,binary=False):
        req=Request(self.url+path,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json'})
        with urlopen(req,timeout=5) as r:return r.read() if binary else json.load(r)
    def finished(self):
        j=self.request('/api/network/jobs',simple())
        for _ in range(100):
            s=self.request('/api/network/jobs/'+j['id'])
            if s['state'] not in ('queued','running'):return s
            time.sleep(.01)
        self.fail('job did not finish')
    def test_catalogue_includes_clean_scenes(self):
        examples=self.request('/api/network/examples')
        self.assertEqual(len([t for t in examples if not t.get('fitting_catalog')]),27)
        from fitting_catalog import VERSION
        self.assertEqual(len([t for t in examples if t.get('fitting_catalog')==VERSION]),6)
        self.assertEqual(len([t for t in examples if t.get('fitting_catalog')==VERSION and t.get('network_options',{}).get('direct_mount_tees')]),1)
        self.assertEqual(len([t for t in examples if t.get('example_category')=='接头优化复杂场景']),10)
        self.assertEqual(len([t for t in examples if t.get('example_category')=='干净执行器场景']),2)
        self.assertEqual(len(self.request('/api/fittings')['orientations']),24)
        health=self.request('/api/health')
        self.assertEqual(health['version'],server.runtime_build.VERSION)
        self.assertFalse(health['restart_required'])
        self.assertEqual(len(health['build_id']),64)
    def test_create_poll_result_and_rerank(self):
        j=self.finished();self.assertEqual(j['state'],'completed')
        r=self.request('/api/network/jobs/'+j['id']+'/rerank',{'evaluation':{'profile':'fittings'}})
        self.assertEqual(r['input_sha256'],j['result']['input_sha256'])
        self.assertAlmostEqual(r['solutions'][0]['evaluation']['weights']['fittings'],.7)
    def test_zip_endpoint_contains_three_independent_ybc_files(self):
        j=self.finished();z=self.request('/api/network/jobs/'+j['id']+'/export',{},True)
        with zipfile.ZipFile(io.BytesIO(z)) as zip_:
            self.assertEqual(len([n for n in zip_.namelist() if n.startswith('YBC/')]),3)
            self.assertIsNone(zip_.testzip())
    def test_invalid_input_is_synchronous_400(self):
        with self.assertRaises(HTTPError) as caught:self.request('/api/network/jobs',{'ports':[]})
        self.assertEqual(caught.exception.code,400)
    def test_workbench_local_scripts_are_served_including_fixed_die_controls(self):
        import re
        html=self.request('/',binary=True).decode('utf-8')
        sources=re.findall(r'<script[^>]+src="([^"]+)"',html)
        self.assertIn('/bend-dies.js',sources)
        self.assertLess(sources.index('/bend-dies.js'),sources.index('/app.js'))
        for source in sources:
            if source.startswith('/'):
                with self.subTest(source=source):self.assertTrue(self.request(source,binary=True))
    def test_fixed_die_mismatch_is_rejected_over_http(self):
        raw=simple();raw.update(diameter_mm=10,radius_mm=25,bend_die_profile='onsite_fixed/1.0')
        with self.assertRaises(HTTPError) as caught:self.request('/api/network/jobs',raw)
        self.assertEqual(caught.exception.code,400)
        self.assertIn('固定',caught.exception.read().decode('utf-8'))
    def test_cancel_endpoint_and_missing_task(self):
        j=self.finished();r=self.request('/api/network/jobs/'+j['id']+'/cancel',{})
        self.assertEqual(r['id'],j['id'])
        with self.assertRaises(HTTPError) as caught:self.request('/api/network/jobs/'+'0'*32)
        self.assertEqual(caught.exception.code,404)
    def test_old_plan_endpoint_still_accepts_two_endpoints(self):
        from planner import EXAMPLES
        r=self.request('/api/plan',EXAMPLES[0]);self.assertEqual(r['status'],'GEOMETRY_VALID')
        self.assertNotIn('evaluation',r['input'])
    def test_preview_uses_same_model_and_normalization(self):
        preview=self.request('/api/network/preview',simple())
        self.assertEqual(len(preview['model']['ports']),3)
        self.assertEqual(preview['input']['groups'],{'A':['S','U1','U2']})
        self.assertTrue(any(p['category']=='fitting' for p in preview['model']['parts']))
    def test_rebuild_point_cloud_preserves_original_and_applies_contact_mode(self):
        import tempfile,hashlib
        from pathlib import Path
        from unittest.mock import patch
        import point_cloud as pc
        from test_point_cloud import ply
        with tempfile.TemporaryDirectory() as tmp,patch.object(pc,'ROOT',Path(tmp)):
            data=ply([[6,0,18],[126,0,18],[80,50,30]])
            ref=pc.import_ply(data,units='mm',voxel_mm=2,padding_mm=.5)
            converted=self.request('/api/point-cloud/rebuild',dict(point_cloud=ref,mode='surface_voxels',voxel_mm=2,padding_mm=.5))
            self.assertNotEqual(ref['asset_id'],converted['asset_id'])
            self.assertEqual(ref['source_sha256'],converted['source_sha256'])
            self.assertEqual(hashlib.sha256(pc.asset_bytes(converted['asset_id'],'source.ply')).hexdigest(),ref['source_sha256'])
            task=dict(point_cloud=converted,diameter_mm=8,clearance_mm=6,fitting_catalog='swagelok-316-rt/2.0',
                      ports=[dict(id=f'P{i+1}',position=[120*i,0,0],axis=[0,0,1],owner='point-cloud',scan_contact_mode='existing_fitting') for i in range(2)])
            preview=self.request('/api/network/preview',task)
            self.assertTrue(preview['point_cloud_diagnostics']['valid'])
            self.assertTrue(all(x['scan_contact_mode']=='existing_fitting' for x in preview['input']['ports']))
            restored=self.request('/api/network/preview',preview['input'])
            self.assertEqual(preview['point_cloud_diagnostics'],restored['point_cloud_diagnostics'])
            invalid={**ref,'source_sha256':'0'*64}
            with self.assertRaises(HTTPError) as caught:self.request('/api/point-cloud/rebuild',dict(point_cloud=invalid))
            self.assertEqual(caught.exception.code,400)
    def test_fitting_api_selects_exact_version_and_downloads_official_step(self):
        import hashlib
        import fitting_catalog as fc
        sku='SS-8M0-2-4RT'
        current=self.request('/api/fittings/'+sku)
        old=self.request('/api/fittings/'+sku+'?catalogue='+fc.PREVIEW_VERSION)
        self.assertEqual(current['catalogue'],fc.VERSION)
        self.assertEqual(old['catalogue'],fc.PREVIEW_VERSION)
        self.assertNotEqual(current['metadata']['mesh_sha256'],old['metadata']['mesh_sha256'])
        data=self.request('/api/fittings/'+sku+'/source.stp',binary=True)
        self.assertEqual(hashlib.sha256(data).hexdigest(),current['metadata']['step_sha256'])
        for query in (fc.PREVIEW_VERSION,'unknown'):
            with self.assertRaises(HTTPError) as caught:self.request('/api/fittings/'+sku+'/source.stp?catalogue='+query,binary=True)
            self.assertEqual(caught.exception.code,400)

if __name__=='__main__':unittest.main(verbosity=2)
