"""Import local recorder and legacy clip manifests without changing them."""
import json,math,re,sqlite3,datetime,uuid
from pathlib import Path
from contextlib import closing
BATCH=re.compile(r"(?:clip|publish)_\d{8}(?:_[A-Za-z0-9-]+)?\Z")
CID=re.compile(r"clip\d+\Z")
BV=re.compile(r"BV[A-Za-z0-9]{10}\Z")
TZ=datetime.timezone(datetime.timedelta(hours=8))
def read_file(p,default):
    if not p.is_file():return default
    if p.stat().st_size>5_000_000:raise ValueError("manifest too large")
    x=json.loads(p.read_text(encoding="utf-8-sig"))
    if not isinstance(x,type(default)):raise ValueError("invalid manifest structure")
    return x
def keyed(rows):return {r["id"]:r for r in rows if isinstance(r,dict) and isinstance(r.get("id"),str) and CID.fullmatch(r["id"])}
def txt(v):return v if isinstance(v,str) else ""
def num(v):
    try:
        f=float(v);return f if math.isfinite(f) and f>=0 else None
    except (TypeError,ValueError):return None
def uuidstr(v):
    try:return str(uuid.UUID(v))
    except (TypeError,ValueError,AttributeError):return None
def stamp(ms):
    try:return datetime.datetime.fromtimestamp(ms/1000,TZ).strftime("%Y-%m-%d")
    except (ValueError,TypeError,OverflowError,OSError):return None
def ro(p):return sqlite3.connect(Path(p).resolve().as_uri()+"?mode=ro",uri=True,timeout=5)
def pick(*vs):return next((v for v in vs if isinstance(v,str) and v),None)
def import_sessions(cat,ledger,source):
    n=0
    if source and Path(source).is_file():
        with closing(ro(source)) as c:
            c.row_factory=sqlite3.Row
            for r in c.execute("select id,streamer_name,start_time,end_time from live_sessions"):
                id0=uuidstr(r["id"])
                if id0:
                    cat.put_session(dict(id=id0,streamer=r["streamer_name"],start_ms=r["start_time"],day=stamp(r["start_time"]),status="unlisted" if r["end_time"] is not None else "recording"));n+=1
    if ledger and Path(ledger).is_file():
        with closing(ro(ledger)) as c:
            c.row_factory=sqlite3.Row
            fields={x[1] for x in c.execute("pragma table_info(sessions)")};keys=[k for k in ("sid","title","status","start_ms","bv","path") if k in fields]
            if "sid" not in keys:raise ValueError("unexpected recorder ledger schema")
            for r in c.execute("select "+",".join(keys)+" from sessions"):
                x=dict(r);id0=uuidstr(x.pop("sid"))
                if id0:cat.put_session(dict(x,id=id0,day=stamp(x.get("start_ms"))));n+=1
    return n
def mobile_status(raw,remote):
    if "qr_verification" in raw:return "verification_required"
    if "cover_unverified" in raw:return "cover_unverified"
    if remote and raw=="creator_work_verified":return "creator_verified"
    if remote and raw.startswith("remote_work_exists"):return "remote_exists"
    if raw in ("sending","uploading"):return "sending"
    if "blocked" in raw:return "blocked"
    if "failed" in raw:return "failed"
    return "needs_review"
def import_batch(cat,folder):
    def read(p,default):
        if not p.resolve().is_relative_to(folder.resolve()):raise ValueError("manifest outside batch")
        return read_file(p,default)
    source=read(folder/"source.json",{});session=uuidstr(source.get("sid"));d=folder.name.split("_")[1];day=f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    if session and not cat.c.execute("select 1 from sessions where id=?",(session,)).fetchone():
        cat.put_session(dict(id=session,title=txt(source.get("title")) or None,day=day,bv=txt(source.get("bv")) or None,status="source_manifest"))
    legacy=folder.name.startswith("publish_")
    cand=keyed(read(folder/"candidates.json",[]));clips=keyed(read(folder/"clip_results.json",[]))
    drafts=keyed(read(folder/("submitted_metadata.json" if legacy else "\u6295\u7a3f\u8d44\u6599.json"),[]))
    approved=keyed(read(folder/"bili_approved_manifest.json",[]))
    renders=keyed(read(folder/"short_subtitles"/"render_results.json",[]))
    mobile=keyed(read(folder/"short_subtitles_mobile_v2"/"render_results.json",[]))
    ledger=read(folder/("submission_ledger.json" if legacy else "bili_submission_ledger.json"),{})
    publics=keyed(read(folder/"bili_public_verification.json",[]))
    dy=read(folder/"short_subtitles_mobile_v2"/"douyin_publish"/"publication_ledger.json",{}).get("jobs",{})
    ks=read(folder/"short_subtitles_mobile_v2"/"kuaishou_publish"/"publication_ledger.json",{}).get("jobs",{})
    dy=dy if isinstance(dy,dict) else {};ks=ks if isinstance(ks,dict) else {}
    old=read(folder/"publish_dy_ks_clip06"/"publication_ledger.json",{});old_clip=old.get("clip")
    if isinstance(old_clip,dict):old_clip=old_clip.get("id")
    ids={i for x in (cand,clips,drafts,approved,renders,mobile,ledger,dy,ks) for i in x if isinstance(i,str) and CID.fullmatch(i)}
    if isinstance(old_clip,str) and CID.fullmatch(old_clip):ids.add(old_clip)
    for i in sorted(ids):
        cid=folder.name+"/"+i
        c=clips.get(i,{});d=drafts.get(i,{});a=approved.get(i,{});r=renders.get(i,{});m=mobile.get(i,{})
        row={**cand.get(i,{}),**c,**r,**d,**a};tags=row.get("tags")
        mobile_only=d.get("video_kind")=="mobile-v2"
        managed=cat.c.execute("select 1 from sqlite_master where type='table' and name='desk_items'").fetchone() and cat.c.execute("select 1 from desk_items where id=?",(cid,)).fetchone()
        if not managed:
            cat.put_clip(dict(id=cid,batch=folder.name,local_id=i,session_id=session,title=txt(row.get("title")) or i,
              description=txt(row.get("description")) or txt(row.get("summary")),tags=tags if isinstance(tags,list) and all(isinstance(t,str) for t in tags) else [],
              duration=num(row.get("duration",row.get("seconds"))),start=num(row.get("source_start",row.get("start"))),end=num(row.get("source_end",row.get("end"))),day=day))
            video=pick(a.get("video"),d.get("video"),r.get("output"),c.get("output"))
            if video and not mobile_only:cat.put_version(cid,"standard",{"video":video,"cover16":row.get("cover"),"cover_vertical":row.get("vertical_cover"),"subtitle":str(Path(video).parent/(i+".srt"))})
            if m:
                mv=pick(m.get("file"),m.get("path"),m.get("output"))
                assets={"video":mv,"cover3x4":str(folder/"short_subtitles_mobile_v2"/"platform_covers"/(i+"_cover_3x4.jpg")),"cover4x3":str(folder/"short_subtitles_mobile_v2"/"platform_covers"/(i+"_cover_4x3.jpg"))}
                if mobile_only:
                    if not mv or Path(mv).resolve()!=Path(d["video"]).resolve():raise ValueError("mobile-only draft path does not match render")
                    assets.update(cover16=d.get("cover"),cover_vertical=d.get("vertical_cover"),subtitle=str(Path(mv).parent/(i+".srt")))
                vid=cat.put_version(cid,"mobile-v2",assets)
                if mobile_only and vid:cat.c.execute("update versions set current=0 where clip_id=? and kind='standard' and current=1",(cid,))
        l=ledger.get(i,{})
        if isinstance(l,dict) and l:
            raw=txt(l.get("status"));rid=txt(l.get("bv"));rid=rid if BV.fullmatch(rid) else None
            if raw=="verified_submitted":
                state="reviewing" if l.get("state") in (-1,-30) else "transcoding" if l.get("state")==-60 else "submitted"
                v=publics.get(i,{})
                if rid and v.get("bv")==rid and v.get("title")==l.get("title") and v.get("status")=="public_verified" and v.get("state")==0 and v.get("anonymous_view_code")==0 and v.get("play_code")==0 and v.get("cdn_status") in (200,206) and isinstance(v.get("sample_bytes"),int) and v["sample_bytes"]>0:state="public_verified"
            else:state=raw if raw in ("sending","needs_review","failed","blocked") else "needs_review"
            cat.put_receipt(cid,"bilibili",state,raw,rid,txt(l.get("sha256")) or None,"bili_ledger",10,"mobile-v2" if mobile_only else "standard",[l["cover_sha256"]] if isinstance(l.get("cover_sha256"),str) else [])
        if old_clip==i and isinstance(old.get("platforms"),dict):
            for label,platform in (("dy","douyin"),("ks","kuaishou")):
                j=old["platforms"].get(label,{})
                if isinstance(j,dict) and j:
                    raw=txt(j.get("state"));remote=txt(j.get("remote_work_id")) or None
                    cat.put_receipt(cid,platform,mobile_status(raw,remote),raw,remote,txt(old.get("video_sha256")) or None,"legacy_mobile_ledger",1,None,[old["cover_sha256"]] if isinstance(old.get("cover_sha256"),str) else [])
        for platform,jobs in (("douyin",dy),("kuaishou",ks)):
            j=jobs.get(i,{})
            if not isinstance(j,dict) or not j:continue
            raw=txt(j.get("state"));remote=txt(j.get("remote_id")) or None
            files=j.get("files",[]);files=files if isinstance(files,list) else []
            declared=next((txt(x.get("sha256")) for x in files if isinstance(x,dict) and Path(txt(x.get("path"))).suffix.lower()==".mp4"),None)
            covers=[txt(x.get("sha256")) for x in files if isinstance(x,dict) and Path(txt(x.get("path"))).suffix.lower() in (".jpg",".jpeg",".png",".webp")]
            cat.put_receipt(cid,platform,mobile_status(raw,remote),raw,remote,declared,"mobile_v2_ledger",20,"mobile-v2",covers)
    return len(ids)
def import_sources(cat,ledger,clips_root,session_db=None):
    paths=[p for p in (ledger,session_db) if p]
    if any(Path(p).resolve()==cat.path for p in paths):raise ValueError("source DB equals catalog")
    result=dict(sessions=0,clips=0,batches=0,warnings=[],recording_storage="offline",clip_storage="offline")
    if any(Path(p).is_file() for p in paths):
        try:
            with cat.c:result["sessions"]=import_sessions(cat,ledger,session_db)
            result["recording_storage"]="online"
        except (sqlite3.Error,ValueError,OSError) as e:result["warnings"].append("recording import: "+type(e).__name__)
    if clips_root and Path(clips_root).is_dir():
        root=Path(clips_root).resolve();result["clip_storage"]="online"
        for f in sorted(root.iterdir()):
            if not f.is_dir() or not BATCH.fullmatch(f.name) or not f.resolve().is_relative_to(root):continue
            try:
                with cat.c:result["clips"]+=import_batch(cat,f)
                result["batches"]+=1
            except (OSError,ValueError,sqlite3.Error,TypeError) as e:result["warnings"].append(f.name+": "+type(e).__name__)
    return result
