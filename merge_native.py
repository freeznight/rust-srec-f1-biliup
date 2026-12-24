import pathlib, sqlite3, subprocess, json, datetime, time, csv, sys
from core import ROOT as root, DB as db
from video_geometry import canvas_for_parts,video_size

outdir = pathlib.Path(sys.argv[2])
c = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
sessions = c.execute(
    "select id,start_time,end_time from live_sessions where id=? and end_time is not null",
    (sys.argv[1],),
).fetchall()
assert len(sessions) == 1
stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
logfile = outdir / ("SYNC_batch_" + stamp + ".log")
report = outdir / ("SYNC_batch_" + stamp + ".csv")


def log(s):
    msg = datetime.datetime.now().strftime("%H:%M:%S") + " " + str(s)
    with logfile.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")
    print(msg, flush=True)


def probe(p):
    return json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration,size:stream=codec_type,codec_name,width,height",
                "-of",
                "json",
                str(p),
            ],
            timeout=30,
        )
    )


def result(name, count, original, duration, size, status):
    with report.open("a", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerow([name, count, original, duration, size, status])


with report.open("x", encoding="utf-8-sig", newline="") as f:
    csv.writer(f).writerow(
        ["session", "parts", "original_seconds", "output_seconds", "output_bytes", "status"]
    )
log("START; H264 CRF15, fast, VFR, AAC 192k; preserve source audio timestamps; originals untouched")
for sid, start, end in sessions:
    name = datetime.datetime.fromtimestamp(
        start / 1000, datetime.timezone(datetime.timedelta(hours=8))
    ).strftime("%Y%m%d_%H%M")
    final = outdir / (name + "_full_H264_CRF15_SYNC.mp4")
    temp = outdir / (name + "_full_H264_CRF15_SYNC.partial.mp4")
    rows = c.execute(
        "select duration_secs,size_bytes,file_path from session_segments where session_id=? order by segment_index",
        (sid,),
    ).fetchall()
    expected = sum(r[0] or 0 for r in rows)
    try:
        if not rows:
            raise ValueError("no input")
        if final.exists() or temp.exists():
            log(name + " skipped: existing output or partial; no overwrite")
            result(name, len(rows), expected, "", "", "existing")
            continue
        files = []
        sizes = []
        for dur, size, path in rows:
            p = pathlib.Path(path)
            if not p.is_file():
                p = root / p.name
            if not p.is_file() or p.stat().st_size != size:
                raise ValueError("source missing or size mismatch: " + ascii(p.name))
            streams = probe(p)["streams"]
            if not {"video", "audio"}.issubset({s.get("codec_type") for s in streams}):
                raise ValueError("missing stream: " + ascii(p.name))
            files.append(p)
            sizes.append(video_size({"streams":streams}))
        width,height=canvas_for_parts(sizes)
        log(f"Native canvas {width}x{height}; source sizes {sizes}")
        log(f"{name} START {len(files)} parts, {expected:.3f}s")
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostats",
            "-stats_period",
            "15",
            "-progress",
            "pipe:1",
            "-n",
            "-filter_complex_threads",
            "2",
        ]
        for p in files:
            cmd += ["-threads", "2", "-i", str(p)]
        filters = []
        for i in range(len(files)):
            filters.extend(
                [
                    f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,setpts=PTS-STARTPTS[v{i}]",
                    f"[{i}:a]aresample=48000:async=1000:first_pts=0,aformat=channel_layouts=stereo[a{i}]",
                ]
            )
        filters.append(
            "".join(f"[v{i}][a{i}]" for i in range(len(files)))
            + f"concat=n={len(files)}:v=1:a=1[v][a]"
        )
        cmd += [
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "15",
            "-threads",
            "8",
            "-fps_mode",
            "vfr",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-max_muxing_queue_size",
            "4096",
            "-movflags",
            "+faststart",
            str(temp),
        ]
        with subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS,
        ) as proc:
            last = 0
            for line in proc.stdout:
                line = line.strip()
                if line.startswith("out_time_us="):
                    try:
                        sec = int(line.split("=", 1)[1]) / 1000000
                        if time.monotonic() - last >= 30:
                            log(f"{name} progress {min(100,100*sec/expected):.1f}% ({sec:.1f}s)")
                            last = time.monotonic()
                    except ValueError:
                        pass
                elif "=" not in line and line:
                    log(name + " ffmpeg: " + line)
            rc = proc.wait()
        if rc:
            raise RuntimeError(f"ffmpeg exit {rc}")
        info = probe(temp)
        duration = float(info["format"]["duration"])
        size = temp.stat().st_size
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        if (
            v["codec_name"] != "h264"
            or (v["width"], v["height"]) != (width, height)
            or not any(s["codec_type"] == "audio" for s in info["streams"])
        ):
            raise ValueError("output stream mismatch")
        if abs(duration - expected) > max(2, expected * 0.001):
            raise ValueError(f"duration mismatch {duration:.3f} vs {expected:.3f}")
        temp.rename(final)
        result(name, len(rows), expected, duration, size, "metadata_verified")
        log(f"{name} DONE {duration:.3f}s {size} bytes")
    except Exception as e:
        log(name + " ERROR " + ascii(str(e)))
        result(name, len(rows), expected, "", "", "error: " + str(e))
        raise
log("BATCH EXIT; inspect CSV and visually verify outputs")
