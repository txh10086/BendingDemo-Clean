"""Compact transfer and lightweight task status contracts; legacy endpoints stay expanded."""
import copy,json,tempfile,threading,time,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
from unittest.mock import patch
import network_jobs
from network_jobs import JobManager
from test_network import simple

class TransferTests(unittest.TestCase):
    def functions(self):
        try:
            from data_transfer import pack,unpack
        except ImportError:
            self.fail('Compact transfer codec is not implemented')
        return pack,unpack

    def test_repeated_geometry_is_lossless_and_smaller_without_mutation(self):
        pack,unpack=self.functions()
        shape={'type':'voxel_grid','origin':[0,0,0],'size':4,'error_mm':1,
               'cells':[[i,0,0] for i in range(2000)]}
        value={'input':{'obstacles':[{'geometry':shape}]},
               'solutions':[{'model':{'obstacles':[{'geometry':copy.deepcopy(shape)}]}}],
               'initial_solution':{'geometry':shape},'literal':{'$geometry':'not-a-reference'},
               'empty':[],'zero':0,'false':False,'unicode':'气口'}
        before=copy.deepcopy(value);encoded=pack(value)
        wire=json.loads(json.dumps(encoded,ensure_ascii=False))
        self.assertEqual(unpack(wire),before)
        self.assertEqual(value,before)
        self.assertLess(len(json.dumps(encoded)),len(json.dumps(value))*.5)
        restored=unpack(wire)
        self.assertIs(restored['input']['obstacles'][0]['geometry'],restored['initial_solution']['geometry'])

    def test_legacy_json_passes_through_and_root_geometry_roundtrips(self):
        pack,unpack=self.functions()
        old={'state':'completed','result':{'solutions':[]}}
        self.assertEqual(unpack(copy.deepcopy(old)),old)
        for value in (None,[],{},0,{'type':'mesh','vertices':[[0,0,0],[1,0,0],[0,1,0]],'faces':[[0,1,2]]}):
            self.assertEqual(unpack(json.loads(json.dumps(pack(value)))),value)

    def test_browser_decoder_matches_python_and_preserves_original_query(self):
        import subprocess,shutil
        pack,unpack=self.functions()
        shape={'type':'voxel_grid','origin':[0,0,0],'size':4,'cells':[[0,0,0],[1,0,0]]}
        value={'a':{'geometry':shape},'b':{'geometry':shape},'literal':{'$geometry':'literal'}}
        source=(Path(__file__).parent/'web/data-transfer.js').read_text('utf-8')
        script=("const vm=require('node:vm');const window={};let calls=[];"
                "const encoded="+json.dumps(pack(value))+";"
                "vm.runInNewContext("+json.dumps(source)+",{window,structuredClone,fetch:async(url,options)=>"
                "{calls.push([url,options]);return {ok:true,json:async()=>encoded};}});"
                "(async()=>{const decoded=await window.bendingData.request('/cases/id?original=1',{});"
                "console.log(JSON.stringify({decoded,calls,same:decoded.a.geometry===decoded.b.geometry}));})();")
        node=shutil.which('node') or r'C:/Program Files/nodejs/node.exe'
        actual=json.loads(subprocess.check_output([node,'-e',script],text=True))
        self.assertEqual(actual['decoded'],value)
        self.assertTrue(actual['same'])
        self.assertEqual(actual['calls'][0][0],'/cases/id?original=1&compact=1')
        self.assertEqual(actual['calls'][0][1]['method'],'POST')

    def test_tampered_geometry_reference_is_rejected(self):
        pack,unpack=self.functions()
        encoded=pack({'geometry':{'type':'voxel_grid','cells':[[0,0,0]],'origin':[0,0,0],'size':4}})
        key=next(iter(encoded['geometries']))
        encoded['geometries'][key]['size']=8
        with self.assertRaises(ValueError):unpack(encoded)

class JobStatusApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import server
        cls.server=server;cls.previous=server.JOBS
        # Isolate concurrent candidate file edits; build-identity guards have their own integration tests.
        cls.disk_guard=patch.object(server.runtime_build,"changed_files",return_value=[]);cls.disk_guard.start()
        cls.tmp=tempfile.TemporaryDirectory()
        cls.manager=server.JOBS=JobManager(1,Path(cls.tmp.name))
        cls.http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True);cls.thread.start()
        cls.url='http://127.0.0.1:'+str(cls.http.server_port)
    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();cls.thread.join()
        cls.manager.pool.shutdown(wait=True);cls.server.JOBS=cls.previous;cls.tmp.cleanup();cls.disk_guard.stop()
    def request(self,path,body=None):
        req=Request(self.url+path,data=json.dumps(body).encode() if body is not None else None,
                    headers={'Content-Type':'application/json'})
        try:
            with urlopen(req,timeout=12) as response:return response.status,json.load(response)
        except HTTPError as error:return error.code,json.load(error)
    def finished(self):
        code,j=self.request('/api/network/jobs',simple());self.assertEqual(code,202)
        for _ in range(150):
            code,status=self.request('/api/network/jobs/'+j['id'])
            if status['state'] not in ('queued','running'):return status
            time.sleep(.01)
        self.fail('Simple job failed to terminate')
    def test_status_omits_large_objects_and_result_remains_legacy_compatible(self):
        old=self.finished();path='/api/network/jobs/'+old['id']
        code,status=self.request(path+'/status')
        self.assertEqual(code,200,'Lightweight status endpoint must exist')
        self.assertNotIn('result',status);self.assertNotIn('preview',status);self.assertNotIn('request',status)
        self.assertTrue(status['result_available']);self.assertLess(len(json.dumps(status)),3000)
        code,result=self.request(path+'/result');self.assertEqual(code,200);self.assertEqual(result,old['result'])
        code,preview=self.request(path+'/preview');self.assertEqual(code,200)
        self.assertEqual(preview['preview'],old.get('preview'))
        self.assertEqual(status['preview_version'],preview['preview_version'])
        code,compact=self.request(path+'/result?compact=1');self.assertEqual(code,200)
        from data_transfer import unpack
        self.assertEqual(unpack(compact),result)
    def test_new_storage_restores_and_old_storage_still_loads(self):
        old=self.finished();identifier=old['id'];path=Path(self.tmp.name)/(identifier+'.json')
        stored=json.loads(path.read_text('utf-8'))
        self.assertEqual(stored['state'],'completed')
        self.assertEqual(stored.get('storage_version'),'network-job-storage/2.0')
        fresh=JobManager(1,Path(self.tmp.name))
        try:self.assertEqual(fresh.get(identifier)['result'],old['result'])
        finally:fresh.pool.shutdown(wait=True)
        legacy_id='a'*32
        legacy={'id':legacy_id,'state':'completed','progress':{},'result':{'solutions':[]},
                'request':simple(),'updated':time.time(),'preview':{'id':'N01'}}
        (Path(self.tmp.name)/(legacy_id+'.json')).write_text(json.dumps(legacy),encoding='utf-8')
        fresh=JobManager(1,Path(self.tmp.name))
        try:
            self.assertEqual(fresh.get(legacy_id)['result'],legacy['result'])
            self.assertEqual(fresh.status(legacy_id)['preview_version'],1)
        finally:fresh.pool.shutdown(wait=True)
    def test_missing_result_and_invalid_job_have_clear_http_states(self):
        code,_=self.request('/api/network/jobs/'+'0'*32+'/status');self.assertEqual(code,404)
        j=self.finished()
        code,r=self.request('/api/network/jobs/'+j['id']+'/cancel',{})
        self.assertEqual(code,200);self.assertEqual(r['id'],j['id'])
        code,status=self.request('/api/network/jobs/'+j['id']+'/status')
        self.assertEqual(code,200);self.assertEqual(status['state'],'completed')

if __name__=='__main__':unittest.main(verbosity=2)
