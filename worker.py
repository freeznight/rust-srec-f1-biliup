"""Invoked on demand from Execute, and once at user logon. No disk watcher."""

from publish import prepare, reconcile
from core import (
    HOME,
    OUT,
    FLAGS,
    Hold,
    ro,
    lock,
    ledger,
    get,
    update,
    meta,
    source,
    require,
    verify,
    files,
    probe,
    source_canvas,
    note,
    safe,
    settings,
    when,
    accept,
    enqueue_task,
)
from pathlib import Path
from contextlib import closing
import sys, subprocess as sp, uuid, sqlite3, json, os, time
import psutil, shutil


def ongoing():
    for p in psutil.process_iter(["name", "cmdline"]):
        if (p.info["name"] or "").lower() not in (
            "pythonw.exe",
            "python.exe",
            "biliup.exe",
            "ffmpeg.exe",
        ):
            continue
        if p.pid == os.getpid():
            continue
        args = p.info["cmdline"] or []
        if any(
            Path(x).name.lower()
            in (
                "run_postprocess.py",
                "merge_sync.py",
                "render_chat.py",
                "merge_native.py",
                "audio_native.py",
                "render_native.py",
            )
            for x in args
        ):
            return True
        if p.info["name"].lower() == "biliup.exe" and "upload" in args:
            return True
        if p.info["name"].lower() == "ffmpeg.exe" and any(
            str(OUT).lower() in str(x).replace("/", "\\").lower() for x in args
        ):
            return True
    return False


def idle():
    with closing(ro()) as c:
        return (
            OUT.is_dir()
            and not c.execute(
                "select 1 from streamers where deleted_at is null and state not in ('NOT_LIVE','DISABLED') limit 1"
            ).fetchone()
            and not c.execute(
                "select 1 from live_sessions where end_time is null limit 1"
            ).fetchone()
        )


def paused():
    return (HOME / "PAUSE").exists() or not (HOME / "ACTIVE").exists()


def room_to_run():
    reason = None
    while not paused():
        try:
            msg = (
                "waiting for recorder or volume"
                if not idle()
                else "waiting for prior encoder or uploader" if ongoing() else None
            )
            if msg is None:
                return True
        except (OSError, sqlite3.Error, psutil.Error) as e:
            msg = "waiting " + safe(e)
        if reason != msg:
            note("-", msg)
            reason = msg
        time.sleep(45)
    return False


def call(name, s, folder):
    require(room_to_run(), "paused")
    note(s["id"], name + " " + str(folder))
    with (HOME / (s["id"] + ".log")).open("ab") as log:
        p = sp.run(
            [
                str(Path(sys.executable).with_name("python.exe")),
                "-X",
                "utf8",
                str(HOME / name),
                s["id"],
                str(folder),
            ],
            stdin=sp.DEVNULL,
            stdout=log,
            stderr=sp.STDOUT,
            cwd=HOME,
            creationflags=FLAGS,
        )
        require(p.returncode == 0, name + " exit=" + str(p.returncode))


def materialize(s, rec):
    sid = s["id"]
    base = OUT if s["streamer_id"] == settings()["streamer_id"] else OUT / "sessions" / sid
    folder = Path(rec["folder"]) if rec["folder"] else base
    require(folder.resolve().is_relative_to(OUT.resolve()), "output folder outside configured root")
    folder.mkdir(parents=True, exist_ok=True)
    sync, f1, xml, tl = files(s, folder)
    if f1.exists():
        try:
            return folder, verify(s, folder)
        except Exception as e:
            note(sid, "preserving existing output " + safe(e))
    # Do not adopt outputs from other sessions in the same minute.
    with closing(ro()) as c:
        collision = (
            c.execute(
                "select count(*) from live_sessions where start_time/60000=?",
                (s["start_time"] // 60000,),
            ).fetchone()[0]
            > 1
        )
    leftovers = [
        f1,
        xml,
        tl,
        folder / (s["stamp"] + "_chat_F1_render.log"),
        sync.with_suffix(".partial.mp4"),
        f1.with_suffix(".partial.mp4"),
    ]
    audio = folder / (s["stamp"] + "_audio_preprocessed.m4a")
    receipt = audio.with_suffix(".json")
    if audio.exists() != receipt.exists():
        leftovers.append(audio if audio.exists() else receipt)
    expected_size=source_canvas(s["files"])
    reuse = False
    if sync.exists() and not (collision and folder == OUT):
        try:
            probe(sync, s["duration"],expected_size=expected_size)
            reuse = True
        except Exception:
            pass
    if (
        (collision and folder == OUT)
        or any(p.exists() for p in leftovers)
        or (sync.exists() and not reuse)
    ):
        folder = OUT / "原生" / sid / uuid.uuid4().hex[:10]
        folder.mkdir(parents=True, exist_ok=False)
        old = sync
        sync = files(s, folder)[0]
        if reuse:
            os.link(old, sync)
    update(sid, "processing", folder=str(folder), attempts=rec["attempts"] + 1)
    required = max(20 * 1024**3, 6 * sum(r[2] for r in s["rows"]))
    require(shutil.disk_usage(OUT).free > required, "disk space low")
    if not sync.exists():
        call("merge_native.py", s, folder)
    probe(sync, s["duration"],expected_size=expected_size)
    if settings().get("audio_preprocess", False) is True:
        call("audio_native.py", s, folder)
    call("render_native.py", s, folder)
    return folder, verify(s, folder)


def snapshot():
    with ledger() as c:
        return c.execute("select * from sessions order by start_ms desc").fetchall()


def check_pending():
    for rec in snapshot():
        if rec["status"] not in ("review", "receipt", "sending"):
            continue
        sid = rec["sid"]
        if rec["status"] == "sending":
            update(sid, "review", "interrupted, verify only")
        try:
            reconcile(meta(sid))
        except Exception as e:
            note(sid, "no automatic resubmission " + safe(e))


def settled_source(sid):
    deadline = time.monotonic() + 180
    waiting = False
    while True:
        try:
            return source(meta(sid))
        except Hold as e:
            if str(e) != 'source settling' or time.monotonic() >= deadline or paused():
                raise
            if not waiting:
                note(sid, 'waiting for FLV/XML to settle')
                waiting = True
            time.sleep(5)


def handle(rec):
    sid = rec["sid"]
    try:
        s = settled_source(sid)
        if paused():
            return
        if rec["status"] == "ready":
            folder = Path(rec["folder"])
            path = verify(s, folder)
        else:
            require(rec["attempts"] < 3, "processing retry limit")
            folder, path = materialize(s, rec)
            update(sid, "ready", folder=str(folder), path=str(path))
    except Exception as e:
        update(sid, "failed", safe(e))
        return
    if settings()["publish"] is not True or not room_to_run():
        return
    # Remote failures before an upload are safe to retry. Never re-enter after sending.
    for delay in (0, 60, 300):
        if paused() or get(sid)["status"] != "ready":
            return
        if delay:
            time.sleep(delay)
        if paused() or not room_to_run():
            return
        try:
            prepare(s, folder)
            return
        except Exception as e:
            if get(sid)["status"] != "ready":
                raise
            note(sid, "preflight " + safe(e))
            if isinstance(e, (Hold, sqlite3.IntegrityError)):
                break
    update(sid, "blocked", "check preflight log")


def run():
    if paused():
        note("-", "worker reached, gate closed")
        return
    if all(r["status"] in ("submitted", "failed", "blocked") for r in snapshot()):
        note("-", "no eligible sessions")
        return
    waiting = False
    while not paused():
        if room_to_run():
            try:
                with lock():
                    note("-", "worker acquired")
                    check_pending()
                    seen = set()
                    while not paused():
                        rec = next(
                            (
                                r
                                for r in snapshot()
                                if r["status"] in ("queued", "processing", "ready")
                                and r["sid"] not in seen
                            ),
                            None,
                        )
                        if not rec:
                            break
                        seen.add(rec["sid"])
                        handle(rec)
                    note("-", "worker drained")
                    return
            except Hold as e:
                if str(e) != "worker already active":
                    raise
                if not waiting:
                    note("-", "waiting for worker")
                    waiting = True
                time.sleep(30)


def main():
    op = sys.argv[1] if len(sys.argv) > 1 else "run"
    if op == "run":
        run()
    elif op == "status":
        for r in snapshot():
            print(
                when(r["start_ms"]),
                r["sid"],
                r["status"],
                r["bv"] or "-",
                r["detail"] or "-",
                r["path"] or "-",
            )
    elif op == "history":
        # Import only explicitly named sessions.
        for sid in json.loads((HOME / "history.json").read_text(encoding="utf-8-sig")):
            accept(sid, "history")
        enqueue_task()
    elif op == "retry":
        sid = sys.argv[2]
        with lock():
            r = get(sid)
            require(
                r and r["status"] in ("failed", "blocked") and not r["submitted"] and not r["bv"],
                "only unsubmitted failures",
            )
            update(sid, "queued", "manual recovery", attempts=0)
        enqueue_task()
    elif op == "one":
        accept(sys.argv[2], "manual")
        enqueue_task()
    else:
        raise Hold("bad action")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        note("-", "worker error " + safe(e))
        if sys.stderr:
            print(safe(e), file=sys.stderr)
        sys.exit(1)
