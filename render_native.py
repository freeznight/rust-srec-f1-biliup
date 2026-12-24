import pathlib, sqlite3, os, xml.etree.ElementTree as E, subprocess, math, bisect, json, datetime, sys, copy
from PIL import Image, ImageDraw, ImageFont
from core import ROOT as root, DB, settings
from danmu_bounds import classify
from video_geometry import video_size,overlay_geometry

c = sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)
out = pathlib.Path(sys.argv[2])
prefix = sys.argv[1]
sessions = c.execute(
    "select id,start_time from live_sessions where id=? and end_time is not null", (prefix,)
).fetchall()
assert len(sessions) == 1
sid, st = sessions[0]
name = datetime.datetime.fromtimestamp(
    st / 1000, datetime.timezone(datetime.timedelta(hours=8))
).strftime("%Y%m%d_%H%M")
src = out / (name + "_full_H264_CRF15_SYNC.mp4")
if not src.is_file():
    raise FileNotFoundError(src)


def probe(p):
    return json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration,size:stream=codec_type,codec_name,width,height,duration,start_time",
                "-of",
                "json",
                str(p),
            ],
            timeout=30,
        )
    )


info = probe(src)
length = float(info["format"]["duration"])
video_dimensions=video_size(info)
scaled_w,scaled_h,scaled_top=overlay_geometry(video_dimensions)
dest = out / (name + "_full_H264_CRF15_chat_F1.mp4")
partial = out / (name + "_full_H264_CRF15_chat_F1.partial.mp4")
xmlout = out / (name + "_merged_danmu.xml")
manifest = out / (name + "_chat_F1_timeline.json")
log = out / (name + "_chat_F1_render.log")
for f in [dest, partial, xmlout, manifest, log]:
    if f.exists():
        raise FileExistsError(f)
audio = out / (name + "_audio_preprocessed.m4a")
audio_receipt = None
if settings().get("audio_preprocess", False) is True:
    from audio_preprocess import process_file
    audio_receipt = process_file(src, audio)
rows = []
offset = 0.0
segments = []
outside = []
merged = E.Element("i")
for i, d, f in c.execute(
    "select segment_index,duration_secs,file_path from session_segments where session_id=? order by segment_index",
    (sid,),
):
    p = pathlib.Path(f)
    p = p if p.is_file() else root / p.name
    x = p.with_suffix(".xml")
    es = E.parse(x).getroot().findall("d")
    for e in es:
        fields = e.get("p", "").split(",")
        t, valid = classify(e.get("p", ""), d)
        if not valid:
            outside.append({"segment": i, "timestamp": t, "duration": d})
            continue
        absolute = offset + t
        u = e.get("user", "").strip()
        u = "" if u.lower() in ("null", "none", "unknown", "") or u.isdigit() else u
        rows.append((absolute, u, " ".join((e.text or "").split()), i))
        el = copy.deepcopy(e)
        fields[0] = f"{absolute:.3f}"
        el.set("p", ",".join(fields))
        merged.append(el)
    skipped = sum(1 for event in outside if event["segment"] == i)
    segments.append(dict(index=i, seconds=d, offset=round(offset, 3), count=len(es)-skipped, raw_count=len(es), skipped_outside=skipped))
    offset += d
if abs(length - offset) > 0.5:
    raise ValueError("source timeline differs by more than 0.5 seconds")
rows.sort(key=lambda v: v[0])
merged[:] = sorted(merged, key=lambda e: float(e.get("p").split(",")[0]))
with xmlout.open("xb") as fp:
    E.ElementTree(merged).write(fp, encoding="utf-8", xml_declaration=True)
with manifest.open("x", encoding="utf-8") as fp:
    json.dump(
        dict(
            session=sid,
            source=src.name,
            video_duration=length,
            video_dimensions=list(video_dimensions),
            source_sum=offset,
            danmu_count=len(rows),
            segments=segments,
            outside_events=outside,
            audio_preprocess=audio_receipt["identity"]["algorithm"] if audio_receipt else "passthrough",
            audio_preprocess_receipt=audio.with_suffix(".json").name if audio_receipt else None,
            style=dict(
                name="F1",
                background_rgba=[36, 42, 48, 84],
                fade_ms=320,
                hold_seconds=25,
                max_visible=4,
            ),
            timeline_method="cumulative source segment durations; joins not visually verified",
        ),
        fp,
        indent=2,
    )
print("DANMU OUTSIDE", len(outside), outside[:20], flush=True)
print(
    "TIMELINE",
    name,
    len(rows),
    "messages",
    segments,
    "duration",
    length,
    "delta",
    length - offset,
    flush=True,
)
# F1 design: single-line when possible, 33% background opacity, compact 48px cards / 4px gaps.
fps = 30
S = 2
W, H = 640, 380
top = 780
bottom = 1152 - top
from f1_text import F1CardRenderer
from f1_timeline import visible_indices
from functools import lru_cache

card_renderer = F1CardRenderer()
times = [r[0] for r in rows]

@lru_cache(maxsize=16)
def card(idx):
    _, u, m, _ = rows[idx]
    return card_renderer.card(u,m)


@lru_cache(maxsize=4)
def layout(t):
    ids = visible_indices(times, t)
    y = bottom
    ret = {}
    for i in reversed(ids):
        yy = y - card(i).height
        if yy < 4:
            break
        ret[i] = yy
        y = yy - 6
    return ret


bounds = sorted(
    set(
        [0.0, length]
        + [t for t in times if 0 < t < length]
        + [t + 25 for t in times if 0 < t + 25 < length]
    )
)
cache = {}


def overlay(t):
    j = max(0, bisect.bisect_right(bounds, t) - 1)
    now = layout(bounds[j])
    prev = layout(bounds[j - 1]) if j else layout(-0.001)
    z = min(1, max(0, (t - bounds[j]) / 0.32))
    q = 1 - (1 - z) ** 3
    if z >= 1 and j in cache:
        return cache[j]
    result = Image.new("RGBA", (W, H))
    for i in sorted(set(now) | set(prev)):
        im = card(i)
        a = prev.get(i)
        b = now.get(i)
        if a is None:
            x = 35 - round(18 * (1 - q))
            y = b + round(14 * (1 - q))
            alpha = q
        elif b is None:
            x = 35
            y = a - round(13 * q)
            alpha = 1 - q
        else:
            x = 35
            y = round(a + (b - a) * q)
            alpha = 1
        if alpha <= 0:
            continue
        if alpha < 0.999:
            im = im.copy()
            im.putalpha(im.getchannel("A").point(lambda a: round(a * alpha)))
        result.alpha_composite(im, (x, y))
    raw = result.tobytes()
    if z >= 1:
        cache.clear()
        cache[j] = raw
    return raw


with log.open("x", encoding="utf-8") as err:
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-n",
        "-i",
        str(src),
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgba",
        "-video_size",
        f"{W}x{H}",
        "-framerate",
        str(fps),
        "-i",
        "pipe:0",
        *(["-i", str(audio)] if audio_receipt else []),
        "-filter_complex",
        (f"[1:v]scale={scaled_w}:{scaled_h}:flags=lanczos[scaled];[0:v][scaled]overlay=0:{scaled_top}:format=auto:eof_action=pass,format=yuv420p[v]"
         if (scaled_w,scaled_h)!=(W,H) else f"[0:v][1:v]overlay=0:{scaled_top}:format=auto:eof_action=pass,format=yuv420p[v]"),
        "-map",
        "[v]",
        "-map",
        "2:a:0" if audio_receipt else "0:a:0",
        "-t",
        str(length),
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
        "copy",
        "-movflags",
        "+faststart",
        str(partial),
    ]
    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stderr=err, creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS, encoding=None, text=False
    )
    try:
        for k in range(math.ceil(length * fps)):
            proc.stdin.write(overlay(k / fps))
            if k % (fps * 60) == 0:
                line = f"overlay feed {k/fps:.0f}/{length:.2f}s ({100*k/fps/length:.1f}%)"
                print(line, flush=True)
                err.write(line + "\n")
                err.flush()
    except BaseException:
        proc.stdin.close()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        raise
    else:
        proc.stdin.close()
    rc = proc.wait()
if rc:
    raise RuntimeError("ffmpeg exit " + str(rc))
finalinfo = probe(partial)
vd = float(finalinfo["format"]["duration"])
assert abs(vd - length) < 0.3, (vd, length)
v = next(s for s in finalinfo["streams"] if s["codec_type"] == "video")
assert (v["codec_name"], v["width"], v["height"]) == ("h264", *video_dimensions)
a = next(s for s in finalinfo["streams"] if s["codec_type"] == "audio")
assert a["codec_name"] == "aac"
if audio_receipt:
    assert abs(float(a["duration"]) - min(length, audio_receipt["output_audio_duration"])) <= 0.06, "preprocessed audio duration mismatch"
partial.rename(dest)
print("DONE", dest.name, vd, dest.stat().st_size, flush=True)
