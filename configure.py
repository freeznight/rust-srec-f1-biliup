"""Explicit operations only. Never read the user's clipboard or store API keys."""

import argparse, getpass, hashlib, json, re, sys
from contextlib import closing
from pathlib import Path
import requests
from core import DB, HOME, ROOT, OUT, FF, ro, settings, require, config_path, Hold, authorized_rooms, meta


def workflow():
    dag = json.loads((HOME / "pipeline.template.json").read_text(encoding="utf-8"))
    step = dag["steps"][0]["step"]["config"]
    step["program"] = str(Path(sys.executable).resolve())
    step["args"][2] = str(HOME / "core.py")
    return dag


def validate():
    cfg = settings()
    require(
        DB.is_file() and ROOT.is_dir() and OUT.is_dir() and OUT != ROOT,
        "check database and media folders",
    )
    require(all((FF / file).is_file() for file in ("ffmpeg.exe", "ffprobe.exe")), "check FFmpeg")
    require(type(cfg.get("audio_preprocess", False)) is bool, "audio_preprocess must be a JSON boolean")
    require(
        cfg.get("publish") is False or cfg.get("publish") is True, "publish must be a JSON boolean"
    )
    with closing(ro()) as db:
        for room in authorized_rooms().values():
            row = db.execute(
                "select name,url from streamers where id=? and deleted_at is null",
                (room["streamer_id"],),
            ).fetchone()
            require(row and tuple(row) == (room["name"], room["room"]), "streamer does not match")
    if cfg["publish"]:
        require(
            config_path("biliup").is_file() and re.fullmatch("[0-9a-f]{64}", cfg["account_hash"]),
            "check biliup and account binding",
        )
        from publish import limits

        limits()


def api(action, sid):
    dag = workflow()
    key = getpass.getpass("Rust-Srec full API key (hidden): ").strip()
    require(re.fullmatch(r"srec_[a-fA-F0-9]{64}", key), "invalid key format")
    client = requests.Session()
    client.trust_env = False

    def request(verb, route, body=None):
        r = client.request(
            verb,
            "http://127.0.0.1:7219/api/" + route,
            json=body,
            headers={"Authorization": "Bearer " + key},
            timeout=20,
            allow_redirects=False,
        )
        require(200 <= r.status_code < 300, "Rust-Srec HTTP " + str(r.status_code))
        return r.json()

    require(request("POST", "pipeline/validate", {"dag": dag})["valid"], "invalid workflow")
    previous = request("GET", "config/global").get("session_complete_pipeline")
    if action == "apply":
        require(
            not previous or json.loads(previous) == dag, "existing workflow, refusing to overwrite"
        )
        if not previous:
            request(
                "PATCH",
                "config/global",
                {"session_complete_pipeline": json.dumps(dag, ensure_ascii=False)},
            )
        saved = request("GET", "config/global")["session_complete_pipeline"]
        require(json.loads(saved) == dag, "readback mismatch")
        print("Global session workflow saved and verified.")
    else:
        req = {"streamer_id": meta(sid)["streamer_id"] if sid else settings()["streamer_id"]}
        if sid:
            req["session_id"] = sid
        result = request("POST", "pipeline/preview", req)
        stage = next(st for st in result["stages"] if st["stage"] == "session")
        print(
            "session",
            result["session_id"],
            "invocations",
            stage["invocations"],
            "pairs",
            result["paired_count"],
        )
        require(
            stage["configured"]
            and stage["invocations"] == 1
            and [v["id"] for v in stage["steps"]] == ["enqueue_f1"],
            "unexpected effective pipeline",
        )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["rooms", "account", "validate", "apply", "preview"])
    p.add_argument("--session")
    args = p.parse_args()
    if args.action == "rooms":
        with closing(ro()) as db:
            for row in db.execute("select id,name from streamers where deleted_at is null"):
                print(*row)
    elif args.action == "account":
        data = json.loads(config_path("cookie_file").read_text(encoding="utf-8-sig"))
        print(
            hashlib.sha256(("srec-account:" + str(data["token_info"]["mid"])).encode()).hexdigest()
        )
    else:
        validate()
        if args.action == "validate":
            print(json.dumps(workflow(), ensure_ascii=False, indent=2))
        else:
            api(args.action, args.session)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(str(e) if isinstance(e, Hold) else type(e).__name__, file=sys.stderr)
        sys.exit(1)
