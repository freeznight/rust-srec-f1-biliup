"""Approved independent 3:4 and 4:3 cover layouts; genuine frames only."""
from pathlib import Path
from clip_prepare import verify_source
from video_geometry import scale_crop
import argparse,json,subprocess
from PIL import Image,ImageOps,ImageDraw,ImageFont,ImageEnhance,ImageFilter
P=Path(__file__).resolve().parent;ap=argparse.ArgumentParser();ap.add_argument('--config',type=Path,required=True);ap.add_argument('--task',type=Path,required=True);ap.add_argument('--label',required=True);ap.add_argument('--id');ap.add_argument('--output',type=Path);args=ap.parse_args();cfg=json.loads(args.config.read_text('utf8'));task=args.task;out=args.output or task/'platform_covers';out.mkdir(parents=True,exist_ok=True);frames=task/'cover_source_clean';frames.mkdir(exist_ok=True)
rows=json.loads((task/'alignment_prepared.json').read_text('utf8'))['clips'];rows=[r for r in rows if not args.id or r['id']==args.id];assert rows
video=verify_source(json.loads((task/'source.json').read_text('utf8')))
def F(n,b=True):return ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc' if b else 'C:/Windows/Fonts/msyh.ttc',n)
def textlines(t):
 t=t.removeprefix(cfg.get('title',{}).get('prefix',''));i=next((t.index(c) for c in '，、：；' if c in t and 1<t.index(c)<len(t)-2),None)
 if i is None:i=(len(t)-1)//2
 return [t[:i+1],t[i+1:]]
def title(layout,parts,c):
 d=ImageDraw.Draw(layout);x,y=c['title_pos']
 for idx,line in enumerate(parts):
  n=c['font_max'];f=F(n)
  while d.textlength(line,font=f)>c['max_width'] and n>12:n-=1;f=F(n)
  d.text((x+3,y+idx*c['line_spacing']+5),line,font=f,fill='#1a1716',stroke_width=c['shadow_outline'],stroke_fill='#1a1716');d.text((x,y+idx*c['line_spacing']),line,font=f,fill=c['first_color'] if idx==0 else c['other_color'],stroke_width=c['outline'],stroke_fill='#1a1716')
for r in rows:
 cid=r['id'];assert cid.isalnum();fname=frames/(cid+'_frame.jpg')
 if not fname.exists():
  t=r['start']+.35*r['duration'];subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-n','-ss',f'{t:.6f}','-i',str(video),'-frames:v','1','-q:v','2',str(fname)],check=True)
 src=Image.open(fname).convert('RGB');lines=textlines(r['title']);c=cfg['cover']['douyin_3x4'];W,H=c['dimensions'];portrait=ImageOps.fit(src.crop(scale_crop(c['source_crop'],src.size)),(W,H),method=Image.Resampling.LANCZOS);grad=Image.new('RGBA',(W,H));g=ImageDraw.Draw(grad)
 for y in range(H):
  alpha=round(c['top_gradient_alpha']*max(0,1-y/c['top_gradient_height'])**1.1+c['bottom_gradient_alpha']*max(0,(y-c['bottom_gradient_start'])/(H-c['bottom_gradient_start']))**1.5);g.line((0,y,W,y),fill=(13,12,12,min(255,alpha)))
 v=Image.alpha_composite(portrait.convert('RGBA'),grad).convert('RGB');d=ImageDraw.Draw(v);d.text(tuple(c['label_pos']),'直播精彩片段',font=F(27,False),fill='#ead9b8');title(v,lines,c);d.text(tuple(c['footer_pos']),args.label,font=F(27,False),fill='#f2eae0',stroke_width=1,stroke_fill='#1a1716');v.save(out/(cid+'_cover_3x4.jpg'),quality=95)
 c=cfg['cover']['douyin_4x3'];W,H=c['dimensions'];crop=src.crop(scale_crop(c['source_crop'],src.size));bg=ImageEnhance.Brightness(ImageOps.fit(crop,(W,H)).filter(ImageFilter.GaussianBlur(c['blur']))).enhance(c['brightness']);x,y,w,h=c['photo_rect'];pic=ImageOps.fit(crop,(w,h),centering=tuple(c['portrait_centering']));bg.paste(pic,(x,y));fade=Image.new('RGBA',(W,H));fd=ImageDraw.Draw(fade);lo,hi=c['fade_x']
 for x in range(lo,hi):fd.line((x,0,x,H),fill=(26,22,20,round(c['fade_alpha']*(1-(x-lo)/(hi-lo)))))
 h=Image.alpha_composite(bg.convert('RGBA'),fade).convert('RGB');d=ImageDraw.Draw(h);d.text(tuple(c['label_pos']),'直播精彩片段',font=F(31,False),fill='#ead9b8');tail=lines[1];z=(len(tail)+1)//2;third=[lines[0],tail[:z],tail[z:]] if len(tail)>7 else lines;title(h,third,c);d.text(tuple(c['footer_pos']),args.label,font=F(28,False),fill='#eae3db');h.save(out/(cid+'_cover_4x3.jpg'),quality=95)
 assert v.size==(1080,1440) and h.size==(1440,1080)
print('generated',len(rows)*2,'covers',out)
