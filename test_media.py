"""Generated two-part FLV/XML fixture. No real recordings or uploads."""

from test_queue import fixture
from contextlib import closing
import os, sys, time, sqlite3, subprocess, unittest


class MediaTests(unittest.TestCase):
    def test_two_segments(self):
        with fixture() as f:
            c = f.c
            with closing(sqlite3.connect(c.DB)) as db:
                for i in range(2):
                    p = c.ROOT / f"{i}.flv"
                    f.p.ff(
                        [
                            "-f",
                            "lavfi",
                            "-i",
                            "testsrc2=size=360x640:rate=25",
                            "-f",
                            "lavfi",
                            "-i",
                            f"sine=frequency={440+i*110}:sample_rate=48000",
                            "-t",
                            "8",
                            "-c:v",
                            "libx264",
                            "-threads",
                            "2",
                            "-preset",
                            "veryfast",
                            "-c:a",
                            "aac",
                            p,
                        ]
                    )
                    x = p.with_suffix(".xml")
                    x.write_text('<i><d user="Demo" p="1.250,1,25">Hello</d></i>', encoding="utf8")
                    d = float(
                        subprocess.check_output(
                            [
                                str(c.FF / "ffprobe.exe"),
                                "-v",
                                "error",
                                "-show_entries",
                                "format=duration",
                                "-of",
                                "default=nw=1:nk=1",
                                str(p),
                            ]
                        )
                    )
                    for path in (x, p):
                        os.utime(path, (time.time() - 100,) * 2)
                    db.execute(
                        "insert into session_segments values(?,?,?,?,?,1)",
                        (f.sid, i, d, p.stat().st_size, str(p)),
                    )
                db.commit()
            s = c.source(c.meta(f.sid))
            for program in ("merge_native.py", "render_native.py"):
                subprocess.run(
                    [sys.executable, "-X", "utf8", str(f.home / program), f.sid, str(c.OUT)],
                    check=True,
                    cwd=f.home,
                )
            video = c.verify(s, c.OUT)
            self.assertTrue(video.is_file())
            self.assertEqual(len(s["events"]), 2)
            self.assertTrue(f.p.cover(s, c.files(s, c.OUT)[0], c.OUT).is_file())
            self.assertEqual(len(f.p.parts(s, video, c.OUT, (10**9, 13, 50))), 2)


if __name__ == "__main__":
    unittest.main()
