"""Offline Windows fixtures. No task registration, network or user DB access."""

import json, subprocess, shutil, sys, unittest, uuid, tempfile, sqlite3, os, time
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
        for f in ("core", "publish", "worker", "render_native", "merge_native", "configure", "f1_text", "f1_timeline", "danmu_bounds", "audio_preprocess", "audio_native", "encoding_f1", "video_geometry"):
            if not (base / (f + ".py")).exists():
                continue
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

    def test_outside_events_are_omitted_and_diagnosed(self):
        p = self.c.ROOT / "boundary.flv"
        p.write_bytes(b"fixture")
        xml = p.with_suffix(".xml")
        xml.write_text('<i><d p="-1,1">before</d><d p="0,1">start</d><d p="10,1">end</d><d p="16.8,1">after</d></i>',encoding="utf8")
        for file in (p, xml):
            os.utime(file, (time.time()-100,)*2)
        with closing(sqlite3.connect(self.c.DB)) as db:
            db.execute("insert into session_segments values(?,?,?,?,?,1)",(self.sid,0,10,p.stat().st_size,str(p)))
            db.commit()
        actual=self.c.source(self.c.meta(self.sid))
        self.assertEqual([t[2] for t in actual['events']],['start','end'])
        self.assertEqual([t['timestamp'] for t in actual['outside_events']],[-1,16.8])
        self.assertTrue(xml.read_text(encoding="utf8").endswith('after</d></i>'))

    def test_nonfinite_timestamp_rejected(self):
        p=self.c.ROOT/'bad.flv';p.write_bytes(b'fixture');x=p.with_suffix('.xml')
        x.write_text('<i><d p="NaN,1">bad</d></i>',encoding='utf8')
        for file in (p,x):os.utime(file,(time.time()-100,)*2)
        with closing(sqlite3.connect(self.c.DB)) as db:
            db.execute("insert into session_segments values(?,?,?,?,?,1)",(self.sid,0,10,p.stat().st_size,str(p)));db.commit()
        with self.assertRaises((ValueError,self.c.Hold)):
            self.c.source(self.c.meta(self.sid))

    def test_metadata_date_independent_of_windows_codepage(self):
        from datetime import datetime
        class AsciiFormatOnly(datetime):
            def __format__(self, spec):
                spec.encode('ascii')
                return super().__format__(spec)
        date=AsciiFormatOnly(2026,12,24,9,30)
        with patch.object(self.p,'when',return_value=date):
            args=self.p.arguments(self.c.meta(self.sid),[],"cover.jpg")
        self.assertIn("2026\u5e7412\u670824\u65e5 09:30",args[args.index('--desc')+1])

    def test_multiple_rooms_exact_identity_and_source(self):
        extra=dict(streamer_id=str(uuid.uuid4()), name="Fixture2", room="https://example.invalid/second", since_ms=1000000)
        other=str(uuid.uuid4())
        with closing(sqlite3.connect(self.c.DB)) as db:
            db.execute("insert into streamers values(?,?,?,NULL,'NOT_LIVE')",(extra['streamer_id'],extra['name'],extra['room']))
            db.execute("insert into live_sessions values(?,?,?,1000001,1016000,'[]')",(other,extra['streamer_id'],extra['name']));db.commit()
        cfg=dict(self.f.cfg,additional_rooms=[extra]);(self.f.home/'settings.json').write_text(json.dumps(cfg),encoding='utf8')
        s=self.c.meta(other)
        self.assertEqual(s['room'],extra['room'])
        self.assertIn(extra['room'],self.p.arguments(s,[],"cover.jpg"))
        self.assertTrue(self.c.accept(other,'execute'))
        cfg['additional_rooms'][0]['since_ms']=1000002
        (self.f.home/'settings.json').write_text(json.dumps(cfg),encoding='utf8')
        with self.assertRaises(self.c.Hold):self.c.meta(other)
        cfg['additional_rooms']=[dict(extra,room='https://example.invalid/wrong')]
        (self.f.home/'settings.json').write_text(json.dumps(cfg),encoding='utf8')
        with self.assertRaises(self.c.Hold):self.c.meta(other)

    def test_settling_retries_only_temporary_settling(self):
        with patch.object(self.w,'meta',return_value={}),patch.object(self.w,'source',side_effect=[self.c.Hold('source settling'),{'ok':True}]),patch.object(self.w.time,'sleep') as sleep:
            self.assertEqual(self.w.settled_source(self.sid),{'ok':True})
            sleep.assert_called_once_with(5)
        with patch.object(self.w,'meta',return_value={}),patch.object(self.w,'source',side_effect=self.c.Hold('source missing/duplicate/size')),patch.object(self.w.time,'sleep') as sleep:
            with self.assertRaises(self.c.Hold):self.w.settled_source(self.sid)
            sleep.assert_not_called()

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
