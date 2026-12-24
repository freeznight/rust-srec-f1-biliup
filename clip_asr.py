"""Optional local FireRed ASR + Silero VAD, with private resumable output."""
import argparse,json,pathlib,sys,time,subprocess,os,math,uuid
from asr_profile import fingerprint as input_fingerprint,verify_audio_receipt,require_idle_gpu,require_recorder_idle
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--source',type=pathlib.Path,required=True);p.add_argument('--audio',type=pathlib.Path)
p.add_argument('--task',type=pathlib.Path,required=True);p.add_argument('--session-id',required=True);p.add_argument('--title',default='Recording');p.add_argument('--bv',default='')
p.add_argument('--model-dir',type=pathlib.Path,required=True);p.add_argument('--vad-model',type=pathlib.Path,required=True)
p.add_argument('--session-db',type=pathlib.Path);p.add_argument('--dependencies',type=pathlib.Path);p.add_argument('--provider',choices=['cuda','cpu'],default='cuda');p.add_argument('--batch',type=int,default=1);p.add_argument('--check',action='store_true')
opts=p.parse_args();sid=str(uuid.UUID(opts.session_id));source=str(opts.source.resolve(strict=True));audio_source=(opts.audio or opts.source).resolve(strict=True)
if opts.audio:verify_audio_receipt(source,audio_source)
if not 1<=opts.batch<=8:p.error('batch must be 1-8')
OUT=opts.task.resolve();m=opts.model_dir.resolve();models=[m/'encoder.int8.onnx',m/'decoder.int8.onnx',m/'tokens.txt',opts.vad_model.resolve()]
fingerprint=input_fingerprint(source,audio_source,models,opts.provider);fingerprint.update(batch=opts.batch,algorithm="fire-red-silero-v1")
if pathlib.Path(source).parent==OUT or audio_source.parent==OUT:p.error('task must be independent of original media directory')
require_recorder_idle(opts.session_db)
if opts.provider=='cuda':require_idle_gpu()
if opts.check:
 print('Input/model files verified; GPU admission passed (if CUDA). No inference performed.');sys.exit(0)
OUT.mkdir(parents=True,exist_ok=True);title=opts.title;bv=opts.bv
if opts.dependencies:sys.path.insert(0,str(opts.dependencies.resolve(strict=True)))
import numpy as np,soundfile as sf
import sherpa_onnx as s
wav=OUT/'full_audio.wav'; wavtmp=OUT/('full_audio_'+uuid.uuid4().hex+'.partial.wav'); boundsfile=OUT/'vad_bounds.json'; tf=OUT/'transcript.jsonl'; state=OUT/'state.json'; meta=OUT/'source.json'
def save(path,obj):
 tmp=path.with_suffix(path.suffix+'.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8');tmp.replace(path)
def progress(phase,**kwargs):
 data=dict(phase=phase,updated=time.time(),**kwargs);save(state,data);print(json.dumps(data,ensure_ascii=False),flush=True)
t0=time.time()
probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type,start_time,duration,width,height','-of','json',source],text=True,encoding='utf8'))
duration=float(probe['format']['duration'])
if meta.exists():
 old=json.loads(meta.read_text(encoding='utf8'))
 if old.get('fingerprint')!=fingerprint:raise ValueError('Source or model changed; create a new task')
save(meta,dict(source=source,title=title,bv=bv,sid=sid,probe=probe,requested_at=t0,fingerprint=fingerprint))
if not wav.exists():
 progress('extract_audio',video_seconds=duration)
 subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-n','-i',str(audio_source),'-map','0:a:0','-ac','1','-ar','16000','-c:a','pcm_s16le',str(wavtmp)],check=True)
 wavtmp.replace(wav)
wave,sr=sf.read(wav,dtype='float32'); assert sr==16000 and wave.ndim==1
audio_seconds=len(wave)/sr; assert abs(audio_seconds-duration)<2,(audio_seconds,duration)
if not boundsfile.exists():
 progress('vad',audio_seconds=audio_seconds)
 config=s.VadModelConfig();config.silero_vad.model=str(opts.vad_model.resolve());config.silero_vad.threshold=.38;config.silero_vad.min_silence_duration=.4;config.silero_vad.min_speech_duration=.18;config.silero_vad.max_speech_duration=18;config.sample_rate=16000;config.num_threads=1
 detector=s.VoiceActivityDetector(config,buffer_size_in_seconds=120); bounds=[]
 def drain():
  while not detector.empty():
   seg=detector.front;a=seg.start;b=min(len(wave),a+len(seg.samples));detector.pop()
   if b>a:bounds.append((max(0,a-1920),min(len(wave),b+1920)))
 for i in range(0,len(wave),512):
  if i%(512*160)==0:require_recorder_idle(opts.session_db)
  x=wave[i:i+512];detector.accept_waveform(np.pad(x,(0,512-len(x))));drain()
  if i and i%(512*10000)==0: progress('vad',audio_seconds=audio_seconds,scan_seconds=i/sr,segments=len(bounds))
 detector.flush();drain()
 # Avoid overlapping chunks due to padding, split overlaps at midpoint.
 for j in range(1,len(bounds)):
  a,b=bounds[j-1];c,d=bounds[j]
  if b>c:
   mid=(b+c)//2;bounds[j-1]=(a,mid);bounds[j]=(mid,d)
 assert all(0<=a<b<=len(wave) for a,b in bounds)
 save(boundsfile,bounds)
else:bounds=json.loads(boundsfile.read_text(encoding='utf8'))
covered=sum(b-a for a,b in bounds)/sr
done={}
if tf.exists():
 lines=tf.read_bytes().splitlines(keepends=True); valid_bytes=0
 for k,line in enumerate(lines):
  try:
   r=json.loads(line);i=r['i'];assert 0<=i<len(bounds) and i not in done
   a,b=bounds[i];assert abs(r['start']-a/sr)<1e-6 and abs(r['end']-b/sr)<1e-6
   if not line.endswith(b'\n'):
    assert k==len(lines)-1
    break
   done[i]=r;valid_bytes+=len(line)
  except json.JSONDecodeError:
   assert k==len(lines)-1,'Corrupt interior ASR checkpoint'
   break
 if valid_bytes!=tf.stat().st_size:
  with tf.open('r+b') as h:h.truncate(valid_bytes)
progress('loading_asr',audio_seconds=audio_seconds,speech_seconds=covered,total_segments=len(bounds),completed_segments=len(done))
r=s.OfflineRecognizer.from_fire_red_asr(encoder=str(m/'encoder.int8.onnx'),decoder=str(m/'decoder.int8.onnx'),tokens=str(m/'tokens.txt'),num_threads=4,provider=opts.provider)
start=time.time(); batch=opts.batch; todo=[i for i in range(len(bounds)) if i not in done]
with tf.open('a',encoding='utf8') as f:
 for k in range(0,len(todo),batch):
  require_recorder_idle(opts.session_db)
  ids=todo[k:k+batch];streams=[]
  for i in ids:
   a,b=bounds[i];st=r.create_stream();st.accept_waveform(sr,wave[a:b].copy());streams.append(st)
  t=time.time()
  if batch>1:r.decode_streams(streams)
  else:r.decode_stream(streams[0])
  for i,st in zip(ids,streams):
   a,b=bounds[i];row=dict(i=i,start=a/sr,end=b/sr,text=st.result.text,elapsed_batch=time.time()-t);done[i]=row;f.write(json.dumps(row,ensure_ascii=False)+'\n')
  f.flush();os.fsync(f.fileno())
  if k==0 or k%max(10,batch)==0 or k+batch>=len(todo):
   elapsed=time.time()-start;processed=len(done);rate=(k+len(ids))/max(.001,elapsed);eta=(len(bounds)-processed)/rate
   progress('asr',audio_seconds=audio_seconds,speech_seconds=covered,total_segments=len(bounds),completed_segments=processed,latest_media_seconds=done[max(ids)]['end'],asr_elapsed=elapsed,eta_seconds=eta,batch=batch)
save(OUT/'transcript.json',[done[i] for i in range(len(bounds))])
progress('asr_complete',audio_seconds=audio_seconds,speech_seconds=covered,total_segments=len(bounds),completed_segments=len(done),asr_elapsed=time.time()-start,total_elapsed=time.time()-t0,text_chars=sum(len(x['text']) for x in done.values()))
