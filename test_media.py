"""Generated two-part FLV/XML fixture. No real recordings or uploads."""

from test_queue import fixture
from contextlib import closing
import os, sys, time, sqlite3, subprocess, unittest, json
from PIL import Image
from xml.etree import ElementTree as ET


class MediaTests(unittest.TestCase):
    def test_two_segments(self):
        with fixture() as f:
            c = f.c
            cfg=f.cfg.copy();cfg["audio_preprocess"]=True
            (f.home/"settings.json").write_text(json.dumps(cfg),encoding="utf8")
            assets=f.home/"emoji_assets"/"douyin"
            (assets/"static").mkdir(parents=True)
            (assets/"info.json").write_text(json.dumps({"stickers":[{"display_name":"[demo]","uri":"demo.png"}]}),encoding="utf8")
            Image.new("RGBA",(24,24),(243,12,143,255)).save(assets/"static"/"demo.png")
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
                    x.write_text('<i><d user="Demo" p="1.250,1,25">Hello[demo]\U0001f921</d><d p="30,1,25">outside</d></i>', encoding="utf8")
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
            audio_stamp=None
            for program in ("merge_native.py", "audio_native.py", "render_native.py"):
                subprocess.run(
                    [sys.executable, "-X", "utf8", str(f.home / program), f.sid, str(c.OUT)],
                    check=True,
                    cwd=f.home,
                )
                if program=="audio_native.py":
                    audio=next(c.OUT.glob("*_audio_preprocessed.m4a"))
                    audio_stamp=(audio.stat().st_mtime_ns,audio.with_suffix(".json").stat().st_mtime_ns)
            video = c.verify(s, c.OUT)
            self.assertTrue(video.is_file())
            audio=next(c.OUT.glob("*_audio_preprocessed.m4a"))
            self.assertEqual((audio.stat().st_mtime_ns,audio.with_suffix(".json").stat().st_mtime_ns),audio_stamp)
            receipt=json.loads(audio.with_suffix(".json").read_text(encoding="utf8"))
            self.assertEqual(receipt["identity"]["algorithm"],"f1-light-audio-v1")
            self.assertLessEqual(abs(receipt["source_audio_duration"]-receipt["output_audio_duration"]),0.05)
            self.assertEqual(json.loads(next(c.OUT.glob("*timeline.json")).read_text(encoding="utf8"))["audio_preprocess"],"f1-light-audio-v1")
            self.assertEqual(len(s["events"]), 2)
            timeline=json.loads(next(c.OUT.glob("*timeline.json")).read_text(encoding="utf8"))
            self.assertEqual(len(timeline["outside_events"]),2)
            self.assertEqual([x["skipped_outside"] for x in timeline["segments"]],[1,1])
            merged=next(c.OUT.glob("*merged_danmu.xml"))
            self.assertTrue(all(e.text=="Hello[demo]\U0001f921" for e in ET.parse(merged).getroot().findall("d")))
            self.assertTrue(f.p.cover(s, c.files(s, c.OUT)[0], c.OUT).is_file())
            self.assertEqual(len(f.p.parts(s, video, c.OUT, (10**9, 13, 50))), 2)
            receipt_path=audio.with_suffix(".json")
            receipt["identity"]["size"]+=1
            receipt_path.write_text(json.dumps(receipt),encoding="utf8")
            bad=subprocess.run([sys.executable,"-X","utf8",str(f.home/"audio_native.py"),f.sid,str(c.OUT)],capture_output=True,cwd=f.home)
            self.assertNotEqual(bad.returncode,0)
            self.assertIn("preprocessed audio identity mismatch",bad.stderr.decode() if isinstance(bad.stderr,bytes) else bad.stderr)



if __name__ == "__main__":
    unittest.main()
