import json
import os
import tempfile
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from content_catalog import Catalog, sha
from publish_contract import prepare, PublicationLedger, submit, reconcile

ACCOUNT = "fixture-creator-account"
OLD = "100000000000000001"
NEW = "100000000000000002"
OTHER = "100000000000000003"
SOURCE = "https://example.com/authorized-source"


class FakeMatrix:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.works = [{"workId": OLD, "title": "Earlier work"}]
        self.uploads = []
        self.stale = False
        self.two_new = False
        self.missing_horizontal = False
    def __call__(self, args, **kwargs):
        if "stats-sync" in args:
            if not self.stale:
                self.snapshot.write_text(json.dumps({"works": self.works}), encoding="utf8")
                t = time.time_ns()
                os.utime(self.snapshot,ns=(t,t))
            return SimpleNamespace(returncode=0, stdout="sync log\n"+json.dumps({"action":"sync","success":True,"workCount":len(self.works)}), stderr="")
        if "publish" in args:
            self.uploads.append((args,kwargs["env"]))
            title = args[args.index("-t")+1]
            self.works.append({"workId":NEW,"title":title})
            if self.two_new: self.works.append({"workId":OTHER,"title":title})
            log="自定义竖版封面已设置并校验通过\n"
            if not self.missing_horizontal: log+="自定义横版封面已设置并校验通过\n"
            log+="[dy-local] verified repost source: outside\n[dy-local] declaration dialog closed\n"
            return SimpleNamespace(returncode=0,stdout=log,stderr="")
        raise AssertionError("not a fake CLI operation")


class MatrixMediaTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name)
        self.catalog=Catalog(self.root/"catalog.sqlite",[self.root]); self.addCleanup(self.catalog.close)
        self.catalog.put_clip(dict(id="clip",batch="fixture",local_id="a",title="Draft"))
        self.files={}
        for role in ("video","cover3x4","cover4x3"):
            p=self.root/(role+(".mp4" if role=="video" else ".jpg"));p.write_bytes(role.encode());self.files[role]=p
        self.vid=self.catalog.put_version("clip","mobile-v2",self.files);self.catalog.c.commit()
        self.catalog.review(self.vid,0,"approved","Approved title","Source: "+SOURCE,["tag"])
        self.ledger=PublicationLedger(self.root/"pub.sqlite");self.addCleanup(self.ledger.close)
        self.stage=self.root/"stage";self.stage.mkdir()
        self.exe=self.root/"MatrixMedia.exe";self.exe.write_bytes(b"fixture executable")
        self.snapshot=self.root/"works.json";self.snapshot.write_text('{"works":[]}',encoding="utf8")
        self.fake=FakeMatrix(self.snapshot)
        self.proof={"account_id":ACCOUNT,"client_sha256":sha(self.exe),"double_cover":True,"repost_outside":True}

    def intent(self, options=True):
        return prepare(self.catalog,self.vid,"douyin",ACCOUNT,SOURCE,options={"declaration":"repost_outside"} if options else {})

    def adapter(self):
        from matrixmedia_adapter import MatrixMediaDouyinAdapter
        return MatrixMediaDouyinAdapter(self.exe,sha(self.exe),"00000000000",self.snapshot,ACCOUNT,
             session_guard=nullcontext,verify_session=lambda selector,path:dict(self.proof),runner=self.fake)

    def submit(self,p=None,a=None):
        p=p or self.intent();a=a or self.adapter()
        return submit(self.catalog,self.ledger,p,p["request_id"],a,self.stage)

    def test_exact_options_and_dual_covers_staged_once(self):
        p,a=self.intent(),self.adapter()
        self.assertEqual(p["options"],{"declaration":"repost_outside"})
        r=self.submit(p,a)
        self.assertEqual(r["state"],"submitted_unverified")
        self.assertEqual(r["remote_id"],NEW)
        args,env=self.fake.uploads[0]
        self.assertEqual(Path(args[args.index("--cover")+1]).name,"cover3x4.jpg")
        self.assertEqual(Path(args[args.index("--horizontal-cover")+1]).name,"cover4x3.jpg")
        self.assertEqual(args[args.index("--description")+1],"Source: "+SOURCE)
        self.assertEqual(env["MATRIXMEDIA_DY_REPOST_SOURCE"],"outside")
        with self.assertRaises(ValueError): self.submit(p,a)
        self.assertEqual(len(self.fake.uploads),1)
        self.assertEqual(reconcile(self.ledger,p,a)["state"],"cover_unverified")

    def test_account_proof_missing_or_wrong_blocks(self):
        p,a=self.intent(),self.adapter()
        self.proof["account_id"]="different"
        with self.assertRaises(ValueError):self.submit(p,a)
        self.assertEqual(self.fake.uploads,[])
        self.assertIsNone(self.ledger.status("clip","douyin"))

    def test_missing_dual_cover_capability_or_client_hash_blocks(self):
        p,a=self.intent(),self.adapter()
        self.proof["double_cover"]=False
        with self.assertRaises(ValueError):self.submit(p,a)
        self.proof["double_cover"]=True
        self.exe.write_bytes(b"changed binary")
        with self.assertRaises(ValueError):self.submit(p,a)
        self.assertEqual(self.fake.uploads,[])

    def test_stale_success_snapshot_blocks(self):
        self.fake.stale=True
        with self.assertRaises(ValueError):self.submit()
        self.assertIsNone(self.ledger.status("clip","douyin"))
        self.assertEqual(self.fake.uploads,[])

    def test_duplicate_name_existing_work_blocks(self):
        self.fake.works[0]["title"]="Approved title"
        with self.assertRaises(ValueError):self.submit()
        self.assertEqual(self.fake.uploads,[])

    def test_unknown_two_new_same_title_or_missing_ui_cover(self):
        p,a=self.intent(),self.adapter();self.fake.two_new=True
        r=self.submit(p,a)
        self.assertEqual(r["state"],"unknown")
        self.assertIsNone(r["remote_id"])
        with self.assertRaises(ValueError):reconcile(self.ledger,p,a)
        with self.assertRaises(ValueError):self.submit(p,a)
        self.assertEqual(len(self.fake.uploads),1)

    def test_missing_horizontal_ui_evidence_is_unknown_no_retry(self):
        p,a=self.intent(),self.adapter();self.fake.missing_horizontal=True
        r=self.submit(p,a)
        self.assertEqual(r["state"],"unknown")
        self.assertIsNone(r["remote_id"])
        with self.assertRaises(ValueError):self.submit(p,a)

    def test_declaration_must_explicitly_be_approved(self):
        p=self.intent(options=False)
        with self.assertRaises(ValueError):self.submit(p)
        self.assertEqual(self.fake.uploads,[])
