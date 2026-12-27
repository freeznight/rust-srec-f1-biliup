"""Version-bound short-clip publication contract; no live adapters are bundled."""
import argparse
import json
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from content_catalog import Catalog, digest, sha

# These are proposed adapter input roles, not claims of current platform support.
REQUIRED = {
    "bilibili": ("video", "cover16"),
    "douyin": ("video", "cover3x4", "cover4x3"),
    "kuaishou": ("video", "cover_vertical"),
}


def _label(value, name):
    if not isinstance(value, str) or not value.strip() or len(value) > 500:
        raise ValueError("invalid " + name)
    return value.strip()


def prepare(cat, version_id, platform, account_id, source, options=None):
    """Build the exact proposed intent. Read-only; not authorization to publish."""
    if platform not in REQUIRED:
        raise ValueError("unsupported platform")
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise ValueError("invalid platform options")
    if options:
        bili = (platform == "bilibili" and set(options) == {"tid"}
                and type(options["tid"]) is int and 1 <= options["tid"] <= 65535)
        dy = platform == "douyin" and options == {"declaration": "repost_outside"}
        if not bili and not dy:
            raise ValueError("unsupported platform options")
    account_id = _label(account_id, "account identifier")
    source = _label(source, "source declaration")
    row = cat.c.execute("select * from versions where id=?", (version_id,)).fetchone()
    review = cat.get_review(version_id)
    if not row or not row["current"] or row["kind"] != "mobile-v2" or not review or review["state"] != "approved":
        raise ValueError("current approved mobile version required")
    clip_id = row["clip_id"]
    # A desk-managed item is eligible only via its explicit immutable submission,
    # never via the generic workbench approval endpoint or an autosaved draft.
    if cat.c.execute("select 1 from sqlite_master where type='table' and name='desk_items'").fetchone():
        desk=cat.c.execute("select version from desk_items where id=?",(clip_id,)).fetchone()
        if desk:
            binding=cat.c.execute("""select a.* from desk_approvals a join desk_revisions r
              on r.id=a.id and r.revision=a.revision
              join desk_submissions s on s.id=a.submission_id
              where a.id=? and a.version=? and a.catalog_revision=? and r.state='approved'
              and r.revision=(select max(revision) from desk_revisions where id=a.id)""",
              (clip_id,version_id,review["revision"])).fetchone()
            if not binding or desk["version"]!=version_id:
                raise ValueError("current explicitly submitted editorial revision required")
            if cat.c.execute("select 1 from sqlite_master where type='table' and name='desk_drafts'").fetchone() and cat.c.execute("select 1 from desk_drafts where id=?",(clip_id,)).fetchone():
                raise ValueError("unsubmitted editorial draft; submit or resolve edits before publication")
    # Historical data has no reliable account identity; fail closed rather than repost.
    if cat.c.execute("select 1 from receipts where clip_id=? and platform=? limit 1", (clip_id, platform)).fetchone():
        raise ValueError("existing platform receipt; reconcile outside new submission")
    records = {a["kind"]: a for a in cat.c.execute("select * from assets where version_id=?", (version_id,))}
    assets = {}
    for role in REQUIRED[platform]:
        a = records.get(role)
        if a is None or not cat.asset(a["id"], verify_hash=True):
            raise ValueError("required asset missing or changed: " + role)
        assets[role] = {"id": a["id"], "sha256": a["sha256"]}
    if assets["video"]["sha256"] != row["video_sha"]:
        raise ValueError("catalog video identity mismatch")
    intent = dict(clip_id=clip_id, version_id=version_id, review_revision=review["revision"],
                  platform=platform, account_id=account_id, source=source,
                  visibility="public", title=review["title"], description=review["description"],
                  tags=json.loads(review["tags"]), assets=assets, options=dict(options))
    return dict(intent, request_id=digest(intent))


def _check_intent(intent):
    if not isinstance(intent, dict):
        raise ValueError("invalid intent")
    identity = intent.get("request_id")
    if not isinstance(identity, str) or identity != digest({k: v for k, v in intent.items() if k != "request_id"}):
        raise ValueError("intent identity mismatch")


class PublicationLedger:
    """One permanent send reservation per clip/platform in one private ledger.

    Do not share this DB with the catalog, reset it for retries, or run a second
    ledger against the same platform account. Legacy receipts also block sends.
    """
    def __init__(self, path):
        self.c = sqlite3.connect(Path(path).resolve(), timeout=10)
        self.c.row_factory = sqlite3.Row
        try:
            with self.c:
                self.c.execute("begin immediate")
                tables = {r[0] for r in self.c.execute("select name from sqlite_master where type='table'")}
                if tables:
                    m = (self.c.execute("select value from publication_meta where key='schema'").fetchone()
                         if "publication_meta" in tables else None)
                    if not m or m[0] != "1" or not {"publication_jobs", "publication_events"} <= tables:
                        raise ValueError("not a publication ledger")
                else:
                    self.c.execute("create table publication_meta(key text primary key,value text not null)")
                    self.c.execute("insert into publication_meta values('schema','1')")
                    self.c.execute("""create table publication_jobs(
                        clip_id text not null, platform text not null, request_id text unique not null,
                        intent text not null, state text not null, remote_id text, updated real not null,
                        primary key(clip_id,platform))""")
                    self.c.execute("""create table publication_events(
                        seq integer primary key, request_id text not null, state text not null,
                        remote_id text, evidence text not null, observed real not null)""")
        except BaseException:
            self.c.close()
            raise

    def close(self):
        self.c.close()

    def status(self, clip_id, platform):
        row = self.c.execute("select * from publication_jobs where clip_id=? and platform=?",
                             (clip_id, platform)).fetchone()
        return dict(row) if row else None

    def get(self, intent):
        _check_intent(intent)
        row = self.status(intent["clip_id"], intent["platform"])
        if not row or row["request_id"] != intent["request_id"] or json.loads(row["intent"]) != intent:
            raise ValueError("unknown or different publication request")
        return row

    def reserve(self, intent):
        _check_intent(intent)
        with self.c:
            self.c.execute("begin immediate")
            if self.status(intent["clip_id"], intent["platform"]):
                raise ValueError("platform submission already reserved; reconcile, never retry")
            self.c.execute("insert into publication_jobs values(?,?,?,?,?,?,?)",
                           (intent["clip_id"], intent["platform"], intent["request_id"],
                            json.dumps(intent, ensure_ascii=False, sort_keys=True), "sending", None, time.time()))
            self._event(intent, "sending", None, {})

    def _event(self, intent, state, remote_id, evidence):
        self.c.execute("insert into publication_events(request_id,state,remote_id,evidence,observed) values(?,?,?,?,?)",
                       (intent["request_id"], state, remote_id, json.dumps(evidence, sort_keys=True), time.time()))

    def record(self, intent, previous, state, remote_id, evidence):
        with self.c:
            self.c.execute("begin immediate")
            row = self.get(intent)
            if row["state"] != previous["state"] or row["remote_id"] != previous["remote_id"] or row["updated"] != previous["updated"]:
                raise ValueError("publication state changed; re-read and reconcile")
            if row["remote_id"] and remote_id != row["remote_id"]:
                raise ValueError("remote identity changed")
            self.c.execute("update publication_jobs set state=?,remote_id=?,updated=? where request_id=?",
                           (state, remote_id, time.time(), intent["request_id"]))
            self._event(intent, state, remote_id, evidence)
        return self.get(intent)


def _check_adapter(intent, adapter):
    if getattr(adapter, "platform", None) != intent["platform"] or getattr(adapter, "account_id", None) != intent["account_id"]:
        raise ValueError("adapter platform or account mismatch")


def _same_request(intent, result):
    if not isinstance(result, dict) or any(result.get(k) != intent[k] for k in ("request_id", "platform", "account_id")):
        raise ValueError("adapter evidence does not match request/account")
    remote_id = _label(result.get("remote_id"), "remote work ID")
    return remote_id


def submit(cat, ledger, intent, authorize_id, adapter, staging_root):
    """Transport boundary for a trusted external adapter. Explicit exact authorization.

    Adapters must not retry sends or dispatch asynchronous background work after
    returning. They must independently verify account and read only staged files.
    """
    _check_intent(intent)
    if authorize_id != intent["request_id"]:
        raise ValueError("explicit exact request authorization required")
    _check_adapter(intent, adapter)
    def current():
        return prepare(cat, intent["version_id"], intent["platform"], intent["account_id"], intent["source"], intent["options"])
    if current() != intent:
        raise ValueError("review or assets changed; prepare a fresh intent")
    if ledger.status(intent["clip_id"], intent["platform"]):
        raise ValueError("platform submission already reserved; reconcile, never retry")
    with tempfile.TemporaryDirectory(prefix="publication-", dir=Path(staging_root).resolve(strict=True)) as tmp:
        files = {}
        for role, a in intent["assets"].items():
            source_path = cat.asset(a["id"], verify_hash=True)
            if source_path is None:
                raise ValueError("asset missing or changed")
            dest = Path(tmp) / (role + source_path.suffix.lower())
            shutil.copyfile(source_path, dest)
            if sha(dest) != a["sha256"]:
                raise ValueError("staged bytes do not match authorized asset")
            files[role] = dest
        # Optional read-only adapter preflight before a durable send reservation.
        preflight = getattr(adapter, "preflight", None)
        if preflight is not None:
            preflight(json.loads(json.dumps(intent)), dict(files))
        # Serialize against catalog updates until the durable send reservation.
        with cat.c:
            cat.c.execute("begin immediate")
            if current() != intent:
                raise ValueError("review or assets changed during staging")
            ledger.reserve(intent)
        previous = ledger.get(intent)
        try:
            result = adapter.send(json.loads(json.dumps(intent)), dict(files))
            remote_id = _same_request(intent, result)
            if result.get("assets") != {k: v["sha256"] for k, v in intent["assets"].items()}:
                raise ValueError("adapter did not attest exact staged asset hashes")
        except Exception as exc:
            # No exception text: external clients may include secrets or private paths.
            return ledger.record(intent, previous, "unknown", None, {"error_type": type(exc).__name__})
        return ledger.record(intent, previous, "submitted_unverified", remote_id, {"asset_hashes": result["assets"]})


def reconcile(ledger, intent, adapter):
    """Read-only remote lookup. Never invokes send; remote evidence is adapter-specific."""
    _check_intent(intent)
    _check_adapter(intent, adapter)
    previous = ledger.get(intent)
    observation = adapter.inspect(json.loads(json.dumps(intent)), previous["remote_id"])
    remote_id = _same_request(intent, observation)
    if previous["remote_id"] and remote_id != previous["remote_id"]:
        raise ValueError("remote identity mismatch")
    creator = observation.get("creator_verified")
    public = observation.get("public_verified")
    covers = observation.get("verified_covers")
    required_covers = set(REQUIRED[intent["platform"]]) - {"video"}
    if type(creator) is not bool or type(public) is not bool or (public and not creator):
        raise ValueError("invalid verification flags")
    if not isinstance(covers, list) or any(not isinstance(c, str) for c in covers) or not set(covers) <= required_covers:
        raise ValueError("invalid cover evidence")
    if not creator:
        state = "submitted_unverified"
    elif set(covers) != required_covers:
        state = "cover_unverified"
    else:
        state = "public_verified" if public else "creator_verified"
    return ledger.record(intent, previous, state, remote_id,
                         dict(creator_verified=creator, public_verified=public, verified_covers=sorted(set(covers))))


def main():
    parser = argparse.ArgumentParser(description="Dry-run only: prepare an exact publication manifest")
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--media-root", type=Path, action="append", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--platform", choices=REQUIRED, required=True)
    parser.add_argument("--account", required=True, help="local non-secret account identifier")
    parser.add_argument("--source", required=True, help="truthful source declaration")
    parser.add_argument("--bili-tid", type=int, help="explicit Bilibili category for the optional adapter")
    parser.add_argument("--douyin-declaration", choices=["repost_outside"], help="explicit truthful repost mode")
    args = parser.parse_args()
    if not args.catalog.is_file():
        parser.error("existing catalog required")
    if args.bili_tid is not None and args.douyin_declaration is not None:
        parser.error("choose one platform option")
    options = ({"tid": args.bili_tid} if args.bili_tid is not None
               else {"declaration": args.douyin_declaration} if args.douyin_declaration else {})
    with closing(Catalog(args.catalog, args.media_root)) as cat:
        print(json.dumps(prepare(cat, args.version, args.platform, args.account, args.source, options),
                         ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
