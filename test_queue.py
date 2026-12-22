"""Offline Windows fixtures. No task registration, network or user DB access."""

import json, subprocess, shutil, sys, unittest, uuid, tempfile, sqlite3
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
from importlib import import_module
from types import SimpleNamespace
from contextlib import contextmanager


@contextmanager
def fixture():
    base = Path(__file__).parent
    with tempfile.TemporaryDirectory() as d:
        home = Path(d)
        root = home / "media"
        out = root / "out"
        out.mkdir(parents=True)
        for f in ("core", "publish", "worker", "render_native", "merge_native", "configure", "f1_text"):
            shutil.copyfile(base / (f + ".py"), home / (f + ".py"))
        shutil.copyfile(base / "pipeline.template.json", home / "pipeline.template.json")
        cfg = json.loads((base / "settings.example.json").read_text(encoding="utf8"))
        sid = str(uuid.uuid4())
        cfg.update(
            database=str(home / "fixture.sqlite"),
            recordings=str(root),
            output=str(out),
            name="Fixture",
            room="https://example.invalid/live",
            streamer_id=str(uuid.uuid4()),
            ffmpeg_dir=str(Path(shutil.which("ffmpeg.exe") or "ffmpeg.exe").resolve().parent),
        )
        (home / "settings.json").write_text(json.dumps(cfg), encoding="utf8")
        (home / "ACTIVE").touch()
        with closing(sqlite3.connect(cfg["database"])) as db:
            db.executescript(
                """
            create table streamers(id text,name text,url text,deleted_at integer,state text);
            create table live_sessions(id text,streamer_id text,streamer_name text,start_time integer,end_time integer,titles text);
            create table session_segments(session_id text,segment_index integer,duration_secs real,size_bytes integer,file_path text,completed_at integer);
            """
            )
            db.execute(
                "insert into streamers values(?,?,?,NULL,'NOT_LIVE')",
                (cfg["streamer_id"], cfg["name"], cfg["room"]),
            )
            db.execute(
                "insert into live_sessions values(?,?,?,1000000,1016000,'[]')",
                (sid, cfg["streamer_id"], cfg["name"]),
            )
            db.commit()
        sys.path.insert(0, str(home))
        with patch.dict(sys.modules):
            try:
                for name in ("core", "publish", "worker"):
                    sys.modules.pop(name, None)
                yield SimpleNamespace(
                    c=import_module("core"),
                    p=import_module("publish"),
                    w=import_module("worker"),
                    home=home,
                    sid=sid,
                    cfg=cfg,
                )
            finally:
                sys.path.pop(0)


class Tests(unittest.TestCase):
    def setUp(self):
        ctx = fixture()
        self.f = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        self.c = self.f.c
        self.w = self.f.w
        self.p = self.f.p
        self.sid = self.f.sid
        self.c.accept(self.sid, "history")

    def test_duplicate(self):
        self.c.update(self.sid, "submitted", bv="BV0000000000")
        self.assertFalse(self.c.accept(self.sid, "execute"))
        self.assertEqual(len(self.w.snapshot()), 1)
        self.assertEqual(self.c.get(self.sid)["status"], "submitted")

    def test_no_resubmit(self):
        for state in ("sending", "receipt", "submitted", "review"):
            self.c.update(self.sid, state)
            with patch.object(sys, "argv", ["worker.py", "retry", self.sid]), self.assertRaises(
                self.c.Hold
            ):
                self.w.main()

    def test_review(self):
        self.c.update(self.sid, "sending", parts=1)
        with patch.object(self.p, "matches", return_value=[]), patch.object(
            self.w, "prepare"
        ) as send, patch.object(self.w, "room_to_run", return_value=True):
            self.w.run()
            self.w.run()
            send.assert_not_called()
        self.assertEqual(self.c.get(self.sid)["status"], "review")

    def test_reconcile(self):
        self.c.update(self.sid, "review", parts=1)
        s = self.c.meta(self.sid)
        a = dict(
            title=s["title"],
            copyright=2,
            tid=21,
            is_only_self=0,
            duration=0,
            source=self.f.cfg["room"],
            desc="录制编号 " + self.sid[:12],
            ctime=1000,
            state=-30,
        )
        with patch.object(self.p, "matches", return_value=["BV0000000000"]), patch.object(
            self.p, "remote", return_value=(a, [{}])
        ):
            self.w.check_pending()
        self.assertEqual(self.c.get(self.sid)["bv"], "BV0000000000")

    def test_lock(self):
        with self.c.lock(), self.assertRaises(self.c.Hold):
            with self.c.lock():
                pass

    def test_scope(self):
        with patch.object(
            self.c, "settings", return_value=dict(self.f.cfg, room="different")
        ), self.assertRaises(self.c.Hold):
            self.c.meta(self.sid)

    def test_pause(self):
        (self.f.home / "PAUSE").touch()
        with patch.object(self.w, "handle") as h:
            self.w.run()
            h.assert_not_called()

    def test_config(self):
        p = subprocess.run(
            [sys.executable, "-X", "utf8", str(self.f.home / "configure.py"), "validate"],
            capture_output=True,
            check=True,
        )
        step = json.loads(p.stdout)["steps"][0]
        self.assertEqual(step["step"]["config"]["args"][-2:], ["{session_id}", "{streamer_id}"])

    def test_duplicate_hash(self):
        self.c.update(self.sid, "sending", sha256="dummy")
        with self.c.ledger() as db, self.assertRaises(sqlite3.IntegrityError):
            db.execute(
                "insert into sessions(sid,start_ms,origin,sha256) values('other',2,'test','dummy')"
            )


if __name__ == "__main__":
    unittest.main()
