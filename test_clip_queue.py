import json,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from clip_queue import discover,recording_active
SID="11111111-1111-4111-8111-111111111111";ROOM="22222222-2222-4222-8222-222222222222";OTHER="33333333-3333-4333-8333-333333333333"
class QueueTests(unittest.TestCase):
 def test_only_authorized_closed_ready_recording_queued_once(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);r=p/'recordings';r.mkdir();w=p/'work';w.mkdir();l=p/'ledger.sqlite';s=p/'live.sqlite'
   pre=r/'demo';f=Path(str(pre)+'_full_H264_CRF15_chat_F1.mp4');src=Path(str(pre)+'_full_H264_CRF15_SYNC.mp4');tl=Path(str(pre)+'_chat_F1_timeline.json')
   f.write_bytes(b'fixture');src.write_bytes(b'fixture');tl.write_text(json.dumps(dict(session=SID,source=src.name)),encoding='utf8')
   with closing(sqlite3.connect(s)) as c,c:
    c.execute('create table live_sessions(id text,streamer_id text,start_time integer,end_time integer,streamer_name text)');c.execute('insert into live_sessions values(?,?,?,?,?)',(SID,ROOM,10000000,11000000,'Demo'));c.execute('insert into live_sessions values(?,?,?,?,?)',(OTHER,OTHER,10000001,None,'Other'))
   with closing(sqlite3.connect(l)) as c,c:
    c.execute('create table sessions(sid text,status text,path text,title text,bv text)');c.execute('insert into sessions values(?,?,?,?,?)',(SID,'submitted',str(f),'Demo',None));c.execute('insert into sessions values(?,?,?,?,?)',(OTHER,'ready',str(f),'Other',None))
   profile=dict(recording_ledger=str(l),session_db=str(s),recording_roots=[str(r)],work_root=str(w),allowed_rooms=[dict(streamer_id=ROOM,since_ms=10000000,prefix='')])
   self.assertEqual(len(discover(profile)),1);self.assertEqual(len(discover(profile)),0);self.assertEqual(len(list(w.glob('*/job.json'))),1);self.assertTrue(recording_active(profile))

class RuntimeTests(unittest.TestCase):
 def test_stage_specific_runtime_and_no_global_environment_mutation(self):
  import os,sys
  from clip_queue import stage_process
  with tempfile.TemporaryDirectory() as d:
   p=Path(d); extra=p/'cuda'; extra.mkdir(); pydeps=p/'deps'; pydeps.mkdir()
   env_before=os.environ.copy()
   profile={'stage_runtimes':{'clip_asr.py':{'python':sys.executable,'prepend_path':[str(extra)],'pythonpath':[str(pydeps)]}}}
   cmd,env=stage_process(profile,'clip_asr.py',p,['--check'])
   self.assertEqual(Path(cmd[0]),Path(sys.executable).resolve())
   self.assertEqual(cmd[-1],'--check')
   self.assertEqual(env['PATH'].split(os.pathsep)[0],str(extra.resolve()))
   self.assertEqual(env['PYTHONPATH'],str(pydeps.resolve()))
   other_cmd,other_env=stage_process(profile,'clip_prepare.py',p,[])
   self.assertEqual(other_cmd[0],sys.executable)
   self.assertEqual(other_env,env_before)
   self.assertEqual(dict(os.environ),env_before)
 def test_invalid_configured_interpreter_fails_closed(self):
  from clip_queue import stage_process
  with tempfile.TemporaryDirectory() as d:
   with self.assertRaises(OSError):stage_process({'stage_runtimes':{'clip_prepare.py':{'python':str(Path(d)/'missing.exe')}}},'clip_prepare.py',Path(d),[])
