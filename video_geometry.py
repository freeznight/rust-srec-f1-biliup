"""Native canvas and proportional layout helpers; no source mutation."""

def checked_size(size):
    if len(size)!=2 or any(type(x) is not int or x<=0 for x in size):
        raise ValueError("invalid video dimensions")
    return tuple(size)

def video_size(info):
    stream=next((x for x in info["streams"] if x.get("codec_type")=="video"),None)
    if stream is None:raise ValueError("missing video stream")
    return checked_size((stream.get("width"),stream.get("height")))

def canvas_for_parts(sizes):
    sizes=[checked_size(x) for x in sizes]
    if not sizes:raise ValueError("missing source dimensions")
    w,h=max(sizes,key=lambda s:s[0]*s[1])
    return w+w%2,h+h%2

def overlay_geometry(size):
    w,h=checked_size(size);scale=min(w/720,h/1280)
    return max(1,round(640*scale)),max(1,round(380*scale)),max(0,h-round(500*scale))

def scale_crop(box,size):
    w,h=checked_size(size)
    x0,y0,x1,y1=box
    if not 0<=x0<x1<=720 or not 0<=y0<y1<=1280:raise ValueError("invalid cover crop")
    a,b,c,d=round(x0*w/720),round(y0*h/1280),round(x1*w/720),round(y1*h/1280)
    if a>=c or b>=d:raise ValueError("empty cover crop")
    return a,b,c,d
