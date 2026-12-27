"""Render private mobile-only review drafts; no publication code or account access."""
import argparse,json,math,re,subprocess,sys,hashlib
from pathlib import Path
from asr_profile import stat_identity,require_idle_gpu,require_recorder_idle
from clip_prepare import verify_source
from subtitle_safety import profile_width
from video_geometry import video_size,canvas_for_parts
CID=re.compile(r"clip\d+\Z")
def read_srt(s):
    def value(v):
        m=re.fullmatch(r"(\d{2,}):(\d{2}):(\d{2}),(\d{3})",v.strip())
        if not m:raise ValueError("invalid SRT time")
        h,mn,sec,ms=map(int,m.groups())
        if mn>=60 or sec>=60:raise ValueError("invalid SRT time")
        return h*3600+mn*60+sec+ms/1000
    result=[];end=0.
    for block in re.split(r"\n\s*\n",s.strip()):
        parts=block.splitlines()
        if len(parts)<3:raise ValueError("invalid SRT cue")
        a,b=map(value,parts[1].split("-->"))
        if not 0<=a<b or a<end-.001:raise ValueError("invalid SRT ordering")
        result.append((a,b,"\n".join(parts[2:])));end=b
    return result
def ass_time(v):
    n=max(0,round(v*100));h,n=divmod(n,360000);m,n=divmod(n,6000);s,n=divmod(n,100)
    return f"{h}:{m:02}:{s:02}.{n:02}"
def ass_text(cues,cfg,mobile,canvas=(720,1280)):
    play_res_x=max(1,round(1280*canvas[0]/canvas[1]))
    profile=cfg["mobile_safe_v2"] if mobile else {}
    size=profile.get("font_size",cfg["font_size"]);scale=profile.get("scale_x",100);left=profile.get("margin_l",30);right=profile.get("margin_r",30);bottom=profile.get("margin_v",cfg["bottom_margin"])
    vals=[size,scale,left,right,bottom,cfg["outline"]]
    if not all(isinstance(v,(int,float)) and math.isfinite(v) and 0<=v<=1280 for v in vals):raise ValueError("invalid subtitle profile")
    font=cfg["font"]
    if not isinstance(font,str) or "," in font or "\n" in font:raise ValueError("invalid font")
    h=f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_res_x}
PlayResY: 1280
WrapStyle: 0
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Base,{font},{size},&H00FFFFFF,&H000000FF,&H001B1715,&H50000000,-1,0,0,0,{scale},100,0,0,1,{cfg['outline']},0.6,2,{left},{right},{bottom},1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    for a,b,t in cues:
        # ASS override directives are never accepted from transcript content.
        t=t.replace("\\","＼").replace("{","｛").replace("}","｝").replace("\n",r"\N")
        h+=f"Dialogue: 0,{ass_time(a)},{ass_time(b)},Base,,0,0,0,,{t}\n"
    return h
def run(args,cwd=None):
    subprocess.run([str(x) for x in args],cwd=cwd,check=True)
def probe(p):
    return json.loads(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration:stream=codec_type,codec_name,width,height","-of","json",str(p)],text=True,encoding="utf8"))
def media_seconds(p):
    v=probe(p);k={s["codec_type"] for s in v["streams"]}
    if not {"video","audio"}.issubset(k):raise ValueError("video/audio streams required")
    return float(v["format"]["duration"])
def audio_hash(p):
    return subprocess.check_output(["ffmpeg","-v","error","-i",str(p),"-map","0:a:0","-c:a","copy","-f","hash","-hash","sha256","-"],text=True,encoding="utf8").strip()
def output_json(path,obj):
    with path.open("x",encoding="utf8") as f:json.dump(obj,f,ensure_ascii=False,indent=2)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--task",type=Path,required=True);p.add_argument("--config",type=Path,required=True);p.add_argument("--f1-source",type=Path);p.add_argument("--f1-timeline",type=Path);p.add_argument("--label",required=True);p.add_argument("--session-db",type=Path);p.add_argument("--encoder",choices=["cpu","gpu"],default="cpu")
    a=p.parse_args();task=a.task.resolve();cfg=json.loads(a.config.read_text(encoding="utf8"));meta=json.loads((task/"source.json").read_text(encoding="utf8"));source=verify_source(meta);prepared=json.loads((task/"alignment_prepared.json").read_text(encoding="utf8"))
    if prepared["source_identity"]!=stat_identity(source):raise ValueError("alignment does not match original source")
    current=source
    if a.f1_source:
        if not a.f1_timeline:raise ValueError("F1 timeline receipt required")
        tl=json.loads(a.f1_timeline.read_text(encoding="utf8"))
        if tl.get("session")!=meta.get("sid") or tl.get("source")!=source.name:raise ValueError("F1 source mismatch")
        current=a.f1_source.resolve(strict=True)
        if abs(media_seconds(current)-media_seconds(source))>.3:raise ValueError("F1 duration mismatch")
    source_dimensions=video_size(probe(source))
    current_dimensions=video_size(probe(current))
    if current_dimensions!=source_dimensions:raise ValueError("F1 video dimensions mismatch")
    width,height=canvas_for_parts([current_dimensions])
    render_identity=stat_identity(current)
    require_recorder_idle(a.session_db)
    if a.encoder=="gpu":require_idle_gpu()
    enc=["-c:v","h264_nvenc","-preset","p5","-cq","18","-b:v","0"] if a.encoder=="gpu" else ["-c:v","libx264","-preset","veryfast","-crf","20","-threads","2"]
    std=task/"short_subtitles";mobile=task/"short_subtitles_mobile_v2";plain=task/"clips"
    if any(q.exists() for q in (std,mobile,plain,task/"clip_results.json")):raise SystemExit("Render outputs already exist; use a new task/version")
    measure,limit=profile_width(cfg["subtitle"],(width,height))
    # Preflight all cues before any output is created; even legacy prepared files
    # must fit the actual render canvas and configured font.
    for c in prepared["clips"]:
        if not CID.fullmatch(c["id"]):raise ValueError("invalid clip id")
        srt=task/"selected_subtitles"/(c["id"]+".srt")
        if hashlib.sha256(srt.read_bytes()).hexdigest()!=c.get("subtitle_sha256"):raise ValueError("subtitle changed; prepare a new version")
        if any(measure(t)>limit for _,_,t in read_srt(srt.read_text(encoding="utf8"))):
            raise ValueError("subtitle exceeds mobile safe width; prepare a new aligned version")
    for q in (std,mobile,plain):q.mkdir()
    results=[];mobiles=[];drafts=[]
    for c in prepared["clips"]:
        require_recorder_idle(a.session_db)
        cid=c["id"]
        if not CID.fullmatch(cid):raise ValueError("invalid clip id")
        srt=task/"selected_subtitles"/(cid+".srt")
        if hashlib.sha256(srt.read_bytes()).hexdigest()!=c.get("subtitle_sha256"):raise ValueError("subtitle changed; prepare a new version")
        cues=read_srt(srt.read_text(encoding="utf8"));duration=c["duration"]
        if not math.isfinite(duration) or duration<=0 or c["start"]<0 or cues[-1][1]>duration+.003:raise ValueError("invalid clip/cues")
        src=plain/(cid+".mp4")
        run(["ffmpeg","-hide_banner","-loglevel","error","-n","-ss",f"{c['start']:.3f}","-i",current,"-t",f"{duration:.3f}","-map","0:v:0","-map","0:a:0","-vf",f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1",*enc,"-c:a","aac","-b:a","128k","-movflags","+faststart",src])
        if video_size(probe(src))!=(width,height):raise ValueError("clip dimensions mismatch")
        audio=audio_hash(src)
        for target,is_mobile in ((mobile,True),):
            ass=target/(cid+".ass")
            ass.write_text(ass_text(cues,cfg["subtitle"],is_mobile,(width,height)),encoding="utf-8-sig")
            dest=target/(cid+("_mobile.mp4" if is_mobile else ".mp4"))
            run(["ffmpeg","-hide_banner","-loglevel","error","-n","-i",src,"-map","0:v:0","-map","0:a:0","-vf",f"ass={target.name}/{cid}.ass",*enc,"-c:a","copy","-movflags","+faststart",dest],cwd=task)
            if video_size(probe(dest))!=(width,height) or abs(media_seconds(dest)-duration)>.30 or audio_hash(dest)!=audio:raise ValueError("draft duration or audio mismatch")
            target.joinpath(cid+".srt").write_text(srt.read_text(encoding="utf8"),encoding="utf8")
        results.append(dict(c,video_dimensions=[width,height],output=str(mobile/(cid+"_mobile.mp4")),source=meta.get("title",""),source_bv=meta.get("bv","")))
        mobiles.append(dict(id=cid,file=str(mobile/(cid+"_mobile.mp4")),duration=duration,audio_identical=True,cues_identical=True))
        drafts.append(dict(id=cid,title=c.get("title",""),description=c.get("summary",""),tags=c.get("tags",[]),duration=duration,source_start=c["start"],source_end=c["end"],video=str(mobile/(cid+"_mobile.mp4")),video_kind="mobile-v2",cover=str(std/(cid+"_cover.jpg")),vertical_cover=str(std/(cid+"_cover_9x16.jpg")),publication_status="draft_not_approved"))
    scripts=Path(__file__).resolve().parent
    run([sys.executable,"-X","utf8",scripts/"clip_cover_standard.py","--task",task,"--config",a.config.resolve(),"--label",a.label,"--output",std])
    run([sys.executable,"-X","utf8",scripts/"clip_cover_mobile.py","--task",task,"--config",a.config.resolve(),"--label",a.label,"--output",mobile/"platform_covers"])
    if stat_identity(current)!=render_identity or stat_identity(source)!=prepared["source_identity"]:raise ValueError("source changed while rendering")
    # Commit manifests only after actual output files, duration and covers exist.
    output_json(task/"clip_results.json",results);output_json(mobile/"render_results.json",mobiles);output_json(task/"投稿资料.json",drafts)
    print(f"{len(drafts)} private review drafts verified; no upload")
if __name__=="__main__":main()
