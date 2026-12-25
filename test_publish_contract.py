import tempfile
import unittest
from pathlib import Path
from content_catalog import Catalog, sha


class FakeAdapter:
    platform = "douyin"
    account_id = "example-account"

    def __init__(self, failure=None):
        self.sent = 0
        self.failure = failure
        self.seen = None

    def send(self, intent, files):
        self.sent += 1
        self.seen = {role: sha(path) for role, path in files.items()}
        if self.failure:
            raise self.failure
        return dict(request_id=intent["request_id"], platform=self.platform,
                    account_id=self.account_id, remote_id="example-work",
                    assets=self.seen)

    def inspect(self, intent, known_remote_id):
        return dict(request_id=intent["request_id"], platform=self.platform,
                    account_id=self.account_id, remote_id="example-work",
                    creator_verified=True, public_verified=False,
                    verified_covers=["cover3x4", "cover4x3"])


class PublishContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cat = Catalog(self.root / "catalog.sqlite", [self.root])
        self.addCleanup(self.cat.close)
        self.cat.put_clip(dict(id="clip", batch="fixture", local_id="01", title="Example clip"))
        self.files = {}
        for role in ("video", "cover16", "cover3x4", "cover4x3", "cover_vertical"):
            p = self.root / (role + (".mp4" if role == "video" else ".jpg"))
            p.write_bytes(("synthetic " + role).encode())
            self.files[role] = p
        self.vid = self.cat.put_version("clip", "mobile-v2", self.files)
        self.cat.c.commit()
        self.cat.review(self.vid, 0, "approved", "Reviewed title", "Reviewed caption", ["topic"])
        self.ledger_path = self.root / "publish.sqlite"
        self.stage = self.root / "stage"
        self.stage.mkdir()

    def plan(self, platform="douyin"):
        import publish_contract as pc
        return pc.prepare(self.cat, self.vid, platform, "example-account", "authorized source")

    def ledger(self):
        import publish_contract as pc
        l = pc.PublicationLedger(self.ledger_path)
        self.addCleanup(l.close)
        return l

    def test_dry_run_uses_exact_review_and_all_platform_covers(self):
        p = self.plan()
        self.assertEqual(p["title"], "Reviewed title")
        self.assertEqual(p["review_revision"], 1)
        self.assertEqual(set(p["assets"]), {"video", "cover3x4", "cover4x3"})
        self.assertEqual(p["assets"]["cover3x4"]["sha256"], sha(self.files["cover3x4"]))
        self.assertEqual(set(self.plan("bilibili")["assets"]), {"video", "cover16"})
        self.assertEqual(set(self.plan("kuaishou")["assets"]), {"video", "cover_vertical"})
        self.assertFalse(self.ledger_path.exists())

    def test_returned_or_superseded_review_is_not_eligible(self):
        self.cat.review(self.vid, 1, "returned", "Reviewed title", "", [])
        with self.assertRaises(ValueError): self.plan()
        self.files["video"].write_bytes(b"new version")
        self.cat.put_version("clip", "mobile-v2", self.files)
        self.cat.c.commit()
        with self.assertRaises(ValueError): self.plan()

    def test_missing_or_changed_cover_refuses(self):
        self.files["cover4x3"].write_bytes(b"changed")
        with self.assertRaises(ValueError): self.plan()
        self.files["cover4x3"].unlink()
        with self.assertRaises(ValueError): self.plan()

    def test_imported_receipt_blocks_duplicate(self):
        self.cat.put_receipt("clip", "douyin", "creator_verified", "creator", "work",
                             sha(self.files["video"]), "legacy", 10)
        self.cat.c.commit()
        with self.assertRaises(ValueError): self.plan()
        self.assertEqual(self.plan("bilibili")["platform"], "bilibili")

    def test_exact_authorization_and_account_required(self):
        import publish_contract as pc
        p, l, a = self.plan(), self.ledger(), FakeAdapter()
        with self.assertRaises(ValueError): pc.submit(self.cat, l, p, "", a, self.stage)
        a.account_id = "different-account"
        with self.assertRaises(ValueError): pc.submit(self.cat, l, p, p["request_id"], a, self.stage)
        a.account_id = "example-account"
        modified = dict(p, title="Unapproved title")
        with self.assertRaises(ValueError): pc.submit(self.cat, l, modified, p["request_id"], a, self.stage)
        self.assertEqual(a.sent, 0)
        self.assertIsNone(l.status("clip", "douyin"))

    def test_stale_revision_or_modified_bytes_blocks_before_send(self):
        import publish_contract as pc
        p, l, a = self.plan(), self.ledger(), FakeAdapter()
        self.cat.review(self.vid, 1, "approved", "Revised title", "", [])
        with self.assertRaises(ValueError): pc.submit(self.cat, l, p, p["request_id"], a, self.stage)
        p = self.plan()
        self.files["video"].write_bytes(b"tampered")
        with self.assertRaises(ValueError): pc.submit(self.cat, l, p, p["request_id"], a, self.stage)
        self.assertEqual(a.sent, 0)

    def test_send_once_after_reopen_and_creator_public_are_distinct(self):
        import publish_contract as pc
        p, l, a = self.plan(), self.ledger(), FakeAdapter()
        r = pc.submit(self.cat, l, p, p["request_id"], a, self.stage)
        self.assertEqual(r["state"], "submitted_unverified")
        self.assertEqual(r["remote_id"], "example-work")
        self.assertEqual(a.seen, {k:v["sha256"] for k,v in p["assets"].items()})
        l2 = self.ledger()
        with self.assertRaises(ValueError): pc.submit(self.cat, l2, p, p["request_id"], a, self.stage)
        self.assertEqual(a.sent, 1)
        r = pc.reconcile(l2, p, a)
        self.assertEqual(r["state"], "creator_verified")

    def test_uncertain_send_persists_and_only_readonly_reconciliation(self):
        import publish_contract as pc
        p,l,a = self.plan(), self.ledger(), FakeAdapter(TimeoutError("lost response"))
        r = pc.submit(self.cat,l,p,p["request_id"],a,self.stage)
        self.assertEqual(r["state"], "unknown")
        with self.assertRaises(ValueError): pc.submit(self.cat,l,p,p["request_id"],a,self.stage)
        self.assertEqual(a.sent,1)
        self.assertEqual(pc.reconcile(l,p,a)["state"], "creator_verified")
        self.assertEqual(a.sent,1)

    def test_mismatched_observation_and_missing_cover_never_public(self):
        import publish_contract as pc
        p,l,a = self.plan(), self.ledger(), FakeAdapter()
        pc.submit(self.cat,l,p,p["request_id"],a,self.stage)
        original = a.inspect
        a.inspect = lambda i, r: dict(original(i,r), remote_id="other-work")
        with self.assertRaises(ValueError): pc.reconcile(l,p,a)
        self.assertEqual(l.status("clip","douyin")["state"],"submitted_unverified")
        a.inspect = lambda i,r: dict(original(i,r), public_verified=True, verified_covers=["cover3x4"])
        self.assertEqual(pc.reconcile(l,p,a)["state"],"cover_unverified")
        a.inspect = lambda i,r: dict(original(i,r), public_verified=True)
        self.assertEqual(pc.reconcile(l,p,a)["state"],"public_verified")

    def test_reservation_blocks_second_connection_and_foreign_database(self):
        p, l = self.plan(), self.ledger()
        l.reserve(p)
        l2 = self.ledger()
        self.assertEqual(l2.status("clip","douyin")["state"],"sending")
        with self.assertRaises(ValueError): l2.reserve(p)
        import publish_contract as pc
        with self.assertRaises(ValueError): pc.PublicationLedger(self.cat.path)

    def test_interrupted_send_keeps_reservation_and_never_reposts(self):
        import publish_contract as pc
        p,l,a = self.plan(), self.ledger(), FakeAdapter(KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            pc.submit(self.cat,l,p,p["request_id"],a,self.stage)
        self.assertEqual(self.ledger().status("clip","douyin")["state"],"sending")
        with self.assertRaises(ValueError): pc.submit(self.cat,l,p,p["request_id"],a,self.stage)
        self.assertEqual(a.sent,1)
        self.assertEqual(pc.reconcile(l,p,a)["state"],"creator_verified")

    def test_invalid_upload_acknowledgement_is_unknown(self):
        import publish_contract as pc
        p,l,a = self.plan(), self.ledger(), FakeAdapter()
        original = a.send
        a.send = lambda i,f: dict(original(i,f), account_id="other")
        result = pc.submit(self.cat,l,p,p["request_id"],a,self.stage)
        self.assertEqual(result["state"],"unknown")
        self.assertIsNone(result["remote_id"])
        with self.assertRaises(ValueError): pc.submit(self.cat,l,p,p["request_id"],a,self.stage)

    def test_same_size_timestamp_tampering_is_not_accepted(self):
        import os
        f = self.files["cover4x3"]
        s = f.stat()
        f.write_bytes(b"X" * s.st_size)
        os.utime(f,ns=(s.st_atime_ns,s.st_mtime_ns))
        with self.assertRaises(ValueError): self.plan()

    def test_platforms_are_independent_and_new_version_cannot_repeat(self):
        import publish_contract as pc
        p,l,a = self.plan(), self.ledger(), FakeAdapter()
        pc.submit(self.cat,l,p,p["request_id"],a,self.stage)
        b = FakeAdapter()
        b.platform = "bilibili"
        q = self.plan("bilibili")
        self.assertEqual(pc.submit(self.cat,l,q,q["request_id"],b,self.stage)["state"],"submitted_unverified")
        self.files["video"].write_bytes(b"another version")
        self.vid = self.cat.put_version("clip","mobile-v2",self.files)
        self.cat.c.commit()
        self.cat.review(self.vid,0,"approved","New version","",[])
        p2 = self.plan()
        self.assertNotEqual(p["request_id"],p2["request_id"])
        with self.assertRaises(ValueError): pc.submit(self.cat,l,p2,p2["request_id"],a,self.stage)
        self.assertEqual(a.sent,1)
