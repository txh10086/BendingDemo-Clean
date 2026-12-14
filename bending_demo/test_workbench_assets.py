import threading,unittest,urllib.request
from http.server import ThreadingHTTPServer
import server
class WorkbenchAssets(unittest.TestCase):
    def test_all_auxiliary_pages_load_shared_brand_resources(self):
        http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
        try:
            for name in ['automatic','fitting-catalogue','fitting-edit','review']:
                with self.subTest(page=name):
                    with urllib.request.urlopen(f'http://127.0.0.1:{http.server_port}/{name}.html',timeout=3) as r:
                        page=r.read().decode('utf-8')
                    self.assertTrue('src="/auxiliary-brand.js"' in page,name+' lacks shared script')
                    self.assertTrue('href="/auxiliary-brand.css"' in page,name+' lacks shared stylesheet')
        finally:http.shutdown();http.server_close();thread.join(3)

    def test_auxiliary_brand_assets_are_served(self):
        http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
        try:
            for name,kind in [('auxiliary-brand.js','text/javascript'),('auxiliary-brand.css','text/css')]:
                with self.subTest(asset=name):
                    with urllib.request.urlopen('http://127.0.0.1:'+str(http.server_port)+'/'+name,timeout=3) as r:
                        self.assertEqual(r.status,200);self.assertIn(kind,r.headers['Content-Type']);self.assertGreater(len(r.read()),50)
        finally:http.shutdown();http.server_close();thread.join(3)
if __name__=='__main__':unittest.main()
