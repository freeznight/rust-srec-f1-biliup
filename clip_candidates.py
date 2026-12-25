"""Candidate windows and subtitle timing QA. No semantic/publication claims."""
import argparse,json,math,re
from pathlib import Path
CID=re.compile(r"clip\d+\Z")
def validate_rows(rows,duration):
    if not math.isfinite(duration) or duration<=0 or not isinstance(rows,list):raise ValueError("invalid duration/transcript")
    out=[];end=0.
    for i,r in enumerate(rows):
        if not isinstance(r,dict) or type(r.get("i")) is not int or r["i"]!=i or not isinstance(r.get("text"),str):raise ValueError("inconsistent transcript indices")
        a,b=float(r["start"]),float(r["end"])
        if not math.isfinite(a) or not math.isfinite(b) or not 0<=a<b<=duration+.001 or a<end-.001:raise ValueError("invalid transcript interval")
        out.append(dict(r,start=max(a,end),end=b));end=b
    return out
def propose(rows,duration,min_seconds=30,max_seconds=120,target_seconds=60,min_score=.9):
    rows=validate_rows(rows,duration)
    if not 0<min_seconds<=target_seconds<=max_seconds or not 0<=min_score<=1:raise ValueError("invalid candidate profile")
    candidates=[]
    # Consider every contiguous window, bounded by dialogue gaps and max duration.
    # This is a density/boundary prefilter; semantic value must be reviewed separately.
    for i,first in enumerate(rows):
        if not first["text"].strip():continue
        speech=0.;chars=0
        for j in range(i,len(rows)):
            row=rows[j]
            if j>i and row["start"]-rows[j-1]["end"]>12:break
            length=row["end"]-first["start"]
            if length>max_seconds:break
            if row["text"].strip():
                speech+=row["end"]-row["start"];chars+=len(row["text"].strip())
            if length<min_seconds or not row["text"].strip():continue
            ratio=speech/length
            if ratio<.45 or chars<20:continue
            before=first["start"]-(rows[i-1]["end"] if i else 0)
            after=(rows[j+1]["start"] if j+1<len(rows) else duration)-row["end"]
            boundary=min(1,max(0,before+after)/1.5)
            score=.45*ratio+.20*min(1,chars/(length*2))+.25*max(0,1-abs(length-target_seconds)/max_seconds)+.10*boundary
            if score>=min_score:candidates.append((score,i,j,length,ratio))
    selected=[];occupied=set();seen=set()
    for score,i,j,length,ratio in sorted(candidates,key=lambda t:(-t[0],t[1],t[2])):
        if any(n in occupied for n in range(i,j+1)):continue
        normalized=re.sub(r"\W+","","".join(r["text"].lower() for r in rows[i:j+1]))
        if normalized in seen:continue
        seen.add(normalized);occupied.update(range(i,j+1))
        selected.append(dict(first_i=i,last_i=j,start=rows[i]["start"],end=rows[j]["end"],duration=length,score=round(score,3),reason=f"speech coverage {ratio:.2f}; bounded dialogue window; semantic review required",needs_review=True))
    selected.sort(key=lambda x:x["start"])
    for n,c in enumerate(selected,1):
        c.update(id=f"clip{n:02d}",title=f"候选片段 {n:02d}",summary="",tags=[])
    return selected
def validate_selection(rows,selected,duration):
    rows=validate_rows(rows,duration);ids=set();out=[]
    if not isinstance(selected,list):raise ValueError("invalid selection")
    for item in selected:
        i,j=item.get("first_i"),item.get("last_i");cid=item.get("id")
        if not isinstance(cid,str) or not CID.fullmatch(cid) or cid in ids or type(i) is not int or type(j) is not int or not 0<=i<=j<len(rows):raise ValueError("invalid selection")
        if not isinstance(item.get("title"),str) or not 1<=len(item["title"].strip())<=80:raise ValueError("invalid draft title")
        ids.add(cid)
        a=max(0,rows[i]["start"]-.3);b=min(duration,rows[j]["end"]+.4)
        if b<=a:raise ValueError("empty selection")
        out.append(dict(item,start=a,end=b,duration=b-a,needs_review=True))
    return out
def build_cues(row,lo,hi,max_chars=18):
    text=row["text"];base=float(row["start"]);end=float(row["end"]);dt=end-base
    tokens=row.get("tokens",[])
    quality={"zero_tokens":0,"outside_tokens":0,"coarse":False}
    def coarse():
        quality["coarse"]=True
        a,b=max(lo,base),min(hi,end)
        return ([dict(start=a-lo,end=b-lo,text=text)] if text and b>a else []),quality
    if not text:return [],quality
    if not isinstance(tokens,list) or not tokens or any(not isinstance(x,dict) or not isinstance(x.get("text"),str) for x in tokens) or "".join(t["text"] for t in tokens)!=text:return coarse()
    good=[]
    for t in tokens:
        try:a,b=float(t["start"]),float(t["end"])
        except (TypeError,ValueError,KeyError):return coarse()
        if not math.isfinite(a) or not math.isfinite(b) or a<0 or b>dt+.001 or b<a:
            quality["outside_tokens"]+=1;return coarse()
        if a==b:quality["zero_tokens"]+=1
        else:good.append((a,b))
    if not good:return coarse()
    # Keep zero-time token text with neighbouring valid spans, never invent times.
    groups=[];group=[]
    for t in tokens:
        group.append(t)
        if sum(len(x["text"]) for x in group)>=max_chars and any(float(x["end"])>float(x["start"]) for x in group):
            groups.append(group);group=[]
    if group:
        if groups and not any(float(x["end"])>float(x["start"]) for x in group):groups[-1]+=group
        else:groups.append(group)
    out=[]
    for g in groups:
        valid=[t for t in g if float(t["end"])>float(t["start"])]
        if not valid:return coarse()
        a=max(lo,base+min(float(t["start"]) for t in valid));b=min(hi,base+max(float(t["end"]) for t in valid))
        if out:a=max(a,out[-1]["end"]+lo)
        tx="".join(t["text"] for t in g)
        if b<=a:return coarse()
        out.append(dict(start=a-lo,end=b-lo,text=tx))
    return out,quality
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--task",type=Path,required=True);p.add_argument("--min-seconds",type=float,default=30);p.add_argument("--max-seconds",type=float,default=120);p.add_argument("--target-seconds",type=float,default=60);p.add_argument("--min-score",type=float,default=.9);a=p.parse_args()
    task=a.task.resolve();meta=json.loads((task/"source.json").read_text(encoding="utf8"));rows=json.loads((task/"transcript.json").read_text(encoding="utf8"));duration=float(meta["probe"]["format"]["duration"])
    out=task/"candidates.json"
    if out.exists():raise SystemExit("Candidates exist; refusing to overwrite reviewed metadata")
    candidates=propose(rows,duration,a.min_seconds,a.max_seconds,a.target_seconds,a.min_score)
    with out.open("x",encoding="utf8") as f:json.dump(candidates,f,ensure_ascii=False,indent=2)
    print(f"{len(candidates)} provisional candidate windows; semantic review required")
if __name__=="__main__":main()
