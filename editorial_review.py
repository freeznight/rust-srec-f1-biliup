"""Editorial desk: append-only user feedback on independently indexed drafts."""
import json,time,uuid,hashlib,re,datetime
from pathlib import Path
from content_catalog import safe_path,sha
STATES={'pending':'待审','approved':'通过','revise':'需要修改','skip':'不上传'}
ROLES={'video':'video','cover':'cover16','douyin_vertical_cover':'cover3x4','douyin_horizontal_cover':'cover4x3','vertical_cover':'cover_vertical','subtitle':'subtitle'}
REVERSE={v:k for k,v in ROLES.items()}
def load(p):return json.loads(Path(p).read_text('utf8'))
def packed(x):return json.dumps(x,ensure_ascii=False,sort_keys=True)
class Desk:
 def __init__(self,cat,revision_root,cover_factory):
  self.cat=cat;self.c=cat.c;self.root=Path(revision_root);self.cover_factory=cover_factory
  self.c.executescript("""
   create table if not exists desk_items(id text primary key references clips(id),batch text not null,meta text not null,version text not null references versions(id));
   create table if not exists desk_revisions(id text references desk_items(id),revision int,version text references versions(id),title text,description text,tags text,note text,state text,created real,primary key(id,revision));
   create table if not exists desk_submissions(id text primary key,batch text,created real,payload text);
   create table if not exists desk_approvals(id text,revision int,version text,catalog_revision int,submission_id text,primary key(id,revision));
  """)
 def import_batch(self,batch,rows):
  if not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}',batch):raise ValueError('bad batch')
  with self.c:
   self.c.execute('begin immediate')
   for meta in rows:
    local=meta['id'];cid=batch+'/'+local
    if not re.fullmatch(r'clip\d+',local):raise ValueError('bad clip id')
    if meta.get('video_kind')!='mobile-v2' or meta.get('publication_status')!='draft_not_approved':raise ValueError('not private mobile draft')
    assets={role:meta[key] for key,role in ROLES.items() if meta.get(key)}
    if any(not safe_path(assets.get(role),self.cat.roots) for role in ('video','cover16','cover3x4','cover4x3')):raise ValueError('missing required asset')
    video_sha=sha(Path(assets['video']))
    if self.c.execute('select 1 from versions where video_sha=? and clip_id<>?',(video_sha,cid)).fetchone():raise ValueError('duplicate video already indexed under another clip')
    desk=self.c.execute('select version from desk_items where id=?',(cid,)).fetchone()
    if desk:
     indexed=self.c.execute('select video_sha from versions where id=?',(desk['version'],)).fetchone()
     if not indexed or indexed['video_sha']!=video_sha:raise ValueError('existing desk item has different video; use a new version-aware workflow')
     continue
    day=meta['source_day'];datetime.date.fromisoformat(day)
    prefix=meta.get('title_prefix','')
    if not isinstance(prefix,str) or len(prefix)>60 or not meta['title'].startswith(prefix):raise ValueError('invalid configured title prefix')
    if not 1<=len(meta['title'])<=100:raise ValueError('invalid title')
    existing=self.c.execute('select * from clips where id=?',(cid,)).fetchone()
    if existing:
     if self.c.execute('select 1 from receipts where clip_id=?',(cid,)).fetchone():raise ValueError('existing platform receipt; cannot import as a new editorial draft')
     current=self.c.execute("select id from versions where clip_id=? and kind='mobile-v2' and current=1",(cid,)).fetchone()
     if current:
      indexed={a['kind']:a['sha256'] for a in self.c.execute('select kind,sha256 from assets where version_id=?',(current[0],))}
      if any(indexed.get(role)!=sha(Path(path)) for role,path in assets.items()):raise ValueError('existing clip has different assets')
    self.cat.put_clip(dict(id=cid,batch=batch,local_id=local,title=meta['title'],description=meta.get('description',meta.get('summary','')),tags=meta.get('tags',[]),duration=meta['duration'],start=meta['source_start'],end=meta['source_end'],day=day))
    version=self.cat.put_version(cid,'mobile-v2',assets)
    self.c.execute('insert into desk_items values(?,?,?,?)',(cid,batch,packed(meta),version))
 def _item(self,cid):
  r=self.c.execute('select i.*,c.title,c.description,c.tags,c.day,c.duration,c.start,c.end from desk_items i join clips c on c.id=i.id where i.id=?',(cid,)).fetchone()
  if not r:raise ValueError('unknown clip')
  row=dict(r);meta=json.loads(row.pop('meta'));old=self.c.execute('select * from desk_revisions where id=? order by revision desc limit 1',(cid,)).fetchone()
  row.update(revision=old['revision'] if old else 0,state=old['state'] if old else 'pending',note=old['note'] if old else '',title=old['title'] if old else row['title'],description=old['description'] if old else row['description'],tags=json.loads(old['tags'] if old else row['tags']),source_bv=meta.get('source_bv'),original_title=meta['title'],title_prefix=meta.get('title_prefix',''))
  row['asset_ids']={}
  for a in self.c.execute('select * from assets where version_id=?',(row['version'],)):
   k=REVERSE.get(a['kind'])
   if k:row[k]=a['path'];row['asset_ids'][k]=a['id']
  return row
 def items(self,batch):return [self._item(x[0]) for x in self.c.execute('select id from desk_items where batch=? order by id',(batch,))]
 def history(self,cid):return [dict(x) for x in self.c.execute('select * from desk_revisions where id=? order by revision desc',(cid,))]
 def save(self,cid,revision,title,description,tags,note,state):
  if state not in STATES or not isinstance(title,str) or not 1<=len(title.strip())<=100 or not isinstance(description,str) or len(description)>5000 or not isinstance(note,str) or len(note)>3000 or not isinstance(tags,list) or len(tags)>30 or any(not isinstance(t,str) or len(t)>100 for t in tags):raise ValueError('invalid review')
  title=title.strip()
  with self.c:
   self.c.execute('begin immediate');row=self._item(cid)
   if row['revision']!=int(revision):raise ValueError('revision changed; refresh')
   version=row['version'];meta=json.loads(self.c.execute('select meta from desk_items where id=?',(cid,)).fetchone()[0])
   prefix=meta.get('title_prefix','')
   if prefix and not title.startswith(prefix):title=prefix+title
   if len(title)>100:raise ValueError('title too long including prefix')
   if title!=row['title']:
    self._verify(version)
    if not self.cover_factory:raise ValueError('cover generation is not configured')
    out=self.root/(cid.replace('/','_')+'-'+uuid.uuid4().hex)
    covers=self.cover_factory(meta,title,out)
    new_assets={role:row[key] for key,role in ROLES.items() if key in row}
    for key in ('cover','douyin_vertical_cover','douyin_horizontal_cover','vertical_cover'):
     if key=='vertical_cover' and key not in covers:
      new_assets.pop(ROLES[key],None);continue
     if not safe_path(covers.get(key),self.cat.roots):raise ValueError('new cover missing')
     new_assets[ROLES[key]]=covers[key]
    version=self.cat.put_version(cid,'mobile-v2',new_assets)
    if not version:raise ValueError('new version incomplete')
   if state=='approved':self._verify(version)
   prior=self.cat.get_review(version)
   if prior and prior['state']=='approved':self.cat._review(version,prior['revision'],'returned',title,description,tags)
   self.c.execute('update desk_items set version=? where id=?',(version,cid))
   self.c.execute('update clips set title=?,description=?,tags=? where id=?',(title,description,packed(tags),cid))
   self.c.execute('insert into desk_revisions values(?,?,?,?,?,?,?,?,?)',(cid,int(revision)+1,version,title,description,packed(tags),note,state,time.time()))
  return self._item(cid)
 def _verify(self,version):
  v=self.c.execute('select current from versions where id=?',(version,)).fetchone()
  a=list(self.c.execute('select id,kind,sha256,path from assets where version_id=?',(version,)))
  if not v or not v[0] or not {'video','cover16','cover3x4','cover4x3'}<={r['kind'] for r in a} or not all(self.cat.asset(r['id'],True) for r in a):raise ValueError('asset version is incomplete or changed')
  return {r['kind']:{'sha256':r['sha256'],'path':r['path']} for r in a}
 def submit(self,batch,selected):
  if not selected or len(selected)>100 or len({cid for cid,rev in selected})!=len(selected):raise ValueError('select approved clips')
  with self.c:
   self.c.execute('begin immediate');out=[]
   for cid,revision in selected:
    r=self._item(cid)
    if r['batch']!=batch or r['revision']!=int(revision) or r['state']!='approved':raise ValueError('only current approved revisions can be submitted')
    assets=self._verify(r['version']);out.append({**r,'assets':assets})
   # Identical explicit retries must return the same immutable snapshot.
   key=hashlib.sha256(packed([batch,sorted(selected)]).encode()).hexdigest()
   existing=self.c.execute('select payload from desk_submissions where id=?',(key,)).fetchone()
   if existing:
    old=json.loads(existing[0])
    for r in old['clips']:
     review=self.cat.get_review(r['version'])
     if not review or review['revision']!=r['catalog_review_revision'] or review['state']!='approved':raise ValueError('catalog review changed; resave editorial decision')
    return old
   for r in out:
    bound=self.c.execute('select * from desk_approvals where id=? and revision=?',(r['id'],r['revision'])).fetchone()
    if bound:
     prior=self.cat.get_review(r['version'])
     if not prior or prior['state']!='approved' or prior['revision']!=bound['catalog_revision'] or bound['version']!=r['version']:raise ValueError('catalog review changed; resave editorial decision')
     r['catalog_review_revision']=prior['revision'];continue
    prior=self.cat.get_review(r['version']);rev=prior['revision'] if prior else 0
    self.cat._review(r['version'],rev,'approved',r['title'],r['description'],r['tags'])
    r['catalog_review_revision']=rev+1
    self.c.execute('insert into desk_approvals values(?,?,?,?,?)',(r['id'],r['revision'],r['version'],rev+1,key))
   payload={'id':key,'batch':batch,'status':'review_submitted_not_published','clips':out}
   self.c.execute('insert into desk_submissions values(?,?,?,?)',(key,batch,time.time(),packed(payload)))
  return payload
 def submissions(self,batch):return [json.loads(x[0]) for x in self.c.execute('select payload from desk_submissions where batch=? order by created desc',(batch,))]
