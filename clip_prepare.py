"""Prepare precise, review-only subtitle cues from explicit candidates and Qwen alignment."""
import argparse,json,math,re,sys,time,hashlib
from pathlib import Path
from clip_candidates import validate_rows,validate_selection
from subtitle_safety import group_aligned,profile_width,DEFAULT_PROFILE
from asr_profile import stat_identity,require_idle_gpu,require_recorder_idle
from video_geometry import video_size,canvas_for_parts

def prepare_rows(rows,aligned,selected,duration,profile=None,canvas=(720,1280)):
    measure,limit=profile_width(profile or DEFAULT_PROFILE,canvas)
    rows=validate_rows(rows,duration);selected=validate_selection(rows,selected,duration);result=[]
    for c in selected:
        a,b=c["start"],c["end"];cues=[];quality={"coarse_segments":0,"zero_tokens":0,"outside_tokens":0}
        for r in rows[c["first_i"]:c["last_i"]+1]:
            z=aligned.get(r["i"],{})
            if z.get("text")!=r["text"] or z.get("start")!=r["start"] or z.get("end")!=r["end"]:z=dict(r,tokens=[])
            q,qc=group_aligned(z,a,b,measure,limit)
            quality["coarse_segments"]+=int(qc["coarse"]);quality["zero_tokens"]+=qc["zero_tokens"];quality["outside_tokens"]+=qc["outside_tokens"]
            for v in q:
                if cues and v["start"]<cues[-1]["end"]:v=dict(v,start=cues[-1]["end"])
                if round(v["end"]*100)>round(v["start"]*100):cues.append(v)
                elif cues:raise ValueError("overlapping aligned segment has no valid cue duration")
                else:raise ValueError("subtitle timing invalid")
        result.append((dict(c,**quality,subtitle_cues=len(cues),max_width=round(max((measure(v["text"]) for v in cues),default=0),2),publication_status="draft_not_approved"),cues))
    return result

def timecode(seconds):
    ms=max(0,round(seconds*1000));h,ms=divmod(ms,3600000);m,ms=divmod(ms,60000);s,ms=divmod(ms,1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"
def srt_text(cues):
    return "\n\n".join(f"{i}\n{timecode(c['start'])} --> {timecode(c['end'])}\n{c['text'].replace(chr(13),' ').replace(chr(10),' ')}" for i,c in enumerate(cues,1))+"\n"

def normalized(text):
    return "".join(x for x in text if x.isalnum())
def restore_punctuation(text,tokens):
    # Qwen aligns lexical characters. Preserve punctuation/spaces in the supplied transcript.
    if "".join(t["text"] for t in tokens)!=normalized(text):return []
    out=[];pos=0
    for i,t in enumerate(tokens):
        n=len(t["text"]);start=pos;count=0
        while pos<len(text) and count<n:
            if text[pos].isalnum():count+=1
            pos+=1
        if count!=n:return []
        while pos<len(text) and not text[pos].isalnum():pos+=1
        out.append(dict(t,text=text[start:pos]))
    return out if pos==len(text) and "".join(t["text"] for t in out)==text else []

def verify_source(meta):
    p=Path(meta["source"]).resolve(strict=True);identity=stat_identity(p);f=meta.get("fingerprint",{})
    expected=f.get("source")
    if isinstance(expected,dict):
        if expected!=identity:raise ValueError("source changed; new task required")
    elif not isinstance(expected,str) or Path(expected).resolve()!=p or f.get("size")!=identity["size"] or f.get("mtime_ns")!=identity["mtime_ns"]:
        raise ValueError("source fingerprint missing/mismatched")
    return p

def run_alignment(task,rows,selected,model_dir,dependencies,session_db=None):
    require_recorder_idle(session_db)
    require_idle_gpu()
    if dependencies:sys.path.insert(0,str(dependencies.resolve(strict=True)))
    import torch,soundfile as sf
    from qwen_asr import Qwen3ForcedAligner
    if not torch.cuda.is_available():raise RuntimeError("CUDA missing")
    wav,sr=sf.read(task/"full_audio.wav",dtype="float32")
    if sr!=16000 or wav.ndim!=1:raise ValueError("expected 16kHz mono ASR audio")
    model=Qwen3ForcedAligner.from_pretrained(str(model_dir.resolve(strict=True)),dtype=torch.bfloat16,device_map="cuda:0",attn_implementation="sdpa")
    used=sorted({i for c in selected for i in range(c["first_i"],c["last_i"]+1)})
    out={}
    for i in used:
        require_recorder_idle(session_db)
        r=rows[i];tx=normalized(r["text"]);tokens=[]
        if tx:
            try:
                a,b=round(r["start"]*sr),round(r["end"]*sr)
                for v in model.align(audio=(wav[a:b],sr),text=tx,language="Chinese")[0]:
                    tokens.append(dict(text=v.text,start=float(v.start_time),end=float(v.end_time)))
                tokens=restore_punctuation(r["text"],tokens)
            except Exception:
                tokens=[]
        out[i]=dict(r,tokens=tokens)
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--task",type=Path,required=True);p.add_argument("--selection",type=Path,required=True)
    p.add_argument("--config",type=Path);p.add_argument("--session-db",type=Path);p.add_argument("--model-dir",type=Path);p.add_argument("--dependencies",type=Path);p.add_argument("--coarse",action="store_true")
    a=p.parse_args();task=a.task.resolve();meta=json.loads((task/"source.json").read_text(encoding="utf8"));verify_source(meta)
    duration=float(meta["probe"]["format"]["duration"]);rows=validate_rows(json.loads((task/"transcript.json").read_text(encoding="utf8")),duration)
    selected=validate_selection(rows,json.loads(a.selection.read_text(encoding="utf-8-sig")),duration)
    if not selected:raise SystemExit("No explicitly selected candidates")
    dest=task/"alignment_prepared.json";out=task/"selected_subtitles"
    if dest.exists() or out.exists():raise SystemExit("Preparation exists; create a new task/version")
    if a.coarse:aligned={}
    elif a.model_dir:aligned=run_alignment(task,rows,selected,a.model_dir,a.dependencies,a.session_db)
    else:p.error("explicit --model-dir or --coarse required")
    profile=json.loads(a.config.read_text(encoding="utf8"))["subtitle"] if a.config else DEFAULT_PROFILE
    canvas=canvas_for_parts([video_size(meta["probe"])]) if meta["probe"].get("streams") else (720,1280)
    results=prepare_rows(rows,aligned,selected,duration,profile,canvas);out.mkdir();report=[]
    for c,cues in results:
        f=out/(c["id"]+".srt")
        with f.open("x",encoding="utf8") as fp:fp.write(srt_text(cues))
        report.append(dict(c,subtitle=str(f),subtitle_sha256=hashlib.sha256(f.read_bytes()).hexdigest()))
    with dest.open("x",encoding="utf8") as f:json.dump({"mode":"coarse" if a.coarse else "qwen3","source_identity":stat_identity(meta["source"]),"clips":report},f,ensure_ascii=False,indent=2)
    print(f"{len(report)} review drafts prepared; no upload")
if __name__=="__main__":main()
