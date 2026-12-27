"""Regenerate all title-bearing covers from a hash-bound original frame, locally."""
import json,shutil,subprocess,sys
from pathlib import Path
from PIL import Image
from content_catalog import safe_path,sha
from clip_prepare import verify_source

class RealCovers:
    def __init__(self,config,roots):
        self.config=Path(config).resolve(strict=True)
        self.roots=tuple(Path(p).resolve() for p in roots)
        self.scripts=Path(__file__).resolve().parent
    def __call__(self,meta,title,out):
        frame=safe_path(meta.get("cover_frame"),self.roots)
        source_meta=safe_path(meta.get("source_meta"),self.roots)
        if not frame or not source_meta or sha(frame)!=meta.get("cover_frame_sha256") or sha(source_meta)!=meta.get("source_meta_sha256"):
            raise ValueError("original frame/source receipt missing or changed")
        source_data=json.loads(source_meta.read_text(encoding="utf8"))
        if not safe_path(source_data.get("source"),self.roots):raise ValueError("source outside configured roots")
        verify_source(source_data)
        cid=meta["id"]
        out=Path(out).resolve()
        if not any(out.is_relative_to(root) for root in self.roots):raise ValueError("revision folder outside configured roots")
        out.mkdir(parents=True,exist_ok=False);(out/"cover_source_clean").mkdir()
        target=out/"cover_source_clean"/(cid+"_frame.jpg")
        shutil.copy2(frame,target);shutil.copy2(source_meta,out/"source.json")
        if sha(target)!=meta["cover_frame_sha256"] or sha(out/"source.json")!=meta["source_meta_sha256"]:raise ValueError("frame/source changed while copying")
        (out/"alignment_prepared.json").write_text(json.dumps({"clips":[dict(id=cid,title=title,start=meta["source_start"],duration=meta["duration"])]},ensure_ascii=False),encoding="utf8")
        # Use the exact same platform rendering entry points as the initial private drafts.
        common=["--task",str(out),"--config",str(self.config),"--label",meta.get("cover_label","Live highlights"),"--output",str(out)]
        for script,extra in (("clip_cover_standard.py",["--reuse-frames"]),("clip_cover_mobile.py",[])):
            subprocess.run([sys.executable,"-X","utf8",str(self.scripts/script),*common,*extra],check=True,timeout=120,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        results={"cover":out/(cid+"_cover.jpg"),"vertical_cover":out/(cid+"_cover_9x16.jpg"),"douyin_vertical_cover":out/(cid+"_cover_3x4.jpg"),"douyin_horizontal_cover":out/(cid+"_cover_4x3.jpg")}
        for p,size in zip(results.values(),[(1280,720),(1080,1920),(1080,1440),(1440,1080)]):
            with Image.open(p) as image:
                if image.size!=size:raise ValueError("cover size mismatch")
                image.verify()
        return {k:str(p) for k,p in results.items()}
