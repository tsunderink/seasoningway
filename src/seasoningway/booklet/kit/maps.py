"""Q 版地圖，和實際地理弱擬合：方位和大概位置認得出來，距離不準。畫法在 geomap.py。
會動到版面的問題（站名相碰、壓到路線、出界）集中在 BAD，build.py 最後列出來，有一項就要改。"""
from parts import *
from icons import icon,IC
import geomap as gm,detail as dt,pins
import random,time
import numpy as np
import watercolor as wc
from PIL import ImageFilter,ImageChops
BAD=[];HAL="stroke:#fff;stroke-width:2.6px;stroke-linejoin:round;paint-order:stroke"
def mix(a,b,t): a=wc.rgb(a) if isinstance(a,str) else a;b=wc.rgb(b) if isinstance(b,str) else b;return "#%02x%02x%02x"%tuple(round(x+(y-x)*t) for x,y in zip(a,b))
curve,bez=pins.curve,pins.bez
def path(S_): return f"M{S_[0][0][0]:.1f} {S_[0][0][1]:.1f}"+"".join(f"C{a[0]:.1f} {a[1]:.1f} {b[0]:.1f} {b[1]:.1f} {c[0]:.1f} {c[1]:.1f}" for _,a,b,c in S_)
def road(S_,w=1,arrows=()):
    d=path(S_);return f'<path d="{d}" fill="none" stroke="#fff" stroke-width="{6.6*w}" stroke-linecap="round"/><path d="{d}" fill="none" stroke="{ROAD}" stroke-width="{3.8*w}" stroke-linecap="round"/><path d="{d}" fill="none" stroke="#fff" stroke-width="{1*w}" stroke-dasharray="3.4 3.4"/>'
def label(x,y,name,note="",an="middle",fs=8.6):
    o=f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{an}" fill="{BK}" style="font-size:{fs}px;font-weight:700;{HAL}">{name}</text>'
    return o+(f'<text x="{x:.1f}" y="{y+9:.1f}" text-anchor="{an}" fill="{G}" style="font-size:7.4px;font-weight:500;{HAL}">{note}</text>' if note else "")
def stree(x,y,s=1):
    "積雪的小樹"
    return f'<g transform="translate({x} {y}) scale({s})"><path d="M0 0V-6" stroke="#7a5a48" stroke-width="1.500"/><path d="M-7 -4L0 -22L7 -4Q0 -1.500 -7 -4Z" fill="#5a9f86"/><path d="M-3.600 -13L0 -22L3.600 -13Q1.800 -14.800 .6 -12.600Q-1.200 -14.600 -3.600 -13Z" fill="#fff"/><path d="M-6 -6.500Q-3 -8.500 -1 -6.200Q2 -8.400 5.600 -7.200" fill="none" stroke="#fff" stroke-width="1.300" stroke-linecap="round"/></g>'
def ll(p): l=json.loads((TRIP/f"places/{p}.json").read_text(encoding="utf-8"))["location"];return l["lon"],l["lat"]
_B={}
def base():
    "旅程的底圖；沒有時回傳 None"
    p=TRIP/"cache/base"
    if p not in _B:
        try: _B[p]=dt.Base(p)
        except (OSError,KeyError,ValueError,ImportError): _B[p]=None;print("沒有底圖，地圖不會有海岸線和地形：先執行 python3 sw.py fetch <旅程> basemap")
    return _B[p]
SNOW=THEME.get("season","winter")=="winter"
C_LAKE=mix(CO["sea"][1],"#5fa8d0",.25);C_RIVER=mix(CO["sea"][1],"#4f9fd0",.4);C_LINE=mix(CO["road"],CO["sea"][1],.45);C_HILL=mix(CO["road"],CO["sea"][1],.4) if SNOW else mix(CO["road"],CO["leaf1"][2],.7)
def wash_map(ly,w,h,S,seed):
    "海和陸地是淡水彩，山區淡淡暈一層，湖和海同色系，海岸線細而清楚"
    B=gm.patch(w*S,h*S,seed)
    if ly is None: return wc.water(B,CO["land"],None,70*S/4,1)
    mask,lake,rel=ly;o=wc.water(B,CO["sea"],None,90*S/4,.86);m=ImageChops.multiply(mask,B);ld=wc.water(m,CO["land"],None,70*S/4,1)
    r=np.asarray(rel.filter(ImageFilter.GaussianBlur(S*.7)),np.float32);on=np.asarray(mask)>128;r=np.clip(r/max(np.percentile(r[on],99.5) if on.any() else 1,1),0,1)
    ld.paste(Image.new("RGBA",ld.size,C_HILL),(0,0),ImageChops.multiply(Image.fromarray((r**1.15*118).astype(np.uint8)),m));o.alpha_composite(ld)
    o.paste(Image.new("RGBA",o.size,C_LAKE),(0,0),ImageChops.multiply(ImageChops.multiply(lake,mask),B))
    ol=lambda q,a,b:ImageChops.multiply(ImageChops.subtract(q.filter(ImageFilter.MaxFilter(a)),q.filter(ImageFilter.MinFilter(b))),B.filter(ImageFilter.MinFilter(5))).filter(ImageFilter.GaussianBlur(S*.16))
    e=ImageChops.lighter(ol(mask,2*S//2+1,3).point(lambda v:int(v*.9)),ol(lake,3,3).point(lambda v:int(v*.55)))
    o.paste(Image.new("RGBA",o.size,mix(CO["road"],CO["sea"][1],.45)),(0,0),ImageChops.multiply(e,o.getchannel("A")));return o
def peak(x,y,s):
    "小山；冬天才有雪"
    a,b=(mix(CO["sea"][1],CO["road"],.1),C_LINE) if SNOW else (mix(CO["leaf1"][2],"#ffffff",.25),mix(CO["leaf1"][0],CO["road"],.3))
    return f'<g transform="translate({x:.1f} {y:.1f}) scale({s/20:.3f})"><path d="M-12 0Q-6.500 -4 -3.200 -11.500Q0 -16 3 -11.500Q6 -4.500 12 0Z" fill="{a}" stroke="{b}" stroke-width="1.300" stroke-linejoin="round"/>'+('<path d="M-5.600 -7Q-4.200 -9.400 -3.200 -11.500Q0 -16 3 -11.500Q4 -9 5.400 -7L2.600 -8.400L.4 -5.600L-2 -8.200Z" fill="#fff"/>' if SNOW else "")+'</g>'
def cut(q,ok):
    c=[]
    for p in q:
        if ok(p): c.append(p)
        else:
            if len(c)>1: yield c
            c=[]
    if len(c)>1: yield c
def cross(a,b,c,d):
    f=lambda p,q,r:(q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0])
    return f(a,b,c)*f(a,b,d)<0 and f(c,d,a)*f(c,d,b)<0
def badge_(x,y,n,stay,k):
    if n=="": return ""  # 沒有編號就只畫小圖和名字
    W=pins.bw(n,k);H_=12*k;return f'<rect x="{x-W/2:.1f}" y="{y-H_/2:.1f}" width="{W:.1f}" height="{H_:.1f}" rx="{H_/2:.1f}" fill="{IN if stay else OR}" stroke="#fff" stroke-width="1"/><text x="{x:.1f}" y="{y+2.6*k:.1f}" text-anchor="middle" fill="#fff" style="font-size:{7.2 if k==1 else 6.4}px;font-weight:700">{n}</text>'
def geo_map(x,y,w,h,stops,name,z=2,s=24,fs=8.6,d=44,mg=(30,30,30,30),k=1,rw=1,close=False,keep=(),texts=(),ev=.4,pull=.03,stretch=1.6,move={},order=None,line=True,north=None,dash=(),at={},regions={},peaks=(24,15,(10,16)),rivers=(18,.9),tune_secs=0,decor="",head="",seed=12):
    """和實際地理弱擬合的 Q 版地圖。stops＝[dict(n=編號, name=, note=, icon=, place=地點檔 id, stay=住這裡, at="t|b|l|r")]，同一個地點只寫一次。
    order＝走的順序（stops 的索引），去了又回來就寫兩次；close＝終點到起點畫虛線；line=False 只畫點。
    小圖的中心就是地點，編號貼在小圖的角上。move＝{編號或名稱:(dx,dy)} 整站推開；at＝站名放小圖的哪一邊；d＝兩站至少隔多遠；mg＝左上右下留白。
    dash＝電車、步行的路段（order 的第幾段，從 0 數），畫虛線；at＝{第幾段:0–1} 箭頭的位置。
    regions＝{"縣名":(經度,緯度)} 縣的中間點，程式在縣界裡找空位，放不下就不寫；peaks＝(最多幾座山, 間隔, (最小, 最大))；rivers＝(最多幾條, 線寬)。
    tune_secs＝自動微調站的位置幾秒，印出 move，貼回來後改回 0。
    texts＝[(x,y,字級,"日本海")] 海或縣名；keep＝不能放站名的框；north＝北標的位置。"""
    MAPS.append((x,y,w,h))
    P0,view=gm.project([ll(q["place"]) for q in stops],w,h,mg,stretch);X=gm.spread(P0,w,h,mg,d,pull,T=gm.even(P0,w,h,mg,ev));mv=lambda q:move.get(q["name"],move.get(q["n"],(0,0)));X=[(a+mv(q)[0],b+mv(q)[1]) for q,(a,b) in zip(stops,X)]
    nx_,ny_=north or (w-15,9)
    order=order or list(range(len(stops)));keep=list(keep)+[(a-gm.tw(t,q)*.62,b-q,a+gm.tw(t,q)*.62,b+2) for a,b,q,t in texts]+[(nx_-8,ny_-4,nx_+8,ny_+19)]
    r=s*.6
    if tune_secs:
        ids=[q["name"] if q["name"] in move else q["n"] if q["n"] in move else q["name"] for q in stops];X0=[(a-mv(q)[0],b-mv(q)[1]) for q,(a,b) in zip(stops,X)]
        move=pins.tune([{**q,"id":i} for q,i in zip(stops,ids)],P0,X0,order,dash,w,h,r,fs,k,keep,{i:mv(q) for q,i in zip(stops,ids)},tune_secs,line=line);print(f"地圖「{name}」：move={move}")
        X=[(a+mv(q)[0],b+mv(q)[1]) for q,(a,b) in zip(stops,X0)]
    legs,S_,R=pins.route(X,order,dash)
    if not line: S_=[];R=[(-99,-99)]
    if close: a,b=X[order[-1]],X[order[0]];R+=[(a[0]+(b[0]-a[0])*t/20,a[1]+(b[1]-a[1])*t/20) for t in range(21)]
    T,BG,bad,BX,BB,_=pins.place(stops,X,R,w,h,r,fs,k,keep)
    if line and pins.under(X,legs,S_,r-4)>0: bad.append("路線從別站的小圖底下穿過")
    e=gm.bearing_error(P0,X);print(f"地圖「{name}」：方位平均差 {e[0]:.0f} 度、最多 {e[1]:.0f} 度")
    if bad: BAD.append(f"地圖「{name}」："+"、".join(bad))
    B_=base();ly=None
    if B_: W=dt.Warp(P0,X);ly=dt.raster(B_,view,W,w,h,4);ly=[dt.smooth(ly[0],.45,4),dt.drop(dt.smooth(ly[1],.3,4),500),ly[2]]
    im=wash_map(ly,w,h,4,seed);f=ART_DIR/f"map_{name}.png";im.save(f);o=""
    if ly:
        BX2=BX+BB+[(a-r,b-r,a+r,b+r) for a,b in X]+keep;o='<g>'
        lnd=ly[0].load();on=lambda x_,y_:0<=x_<w and 0<=y_<h and lnd[int(x_*4),int(y_*4)]>128
        sm=gm.patch(w*2,h*2,seed).load();ins=lambda x_,y_:1<x_<w-1 and 1<y_<h-1 and sm[int(x_*2),int(y_*2)]>200
        free=lambda p:not any(b[0]-1.5<p[0]<b[2]+1.5 and b[1]-1.5<p[1]<b[3]+1.5 for b in keep)  # 標題、指北針、海名底下不走線
        clip=lambda PP:[c for q in PP for c in cut(q,lambda p:on(*p) and ins(*p) and free(p))]
        bd0=dt.paths(B_.lines("f" if view[0]/2**8>110 else "w",8 if view[0]/2**8>110 else 6,"boundaries",lambda p:p.get("kind")=="region"),view,W,w,h,2.6,3);bd=clip(bd0)
        if regions and not B_.has("boundaries") and "b" not in _B: _B["b"]=1;print("底圖沒有縣界，縣名可能放到別的縣：重新執行 python3 sw.py fetch <旅程> basemap；抓過還是沒有，就是這個範圍沒有縣界，看圖確認縣名的位置")
        o+="".join(f'<path d="{dt.d_of(q)}" fill="none" stroke="{C_LINE}" stroke-width=".8" stroke-dasharray="3.2 2.2"/>' for q in bd)
        rr=clip(dt.paths([p for _,p in B_.rivers(260)],view,W,w,h,2.2,16,2.6));rr=[q for q in rr if sum(math.dist(q[i],q[i+1]) for i in range(len(q)-1))<2.3*math.hypot(max(p[0] for p in q)-min(p[0] for p in q),max(p[1] for p in q)-min(p[1] for p in q))];rr.sort(key=lambda q:-sum(math.dist(q[i],q[i+1]) for i in range(len(q)-1)))
        o+="".join(f'<path d="{dt.d_of(q)}" fill="none" stroke="{C_RIVER}" stroke-width="{rivers[1]*(1.25 if i<6 else .8):.2f}" stroke-linecap="round" stroke-linejoin="round"/>' for i,q in enumerate(rr[:rivers[0]]))+'</g>'
        if regions:  # 縣名：從縣的中間往外找空位，放不下就不寫
            for t,p in regions.items():
                m_=gm.merc(*p);c=W.fwd([(m_[0]*view[0]+view[2],m_[1]*view[1]+view[3])])[0];best=None
                if not(0<c[0]<w and 0<c[1]<h): continue
                for dy in range(-48,49,3):
                    for dx in range(-70,71,3):
                        a,b=c[0]+dx,c[1]+dy;bx=(a-14,b-7.5,a+14,b+2);g=math.hypot(dx,dy)
                        if (best and g>=best[0]) or not all(on(u,v) and ins(u,v) for u in(bx[0]-2,a,bx[2]+2) for v in(bx[1],bx[3])): continue
                        if any(bx[0]<q[2]+3 and bx[2]>q[0]-3 and bx[1]<q[3]+2.5 and bx[3]>q[1]-2.5 for q in BX2): continue
                        if any(bx[0]-5<r_[0]<bx[2]+5 and bx[1]-4.5<r_[1]<bx[3]+4.5 for r_ in R): continue
                        if any(bx[0]<r_[0]<bx[2] and bx[1]<r_[1]<bx[3] for q in bd for r_ in q): continue
                        if any(cross((c[0],c[1]),(a,b-3),q[i],q[i+1]) for q in bd0 for i in range(len(q)-1)): continue  # 不越過縣界
                        best=(g,a,b,bx)
                if best: BX2.append(best[3]);o+=f'<text x="{best[1]:.1f}" y="{best[2]:.1f}" text-anchor="middle" fill="{mix(CO["road"],CO["sea"][1],.25)}" style="font:500 7.4px Chiron Hei HK;letter-spacing:.1em;stroke:#fff;stroke-width:2px;paint-order:stroke">{t}</text>'
        PK_=dt.peaks(ly[2],ly[0],ly[1],BX2,R,w,h,4,n=peaks[0],gap=peaks[1],size=peaks[2],rm=8*rw) if peaks[0] else []
        o+="".join(peak(*q) for q in PK_ if all(ins(q[0]+u*q[2]*.62,q[1]) for u in(-1,0,1)) and ins(q[0],q[1]-q[2]*.8))
    o+="".join(f'<text x="{a}" y="{b}" text-anchor="middle" fill="{mix(CO["road"],CO["sea"][1],.25)}" style="font:400 {q}px Huninn;letter-spacing:.2em">{t}</text>' for a,b,q,t in texts)+decor+f'<g transform="translate({nx_} {ny_})"><path d="M0 0L4 9L0 7L-4 9Z" fill="{ROAD}"/><text y="17" text-anchor="middle" fill="{ROAD}" style="font-size:6.4px;font-weight:700;{HAL}">北</text></g>'
    if close: a,b=X[order[-1]],X[order[0]];o+=f'<path d="M{a[0]:.1f} {a[1]:.1f}L{b[0]:.1f} {b[1]:.1f}" stroke="{ROAD}" stroke-width="1.5" stroke-dasharray="1 3.6" stroke-linecap="round"/>'
    for i in range(len(S_)):
        if i in dash: d_=path([S_[i]]);o+=f'<path d="{d_}" fill="none" stroke="#fff" stroke-width="{5*rw}" stroke-linecap="round"/><path d="{d_}" fill="none" stroke="{G}" stroke-width="{2*rw}" stroke-dasharray="4 3"/>'
        else: o+=road([S_[i]],rw,())
    for i in range(len(S_)):  # 箭頭放在兩個小圖之間看得到的那一段的中間
        ts=[t/40 for t in range(41) if min(math.dist(bez(S_[i],t/40),S_[i][0]),math.dist(bez(S_[i],t/40),S_[i][3]))>r+3 and all(pins.gap(z,bez(S_[i],t/40))>4 for z in BB)]
        if len(ts)>1: o+=arrow(S_[i],rw*(.72 if i in dash else 1),at.get(i,ts[len(ts)//2]))
    for q,(a,b) in zip(stops,X): o+=f'<circle cx="{a:.1f}" cy="{b:.1f}" r="{r+1.2:.1f}" fill="#fff"/><circle cx="{a:.1f}" cy="{b:.1f}" r="{r:.1f}" fill="#fff" stroke="{IN if q.get("stay") else OR}" stroke-width="{1.3*k:.2f}"/>'+icon(q["icon"],a,b,s*.86)
    for q,(u,v),(tx_,ty,an) in zip(stops,BG,T): o+=badge_(u,v,q["n"],q.get("stay"),k)+label(tx_,ty,q["name"],q.get("note",""),an,fs)
    return f'<div style="{st(x,y,w,h,z)}"><img src="{uri(f,w*3)}" style="position:absolute;left:0;top:0;width:{w}px;height:{h}px"><svg style="position:absolute;left:0;top:0;overflow:visible" width="{w}" height="{h}">{o}</svg>{head}</div>'
def arrow(q,w,t=.5):
    p,a,b=bez(q,t),bez(q,t-.04),bez(q,t+.04);return f'<path d="M-4.500 -5L5.500 0L-4.500 5L-2.500 0Z" transform="translate({p[0]:.1f} {p[1]:.1f}) rotate({math.degrees(math.atan2(b[1]-a[1],b[0]-a[0])):.0f}) scale({.82*w:.2f})" fill="{OR}" stroke="#fff" stroke-width="1.2" stroke-linejoin="round"/>'
_N=r"[\d.]+(?: ?[–~～到至-] ?[\d.]+)?";_T=rf"(?:{_N} ?小時(?:半| ?\d+ ?分鐘?)?|{_N} ?分鐘?)"
TIME=rf"(?>{_T}(?: ?[–~～到至-] ?{_T})?)(?=\s*(?:[，、,；;。.（）()⚠/：:！!「]|$))"  # 範圍兩端可以各有單位；後面要是標點或結尾，才不會漏掉沒認出的部分
KM_FIRST=re.compile(rf"(?:[\s全程天共約]*(?:開車|自駕)[\s全程天共約：:]*|[\s約]*)([\d,.]+(?: ?[–~～到至-] ?[\d,.]+)?) ?km(?>(?:[\s，、,；;：:（(大約全程共需車開行駛]*({TIME}))?)(?!\s*[（(]?\s*(?:步行|健行|徒步|走路|騎)(?!\D{{0,3}}\d))")
ONE_TIME=re.compile(rf"[^\d]*?({TIME})[^\d]*")
def drive_text(date):
    "里程和時間只取 itinerary.json 的 travel，和其他頁是同一個數字。只認得指引寫的兩種寫法，其他的不猜：不顯示並提醒"
    day=next((d for d in json.loads((TRIP/"itinerary.json").read_text(encoding="utf-8"))["days"] if d["date"]==date),{});t=re.sub(r"\[([^\]]*)\]\([^)]*\)",r"（\1）",day.get("travel") or "")
    if m:=KM_FIRST.match(t): km,time_=m[1],m[2]
    elif m:=ONE_TIME.fullmatch(t): km,time_=None,m[1]
    else: km=time_=None
    if not time_ and re.search(r"\d ?(?:個半?|半)? ?(?:小時|分)",t) or not km and re.search(r"\d ?km",t): print(f"{date} 的小地圖沒有顯示完整的車程：itinerary.json 的 travel，開車的日子要把全天的里程和時間寫在最前面，不開車的日子只寫一個時間；或用 sub 自己寫")
    return "，".join(q for q in(f"開 {km} km" if km else "",f"約 {time_}" if time_ else "") if q)
def trip_map(x,y,w,h,stops,title="這趟怎麼走？",sub="方位照實際的位置",**kw):
    "整趟的總圖，建議 400×468。標題放左上角，那裡有站就用 keep、move 讓開"
    a=max(gm.tw(title,19)*1.15,gm.tw(sub,8.6))
    head=f'<div class="hd" style="{st(6,22,None,None,3)}position:absolute;font-size:19px;color:{DG};line-height:1.3">{jit(title,3)}</div><div class="lms" style="{st(8,48,None,None,3)}position:absolute">{sp(sub)}</div>'
    kw.setdefault("mg",(40,48,46,50));kw["keep"]=[(0,16,a+8,66+13*sub.count("<br>")),*kw.get("keep",())];return geo_map(x,y,w,h,stops,"總圖",head=head,**kw)
def day_map(x,y,w,h,date,stops,title=None,sub=None,**kw):
    "每日小地圖，至少 170×90；標題「1/16 這天怎麼走」和里程放左上角"
    _,m,d=date.split("-");sub=drive_text(date) if sub is None else sub;title=title or f"{int(m)}/{int(d)} 這天怎麼走"
    head=f'<div class="dmh">{title}</div>'+(f'<div class="dms">{sp(sub)}</div>' if sub else "")
    for a,b in dict(z=4,s=21,k=.9,rw=.85,d=46,mg=(46,34,48,34)).items(): kw.setdefault(a,b)
    kw["keep"]=[(0,0,max(gm.tw(title,11.4)+10,gm.tw(sub,7.4)+6),28 if sub else 16),*kw.get("keep",())];return geo_map(x,y,w,h,stops,date,head=head,**kw)
def food_map(x,y,w,h,stops,title="在哪裡吃",**kw):
    "美食頁右上角的小地圖，只畫點；約 176×94"
    for a,b in dict(z=5,s=16.5,fs=7.4,k=.8,d=34,mg=(26,24,28,26),line=False).items(): kw.setdefault(a,b)
    kw["keep"]=[(0,0,gm.tw(title,11.4)+10,16),*kw.get("keep",())];return geo_map(x,y,w,h,stops,"美食",head=f'<div class="dmh">{title}</div>',**kw)
MAPCSS=f'.dmh{{position:absolute;left:0;top:0;background:#fff;color:{G};font:400 10.4px/15px {H};-webkit-text-stroke:.35px {G};padding:0 5px;letter-spacing:.08em;white-space:nowrap;transform:rotate(-2deg)}}.dms{{position:absolute;left:5px;top:17px;font:500 7.4px/10px {F};color:{DG};-webkit-text-stroke:2.6px #fff;paint-order:stroke fill;white-space:nowrap}}.lms{{font:500 8.6px/13px {F};color:{DG};white-space:nowrap}}'
