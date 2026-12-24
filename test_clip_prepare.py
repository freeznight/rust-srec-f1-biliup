import unittest
from clip_prepare import prepare_rows,srt_text
class PrepareTests(unittest.TestCase):
 def test_exact_cues_and_relative_times(self):
  rows=[dict(i=0,start=1,end=3,text='hello'),dict(i=1,start=3,end=5,text='world')]
  aligned={0:dict(**rows[0],tokens=[dict(text='hello',start=0,end=2)]),1:dict(**rows[1],tokens=[])}
  out,cues=prepare_rows(rows,aligned,[dict(id='clip01',first_i=0,last_i=1,title='test')],8)[0]
  self.assertEqual(''.join(x['text'] for x in cues),'helloworld')
  self.assertEqual(out['coarse_segments'],1)
  self.assertAlmostEqual(cues[0]['start'],.3)
  self.assertLessEqual(cues[-1]['end'],out['duration'])
  self.assertIn('00:00:00,300',srt_text(cues))
 def test_alignment_with_wrong_source_text_falls_back(self):
  rows=[dict(i=0,start=1,end=3,text='exact')]
  aligned={0:dict(i=0,start=1,end=3,text='different',tokens=[dict(text='different',start=0,end=2)])}
  out,cues=prepare_rows(rows,aligned,[dict(id='clip01',first_i=0,last_i=0,title='test')],8)[0]
  self.assertEqual(cues[0]['text'],'exact');self.assertEqual(out['coarse_segments'],1)
