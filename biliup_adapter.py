"""Opt-in adapter for separately installed biliup 1.3.8 (offline-tested only).

Uses the existing publication contract. No auto-login, upload CLI entry point,
or credentials are bundled, and no live account is used by the tests.
"""
import hashlib
import json
import re
import subprocess
import unicodedata
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

import requests
from PIL import Image
from content_catalog import sha

BV = re.compile(r"BV[A-Za-z0-9]{10}")
MAX_COVER_BYTES = 8 * 1024 * 1024


def account_key(mid):
    return hashlib.sha256(("srec-account:" + str(mid)).encode()).hexdigest()


def _norm(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def _cover_url(url):
    if not isinstance(url, str):
        return None
    url = "https:" + url if url.startswith("//") else url
    try:
        p = urlsplit(url)
        if p.scheme == "https" and p.hostname and p.hostname.endswith(".hdslb.com") and not p.username and not p.password and p.port in (None,443):
            return url
    except ValueError:
        pass
    return None


def fetch_cover(url):
    if _cover_url(url) != url:
        raise ValueError("untrusted cover URL")
    with requests.get(url, timeout=20, stream=True, allow_redirects=False) as r:
        if r.status_code != 200:
            raise ValueError("cover unavailable")
        out = bytearray()
        for block in r.iter_content(65536):
            out.extend(block)
            if len(out) > MAX_COVER_BYTES:
                raise ValueError("remote cover exceeds size limit")
        return bytes(out)


def same_pixels(local_path, remote):
    if not isinstance(remote, bytes) or len(remote) > MAX_COVER_BYTES:
        return False
    with Image.open(local_path) as a, Image.open(BytesIO(remote)) as b:
        if a.size != b.size or a.width * a.height > 10_000_000:
            return False
        return a.convert("RGB").tobytes() == b.convert("RGB").tobytes()


class BiliupAdapter:
    platform = "bilibili"

    def __init__(self, executable, login_file, account_id, asset_lookup, *,
                 runner=subprocess.run, cover_fetch=fetch_cover):
        self.executable = Path(executable).resolve(strict=True)
        self.login_file = Path(login_file).resolve(strict=True)
        if not self.executable.is_file() or not self.login_file.is_file():
            raise ValueError("biliup executable and login file required")
        if not re.fullmatch(r"[0-9a-f]{64}", account_id):
            raise ValueError("expected non-secret account hash")
        self.account_id = account_id
        self.asset_lookup = asset_lookup
        self.runner = runner
        self.cover_fetch = cover_fetch

    def _run(self, args, timeout=150, *, account=True, cwd=None):
        prefix = [str(self.executable)]
        if account:
            prefix += ["--user-cookie", str(self.login_file), "--rust-log", "info" if args[0] == "upload" else "off"]
        return self.runner(prefix + list(map(str,args)), cwd=str(cwd or self.executable.parent),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, check=False)

    def _check_login(self):
        # Do not log or return any contents of the login file.
        try:
            mid = json.loads(self.login_file.read_text(encoding="utf-8-sig"))["token_info"]["mid"]
        except (OSError, ValueError, KeyError, TypeError):
            raise ValueError("invalid login file") from None
        if account_key(mid) != self.account_id:
            raise ValueError("login file account mismatch")

    def _show(self, bv):
        if not isinstance(bv, str) or not BV.fullmatch(bv):
            raise ValueError("invalid BV")
        self._check_login()
        p = self._run(["show", bv])
        if p.returncode != 0:
            raise ValueError("creator work details unavailable")
        try:
            j = json.loads(p.stdout)
            a = j["archive"]
            if a["bvid"] != bv or account_key(a["mid"]) != self.account_id:
                raise ValueError("creator account or BV mismatch")
            if not isinstance(j["videos"], list):
                raise ValueError("invalid videos list")
            return a,j["videos"]
        except (KeyError,TypeError,ValueError):
            raise ValueError("unverified work details") from None

    def _validate(self, intent, files=None):
        if intent["platform"] != self.platform or intent["account_id"] != self.account_id or intent["visibility"] != "public":
            raise ValueError("unsupported request or account")
        tid = intent.get("options",{}).get("tid")
        if type(tid) is not int or not 1 <= tid <= 65535:
            raise ValueError("approved category is required")
        source = urlsplit(intent["source"])
        if source.scheme != "https" or not source.hostname or source.username or source.password:
            raise ValueError("truthful HTTPS repost source required")
        if not _norm(intent["title"]) or len(intent["title"]) > 80 or not intent["tags"] or any(not isinstance(t,str) or not t.strip() or "," in t or "，" in t for t in intent["tags"]):
            raise ValueError("unsupported title or tags")
        if files is not None:
            if set(files) != {"video","cover16"} or set(files) != set(intent["assets"]):
                raise ValueError("required Bilibili assets mismatch")
            if any(sha(path) != intent["assets"][role]["sha256"] for role,path in files.items()):
                raise ValueError("staged asset hash mismatch")
        return tid

    def preflight(self, intent, files):
        self._validate(intent, files)
        self._check_login()
        v = self._run(["--version"], timeout=20, account=False)
        if v.returncode != 0 or not re.search(r"\bbiliup(?:-cli)?\s+1\.3\.8\b", v.stdout):
            raise ValueError("biliup 1.3.8 required; untested client version")
        rows = self._run(["list"])
        if rows.returncode != 0:
            raise ValueError("creator inventory unavailable")
        listed = re.findall(r"^(BV[A-Za-z0-9]{10})\t([^\t\r\n]+)\t", rows.stdout, re.M)
        if not listed:
            raise ValueError("empty or unreadable creator inventory")
        # Independently verify account ownership; do not use display name or phone.
        self._show(listed[0][0])
        if any(_norm(title) == _norm(intent["title"]) for _,title in listed):
            raise ValueError("matching title in creator inventory; reconcile manually")

    def send(self, intent, files):
        # Repeat read-only preflight immediately before the single transport call.
        self.preflight(intent, files)
        tid = self._validate(intent, files)
        args = ["upload","--submit","web","--limit","2","--copyright","2",
                "--source",intent["source"],"--tid",str(tid),"--is-only-self","0",
                "--cover",files["cover16"],"--title",intent["title"],"--desc",intent["description"],
                "--tag",",".join(intent["tags"]),files["video"]]
        response = self._run(args, timeout=6*3600, cwd=Path(files["video"]).parent)
        output = response.stdout + "\n" + response.stderr
        ids = set(BV.findall(output))
        if response.returncode != 0 or "投稿成功" not in output or len(ids) != 1:
            raise ValueError("ambiguous upload response; no retry")
        return dict(request_id=intent["request_id"],platform=self.platform,account_id=self.account_id,
                    remote_id=next(iter(ids)),assets={role:sha(path) for role,path in files.items()})

    def inspect(self, intent, known_remote_id):
        tid = self._validate(intent)
        # A title-only search cannot establish correspondence after a lost response.
        if not known_remote_id:
            raise ValueError("no known BV; manual reconciliation required")
        a, videos = self._show(known_remote_id)
        tags = a.get("tag")
        if not isinstance(tags,str):
            raise ValueError("creator tags unavailable")
        if (a.get("title") != intent["title"] or a.get("desc") != intent["description"]
                or a.get("source") != intent["source"] or a.get("tid") != tid
                or a.get("copyright") != 2 or a.get("is_only_self") != 0
                or set(tags.split(",")) != set(intent["tags"]) or len(videos) != 1):
            raise ValueError("creator work metadata mismatch")
        covers = []
        ref = intent["assets"]["cover16"]
        local = self.asset_lookup(ref["id"], verify_hash=True)
        url = _cover_url(a.get("cover") or a.get("pic"))
        if local and url:
            try:
                if sha(local) == ref["sha256"] and same_pixels(local,self.cover_fetch(url)):
                    covers.append("cover16")
            except (OSError,ValueError,requests.RequestException):
                pass
        # Creator listing and image comparison do not prove anonymous playback.
        return dict(request_id=intent["request_id"],platform=self.platform,account_id=self.account_id,
                    remote_id=known_remote_id,creator_verified=True,public_verified=False,
                    verified_covers=covers)
