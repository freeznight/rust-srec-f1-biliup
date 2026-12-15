import pathlib, sqlite3, os, xml.etree.ElementTree as E, subprocess, math, bisect, json, datetime, sys, copy
from PIL import Image, ImageDraw, ImageFont
from core import ROOT as root, DB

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
dest = out / (name + "_full_H264_CRF15_chat_F1.mp4")
partial = out / (name + "_full_H264_CRF15_chat_F1.partial.mp4")
xmlout = out / (name + "_merged_danmu.xml")
manifest = out / (name + "_chat_F1_timeline.json")
log = out / (name + "_chat_F1_render.log")
for f in [dest, partial, xmlout, manifest, log]:
    if f.exists():
        raise FileExistsError(f)
rows = []
offset = 0.0
segments = []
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
        t = float(fields[0])
        if not 0 <= t <= d:
            raise ValueError("danmu timestamp out of segment: " + str((i, t, d)))
        absolute = offset + t
        u = e.get("user", "").strip()
        u = "" if u.lower() in ("null", "none", "unknown", "") or u.isdigit() else u
        rows.append((absolute, u, " ".join((e.text or "").split()), i))
        el = copy.deepcopy(e)
        fields[0] = f"{absolute:.3f}"
        el.set("p", ",".join(fields))
        merged.append(el)
    segments.append(dict(index=i, seconds=d, offset=round(offset, 3), count=len(es)))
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
            source_sum=offset,
            danmu_count=len(rows),
            segments=segments,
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
fonts = pathlib.Path(os.environ["WINDIR"]) / "Fonts"
f = ImageFont.truetype(str(fonts / "msyh.ttc"), 26 * S)
nf = ImageFont.truetype(str(fonts / "msyhbd.ttc"), 24 * S)


def tw(s, ft):
    return ft.getlength(s) / S


def wrap(s, limit, first):
    ls = [""]
    for ch in s:
        if ls[-1] and tw(ls[-1] + ch, f) > (first if len(ls) == 1 else limit):
            ls.append(ch)
        else:
            ls[-1] += ch
    return ls


cards = []
for t, u, m, i in rows:
    prefix = u + "\uff1a " if u else ""
    # unusually long nicknames are abbreviated visually; original XML is untouched
    while tw(prefix, nf) > 220 and len(u) > 1:
        u = u[:-2] if len(u) > 2 else u[:1]
        prefix = u + "\u2026\uff1a "
    pw = tw(prefix, nf)
    ls = wrap(m, 548, 548 - pw)
    if len(ls) > 8:
        ls = ls[:8]
        ls[-1] = ls[-1][:-1] + "\u2026"
    w = math.ceil(max(pw + tw(ls[0], f), *(tw(l, f) for l in ls[1:]), 0)) + 20
    h = 46 + (len(ls) - 1) * 32
    im = Image.new("RGBA", (w * S, h * S))
    dr = ImageDraw.Draw(im)
    dr.rounded_rectangle((0, 0, w * S - 1, h * S - 1), radius=12 * S, fill=(36, 42, 48, 84))
    dr.text(
        (10 * S, 23 * S),
        prefix,
        font=nf,
        fill=(155, 230, 222, 255),
        anchor="lm",
        stroke_width=1,
        stroke_fill=(35, 42, 48, 140),
    )
    dr.text(
        (round((10 + pw) * S), 23 * S),
        ls[0],
        font=f,
        fill=(255, 255, 255, 255),
        anchor="lm",
        stroke_width=1,
        stroke_fill=(35, 42, 48, 140),
    )
    for j, l in enumerate(ls[1:]):
        dr.text(
            (10 * S, (55 + j * 32) * S),
            l,
            font=f,
            fill=(255, 255, 255, 255),
            anchor="lm",
            stroke_width=1,
            stroke_fill=(35, 42, 48, 140),
        )
    cards.append((t, im.resize((w, h), Image.Resampling.LANCZOS)))


def layout(t):
    ids = [i for i, (s, im) in enumerate(cards) if s <= t + 1e-7 and t < s + 25][-4:]
    y = bottom
    ret = {}
    for i in reversed(ids):
        yy = y - cards[i][1].height
        if yy < 4:
            break
        ret[i] = yy
        y = yy - 6
    return ret


bounds = sorted(
    set(
        [0.0, length]
        + [t for t, im in cards if 0 < t < length]
        + [t + 25 for t, im in cards if 0 < t + 25 < length]
    )
)
states = [layout(t) for t in bounds]
cache = {}


def overlay(t):
    j = max(0, bisect.bisect_right(bounds, t) - 1)
    now = states[j]
    prev = states[j - 1] if j else layout(-0.001)
    z = min(1, max(0, (t - bounds[j]) / 0.32))
    q = 1 - (1 - z) ** 3
    if z >= 1 and j in cache:
        return cache[j]
    result = Image.new("RGBA", (W, H))
    for i in sorted(set(now) | set(prev)):
        im = cards[i][1]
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
        "-filter_complex",
        f"[0:v][1:v]overlay=0:{top}:format=auto:eof_action=pass,format=yuv420p[v]",
        "-map",
        "[v]",
        "-map",
        "0:a:0",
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
        cmd, stdin=subprocess.PIPE, stderr=err, creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS
    )
    try:
        for k in range(math.ceil(length * fps)):
            proc.stdin.write(overlay(k / fps))
            if k % (fps * 60) == 0:
                line = f"overlay feed {k/fps:.0f}/{length:.2f}s ({100*k/fps/length:.1f}%)"
                print(line, flush=True)
                err.write(line + "\n")
                err.flush()
    finally:
        proc.stdin.close()
    rc = proc.wait()
if rc:
    raise RuntimeError("ffmpeg exit " + str(rc))
finalinfo = probe(partial)
vd = float(finalinfo["format"]["duration"])
assert abs(vd - length) < 0.3, (vd, length)
v = next(s for s in finalinfo["streams"] if s["codec_type"] == "video")
assert (v["codec_name"], v["width"], v["height"]) == ("h264", 720, 1280)
a = next(s for s in finalinfo["streams"] if s["codec_type"] == "audio")
assert a["codec_name"] == "aac"
partial.rename(dest)
print("DONE", dest.name, vd, dest.stat().st_size, flush=True)
