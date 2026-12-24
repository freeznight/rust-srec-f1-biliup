import json, sqlite3, tempfile, unittest
from pathlib import Path
from contextlib import closing

class StudioTests(unittest.TestCase):
    def test_missing_storage_never_creates_file(self):
        from studio_preview import snapshot
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=root/'missing.sqlite'
            s=snapshot(db,root/'missing')
            self.assertEqual(s['recording_storage'],'offline')
            self.assertEqual(s['clip_storage'],'offline')
            self.assertFalse(db.exists())
    def test_realistic_local_projection_and_escaping(self):
        from studio_preview import snapshot, render
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=root/'fixture.sqlite'
            with closing(sqlite3.connect(db)) as c, c:
                c.execute('create table sessions(sid text,title text,status text,start_ms integer,bv text,updated text)')
                c.execute('insert into sessions values(?,?,?,?,?,?)',('fake','<script>alert(1)</script>','submitted',1000,'BV0000000000','2026-12-01'))
            before=db.read_bytes()
            b=root/'clip_20261201';b.mkdir();(b/'candidates.json').write_text(json.dumps([{'id':'clip01','title':'Fixture <clip>'}]),encoding='utf8')
            s=snapshot(db,root);page=render(s)
            self.assertEqual(len(s['recordings']),1);self.assertEqual(s['clips'][0]['state'],'preparing')
            self.assertNotIn('<script>alert(1)</script>',page)
            self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;',page)
            self.assertIn('Fixture &lt;clip&gt;',page)
            self.assertEqual(db.read_bytes(),before)

    def test_loopback_http_has_no_mutation_routes(self):
        import http.client, threading
        from http.server import ThreadingHTTPServer
        from studio_preview import make_handler
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'missing.sqlite'
            with ThreadingHTTPServer(('127.0.0.1',0),make_handler(db,None,0)) as server:
                server.RequestHandlerClass=make_handler(db,None,server.server_port)
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                try:
                    for method,host,path,status in [('GET','127.0.0.1:'+str(server.server_port),'/',200),('GET','evil.invalid','/',403),('POST','127.0.0.1:'+str(server.server_port),'/settings',501)]:
                        conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
                        try:
                            conn.request(method,path,headers={'Host':host});response=conn.getresponse();self.assertEqual(response.status,status);response.read()
                        finally:conn.close()
                finally:server.shutdown();thread.join()
            self.assertFalse(db.exists())
