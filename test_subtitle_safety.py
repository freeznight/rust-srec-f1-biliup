import unittest
from subtitle_safety import group_aligned, profile_width
from clip_prepare import prepare_rows

class SubtitleSafety(unittest.TestCase):
    def test_long_line_uses_real_token_times_and_punctuation(self):
        text="这是一个很长的句子，必须完整保留所有文字。"
        tokens=[dict(text=ch,start=i*.2,end=(i+1)*.2) for i,ch in enumerate(text)]
        row=dict(i=0,start=1,end=1+len(text)*.2,text=text,tokens=tokens)
        cues,q=group_aligned(row,0,40,lambda t:len(t)*42,565)
        self.assertFalse(q["coarse"])
        self.assertGreater(len(cues),1)
        self.assertEqual("".join(x["text"] for x in cues),text)
        self.assertTrue(all(len(x["text"])*42<=565 for x in cues))
        self.assertTrue(all(x["text"][0] not in "，。" for x in cues))
        self.assertTrue(all(abs(round((x["start"]-1)/.2)-(x["start"]-1)/.2)<1e-6 for x in cues))
    def test_long_unaligned_refuses_invented_timing(self):
        row=dict(i=0,start=1,end=3,text="很长"*25,tokens=[])
        with self.assertRaisesRegex(ValueError,"alignment"):
            group_aligned(row,0,4,lambda t:len(t)*42,565)
    def test_short_coarse_preserves_segment(self):
        row=dict(i=0,start=1,end=3,text="好。",tokens=[])
        cues,q=group_aligned(row,0,4,lambda t:len(t)*42,565)
        self.assertTrue(q["coarse"])
        self.assertEqual(cues,[dict(start=1,end=3,text="好。")])
    def test_english_word_not_split(self):
        text="甲乙丙 ABCDEFG 丁戊己"
        tokens=[dict(text=ch,start=i*.1,end=(i+1)*.1) for i,ch in enumerate(text)]
        cues,_=group_aligned(dict(i=0,start=0,end=len(text)*.1,text=text,tokens=tokens),0,9,lambda t:len(t)*50,565)
        self.assertTrue(any("ABCDEFG" in x["text"] for x in cues))
    def test_preparation_is_width_safe_by_default(self):
        text="长句"*24
        rows=[dict(i=0,start=1,end=4,text=text)]
        with self.assertRaisesRegex(ValueError,"alignment"):
            prepare_rows(rows,{},[dict(id="clip01",first_i=0,last_i=0,title="demo")],5)
    def test_profile_narrower_canvas(self):
        cfg=dict(font="Microsoft YaHei Bold",font_size=43,outline=3.2,mobile_safe_v2=dict(font_size=42,scale_x=94,margin_l=35,margin_r=85))
        _,limit=profile_width(cfg,(540,1280))
        self.assertLessEqual(limit,420)

    def test_ass_safe_literal_uses_rendered_width(self):
        from subtitle_safety import DEFAULT_PROFILE
        measure,_=profile_width(DEFAULT_PROFILE)
        self.assertEqual(measure("abc{}"+chr(92)),measure("abc"+chr(0xff5b)+chr(0xff5d)+chr(0xff3c)))
