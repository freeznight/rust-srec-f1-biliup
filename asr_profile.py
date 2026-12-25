"""Reusable local ASR input identity and conservative GPU admission checks."""
import json,math,subprocess,sqlite3
from contextlib import closing
from pathlib import Path

def stat_identity(p):
 p=Path(p).resolve(strict=True)
 if not p.is_file():raise ValueError("input must be a local file")
 s=p.stat();return dict(path=str(p),size=s.st_size,mtime_ns=s.st_mtime_ns)

def fingerprint(source,audio,model_files,provider):
 return dict(source=stat_identity(source),audio=stat_identity(audio),models=[stat_identity(m) for m in model_files],provider=provider)

def verify_audio_receipt(source,audio):
 s=stat_identity(source);a=stat_identity(audio);j=json.loads(Path(audio).with_suffix('.json').read_text(encoding='utf8'));i=j['identity']
 try:
  valid=Path(i['source']).resolve()==Path(s['path']) and i['size']==s['size'] and i['mtime_ns']==s['mtime_ns'] and j['file_size']==a['size'] and 0<float(j['source_audio_duration']) and math.isfinite(float(j['output_audio_duration'])) and abs(float(j['source_audio_duration'])-float(j['output_audio_duration']))<=.05
 except (KeyError,TypeError,ValueError):valid=False
 if not valid:raise ValueError('processed audio receipt does not match source')

def gpu_available(output,min_free=2500,max_util=75):
 try:
  free,util=map(float,output.strip().splitlines()[0].split(','))
  return math.isfinite(free) and math.isfinite(util) and free>=min_free and 0<=util<=max_util
 except (ValueError,IndexError,TypeError):return False

def require_idle_gpu(min_free=2500,max_util=75):
 try:
  out=subprocess.check_output(['nvidia-smi','--query-gpu=memory.free,utilization.gpu','--format=csv,noheader,nounits'],text=True,encoding='utf8',timeout=10)
 except (OSError,subprocess.SubprocessError):raise RuntimeError('Cannot verify GPU availability')
 if not gpu_available(out,min_free,max_util):raise RuntimeError('GPU busy or insufficient free VRAM; defer ASR/align task')

def require_recorder_idle(db):
 if db is None:return
 with closing(sqlite3.connect(Path(db).resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=5)) as c:
  if c.execute("select 1 from live_sessions where end_time is null limit 1").fetchone():raise RuntimeError("recording active; defer clip work")
