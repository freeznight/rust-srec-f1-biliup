"""Persist unsent edits before submission; idempotent single-submit workflow."""
import json,time,hashlib
from editorial_review import STATES,packed
FIELDS=('id','revision','title','description','tags','note','state')
class DraftDesk:
 def __init__(self,desk):
  self.d=desk;self.c=desk.c
  self.c.execute('create table if not exists desk_drafts(id text primary key references desk_items(id),batch text,payload text,updated real)')
  self.c.execute('create table if not exists desk_draft_history(seq integer primary key,id text references desk_items(id),snapshot text unique,payload text,updated real)');self.c.commit()
 def drafts(self,batch):return {x['id']:json.loads(x['payload']) for x in self.c.execute('select id,payload from desk_drafts where batch=?',(batch,))}
 def draft_history(self,cid):return [json.loads(x[0]) for x in self.c.execute('select payload from desk_draft_history where id=? order by seq desc limit 50',(cid,))]
 def clean(self,batch,row):
  if not isinstance(row,dict) or any(k not in row for k in FIELDS):raise ValueError('missing review field')
  row={k:row[k] for k in FIELDS};current=self.d._item(row['id'])
  if current['batch']!=batch or type(row['revision']) is not int or row['revision']<0 or row['state'] not in STATES:raise ValueError('invalid review revision/status')
  if not isinstance(row['title'],str) or len(row['title'])>100 or not isinstance(row['description'],str) or len(row['description'])>5000 or not isinstance(row['note'],str) or len(row['note'])>3000 or not isinstance(row['tags'],list) or len(row['tags'])>30 or any(not isinstance(t,str) or len(t)>100 for t in row['tags']):raise ValueError('invalid review fields')
  row['title']=row['title'].strip()
  prefix=current.get('title_prefix','')
  if row['title'] and prefix and not row['title'].startswith(prefix):row['title']=prefix+row['title']
  if len(row['title'])>100:raise ValueError('title too long including prefix')
  return row
 def store(self,batch,rows):
  if not isinstance(rows,list) or len(rows)>100 or len({r['id'] for r in rows})!=len(rows):raise ValueError('invalid batch edits')
  with self.c:
   self.c.execute('begin immediate')
   clean=[self.clean(batch,r) for r in rows]
   for r in clean:
    payload=packed(r);digest=hashlib.sha256(payload.encode()).hexdigest()
    self.c.execute('insert or ignore into desk_draft_history(id,snapshot,payload,updated) values(?,?,?,?)',(r['id'],digest,payload,time.time()))
    self.c.execute('insert into desk_drafts values(?,?,?,?) on conflict(id) do update set payload=excluded.payload,updated=excluded.updated',(r['id'],batch,payload,time.time()))
  return clean
 def commit(self,batch,rows):
  rows=self.store(batch,rows);errors={};saved={}
  for r in rows:
   cid=r['id'];cur=self.d._item(cid)
   try:
    same=all(cur[k]==r[k] for k in ('title','description','tags','note','state'))
    # Retrying after a disconnected response is safe if content is identical.
    if not same:
     if cur['revision']!=r['revision']:raise ValueError('其他窗口已修改，请保留你的编辑并重新确认')
     cur=self.d.save(cid,r['revision'],r['title'],r['description'],r['tags'],r['note'],r['state'])
    with self.c:self.c.execute('delete from desk_drafts where id=? and payload=?',(cid,packed(r)))
    saved[cid]={'revision':cur['revision'],'state':cur['state'],'title':cur['title'],'version':cur['version']}
   except Exception as ex:errors[cid]=str(ex)[:300] or type(ex).__name__
  submission=None
  if not errors:
   sel=[(cid,v['revision']) for cid,v in saved.items() if v['state']=='approved']
   if sel:
    try:submission=self.d.submit(batch,sel)
    except Exception as ex:errors['batch']=str(ex)[:300]
  return {'errors':errors,'saved':saved,'submission':submission}
