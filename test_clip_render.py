import unittest,json
from pathlib import Path
from clip_render import read_srt,ass_text
class RenderTests(unittest.TestCase):
 def test_mobile_subtitle_safe_area_and_same_events(self):
  cfg=json.loads(Path('clip_render_profile.example.json').read_text(encoding='utf8'))
  cues=read_srt('1\n00:00:00,100 --> 00:00:01,500\nexample\n\n2\n00:00:01,500 --> 00:00:02,000\nnext\n')
  a=ass_text(cues,cfg['subtitle'],False);b=ass_text(cues,cfg['subtitle'],True)
  self.assertEqual(a.split('[Events]')[1],b.split('[Events]')[1]);self.assertIn(',35,85,410,1',b)
  self.assertEqual(len(cues),2)
 def test_bad_subtitle_timing_is_rejected(self):
  with self.assertRaises(ValueError):read_srt('1\n00:00:01,500 --> 00:00:00,100\nwrong\n')
