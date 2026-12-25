"""Independent local content catalog. Source records are never modified."""
import hashlib,json,sqlite3,time
from pathlib import Path
from contextlib import closing
PLATFORMS=("bilibili","douyin","kuaishou")
SCHEMA="""
create table if not exists catalog_meta(key text primary key,value text);
create table if not exists sessions(id text primary key,title text,streamer text,start_ms integer,day text,status text,bv text,path text);
create table if not exists clips(id text primary key,batch text,local_id text,session_id text references sessions(id),title text,description text,tags text,duration real,start real,end real,day text);
create table if not exists versions(id text primary key,clip_id text references clips(id),kind text,video_sha text,current integer,created real);
create unique index if not exists current_ver on versions(clip_id,kind) where current=1;
create table if not exists assets(id text primary key,version_id text references versions(id),kind text,path text,sha256 text,size integer,mtime_ns integer);
create index if not exists asset_version on assets(version_id);
create table if not exists file_hashes(path text primary key,size integer,mtime_ns integer,sha256 text);
create table if not exists receipts(seq integer primary key autoincrement,event_key text unique,clip_id text references clips(id),platform text,version_id text references versions(id),state text,raw_state text,remote_id text,expected_sha text,origin text,priority integer,observed real);
create index if not exists receipt_latest on receipts(clip_id,platform,priority desc,seq desc);
create table if not exists reviews(version_id text references versions(id),revision integer,state text,title text,description text,tags text,reviewed real,primary key(version_id,revision));
create index if not exists clip_day on clips(day desc,id desc);
create index if not exists clip_session on clips(session_id);
create index if not exists session_start on sessions(start_ms desc,id desc);
"""
def digest(parts):
    return hashlib.sha256(json.dumps(parts,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
def sha(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()
def safe_path(value,roots):
    if not isinstance(value,(str,Path)) or not value:return None
    try:
        p=Path(value).resolve(strict=True)
        if p.is_file() and any(p.is_relative_to(r) for r in roots):return p
    except (OSError,ValueError,RuntimeError):pass
    return None
def like(s):return "%"+str(s).replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"

class Catalog:
    def __init__(self,db,roots=()):
        self.path=Path(db).resolve();self.roots=tuple(Path(x).resolve() for x in roots)
        self.c=sqlite3.connect(self.path,timeout=10);self.c.row_factory=sqlite3.Row
        try:
            tables={r[0] for r in self.c.execute("select name from sqlite_master where type='table'")}
            if tables:
                m=self.c.execute("select value from catalog_meta where key='schema'").fetchone() if "catalog_meta" in tables else None
                if not m or m[0]!="1":raise ValueError("not a content catalog")
            self.c.execute("pragma foreign_keys=on")
            if not tables:
                self.c.execute("pragma journal_mode=WAL")
                self.c.executescript(SCHEMA);self.c.execute("insert or ignore into catalog_meta values('schema','1')");self.c.commit()
        except BaseException:self.c.close();raise
    def close(self):self.c.close()
    def import_sources(self,ledger,clips_root,session_db=None):
        from catalog_import import import_sources
        return import_sources(self,ledger,clips_root,session_db)
    def put_session(self,r):
        self.c.execute("""insert into sessions values(?,?,?,?,?,?,?,?) on conflict(id) do update set
 title=coalesce(excluded.title,sessions.title),streamer=coalesce(excluded.streamer,sessions.streamer),start_ms=coalesce(excluded.start_ms,sessions.start_ms),day=coalesce(excluded.day,sessions.day),status=coalesce(excluded.status,sessions.status),bv=coalesce(excluded.bv,sessions.bv),path=coalesce(excluded.path,sessions.path)""",tuple(r.get(k) for k in ("id","title","streamer","start_ms","day","status","bv","path")))
    def put_clip(self,r):
        v=[r.get(k) for k in ("id","batch","local_id","session_id","title","description","tags","duration","start","end","day")]
        v[5]=v[5] or "";v[6]=json.dumps(v[6] or [],ensure_ascii=False)
        self.c.execute("""insert into clips values(?,?,?,?,?,?,?,?,?,?,?) on conflict(id) do update set
 session_id=coalesce(excluded.session_id,clips.session_id),title=excluded.title,description=excluded.description,tags=excluded.tags,duration=excluded.duration,start=excluded.start,end=excluded.end,day=excluded.day""",v)
    def file_info(self,value):
        p=safe_path(value,self.roots)
        if not p:return None
        a=p.stat();old=self.c.execute("select * from file_hashes where path=?",(str(p),)).fetchone()
        if old and (old["size"],old["mtime_ns"])==(a.st_size,a.st_mtime_ns):h=old["sha256"]
        else:
            h=sha(p);b=p.stat()
            if (a.st_size,a.st_mtime_ns)!=(b.st_size,b.st_mtime_ns):raise ValueError("asset changed while indexing")
            self.c.execute("insert into file_hashes values(?,?,?,?) on conflict(path) do update set size=excluded.size,mtime_ns=excluded.mtime_ns,sha256=excluded.sha256",(str(p),a.st_size,a.st_mtime_ns,h))
        return dict(path=str(p),size=a.st_size,mtime_ns=a.st_mtime_ns,sha256=h)
    def put_version(self,cid,kind,assets):
        records=[]
        for role,path in sorted(assets.items()):
            if not path:continue
            if role=="video" and Path(path).suffix.lower() not in (".mp4",".webm",".mkv"):continue
            i=self.file_info(path)
            if i:records.append(dict(i,kind=role))
        video=next((a for a in records if a["kind"]=="video"),None)
        if not video:return None
        vid=digest([cid,kind,[(a["kind"],a["sha256"]) for a in records]])
        self.c.execute("update versions set current=0 where clip_id=? and kind=? and current=1 and id!=?",(cid,kind,vid))
        self.c.execute("insert into versions values(?,?,?,?,1,?) on conflict(id) do update set current=1",(vid,cid,kind,video["sha256"],time.time()))
        for a in records:
            self.c.execute("insert into assets values(?,?,?,?,?,?,?) on conflict(id) do update set path=excluded.path,size=excluded.size,mtime_ns=excluded.mtime_ns",(digest([vid,a["kind"]]),vid,a["kind"],a["path"],a["sha256"],a["size"],a["mtime_ns"]))
        return vid
    def put_receipt(self,cid,platform,state,raw,remote,expected,origin,priority,kind=None,cover_hashes=()):
        if platform not in PLATFORMS:raise ValueError("invalid platform")
        version=None
        if isinstance(expected,str) and len(expected)==64:
            q="select id from versions where clip_id=? and video_sha=?";args=[cid,expected.lower()]
            if kind:q+=" and kind=?";args.append(kind)
            matches=[]
            for candidate in self.c.execute(q,args):
                present={a[0] for a in self.c.execute("select sha256 from assets where version_id=? and kind!='video'",(candidate[0],))}
                if all(isinstance(h,str) and len(h)==64 and h.lower() in present for h in cover_hashes):matches.append(candidate[0])
            if len(matches)==1:version=matches[0]
        key=digest([cid,platform,state,raw,remote,expected,origin,priority,kind,sorted(cover_hashes)])
        self.c.execute("""insert into receipts(event_key,clip_id,platform,version_id,state,raw_state,remote_id,expected_sha,origin,priority,observed)
 values(?,?,?,?,?,?,?,?,?,?,?) on conflict(event_key) do update set version_id=coalesce(receipts.version_id,excluded.version_id)""",(key,cid,platform,version,state,raw,remote,expected,origin,priority,time.time()))
    def latest(self,ids):
        if not ids:return {}
        marks=",".join("?" for _ in ids);out={}
        for r in self.c.execute(f"""select * from (select *,row_number() over(partition by clip_id,platform order by priority desc,seq desc) rn
 from receipts where clip_id in ({marks})) where rn=1""",ids):out.setdefault(r["clip_id"],[]).append(dict(r))
        return out
    def list_clips(self,q="",streamer="",day="",session="",platform="",platform_state="",page=1,limit=30,view="all"):
        if platform and platform not in PLATFORMS:raise ValueError("bad platform")
        if view not in ("all","ready","candidate"):raise ValueError("bad clip view")
        page=max(1,int(page));limit=min(100,max(1,int(limit)));w=[];args=[]
        if view!="all":w.append(("not " if view=="candidate" else "")+"exists(select 1 from versions v where v.clip_id=c.id and v.current=1)")
        if q:w.append("(c.title like ? escape '\\' or c.description like ? escape '\\' or s.title like ? escape '\\')");args.extend([like(q)]*3)
        for key,val in (("s.streamer",streamer),("c.day",day),("c.session_id",session)):
            if val:w.append(key+"=?");args.append(val)
        if platform:
            sub="(select state from receipts r where r.clip_id=c.id and r.platform=? order by priority desc,seq desc limit 1)"
            args.append(platform)
            if platform_state:w.append("coalesce("+sub+",'not_submitted')=?");args.append(platform_state)
            else:w.append(sub+" is not null")
        join=" from clips c left join sessions s on c.session_id=s.id";cond=" where "+" and ".join(w) if w else ""
        total=self.c.execute("select count(*)"+join+cond,args).fetchone()[0]
        rows=[dict(r) for r in self.c.execute("select c.*,s.title session_title,s.streamer"+join+cond+" order by c.day desc,c.id desc limit ? offset ?",[*args,limit,(page-1)*limit])]
        states=self.latest([r["id"] for r in rows])
        for r in rows:r["receipts"]=states.get(r["id"],[])
        return dict(total=total,page=page,limit=limit,rows=rows)
    def list_sessions(self,q="",streamer="",day="",status="",page=1,limit=30):
        page=max(1,int(page));limit=min(100,max(1,int(limit)));w=[];args=[]
        if q:w.append("(title like ? escape '\\' or streamer like ? escape '\\')");args.extend([like(q)]*2)
        for k,v in (("streamer",streamer),("day",day),("status",status)):
            if v:w.append(k+"=?");args.append(v)
        cond=" where "+" and ".join(w) if w else ""
        total=self.c.execute("select count(*) from sessions"+cond,args).fetchone()[0]
        rows=[dict(r) for r in self.c.execute("select id,title,streamer,start_ms,day,status,bv from sessions"+cond+" order by start_ms desc,id desc limit ? offset ?",[*args,limit,(page-1)*limit])]
        return dict(total=total,page=page,limit=limit,rows=rows)
    def detail(self,cid):
        r=self.c.execute("select c.*,s.title session_title,s.streamer from clips c left join sessions s on c.session_id=s.id where c.id=?",(cid,)).fetchone()
        if not r:raise KeyError(cid)
        out=dict(r);out["versions"]=[]
        for row in self.c.execute("select * from versions where clip_id=? order by current desc,created desc",(cid,)):
            v=dict(row);v["assets"]=[dict(x) for x in self.c.execute("select * from assets where version_id=?",(v["id"],))]
            v["review"]=self.get_review(v["id"]);out["versions"].append(v)
        out["receipts"]=self.latest([cid]).get(cid,[])
        out["receipt_history"]=[dict(r) for r in self.c.execute("select * from receipts where clip_id=? order by seq desc",(cid,))]
        return out
    def get_review(self,vid):
        r=self.c.execute("select * from reviews where version_id=? order by revision desc limit 1",(vid,)).fetchone()
        return dict(r) if r else None
    def asset(self,aid,verify_hash=False):
        a=self.c.execute("select * from assets where id=?",(aid,)).fetchone()
        if not a:return None
        p=safe_path(a["path"],self.roots)
        if not p:return None
        s=p.stat()
        if (s.st_size,s.st_mtime_ns)!=(a["size"],a["mtime_ns"]):return None
        if verify_hash and sha(p)!=a["sha256"]:return None
        return p
    def _review(self,vid,revision,state,title,description,tags):
        if state not in ("approved","returned") or not isinstance(title,str) or not 1<=len(title.strip())<=200 or not isinstance(description,str) or len(description)>10000 or not isinstance(tags,list) or len(tags)>50 or any(not isinstance(t,str) or len(t)>100 for t in tags):raise ValueError("invalid review")
        row=self.c.execute("select current from versions where id=?",(vid,)).fetchone()
        if not row or not row[0]:raise ValueError("version missing or superseded")
        old=self.get_review(vid)
        if (old["revision"] if old else 0)!=int(revision):raise ValueError("stale review revision")
        if state=="approved":
            assets=list(self.c.execute("select id,kind from assets where version_id=?",(vid,)))
            if not any(a["kind"]=="video" for a in assets) or not all(self.asset(a["id"],True) for a in assets):raise ValueError("asset missing or changed; reindex first")
        self.c.execute("insert into reviews values(?,?,?,?,?,?,?)",(vid,int(revision)+1,state,title.strip(),description,json.dumps(tags,ensure_ascii=False),time.time()))
    def review(self,vid,revision,state,title,description,tags):
        with self.c:
            self.c.execute("begin immediate");self._review(vid,revision,state,title,description,tags)
    def batch_review(self,selected,state):
        if not 1<=len(selected)<=100 or len({v for v,r in selected})!=len(selected):raise ValueError("invalid selection")
        with self.c:
            self.c.execute("begin immediate")
            for vid,rev in selected:
                row=self.c.execute("select c.* from clips c join versions v on c.id=v.clip_id where v.id=?",(vid,)).fetchone()
                if not row:raise ValueError("invalid version")
                prior=self.get_review(vid) or row
                self._review(vid,rev,state,prior["title"],prior["description"],json.loads(prior["tags"]))

if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--recording-ledger",type=Path);p.add_argument("--session-db",type=Path);p.add_argument("--clips-root",type=Path);p.add_argument("--media-root",type=Path,action="append",default=[])
    a=p.parse_args()
    if any(x and x.resolve()==a.db.resolve() for x in (a.recording_ledger,a.session_db)):p.error("catalog must be independent of source DBs")
    if a.clips_root:a.media_root.append(a.clips_root)
    with closing(Catalog(a.db,a.media_root)) as cat:print(json.dumps(cat.import_sources(a.recording_ledger,a.clips_root,a.session_db),ensure_ascii=False))
