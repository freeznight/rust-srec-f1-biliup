"""Import local publication-ledger evidence into the exact catalog version; never send."""
import argparse,json,sqlite3
from contextlib import closing
from pathlib import Path
from content_catalog import Catalog,digest
from publish_contract import _check_intent,REQUIRED
STATES={"sending":"sending","unknown":"needs_review","submitted_unverified":"submitted","cover_unverified":"cover_unverified","creator_verified":"creator_verified","public_verified":"public_verified"}

def import_receipts(cat,conn):
    conn.row_factory=sqlite3.Row
    schema=conn.execute("select value from publication_meta where key='schema'").fetchone()
    if not schema or schema[0]!="1":raise ValueError("not a publication ledger")
    count=0
    with cat.c:
        cat.c.execute("begin immediate")
        for job in conn.execute("select * from publication_jobs"):
            intent=json.loads(job["intent"]);_check_intent(intent)
            if (job["request_id"],job["clip_id"],job["platform"])!=(intent["request_id"],intent["clip_id"],intent["platform"]):
                raise ValueError("ledger job identity mismatch")
            platform=intent["platform"];asset_set=intent["assets"]
            if platform not in REQUIRED or set(asset_set)!=set(REQUIRED[platform]):raise ValueError("required asset roles mismatch")
            version=cat.c.execute("select * from versions where id=? and clip_id=?",(intent["version_id"],intent["clip_id"])).fetchone()
            if not version or version["kind"]!="mobile-v2" or version["video_sha"]!=asset_set["video"]["sha256"]:raise ValueError("unknown catalog video version")
            for role,asset in asset_set.items():
                row=cat.c.execute("select * from assets where id=? and version_id=? and kind=?",(asset["id"],intent["version_id"],role)).fetchone()
                if not row or row["sha256"]!=asset["sha256"]:raise ValueError("receipt asset identity mismatch")
            review=cat.c.execute("select * from reviews where version_id=? and revision=?",(intent["version_id"],intent["review_revision"])).fetchone()
            if not review or review["state"]!="approved" or (review["title"],review["description"],json.loads(review["tags"]))!=(intent["title"],intent["description"],intent["tags"]):raise ValueError("receipt review identity mismatch")
            event=conn.execute("select * from publication_events where request_id=? order by seq desc limit 1",(job["request_id"],)).fetchone()
            raw=job["state"];remote=job["remote_id"]
            if raw not in STATES or not event or (event["state"],event["remote_id"])!=(raw,remote):raise ValueError("inconsistent publication state")
            evidence=json.loads(event["evidence"])
            if raw in ("creator_verified","public_verified") and (not remote or evidence.get("creator_verified") is not True or set(evidence.get("verified_covers",[]))!=set(REQUIRED[platform])-{"video"} or (raw=="public_verified" and evidence.get("public_verified") is not True)):
                raise ValueError("remote verification evidence incomplete")
            if raw=="submitted_unverified" and not remote:raise ValueError("submitted receipt lacks remote identity")
            origin="publication_contract:"+job["request_id"]
            latest=cat.c.execute("select max(observed) from receipts where origin=?",(origin,)).fetchone()[0]
            if latest is not None and latest>=event["observed"]:continue
            key=digest([job["request_id"],event["seq"],raw,remote,event["observed"]])
            inserted=cat.c.execute("""insert or ignore into receipts(event_key,clip_id,platform,version_id,state,raw_state,remote_id,expected_sha,origin,priority,observed)
                values(?,?,?,?,?,?,?,?,?,?,?)""",(key,intent["clip_id"],platform,intent["version_id"],STATES[raw],raw,remote,version["video_sha"],origin,100,event["observed"]))
            count+=inserted.rowcount
    return count

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--catalog",type=Path,required=True);p.add_argument("--ledger",type=Path,required=True);p.add_argument("--media-root",type=Path,action="append",required=True);a=p.parse_args()
    if not a.catalog.is_file() or not a.ledger.is_file() or a.catalog.samefile(a.ledger):p.error("existing independent catalog and publication ledger required")
    with closing(Catalog(a.catalog,a.media_root)) as cat,closing(sqlite3.connect(a.ledger.resolve().as_uri()+"?mode=ro",uri=True)) as conn:
        conn.execute("begin")
        print(import_receipts(cat,conn),"local receipt snapshots imported; no upload")
if __name__=="__main__":main()
