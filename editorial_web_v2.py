"""Simplified one-submit workbench, with local and server draft recovery."""
import argparse,json,secrets
from pathlib import Path
from contextlib import closing
from urllib.parse import urlsplit,parse_qs
from content_catalog import Catalog
from editorial_review import Desk,STATES
from editorial_cover import RealCovers
from editorial_draft import DraftDesk
from http.server import ThreadingHTTPServer
import socket
from workbench import make_handler
from workbench import page,e,link
CSS2='''<style>.sticky{position:sticky;top:0;z-index:5;background:#fff;border:1px solid #b8c7d8;border-radius:10px;padding:12px;margin-bottom:12px;display:flex;gap:12px;flex-wrap:wrap;align-items:center}.sticky strong{flex:1}.card{display:grid;grid-template-columns:minmax(200px,255px) 1fr;gap:16px;scroll-margin-top:90px}.card video{width:100%;max-height:410px}.field{display:grid;gap:6px;margin:10px 0}.decision{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}.decision label{border:1px solid #b5c1d1;border-radius:7px;padding:8px 12px;cursor:pointer}.decision input:checked+span{font-weight:bold;color:#1e528b}.decision label:has(input:checked){background:#deedff;border-color:#407ebd}.note{color:#5a6c83}.saved{color:#107046}.problem{color:#b62e1d}.covers img{max-height:155px;object-fit:contain}.card h2{margin:0;font-size:20px}.card input[type=text]{width:100%}#result{white-space:pre-wrap}.card details{margin:10px 0}.dirty{border-left:4px solid #e89d37}.busy{opacity:.65;pointer-events:none}@media(max-width:700px){.card{grid-template-columns:1fr}.sticky{position:static}.card video{max-height:55vh}}</style>'''
class ExclusiveServer(ThreadingHTTPServer):
 allow_reuse_address=False
 def server_bind(self):
  if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
  super().server_bind()
def hms(s):
 s=int(s or 0);return f"{s//3600:02}:{s//60%60:02}:{s%60:02}"
def submissions_html(d,batch):
 out=['<div class=box><a href="'+e(link('/desk',batch=batch))+'">Back to review</a><h2>Submitted review snapshots (not publication)</h2>']
 for p in d.submissions(batch):
  out.append('<h3>'+e(p['id'][:12])+'</h3><ul>')
  for r in p['clips']:out.append('<li>'+e(r['title'])+' | revision '+e(r['revision'])+' | '+e(r['note'])+'</li>')
  out.append('</ul>')
 return page(''.join(out)+'</div>')

def render(draft,batch,token):
 d=draft.d;batches=[x[0] for x in d.c.execute('select distinct batch from desk_items order by batch desc')]
 if not batches:return page('<div class=box>暂无私有草稿</div>')
 batch=batch or batches[0]
 if batch not in batches:raise ValueError('unknown batch')
 drafts=draft.drafts(batch);items=d.items(batch)
 out=[f'<h2>切片批次审核</h2><div id=desk data-batch="{e(batch)}" data-token="{e(token)}"><form method=get action=/desk class="filters box"><label>批次<select name=batch>']
 out.extend(f'<option value="{e(b)}" {"selected" if b==batch else ""}>{e(b)}</option>' for b in batches)
 out.append('</select></label><button>打开</button></form><p>边看边改，自动保留。选择通过、不上传、需要修改或待审，最后一次提交；不自动公开发布。</p>')
 out.append('<div class=sticky><strong id=counts>载入中…</strong><span id=save-status aria-live=polite>草稿已载入</span><button type=button id=all-approve class=btn-secondary>全部设为通过</button><button type=button id=submit>一次提交审核结果</button></div><div id=result role=status></div>')
 for r in items:
  cid=r['id'];pending=drafts.get(cid);v=pending or r;url=lambda k:e(link('/asset',id=r['asset_ids'][k]));rev=v['revision'];state=v['state']
  out.append(f'<article class="box card" data-id="{e(cid)}" data-revision="{rev}" data-base-revision="{r["revision"]}" data-state="{e(state)}"><div><video controls playsinline preload="none" poster="{url("douyin_vertical_cover")}" src="{url("video")}"></video><div class=muted>{e(r["day"])} · {hms(r["start"])}–{hms(r["end"])} · {r["duration"]:.1f}秒</div></div><div><h2>{e(cid.split("/")[-1])}</h2><label class=field>标题<input type=text data-field=title maxlength=100 value="{e(v["title"])}"></label><div class=decision>')
  for k,label in [('approved','通过／准备上传'),('skip','不上传'),('revise','需要修改'),('pending','待审')]:
   out.append(f'<label><input type=radio name="{e(cid)}-decision" value="{k}" {"checked" if state==k else ""}><span>{label}</span></label>')
  out.append(f'</div><label class=field>意见（可不填）<textarea data-field=note rows=2 placeholder="字幕、封面、剪辑边界或其他意见">{e(v["note"])}</textarea></label><details><summary>简介、标签、封面</summary><label class=field>简介<textarea data-field=description rows=2>{e(v["description"])}</textarea></label><label class=field>标签<input type=text data-field=tags value="{e(",".join(v["tags"]))}"></label><div class=covers>')
  for key,label in [('cover','B站16:9'),('douyin_vertical_cover','抖音3:4'),('douyin_horizontal_cover','抖音4:3')]:
   out.append(f'<figure><a href="{url(key)}"><img loading=lazy src="{url(key)}" alt="{e(label)}"></a><figcaption>{e(label)}</figcaption></figure>')
  out.append('</div><small>标题改动将在提交时生成新封面；原视频不修改。</small></details>')
  if r['original_title']!=r['title']:out.append(f'<p class=muted>原始标题：{e(r["original_title"])}</p>')
  draft_history=draft.draft_history(cid)
  if draft_history:
   out.append('<details><summary>Saved draft history</summary>')
   for record in draft_history[:10]:out.append('<p>'+e(record['title'])+' | '+e(record['note'])+'</p>')
   out.append('</details>')
  history=d.history(cid)
  if history:
   out.append('<details><summary>Revision history</summary>')
   for record in history:out.append('<p>#'+e(record['revision'])+' | '+e(record['state'])+' | '+e(record['title'])+' | '+e(record['note'])+'</p>')
   out.append('</details>')
  for receipt in d.cat.latest([cid]).get(cid,[]):
   out.append('<p class=muted>'+e(receipt['platform'])+' | '+e(receipt['state'])+' | '+e(receipt['remote_id'])+(' (different version)' if receipt['version_id']!=r['version'] else '')+'</p>')
  out.append('<small class=card-status aria-live=polite></small></div></article>')
 out.append('<div class=box><a href="'+e(link('/desk/submissions',batch=batch))+'">查看已提交的审核清单</a> · 未提交的草稿自动保留</div></div><script src="/desk.js" defer></script>')
 return page(''.join(out)).replace('v0.3','v0.5',1).replace('</style>','</style>'+CSS2,1)
def make_handler_v2(db,roots,port,token,revision_root,cover_factory):
 Base=make_handler(db,roots,port,token);host=f'127.0.0.1:{port}'
 class Handler(Base):
  def reply(self,s,status=200):
   # Permit only this same-origin script; retain the other original restrictions.
   if 'src="/desk.js"' not in s:return super().reply(s.replace('</nav>','<a href="/desk">Review desk</a></nav>',1),status)
   s=s.replace('</nav>','<a href="/desk">批次审核</a></nav>',1);b=s.encode('utf8')
   self.send_response(status);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; img-src 'self'; media-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'");self.end_headers();self.wfile.write(b)
  def do_GET(self):
   u=urlsplit(self.path)
   if u.path not in ('/desk','/desk.js','/desk/submissions'):return super().do_GET()
   if self.headers.get('Host')!=host:return self.send_error(403)
   if u.path=='/desk.js':
    b=Path(__file__).with_name('desk.js').read_bytes();self.send_response(200);self.send_header('Content-Type','application/javascript; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(b);return
   try:
    with closing(Catalog(db,roots)) as cat:
     d=Desk(cat,revision_root,cover_factory);batch=parse_qs(u.query).get('batch',[''])[0]
     return self.reply(submissions_html(d,batch) if u.path=='/desk/submissions' else render(DraftDesk(d),batch,token))
   except Exception:return self.send_error(503)
  def do_POST(self):
   if self.path not in ('/desk/draft','/desk/commit'):return super().do_POST()
   if self.headers.get('Host')!=host or self.headers.get('Origin')!='http://'+host:return self.send_error(403)
   try:
    n=int(self.headers.get('Content-Length','0'))
    if not 0<n<=400000 or self.headers.get('Content-Type','').split(';')[0]!='application/json':return self.send_error(400)
    payload=json.loads(self.rfile.read(n))
    if not secrets.compare_digest(payload.get('token',''),token):return self.send_error(403)
    with closing(Catalog(db,roots)) as cat:
     draft=DraftDesk(Desk(cat,revision_root,cover_factory))
     result={'saved':len(draft.store(payload['batch'],payload['rows']))} if self.path=='/desk/draft' else draft.commit(payload['batch'],payload['rows'])
    code=200
   except Exception as ex:code=409;result={'error':str(ex)[:300] or type(ex).__name__}
   b=json.dumps(result,ensure_ascii=False).encode('utf8');self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 return Handler
def main():
 p=argparse.ArgumentParser();p.add_argument('--db',type=Path,required=True);p.add_argument('--media-root',type=Path,action='append',required=True);p.add_argument('--revisions',type=Path,required=True);p.add_argument('--config',type=Path,required=True);p.add_argument('--port',type=int,default=7228);a=p.parse_args()
 with ExclusiveServer(('127.0.0.1',a.port),make_handler_v2(a.db,a.media_root,a.port,secrets.token_urlsafe(32),a.revisions,RealCovers(a.config,a.media_root))) as s:s.serve_forever()
if __name__=='__main__':main()
