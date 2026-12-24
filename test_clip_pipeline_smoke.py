"""Synthetic private render: silent color video, no live material or upload."""
import json,subprocess,sys,tempfile,unittest
from pathlib import Path
from PIL import Image
from asr_profile import stat_identity
class PipelineSmoke(unittest.TestCase):
 def test_private_render_formats_and_receipts(self):
  root=Path(__file__).resolve().parent
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);source=p/'source.mp4';task=p/'clip_20260101_smoke';task.mkdir()
   subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=720x1280:r=25','-f','lavfi','-i','anullsrc=r=48000:cl=stereo','-t','4','-c:v','libx264','-threads','2','-c:a','aac',str(source)],check=True)
   def put(name,x):(task/name).write_text(json.dumps(x),encoding='utf8')
   put('source.json',dict(source=str(source),sid='11111111-1111-4111-8111-111111111111',title='Synthetic',bv='',fingerprint=dict(source=stat_identity(source)),probe=dict(format=dict(duration=4))))
   put('transcript.json',[dict(i=0,start=.2,end=3.4,text='Synthetic review')]);put('selection.json',[dict(id='clip01',first_i=0,last_i=0,title='Demo',summary='Synthetic',tags=[])])
   subprocess.run([sys.executable,'-X','utf8',str(root/'clip_prepare.py'),'--task',str(task),'--selection',str(task/'selection.json'),'--coarse'],check=True)
   subprocess.run([sys.executable,'-X','utf8',str(root/'clip_render.py'),'--task',str(task),'--config',str(root/'clip_render_profile.example.json'),'--label','Synthetic demo','--encoder','cpu'],check=True)
   with Image.open(task/'short_subtitles'/'clip01_cover.jpg') as im:self.assertEqual(im.size,(1280,720))
   with Image.open(task/'short_subtitles_mobile_v2'/'platform_covers'/'clip01_cover_3x4.jpg') as im:self.assertEqual(im.size,(1080,1440))
   with Image.open(task/'short_subtitles_mobile_v2'/'platform_covers'/'clip01_cover_4x3.jpg') as im:self.assertEqual(im.size,(1440,1080))
   self.assertTrue((task/'short_subtitles'/'clip01.mp4').is_file());self.assertTrue((task/'short_subtitles_mobile_v2'/'clip01_mobile.mp4').is_file())
