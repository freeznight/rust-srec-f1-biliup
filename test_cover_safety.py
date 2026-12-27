import unittest
from PIL import Image, ImageFont
from cover_safety import fit_title, draw_title

class CoverSafety(unittest.TestCase):
    def test_bilibili_central_crop(self):
        canvas=Image.new("RGB",(1280,720))
        text="这是一个很长的标题，必须在裁剪之后完整显示"
        result=draw_title(canvas,text,(205,185,724,600),max_lines=3,min_size=40,max_size=56,line_spacing=82,stroke=1)
        self.assertEqual("".join(result["lines"]),text)
        self.assertTrue(all(205<=x0<x1<=724 and 185<=y0<y1<=600 for x0,y0,x1,y1 in result["boxes"]))
        self.assertTrue(all(line[0] not in "，。" for line in result["lines"]))
    def test_douyin_vertical_and_horizontal(self):
        text="标题不该被平台裁掉？这是一段合成测试"
        for size,bounds,n,spacing in [((1080,1440),(52,114,1028,580),92,110),((1440,1080),(60,240,710,870),97,120)]:
            canvas=Image.new("RGB",size)
            result=draw_title(canvas,text,bounds,max_lines=3,min_size=40,max_size=n,line_spacing=spacing,stroke=4,shadow=(3,5,8))
            self.assertEqual("".join(result["lines"]),text)
            self.assertTrue(all(bounds[0]<=x0<x1<=bounds[2] and bounds[1]<=y0<y1<=bounds[3] for x0,y0,x1,y1 in result["boxes"]))
    def test_unsplittable_overflow_reports_failure(self):
        with self.assertRaisesRegex(ValueError,"fit"):
            fit_title("X"*200,(60,200,710,840),max_lines=3,min_size=40,max_size=97,line_spacing=120,stroke=4)
    def test_no_cut_inside_ascii_words(self):
        result=fit_title("这就是 Python 和 GPU 的测试",(50,100,400,600),max_lines=3,min_size=30,max_size=50,line_spacing=80,stroke=1)
        self.assertTrue(any("Python" in x for x in result["lines"]))
