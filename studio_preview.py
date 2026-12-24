"""Optional loopback-only, read-only status view. No credentials or mutations."""
import argparse
import html
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from clip_monitor import load_clip_monitor

LIMIT=100

def snapshot(ledger, clips_root=None):
    ledger=Path(ledger).resolve()
    result={"recordings":[],"recording_storage":"offline"}
    if ledger.is_file():
        try:
            with closing(sqlite3.connect(ledger.as_uri()+"?mode=ro",uri=True,timeout=3)) as c:
                c.row_factory=sqlite3.Row
                c.execute("pragma query_only=on")
                result["recordings"]=[dict(r) for r in c.execute("select sid,title,status,start_ms,bv,updated from sessions order by start_ms desc limit ?",(LIMIT,))]
                result["recording_storage"]="online"
        except sqlite3.Error:
            result["recording_storage"]="unavailable"
    clips=load_clip_monitor(clips_root)
    # Only display the needed metadata; do not expose resources or account details.
    result.update(clip_storage=clips["clip_storage"],clip_count=len(clips["clips"]),clips=[{k:r.get(k) for k in ("id","title","source","state","bv")} for r in clips["clips"][:LIMIT]])
    return result

def render(s):
    def e(x):return html.escape(str(x if x is not None else ""),quote=True)
    def table(rows, keys):
        return "<table><thead><tr>"+"".join(f"<th>{e(k)}</th>" for k in keys)+"</tr></thead><tbody>"+"".join("<tr>"+"".join(f"<td>{e(r.get(k))}</td>" for k in keys)+"</tr>" for r in rows)+"</tbody></table>"
    return ("<!doctype html><html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>F1 Studio (preview)</title>"
            "<style>body{font:15px system-ui;margin:2rem;color:#172238;background:#f5f7fb}table{width:100%;background:white;border-collapse:collapse;overflow-wrap:anywhere}td,th{padding:.6em;text-align:left;border-bottom:1px solid #dae0ea}h2{margin-top:2rem}small{color:#596477}</style>"
            "<h1>F1 Studio <small>read-only preview</small></h1><p>Local only. Latest 100 per list; refresh manually. No upload or configuration controls.</p>"
            f"<h2>Recordings ({e(s['recording_storage'])})</h2>"+table(s['recordings'],('title','sid','status','bv','updated'))+
            f"<h2>Clips ({e(s['clip_storage'])}; {e(s['clip_count'])} total)</h2>"+table(s['clips'],('title','source','state','bv'))+"</html>")

def make_handler(ledger, clips_root, port):
    allowed=f"127.0.0.1:{port}"
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get('Host')!=allowed:
                self.send_error(403);return
            if self.path!='/':
                self.send_error(404);return
            payload=render(snapshot(ledger,clips_root)).encode('utf8')
            self.send_response(200)
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Content-Length',str(len(payload)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers();self.wfile.write(payload)
    return Handler

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ledger',type=Path,default=Path(__file__).with_name('sessions.sqlite3'))
    p.add_argument('--clips-root',type=Path)
    p.add_argument('--port',type=int,default=7221)
    a=p.parse_args()
    if not 1<=a.port<=65535:p.error('invalid port')
    print(f'Local read-only preview: http://127.0.0.1:{a.port}/',flush=True)
    with ThreadingHTTPServer(('127.0.0.1',a.port),make_handler(a.ledger,a.clips_root,a.port)) as server:
        server.serve_forever()

if __name__=='__main__':main()
