"""Deterministic title layout constrained by actual font and stroke bounds."""
from functools import lru_cache
from itertools import combinations
from PIL import ImageDraw
import jieba
from subtitle_safety import _font, BAD_START, BAD_END, CLAUSE_END, _word

def fit_title(text,bounds,*,max_lines,min_size,max_size,line_spacing,stroke,shadow=None):
    if not isinstance(text,str) or not text.strip() or len(text)>100 or "\n" in text or "\r" in text:
        raise ValueError("title cannot fit: expected 1–100 characters on one input line")
    if not 1<=max_lines<=3 or not 12<=min_size<=max_size<=150 or line_spacing<=0 or stroke<0:
        raise ValueError("invalid title layout profile")
    left,top,right,bottom=bounds
    if not 0<=left<right or not 0<=top<bottom:raise ValueError("invalid title bounds")
    dx,dy,sw=shadow or (0,0,0)
    allowed=[i for i in range(1,len(text)) if text[i] not in BAD_START and text[i-1] not in BAD_END and not (_word(text[i]) and _word(text[i-1]))]
    words={0};pos=0
    for w in jieba.cut(text,HMM=False):pos+=len(w);words.add(pos)
    @lru_cache(maxsize=20000)
    def metrics(s,size,index):
        f=_font(size);x0,y0,x1,y1=f.getbbox(s,stroke_width=stroke)
        if shadow:
            a,b,c,d=f.getbbox(s,stroke_width=sw)
            x0,y0,x1,y1=min(x0,a+dx),min(y0,b+dy),max(x1,c+dx),max(y1,d+dy)
        x=left-min(0,x0);y=top+index*line_spacing-min(0,y0)
        box=(x+x0,y+y0,x+x1,y+y1)
        if not (left<=box[0]<box[2]<=right and top<=box[1]<box[3]<=bottom):return None
        return (x,y),box
    for count in range(1,max_lines+1):
        # Prefer fewer lines, but never reduce below the readable floor.
        for size in range(max_size,min_size-1,-1):
            best=None
            for cuts in combinations(allowed,count-1):
                edges=(0,*cuts,len(text));lines=[text[a:b] for a,b in zip(edges,edges[1:])]
                if any(not x.strip() for x in lines):continue
                data=[metrics(v,size,i) for i,v in enumerate(lines)]
                if any(v is None for v in data):continue
                positions=[x[0] for x in data];boxes=[x[1] for x in data]
                if any(a[3]>b[1] for a,b in zip(boxes,boxes[1:])):continue
                widths=[x[2]-x[0] for x in boxes]
                score=(max(widths)-min(widths))/60+sum(5 for i in cuts if i not in words)-sum(3 for i in cuts if text[i-1] in CLAUSE_END)
                if best is None or score<best[0]:best=(score,dict(lines=lines,font=size,positions=positions,boxes=boxes))
            if best:return best[1]
    raise ValueError("title cannot fit inside safe area at a readable font size")

def draw_title(image,text,bounds,*,max_lines,min_size,max_size,line_spacing,stroke,shadow=None,colors=("white",),outline_color="#222222"):
    if bounds[2]>image.width or bounds[3]>image.height:raise ValueError("title bounds exceed image")
    layout=fit_title(text,bounds,max_lines=max_lines,min_size=min_size,max_size=max_size,line_spacing=line_spacing,stroke=stroke,shadow=shadow)
    draw=ImageDraw.Draw(image);font=_font(layout["font"])
    for i,(line,(x,y)) in enumerate(zip(layout["lines"],layout["positions"])):
        if shadow:
            dx,dy,sw=shadow
            draw.text((x+dx,y+dy),line,font=font,fill=outline_color,stroke_width=sw,stroke_fill=outline_color)
        draw.text((x,y),line,font=font,fill=colors[min(i,len(colors)-1)],stroke_width=stroke,stroke_fill=outline_color)
    return layout
