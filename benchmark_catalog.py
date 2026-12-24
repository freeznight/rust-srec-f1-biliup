"""Deterministic scale exercise: synthetic rows only, no media/accounts."""
import argparse,statistics,tempfile,time,uuid
from pathlib import Path
from contextlib import closing
from content_catalog import Catalog
def benchmark(sessions=1000,clips=10000,rounds=40):
    if not 1<=sessions<=10000 or not 1<=clips<=100000 or rounds<2:raise ValueError("invalid benchmark sizes")
    with tempfile.TemporaryDirectory() as d, closing(Catalog(Path(d)/"scale.sqlite")) as c:
        t=time.perf_counter();ids=[]
        with c.c:
            for i in range(sessions):
                sid=str(uuid.UUID(int=i+1));ids.append(sid)
                c.put_session(dict(id=sid,title=f"Demo session {i}",streamer=f"Demo {i%10}",start_ms=i,day="2026-01-01",status="submitted"))
            for i in range(clips):
                cid=f"demo/clip{i:06d}";c.put_clip(dict(id=cid,batch="demo",local_id=f"clip{i:06d}",session_id=ids[i%sessions],title=f"Demo clip {i}",description="synthetic",tags=[],duration=30,day="2026-01-01"))
                if i%2==0:c.put_receipt(cid,"bilibili","public_verified","synthetic",str(i),None,"fixture",10)
                if i%3==0:c.put_receipt(cid,"douyin","creator_verified","synthetic",str(i),None,"fixture",20)
        ingest=time.perf_counter()-t;times=[]
        assert c.list_clips()["total"]==clips and c.list_sessions()["total"]==sessions
        for i in range(rounds):
            t=time.perf_counter()
            if i%4==0:r=c.list_clips(page=1+i%7,limit=30)
            elif i%4==1:r=c.list_clips(q="Demo clip",streamer="Demo 1",limit=30)
            elif i%4==2:r=c.list_clips(platform="bilibili",platform_state="public_verified",limit=30)
            else:r=c.list_sessions(streamer="Demo 2",limit=30)
            assert len(r["rows"])<=30
            times.append(1000*(time.perf_counter()-t))
        return dict(sessions=sessions,clips=clips,ingest_seconds=round(ingest,3),query_median_ms=round(statistics.median(times),3),query_p95_ms=round(sorted(times)[int(.95*(len(times)-1))],3),query_max_ms=round(max(times),3))
if __name__=="__main__":
    import json
    print(json.dumps(benchmark()))
