import unittest,math
from clip_candidates import validate_rows,propose,build_cues,validate_selection
class CandidateTests(unittest.TestCase):
    def test_candidate_windows_are_bounded_and_unlimited(self):
        rows=[dict(i=i,start=i*10,end=i*10+9,text=("topic"+str(i//9)+" different explanation "+str(i))*4) for i in range(90)]
        result=propose(rows,900,min_seconds=30,max_seconds=90,target_seconds=65,min_score=0)
        self.assertGreater(len(result),7)
        for c in result:
            self.assertGreaterEqual(c["duration"],30);self.assertLessEqual(c["duration"],90)
            self.assertTrue(c["needs_review"])
        for a,b in zip(sorted(result,key=lambda x:x["start"]),sorted(result,key=lambda x:x["start"])[1:]):
            self.assertLessEqual(a["end"],b["start"]+1e-6)
    def test_invalid_rows_and_selection_rejected(self):
        with self.assertRaises(ValueError):validate_rows([dict(i=0,start=0,end=float("nan"),text="x")],10)
        with self.assertRaises(ValueError):validate_rows([dict(i=1,start=0,end=2,text="x")],10)
        rows=[dict(i=0,start=1,end=3,text="x")]
        with self.assertRaises(ValueError):validate_selection(rows,[dict(id="../../a",first_i=0,last_i=0)],10)
    def test_zero_duration_tokens_keep_text_and_mark_coarse(self):
        row=dict(i=0,start=10,end=13,text="abc",tokens=[dict(text="a",start=0,end=.7),dict(text="b",start=.7,end=.7),dict(text="c",start=1,end=2)])
        cues,quality=build_cues(row,9,14)
        self.assertEqual("".join(x["text"] for x in cues),"abc")
        self.assertTrue(all(x["start"]<x["end"] for x in cues))
        self.assertGreaterEqual(quality["zero_tokens"],1)
        row["tokens"]=[dict(text="missing",start=0,end=1)]
        cues,quality=build_cues(row,9,14)
        self.assertEqual(cues,[dict(start=1,end=4,text="abc")]);self.assertTrue(quality["coarse"])
if __name__=="__main__":unittest.main()
