"""Shared session checks. The Rust-Srec database is always opened read-only."""

import os, sys, sqlite3, json, datetime as dt, time, subprocess as sp, uuid, hashlib
from pathlib import Path
from video_geometry import checked_size,video_size,canvas_for_parts
from contextlib import contextmanager, closing
import msvcrt
import xml.etree.ElementTree as ET
from danmu_bounds import classify

HOME = Path(__file__).resolve().parent


def settings():
    return json.loads((HOME / "settings.json").read_text(encoding="utf-8-sig"))


def config_path(name):
    return Path(os.path.expandvars(settings()[name])).expanduser().resolve()


LOCAL = Path(os.environ["LOCALAPPDATA"])
DB = config_path("database")
ROOT = config_path("recordings")
OUT = config_path("output")
LEDGER = HOME / "sessions.sqlite3"
TZ = dt.timezone(dt.timedelta(hours=8))
TASK = "RustSrec-F1-Queue"
FF = config_path("ffmpeg_dir")
os.environ["PATH"] = str(FF) + os.pathsep + os.environ["PATH"]
FLAGS = sp.CREATE_NO_WINDOW | sp.BELOW_NORMAL_PRIORITY_CLASS
SYNC = "_full_H264_CRF15_SYNC.mp4"
F1 = "_full_H264_CRF15_chat_F1.mp4"
XML = "_merged_danmu.xml"
TL = "_chat_F1_timeline.json"


def now():
    return dt.datetime.now(TZ).isoformat(timespec="seconds")


def when(ms):
    return dt.datetime.fromtimestamp(ms / 1000, TZ)


class Hold(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Hold(reason)


def safe(e):
    return str(e) if isinstance(e, Hold) else type(e).__name__


def note(sid, msg):
    with (HOME / "queue.log").open("a", encoding="utf8") as fp:
        fp.write(f"{now()} {sid} {msg}\n")


def ro():
    c = sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("pragma query_only=on")
    return c


@contextmanager
def ledger():
    with closing(sqlite3.connect(LEDGER, timeout=20)) as c:
        c.row_factory = sqlite3.Row
        c.execute("pragma synchronous=FULL")
        c.execute(
            """CREATE TABLE IF NOT EXISTS sessions(
          sid TEXT PRIMARY KEY, start_ms INTEGER NOT NULL, origin TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER DEFAULT 0,
          folder TEXT, path TEXT, title TEXT, sha256 TEXT, parts INTEGER, submitted TEXT,
          bv TEXT UNIQUE, detail TEXT, updated TEXT, confirmed TEXT, remote_state INTEGER)"""
        )
        c.execute(
            "create unique index if not exists once_hash on sessions(sha256) where sha256 is not null"
        )
        c.execute(
            "create unique index if not exists once_title on sessions(title) where title is not null"
        )
        with c:
            yield c


def get(sid):
    with ledger() as c:
        return c.execute("select * from sessions where sid=?", (sid,)).fetchone()


def update(sid, status, detail="", **kw):
    kw.update(status=status, updated=now(), detail=detail)
    with ledger() as c:
        require(
            c.execute(
                "update sessions set " + ",".join(k + "=?" for k in kw) + " where sid=?",
                (*kw.values(), sid),
            ).rowcount
            == 1,
            "unknown session",
        )
    note(sid, status + " " + detail + (" " + kw["bv"] if kw.get("bv") else ""))


@contextmanager
def lock():
    with (HOME / "queue.lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise Hold("worker already active")
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def authorized_rooms():
    cfg = settings()
    extra = cfg.get("additional_rooms", [])
    require(isinstance(extra, list), "additional_rooms must be a list")
    rooms = {}
    for room in [cfg, *extra]:
        require(isinstance(room, dict) and all(isinstance(room.get(k), str) and room[k] for k in ("streamer_id", "room", "name")), "invalid room configuration")
        require(type(room.get("since_ms", 0)) is int and room.get("since_ms", 0) >= 0, "invalid since_ms")
        require(room["streamer_id"] not in rooms, "duplicate room")
        require(str(uuid.UUID(room["streamer_id"])) == room["streamer_id"], "invalid streamer id")
        rooms[room["streamer_id"]] = room
    return rooms


def meta(sid):
    require(str(uuid.UUID(sid)) == sid, "invalid id")
    rooms = authorized_rooms()
    with closing(ro()) as c:
        s = c.execute(
            """select l.id,l.start_time,l.end_time,l.streamer_id,l.streamer_name,l.titles,t.name,t.url,t.deleted_at from live_sessions l join streamers t on t.id=l.streamer_id where l.id=?""",
            (sid,),
        ).fetchone()
        require(s and s["end_time"] and s["end_time"] >= s["start_time"], "session not closed")
        conf = rooms.get(s["streamer_id"])
        require(
            conf is not None
            and s["start_time"] >= conf.get("since_ms", 0)
            and s["streamer_id"] == conf["streamer_id"]
            and s["url"] == conf["room"]
            and s["deleted_at"] is None
            and s["name"] == s["streamer_name"] == conf["name"],
            "room outside authorization",
        )
        s = dict(s)
        s["room"] = conf["room"]
        s["stamp"] = when(s["start_time"]).strftime("%Y%m%d_%H%M")
        s["title"] = s["name"] + " " + when(s["start_time"]).strftime("%Y-%m-%d %H:%M") + " 场"
        s["original"] = " / ".join(
            dict.fromkeys(
                " ".join(t["title"].split()) for t in json.loads(s["titles"]) if t.get("title")
            )
        )[:180]
        rows = c.execute(
            "select segment_index,duration_secs,size_bytes,file_path,completed_at from session_segments where session_id=? order by segment_index",
            (sid,),
        ).fetchall()
        s["rows"] = rows
        s["duration"] = sum(r[1] or 0 for r in rows)
        return s


def accept(sid, origin):
    s = meta(sid)
    with ledger() as c:
        added = c.execute(
            "insert or ignore into sessions(sid,start_ms,origin,updated) values(?,?,?,?)",
            (sid, s["start_time"], origin, now()),
        ).rowcount
    note(sid, f"{origin} {'accepted' if added else 'duplicate ignored'} segments={len(s['rows'])}")
    return bool(added)


def source(s):
    require(OUT.is_dir() and s["rows"] and s["duration"] > 0, "source not ready")
    files = []
    offset = 0.0
    events = []
    outside = []
    for expected, (i, d, n, f, done) in enumerate(s["rows"]):
        require(done and i == expected and d and d > 0 and n > 0, "incomplete segment")
        p = Path(f)
        if not p.is_file():
            p = ROOT / p.name
        require(
            p.parent.resolve() in (ROOT.resolve(), (DB.parent / "output").resolve())
            and p.suffix.lower() == ".flv",
            "source location/format",
        )
        x = p.with_suffix(".xml")
        require(
            p.is_file() and p.stat().st_size == n and x.is_file() and p not in files,
            "source missing/duplicate/size",
        )
        require(max(p.stat().st_mtime, x.stat().st_mtime) < time.time() - 30, "source settling")
        files.append(p)
        for e in ET.parse(x).getroot().findall("d"):
            fields = e.get("p", "").split(",")
            t, valid = classify(e.get("p", ""), d)
            if not valid:
                outside.append({"segment": i, "timestamp": t, "duration": d})
                continue
            fields[0] = f"{offset+t:.3f}"
            events.append((",".join(fields), e.get("user"), e.text))
        offset += d
    s["files"] = files
    s["outside_events"] = outside
    if outside:
        note(s["id"], f"danmu outside segment: omitted {len(outside)}; first 20={outside[:20]}")
    s["events"] = sorted(events, key=lambda x: float(x[0].split(",")[0]))
    return s


def probe(path, expected, tol=0.5, *, expected_size=None, return_size=False):
    require(path.is_file() and path.stat().st_size > 0, "media missing")
    v = json.loads(
        sp.check_output(
            [
                str(FF / "ffprobe.exe"),
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height,duration,start_time",
                "-of",
                "json",
                str(path),
            ],
            stderr=sp.DEVNULL,
            creationflags=FLAGS,
            timeout=90,
        )
    )
    by = {t["codec_type"]: t for t in v["streams"]}
    a = by["audio"]
    b = by["video"]
    dur = float(v["format"]["duration"])
    require(
        b["codec_name"] == "h264" and a["codec_name"] == "aac"
        and all(n%2==0 for n in checked_size((b["width"],b["height"])))
        and (expected_size is None or (b["width"],b["height"])==tuple(expected_size)),
        "codec/dimensions",
    )
    require(
        abs(float(a["start_time"]) - float(b["start_time"])) < 0.3
        and abs(float(a["duration"]) - float(b["duration"])) < 0.5
        and abs(dur - expected) <= tol,
        "stream timing mismatch",
    )
    return (dur,(b["width"],b["height"])) if return_size else dur


def source_canvas(paths):
    sizes=[]
    for p in paths:
        data=json.loads(sp.check_output([str(FF / "ffprobe.exe"),"-v","error","-select_streams","v:0","-show_entries","stream=codec_type,width,height","-of","json",str(p)],stderr=sp.DEVNULL,creationflags=FLAGS,timeout=90))
        sizes.append(video_size(data))
    return canvas_for_parts(sizes)


def files(s, folder):
    return tuple(folder / (s["stamp"] + end) for end in (SYNC, F1, XML, TL))


def verify(s, folder):
    sync, f1, xml, tl = files(s, folder)
    j = json.loads(tl.read_text(encoding="utf8"))
    # Old receipt schema is valid only for the original 720p layout.
    size=checked_size(j.get("video_dimensions",[720,1280]))
    d = probe(sync, s["duration"],expected_size=size)
    require(abs(probe(f1, s["duration"],expected_size=size) - d) < 0.3, "render length mismatch")
    require(
        j["session"] == s["id"]
        and j["source"] == sync.name
        and j["style"]["name"] == "F1"
        and len(j["segments"]) == len(s["rows"]),
        "wrong source or timeline",
    )
    actual = [(e.get("p"), e.get("user"), e.text) for e in ET.parse(xml).getroot().findall("d")]
    require(actual == s["events"] and len(actual) == j["danmu_count"], "merged XML mismatch")
    require(j.get("outside_events", []) == s.get("outside_events", []), "outside event receipt mismatch")
    return f1


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def enqueue_task():
    p = sp.run(
        [str(Path(os.environ["SystemRoot"]) / "System32/schtasks.exe"), "/Run", "/TN", TASK],
        capture_output=True,
        timeout=20,
        creationflags=FLAGS,
    )
    require(p.returncode == 0, "task start failed")


if __name__ == "__main__":
    sid = sys.argv[2]
    try:
        require(sys.argv[1] == "event", "bad invocation")
        if sys.argv[3] not in authorized_rooms():
            note(sid, "ignored other streamer")
            sys.exit(0)
        require(meta(sid)["streamer_id"] == sys.argv[3], "event streamer mismatch")
        accept(sid, "execute")
        enqueue_task()
        print("F1 queued", sid)
    except Exception as e:
        note(sid, "event failed " + safe(e))
        sys.exit(1)
