"""Optional private post-recording clip queue; no uploader, defaults to no allowed rooms."""
import argparse,datetime,json,sqlite3,subprocess,sys,time,uuid,msvcrt,os
from pathlib import Path
from contextlib import closing,contextmanager
from asr_profile import require_idle_gpu
from content_catalog import safe_path
TZ=datetime.timezone(datetime.timedelta(hours=8))
def atomic(p,value):
    p=Path(p);tmp=p.with_name(p.name+"."+uuid.uuid4().hex+".tmp")
    with tmp.open("x",encoding="utf8") as f:json.dump(value,f,ensure_ascii=False,indent=2)
    tmp.replace(p)
def ro(p):
    c=sqlite3.connect(Path(p).resolve().as_uri()+"?mode=ro",uri=True,timeout=5);c.row_factory=sqlite3.Row;return c
def recording_active(profile):
    with closing(ro(profile["session_db"])) as db:
        return db.execute("select 1 from live_sessions where end_time is null limit 1").fetchone() is not None
def check_config(profile):
    roots=[Path(p).resolve(strict=True) for p in profile["recording_roots"]]
    root=Path(profile["work_root"]).resolve(strict=True)
    if not root.is_dir() or any(not r.is_dir() or root==r or root.is_relative_to(r) for r in roots):raise ValueError("work root must be separate from recording roots")
    allowed={}
    for r in profile.get("allowed_rooms",[]):
        id0=str(uuid.UUID(r["streamer_id"]))
        if id0 in allowed or type(r["since_ms"]) is not int or r["since_ms"]<0:raise ValueError("invalid or duplicate room allowlist")
        allowed[id0]=r
    return root,roots,allowed
def discover(profile):
    root,roots,allowed=check_config(profile)
    if not allowed:return []
    with closing(ro(profile["session_db"])) as db:
        records={x["id"]:dict(x) for x in db.execute("select id,streamer_id,start_time,end_time,streamer_name from live_sessions where end_time is not null") if x["streamer_id"] in allowed and x["start_time"]>=allowed[x["streamer_id"]]["since_ms"]}
    new=[]
    with closing(ro(profile["recording_ledger"])) as db:
        for row in db.execute("select sid,status,path,title,bv from sessions where status in ('ready','submitted')"):
            if row["sid"] not in records:continue
            sid=str(uuid.UUID(row["sid"]));r=records[sid]
            f=safe_path(row["path"],roots)
            if not f or not f.name.endswith("_full_H264_CRF15_chat_F1.mp4"):continue
            pre=f.name.removesuffix("_full_H264_CRF15_chat_F1.mp4");src=safe_path(f.with_name(pre+"_full_H264_CRF15_SYNC.mp4"),roots);tl=safe_path(f.with_name(pre+"_chat_F1_timeline.json"),roots)
            if not src or not tl:continue
            x=json.loads(tl.read_text(encoding="utf8"))
            if x.get("session")!=sid or x.get("source")!=src.name:continue
            date=datetime.datetime.fromtimestamp(r["start_time"]/1000,TZ).strftime("%Y%m%d")
            task=root/("clip_"+date+"_"+sid)
            if task.exists():continue
            task.mkdir()
            audio=safe_path(f.with_name(pre+"_audio_preprocessed.m4a"),roots)
            atomic(task/"job.json",dict(sid=sid,streamer_id=r["streamer_id"],source=str(src),f1=str(f),timeline=str(tl),audio=str(audio) if audio else None,title=row["title"] or r["streamer_name"] or "Recording",bv=row["bv"] or "",prefix=allowed[r["streamer_id"]].get("prefix","")))
            new.append(task)
    return new
@contextmanager
def gate(root):
    with (root/".clip-queue.lock").open("a+b") as h:
        h.seek(0)
        try:msvcrt.locking(h.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise RuntimeError("clip queue already active")
        try:yield
        finally:h.seek(0);msvcrt.locking(h.fileno(),msvcrt.LK_UNLCK,1)
class DeferredGPU(RuntimeError):pass

def stage_process(profile,name,scripts,args):
    # Native wheels may require distinct Python ABIs; keep DLL and module search paths process-local.
    options=profile.get("stage_runtimes",{}).get(name,{})
    executable=sys.executable
    if "python" in options:
        p=Path(options["python"]).resolve(strict=True)
        if not p.is_file():raise ValueError("stage python must be a file")
        executable=p
    env=os.environ.copy()
    def folders(key):
        paths=[Path(p).resolve(strict=True) for p in options.get(key,[])]
        if any(not p.is_dir() for p in paths):raise ValueError("stage search paths must be directories")
        return [str(p) for p in paths]
    if "prepend_path" in options:
        env["PATH"]=os.pathsep.join(folders("prepend_path")+[env.get("PATH","")])
    if "pythonpath" in options:
        env["PYTHONPATH"]=os.pathsep.join(folders("pythonpath"))
    return [executable,"-X","utf8",str(scripts/name),*map(str,args)],env

def run_once(profile):
    root,roots,allowed=check_config(profile);scripts=Path(__file__).resolve().parent
    with gate(root):
        added=discover(profile)
        if recording_active(profile):return {"new":len(added),"state":"deferred_recording"}
        for task in sorted(root.iterdir()):
            jf=task/"job.json"
            if not jf.is_file() or not task.resolve().is_relative_to(root) or (task/"queue_blocked.json").exists():continue
            j=json.loads(jf.read_text(encoding="utf8"))
            if j.get("streamer_id") not in allowed:continue
            if not all(safe_path(j.get(k),roots) for k in ("source","f1","timeline")):continue
            if (task/"clip_results.json").exists():continue
            if (task/"candidates.json").exists() and not (task/"semantic_selection.json").is_file():continue
            def call(name,args):
                if recording_active(profile):raise RuntimeError("recording resumed; defer next stage")
                uses_gpu=(name=="clip_prepare.py" or name=="clip_asr.py" and profile.get("provider","cuda")=="cuda" or name=="clip_render.py" and profile.get("render_encoder","gpu")=="gpu")
                if uses_gpu:
                    try:require_idle_gpu()
                    except RuntimeError as exc:raise DeferredGPU(str(exc)) from exc
                cmd,env=stage_process(profile,name,scripts,args)
                subprocess.run(cmd,check=True,cwd=scripts,env=env)
            try:
                if not (task/"transcript.json").is_file():
                    args=["--source",j["source"],"--task",task,"--session-id",j["sid"],"--title",j["title"],"--bv",j["bv"],"--model-dir",profile["asr_model_dir"],"--vad-model",profile["vad_model"],"--provider",profile.get("provider","cuda"),"--session-db",profile["session_db"]]
                    if profile.get("asr_dependencies"):args+=["--dependencies",profile["asr_dependencies"]]
                    if j.get("audio") and safe_path(j["audio"],roots):args+=["--audio",j["audio"]]
                    call("clip_asr.py",args)
                if not (task/"candidates.json").is_file():
                    call("clip_candidates.py",["--task",task,"--min-score",profile.get("candidate_min_score",.9)])
                selection=task/"semantic_selection.json"
                if not selection.is_file():return {"new":len(added),"state":"awaiting_semantic_review","task":task.name}
                if not (task/"alignment_prepared.json").is_file():
                    selected=json.loads(selection.read_text(encoding="utf8"))
                    prefix=j.get("prefix","")
                    for x in selected:
                        if prefix and not x["title"].startswith(prefix):x["title"]=prefix+x["title"]
                    final=task/"render_selection.json";atomic(final,selected)
                    args=["--task",task,"--selection",final,"--model-dir",profile["align_model_dir"],"--session-db",profile["session_db"],"--config",profile["render_profile"]]
                    if profile.get("align_dependencies"):args+=["--dependencies",profile["align_dependencies"]]
                    call("clip_prepare.py",args)
                call("clip_render.py",["--task",task,"--config",profile["render_profile"],"--f1-source",j["f1"],"--f1-timeline",j["timeline"],"--label",j["title"],"--encoder",profile.get("render_encoder","gpu"),"--session-db",profile["session_db"]])
                return {"new":len(added),"state":"draft_ready","task":task.name}
            except DeferredGPU:return {"new":len(added),"state":"deferred_gpu","task":task.name}
            except (ValueError,RuntimeError,subprocess.SubprocessError,OSError) as e:
                if recording_active(profile) and not any((task/x).exists() for x in ("selected_subtitles","clips","short_subtitles")):
                    return {"state":"deferred_recording","task":task.name}
                # Avoid repeated failing runs and never discard partial artifacts.
                atomic(task/"queue_blocked.json",{"error_type":type(e).__name__,"checked":time.time()})
                return {"state":"needs_attention","task":task.name,"error_type":type(e).__name__}
        return {"new":len(added),"state":"idle"}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--profile",type=Path,required=True);p.add_argument("--discover-only",action="store_true");p.add_argument("--watch-seconds",type=int,default=0);a=p.parse_args();cfg=json.loads(a.profile.read_text(encoding="utf8"))
    if a.discover_only:print(json.dumps({"new":len(discover(cfg))}));return
    if a.watch_seconds and a.watch_seconds<60:p.error("watch interval >= 60")
    while True:
        print(json.dumps(run_once(cfg),ensure_ascii=False),flush=True)
        if not a.watch_seconds:return
        time.sleep(a.watch_seconds)
if __name__=="__main__":main()
