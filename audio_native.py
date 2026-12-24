from core import meta,files,probe
from audio_preprocess import process_file
from pathlib import Path
import sys,json
if len(sys.argv)!=3:raise SystemExit('usage: audio_native.py SID FOLDER')
s=meta(sys.argv[1]);folder=Path(sys.argv[2])
sync=files(s,folder)[0]
probe(sync,s['duration'])
result=process_file(sync,folder/(s['stamp']+'_audio_preprocessed.m4a'))
print('AUDIO PREPROCESS',json.dumps(result,ensure_ascii=False),flush=True)
