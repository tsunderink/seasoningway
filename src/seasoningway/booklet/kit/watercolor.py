"""水彩感的圓章和色塊，照主題顏色產生（自己畫的，沒有授權問題）。"""
import numpy as np
from PIL import Image,ImageDraw,ImageFilter
import math
from parts import ART_DIR as DIR,THEME,CO,G,DG
rng=np.random.default_rng(7)
def noise(w,h,s):
    o=np.zeros((h,w),np.float32);a=1;t=0
    for k in (s,s/2,s/4,s/9):
        g=rng.random((max(2,int(h/k)+2),max(2,int(w/k)+2)),dtype=np.float32)
        o+=a*np.asarray(Image.fromarray(g).resize((w,h),3));t+=a;a*=.55
    o/=t; return (o-o.min())/(o.max()-o.min())
def water(mask,cols,fn=None,s=70,al=1):
    "mask 的形狀填上三個顏色的水彩；fn 存成 art() 用的圖，沒有 fn 就回傳圖"
    w,h=mask.size; m=np.asarray(mask,np.float32)/255; n=noise(w,h,s); n2=noise(w,h,s*1.7)
    n=np.clip((n-.25)*1.9,0,1)[...,None]; n2=np.clip((n2-.3)*2.2,0,1)[...,None]
    c=[np.array(x,np.float32) for x in cols]; rgb=c[0]*(1-n)+c[1]*n; rgb=rgb*(1-n2*.5)+c[2]*n2*.5
    e=np.asarray(mask.filter(ImageFilter.GaussianBlur(5)),np.float32)/255; edge=np.clip(1-e,0,1)*m
    a=m*al if fn is None else m*(.62+.25*(1-n[...,0])+.35*edge)
    im=Image.fromarray(np.dstack([rgb,np.clip(a,0,1)*255]).astype(np.uint8),"RGBA")
    if fn: im.save(DIR/f"{fn}.png")
    return im
def blob(w,h,r=.13,k=7,seed=0):
    g=np.random.default_rng(seed);im=Image.new("L",(w,h));P=[g.random()*6.28 for _ in range(5)];pt=[]
    for i in range(240):
        t=i/240*2*math.pi; q=1-r+r*sum(math.sin((j+1)*t+P[j])/(j+1) for j in range(1,5))
        pt.append((w/2+w/2*.94*q*math.cos(t),h/2+h/2*.94*q*math.sin(t)))
    ImageDraw.Draw(im).polygon(pt,fill=255);return im.filter(ImageFilter.GaussianBlur(1.2))
def rgb(h): return tuple(int(h[i:i+2],16) for i in(1,3,5))
def mix(a,b,t): return tuple(round(x+(y-x)*t) for x,y in zip(rgb(a),rgb(b)))
def leaf(w,h,rot=0,tooth=True,bend=.12):
    k=2;im=Image.new("L",(w*k,h*k));d=ImageDraw.Draw(im);L=[];R=[];N=60
    for j in range(N+1):
        t=j/N;y=h*k*(.04+.86*t);cx=w*k*(.5+bend*math.sin(t*3.1));r=w*k*.40*(math.sin(math.pi*t**.72)**.9 if 0<t<1 else 0)*(.9 if tooth and j%5==0 else 1);L.append((cx-r,y));R.append((cx+r,y))
    d.polygon(L+R[::-1],fill=255);m=[(w*k*(.5+bend*math.sin(q/20*3.1)),h*k*(.04+.86*q/20)) for q in range(21)];d.line(m+[(w*k*.5,h*k*.985)],fill=255,width=5)
    v=Image.new("L",im.size,255);e=ImageDraw.Draw(v);e.line(m,fill=120,width=4)
    for q in range(3,18,2):
        x,y=m[q];r=w*k*.34*math.sin(math.pi*(q/20)**.72)
        for s in(-1,1): e.line([(x,y),(x+s*r,y-h*k*.075)],fill=150,width=3)
    return Image.fromarray((np.asarray(im,np.float32)*np.asarray(v,np.float32)/255).astype(np.uint8)).rotate(rot,3,expand=True).filter(ImageFilter.GaussianBlur(1.1))
def draw_all():
    "照季節產生：badge 圓章、leaf1–3 葉子、wash1、wash2 色塊、page 美食頁的底。換季節會重畫"
    if (DIR/"season").is_file() and (DIR/"season").read_text()==THEME["season"]: return
    DIR.mkdir(parents=True,exist_ok=True)
    for f in DIR.glob("*.*"): f.unlink()
    water(blob(460,460,.035,seed=3),CO["badge"],"badge",70)
    water(leaf(300,420),CO["leaf1"],"leaf1",60);water(leaf(260,420,35,True,-.1),CO["leaf2"],"leaf2",55);water(leaf(300,380,-50),CO["leaf1"],"leaf3",60)
    water(blob(520,420,.22,seed=5),CO["wash1"],"wash1",90);water(blob(520,430,.22,seed=9),CO["wash2"],"wash2",80)
    water(Image.new("L",(1480,2000),255),CO["page"],"page",420)
    b=Image.new("RGBA",(1480,2000),CO["page"][2]+(255,));b.alpha_composite(Image.open(DIR/"page.png"));b.convert("RGB").save(DIR/"page.jpg",quality=86)
    (DIR/"season").write_text(THEME["season"])
