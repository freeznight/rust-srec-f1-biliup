import http.client,threading,unittest
from urllib.parse import urlencode
from http.server import ThreadingHTTPServer
from test_content_catalog import CatalogTests,CLIP
class WorkbenchTests(unittest.TestCase):
    def test_local_http_review_and_range(self):
        from workbench import make_handler
        f=CatalogTests();f.setUp();self.addCleanup(f.doCleanups);f.import_all()
        with f.c.c:
            f.c.c.execute("update versions set current=0 where kind='standard'")
            f.c.put_clip(dict(id='clip_20260101/clip68',batch='clip_20260101',local_id='clip68',title='Unselected candidate',day='2026-01-01'))
        v=next(x for x in f.c.detail(CLIP)["versions"] if x["kind"]=="mobile-v2");aid=next(a["id"] for a in v["assets"] if a["kind"]=="video")
        with ThreadingHTTPServer(("127.0.0.1",0),make_handler(f.db,[f.work],0,"secret")) as server:
            port=server.server_port;host="127.0.0.1:"+str(port);server.RequestHandlerClass=make_handler(f.db,[f.work],port,"secret");t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            def req(method,path,headers=None,data=None):
                x=http.client.HTTPConnection("127.0.0.1",port,timeout=10)
                try:
                    x.request(method,path,body=data,headers={"Host":host,**(headers or {})});r=x.getresponse();return r.status,r.read()
                finally:x.close()
            try:
                code,body=req("GET","/?tab=clips&q=Synthetic")
                self.assertEqual(code,200);self.assertIn(b"Synthetic clip",body)
                code,body=req("GET","/");self.assertEqual(code,200);self.assertNotIn(b"Unselected candidate",body)
                code,body=req("GET","/?view=candidate");self.assertEqual(code,200);self.assertIn(b"Unselected candidate",body);self.assertNotIn(b"Synthetic clip",body)
                code,body=req("GET","/clip?"+urlencode({"id":CLIP}));self.assertEqual(code,200);self.assertIn(b"preload=\"none\"",body);self.assertEqual(body.count(b'<video '),1)
                code,body=req("GET","/clip?"+urlencode({"id":CLIP,"history":1}));self.assertEqual(code,200);self.assertEqual(body.count(b'<video '),2)
                self.assertEqual(req("GET","/asset?"+urlencode({"id":aid}),{"Range":"bytes=0-3"}),(206,b"new "))
                self.assertEqual(req("GET","/asset?id=../../secret")[0],404)
                self.assertEqual(req("GET","/",{"Host":"evil.invalid"})[0],403)
                data=urlencode(dict(token="secret",version=v["id"],revision=0,state="approved",title="Edited",description="",tags="tag"))
                h={"Content-Type":"application/x-www-form-urlencoded","Origin":"http://"+host}
                self.assertEqual(req("POST","/review",{**h,"Origin":"https://evil.invalid"},data)[0],403)
                self.assertEqual(req("POST","/review",h,data)[0],303)
                self.assertEqual(req("POST","/review",h,data)[0],409)
                self.assertEqual(f.c.get_review(v["id"])["title"],"Edited")
            finally:server.shutdown();t.join()
if __name__=="__main__":unittest.main()
