"""地圖的細節：從旅程的 cache/base 取海岸、湖泊、主要河流、縣界和地形起伏，全部跟著站點的位移一起變形。"""
import gzip,json,math,io,heapq
import numpy as np
from PIL import Image,ImageDraw,ImageFilter
class Base:
    "讀 cache/base；同一份資料只解一次"
    def __init__(s,base):
        import mapbox_vector_tile as mvt
        m=json.loads((base/"tiles.json").read_text());s.ix,s.sets=m["index"],m["sets"];s.b=(base/"data.bin").read_bytes();s.mvt=mvt;s.c={};s._r=None
    def raw(s,k): a=s.ix[k];return s.b[a[0]:a[0]+a[1]]
    def tiles(s,name,z): return [(int(k.split("/")[2]),int(k.split("/")[3]),k) for k in s.ix if k.startswith(f"{name}/{z}/")]
    def dec(s,k):
        if k not in s.c: s.c[k]=s.mvt.decode(gzip.decompress(s.raw(k)),default_options={"y_coord_down":True})
        return s.c[k]
    def has(s,layer): return any(layer in s.dec(k) for k in s.ix if k.startswith("w/"))
    def lines(s,name,z,layer,ok):
        "一層的線，座標換成 0–1 的麥卡托，剪掉圖磚邊緣的重複"
        n=2**z;o=[]
        for tx,ty,k in s.tiles(name,z):
            L=s.dec(k).get(layer)
            if not L: continue
            E=L["extent"]
            for f in L["features"]:
                g=f["geometry"]
                if "LineString" not in g["type"] or not ok(f["properties"]): continue
                for ln in (g["coordinates"] if g["type"].startswith("Multi") else [g["coordinates"]]):
                    c=[]
                    for a,b in ln:
                        if -1<=a<=E+1 and -1<=b<=E+1: c.append(((tx+a/E)/n,(ty+b/E)/n))
                        else:
                            if len(c)>1: o.append(c)
                            c=[]
                    if len(c)>1: o.append(c)
        return o
    def rivers(s,top=40):
        "把河的線段接成網，取每條水系最長的幹流；回傳 [(長度, 點)]，長的在前"
        if s._r is None:
            z=min(9,s.sets["f"][1]) if "f" in s.sets else s.sets["w"][1];u=2**z*4096;q=lambda p:(round(p[0]*u/10),round(p[1]*u/10));G={}
            for ln in s.lines("f",z,"water",lambda p:p.get("kind")=="river"):
                a,b=q(ln[0]),q(ln[-1]);d=sum(math.dist(ln[i],ln[i+1]) for i in range(len(ln)-1))
                if a!=b: G.setdefault(a,[]).append((b,d,ln));G.setdefault(b,[]).append((a,d,ln[::-1]))
            def far(st):
                D={st:0};P={};h=[(0,st)]
                while h:
                    d,v=heapq.heappop(h)
                    if d>D[v]: continue
                    for w,e,ln in G[v]:
                        if d+e<D.get(w,9e9): D[w]=d+e;P[w]=(v,ln);heapq.heappush(h,(d+e,w))
                m=max(D,key=D.get);return m,D,P
            seen=set();R=[]
            for v in list(G):
                if v in seen: continue
                a,D,_=far(v);seen|=set(D)
                for _ in range(3):
                    b,D2,P=far(a);pt=[];used=[]
                    while b in P: p,ln=P[b];pt=ln+pt if not pt else ln[:-1]+pt;used.append((p,b));b=p
                    if D2 and len(pt)>1: R.append((max(D2.values()),pt))
                    break
            s._r=sorted(R,key=lambda r:-r[0])
        return s._r[:top]
class Warp:
    "站點從 O 移到 X，周圍的地形跟著移"
    def __init__(s,O,X): s.O=np.array(O,float);s.X=np.array(X,float)
    def disp(s,gx,gy):
        num=[np.zeros_like(gx),np.zeros_like(gx)];den=np.full_like(gx,2e-5)
        for (a,b),(c,d) in zip(s.O,s.X): q=(1/((gx-c)**2+(gy-d)**2+60))**1.5;num[0]+=q*(c-a);num[1]+=q*(d-b);den+=q
        return num[0]/den,num[1]/den
    def fwd(s,P):
        "原來的畫面座標 → 變形後的座標（反覆逼近）"
        P=np.array(P,float);Q=P.copy()
        for _ in range(25): dx,dy=s.disp(Q[:,0],Q[:,1]);Q=Q*.4+(P+np.stack([dx,dy],1))*.6
        return Q
def raster(B,view,warp,w,h,S=4):
    "回傳變形後的 (陸地, 湖和寬的河, 地形起伏)，都是 0–255 的 L 圖"
    kx,ky,ox,oy=view;pad=60;K=3;W,H=int(w+2*pad)*K,int(h+2*pad)*K;ld,wt,hs=(Image.new("L",(W,H),0) for _ in range(3))
    def each(name,z,cb):
        n=2**z
        for tx,ty,k in B.tiles(name,z):
            x0,y0=(tx/n*kx+ox+pad)*K,(ty/n*ky+oy+pad)*K;sx,sy=kx/n*K,ky/n*K;b=(max(0,round(x0)),max(0,round(y0)),min(W,round(x0+sx)),min(H,round(y0+sy)))
            if b[2]>b[0] and b[3]>b[1]: cb(k,x0,y0,sx,sy,b)
    def poly(L,ok,x0,y0,sx,sy,b):
        t=Image.new("L",(b[2]-b[0],b[3]-b[1]),0);d=ImageDraw.Draw(t)
        for f in (L or {"features":[]})["features"]:
            g=f["geometry"]
            if "Polygon" not in g["type"] or not ok(f["properties"]): continue
            for part in (g["coordinates"] if g["type"].startswith("Multi") else [g["coordinates"]]):
                for i,r in enumerate(part):
                    if len(r)>2: d.polygon([(a/L["extent"]*sx+x0-b[0],c/L["extent"]*sy+y0-b[1]) for a,c in r],fill=0 if i else 255)
        return t
    def vec(k,x0,y0,sx,sy,b):
        T=B.dec(k);ld.paste(poly(T.get("earth"),lambda p:1,x0,y0,sx,sy,b),b[:2]);wt.paste(poly(T.get("water"),lambda p:p.get("kind")!="ocean",x0,y0,sx,sy,b),b[:2])
    def hill(k,x0,y0,sx,sy,b):
        a=Image.open(io.BytesIO(B.raw(k))).getchannel("A");u,v=a.width/sx,a.height/sy;f=lambda q,m:max(0,min(m,q))  # 只放大看得到的部分：整張展開會用光記憶體
        q=(f((b[0]-x0)*u,a.width),f((b[1]-y0)*v,a.height),f((b[2]-x0)*u,a.width),f((b[3]-y0)*v,a.height))
        if q[2]>q[0] and q[3]>q[1]: hs.paste(a.resize((b[2]-b[0],b[3]-b[1]),3,box=q),b[:2])
    each("w",min(6,B.sets["w"][1]),vec)
    if "f" in B.sets and kx/2**7>=60: each("f",8 if kx/2**8>=110 else 7,vec)
    if "h" in B.sets:
        for z in (6,7,8):
            if kx/2**z>=40 and B.tiles("h",z): each("h",z,hill)
    gy,gx=np.mgrid[0:h*S,0:w*S].astype(np.float32)/S;dx,dy=warp.disp(gx,gy)
    sx=((gx-dx+pad)*K).clip(0,W-1).astype(int);sy=((gy-dy+pad)*K).clip(0,H-1).astype(int)
    return [Image.fromarray(np.asarray(a)[sy,sx]) for a in (ld,wt,hs)]
def smooth(m,r,S): return m.filter(ImageFilter.GaussianBlur(r*S)).point(lambda v:max(0,min(255,int((v-118)*12)))).filter(ImageFilter.GaussianBlur(.7))
def drop(m,least):
    "拿掉太小的湖，只留看得出形狀的"
    from scipy import ndimage as nd
    a=np.asarray(m)>128;l,n=nd.label(a);z=nd.sum(a,l,range(n+1));return Image.fromarray(np.where((z>=least)[l]&a,np.asarray(m),0).astype(np.uint8))
def simplify(P,step=3.2):
    "隔幾 px 取一點，畫出來是順的線"
    o=[P[0]]
    for p in P[1:-1]:
        if math.dist(p,o[-1])>=step: o.append(p)
    return o+[P[-1]]
def paths(L,view,warp,w,h,step=3.2,least=8,tear=None):
    "麥卡托的線 → 變形後、落在畫面裡的線"
    kx,ky,ox,oy=view;o=[]
    for ln in L:
        P=np.array(ln)*[kx,ky]+[ox,oy]
        if P[:,0].max()<-20 or P[:,0].min()>w+20 or P[:,1].max()<-20 or P[:,1].min()>h+20: continue
        Q=warp.fwd(P);c=[];r=np.hypot(*np.diff(Q,axis=0).T)/np.maximum(np.hypot(*np.diff(P,axis=0).T),1e-3);r=np.r_[r[:1],r]
        r=np.convolve(np.pad(r,4,"edge"),np.ones(9)/9,"valid")  # 拉得太開的地方會出現怪線，斷開不畫
        for p,k in zip(Q,r):
            if -2<=p[0]<=w+2 and -2<=p[1]<=h+2 and (tear is None or k<tear): c.append(tuple(p))
            else:
                if len(c)>1:o.append(c)
                c=[]
        if len(c)>1:o.append(c)
    return [simplify(c,step) for c in o if sum(math.dist(c[i],c[i+1]) for i in range(len(c)-1))>=least]
def d_of(P):
    "點 → 平滑的 SVG 路徑"
    s=f"M{P[0][0]:.1f} {P[0][1]:.1f}"
    for i in range(1,len(P)-1): s+=f"Q{P[i][0]:.1f} {P[i][1]:.1f} {(P[i][0]+P[i+1][0])/2:.1f} {(P[i][1]+P[i+1][1])/2:.1f}"
    return s+f"L{P[-1][0]:.1f} {P[-1][1]:.1f}"
def peaks(relief,land,water,boxes,route,w,h,S,n=26,gap=15,size=(9,15),seed=3,rm=7):
    "在地形最陡的地方放小雪山；避開路線、編號、圖示、站名和湖。回傳 [(x, y, 大小)]，由北往南"
    a=np.asarray(relief.filter(ImageFilter.GaussianBlur(5*S))).astype(float);l=np.asarray(land.filter(ImageFilter.MinFilter(9)));wt=np.asarray(water)
    loc=np.asarray(relief.filter(ImageFilter.GaussianBlur(26*S))).astype(float);a=a/(loc+a.mean()*.5)  # 和附近比，不要全擠在最高的山區
    c=[(a[int(y*S),int(x*S)],x,y) for y in np.arange(12,h-4,2.5) for x in np.arange(10,w-10,2.5)];c.sort(reverse=True);t=np.percentile([q[0] for q in c],52);R=np.array(route);o=[]
    top=c[0][0] or 1
    for v,x,y in c:
        if v<t or len(o)>=n: break
        s=size[0]+(size[1]-size[0])*min(1,v/top);bx=(x-s*.62,y-s*.75,x+s*.62,y+1.5)
        if bx[0]<3 or bx[1]<3 or bx[2]>w-3 or any(math.dist((x,y),(p[0],p[1]))<gap*(.75+s/size[1]*.35) for p in o): continue
        if any(bx[0]<b[2]+1.5 and bx[2]>b[0]-1.5 and bx[1]<b[3]+1.5 and bx[3]>b[1]-1.5 for b in boxes): continue
        if len(R) and ((R[:,0]>bx[0]-rm*.7)&(R[:,0]<bx[2]+rm*.7)&(R[:,1]>bx[1]-rm*.6)&(R[:,1]<bx[3]+rm*.6)).any(): continue
        X0,Y0,X1,Y1=[max(0,int(q*S)) for q in bx]
        if l[Y0:Y1,X0:X1].min(initial=255)<128 or wt[Y0:Y1,X0:X1].max(initial=0)>128: continue
        o.append((x,y,s))
    return sorted(o,key=lambda p:p[1])
