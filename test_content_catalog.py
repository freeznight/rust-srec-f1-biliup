import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing

SID="11111111-1111-4111-8111-111111111111"
BATCH="clip_20260101"
CLIP=BATCH+"/clip01"
BV="BV0000000001"

def write(path, obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj),encoding="utf8")

class CatalogTests(unittest.TestCase):
    def setUp(self):
        from content_catalog import Catalog
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.work=self.root/"work"; self.work.mkdir()
        self.batch=self.work/BATCH; self.batch.mkdir()
        self.media=self.batch/"standard.mp4"; self.media.write_bytes(b"synthetic clip bytes")
        self.mobile=self.batch/"short_subtitles_mobile_v2"/"mobile.mp4"; self.mobile.parent.mkdir(); self.mobile.write_bytes(b"new version bytes")
        self.h=hashlib.sha256(self.media.read_bytes()).hexdigest()
        self.mh=hashlib.sha256(self.mobile.read_bytes()).hexdigest()
        self.ledger=self.root/"source.sqlite"
        with closing(sqlite3.connect(self.ledger)) as c,c:
            c.execute("create table sessions(sid text,title text,status text,start_ms integer,bv text,updated text,path text)")
            c.execute("insert into sessions values(?,?,?,?,?,?,?)",(SID,"Example creator recording","submitted",1767225600000,BV,"2026-01-01",None))
        write(self.batch/"source.json",{"sid":SID,"title":"Recording A","bv":BV})
        write(self.batch/"clip_results.json",[{"id":"clip01","title":"Synthetic clip","start":10,"end":30,"duration":20,"output":str(self.media)}])
        write(self.batch/"bili_approved_manifest.json",[{"id":"clip01","title":"Synthetic clip","video":str(self.media),"video_sha256":self.h,"duration":20}])
        write(self.batch/"bili_submission_ledger.json",{"clip01":{"status":"verified_submitted","title":"Synthetic clip","sha256":self.h,"bv":BV,"state":-30}})
        write(self.batch/"short_subtitles_mobile_v2"/"render_results.json",[{"id":"clip01","file":str(self.mobile),"duration":20}])
        write(self.batch/"short_subtitles_mobile_v2"/"douyin_publish"/"publication_ledger.json",{"jobs":{"clip01":{"state":"creator_work_verified","remote_id":"123456","files":[{"path":str(self.mobile),"sha256":self.mh}]}}})
        write(self.batch/"short_subtitles_mobile_v2"/"kuaishou_publish"/"publication_ledger.json",{"jobs":{"clip01":{"state":"blocked_app_qr_verification_remote_no_new_work","files":[{"path":str(self.mobile),"sha256":self.mh}]}}})
        self.db=self.root/"catalog.sqlite"
        self.c=Catalog(self.db,[self.work])
        self.addCleanup(self.c.close)
    def import_all(self):
        return self.c.import_sources(self.ledger,self.work)
    def test_import_idempotent_version_bound_receipts_and_readonly_sources(self):
        raw=self.ledger.read_bytes()
        self.import_all(); self.import_all()
        a=self.c.detail(CLIP)
        self.assertEqual(a["session_id"],SID)
        self.assertEqual(len(a["versions"]),2)
        self.assertEqual(len(a["receipts"]),3)
        states={r["platform"]:r["state"] for r in a["receipts"]}
        self.assertEqual(states,{"bilibili":"reviewing","douyin":"creator_verified","kuaishou":"verification_required"})
        self.assertNotEqual(a["receipts"][0]["version_id"],None)
        self.assertEqual(self.ledger.read_bytes(),raw)
        self.assertEqual(self.c.list_clips(q="synthetic",limit=1)["total"],1)
        self.assertEqual(self.c.list_clips(platform="kuaishou",platform_state="verification_required")["total"],1)
    def test_old_version_kept_and_receipt_not_rebound_after_file_changed(self):
        self.import_all()
        old=self.c.detail(CLIP); v=next(x for x in old["versions"] if x["kind"]=="mobile-v2")["id"]
        self.mobile.write_bytes(b"changed bytes, not uploaded")
        self.import_all()
        current=self.c.detail(CLIP)
        self.assertEqual(len(current["versions"]),3)
        dy=next(x for x in current["receipts"] if x["platform"]=="douyin")
        self.assertEqual(dy["version_id"],v)
        self.assertNotEqual(next(x for x in current["versions"] if x["current"] and x["kind"]=="mobile-v2")["id"],v)
    def test_approval_persists_and_checks_version_revision_and_bytes(self):
        self.import_all()
        v=next(x for x in self.c.detail(CLIP)["versions"] if x["kind"]=="mobile-v2")
        self.c.review(v["id"],0,"approved","Edited title","Description",["tag"])
        self.assertEqual(self.c.get_review(v["id"])["state"],"approved")
        self.import_all()
        self.assertEqual(self.c.get_review(v["id"])["title"],"Edited title")
        with self.assertRaises(ValueError):self.c.review(v["id"],0,"returned","Title","",[])
        self.mobile.write_bytes(b"changed again")
        with self.assertRaises(ValueError):self.c.review(v["id"],1,"approved","Title","",[])
    def test_invalid_receipt_unlinked_and_offline_source_preserves_history(self):
        write(self.batch/"short_subtitles_mobile_v2"/"douyin_publish"/"publication_ledger.json",{"jobs":{"clip01":{"state":"creator_work_verified","remote_id":"123","files":[{"path":str(self.mobile),"sha256":"f"*64}]}}})
        self.import_all()
        r=next(x for x in self.c.detail(CLIP)["receipts"] if x["platform"]=="douyin")
        self.assertIsNone(r["version_id"])
        self.c.import_sources(self.root/"missing.sqlite",self.root/"offline")
        self.assertEqual(self.c.list_clips()["total"],1)
        self.assertFalse((self.root/"missing.sqlite").exists())
    def test_invalid_media_root_and_foreign_database(self):
        from content_catalog import Catalog
        with self.assertRaises(ValueError):Catalog(self.ledger,[self.work])
        outside=self.root/"private.mp4";outside.write_bytes(b"not in configured media root")
        write(self.batch/"clip_results.json",[{"id":"clip02","title":"Bad","output":str(outside)}])
        self.import_all()
        row=self.c.detail(BATCH+"/clip02")
        self.assertFalse(row["versions"])
    def test_cover_hash_mismatch_never_binds_receipt_to_wrong_version(self):
        img=self.mobile.parent/'platform_covers'/'clip01_cover_3x4.jpg';img.parent.mkdir();img.write_bytes(b'changed cover')
        write(self.batch/'short_subtitles_mobile_v2'/'douyin_publish'/'publication_ledger.json',{'jobs':{'clip01':{'state':'creator_work_verified','remote_id':'123','files':[{'path':str(self.mobile),'sha256':self.mh},{'path':str(img),'sha256':'f'*64}]}}})
        self.import_all()
        r=next(x for x in self.c.detail(CLIP)['receipts'] if x['platform']=='douyin')
        self.assertIsNone(r['version_id'])

    def test_mobile_only_draft_exposes_single_current_version_for_all_platforms(self):
        self.import_all()
        cover=self.batch/'bili_cover.jpg';cover.write_bytes(b'cover')
        write(self.batch/'投稿资料.json',[{'id':'clip01','title':'Mobile only','video':str(self.mobile),'video_kind':'mobile-v2','cover':str(cover),'duration':20}])
        write(self.batch/'bili_approved_manifest.json',[{'id':'clip01','title':'Mobile only','video':str(self.mobile),'video_sha256':self.mh,'duration':20}])
        write(self.batch/'bili_submission_ledger.json',{'clip01':{'status':'verified_submitted','sha256':self.mh,'cover_sha256':hashlib.sha256(cover.read_bytes()).hexdigest(),'bv':BV,'state':-30}})
        self.import_all()
        row=self.c.detail(CLIP); current=[v for v in row['versions'] if v['current']]
        self.assertEqual([v['kind'] for v in current],['mobile-v2'])
        self.assertIn('cover16',{a['kind'] for a in current[0]['assets']})
        r=next(r for r in row['receipts'] if r['platform']=='bilibili')
        self.assertEqual(r['version_id'],current[0]['id'])

    def test_malformed_manifest_preserves_prior_catalog(self):
        self.import_all()
        original=self.c.detail(CLIP)['title']
        (self.batch/'bili_approved_manifest.json').write_text('{',encoding='utf8')
        res=self.import_all()
        self.assertEqual(len(res['warnings']),1)
        self.assertEqual(self.c.detail(CLIP)['title'],original)

    def test_batch_review_atomic_on_conflict(self):
        self.import_all()
        vs=self.c.detail(CLIP)["versions"]
        self.c.review(vs[0]["id"],0,"returned","Review","",[])
        with self.assertRaises(ValueError):
            self.c.batch_review([(vs[1]["id"],0),(vs[0]["id"],0)],"approved")
        self.assertIsNone(self.c.get_review(vs[1]["id"]))

if __name__=="__main__":unittest.main()
