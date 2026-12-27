"""Generate platform-specific cover layouts from original, unmodified synchronized frames."""
import argparse,json,subprocess
from pathlib import Path
from clip_prepare import verify_source
from cover_safety import draw_title
from PIL import Image,ImageOps,ImageEnhance,ImageFilter,ImageDraw,ImageFont
P=Path(__file__).resolve().parent
parser=argparse.ArgumentParser();parser.add_argument('--config',type=Path,required=True);parser.add_argument('--task',type=Path,required=True);parser.add_argument('--label',required=True,help='主播 · YYYY-MM-DD 直播');parser.add_argument('--output',type=Path);parser.add_argument('--reuse-frames',action='store_true');args=parser.parse_args();cfg=json.loads(args.config.read_text('utf8'));task=args.task.resolve();out=(args.output or task/'short_subtitles').resolve();out.mkdir(parents=True,exist_ok=True)
frames=task/'cover_source_clean';frames.mkdir(exist_ok=True);rows=json.loads((task/'alignment_prepared.json').read_text('utf8'))['clips'];meta=json.loads((task/'source.json').read_text('utf8'));source=verify_source(meta)
def font(n,bold=True):return ImageFont.truetype('C:/Windows/Fonts/'+('msyhbd.ttc' if bold else 'msyh.ttc'),n)
for r in rows:
 cid=r['id'];assert cid.isalnum();frame=frames/(cid+'_frame.jpg')
 if not (args.reuse_frames and frame.is_file()):
  t=r['start']+r['duration']*cfg['cover']['frame_fraction'];subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-n','-ss',f'{t:.6f}','-i',str(source),'-frames:v','1','-q:v','2',str(frame)],check=True)
 src=Image.open(frame).convert('RGB');title_text=r['title'].removeprefix(cfg['title']['prefix']);c=cfg['cover']['horizontal'];W,H=c['dimensions'];lo,hi=c['crop_y_fraction'];crop=src.crop((0,round(src.height*lo),src.width,round(src.height*hi)))
 if (W,H)!=(1280,720):raise ValueError("Bilibili cover requires 1280x720")
 bg=ImageEnhance.Brightness(ImageOps.fit(crop,(W,H)).filter(ImageFilter.GaussianBlur(c['background_blur']))).enhance(c['background_brightness'])
 # Entire portrait and title remain in the center-four-thirds crop.
 bg.paste(ImageOps.fit(crop,(380,720),centering=tuple(c['portrait_centering'])),(740,0))
 d=ImageDraw.Draw(bg);d.text((205,87),'直播精彩片段',font=font(24,False),fill='#d6c2a0')
 draw_title(bg,title_text,(205,185,724,600),max_lines=3,min_size=40,max_size=56,line_spacing=82,stroke=c['outline'],colors=(c['title_color'],))
 d.text((205,635),args.label,font=font(24,False),fill='#dddddd');bg.save(out/(cid+'_cover.jpg'),quality=94)
 c=cfg['cover']['vertical'];W,H=c['dimensions'];lo,hi=c['crop_y_fraction'];crop=src.crop((0,round(src.height*lo),src.width,round(src.height*hi)));bg=ImageOps.fit(crop,(W,H),centering=tuple(c['centering']));grad=Image.new('RGBA',(W,H));g=ImageDraw.Draw(grad)
 for y in range(H):
  alpha=c['gradient_top_alpha']*max(0,1-y/c['gradient_top_height'])**c['gradient_top_power']+c['gradient_bottom_alpha']*max(0,(y-c['gradient_bottom_start'])/(H-c['gradient_bottom_start']))**1.25;g.line((0,y,W,y),fill=(16,14,14,min(255,round(alpha))))
 bg=Image.alpha_composite(bg.convert('RGBA'),grad).convert('RGB');d=ImageDraw.Draw(bg);d.text((70,83),'直播精彩片段',font=font(33,False),fill='#ead9b8',stroke_width=1,stroke_fill='#262423')
 draw_title(bg,title_text,(70,166,1010,750),max_lines=3,min_size=40,max_size=min(c['font_size_max'],106),line_spacing=c['line_spacing'],stroke=c['outline'],shadow=(*c['shadow_offset'],c['shadow_width']),colors=(c['line1_color'],c['line2_color']),outline_color=c['outline_color'])
 d.text((70,1834),args.label.replace(" · ","  ·  "),font=font(30,False),fill='#f0ece6',stroke_width=1,stroke_fill='#262423');bg.save(out/(cid+'_cover_9x16.jpg'),quality=95)
 assert Image.open(out/(cid+'_cover.jpg')).size==(1280,720) and Image.open(out/(cid+'_cover_9x16.jpg')).size==(1080,1920)
print('Generated',len(rows)*2,'platform covers in',out)
