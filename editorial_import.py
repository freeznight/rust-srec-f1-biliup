"""Explicitly import a completed Mobile render manifest from a local task."""
import argparse,datetime,json,re
from contextlib import closing
from pathlib import Path
from content_catalog import Catalog,safe_path,sha
from editorial_review import Desk

def import_render(cat,manifest,batch,day,prefix="",label="Live highlights",revisions=None):
    datetime.date.fromisoformat(day)
    path=safe_path(manifest,cat.roots)
    if not path:raise ValueError("manifest outside media roots")
    task=path.parent
    if batch!=task.name:raise ValueError("batch must match the source task directory for stable catalog identity")
    rows=json.loads(path.read_text(encoding="utf8"))
    if not isinstance(rows,list) or not 1<=len(rows)<=100:raise ValueError("expected 1–100 private drafts")
    source=safe_path(task/"source.json",cat.roots)
    if not source:raise ValueError("source receipt unavailable")
    source_meta=json.loads(source.read_text(encoding="utf8"))
    from clip_prepare import verify_source
    if not safe_path(source_meta.get("source"),cat.roots):raise ValueError("source outside media roots")
    verify_source(source_meta)
    source_hash=sha(source)
    for row in rows:
        cid=row["id"]
        if not re.fullmatch(r"clip\d+",cid):raise ValueError("invalid clip id")
        frame=safe_path(task/"cover_source_clean"/(cid+"_frame.jpg"),cat.roots)
        if not frame:raise ValueError("original cover frame unavailable")
        cover_dir=task/"short_subtitles_mobile_v2"/"platform_covers"
        row.update(source_day=day,title_prefix=prefix,cover_label=label,source_meta=str(source),source_meta_sha256=source_hash,cover_frame=str(frame),cover_frame_sha256=sha(frame),
            douyin_vertical_cover=str(cover_dir/(cid+"_cover_3x4.jpg")),douyin_horizontal_cover=str(cover_dir/(cid+"_cover_4x3.jpg")),subtitle=str(task/"selected_subtitles"/(cid+".srt")),source_bv=source_meta.get("bv"))
    desk=Desk(cat,revisions or cat.path.parent/"revisions",None)
    desk.import_batch(batch,rows)
    return len(desk.items(batch))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--media-root",type=Path,action="append",required=True);p.add_argument("--manifest",type=Path,required=True);p.add_argument("--batch",required=True);p.add_argument("--source-day",required=True)
    p.add_argument("--title-prefix",default="");p.add_argument("--cover-label",default="Live highlights")
    a=p.parse_args()
    with closing(Catalog(a.db,a.media_root)) as cat:print(import_render(cat,a.manifest,a.batch,a.source_day,a.title_prefix,a.cover_label),"private review items; no upload")
if __name__=="__main__":main()
