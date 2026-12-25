"""Local workbench: browse indexed content and record private version reviews only."""
import argparse,html,json,os,re,secrets,mimetypes,threading,time,sqlite3
from contextlib import closing
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import parse_qs,urlencode,urlsplit
from content_catalog import Catalog,safe_path,PLATFORMS

STATES={"not_submitted":"未投稿","verification_required":"待扫码验证","creator_verified":"创作者端已验证","cover_unverified":"封面待核实","reviewing":"审核中","transcoding":"转码中","public_verified":"公开播放已核验","remote_exists":"平台作品存在","submitted":"已接收待核验","sending":"上传中","needs_review":"需核实","blocked":"阻塞","failed":"失败","approved":"已确认","returned":"已退回","recording":"录制中","queued":"排队中","processing":"处理中","ready":"待投稿","unlisted":"未入队","source_manifest":"仅有来源清单"}
NAMES={"bilibili":"B站","douyin":"抖音","kuaishou":"快手"}
CSS="""*{box-sizing:border-box}body{margin:0;background:#f5f7fa;color:#213047;font:15px/1.5 system-ui,'Microsoft YaHei',sans-serif}header{background:#17253a;color:white;padding:20px 4vw}header small{color:#d2deee}main{max-width:1440px;margin:auto;padding:24px}h1{margin:0;font-size:24px}h2{margin:20px 0 12px}a{color:#1668ba;text-decoration:none}nav{display:flex;gap:14px;margin:0 0 18px}nav a{padding:9px 14px;border-radius:8px;background:white}nav .active{background:#23578b;color:white}.box{background:white;border-radius:12px;border:1px solid #e0e6ed;padding:18px;margin-bottom:16px}.filters{display:flex;gap:10px;flex-wrap:wrap;align-items:end}.filters label{display:grid;color:#5e6e81;font-size:12px}input,select,textarea{padding:9px;border:1px solid #c9d4e0;border-radius:6px;font:inherit;max-width:100%}button{padding:9px 15px;border:0;background:#23578b;color:white;border-radius:7px;cursor:pointer}.btn-secondary{background:#536479}.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;text-align:left}td,th{padding:12px 10px;border-bottom:1px solid #e7edf3;vertical-align:top}th{font-size:12px;color:#60748b;background:#f8fafc}.tag{display:inline-block;background:#eef3f9;padding:3px 7px;border-radius:6px;font-size:12px;white-space:nowrap}.ok{background:#e0f4e9;color:#107046}.warn{background:#fff0d7;color:#87550b}.muted{color:#64758b;font-size:12px}.grid{display:grid;grid-template-columns:minmax(200px,320px) 1fr;gap:18px}video{max-width:100%;max-height:580px;background:#132236;border-radius:8px}.covers{display:flex;flex-wrap:wrap;gap:10px}.covers figure{margin:0;max-width:200px}.covers img{width:100%;height:auto;border-radius:6px}textarea{width:100%;resize:vertical}form.review{display:grid;gap:10px}.pagination{display:flex;align-items:center;gap:12px}.pill{padding:8px;background:#eaf0f8;border-radius:7px}code{overflow-wrap:anywhere;font-size:12px}@media(max-width:700px){main{padding:12px}.grid{grid-template-columns:1fr}}"""
def e(v):return html.escape(str(v if v is not None else ""),quote=True)
def link(path,**kw):return path+"?"+urlencode({k:v for k,v in kw.items() if v is not None and v!=""})
def badge(s):
    color="ok" if s in ("public_verified","creator_verified","approved") else "warn" if s in ("verification_required","needs_review","cover_unverified","blocked","failed") else ""
    return f'<span class="tag {color}">{e(STATES.get(s,s or "未知"))}</span>'
def page(content,tab="clips"):
    return ('<!doctype html><html lang="zh-CN"><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>直播内容工作台</title><style>'+CSS+'</style><header><h1>直播内容工作台 <small>v0.3 本地预览</small></h1><small>独立索引 · 仅记录验收结果，不会自动投稿</small></header><main><nav><a class="'+("active" if tab=="recordings" else "")+'" href="/?tab=recordings">长视频库</a><a class="'+("active" if tab=="clips" else "")+'" href="/?tab=clips">短视频库</a></nav>'+content+'</main></html>')
def pager(res,filters):
    n=res["page"];total=res["total"];lim=res["limit"];pages=max(1,(total+lim-1)//lim)
    a=f'<div class="pagination"><b>{total} 条 · 第 {n}/{pages} 页</b>'
    if n>1:a+=f'<a href="{e(link("/",**dict(filters,page=n-1)))}">上一页</a>'
    if n<pages:a+=f'<a href="{e(link("/",**dict(filters,page=n+1)))}">下一页</a>'
    return a+"</div>"
def filters_form(tab,f):
    s=f'<form class="filters box" action="/" method="get"><input type=hidden name=tab value="{e(tab)}">'
    for k,label,ph in (("q","搜索","标题 / 关键词"),("streamer","主播","准确主播名称"),("day","日期","YYYY-MM-DD")):
        s+=f'<label>{label}<input name="{k}" value="{e(f.get(k,""))}" placeholder="{ph}"></label>'
    if tab=="clips":
        s+='<label>显示<select name="view">'+''.join(f'<option value="{k}" {"selected" if f.get("view","ready")==k else ""}>{label}</option>' for k,label in (("ready","已渲染成品"),("candidate","未渲染候选"),("all","全部")))+'</select></label>'
        s+=f'<label>场次<input name=session value="{e(f.get("session",""))}" placeholder="会话 ID"></label><label>平台<select name=platform><option value="">全部</option>'
        for k in PLATFORMS:s+=f'<option value="{k}" {"selected" if f.get("platform")==k else ""}>{NAMES[k]}</option>'
        s+='</select></label><label>平台状态<select name=platform_state><option value="">全部</option>'
        for k in ("not_submitted","public_verified","creator_verified","reviewing","verification_required","cover_unverified","needs_review","blocked","failed"):
            s+=f'<option value="{k}" {"selected" if f.get("platform_state")==k else ""}>{e(STATES[k])}</option>'
        s+="</select></label>"
    else:s+=f'<label>录播状态<input name=status value="{e(f.get("status",""))}" placeholder="状态"></label>'
    return s+'<button>筛选</button><a href="/?tab='+tab+'">重置</a></form>'
def platform_badges(receipts):
    states={r["platform"]:r for r in receipts};s=""
    for p in PLATFORMS:
        r=states.get(p)
        s+=f'<div><span class=muted>{NAMES[p]}</span> {badge(r["state"] if r else "not_submitted")}'
        if r and not r["version_id"]:s+=' <span class=muted>版本待核对</span>'
        s+="</div>"
    return s
def list_page(cat,tab,f,token):
    q={k:f[k] for k in ("q","streamer","day")};n=f["page"]
    if tab=="recordings":
        res=cat.list_sessions(**q,status=f["status"],page=n)
        chunks=[filters_form(tab,f),'<section class="box scroll">',pager(res,f),'<table><thead><tr><th>直播/场次</th><th>日期</th><th>状态</th><th>B站</th><th>操作</th></tr></thead><tbody>']
        for r in res["rows"]:
            chunks.append(f'<tr><td><b>{e(r["title"] or r["streamer"] or r["id"])}</b><div class=muted>{e(r["streamer"])}</div></td><td>{e(r["day"])}</td><td>{badge(r["status"])}</td><td>{e(r["bv"])}</td><td><a href="{e(link("/recording",id=r["id"]))}">详情</a> · <a href="{e(link("/",tab="clips",session=r["id"]))}">切片</a></td></tr>')
    else:
        res=cat.list_clips(**q,session=f["session"],platform=f["platform"],platform_state=f["platform_state"],page=n,view=f.get("view","ready"))
        chunks=[filters_form(tab,f),'<section class="box scroll">',pager(res,f),f'<form method=post action="/batch-review"><input type=hidden name=token value="{e(token)}"><table><thead><tr><th>切片与来源</th><th>时长</th><th>各平台历史证据</th><th>当前版本 / 批量选择</th></tr></thead><tbody>']
        ids=[r["id"] for r in res["rows"]];by={}
        if ids:
            sql="select v.id,v.clip_id,v.kind,r.revision,r.state from versions v left join reviews r on r.version_id=v.id and r.revision=(select max(revision) from reviews where version_id=v.id) where v.current=1 and v.clip_id in ("+",".join("?" for _ in ids)+") order by v.kind"
            for v in cat.c.execute(sql,ids):by.setdefault(v["clip_id"],[]).append(dict(v))
        for r in res["rows"]:
            versions="".join(f'<label><input type=checkbox name=selected value="{e(v["id"]+":"+str(v["revision"] or 0))}"> {e(v["kind"])} {badge(v["state"] or "待验收")}</label><br>' for v in by.get(r["id"],[]))
            chunks.append(f'<tr><td><a href="{e(link("/clip",id=r["id"]))}"><b>{e(r["title"])}</b></a><div class=muted>{e(r["session_title"] or r["batch"])} · {e(r["day"])}</div></td><td>{e(round(r["duration"],1) if r["duration"] is not None else "")} s</td><td>{platform_badges(r["receipts"])}</td><td>{versions or "无已索引版本"}</td></tr>')
    chunks.append("</tbody></table>")
    if tab=="clips":chunks.append('<p class=muted>仅对选中的具体版本保存本地验收决定，不会执行投稿。</p><button name=state value=approved>批量确认</button> <button class=btn-secondary name=state value=returned>批量退回</button></form>')
    chunks.append(pager(res,f)+"</section>")
    return page("".join(chunks),tab)
def clip_page(cat,cid,token,show_history=False):
    r=cat.detail(cid);out=[f'<a href="/?tab=clips">← 短视频库</a><h2>{e(r["title"])}</h2><div class="box"><div class=muted>{e(r["session_title"] or r["batch"])} · {e(r["day"])} · 来源时间 {e(r["start"])}–{e(r["end"])} 秒</div><p>{e(r["description"])}</p>{platform_badges(r["receipts"])}</div>']
    history_count=sum(not v["current"] for v in r["versions"])
    if history_count:
        out.append(f'<p class="muted"><a href="{e(link("/clip",id=cid,history=None if show_history else 1))}">{"收起历史版本" if show_history else f"查看 {history_count} 个历史版本（仅归档）"}</a></p>')
    for v in r["versions"]:
        if not v["current"] and not show_history:continue
        review=v["review"] or {};rev=review.get("revision",0)
        out.append(f'<section class=box><h2>{e(v["kind"])} {badge(review.get("state","待验收"))} <small class=muted>{"当前版本" if v["current"] else "历史版本"}</small></h2><div class=grid><div>')
        video=next((a for a in v["assets"] if a["kind"]=="video"),None)
        if video:out.append(f'<video controls preload="none" src="{e(link("/asset",id=video["id"]))}"></video><p><code>{e(video["path"])}</code></p><form method=post action="/open-resource"><input type=hidden name=token value="{e(token)}"><input type=hidden name=asset value="{e(video["id"])}"><button>打开资源目录</button></form>')
        out.append('</div><div><div class=covers>')
        for a in v["assets"]:
            u=e(link("/asset",id=a["id"]))
            if a["kind"].startswith("cover"):out.append(f'<figure><a href="{u}"><img loading=lazy src="{u}"></a><figcaption>{e(a["kind"])}</figcaption></figure>')
            elif a["kind"]=="subtitle":out.append(f'<p><a href="{u}">查看字幕</a></p>')
        out.append("</div>")
        if v["current"]:
            out.append(f'<form class=review method=post action="/review"><input type=hidden name=token value="{e(token)}"><input type=hidden name=version value="{e(v["id"])}"><input type=hidden name=revision value="{rev}"><label>标题<input name=title maxlength=200 required value="{e(review.get("title",r["title"]))}"></label><label>简介<textarea name=description rows=3>{e(review.get("description",r["description"]))}</textarea></label><label>标签（逗号分隔）<input name=tags value="{e(",".join(json.loads(review.get("tags",r["tags"]))))}"></label><div><button name=state value=approved>确认此版本</button> <button class=btn-secondary name=state value=returned>退回此版本</button></div></form>')
        out.append("</div></div></section>")
    out.append('<section class=box><h2>投稿证据历史</h2><table><tr><th>平台</th><th>状态</th><th>平台作品编号</th><th>版本关联</th></tr>')
    for x in r["receipt_history"]:out.append(f'<tr><td>{e(NAMES.get(x["platform"],x["platform"]))}</td><td>{badge(x["state"])}<div class=muted>{e(x["raw_state"])}</div></td><td>{e(x["remote_id"])}</td><td>{e((x["version_id"] or "待核对")[:12])}</td></tr>')
    return page("".join(out)+"</table></section>")
def recording_page(cat,id0,token):
    r=cat.c.execute("select * from sessions where id=?",(id0,)).fetchone()
    if not r:raise KeyError(id0)
    p=safe_path(r["path"],cat.roots);out=f'<a href="/?tab=recordings">← 长视频库</a><section class=box><h2>{e(r["title"] or r["id"])}</h2>{badge(r["status"])}<p>{e(r["streamer"])} · {e(r["day"])} · {e(r["bv"])}</p><a href="{e(link("/",tab="clips",session=id0))}">查看关联切片</a>'
    if p and p.suffix.lower() in (".mp4",".webm"):
        out+=f'<p><video controls preload="none" src="{e(link("/recording-media",id=id0))}"></video></p><code>{e(p)}</code><form method=post action="/open-resource"><input type=hidden name=token value="{e(token)}"><input type=hidden name=recording value="{e(id0)}"><button>打开资源目录</button></form>'
    return page(out+"</section>","recordings")

def make_handler(db,roots,port,token):
    host=f"127.0.0.1:{port}"
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,s,status=200):
            b=s.encode("utf8");self.send_response(status)
            self.send_header("Content-Type","text/html; charset=utf-8"); self.send_header("Content-Length",str(len(b)))
            self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; media-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers();self.wfile.write(b)
        def file(self,p):
            if not p or p.suffix.lower() not in (".mp4",".webm",".mkv",".jpg",".jpeg",".png",".webp",".srt",".vtt"):return self.send_error(404)
            size=p.stat().st_size;start,end=0,size-1;status=200
            rng=self.headers.get("Range")
            if rng:
                m=re.fullmatch(r"bytes=(\d+)-(\d*)",rng)
                if not m:return self.send_error(416)
                start=int(m[1]);end=min(size-1,int(m[2])) if m[2] else size-1
                if start>end:return self.send_error(416)
                status=206
            self.send_response(status);mime=mimetypes.guess_type(str(p))[0] or "application/octet-stream"
            if p.suffix.lower() in (".srt",".vtt"):mime="text/plain; charset=utf-8"
            self.send_header("Content-Type",mime);self.send_header("X-Content-Type-Options","nosniff");self.send_header("Cache-Control","no-store");self.send_header("Accept-Ranges","bytes")
            self.send_header("Content-Length",str(max(0,end-start+1)))
            if status==206:self.send_header("Content-Range",f"bytes {start}-{end}/{size}")
            self.end_headers()
            try:
                with p.open("rb") as f:
                    f.seek(start);remaining=end-start+1
                    while remaining>0:
                        b=f.read(min(remaining,128*1024))
                        if not b:break
                        self.wfile.write(b);remaining-=len(b)
            except (BrokenPipeError,ConnectionResetError):pass
        def do_GET(self):
            if self.headers.get("Host")!=host:return self.send_error(403)
            u=urlsplit(self.path);a={k:v[0] for k,v in parse_qs(u.query,keep_blank_values=True).items()}
            try:
                with closing(Catalog(db,roots)) as cat:
                    if u.path=="/":
                        tab="recordings" if a.get("tab")=="recordings" else "clips"
                        f={k:a.get(k,"")[:500] for k in ("q","streamer","day","session","platform","platform_state","status")};f.update(tab=tab,page=max(1,int(a.get("page",1))),view=a.get("view") or "ready")
                        return self.reply(list_page(cat,tab,f,token))
                    if u.path=="/clip":return self.reply(clip_page(cat,a.get("id",""),token,a.get("history")=="1"))
                    if u.path=="/recording":return self.reply(recording_page(cat,a.get("id",""),token))
                    if u.path=="/asset":return self.file(cat.asset(a.get("id","")))
                    if u.path=="/recording-media":
                        r=cat.c.execute("select path from sessions where id=?",(a.get("id",""),)).fetchone()
                        return self.file(safe_path(r[0],cat.roots) if r else None)
                    self.send_error(404)
            except KeyError:self.send_error(404)
            except (ValueError,OverflowError):self.send_error(400)
            except (sqlite3.Error,OSError):self.send_error(503)
        def do_POST(self):
            if self.headers.get("Host")!=host or self.headers.get("Origin")!="http://"+host:return self.send_error(403)
            if self.path not in ("/review","/batch-review","/open-resource"):return self.send_error(404)
            try:
                n=int(self.headers.get("Content-Length",0))
                if not 0<n<=32768 or self.headers.get("Content-Type","").split(";")[0]!="application/x-www-form-urlencoded":return self.send_error(400)
                q=parse_qs(self.rfile.read(n).decode("utf8"),keep_blank_values=True);get=lambda k,d="":q.get(k,[d])[0]
                if not secrets.compare_digest(get("token"),token):return self.send_error(403)
                with closing(Catalog(db,roots)) as cat:
                    if self.path=="/review":
                        vid=get("version");cat.review(vid,int(get("revision")),get("state"),get("title"),get("description"),[x.strip() for x in get("tags").split(",") if x.strip()])
                        r=cat.c.execute("select clip_id from versions where id=?",(vid,)).fetchone();dest=link("/clip",id=r[0])
                    elif self.path=="/batch-review":
                        selected=[(vid,int(rev)) for vid,rev in (x.split(":",1) for x in q.get("selected",[]))]
                        cat.batch_review(selected,get("state"));dest="/?tab=clips"
                    else:
                        aid=get("asset");rid=get("recording")
                        if aid:
                            p=cat.asset(aid);r=cat.c.execute("select clip_id from versions where id=(select version_id from assets where id=?)",(aid,)).fetchone();dest=link("/clip",id=r[0]) if r else "/"
                        else:
                            r=cat.c.execute("select path from sessions where id=?",(rid,)).fetchone();p=safe_path(r[0],cat.roots) if r else None;dest=link("/recording",id=rid)
                        if not p or not hasattr(os,"startfile"):raise ValueError("resource not available")
                        os.startfile(str(p.parent))
                self.send_response(303);self.send_header("Location",dest);self.send_header("Content-Length","0");self.end_headers()
            except (ValueError,KeyError,OSError,UnicodeError,sqlite3.Error):self.reply(page('<section class=box><h2>操作未执行</h2><p>版本或资源已变化，请刷新、重新索引后再验收。</p><a href="/">返回</a></section>'),409)
    return Handler
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",type=Path,required=True);p.add_argument("--media-root",type=Path,action="append",default=[]);p.add_argument("--port",type=int,default=7222)
    p.add_argument("--recording-ledger",type=Path);p.add_argument("--session-db",type=Path);p.add_argument("--clips-root",type=Path);p.add_argument("--refresh-seconds",type=int,default=0)
    a=p.parse_args()
    if not a.db.is_file():p.error("catalog not found; import first")
    if not 1<=a.port<=65535:p.error("invalid port")
    if a.clips_root:a.media_root.append(a.clips_root)
    if a.refresh_seconds and (a.refresh_seconds<30 or not any((a.recording_ledger,a.session_db,a.clips_root))):p.error("refresh requires explicit sources and interval >= 30 seconds")
    if any(x and x.resolve()==a.db.resolve() for x in (a.recording_ledger,a.session_db)):p.error("catalog cannot be a source DB")
    with closing(Catalog(a.db,a.media_root)):pass
    if a.refresh_seconds:
        def refresh():
            while True:
                try:
                    with closing(Catalog(a.db,a.media_root)) as cat:
                        r=cat.import_sources(a.recording_ledger,a.clips_root,a.session_db)
                    print("catalog refresh",r,flush=True)
                except Exception as ex:print("catalog refresh failed",type(ex).__name__,flush=True)
                time.sleep(a.refresh_seconds)
        threading.Thread(target=refresh,daemon=True).start()
    print(f"Local workbench: http://127.0.0.1:{a.port}/",flush=True)
    with ThreadingHTTPServer(("127.0.0.1",a.port),make_handler(a.db,a.media_root,a.port,secrets.token_urlsafe(32))) as srv:srv.serve_forever()
if __name__=="__main__":main()
