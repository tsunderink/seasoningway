"""Q 版地圖：和實際地理弱擬合。先照經緯度投影，太擠的站互相推開但保留方位；海岸線和地形在 detail.py 跟著同一個變形走，再用水彩畫。
小圖、編號、站名怎麼放在 pins.py。"""
import gzip,json,math,random,io
import numpy as np
from pathlib import Path
from PIL import Image,ImageDraw,ImageFilter
def merc(lon,lat): lon,lat=float(lon),float(lat);return (lon+180)/360,(1-math.asinh(math.tan(math.radians(lat)))/math.pi)/2
def project(pts,w,h,mg,stretch=1.5):
    "投影到畫面；長寬比差太多時兩軸可以差到 stretch 倍，方位不變"
    M=[merc(a,b) for a,b in pts];xs=[p[0] for p in M];ys=[p[1] for p in M];W,H=w-mg[0]-mg[2],h-mg[1]-mg[3]
    kx,ky=W/max(max(xs)-min(xs),1e-5),H/max(max(ys)-min(ys),1e-5);k=min(kx,ky);kx,ky=min(kx,k*stretch),min(ky,k*stretch)
    ox=mg[0]+(W-kx*(max(xs)-min(xs)))/2-kx*min(xs);oy=mg[1]+(H-ky*(max(ys)-min(ys)))/2-ky*min(ys)
    return [(ox+kx*a,oy+ky*b) for a,b in M],(kx,ky,ox,oy)
def spread(P,w,h,mg,d,pull=.02,n=900,T=None):
    "把距離小於 d 的站推開，同時拉回原來的位置；推的方向取自真實方位，所以誰在誰的北邊、東邊不會顛倒"
    O=np.array(P,float);T=O if T is None else np.array(T,float);X=T.copy();N=len(X)
    for t in range(n):
        F=(T-X)*pull
        for i in range(N):
            for j in range(i+1,N):
                v=X[j]-X[i];r=math.hypot(*v)
                if r<d:
                    u=O[j]-O[i];q=math.hypot(*u);u=u/q if q>.3 else np.array([1.,0.]);v=v/r if r>1e-6 else u
                    g=u*.75+v*.25;g/=max(math.hypot(*g),1e-6);s=(d-r)*.22;F[i]-=g*s;F[j]+=g*s
        X+=F;X[:,0]=X[:,0].clip(mg[0],w-mg[2]);X[:,1]=X[:,1].clip(mg[1],h-mg[3])
    return [tuple(p) for p in X]
def even(P,w,h,mg,t=.4):
    "站集中在一角時，把座標往平均分布拉 t 成；上下左右的先後順序不變"
    A=np.array(P,float);B=A.copy();n=len(A)
    for c,(lo,hi) in enumerate(((mg[0],w-mg[2]),(mg[1],h-mg[3]))):
        r=np.argsort(np.argsort(A[:,c]));B[:,c]=A[:,c]*(1-t)+(lo+(hi-lo)*(r+.5)/n)*t
    return [tuple(p) for p in B]
def bearing_error(O,X):
    "每一對站的方位差幾度：回傳 (平均, 最大)，太近的（2 px 內）不算"
    e=[]
    for i in range(len(O)):
        for j in range(i):
            a,b=np.subtract(O[i],O[j]),np.subtract(X[i],X[j])
            if math.hypot(*a)>2: e.append(abs((math.degrees(math.atan2(a[1],a[0])-math.atan2(b[1],b[0]))+180)%360-180))
    return sum(e)/max(1,len(e)),max(e,default=0)
def tw(s,fs): return sum(fs if ord(c)>0x2e7f else fs*.56 for c in s)
def patch(w,h,seed=1,amp=.035):
    "水彩紙片的外形：圓角長方形，邊緣不規則"
    g=np.random.default_rng(seed);im=Image.new("L",(w,h));P=[g.random()*6.28 for _ in range(7)];pt=[]
    for i in range(360):
        t=i/360*2*math.pi;c,s_=math.cos(t),math.sin(t);q=(abs(c)**5+abs(s_)**5)**(-1/5)*(.955-amp*.5+amp*.5*sum(math.sin((j+2)*t+P[j])/(j+1)**.5 for j in range(7))/2)
        pt.append((w/2+w/2*q*c,h/2+h/2*q*s_))
    ImageDraw.Draw(im).polygon(pt,fill=255);return im.filter(ImageFilter.GaussianBlur(1.4))
