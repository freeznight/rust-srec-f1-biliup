import os,json,tempfile,unittest,zipfile,io
from pathlib import Path
from PIL import Image
from f1_text import Assets,F1CardRenderer,emoji_intent,blank_nickname

def png():
    im=Image.new("RGBA",(20,20),(230,20,40,255))
    fp=io.BytesIO();im.save(fp,format="PNG");return fp.getvalue()

class TimelineTests(unittest.TestCase):
    def test_visible_indices_match_full_scan(self):
        from f1_timeline import visible_indices
        times=[0,0,1,2,4,24.9,25,25.1,48,49,51,100]
        for t in [-.001,0,1,2,24.9,25,25.1,40,48,49,74,76,125,130]:
            expected=[i for i,s in enumerate(times) if s <= t+1e-7 and t < s+25][-4:]
            self.assertEqual(visible_indices(times,t),expected)

class EmojiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        d=self.root/"douyin";(d/"static").mkdir(parents=True)
        (d/"info.json").write_text(json.dumps({"stickers":[
          {"display_name":"[\u8272]","uri":"red.png"},
          {"display_name":"[bad]","uri":"../escape.png"},
          {"display_name":"[broken]","uri":"broken.png"},
          {"display_name":"[duplicate]","uri":"red.png"},
          {"display_name":"[duplicate]","uri":"broken.png"}]}),encoding="utf8")
        (d/"static/red.png").write_bytes(png())
        (d/"static/broken.png").write_bytes(b"not an image")
        with zipfile.ZipFile(self.root/"twemoji-v17.0.3.zip","w") as z:
            for k in ("1f921","1f468-200d-2764-fe0f-200d-1f468","2764","1f1e8-1f1f3"):
                z.writestr("twemoji-17.0.3/assets/72x72/"+k+".png",png())
        self.assets=Assets(self.root)
    def tearDown(self):self.tmp.cleanup()
    def test_text_presentation(self):
        for s in ["\u265e","\u2605","\u2661","\u270c\ufe0e","\u2764"]:
            self.assertFalse(emoji_intent(s),repr(s))
        self.assertTrue(emoji_intent("\u2764\ufe0f"))
        self.assertTrue(emoji_intent("\U0001f1e8\U0001f1f3"))
    def test_unique_alias(self):
        self.assertEqual(self.assets.emoji_key("\U0001f468\u200d\u2764\u200d\U0001f468"),"1f468-200d-2764-fe0f-200d-1f468")
        self.assertIsNone(self.assets.emoji_key("\u2764"))
        self.assertIsNone(self.assets.emoji_key("\u2764\ufe0e"))
    def test_platform_asset_validation(self):
        self.assertIsNotNone(self.assets.icon("dy","[\u8272]",52))
        for s in ["[bad]","[broken]","[duplicate]","[unknown]"]:
            self.assertIsNone(self.assets.icon("dy",s,52),s)
    def test_blank_nickname(self):
        self.assertTrue(blank_nickname("\u3164\u3164"))
        self.assertFalse(blank_nickname("A\u3164"))
    def test_render_and_fallback(self):
        r=F1CardRenderer(self.root)
        units=r.tokenize("a[\u8272]\U0001f921[unknown]",False)
        self.assertEqual([u.kind for u in units].count("dy"),1)
        self.assertEqual([u.kind for u in units].count("tw"),1)
        self.assertIn("[unknown]","".join(u.value for u in units if u.kind=="text"))
        im=r.card("\u3164\u3164","[\u8272]"*100)
        self.assertLessEqual(im.width,568)
        self.assertLessEqual(im.height,270)
        self.assertTrue(any(rr>160 and gg<80 and bb<100 and aa>80 for rr,gg,bb,aa in im.getdata()))
    def test_zip_loaded_once_no_file_lock(self):
        self.assets.zippath.unlink()
        self.assertIsNotNone(self.assets.icon("tw","1f921",52))
        self.assertIsNotNone(self.assets.icon("tw","1f1e8-1f1f3",52))
    def test_without_resources(self):
        r=F1CardRenderer(self.root/"absent")
        self.assertIn("[\u8272]","".join(u.value for u in r.tokenize("[\u8272]",False) if u.kind=="text"))
        self.assertGreater(r.card("Name","Hello").width,20)

if __name__=="__main__":unittest.main()
