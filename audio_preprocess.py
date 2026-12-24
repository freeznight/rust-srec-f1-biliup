"""Audio-only preprocessing for completed, synchronized recordings.
Bounded memory: two seconds of context around fixed-size blocks, continuous FFT denoiser.
"""
from pathlib import Path
import json, subprocess as sp, os, time, uuid
import numpy as np
from scipy import signal,ndimage
SR=48000; HOP=4800; HFHOP=960; CHANNELS=2; CONTEXT=2*SR
VERSION='f1-light-audio-v1'
FF='ffmpeg'
PROBE='ffprobe'
DENOISE='aformat=sample_rates=48000:channel_layouts=stereo,apad=pad_len=1200,afftdn=nr=15:nf=-40:tn=1:gs=4,atrim=start_sample=1200,asetpts=PTS-STARTPTS'
FLAGS=getattr(sp,'CREATE_NO_WINDOW',0)|getattr(sp,'BELOW_NORMAL_PRIORITY_CLASS',0)
def _db(x):
 return 20*np.log10(np.maximum(x,1e-12))
def _k(x):
 y=signal.lfilter([1.53512485958697,-2.69169618940638,1.19839281085285],[1,-1.69065929318241,.73248077421585],x,axis=0)
 return signal.lfilter([1,-2,1],[1,-1.99004745483398,.99007225036621],y,axis=0)
def process_block(raw,den):
 n=len(raw)
 if raw.shape!=den.shape or raw.ndim!=2 or raw.shape[1]!=2:raise ValueError('PCM mismatch')
 if n==0:return raw.astype('<f4')
 pad=(-n)%HOP
 raw=np.pad(raw,((0,pad),(0,0)),mode='edge');den=np.pad(den,((0,pad),(0,0)),mode='edge')
 k=_k(den).reshape(-1,HOP,2)
 power=np.mean(np.sum(k*k,axis=2),axis=1)
 level=-.691+10*np.log10(np.maximum(power,1e-15))
 env=ndimage.median_filter(level,size=5,mode='nearest')
 g=np.clip(-20-env,-12,14);g=np.sign(g)*np.maximum(0,np.abs(g)-1)
 gate=np.clip((env+48)/8,0,1)
 g=ndimage.gaussian_filter1d(np.minimum(g,0)+np.maximum(g,0)*gate,sigma=1.35,mode='nearest')
 sos=signal.butter(4,3000,fs=SR,output='sos')
 low=signal.sosfiltfilt(sos,den,axis=0).astype('<f4');high=den-low
 rh=raw-signal.sosfiltfilt(sos,raw,axis=0).astype('<f4')
 r=_db(np.sqrt(np.mean(rh.reshape(-1,HFHOP,2)**2,axis=(1,2))))
 baseline=ndimage.median_filter(r,size=21,mode='nearest')
 protect=np.clip((r-baseline-9)/7,0,1)*np.clip((r+55)/7,0,1)
 protect=ndimage.gaussian_filter1d(ndimage.maximum_filter1d(protect,size=5,mode='nearest'),sigma=.8,mode='nearest')
 idx=np.arange(len(den))
 gg=np.interp(idx,np.arange(len(g))*HOP+HOP/2,g)
 q=np.interp(idx,np.arange(len(protect))*HFHOP+HFHOP/2,protect)
 hg=gg-q*np.maximum(gg,0)
 return (low*10**(gg[:,None]/20)+high*10**(hg[:,None]/20)).astype('<f4')[:n]
def _audio(path):
 p=sp.run([PROBE,'-v','error','-select_streams','a:0','-show_entries','stream=codec_name,start_time,duration,sample_rate,channels:format=duration','-of','json',str(path)],capture_output=True,check=True,creationflags=FLAGS,timeout=30)
 info=json.loads(p.stdout);a=info['streams'][0]
 return float(a.get('start_time',0)),float(a.get('duration',info['format']['duration'])),a
def _read(pipe,frames):
 b=pipe.read(frames*8)
 if len(b)%8:raise RuntimeError('partial PCM sample')
 return np.frombuffer(b,dtype='<f4').reshape(-1,2)
def process_file(source,dest,chunk_seconds=30,allow_source_offset=False):
 source=Path(source).resolve();dest=Path(dest).resolve()
 if source==dest or chunk_seconds<1 or int(chunk_seconds)!=chunk_seconds or chunk_seconds>60:raise ValueError('invalid audio destination or chunk size')
 if not source.is_file():raise FileNotFoundError(source)
 stat=source.stat()
 identity={'source':str(source),'size':stat.st_size,'mtime_ns':stat.st_mtime_ns,'algorithm':VERSION}
 receipt=dest.with_suffix('.json');start,duration,a=_audio(source)
 if abs(start)>.025 and not allow_source_offset:raise ValueError(f'source audio starts at {start}s: not synchronized')
 if dest.exists() or receipt.exists():
  if not (dest.is_file() and receipt.is_file()):raise FileExistsError('unpaired preprocessed audio')
  j=json.loads(receipt.read_text(encoding='utf8'))
  if j.get('identity')!=identity or j.get('file_size')!=dest.stat().st_size:raise ValueError('preprocessed audio identity mismatch')
  ds,dd,da=_audio(dest)
  if abs(ds)>.025 or abs(dd-duration)>.05 or da['codec_name']!='aac':raise ValueError('cached audio timing mismatch')
  return j
 dest.parent.mkdir(parents=True,exist_ok=True)
 tmp=dest.with_name(dest.stem+'.'+uuid.uuid4().hex+'.partial.m4a')
 log=dest.with_suffix('.log')
 chunk=chunk_seconds*SR;empty=np.empty((0,2),dtype='<f4')
 n=0;chunks=0;t=time.monotonic()
 processes=[]
 try:
  with log.open('ab') as err:
   def decoder(filt=None):
    args=[FF,'-hide_banner','-loglevel','error','-nostdin','-i',str(source),'-map','0:a:0','-vn']
    if filt:args+=['-af',filt]
    args+=['-ar','48000','-ac','2','-f','f32le','pipe:1']
    pr=sp.Popen(args,stdout=sp.PIPE,stderr=err,stdin=sp.DEVNULL,creationflags=FLAGS,encoding=None,text=False);processes.append(pr);return pr
   raw=decoder();dn=decoder(DENOISE)
   enc=sp.Popen([FF,'-hide_banner','-loglevel','error','-n','-f','f32le','-ar','48000','-ac','2','-i','pipe:0','-af','alimiter=limit=0.75:attack=5:release=60:level=false:latency=true','-c:a','aac','-b:a','192k','-movflags','+faststart',str(tmp)],stdin=sp.PIPE,stderr=err,stdout=sp.DEVNULL,creationflags=FLAGS,encoding=None,text=False);processes.append(enc)
   prev_r=prev_d=empty
   cur_r=_read(raw.stdout,chunk+CONTEXT);cur_d=_read(dn.stdout,chunk+CONTEXT)
   while len(cur_r):
    if len(cur_r)!=len(cur_d):raise RuntimeError(f'denoiser sample count mismatch {len(cur_r)} {len(cur_d)}')
    take=min(chunk,len(cur_r))
    rr=np.concatenate([prev_r,cur_r]);dd=np.concatenate([prev_d,cur_d])
    y=process_block(rr,dd)[len(prev_r):len(prev_r)+take]
    enc.stdin.write(y.tobytes())
    n+=take;chunks+=1
    if chunks%5==0:print('audio preprocess',round(n/SR,2),'/',round(duration,2),'s',flush=True)
    prev_r=rr[max(0,len(prev_r)+take-CONTEXT):len(prev_r)+take].copy();prev_d=dd[max(0,len(prev_d)+take-CONTEXT):len(prev_d)+take].copy()
    cur_r=cur_r[take:];cur_d=cur_d[take:]
    need=chunk+CONTEXT-len(cur_r)
    cur_r=np.concatenate([cur_r,_read(raw.stdout,need)])
    cur_d=np.concatenate([cur_d,_read(dn.stdout,need)])
   if len(cur_d) or _read(dn.stdout,1).size:raise RuntimeError('denoiser produced extra audio')
   raw.stdout.close();dn.stdout.close();enc.stdin.close()
   for pr in processes:
    if pr.wait(timeout=120):raise RuntimeError('ffmpeg audio preprocessing failed; see log')
  ds,dd,da=_audio(tmp)
  if da['codec_name']!='aac' or abs(ds)>.025 or abs(dd-duration)>.05:raise RuntimeError(f'audio length mismatch source={duration}, result={dd}, start={ds}')
  if abs(n/SR-duration)>.05 or source.stat().st_size!=stat.st_size or source.stat().st_mtime_ns!=stat.st_mtime_ns:raise RuntimeError('source changed or decoded length mismatch')
  j={'identity':identity,'samples':n,'chunks':chunks,'source_audio_duration':duration,'output_audio_duration':dd,'file_size':tmp.stat().st_size,'elapsed_seconds':round(time.monotonic()-t,3)}
  tmp.rename(dest)
  rr=receipt.with_name(receipt.name+'.partial')
  with rr.open('x',encoding='utf8') as f:json.dump(j,f,indent=2)
  rr.rename(receipt)
  return j
 finally:
  for pr in processes:
   if pr.poll() is None:pr.kill();pr.wait()
   for pipe in (pr.stdout,pr.stdin):
    if pipe and not pipe.closed:pipe.close()
  if tmp.exists():tmp.unlink()
if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser();parser.add_argument('source');parser.add_argument('dest');parser.add_argument('--chunk-seconds',type=int,default=30);parser.add_argument('--allow-source-offset',action='store_true')
 a=parser.parse_args()
 print(json.dumps(process_file(a.source,a.dest,a.chunk_seconds,a.allow_source_offset),ensure_ascii=False),flush=True)
