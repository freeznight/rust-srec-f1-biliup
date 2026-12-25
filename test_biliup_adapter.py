import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from io import BytesIO
from types import SimpleNamespace

from PIL import Image
from content_catalog import Catalog, sha
from publish_contract import prepare, PublicationLedger, submit, reconcile

BV = "BV0000000001"
OLD = "BV0000000002"
MID = "1234"
ACCOUNT = hashlib.sha256(("srec-account:" + MID).encode()).hexdigest()


class FakeCli:
    def __init__(self):
        self.uploads = []
        self.owner = MID
        self.duplicate = False
        self.acknowledged = True
        self.archive_changes = {}
    def __call__(self, args, **kwargs):
        args = [str(x) for x in args]
        if "--version" in args:
            return SimpleNamespace(returncode=0, stdout="biliup 1.3.8", stderr="")
        if "list" in args:
            title = "Approved title" if self.duplicate else "Previous work"
            return SimpleNamespace(returncode=0, stdout=f"{OLD}\t{title}\tOK\n", stderr="")
        if "show" in args:
            bv = args[-1]
            archive = dict(bvid=bv, mid=self.owner, title="Approved title", copyright=2,
                           source="https://example.com/source", is_only_self=0, tid=21,
                           desc="Approved caption", tag="tag", cover="https://i0.hdslb.com/fixture.jpg")
            archive.update(self.archive_changes)
            return SimpleNamespace(returncode=0, stdout=json.dumps(dict(archive=archive, videos=[{"cid":1}])), stderr="")
        if "upload" in args:
            self.uploads.append(args)
            return SimpleNamespace(returncode=0, stdout="投稿成功 " + BV if self.acknowledged else "unclear", stderr="")
        raise AssertionError("unexpected CLI operation")


class BiliupAdapterTests(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.root = Path(self.t.name)
        self.cat = Catalog(self.root/"catalog.sqlite", [self.root])
        self.addCleanup(self.cat.close)
        self.cat.put_clip(dict(id="clip", batch="fixture", local_id="01", title="Draft"))
        self.video = self.root/"video.mp4"; self.video.write_bytes(b"synthetic video")
        self.cover = self.root/"cover.jpg"; Image.new("RGB",(32,18),"red").save(self.cover)
        self.vid = self.cat.put_version("clip","mobile-v2",{"video":self.video,"cover16":self.cover})
        self.cat.c.commit()
        self.cat.review(self.vid,0,"approved","Approved title","Approved caption",["tag"])
        self.cookie = self.root/"login.json"
        self.cookie.write_text(json.dumps({"token_info":{"mid":MID,"access_token":"synthetic-secret-value"}}))
        self.exe = self.root/"biliup.exe"; self.exe.write_bytes(b"offline fixture")
        self.stage = self.root/"stage"; self.stage.mkdir()
        self.ledger=PublicationLedger(self.root/"publication.sqlite"); self.addCleanup(self.ledger.close)
        self.cli=FakeCli()
    def intent(self):
        return prepare(self.cat,self.vid,"bilibili",ACCOUNT,"https://example.com/source",options={"tid":21})
    def adapter(self):
        from biliup_adapter import BiliupAdapter
        return BiliupAdapter(self.exe,self.cookie,ACCOUNT,self.cat.asset,runner=self.cli,cover_fetch=lambda _:self.cover.read_bytes())
    def test_options_bound_to_request_and_exact_upload(self):
        p=self.intent(); a=self.adapter()
        self.assertEqual(p["options"],{"tid":21})
        changed=prepare(self.cat,self.vid,"bilibili",ACCOUNT,"https://example.com/source",options={"tid":22})
        self.assertNotEqual(p["request_id"],changed["request_id"])
        r=submit(self.cat,self.ledger,p,p["request_id"],a,self.stage)
        self.assertEqual(r["state"],"submitted_unverified")
        self.assertEqual(r["remote_id"],BV)
        args=self.cli.uploads[0]
        for opt,value in (("--tid","21"),("--copyright","2"),("--source","https://example.com/source"),
                          ("--title","Approved title"),("--desc","Approved caption"),("--is-only-self","0")):
            self.assertEqual(args[args.index(opt)+1],value)
        self.assertEqual(Path(args[args.index("--cover")+1]).name,"cover16.jpg")
        self.assertEqual(Path(args[-1]).name,"video.mp4")
        self.assertEqual(len(self.cli.uploads),1)
        self.assertNotIn("synthetic-secret-value", " ".join(self.cli.uploads[0]))
    def test_remote_wrong_account_blocks_upload(self):
        p,a=self.intent(),self.adapter(); self.cli.owner="wrong"
        with self.assertRaises(ValueError): submit(self.cat,self.ledger,p,p["request_id"],a,self.stage)
        self.assertIsNone(self.ledger.status("clip","bilibili"))
        self.assertEqual(self.cli.uploads,[])
    def test_duplicate_title_blocks_upload(self):
        p,a=self.intent(),self.adapter(); self.cli.duplicate=True
        with self.assertRaises(ValueError): submit(self.cat,self.ledger,p,p["request_id"],a,self.stage)
        self.assertIsNone(self.ledger.status("clip","bilibili"))
        self.assertEqual(self.cli.uploads,[])
    def test_unknown_result_is_never_inferred_from_title(self):
        p,a=self.intent(),self.adapter(); self.cli.acknowledged=False
        self.assertEqual(submit(self.cat,self.ledger,p,p["request_id"],a,self.stage)["state"],"unknown")
        with self.assertRaises(ValueError): reconcile(self.ledger,p,a)
        self.assertEqual(len(self.cli.uploads),1)
        self.assertNotIn("synthetic-secret-value", " ".join(self.cli.uploads[0]))
    def test_matching_cover_independent_creator_verification_not_public_playback(self):
        p,a=self.intent(),self.adapter()
        submit(self.cat,self.ledger,p,p["request_id"],a,self.stage)
        self.assertEqual(reconcile(self.ledger,p,a)["state"],"creator_verified")
        out=BytesIO(); Image.new("RGB",(32,18),"blue").save(out,format="JPEG")
        a.cover_fetch=lambda _:out.getvalue()
        self.assertEqual(reconcile(self.ledger,p,a)["state"],"cover_unverified")
    def test_metadata_mismatch_and_non_bili_cover_url_refused(self):
        p,a=self.intent(),self.adapter()
        submit(self.cat,self.ledger,p,p["request_id"],a,self.stage)
        self.cli.archive_changes={"title":"Unexpected"}
        with self.assertRaises(ValueError): reconcile(self.ledger,p,a)
        self.cli.archive_changes={"cover":"https://example.com/other.jpg"}
        self.assertEqual(reconcile(self.ledger,p,a)["state"],"cover_unverified")
    def test_category_required_and_credentials_never_sent_as_args(self):
        p=prepare(self.cat,self.vid,"bilibili",ACCOUNT,"https://example.com/source")
        a=self.adapter()
        with self.assertRaises(ValueError): submit(self.cat,self.ledger,p,p["request_id"],a,self.stage)
        self.assertIsNone(self.ledger.status("clip","bilibili"))
        self.assertEqual(self.cli.uploads,[])

    def test_reject_unvalidated_client_version_before_reservation(self):
        p,a=self.intent(),self.adapter()
        original=self.cli.__call__
        a.runner=lambda args,**kwargs: SimpleNamespace(returncode=0,stdout="biliup 1.9.0",stderr="") if "--version" in args else original(args,**kwargs)
        with self.assertRaises(ValueError): submit(self.cat,self.ledger,p,p["request_id"],a,self.stage)
        self.assertIsNone(self.ledger.status("clip","bilibili"))
        self.assertEqual(self.cli.uploads,[])

    def test_reject_login_identity_before_reservation(self):
        p,a=self.intent(),self.adapter()
        self.cookie.write_text(json.dumps({"token_info":{"mid":"9999"}}))
        with self.assertRaises(ValueError): submit(self.cat,self.ledger,p,p["request_id"],a,self.stage)
        self.assertIsNone(self.ledger.status("clip","bilibili"))
        self.assertEqual(self.cli.uploads,[])
