"""Generated two-part FLV/XML fixture. No real recordings or uploads."""

from test_queue import fixture
from contextlib import closing
import json, os, sys, time, sqlite3, subprocess, unittest
import xml.etree.ElementTree as ET


class MediaTests(unittest.TestCase):
    def test_unsafe_danmu_times_still_fail_closed(self):
        for timestamp in ("10.501", "-0.001", "bad", "", "nan", "inf", "-inf"):
            with self.subTest(timestamp=timestamp), fixture() as f:
                p = f.c.ROOT / "0.flv"
                p.write_bytes(b"fixture")
                x = p.with_suffix(".xml")
                x.write_text(f'<i><d p="{timestamp},1,25">fixture</d></i>', encoding="utf8")
                for path in (p, x):
                    os.utime(path, (time.time() - 100,) * 2)
                with closing(sqlite3.connect(f.c.DB)) as db:
                    db.execute(
                        "insert into session_segments values(?,?,?,?,?,1)",
                        (f.sid, 0, 10.0, p.stat().st_size, str(p)),
                    )
                    db.commit()
                with self.assertRaises((f.c.Hold, ValueError)):
                    f.c.source(f.c.meta(f.sid))

    def test_two_segments_with_slightly_late_tail_danmu(self):
        with fixture() as f:
            c = f.c
            originals = {}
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
                    late = d + (0.404 if i == 0 else 0.500)
                    raw = (
                        '<i><d user="Demo" p="1.250,1,25">Hello</d>'
                        f'<d p="{d:.3f},1,25">At edge</d>'
                        f'<d p="{late:.3f},1,25">Dropped tail</d></i>'
                    ).encode("utf8")
                    x.write_bytes(raw)
                    originals[x] = raw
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
            _, _, merged, manifest = c.files(s, c.OUT)
            first_duration, second_duration = [row[1] for row in s["rows"]]
            expected = [
                "1.250",
                f"{first_duration:.3f}",
                f"{first_duration + 1.250:.3f}",
                f"{first_duration + second_duration:.3f}",
            ]
            self.assertEqual([event[0].split(",")[0] for event in s["events"]], expected)
            merged_events = ET.parse(merged).getroot().findall("d")
            self.assertEqual([event.get("p").split(",")[0] for event in merged_events], expected)
            self.assertEqual([event.text for event in merged_events], ["Hello", "At edge"] * 2)
            summary = json.loads(manifest.read_text(encoding="utf8"))
            self.assertEqual(summary["danmu_count"], 4)
            self.assertEqual([seg["count"] for seg in summary["segments"]], [2, 2])
            self.assertEqual([seg["discarded_tail_count"] for seg in summary["segments"]], [1, 1])
            self.assertEqual(
                [seg["max_tail_overrun_secs"] for seg in summary["segments"]], [0.404, 0.500]
            )
            for path, raw in originals.items():
                self.assertEqual(path.read_bytes(), raw)
            self.assertTrue(f.p.cover(s, c.files(s, c.OUT)[0], c.OUT).is_file())
            self.assertEqual(len(f.p.parts(s, video, c.OUT, (10**9, 13, 50))), 2)


if __name__ == "__main__":
    unittest.main()
