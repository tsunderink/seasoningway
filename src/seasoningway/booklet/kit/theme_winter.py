"""主題裝飾的例子：冬天。用和葉子一樣的水彩筆觸畫紅山茶、冷杉枝、雪花，存成 art() 用的圖。
別的季節照這個檔另外畫，畫法（water 函式、淡色、柔邊）不要換。"""
import random
from watercolor import *
def load(n): return Image.open(DIR/f"{n}.png")
def flower(sz,seed):
    # 山茶花：五片圓花瓣、黃色花蕊
    base=Image.new("RGBA",(sz,sz));C=[(190,46,54),(150,26,40),(214,92,88)];r=random.Random(seed)
    for i in range(5):
        a=math.radians(i*72-90+r.uniform(-5,5));m=Image.new("L",(sz,sz));d=ImageDraw.Draw(m);cx=sz*(.5+.215*math.cos(a));cy=sz*(.5+.215*math.sin(a));q=sz*.25
        d.ellipse((cx-q,cy-q*.96,cx+q,cy+q*.96),fill=255);ex,ey=sz*(.5+.45*math.cos(a)),sz*(.5+.45*math.sin(a));d.ellipse((ex-sz*.012,ey-sz*.025,ex+sz*.012,ey+sz*.025),fill=0)
        water(m.filter(ImageFilter.GaussianBlur(1.5)),C,"_t",45);t=load("_t");base.alpha_composite(t)
    d=ImageDraw.Draw(base);
    for i in range(16):
        a=i*math.pi/8;q=sz*.13;d.line((sz/2,sz/2,sz/2+q*math.cos(a),sz/2+q*math.sin(a)),fill=(250,226,150,255),width=max(2,sz//130));x,y=sz/2+q*math.cos(a),sz/2+q*math.sin(a);e=sz*.02;d.ellipse((x-e,y-e,x+e,y+e),fill=(240,186,70,255))
    d.ellipse((sz*.455,sz*.455,sz*.545,sz*.545),fill=(246,206,110,255));return base
def camellia(fn,seed,leaves):
    W=560;c=Image.new("RGBA",(W,W))
    for k,rot,s,x,y in leaves:
        l=load(k);l=l.rotate(rot,3,expand=True);l.thumbnail((s,s));c.alpha_composite(l,(x,y))
    f=flower(300,seed);c.alpha_composite(f,(130,130));c.crop(c.getbbox()).save(DIR/f"{fn}.png")
def sprig(fn,seed,cols):
    # 冷杉枝：主幹和左右的小枝，針葉一筆一筆
    r=random.Random(seed);W,H=420,560;m=Image.new("L",(W*2,H*2));d=ImageDraw.Draw(m)
    def twig_(x,y,a,L,nl):
        n=int(L/9)
        for i in range(n+1):
            t=i/n;px=x+L*t*math.cos(a);py=y+L*t*math.sin(a);q=nl*(1-.55*t)*r.uniform(.85,1.1)
            for s_ in(-1,1):
                b=a+s_*(.72+r.uniform(-.1,.1));d.line((px,py,px+q*math.cos(b),py+q*math.sin(b)),fill=255,width=9)
        d.line((x,y,x+L*math.cos(a),y+L*math.sin(a)),fill=255,width=11)
    twig_(W,H*2-30,-math.pi/2,H*1.72,92)
    for j,t in enumerate((.12,.3,.48,.64)):
        for s_ in(-1,1): twig_(W,H*2-30-H*1.72*t,-math.pi/2+s_*.86,H*(.86-.62*t),64)
    water(m.resize((W,H),3).filter(ImageFilter.GaussianBlur(.7)),cols,fn,55)
def wflake(fn,k):
    S=440;m=Image.new("L",(S,S));d=ImageDraw.Draw(m);c=S/2
    for i in range(6):
        a=i*math.pi/3+.12;p=lambda q,b=0:(c+S*q*math.cos(a+b),c+S*q*math.sin(a+b));d.line((c,c,*p(.44)),fill=255,width=19)
        for q,l in(((.2,.12),(.31,.1)) if k else((.15,.13),(.28,.13))):
            x,y=p(q)
            for s_ in(-1,1): d.line((x,y,x+S*l*math.cos(a+s_*.95),y+S*l*math.sin(a+s_*.95)),fill=255,width=15)
        x,y=p(.44);d.ellipse((x-13,y-13,x+13,y+13),fill=255)
    if k: d.ellipse((c-34,c-34,c+34,c+34),fill=255)
    water(m.filter(ImageFilter.GaussianBlur(2)),[(160,190,210),(112,154,184),(204,221,232)],fn,60)
if not (DIR/"wf2.png").is_file():
    camellia("cam1",3,[("leaf1",30,250,290,30),("leaf2",160,250,50,250),("leaf3",250,240,300,290)]);camellia("cam2",8,[("leaf2",-70,250,60,40),("leaf1",-150,250,290,260)])
    sprig("fir1",2,[(98,142,140),(54,104,110),(158,188,186)]);wflake("wf1",0);wflake("wf2",1)
