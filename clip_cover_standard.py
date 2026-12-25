"""Generate platform-specific cover layouts from original, unmodified synchronized frames."""
import argparse,json,subprocess
from pathlib import Path
from clip_prepare import verify_source
from PIL import Image,ImageOps,ImageEnhance,ImageFilter,ImageDraw,ImageFont
P=Path(__file__).resolve().parent
parser=argparse.ArgumentParser();parser.add_argument('--config',type=Path,required=True);parser.add_argument('--task',type=Path,required=True);parser.add_argument('--label',required=True,help='主播 · YYYY-MM-DD 直播');parser.add_argument('--output',type=Path);parser.add_argument('--reuse-frames',action='store_true');args=parser.parse_args();cfg=json.loads(args.config.read_text('utf8'));task=args.task.resolve();out=(args.output or task/'short_subtitles').resolve();out.mkdir(parents=True,exist_ok=True)
frames=task/'cover_source_clean';frames.mkdir(exist_ok=True);rows=json.loads((task/'alignment_prepared.json').read_text('utf8'))['clips'];meta=json.loads((task/'source.json').read_text('utf8'));source=verify_source(meta)
def font(n,bold=True):return ImageFont.truetype('C:/Windows/Fonts/'+('msyhbd.ttc' if bold else 'msyh.ttc'),n)
def split(t):
 t=t.removeprefix(cfg['title']['prefix'])
 for ch in '，、？：；':
  i=t.find(ch)
  if 2<=i<len(t)-2:return [t[:i+1],t[i+1:]]
 n=(len(t)+1)//2;return [t[:n],t[n:]] if len(t)>11 else [t]
for r in rows:
 cid=r['id'];assert cid.isalnum();frame=frames/(cid+'_frame.jpg')
 if not (args.reuse_frames and frame.is_file()):
  t=r['start']+r['duration']*cfg['cover']['frame_fraction'];subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-n','-ss',f'{t:.6f}','-i',str(source),'-frames:v','1','-q:v','2',str(frame)],check=True)
 src=Image.open(frame).convert('RGB');lines=split(r['title']);c=cfg['cover']['horizontal'];W,H=c['dimensions'];lo,hi=c['crop_y_fraction'];crop=src.crop((0,round(src.height*lo),src.width,round(src.height*hi)));bg=ImageEnhance.Brightness(ImageOps.fit(crop,(W,H)).filter(ImageFilter.GaussianBlur(c['background_blur']))).enhance(c['background_brightness']);x,y,w,h=c['portrait_rect'];bg.paste(ImageOps.fit(crop,(w,h),centering=tuple(c['portrait_centering'])),(x,y));d=ImageDraw.Draw(bg);d.text((68,87),'直播精彩片段',font=font(24,False),fill='#d6c2a0')
 for j,line in enumerate(lines):
  f=font(c['main_font_size']);
  while d.textlength(line,font=f)>705 and f.size>12:f=font(f.size-1)
  d.text((c['minimum_text_left'],c['main_text_top']+j*c['line_spacing']),line,font=f,fill=c['title_color'],stroke_width=c['outline'],stroke_fill='#222222')
 d.text((68,635),args.label,font=font(24,False),fill='#dddddd');bg.save(out/(cid+'_cover.jpg'),quality=94)
 c=cfg['cover']['vertical'];W,H=c['dimensions'];lo,hi=c['crop_y_fraction'];crop=src.crop((0,round(src.height*lo),src.width,round(src.height*hi)));bg=ImageOps.fit(crop,(W,H),centering=tuple(c['centering']));grad=Image.new('RGBA',(W,H));g=ImageDraw.Draw(grad)
 for y in range(H):
  alpha=c['gradient_top_alpha']*max(0,1-y/c['gradient_top_height'])**c['gradient_top_power']+c['gradient_bottom_alpha']*max(0,(y-c['gradient_bottom_start'])/(H-c['gradient_bottom_start']))**1.25;g.line((0,y,W,y),fill=(16,14,14,min(255,round(alpha))))
 bg=Image.alpha_composite(bg.convert('RGBA'),grad).convert('RGB');d=ImageDraw.Draw(bg);d.text((70,83),'直播精彩片段',font=font(33,False),fill='#ead9b8',stroke_width=1,stroke_fill='#262423')
 for j,line in enumerate(lines):
  size=c['font_size_max'];f=font(size)
  while f.getlength(line)>c['title_max_width'] and size>12:size-=1;f=font(size)
  x=c['main_text_left'];y=c['main_text_top']+j*c['line_spacing'];dx,dy=c['shadow_offset'];d.text((x+dx,y+dy),line,font=f,fill=c['outline_color'],stroke_width=c['shadow_width'],stroke_fill=c['outline_color']);d.text((x,y),line,font=f,fill=c['line1_color'] if j==0 else c['line2_color'],stroke_width=c['outline'],stroke_fill=c['outline_color'])
 d.text((70,1834),args.label.replace(" · ","  ·  "),font=font(30,False),fill='#f0ece6',stroke_width=1,stroke_fill='#262423');bg.save(out/(cid+'_cover_9x16.jpg'),quality=95)
 assert Image.open(out/(cid+'_cover.jpg')).size==(1280,720) and Image.open(out/(cid+'_cover_9x16.jpg')).size==(1080,1920)
print('Generated',len(rows)*2,'platform covers in',out)
