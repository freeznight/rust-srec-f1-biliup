import json,tempfile,unittest
from pathlib import Path
from content_catalog import Catalog
from editorial_review import Desk
from editorial_draft import DraftDesk
from publish_contract import prepare

class EditorialTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.cat=Catalog(self.root/"catalog.sqlite",[self.root]);self.addCleanup(self.cat.close)
        self.paths={}
        for key in ("video","cover","douyin_vertical_cover","douyin_horizontal_cover"):
            p=self.root/(key+(".mp4" if key=="video" else ".jpg"));p.write_bytes(key.encode());self.paths[key]=str(p)
        self.rows=[dict(id="clip01",source_day="2026-01-01",title="[Series] Old title",title_prefix="[Series] ",description="demo",tags=["example"],duration=10,source_start=10,source_end=20,video_kind="mobile-v2",publication_status="draft_not_approved",**self.paths)]
        self.d=Desk(self.cat,self.root/"revisions",self.fake_cover);self.d.import_batch("demo",self.rows);self.draft=DraftDesk(self.d);self.cid="demo/clip01"
    def fake_cover(self,meta,title,out):
        out.mkdir(parents=True)
        result={}
        for key in ("cover","douyin_vertical_cover","douyin_horizontal_cover"):
            p=out/(key+".jpg");p.write_text(title+key,encoding="utf8");result[key]=str(p)
        return result
    def row(self,title="[Series] New title",state="approved",revision=0):
        return dict(id=self.cid,revision=revision,title=title,description="edited",tags=["example"],note="feedback",state=state)
    def test_draft_is_recovered_without_cover_mutation(self):
        r=self.row();self.draft.store("demo",[r])
        self.assertEqual(DraftDesk(self.d).drafts("demo")[self.cid],r)
        self.assertEqual(self.d.items("demo")[0]["title"],"[Series] Old title")
        self.assertFalse(self.d.submissions("demo"))
    def test_save_regenerates_covers_and_keeps_original_video(self):
        old=self.d.items("demo")[0];r=self.draft.commit("demo",[self.row("New title")])
        self.assertFalse(r["errors"])
        cur=self.d.items("demo")[0]
        self.assertEqual(cur["title"],"[Series] New title");self.assertNotEqual(cur["version"],old["version"]);self.assertEqual(cur["video"],old["video"])
        self.assertEqual(len(self.d.history(self.cid)),1)
        self.assertEqual(self.draft.drafts("demo"),{})
        for key in ("cover","douyin_vertical_cover","douyin_horizontal_cover"):
            self.assertIn("[Series] New title",Path(cur[key]).read_text("utf8"))
    def test_exact_submitted_revision_makes_platform_intents(self):
        old=self.d.items("demo")[0]
        with self.assertRaises(ValueError):prepare(self.cat,old["version"],"bilibili","demo","source")
        saved=self.d.save(self.cid,0,"[Series] Old title","edited",["example"],"note","approved")
        with self.assertRaises(ValueError):prepare(self.cat,saved["version"],"bilibili","demo","source")
        out=self.d.submit("demo",[(self.cid,saved["revision"])])
        a=prepare(self.cat,saved["version"],"bilibili","demo","source",{"tid":1})
        b=prepare(self.cat,saved["version"],"douyin","demo","source",{"declaration":"repost_outside"})
        self.assertEqual(a["title"],saved["title"]);self.assertEqual(set(b["assets"]),{"video","cover3x4","cover4x3"})
        self.assertEqual(out["clips"][0]["catalog_review_revision"],a["review_revision"])
        self.d.save(self.cid,1,saved["title"],"changed",[],"not approved","revise")
        with self.assertRaises(ValueError):prepare(self.cat,saved["version"],"bilibili","demo","source")
    def test_same_request_retry_does_not_create_extra_revision(self):
        r=self.row();a=self.draft.commit("demo",[r]);b=self.draft.commit("demo",[r])
        self.assertEqual(a["submission"]["id"],b["submission"]["id"]);self.assertEqual(len(self.d.submissions("demo")),1)
    def test_failed_cover_retains_edit(self):
        r=self.row();self.d.cover_factory=lambda *args: (_ for _ in ()).throw(ValueError("cover failure"))
        result=self.draft.commit("demo",[r]);self.assertTrue(result["errors"]);self.assertEqual(self.draft.drafts("demo")[self.cid],r)
        self.assertFalse(self.d.submissions("demo"))
    def test_skip_and_reimport_preserve_review(self):
        r=self.row(state="skip");out=self.draft.commit("demo",[r]);self.assertFalse(out["errors"]);self.assertIsNone(out["submission"])
        self.d.import_batch("demo",self.rows);self.assertEqual(self.d.items("demo")[0]["note"],"feedback")
    def test_hash_mismatch_and_stale_revision_refused(self):
        saved=self.d.save(self.cid,0,"[Series] Old title","edited",[], "note","approved")
        with self.assertRaises(ValueError):self.d.save(self.cid,0,"[Series] Old title","edited",[],"note","approved")
        Path(saved["video"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):self.d.submit("demo",[(self.cid,1)])

    def test_followup_submission_can_include_earlier_approval(self):
        r=self.d.save(self.cid,0,"[Series] Old title","edited",[],"note","approved")
        self.d.submit("demo",[(self.cid,1)])
        second=self.root/"second.mp4";second.write_bytes(b"second synthetic video")
        rows=[dict(self.rows[0],id="clip02",title="[Series] Second",video=str(second))]
        self.d.import_batch("demo",rows)
        self.d.save("demo/clip02",0,"[Series] Second","edited",[],"note","approved")
        result=self.d.submit("demo",[(self.cid,1),("demo/clip02",1)])
        self.assertEqual(len(result["clips"]),2)
        self.assertEqual(self.cat.get_review(r["version"])["revision"],1)
    def test_generic_review_cannot_bypass_explicit_submission(self):
        r=self.d.items("demo")[0]
        self.cat.review(r["version"],0,"approved",r["title"],r["description"],r["tags"])
        with self.assertRaisesRegex(ValueError,"editorial"):
            prepare(self.cat,r["version"],"bilibili","account","source")

    def test_duplicate_video_under_another_batch_refused(self):
        with self.assertRaisesRegex(ValueError,"duplicate"):
            self.d.import_batch("another",self.rows)
    def test_changed_old_video_refuses_cover_revision(self):
        Path(self.paths["video"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.d.save(self.cid,0,"[Series] New title","",[],"","approved")
    def test_draft_history_preserves_replaced_draft(self):
        first=self.row();second=dict(first,note="second note")
        self.draft.store("demo",[first]);self.draft.store("demo",[second])
        self.assertEqual(self.draft.drafts("demo")[self.cid],second)
        self.assertEqual([r["note"] for r in self.draft.draft_history(self.cid)],["second note","feedback"])
    def test_empty_title_does_not_lose_edits(self):
        row=self.row(title="")
        result=self.draft.commit("demo",[row])
        self.assertTrue(result["errors"])
        self.assertEqual(self.draft.drafts("demo")[self.cid],row)

    def test_receipt_import_is_exact_and_idempotent(self):
        from publish_contract import PublicationLedger,submit,reconcile
        from test_publish_contract import FakeAdapter
        from editorial_receipts import import_receipts
        self.draft.commit("demo",[self.row()])
        r=self.d.items("demo")[0]
        intent=prepare(self.cat,r["version"],"douyin","example-account","source")
        ledger=PublicationLedger(self.root/"publish.sqlite");self.addCleanup(ledger.close)
        adapter=FakeAdapter()
        submit(self.cat,ledger,intent,intent["request_id"],adapter,self.root)
        self.assertEqual(import_receipts(self.cat,ledger.c),1)
        self.assertEqual(import_receipts(self.cat,ledger.c),0)
        self.assertEqual(self.cat.latest([self.cid])[self.cid][0]["state"],"submitted")
        reconcile(ledger,intent,adapter)
        self.d.save(self.cid,1,"[Series] Later title","",[],"","revise")
        self.assertEqual(import_receipts(self.cat,ledger.c),1)
        receipt=self.cat.latest([self.cid])[self.cid][0]
        self.assertEqual((receipt["version_id"],receipt["state"]),(r["version"],"creator_verified"))
        self.assertNotEqual(receipt["version_id"],self.d.items("demo")[0]["version"])

    def test_unsent_changed_draft_blocks_previous_publication_intent(self):
        self.draft.commit("demo",[self.row()])
        r=self.d.items("demo")[0]
        prior=prepare(self.cat,r["version"],"bilibili","account","source")
        self.draft.store("demo",[self.row(state="skip",revision=r["revision"])])
        with self.assertRaisesRegex(ValueError,"draft"):
            prepare(self.cat,r["version"],"bilibili","account","source")
