"""地圖的標記：讀者把小圖當成地點，所以小圖的中心就放在地點上，路線接到小圖，編號是貼在小圖角上的小標籤，站名緊貼小圖。
小圖一律不離開地點；擠不下時，整站一起推開（tune 自動找），不拉引線。"""
import math,random,time
import geomap as gm
def curve(P):
    n=len(P);g=lambda i:P[max(0,min(n-1,i))];S=[]
    for i in range(n-1):
        a,b,c,d=g(i-1),g(i),g(i+1),g(i+2);S.append((b,(b[0]+(c[0]-a[0])/6,b[1]+(c[1]-a[1])/6),(c[0]-(d[0]-b[0])/6,c[1]-(d[1]-b[1])/6),c))
    return S
def bez(s,t): u=1-t;return tuple(u**3*s[0][k]+3*u*u*t*s[1][k]+3*u*t*t*s[2][k]+t**3*s[3][k] for k in(0,1))
def route(X,order,dash=(),bow=10):
    # order 裡的 None＝中間不連線（隔幾天才去、不是同一段路）
    segs=[[]]
    for i in order:
        if i is None: segs.append([])
        else: segs[-1].append(i)
    legs=[(g[i],g[i+1]) for g in segs for i in range(len(g)-1)];C=[c for g in segs if len(g)>1 for c in curve([X[i] for i in g])]
    for i,(p,q) in enumerate(legs):
        a,b=X[p],X[q]
        if (q,p) in legs:  # 去和回是同一段：各彎向一邊
            r=math.dist(a,b) or 1;nx,ny=(b[1]-a[1])/r*bow,-(b[0]-a[0])/r*bow
        elif i in dash: nx,ny=0,-3
        else: continue
        C[i]=(a,(a[0]+(b[0]-a[0])*.34+nx,a[1]+(b[1]-a[1])*.34+ny),(a[0]+(b[0]-a[0])*.66+nx,a[1]+(b[1]-a[1])*.66+ny),b)
    return legs,C,[bez(c,t/24) for c in C for t in range(25)]
def bw(n,k): t=str(n);return .1 if not t else 12*k if len(t)<3 else (30 if "・" in t else 25)*k+1
def gap(r,p): return math.hypot(max(r[0]-p[0],0,p[0]-r[2]),max(r[1]-p[1],0,p[1]-r[3]))
def hit(p,q,m=0): return max(0,min(p[2],q[2])-max(p[0],q[0])+m)*max(0,min(p[3],q[3])-max(p[1],q[1])+m)
def place(stops,X,R,w,h,r,fs,k=1,keep=(),nf=7.4,dy2=9):
    """X＝小圖中心，r＝小圖白底圓的半徑。站名放在小圖的上下左右，編號放在四個角之一（先試左上）。
    回傳 (站名 [(x, 基線 y, 對齊)], 編號中心, 問題, 站名框, 編號框, 分數)"""
    N=len(X);D=[(a-r,b-r,a+r,b+r) for a,b in X];C=[];far=[(a,b) for a,b in R]
    for i,(a,b) in enumerate(X):
        q=stops[i];note=q.get("note","");W=max(gm.tw(q["name"],fs),gm.tw(note,nf) if note else 0);H=fs+(dy2 if note else 1);o=[]
        for sx in (0,-6,6,-13,13):
            o.append(("b",abs(sx)*.5,(a-W/2+sx,b+r+.5,a+W/2+sx,b+r+.5+H)));o.append(("t",2+abs(sx)*.5,(a-W/2+sx,b-r-1-H,a+W/2+sx,b-r-1)))
        for sy in (0,-6,6,-11,11):
            o.append(("r",1+abs(sy)*.5,(a+r+2,b-H/2+sy,a+r+2+W,b+H/2+sy)));o.append(("l",1.5+abs(sy)*.5,(a-r-2-W,b-H/2+sy,a-r-2,b+H/2+sy)))
        L=[]
        for side,c,bx in o:
            if q.get("at") and side!=q["at"]: continue
            c+=(max(0,3-bx[0])+max(0,2-bx[1])+max(0,bx[2]-w+3)+max(0,bx[3]-h+2))*50
            c+=12*sum(bx[0]-2.5<x<bx[2]+2.5 and bx[1]-2<y<bx[3]+2 for x,y in far)
            c+=sum(hit(bx,D[j],1.5)*6 for j in range(N) if j!=i)+sum(hit(bx,z,1)*8 for z in keep)
            cx,cy=(bx[0]+bx[2])/2,(bx[1]+bx[3])/2;own=math.dist((cx,cy),(a,b))
            c+=sum(max(0,own+5-math.dist((min(max(X[j][0],bx[0]),bx[2]),min(max(X[j][1],bx[1]),bx[3])),X[j]))*1.2 for j in range(N) if j!=i)*.6
            L.append((c,bx,side))
        C.append(sorted(L,key=lambda t:t[0])[:12])
    rnd=random.Random(1);best=None
    for t in range(5):
        I=[0 if t==0 else rnd.randrange(min(4,len(c))) for c in C]
        for _ in range(10):
            ch=False
            for i in range(N):
                f=lambda m:C[i][m][0]+sum(hit(C[i][m][1],C[j][I[j]][1],2)*4 for j in range(N) if j!=i);m=min(range(len(C[i])),key=f)
                if m!=I[i]: I[i]=m;ch=True
            if not ch: break
        e=sum(C[i][I[i]][0] for i in range(N))+sum(hit(C[i][I[i]][1],C[j][I[j]][1],2)*4 for i in range(N) for j in range(i))
        if best is None or e<best[0]: best=(e,I)
    e,I=best;LB=[C[i][I[i]][1] for i in range(N)];SD=[C[i][I[i]][2] for i in range(N)];T=[];B=[];BB=[]
    for i,(a,b) in enumerate(X):
        x0,y0,x1,y1=LB[i];T.append(((x0+x1)/2,y0+fs*.88,"middle") if SD[i] in "tb" else (x0,y0+fs*.88,"start") if SD[i]=="r" else (x1,y0+fs*.88,"end"))
        W=bw(stops[i]["n"],k);Hb=12*k;c=[]
        for m,(sx,sy) in enumerate(((-1,-1),(1,-1),(-1,1),(1,1))):
            u,v=a+sx*(r*.74+(W-Hb)*.56),b+sy*r*.74;z=(u-W/2,v-Hb/2,u+W/2,v+Hb/2)
            c.append((m*4+sum(hit(z,q,1.5) for q in LB)*5+sum(hit(z,D[j],1) for j in range(N) if j!=i)*4+sum(hit(z,q,1) for q in BB)*5+sum(hit(z,q) for q in keep)*5+(max(0,1-z[0])+max(0,1-z[1])+max(0,z[2]-w+1))*20+(3 if W>Hb*1.2 else .4)*sum(z[0]<x<z[2] and z[1]<y<z[3] for x,y in far),(u,v),z))
        z=min(c,key=lambda t:t[0]);B.append(z[1]);BB.append(z[2]);e+=z[0]
    bad=[];nm=lambda i:stops[i]["name"]
    for i in range(N):
        b=LB[i]
        if any(b[0]<x<b[2] and b[1]<y<b[3] for x,y in far): bad.append(nm(i)+"壓到路線")
        if b[0]<-1 or b[1]<-1 or b[2]>w+1 or b[3]>h+1: bad.append(nm(i)+"出界")
        if any(hit(b,z)>2 for z in keep): bad.append(nm(i)+"碰到標題或海名")
        if any(hit(D[i],z)>8 for z in keep): bad.append(nm(i)+"的小圖壓到標題、北標或海名")
        for j in range(N):
            if j!=i and hit(b,D[j])>4: bad.append(f"{nm(i)}碰到{nm(j)}的小圖")
            if hit(b,BB[j])>2: bad.append(f"{nm(i)}碰到編號 {stops[j]['n']}")
            if j<i:
                if hit(b,LB[j])>2: bad.append(f"{nm(i)}碰到{nm(j)}")
                if math.dist(X[i],X[j])<2*r-1: bad.append(f"{nm(i)}的小圖疊到{nm(j)}的小圖")
                if hit(BB[i],BB[j])>2 or hit(BB[i],D[j])>14 or hit(BB[j],D[i])>14: bad.append(f"{nm(i)}和{nm(j)}的編號太近")
    return T,B,bad,LB,BB,e
def under(X,legs,C,r):
    "路線從別站的小圖底下穿過的程度"
    return sum(max(0,r+5-min(math.dist(bez(c,u/20),p) for u in range(21))) for c,l in zip(C,legs) for j,p in enumerate(X) if j not in l)
def tune(stops,P0,X0,order,dash,w,h,r,fs,k,keep,move,secs,seed=1,line=True,lim=30):
    "自動微調站的位置（整站一起動）。印出的分數越低越好；回傳 move"
    rnd=random.Random(seed);best=(9e9,dict(move));t0=time.time();N=[q.get("id",q["n"]) for q in stops];first=True
    while first or time.time()-t0<secs:
        mv=dict(best[1])
        if not first:
            g=rnd.choice((3,6,10))
            for i in rnd.sample(range(len(N)),min(len(N),rnd.choice((1,1,2,3)))): a=mv.get(N[i],(0,0));mv[N[i]]=tuple(max(-lim,min(lim,a[c]+rnd.randint(-g,g))) for c in(0,1))
        first=False;X=[(a+mv.get(n,(0,0))[0],b+mv.get(n,(0,0))[1]) for n,(a,b) in zip(N,X0)];e=sum(math.hypot(*v)**1.3 for v in mv.values())*.12+gm.bearing_error(P0,X)[0]*5
        for i,(a,b) in enumerate(X):
            e+=(max(0,r+2-a)+max(0,r+2-b)+max(0,a+r+2-w)+max(0,b+r+2-h))*30
            e+=sum(hit(z,(a-r-2,b-r-2,a+r+2,b+r+2)) for z in keep)*3
            for j in range(i): e+=max(0,2*r+5-math.dist(X[i],X[j]))*25
        if e>best[0]: continue
        if line:
            legs,C,R=route(X,order,dash);e+=under(X,legs,C,r)*30
            for a,b in legs:
                e+=max(0,2*r+19-math.dist(X[a],X[b]))*4
                t=lambda Z:math.atan2(Z[b][1]-Z[a][1],Z[b][0]-Z[a][0]);d=abs((math.degrees(t(P0)-t(X))+180)%360-180);e+=max(0,d-25)*.8  # 相鄰兩站的方向不能差太多
        else: R=[(-99,-99)]
        if e>best[0]: continue
        z=place(stops,X,R,w,h,r,fs,k,keep);e+=z[5]*.5+len(z[2])*300
        if e<best[0]: best=(e,mv,z[2])
    print(f"微調：分數 {best[0]:.0f}，{best[2] or '沒有相碰'}",flush=True);return best[1]
