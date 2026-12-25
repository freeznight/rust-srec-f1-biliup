"""Experimental adapter for an independently installed, validated MatrixMedia CLI.

The vendor client and any modifications are NOT included. A trusted integration
must supply an exclusive client lease and independent authenticated-account /
capability proof; no default implementation pretends that a phone selector or
cached works.json proves identity. No live-send command is exposed.
"""
import json
import os
import re
import subprocess
import time
import unicodedata
from pathlib import Path

from content_catalog import sha

REQUIRED = {"video", "cover3x4", "cover4x3"}
MARKERS = (
    "自定义竖版封面已设置并校验通过",
    "自定义横版封面已设置并校验通过",
    "[dy-local] verified repost source: outside",
    "[dy-local] declaration dialog closed",
)
WORK_ID = re.compile(r"[0-9]{10,30}")


def _norm(value):
    return "".join(c for c in unicodedata.normalize("NFKC",value).casefold() if c.isalnum())


def _sync_result(stdout):
    # The tested client prints logs before a multiline JSON result.
    decoder = json.JSONDecoder()
    found = []
    for m in re.finditer(r"(?m)^\s*\{",stdout):
        try:
            item,_ = decoder.raw_decode(stdout[m.start():].lstrip())
            if isinstance(item,dict) and item.get("action") == "sync":
                found.append(item)
        except ValueError:
            continue
    if len(found) != 1 or found[0].get("success") is not True:
        raise ValueError("missing unique successful stats sync result")
    return found[0]


class MatrixMediaDouyinAdapter:
    platform = "douyin"

    def __init__(self, executable, expected_sha256, account_selector, snapshot,
                 account_id, *, session_guard, verify_session, runner=subprocess.run):
        self.executable = Path(executable).resolve(strict=True)
        if not self.executable.is_file() or not re.fullmatch(r"[0-9a-f]{64}",expected_sha256):
            raise ValueError("validated local executable SHA-256 required")
        if not isinstance(account_selector,str) or not re.fullmatch(r"\+?[0-9]{5,24}",account_selector):
            raise ValueError("invalid private account selector")
        if not isinstance(account_id,str) or not account_id.strip() or not callable(session_guard) or not callable(verify_session):
            raise ValueError("independent account proof and exclusive session guard required")
        self.expected_sha256 = expected_sha256
        self.selector = account_selector
        self.snapshot = Path(snapshot).resolve()
        self.account_id = account_id
        self.session_guard = session_guard
        self.verify_session = verify_session
        self.runner = runner

    def _verify(self):
        if sha(self.executable) != self.expected_sha256:
            raise ValueError("uploader binary differs from validated client")
        proof = self.verify_session(self.selector,self.snapshot)
        if (not isinstance(proof,dict) or proof.get("account_id") != self.account_id
                or proof.get("client_sha256") != self.expected_sha256
                or proof.get("double_cover") is not True or proof.get("repost_outside") is not True):
            raise ValueError("authenticated account or validated dual-cover/source capability missing")

    def _validate(self,intent,files=None):
        if intent["platform"] != self.platform or intent["account_id"] != self.account_id or intent["visibility"] != "public":
            raise ValueError("unsupported request/account")
        if intent.get("options") != {"declaration":"repost_outside"}:
            raise ValueError("explicit truthful outside-repost declaration required")
        if intent["source"] not in intent["description"]:
            raise ValueError("approved caption must include the declared source")
        if (not _norm(intent["title"]) or len(intent["title"]) > 30
                or intent["title"].startswith("-") or intent["description"].startswith("-")
                or any(not isinstance(t,str) or not t.strip() or t.startswith("-")
                       or any(c.isspace() for c in t) for t in intent["tags"])):
            raise ValueError("unsupported title, caption, or tags")
        if files is not None:
            if set(files) != REQUIRED or set(intent["assets"]) != REQUIRED:
                raise ValueError("both precise cover assets required")
            if any(sha(path) != intent["assets"][role]["sha256"] for role,path in files.items()):
                raise ValueError("staged asset hash mismatch")

    def _run(self,args,timeout):
        env = dict(os.environ,MATRIXMEDIA_DY_REPOST_SOURCE="outside",MATRIXMEDIA_DY_VISIBLE="1")
        return self.runner([str(self.executable),"cli",*map(str,args)],cwd=str(self.executable.parent),
                           env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,
                           encoding="utf-8",errors="replace",timeout=timeout,check=False)

    def _fresh(self):
        before = self.snapshot.stat().st_mtime_ns if self.snapshot.is_file() else None
        start = time.time_ns()
        response = self._run(["stats-sync","-p","dy","--phone",self.selector,"--json"],180)
        if response.returncode != 0:
            raise ValueError("stats sync failed")
        receipt = _sync_result(response.stdout)
        after = self.snapshot.stat()
        if after.st_mtime_ns == before or after.st_mtime_ns < start-2_000_000_000:
            raise ValueError("stale creator snapshot")
        if after.st_size > 20_000_000:
            raise ValueError("creator snapshot exceeds size limit")
        payload = json.loads(self.snapshot.read_text(encoding="utf-8-sig"))
        final = self.snapshot.stat()
        if (after.st_mtime_ns,after.st_size) != (final.st_mtime_ns,final.st_size):
            raise ValueError("snapshot changed while reading")
        works = payload.get("works")
        count = receipt.get("workCount")
        if not isinstance(works,list) or type(count) is not int or not 0 <= count <= len(works):
            raise ValueError("incomplete creator inventory")
        rows = {}
        for item in works:
            if not isinstance(item,dict):
                raise ValueError("invalid creator inventory")
            rid = str(item.get("workId",""))
            title = item.get("itemTitle") or item.get("title")
            if not WORK_ID.fullmatch(rid) or rid in rows or not isinstance(title,str):
                raise ValueError("invalid or ambiguous creator work")
            rows[rid] = title
        return rows

    def _before(self,intent,files):
        self._validate(intent,files)
        self._verify()
        rows = self._fresh()
        if any(_norm(title) == _norm(intent["title"]) for title in rows.values()):
            raise ValueError("matching creator work already exists")
        return rows

    def preflight(self,intent,files):
        with self.session_guard():
            self._before(intent,files)

    def send(self,intent,files):
        with self.session_guard():
            before = self._before(intent,files)
            self._verify()
            args = ["publish","-p","dy","--phone",self.selector,"-f",files["video"],"-t",intent["title"],
                    "--name",intent["request_id"],"--description",intent["description"],"--tags"," ".join(intent["tags"]),
                    "--cover",files["cover3x4"],"--horizontal-cover",files["cover4x3"],"--cs","repost"]
            response = self._run(args,900)
            output = response.stdout+"\n"+response.stderr
            # UI markers indicate selection, never verified remote image pixels.
            if response.returncode not in (0,4) or not all(m in output for m in MARKERS):
                raise ValueError("ambiguous publish or missing dual-cover/source UI evidence")
            self._verify()
            after = self._fresh()
            new = set(after)-set(before)
            if len(new) != 1:
                raise ValueError("no unique new creator work; never infer by title alone")
            remote_id = next(iter(new))
            if _norm(after[remote_id]) != _norm(intent["title"]):
                raise ValueError("new creator work title mismatch")
            return dict(request_id=intent["request_id"],platform=self.platform,account_id=self.account_id,
                        remote_id=remote_id,assets={k:sha(v) for k,v in files.items()})

    def inspect(self,intent,known_remote_id):
        self._validate(intent)
        if not isinstance(known_remote_id,str) or not WORK_ID.fullmatch(known_remote_id):
            raise ValueError("known unique remote work ID required; manual reconciliation otherwise")
        with self.session_guard():
            self._verify()
            rows = self._fresh()
            if known_remote_id not in rows or _norm(rows[known_remote_id]) != _norm(intent["title"]):
                raise ValueError("creator work not uniquely matched")
            # The vendor snapshot contains no remote image, source, or playback evidence.
            return dict(request_id=intent["request_id"],platform=self.platform,account_id=self.account_id,
                        remote_id=known_remote_id,creator_verified=True,public_verified=False,verified_covers=[])
