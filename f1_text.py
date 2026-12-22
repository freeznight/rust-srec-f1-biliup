"""Offline F1 card drawing. Optional assets belong to the user's local installation."""
from __future__ import annotations

import collections
import io
import json
import math
import os
import re
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import regex
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

S = 2
FILLERS = frozenset("\u3164\u115f\u1160\u200b\u2800\uffa0")
PRESENTATION = regex.compile(r"\p{Emoji_Presentation}|\uFE0F|\u20E3|\p{Regional_Indicator}")
GRAPHEME = regex.compile(r"\X")
PARTS = regex.compile(r"\[[^\[\]\r\n]{1,64}\]|\X")
IMAGE_NAME = re.compile(r"[\w.-]+\.(?:png|webp|gif|jpg|jpeg)", re.IGNORECASE | re.ASCII)
EMOJI_NAME = re.compile(r"[0-9a-f]+(?:-[0-9a-f]+)*\.png")
MAX_ASSET_BYTES = 1024 * 1024
MAX_DIM = 512


def emoji_intent(s: str) -> bool:
    return "\ufe0e" not in s and bool(PRESENTATION.search(s))


def blank_nickname(s: str) -> bool:
    return bool(s) and all(c.isspace() or c in FILLERS for c in s)


def _asset_image(data: bytes, size: int):
    if not data or len(data) > MAX_ASSET_BYTES:
        return None
    try:
        with Image.open(io.BytesIO(data)) as source:
            if max(source.size) > MAX_DIM or min(source.size) <= 0:
                return None
            source.seek(0)
            im = source.convert("RGBA")
            im.thumbnail((size, size), Image.Resampling.LANCZOS)
            # a genuinely blank asset is no substitute for readable text
            return im if im.getbbox() is not None else None
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


class Assets:
    """Exact shortcode mapping and optional Twemoji ZIP. No network calls."""
    def __init__(self, root: Path | None = None):
        self.root = Path(root or os.environ.get("F1_EMOJI_ASSETS", Path(__file__).parent / "emoji_assets"))
        self.dy = {}
        self.zippath = self.root / "twemoji-v17.0.3.zip"
        self.members = {}
        self.aliases = collections.defaultdict(set)
        self.archive = None
        static = self.root / "douyin" / "static"
        try:
            raw = (self.root / "douyin" / "info.json").read_bytes()
            if len(raw) > 4 * MAX_ASSET_BYTES:
                raise ValueError("asset manifest too big")
            groups = collections.defaultdict(set)
            for item in json.loads(raw).get("stickers", []):
                if not isinstance(item, dict):
                    continue
                name, uri = item.get("display_name"), item.get("uri")
                if isinstance(name, str) and re.fullmatch(r"\[[^\[\]\r\n]{1,64}\]", name):
                    if isinstance(uri, str) and IMAGE_NAME.fullmatch(uri):
                        groups[name].add(uri)
                    else:
                        groups[name].add(None)
            for name, vals in groups.items():
                if len(vals) == 1 and None not in vals:
                    path = static / next(iter(vals))
                    if path.resolve().parent == static.resolve() and path.is_file():
                        self.dy[name] = path
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        try:
            # Keep the small, bounded archive in memory: no repeated central
            # directory scans per new emoji, nor a persistent Windows file lock.
            if self.zippath.stat().st_size > 64 * MAX_ASSET_BYTES:
                raise ValueError("emoji archive too large")
            self.archive = zipfile.ZipFile(io.BytesIO(self.zippath.read_bytes()))
            for info in self.archive.infolist():
                parts = info.filename.split("/")
                if (len(parts) == 4 and parts[:3] == ["twemoji-17.0.3","assets","72x72"]
                    and EMOJI_NAME.fullmatch(parts[-1]) and 0 < info.file_size <= MAX_ASSET_BYTES):
                    key = parts[-1][:-4]
                    self.members[key] = info.filename
                    self.aliases[self._canonical(key)].add(key)
        except (OSError, zipfile.BadZipFile, ValueError):
            self.archive = None
            self.members.clear()
            self.aliases.clear()

    @staticmethod
    def _canonical(key):
        return tuple(c for c in key.split("-") if c != "fe0f")

    def emoji_key(self, cluster):
        if not emoji_intent(cluster):
            return None
        exact = "-".join(f"{ord(ch):x}" for ch in cluster)
        if exact in self.members:
            return exact
        candidates = self.aliases.get(self._canonical(exact), ())
        return next(iter(candidates)) if len(candidates) == 1 else None

    @lru_cache(maxsize=1024)
    def icon(self, kind, key, size):
        try:
            if kind == "dy":
                p = self.dy.get(key)
                if p is None or p.stat().st_size > MAX_ASSET_BYTES:
                    return None
                return _asset_image(p.read_bytes(), size)
            if kind == "tw" and key in self.members and self.archive:
                return _asset_image(self.archive.read(self.members[key]), size)
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            pass
        return None


@dataclass(frozen=True)
class Unit:
    kind: str
    value: str
    font: str = ""
    size: int = 52


class F1CardRenderer:
    """Renders a single card with precisely the established F1 colors and geometry."""
    def __init__(self, asset_root=None, font_dir=None):
        self.assets = Assets(asset_root)
        fd = Path(font_dir or Path(os.environ["WINDIR"]) / "Fonts")
        self.normal = str(fd / "msyh.ttc")
        self.bold = str(fd / "msyhbd.ttc")
        self.color = str(fd / "seguiemj.ttf")
        candidates = [self.normal,self.bold,self.color] + [str(fd / name) for name in (
            "seguisym.ttf","segoeui.ttf","malgun.ttf","simsun.ttc","simhei.ttf",
            "arial.ttf","arialuni.ttf","msjh.ttc","ebrima.ttf","nirmala.ttf","sylfaen.ttf")]
        candidates += [str(p) for p in sorted((self.assets.root / "fonts").glob("*.ttf"))]
        self.cmaps = {}
        for name in candidates:
            if name in self.cmaps:
                continue
            try:
                with TTFont(name, fontNumber=0, lazy=True) as font:
                    self.cmaps[name] = frozenset((font.getBestCmap() or {}).keys())
            except Exception:
                # an optional unavailable or invalid font is never fatal; base fonts
                # will raise at first use if the Windows installation lacks them.
                continue
        self._font(self.normal, 52)
        self._font(self.bold, 48)

    @lru_cache(maxsize=64)
    def _font(self, name, size):
        return ImageFont.truetype(name, size)

    def _support(self, name, text):
        return name in self.cmaps and all(
            ord(ch) in self.cmaps[name] or ch in "\ufe0e\ufe0f\u200d" for ch in text
        )

    @lru_cache(maxsize=8192)
    def _units(self, cluster, bold):
        size = 48 if bold else 52
        base = self.bold if bold else self.normal
        key = self.assets.emoji_key(cluster)
        if key and self.assets.icon("tw", key, size):
            return (Unit("tw",key,size=size),)
        if emoji_intent(cluster) and self._support(self.color, cluster):
            return (Unit("color",cluster,self.color,size),)
        # Preserve ordinary symbols, including VS15 text forms.
        for name in (base,*self.cmaps):
            if name == self.color:
                continue
            if self._support(name, cluster):
                return (Unit("text",cluster,name,size),)
        # Unsupported pathological clusters: preserve supported characters and
        # show the exact remaining code point, rather than ambiguous tofu or deletion.
        result = []
        for ch in cluster:
            if ch in "\ufe0e\ufe0f\u200d":
                continue
            # a nonstandard combining mark must not suppress its recognized base emoji
            ek = self.assets.emoji_key(ch)
            if ek and self.assets.icon("tw",ek,size):
                result.append(Unit("tw",ek,size=size));continue
            font = next((name for name in (base,*self.cmaps) if name != self.color and self._support(name,ch)),None)
            if font:
                result.append(Unit("text",ch,font,size))
            elif emoji_intent(ch) and self._support(self.color,ch):
                result.append(Unit("color",ch,self.color,size))
            else:
                result.append(Unit("text",f"<U+{ord(ch):04X}>",base,max(24,size//2)))
        return tuple(result)

    def tokenize(self, text, bold=False):
        if bold:
            if blank_nickname(text):
                text = "\u3014\u7a7a\u767d\u6635\u79f0\u3015"
            else:
                text = "".join(" " if c in FILLERS else c for c in text)
        units = []
        for token in PARTS.findall(text):
            size = 48 if bold else 52
            if token in self.assets.dy and self.assets.icon("dy",token,size):
                units.append(Unit("dy",token,size=size));continue
            for cluster in GRAPHEME.findall(token):
                units.extend(self._units(cluster,bold))
        return units

    @staticmethod
    def _runs(units):
        groups=[]
        for unit in units:
            if unit.kind=="text" and groups and groups[-1].kind=="text" and (groups[-1].font,groups[-1].size)==(unit.font,unit.size):
                prev=groups[-1]
                groups[-1]=Unit("text",prev.value+unit.value,prev.font,prev.size)
            else:
                groups.append(unit)
        return groups

    @lru_cache(maxsize=8192)
    def _advance(self, unit):
        if unit.kind in ("dy","tw"):
            return unit.size/S
        return self._font(unit.font,unit.size).getlength(unit.value)/S

    def width(self, units):
        return sum(self._advance(run) for run in self._runs(units))

    def _draw(self, im, units, x, y, bold=False):
        dr = ImageDraw.Draw(im)
        for run in self._runs(units):
            if run.kind in ("dy","tw"):
                icon=self.assets.icon(run.kind,run.value,run.size)
                if icon:
                    im.alpha_composite(icon,(round(x*S+(run.size-icon.width)/2),round(y*S-icon.height/2)))
            else:
                ft=self._font(run.font,run.size)
                options=dict(font=ft,anchor="lm",fill=(155,230,222,255) if bold else (255,255,255,255))
                if run.kind=="color":
                    options["embedded_color"]=True
                else:
                    options.update(stroke_width=1,stroke_fill=(35,42,48,140))
                dr.text((round(x*S),round(y*S)),run.value,**options)
            x+=self._advance(run)

    def card(self, nickname, message):
        nick=self.tokenize(nickname,True)
        suffix=self.tokenize("\uff1a ",True) if nickname else []
        if self.width(nick+suffix)>220:
            ell=self.tokenize("\u2026",True)
            while nick and self.width(nick+ell+suffix)>220:
                nick.pop()
            nick+=ell
        pre=nick+suffix;pw=self.width(pre)
        lines=[[]];truncated=False
        for unit in self.tokenize(message):
            limit=548-pw if len(lines)==1 else 548
            if lines[-1] and self.width(lines[-1]+[unit])>limit:
                if len(lines)>=8:
                    truncated=True;break
                lines.append([])
            lines[-1].append(unit)
        if truncated:
            ell=self.tokenize("\u2026")
            while lines[-1] and self.width(lines[-1]+ell)>548-(pw if len(lines)==1 else 0):
                lines[-1].pop()
            lines[-1]+=ell
        w=math.ceil(max([pw+self.width(lines[0]),0]+[self.width(l) for l in lines[1:]]))+20
        h=46+(len(lines)-1)*32
        im=Image.new("RGBA",(w*S,h*S))
        ImageDraw.Draw(im).rounded_rectangle((0,0,w*S-1,h*S-1),radius=12*S,fill=(36,42,48,84))
        self._draw(im,pre,10,23,True)
        self._draw(im,lines[0],10+pw,23)
        for j,line in enumerate(lines[1:]):
            self._draw(im,line,10,55+j*32)
        return im.resize((w,h),Image.Resampling.LANCZOS)
