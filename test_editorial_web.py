import http.client,json,threading,unittest,tempfile
from pathlib import Path
from http.server import ThreadingHTTPServer
from PIL import Image
import test_editorial_desk
from editorial_web_v2 import make_handler_v2
from editorial_cover import RealCovers
from editorial_import import import_render
from content_catalog import Catalog
from asr_profile import stat_identity
from publish_contract import prepare

class HTTPTests(unittest.TestCase):
    def test_draft_survives_reload_and_submit_is_idempotent(self):
        f=test_editorial_desk.EditorialTests();f.setUp();self.addCleanup(f.doCleanups)
        with ThreadingHTTPServer(("127.0.0.1",0),make_handler_v2(f.cat.path,[f.root],0,"test-secret",f.root/"revisions",f.fake_cover)) as server:
            port=server.server_port;host="127.0.0.1:"+str(port);server.RequestHandlerClass=make_handler_v2(f.cat.path,[f.root],port,"test-secret",f.root/"revisions",f.fake_cover)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def req(method,url,data=None,origin=None):
                c=http.client.HTTPConnection("127.0.0.1",port,timeout=20)
                h={"Host":host}
                if data is not None:h.update({"Origin":origin or "http://"+host,"Content-Type":"application/json"})
                try:
                    c.request(method,url,body=json.dumps(data).encode() if data is not None else None,headers=h);r=c.getresponse();return r.status,r.read()
                finally:c.close()
            try:
                code,body=req("GET","/desk?batch=demo");self.assertEqual(code,200);self.assertNotIn(b'type=checkbox',body)
                self.assertIn(b'localStorage',req("GET","/desk.js")[1])
                data={"batch":"demo","token":"test-secret","rows":[f.row()]}
                self.assertEqual(req("POST","/desk/draft",data,"https://example.invalid")[0],403)
                self.assertEqual(req("POST","/desk/draft",dict(data,token="wrong"))[0],403)
                self.assertEqual(req("POST","/desk/draft",data)[0],200)
                self.assertIn(b"New title",req("GET","/desk?batch=demo")[1])
                code,b=req("POST","/desk/commit",data);self.assertEqual(code,200);first=json.loads(b)["submission"]
                self.assertEqual(json.loads(req("POST","/desk/commit",data)[1])["submission"]["id"],first["id"])
                self.assertIn(b"New title",req("GET","/desk/submissions?batch=demo")[1])
            finally:server.shutdown();thread.join()

class ActualCoverTest(unittest.TestCase):
    def test_import_and_title_regeneration_on_synthetic_frame(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);task=root/"clip_20260101_demo";task.mkdir()
            src=root/"source.mp4";src.write_bytes(b"synthetic source identity")
            (task/"source.json").write_text(json.dumps(dict(source=str(src),fingerprint=dict(source=stat_identity(src)))),encoding="utf8")
            video=task/"short_subtitles_mobile_v2"/"clip01_mobile.mp4";video.parent.mkdir();video.write_bytes(b"synthetic video")
            folder=video.parent/"platform_covers";folder.mkdir()
            cover=task/"short_subtitles"/"clip01_cover.jpg";cover.parent.mkdir()
            frame=task/"cover_source_clean"/"clip01_frame.jpg";frame.parent.mkdir()
            for path,size in [(cover,(1280,720)),(folder/"clip01_cover_3x4.jpg",(1080,1440)),(folder/"clip01_cover_4x3.jpg",(1440,1080)),(frame,(720,1280))]:
                Image.new("RGB",size,"navy").save(path)
            srt=task/"selected_subtitles"/"clip01.srt";srt.parent.mkdir();srt.write_text("fixture")
            manifest=task/"drafts.json";manifest.write_text(json.dumps([dict(id="clip01",title="Old title",video=str(video),cover=str(cover),video_kind="mobile-v2",publication_status="draft_not_approved",source_start=0,source_end=2,duration=2)]),encoding="utf8")
            cat=Catalog(root/"catalog.sqlite",[root])
            try:
                self.assertEqual(import_render(cat,manifest,task.name,"2026-01-01"),1)
                from editorial_review import Desk
                cfg=Path(__file__).with_name("clip_render_profile.example.json")
                desk=Desk(cat,root/"revisions",RealCovers(cfg,[root]))
                old=desk.items(task.name)[0]
                r=desk.save(task.name+"/clip01",0,"New title","",[],"note","approved")
                self.assertNotEqual(old["version"],r["version"])
                self.assertEqual(old["video"],r["video"])
                for key,size in [("cover",(1280,720)),("douyin_vertical_cover",(1080,1440)),("douyin_horizontal_cover",(1440,1080))]:
                    with Image.open(r[key]) as im:self.assertEqual(im.size,size)
                desk.submit(task.name,[(task.name+"/clip01",1)])
                self.assertEqual(prepare(cat,r["version"],"douyin","account","source")["title"],"New title")
                (task/("\u6295\u7a3f\u8d44\u6599.json")).write_text(manifest.read_text("utf8"),encoding="utf8")
                (video.parent/"render_results.json").write_text(json.dumps([dict(id="clip01",file=str(video))]),encoding="utf8")
                from catalog_import import import_batch
                with cat.c:import_batch(cat,task)
                self.assertEqual(desk.items(task.name)[0]["version"],r["version"])
                self.assertEqual(cat.c.execute("select title from clips where id=?",(task.name+"/clip01",)).fetchone()[0],"New title")
                self.assertEqual(prepare(cat,r["version"],"douyin","account","source")["title"],"New title")
                frame.write_bytes(b"changed")
                with self.assertRaises(ValueError):desk.save(task.name+"/clip01",1,"Another title","",[],"","approved")
            finally:cat.close()
