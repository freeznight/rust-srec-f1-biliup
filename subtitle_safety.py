"""Measured mobile subtitle grouping; timing comes only from ASR/alignment."""
import math
import os
from functools import lru_cache
from pathlib import Path
from PIL import ImageFont
import jieba

BAD_START = "，。！？；：、）】》〉”’％…,.!?;:)]}"
BAD_END = "（【《〈“‘([{"
CLAUSE_END = "，。！？；：、,.!?;:"
DEFAULT_PROFILE = {"font":"Microsoft YaHei Bold","font_size":43,"outline":3.2,
    "mobile_safe_v2":{"font_size":42,"scale_x":94,"margin_l":35,"margin_r":85}}

@lru_cache(maxsize=16)
def _font(size):
    path=Path(os.environ.get("WINDIR",r"C:\Windows"))/"Fonts"/"msyhbd.ttc"
    return ImageFont.truetype(str(path),size)

def profile_width(cfg, canvas=(720,1280)):
    """Return a conservative measured width and available ASS reference pixels."""
    p=cfg["mobile_safe_v2"]
    size=float(p.get("font_size",cfg["font_size"])); scale=float(p.get("scale_x",100))
    outline=float(cfg["outline"]);left=float(p.get("margin_l",30));right=float(p.get("margin_r",30))
    if cfg["font"]!="Microsoft YaHei Bold":
        raise ValueError("width-safe profile requires Microsoft YaHei Bold")
    if not all(math.isfinite(x) for x in (size,scale,outline,left,right)) or not (0<size<=1280 and 0<scale<=1280 and 0<=outline<=1280 and 0<=left<=1280 and 0<=right<=1280):
        raise ValueError("invalid subtitle width profile")
    limit=min(565,round(1280*canvas[0]/canvas[1])-left-right)
    if limit<=0:raise ValueError("no usable subtitle width")
    font=_font(math.ceil(size))
    def measure(text):
        if "\n" in text or "\r" in text:raise ValueError("unexpected multiline subtitle")
        text=text.translate({92:0xff3c,123:0xff5b,125:0xff5d})  # literal ASS replacements
        x0,_,x1,_=font.getbbox(text)
        return max(font.getlength(text),x1-min(0,x0))*scale/100+2*math.ceil(outline)
    return measure,limit

def _word(ch):return ch.isascii() and ch.isalnum()
def group_aligned(row,lo,hi,measure,limit):
    text=row["text"];base=float(row["start"]);end=float(row["end"]);dt=end-base
    q={"coarse":False,"zero_tokens":0,"outside_tokens":0}
    if not text:return [],q
    def coarse():
        q["coarse"]=True
        if measure(text)>limit:raise ValueError("long subtitle requires valid token alignment")
        a,b=max(lo,base),min(hi,end)
        if b<=a:raise ValueError("subtitle outside clip")
        return [dict(start=a-lo,end=b-lo,text=text)],q
    tokens=row.get("tokens",[])
    if not isinstance(tokens,list) or not tokens or any(not isinstance(t,dict) or not isinstance(t.get("text"),str) or not t["text"] for t in tokens) or "".join(t["text"] for t in tokens)!=text:
        return coarse()
    spans=[]
    for t in tokens:
        try:a,b=float(t["start"]),float(t["end"])
        except (KeyError,TypeError,ValueError):return coarse()
        if not math.isfinite(a) or not math.isfinite(b) or not 0<=a<=b<=dt+.005:
            q["outside_tokens"]+=1;return coarse()
        if a==b:q["zero_tokens"]+=1
        spans.append((t["text"],a,b))
    if not any(b>a for _,a,b in spans):return coarse()
    bounds={0};pos=0
    for word in jieba.cut(text,HMM=False):
        pos+=len(word);bounds.add(pos)
    n=len(spans);off=[0]
    for t,_,_ in spans:off.append(off[-1]+len(t))
    dp=[None]*(n+1);dp[n]=(0,[])
    for i in range(n-1,-1,-1):
        for j in range(i+1,n+1):
            part=text[off[i]:off[j]];w=measure(part)
            if w>limit:break
            if dp[j] is None or not part.strip():continue
            if i and part[0] in BAD_START:continue
            if j<n and (part[-1] in BAD_END or text[off[j]] in BAD_START or (_word(part[-1]) and _word(text[off[j]]))):continue
            valid=[(a,b) for _,a,b in spans[i:j] if b>a]
            if not valid:continue
            a=max(lo,base+min(x[0] for x in valid))-lo;b=min(hi,base+max(x[1] for x in valid))-lo
            if round(b*100)<=round(a*100) or (dp[j][1] and b>dp[j][1][0]["start"]+.001):continue
            cost=9+(limit-w)/limit*2+(7 if j<n and off[j] not in bounds else 0)-(4 if j<n and part[-1] in CLAUSE_END else 0)+(6 if j<n and w<150 else 0)
            score=cost+dp[j][0]
            if dp[i] is None or score<dp[i][0]:
                dp[i]=(score,[dict(start=a,end=b,text=part)]+dp[j][1])
    if dp[0] is None:return coarse()
    cues=dp[0][1]
    if "".join(x["text"] for x in cues)!=text or any(measure(x["text"])>limit for x in cues):
        raise ValueError("unsafe subtitle grouping")
    return cues,q
