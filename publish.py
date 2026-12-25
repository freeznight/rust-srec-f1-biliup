"""Run exclusively under core.lock(). Never retry a started submission."""

from core import (
    TZ,
    HOME,
    FF,
    FLAGS,
    require,
    settings,
    config_path,
    meta,
    lock,
    when,
    now,
    note,
    safe,
    probe,
    files,
    verify,
    digest,
    get,
    update,
)
import sys, subprocess as sp, datetime as dt, uuid, hashlib, json
import re, math, requests

COOKIE = config_path("cookie_file")
BILI = config_path("biliup")


def cli(args, timeout=150, log="off", cwd=HOME):
    return sp.run(
        [str(BILI), "--user-cookie", str(COOKIE), "--rust-log", log, *map(str, args)],
        cwd=cwd,
        capture_output=True,
        stdin=sp.DEVNULL,
        timeout=timeout,
        creationflags=FLAGS,
    )


def account(mid):
    return (
        hashlib.sha256(("srec-account:" + str(mid)).encode()).hexdigest()
        == settings()["account_hash"]
    )


def limits():
    cfg = settings()
    data = json.loads(COOKIE.read_text(encoding="utf-8-sig"))
    require(account(data["token_info"]["mid"]), "unexpected account")
    jar = {
        r["name"]: r["value"]
        for r in data["cookie_info"]["cookies"]
        if r["name"] in ("SESSDATA", "bili_jct", "DedeUserID")
    }
    r = requests.get(
        "https://member.bilibili.com/x/vupre/web/archive/pre",
        cookies=jar,
        headers={"Referer": "https://member.bilibili.com/", "User-Agent": "Mozilla/5.0"},
        timeout=25,
        allow_redirects=False,
    )
    j = r.json()
    require(j.get("code") == 0, "creator API unavailable")
    d = j["data"]
    m = d["myinfo"]
    require(account(m["mid"]) and m["activated"] and not m["banned"], "account restricted")
    tid = next(t for g in d["typelist"] for t in g.get("children") or [] if t["id"] == cfg["tid"])
    require(tid["show"] and tid["name"] == "日常" and tid["copy_right"] == 0, "category changed")
    size = m["uploadsize"]
    maxbytes = 15000000000 if size.get("8-16") else 7500000000 if size.get("4-8") else 3800000000
    return (
        min(cfg["max_part_bytes"], maxbytes),
        min(cfg["max_part_seconds"], 10680),
        tid["max_video_count"],
    )


def remote(bv):
    require(re.fullmatch("BV[A-Za-z0-9]{10}", bv), "invalid BV")
    p = cli(["show", bv])
    require(p.returncode == 0, "show unavailable")
    j = json.loads(p.stdout)
    a = j["archive"]
    require(a["bvid"] == bv and account(a["mid"]), "account/BV mismatch")
    return a, j["videos"]


def matches(s):
    p = cli(["list"])
    require(p.returncode == 0, "list unavailable")
    rows = re.findall(r"^(BV[a-zA-Z0-9]{10})\t([^\t\n]+)\t", p.stdout.decode("utf8"), re.M)
    require(rows, "empty or unreadable archive inventory")
    norm = lambda t: re.sub(r"[\s:：/._年月日-]", "", t).lower()
    key = norm(s["title"]).removesuffix("场")
    return [
        bv
        for bv, t in rows
        if key in norm(t) or (s["name"] in t and s["stamp"].replace("_", "") in norm(t))
    ]


def reconcile(s, bv=None):
    sid = s["id"]
    rec = get(sid)
    if not bv:
        bv = rec["bv"]
    if not bv:
        ids = matches(s)
        require(len(ids) == 1, "no unique remote match")
        bv = ids[0]
    a, vs = remote(bv)
    require(
        a["title"] == s["title"]
        and a["copyright"] == 2
        and s["room"].rstrip("/") == a["source"].rstrip("/")
        and a["is_only_self"] == 0
        and a["tid"] == settings()["tid"],
        "remote metadata mismatch",
    )
    require(
        len(vs) == rec["parts"]
        and (not a["duration"] or abs(a["duration"] - s["duration"]) < 3 + len(vs)),
        "remote parts or duration mismatch",
    )
    require("录制编号 " + sid[:12] in a["desc"], "remote session marker mismatch")
    t = dt.datetime.fromtimestamp(a["ctime"], TZ).isoformat(timespec="seconds")
    update(
        sid,
        "submitted",
        f"verified visibility=0 tid={a['tid']} copyright=2 state={a['state']} parts={len(vs)}",
        bv=bv,
        submitted=t,
        confirmed=now(),
        remote_state=a["state"],
    )


def ff(args, timeout=120):
    sp.run(
        [
            str(FF / "ffmpeg.exe"),
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-n",
            *map(str, args),
        ],
        capture_output=True,
        check=True,
        timeout=timeout,
        creationflags=FLAGS,
    )


def cover(s, path, folder):
    # One uncaptioned frame from the synchronized master, fitted to a landscape canvas.
    dest = folder / "cover.jpg"
    ff(
        [
            "-ss",
            round(min(s["duration"] * 0.18, 360), 3),
            "-i",
            path,
            "-filter_complex",
            "[0:v]split=2[a][b];[a]scale=1280:2276,crop=1280:720,boxblur=32:2,eq=brightness=-0.12[bg];[b]scale=-2:720[fg];[bg][fg]overlay=(W-w)/2:0,setsar=1",
            "-frames:v",
            1,
            "-q:v",
            "2",
            dest,
        ]
    )
    require(dest.is_file() and 4000 <= dest.stat().st_size < 2000000, "cover invalid")
    return dest


def parts(s, path, folder, lim):
    b, t, n = lim
    actual,dimensions = probe(path, s["duration"],return_size=True)
    count = math.ceil(max(path.stat().st_size / b, actual / t))
    if count <= 1:
        return [path]
    require(count <= n, "too many parts")
    ff(
        [
            "-i",
            path,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-c",
            "copy",
            "-f",
            "segment",
            "-segment_time",
            f"{actual/count:.3f}",
            "-segment_time_delta",
            "0.25",
            "-segment_start_number",
            "1",
            "-reset_timestamps",
            "1",
            folder / (s["stamp"] + "_P%02d.mp4"),
        ],
        3600,
    )
    ps = sorted(folder.glob("*_P*.mp4"))
    require(len(ps) == count and all(x.stat().st_size <= b for x in ps), "part size/count")
    ds = [probe(x, s["duration"] / count, 40,expected_size=dimensions) for x in ps]
    require(max(ds) <= t and abs(sum(ds) - actual) < 0.35 * len(ps), "split timing")

    def counts(p):
        data = json.loads(
            sp.check_output(
                [
                    str(FF / "ffprobe.exe"),
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=nb_frames,codec_type",
                    "-of",
                    "json",
                    str(p),
                ],
                creationflags=FLAGS,
                timeout=90,
            )
        )
        return {v["codec_type"]: int(v["nb_frames"]) for v in data["streams"]}

    all_counts = counts(path)
    subcounts = [counts(p) for p in ps]
    require(
        all(sum(a[k] for a in subcounts) == all_counts[k] for k in ("audio", "video")),
        "split sample count",
    )
    return ps


def arguments(s, ps, img):
    cfg = settings()
    stamp = when(s["start_time"])
    date_label = f"{stamp.year:04d}年{stamp.month:02d}月{stamp.day:02d}日 {stamp.hour:02d}:{stamp.minute:02d}"
    desc = f"原主播：{s['name']}\n原标题：{s['original']}\n原直播间：{s['room']}\n{date_label} 开播（北京时间）。经授权转载，含原直播弹幕。\n录制编号 {s['id'][:12]}"
    return [
        "upload",
        "--submit",
        "web",
        "--limit",
        "2",
        "--copyright",
        "2",
        "--source",
        s["room"],
        "--tid",
        str(cfg["tid"]),
        "--is-only-self",
        "0",
        "--cover",
        img,
        "--title",
        s["title"],
        "--desc",
        desc,
        "--tag",
        s["name"] + ",直播回放,直播录像,日常,弹幕",
        *ps,
    ]


def prepare(s, folder):
    path = verify(s, folder)
    lim = limits()
    require(not matches(s), "existing similar title needs review")
    batch = folder / "投稿素材" / s["id"] / uuid.uuid4().hex[:10]
    batch.mkdir(parents=True, exist_ok=False)
    ps = parts(s, path, batch, lim)
    img = cover(s, files(s, folder)[0], batch)
    args = arguments(s, ps, img)
    test = cli([*args, "--help"], timeout=20)
    require(test.returncode == 0 and b"--is-only-self" in test.stdout, "unexpected CLI")
    fingerprint = digest(path)
    sid = s["id"]
    require(
        get(sid)["status"] == "ready"
        and settings()["publish"] is True
        and not (HOME / "PAUSE").exists(),
        "not ready or paused",
    )
    require(not matches(s), "existing similar title needs review")
    latest = meta(sid)
    require(latest["room"] == s["room"] and latest["title"] == s["title"] and settings()["publish"] is True, "room or publication setting changed")
    update(
        sid,
        "sending",
        "web public repost",
        title=s["title"],
        path=str(path),
        sha256=fingerprint,
        parts=len(ps),
        submitted=now(),
    )
    try:
        p = cli(args, timeout=18 * 3600, log="info", cwd=batch)
        out = (p.stdout + p.stderr).decode("utf-8", "replace")
        ids = set(re.findall(r"\bBV[a-zA-Z0-9]{10}\b", out))
        codes = re.findall(r"\bcode: (-?\d+)", out)
        detail = "exit=" + str(p.returncode) + " code=" + ",".join(codes[-3:])
        bv = next(iter(ids)) if len(ids) == 1 and p.returncode == 0 and "投稿成功" in out else None
        if bv:
            update(sid, "receipt", detail, bv=bv, submitted=now())
        else:
            update(sid, "review", detail)
    except Exception as e:
        update(sid, "review", safe(e))
    try:
        reconcile(s)
    except Exception as e:
        note(sid, "verify later " + safe(e))


if __name__ == "__main__":
    op, sid = sys.argv[1:]
    require(op == "check", "usage: publish.py check SESSION_ID")
    with lock():
        reconcile(meta(sid))
