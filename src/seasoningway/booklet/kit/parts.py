"""手冊頁面的元件：文字、照片、標題、標籤。座標都是 740×1000 的頁面 px，字級固定（見 booklet.md「字和行距」）。"""
import base64,html,io,json,math,os,random,re,subprocess
from pathlib import Path
from PIL import Image,ImageEnhance,ImageOps
import fonts

TRIP=Path(os.environ["BOOKLET_TRIP"]);BOOK=TRIP/"booklet";OUT=Path(os.environ["BOOKLET_OUT"]);ART_DIR=OUT/"art"
THEME=json.loads((BOOK/"theme.json").read_text(encoding="utf-8"));
from seasons import SEASONS
if THEME.get("season") not in SEASONS: raise SystemExit("theme.json 要寫 season：winter、spring、summer 或 autumn，照旅程日期選")
CO={**SEASONS[THEME["season"]],**THEME.get("colors",{})}
# main 資訊和連結、deep 描邊、accent 建議和編號、box 重點框、ink 直排標題的字、bubble 泡泡、capsule 直排標題底、tip 推薦吃法底、pale 小標底、paper 紙色
G,DG,OR,PK,BUB,CAPS,TIP,PALE,PAPER=(CO[k] for k in "main deep accent box bubble capsule tip pale paper".split());PL=PK;IN=CO["ink"];BK="#1f1f1f";ROAD=CO["road"]
F='"Chiron Hei HK",sans-serif';T='"Chiron Sung HK"';H='"Huninn"';R=F;S=T
def data_uri(kind,data): return f"data:{kind};base64,{base64.b64encode(data).decode()}"
SEEN={};n_=[0];MAPS=[]  # MAPS：這一頁地圖的框，留空檢查不看地圖裡面
def jit(s,rot=5,dy=.05,k=.05,seed=None):
    "手寫感：每個字略為歪斜、高低和大小不同；標籤和數字串不拆"
    r=random.Random(seed or s);o=""
    for t in re.findall(r"<[^>]+>|[0-9/:]+|.",s):
        if t[0]=="<" or t in " 　，、。": o+=t;continue
        o+=f'<i class="j" style="transform:translateY({r.uniform(-dy,dy):.3f}em) rotate({r.uniform(-rot,rot):.1f}deg) scale({r.uniform(1-k,1+k):.3f})">{t}</i>'
    return o
_J="\u3400-\u9fff\u3040-\u30ff"
def sp(t):
    "中文和英文、數字之間固定一個窄空格；空格在行首行尾會自己消失，左緣才會齊"
    t=re.sub(rf"(?<=[{_J}])(?=[0-9A-Za-z¥])|(?<=[0-9A-Za-z%])(?=[{_J}])"," ",t)
    return re.sub(r"(?<=\d) (?=(km|m|cc)\b)","",t)
KEEP="""以前 以後 以上 早上 上午 中午 下午 傍晚 晚上 白天 清早 早點 這天 這次 平日 週日 最後 中間 附近 旁邊 沿途 路上 裡面 店裡 正面 上空 上山 下山 山頂 山腳 山谷 山路 車站 碼頭
大人 小時 每人 每組 每枚 每小時 現金 只收現金 免費 取消 全套 折扣券 點數券 空位 排隊 錯過 趕不上 來不及 停止受理 最後受理 受理 入場 進場 開門 關門 鎖門 開店 開放 不開 入住 先入住 早餐 晚餐 用餐 一餐 房間 和室 旅館 飯店
溫泉 溫泉街 老街 街道 街上 台階 石階 屋頂 庭園 本堂 纜車 吊椅 雪道 雪地 雪況 積雪 停車場 接駁車 優先班 開車 自駕 繞路 走過去 走過 拍照 手套 外套 防滑鞋 手電筒
海鮮 海鮮丼 壽司 生魚片 味噌湯 豆腐 推薦 排隊 可以 不能 不用 就要 決定 還是 比較 主要 慢慢 很多 必看 先看 先點 一點 每樣 順序 開頭 工作人員 名店 訂單 訂了""".split()+THEME.get("keep",[])  # 不拆行的詞；這趟的地名、菜名寫在 theme.json 的 keep
KRE="|".join(sorted(set(map(re.escape,KEEP)),key=len,reverse=True))
def pz(s):
    "標點擠壓；數字和後面的單位、編號和後面的第一個字、常用詞都不拆行"
    def f(m):
        t=sp(m[0])
        t=re.sub(rf"¥?\d[\d,.:/–-]*(?: ?(?:km|m|年|月|日|晚|點|分鐘|分|級|個|張|人|樓|天|家|席|則|枚|間|小時|道|台|時|元)(?![0-9]))?",lambda q:f"\x01{q[0]}\x02",t)
        t=re.sub(KRE,lambda q:f"\x01{q[0]}\x02",t)
        t=re.sub("(?<=[」』）])[，、。！？；：]",lambda q:f"\x03{q[0]}\x04",t)
        t=re.sub("(?<!\x03)[，、。；：]",lambda q:f'<i class="z">{q[0]}</i>',t)
        t=re.sub("(?<!\x03)[！？]",lambda q:f'<i class="ze">{q[0]}</i>',t)
        t=re.sub("[「『（]",lambda q:f'<i class="zl">{q[0]}</i>',t)
        t=re.sub("[」』）]",lambda q:f'<i class="zr">{q[0]}</i>',t)
        for a,b in(("\x01",'<span class="nb1">'),("\x02","</span>"),("\x03",'<i class="z2">'),("\x04","</i>")): t=t.replace(a,b)
        return t
    o="".join(q if q.startswith("<") else re.sub(r"[\s\S]+",f,q,count=1) for q in re.split(r"(<[^>]+>)",s) if q)
    o=re.sub(r'(<b class="no">)<span class="nb1">([^<]*)</span></b>',r'\1\2</b>',o)
    o=re.sub(r'(<b class="no">[^<]*</b>)(<span class="nb1">)',r'\2\1',o)
    return re.sub(rf'(<b class="no">[^<]*</b>)([{_J}A-Za-z])',r'<span class="nb1">\1\2</span>',o)
def grid(w,fs,base=0):
    "漢字內文字距固定 0；欄寬取字級的整數倍"
    return 0
def uri(p,w=None,q=86):
    im=Image.open(p);o=io.BytesIO()
    if w: im.thumbnail((w,w*3))
    if im.mode=="RGBA": im.save(o,"PNG");return data_uri("image/png",o.getvalue())
    im.save(o,"JPEG",quality=q);return data_uri("image/jpeg",o.getvalue())
ART={}
def art(k,x,y,w,rot=0,op=1,z=0):
    "watercolor.py 產生、放在 ART_DIR 的裝飾圖"
    if k not in ART: ART[k]=uri(ART_DIR/f"{k}.png",520)
    return f'<img src="{ART[k]}" style="{st(x,y,w,None,z)}opacity:{op};transform:rotate({rot}deg)">'
def st(x,y,w=None,h=None,z=None,o=""): return f'left:{x}px;top:{y}px;'+(f'width:{w}px;' if w is not None else "")+(f'height:{h}px;' if h is not None else "")+(f'z-index:{z};' if z is not None else "")+o
def div(x,y,w,h,z,inner,cls="",o=""): return f'<div class="{cls}" style="{st(x,y,w,h,z,o)}">{inner}</div>'
def photo_file(k):
    "k＝booklet/photos/ 裡的檔名，不含副檔名"
    for e in(".jpg",".jpeg",".png",".webp"):
        if (p:=BOOK/"photos"/f"{k}{e}").is_file(): return p
    raise SystemExit(f"找不到照片 booklet/photos/{k}.jpg")
def open_photo(k): return ImageOps.exif_transpose(Image.open(photo_file(k))).convert("RGB")  # 手機直拍的照片靠 EXIF 記方向
def pic(k,w,h,fx=.5,fy=.5,zoom=1,sat=1.1,con=1.04,br=1.03,sc=2.4,gam=1,scrim=None):
    SEEN[k]=1;im=open_photo(k);W,Hh=im.size;q=max(w/W,h/Hh)*zoom;cw,ch=w/q,h/q;l=(W-cw)*fx;t=(Hh-ch)*fy
    im=im.crop((int(l),int(t),int(l+cw),int(t+ch)));s=min(sc,im.width/w);im=im.resize((max(1,round(w*s)),max(1,round(h*s))),3)
    im=ImageEnhance.Brightness(ImageEnhance.Contrast(ImageEnhance.Color(im).enhance(sat)).enhance(con)).enhance(br)
    if gam!=1: im=im.point([round(255*(v/255)**gam) for v in range(256)]*3)
    if scrim:
        # 壓字的地方直接在照片上調暗：scrim=(顏色, [(x 比例, 深淺), …])，每個閱讀軟體看到的都一樣
        col,pts=scrim[:2];m=Image.new("L",(im.width,1))
        for X in range(im.width):
            u=X/im.width;a=pts[0][1]
            for (x0,a0),(x1,a1) in zip(pts,pts[1:]):
                if x0<=u<=x1:t_=(u-x0)/(x1-x0);t_=t_*t_*(3-2*t_);a=a0+(a1-a0)*t_
                elif u>x1:a=a1
            m.putpixel((X,0),round(255*a))
        mk=m.resize(im.size)
        if len(scrim)>2:
            from PIL import ImageChops
            y1,y2=scrim[2];v=Image.new('L',(1,im.height));[v.putpixel((0,Y),round(255*(1 if Y/im.height<y1 else 0 if Y/im.height>y2 else 1-(Y/im.height-y1)/(y2-y1)))) for Y in range(im.height)];mk=ImageChops.multiply(mk,v.resize(im.size))
        im=Image.composite(Image.new("RGB",im.size,col),im,mk)
    o=io.BytesIO();im.save(o,"JPEG",quality=82);return f'<img style="left:0;top:0;width:{w}px;height:{h}px" src="{data_uri("image/jpeg",o.getvalue())}">'
def ph(k,x,y,w,h,fx=.5,fy=.5,zoom=1,no=None,z=2,rot=0,cls="",np="br",**kw):
    s=f'<b class="no {np}">{no}</b>' if no else ""
    return div(x,y,w,h,z,pic(k,w,h,fx,fy,zoom,**kw)+s,"ph "+cls,f"transform:rotate({rot}deg);" if rot else "")
def grow(k,fx=.5,fy=.5,share=1,least=60,no=None,np="br"):
    "放在 col 裡的照片：吃掉那一欄剩下的高度；一欄放兩張時照 share 分"
    return ("grow",k,fx,fy,share,least,no,np)
def text(*b,l=False): return f'<div class="tx{" l" if l else ""}" style="--g:0px">{"".join(b)}</div>'
def note(s): return f'<div class="cp" style="--g:0px">{pz(s)}</div>'
def col(x,y,w,h,*items,gap=8,z=3):
    "固定高度的一欄：文字照原來的高度，剩下的由 grow 的照片補滿，欄底一定對齊。放不下時檢查會列為必修"
    if not any(isinstance(q,tuple) for q in items): raise SystemExit("col 裡至少要有一張 grow 的照片，不然填不滿")
    o=""
    for q in items:
        if not isinstance(q,tuple): o+=q;continue
        _,k,fx,fy,share,least,no,np=q;SEEN[k]=1;im=open_photo(k)
        s=min(1,2.4*max(w/im.width,.6*h/im.height));im=im.resize((max(1,round(im.width*s)),max(1,round(im.height*s))),3)
        im=ImageEnhance.Brightness(ImageEnhance.Contrast(ImageEnhance.Color(im).enhance(1.1)).enhance(1.04)).enhance(1.03);b=io.BytesIO();im.save(b,"JPEG",quality=82)
        o+=f'<div class="ph gw" style="flex:{share} 1 0;min-height:{least}px"><img style="left:0;top:0;width:100%;height:100%;object-fit:cover;object-position:{fx*100:.0f}% {fy*100:.0f}%" src="{data_uri("image/jpeg",b.getvalue())}">'+(f'<b class="no {np}">{no}</b>' if no else "")+"</div>"
    return div(x,y,w,h,z,o,"col",f"gap:{gap}px;")
def N(n): return f'<b class="no">{n}</b>'
AR=N("↑")
def I(*r):
    o=[]
    for a,b in r:
        b=sp(b)
        m=re.match(rf"<[^>]+>[^<]*<[^>]+>|¥?[\d,.:/–-]+|{KRE}|[^，。、 ]{{1,2}}",b)[0];h=b[len(m):]
        o.append(f'<span class="nb1"><b class="ic{" w" if len(a)>1 else ""}">{a}</b>{m}</span>{pz(h)}')
    return '<p class="inf">'+" ".join(o)+'</p>'
def MP(n,p=THEME.get("map_page",1)): return f'<p class="mp"><i>MAP</i>P{p} 路線 '+"–".join(rn(k) for k in str(n).split("–"))+'</p>'
def ML(n): return f'<p class="mp"><i>MAP</i>本頁地圖 {rn(n)}</p>'  # 總圖沒有的點，用同頁小地圖的字母
def nm(a,b="",fs=13.4,br=False,sx=.95): return f'<h3 style="font-size:{fs}px;line-height:{fs*1.24:.1f}px"><span style="transform:scaleX({sx});margin-right:-{(1-sx)*fs*len(re.sub("<.*?>","",a)):.1f}px">{a}</span>'+("" if br or not b else f'<small>{b}</small>')+'</h3>'+(f'<h4>{b}</h4>' if br and b else "")
BF,CF,LF=8.6,8.6,11.2
def tx(x,y,w,*b,z=3,cls="",o=""): g=grid(w,BF);return div(x,y,w,None,z,"".join(b),"tx "+cls,f"--g:{g:.3f}px;"+o)
def P(s): return f'<p class="b">{pz(s)}</p>'
def TP(*b):
    "參訪建議：橘色小標籤加一段字，不加底色和外框；上面空一點，和介紹分開"
    return '<p class="ti"><b>建議</b>'+"".join(pz(q if q[-1] in "。！" else q+"。") for q in b)+'</p>'
TI=TP
def cap(x,y,w,s,z=3,o="",l=False):
    v="vertical" in o;g=.4 if v else 0;return div(x,y,w,None,z,pz(s),"cp v" if v else "cp",f"--g:{g:.3f}px;"+o)
def lead(x,y,w,s,z=3): return div(x,y,w,None,z,pz(s),"ld",f"--g:{grid(w,LF):.3f}px;")
def hd(x,y,s,fs=14,rot=0,c=G,z=8,o=""): return f'<div class="hd" style="{st(x,y,None,None,z)}transform:rotate({rot}deg);font-size:{fs}px;color:{c};{o}">{s}</div>'
def bub(x,y,w,h,a,b,z=6,tail=.42,fs=25,fa=14.5,one=False,ls=.22,pair=True,L=True,Rr=True):
    cx,cy,rx,ry=w/2,h/2,w/2-3,h/2-3;p=[]
    for i in range(90):
        q=i/90*2*math.pi;k=1+.012*math.sin(3*q+1)+.009*math.sin(5*q+.6);c,s=math.cos(q),math.sin(q);e=.80
        p.append((cx+rx*k*math.copysign(abs(c)**e,c),cy+ry*k*math.copysign(abs(s)**e,s)))
    d="M"+"L".join(f"{u:.1f} {v:.1f}" for u,v in p)+"Z";t=w*tail;yb=h-4
    # 泡泡的描線刻意和底色錯開
    ray=lambda X,Y,sg:"".join(f'<path d="M{X+sg*dx} {Y+dy}l{sg*l} {m}"/>' for dx,dy,l,m in((0,0,17,8),(-3,9,17,7),(-6,18,15,6)))
    r=(ray(-7,h*.12,1) if L else "")+(ray(w-7,h*.56,1) if Rr else "")+("" if one or not pair else f'<path d="M{w*.12} {h+12}l10 -9M{w*.12-10} {h+9}l9 -8"/>')
    body=(f'<u style="font-size:{fa}px;letter-spacing:{ls}em;margin-right:-{ls}em">{jit(a)}</u>' if a else "")+f'<em style="font-size:{fs}px">{b}</em>'
    return f'<div style="{st(x,y,w,h,z)}"><svg width="{w}" height="{h}" style="overflow:visible"><path d="{d}" fill="{BUB}"/><path d="M{t} {yb-3}l5 15l14 -14" fill="{BUB}"/><g transform="translate(1.6 1.2)" fill="none" stroke="{DG}" stroke-width=".9"><path d="{d}" stroke-dasharray="{w*1.02:.0f} 9 {w*.4:.0f} 6 2000"/><path d="M{t} {yb-1}l5 14l14 -14" fill="{BUB}"/></g><g stroke="{PK}" stroke-width="1" stroke-linecap="round" fill="none" opacity=".85">{r}</g></svg><div class="bb{" one" if one else ""}">{body}</div></div>'
def capsule(x,y,w,h,s,fs=24,big=46,z=7,m=22):
    "直排標題：上下各留 m，剩下的空間平均分到字距"
    seg=re.findall(r"<b>(.*?)</b>|([^<]+)",s);cs=[(c,big if a else fs) for a,b in seg for c in (a or b)]
    t=sum(k for _,k in cs);g=(h-2*m-t)/max(1,len(cs)-1);yy=m;o=""
    if not -3<g<14: raise SystemExit(f'直排主標「{"".join(c for c,_ in cs)}」的字距算出來是 {g:.0f} px（要在 -3 到 14 之間）：改 h、fs、big 或字數')
    for c,k in cs: o+=f'<b style="top:{yy:.1f}px;font-size:{k}px;line-height:{k}px">{c}</b>';yy+=k+g
    return f'<div class="cap" style="{st(x,y,w,h,z)}border-radius:{w/2}px">{o}</div>'
def badge(x,y,s,n,icon="",z=9,region=None):
    "左上角的水彩圓章：THEME['badge'] 的兩行字、號碼、和主題有關的一筆線畫（icon＝160×160 座標的 SVG 路徑）"
    a,b=THEME["badge"]
    if region: a=region  # 照地區分頁時，第一行換成那一區的名字
    return f'<div style="{st(x,y,s,s,z)}">'+f'<div style="position:absolute;inset:4%;border-radius:50%;background:{BUB}"></div>'+art("badge",0,0,s)+f'<svg width="{s}" height="{s}" viewBox="0 0 160 160" fill="none" stroke="#fff" stroke-opacity=".85" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" style="overflow:visible"><path d="{icon}"/><path d="M26 110C70 106 108 114 144 112C162 110 160 97 152 99C145 102 149 110 154 108"/></svg><div class="bn" style="transform:scale({s/160})"><span>{jit(a,6)}<br>{jit(b,6)}</span><b>{n}</b></div></div>'
def strip(x,y,s,rot=3,fs=16,z=8,bg=True): return f'<div class="strip{"" if bg else " nb"}" style="{st(x,y,None,None,z)}transform:rotate({rot}deg);font-size:{fs}px">{jit(s,4)}</div>'
def tag(x,y,w,h,s,c,line,rot,z,cls,off=3): return f'<div class="tg {cls}" style="{st(x,y,w,h,z)}transform:rotate({rot}deg)"><s style="left:{off}px;top:{off}px;border-color:{line}"></s><u style="background:{c}"></u><span style="line-height:{h}px">{s}</span></div>'
def plab(x,y,a,b="",z=9,rot=-1.5,dx=26,w=120,w2=150,h=26):
    "粉紅雙層標題：外框藏在色塊後面，只在右邊和下面露出，不會切到字"
    o=f'<div style="{st(x,y,None,None,z)}transform:rotate({rot}deg)">';box=lambda X,Y,W:f'<i class="pf" style="left:{X+3.5}px;top:{Y+3.5}px;width:{W}px;height:{h}px"></i><i class="pb" style="left:{X}px;top:{Y}px;width:{W}px;height:{h}px"></i>'
    t=lambda X,Y,W,s:f'<span class="pt" style="left:{X}px;top:{Y}px;width:{W}px;line-height:{h}px">{s}</span>'
    return o+box(0,0,w)+(box(dx,h-1,w2) if b else "")+t(0,0,w,a)+(t(dx,h-1,w2,b) if b else "")+'</div>'
def ulab(x,y,*l,rot=4,z=8,fs=10.5,step=16):
    "照片上斜斜的白底手寫字，下面一條桃紅線"
    return f'<div class="ul" style="{st(x,y,None,None,z)}transform:rotate({rot}deg);font-size:{fs}px">'+"".join(f'<div style="margin-left:{i*step}px"><span>{s}</span></div>' for i,s in enumerate(l))+'</div>'
def vlab(x,y,*l,z=8,fs=10.2,step=12,gap=17): return "".join(f'<div class="vl" style="{st(x+i*gap,y+(len(l)-1-i)*0+[step*k for k in range(len(l))][len(l)-1-i],None,None,z)}font-size:{fs}px"><span>{s}</span></div>' for i,s in enumerate(reversed(l)))
def hexa(x,y,s,z=8,w=38):
    return f'<svg style="{st(x,y,None,None,z)}overflow:visible" width="{w}" height="{w*1.18}" viewBox="0 0 38 45"><path d="M12 8l-3 -5M16 6l-1 -6M20 5V-1M24 6l1 -6M28 8l3 -5" stroke="{DG}" stroke-width="1.6" stroke-linecap="round"/><path d="M19 6L36 15V34L19 43L2 34V15Z" fill="{DG}"/><path d="M19 8.6L33.8 16.3V32.7L19 40.4L4.2 32.7V16.3Z" fill="none" stroke="{PALE}" stroke-width=".6"/>'+"".join(f'<text x="19" y="{28+(i-(len(s.split("/"))-1)/2)*10:.1f}" text-anchor="middle" style="font:900 {8.8 if len(q)<3 else 8.2}px \'Chiron Hei HK\'" fill="{BUB}">{q}</text>' for i,q in enumerate(s.split("/")))+'</svg>'
def arc(cx,cy,r,s,fs=12.5,c=G,a0=195,a1=345,z=7,ls=1):
    n_[0]+=1;k=f"a{n_[0]}";p=lambda a:(r+20+r*math.cos(math.radians(a)),r+20+r*math.sin(math.radians(a)));A,B=p(a0),p(a1)
    return f'<svg style="{st(cx-r-20,cy-r-20,None,None,z)}overflow:visible" width="{2*r+40}" height="{2*r+40}"><path id="{k}" d="M{A[0]:.1f} {A[1]:.1f}A{r} {r} 0 {1 if a1-a0>180 else 0} 1 {B[0]:.1f} {B[1]:.1f}" fill="none"/><text style="font:400 {fs}px Huninn;letter-spacing:{ls}px;stroke:#fff;stroke-width:3px;stroke-linejoin:round;paint-order:stroke" fill="{c}"><textPath href="#{k}" startOffset="50%" text-anchor="middle">{s}</textPath></text></svg>'
def tick(x,y,l,v=False,z=2): return f'<svg style="{st(x,y,None,None,z)}" width="{6 if v else l}" height="{l if v else 6}"><path d="{f"M3 0V{l}" if v else f"M0 3H{l}"}" stroke="#4b5a55" stroke-width="5" stroke-dasharray=".9 2.9"/></svg>'
def oval(x,y,w,h,s,tail="b",z=6,fs=9.6):
    t={"b":f"M{w*.55} {h-3}l3 11l8 -12","l":f"M{w*.3} {h-5}l-1 12l12 -9","r":f"M{w-9} {h*.66}l14 7l-9 -15"}[tail]
    return f'<div style="{st(x,y,w,h,z)}"><svg width="{w}" height="{h}" style="overflow:visible"><g fill="#fff" stroke="{DG}" stroke-width=".8"><ellipse cx="{w/2}" cy="{h/2}" rx="{w/2}" ry="{h/2}"/><path d="{t}"/></g></svg><div class="ov" style="font-size:{fs}px"><div>{jit(s,4)}</div></div></div>'
def card(x,y,w,h,inner,z=4): return div(x,y,w,h,z,inner,"cd")
def ch(s,x=7,y=5,w=None): return f'<div class="ct" style="left:{x}px;top:{y}px;{"width:%dpx;text-align:center;"%w if w else ""}">{s}</div>'
def rn(n): return f'<b class="no r">{n}</b>'
def page(ox,inner,bg=PAPER): return f'<div class="pg" style="left:{ox}px;background:{bg}">{inner}</div>'
def fol(x,n,c=BK): return f'<div class="fo" style="{st(x,966,None,None,9)}color:{c}">{THEME['footer']} P{n}</div>'
CSS=f'''
@page{{size:1480px 1000px;margin:0}}*{{margin:0;padding:0;box-sizing:border-box}}
body{{font:400 8.6px/12.5px {F};color:{BK};-webkit-print-color-adjust:exact;text-autospace:no-autospace;word-spacing:-.07em;text-spacing-trim:space-all}}
section{{position:relative;width:1480px;height:1000px;overflow:hidden;break-after:page}}section:last-child{{break-after:auto}}
.pg{{position:absolute;top:0;width:740px;height:1000px;overflow:hidden}}.pg>*,.pg div>img,.pg div>svg,.bx>*,.cd>*{{position:absolute}}
.col{{display:flex;flex-direction:column}}.col>*{{flex:none}}.gw{{position:relative}}img{{display:block}}.ph{{overflow:hidden}}.ph.w{{outline:3px solid #fff;box-shadow:0 0 0 3.4px #b9bdb9}}.ph.c{{border-radius:50%;border:2px solid {PALE};box-shadow:inset 0 0 0 1.5px #fff}}.ph.e{{border-radius:50%;box-shadow:0 0 0 .8px #c3cbc5}}
.j{{display:inline-block;font-style:normal}}.z,.zl,.zr{{font-style:normal}}.z{{margin-inline:-.12em -.12em}}.z2{{font-style:normal;margin-inline:-.1em -.12em}}.ze{{font-style:normal;margin-inline:-.12em -.1em}}.zl{{margin-inline-start:-.38em}}.zr{{margin-inline-end:-.36em}}.nb1{{white-space:nowrap}}
.tx .b{{text-align:left;line-break:strict;letter-spacing:var(--g);margin-right:calc(-1*var(--g))}}.tx.l .b{{text-align:left}}.tx .b+.b{{margin-top:4px}}
h3{{font:900 13px/16px {F};color:{BK};white-space:nowrap}}h3 span{{display:inline-block;transform-origin:0 50%}}h3 small{{font:400 7.4px/1 {F};letter-spacing:.02em;margin-left:5px;color:#333}}h4{{font:400 7.4px/10px {F};color:#333;margin:1px 0 1.5px;letter-spacing:.03em}}
.mp{{font:700 8.6px/12.5px {F};color:{G};margin:1.5px 0 1px;white-space:nowrap}}.mp i{{font:900 6.4px/8.8px {F};background:{G};color:#fff;border-radius:5px;padding:0 3.6px;margin-right:4px;display:inline-block;letter-spacing:.02em;vertical-align:1.3px}}
.inf{{font:400 7.4px/10.3px {F};color:{G};text-align:left}}.tx .inf,.tx .mp{{text-align:left}}.inf .t,.t{{color:#c8322b;font-weight:700}}
.ic{{display:inline-block;min-width:9.2px;height:9.2px;border-radius:4.6px;background:{G};color:#fff;font:700 6.4px/9.2px {F};text-align:center;margin-right:1.6px;vertical-align:.5px}}.ic.w{{padding:0 3px}}
.no,.ic,.mp i{{flex:none}}.no{{display:inline-block;width:8.4px;height:8.4px;border-radius:50%;background:{G};color:#fff;font:700 6.4px/8.4px {F};text-align:center;margin:0 1.5px 0 0;vertical-align:.7px;letter-spacing:0;text-indent:0}}.no.r{{background:{OR};width:11px;height:11px;font-size:7px;line-height:11px;margin-right:4px}}.mp .no.r{{margin:0 0 0 1px;vertical-align:.4px}}.ph .no{{position:absolute;margin:0;right:4px;bottom:4px;z-index:2}}.ph .no.bl{{right:auto;left:4px}}.ph .no.tr{{bottom:auto;right:5px;top:5px}}.ph .no.tl{{right:auto;bottom:auto;left:4px;top:4px}}
.cp{{z-index:5;font:700 8.6px/11.5px {F};letter-spacing:var(--g);text-align:left}}.sn{{font:900 8.6px/12.5px {F};color:{G};display:block}}.sd{{font:400 7.4px/10.5px {F};display:block;letter-spacing:.02em}}.cp.v .no{{margin:0 0 3px}}
.ti{{font:400 8.6px/12.5px {F};text-align:left;margin-top:2.5px}}.sd .ti{{font-size:7.4px;line-height:10.5px;white-space:nowrap}}.sd .ti b{{margin-right:2.5px;padding:0 2.4px}}.ti b{{display:inline-block;border:.7px solid {OR};color:{OR};background:#fff;font:700 6.4px/7.8px {F};border-radius:5px;padding:0 3.2px;margin-right:3.5px;vertical-align:1px;letter-spacing:.02em}}
.ht{{font:600 10.6px/17.6px {F};color:#fff;letter-spacing:.06em;text-shadow:0 0 2px rgba(0,0,0,.55)}}
.ld{{font:400 11.2px/16px {F};text-align:left;letter-spacing:var(--g)}}
.hd{{font-family:{H};line-height:1.45;white-space:nowrap;-webkit-text-stroke:.35px currentColor;letter-spacing:.14em}}.hd.w{{background:#fff;padding:1px 8px 2px}}
.bb{{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;white-space:nowrap}}.bb.one{{flex-direction:row;gap:5px}}.bb u{{text-decoration:none;font-family:{H};line-height:1.35;-webkit-text-stroke:.55px {BK}}}.bb em{{font-style:normal;font-family:{T};line-height:1.22;color:{G};font-size:20px;font-weight:600;letter-spacing:.03em;-webkit-text-stroke:.3px {G}}}.bb em small{{font-size:.84em}}.bb em b{{font-weight:600;color:{DG};-webkit-text-stroke:.55px {DG}}}.bb em>b{{font-size:1em}}
.cap{{background:{CAPS};border:1.4px solid {IN};box-shadow:inset 0 0 0 1.6px #fff}}.cap b{{position:absolute;left:0;right:0;text-align:center;font-family:{T};font-weight:600;color:{IN};-webkit-text-stroke:.35px {IN};text-shadow:1.7px 1.2px 0 {CO["shadow"]}}}
.bn{{position:absolute;left:0;top:0;width:160px;height:160px;transform-origin:0 0;color:#fff}}.bn span{{position:absolute;left:36px;top:60px;font:400 16.5px/20px {H};-webkit-text-stroke:.25px #fff;white-space:nowrap;letter-spacing:.1em}}.bn i.d{{font-style:normal;display:inline-block;width:17px;line-height:17px;border-radius:50%;background:#fff;color:{G};text-align:center;font-size:11px;letter-spacing:0;margin-right:3px;-webkit-text-stroke:.3px {G}}}.bn b{{position:absolute;left:100px;top:34px;font:700 78px/78px "Oleo Script";}}
.strip{{writing-mode:vertical-rl;background:#fff;font-family:{H};color:{G};-webkit-text-stroke:.5px {G};padding:9px 1px 6px;line-height:1.5;letter-spacing:.16em;white-space:nowrap}}.strip.nb{{background:none}}
.vt{{writing-mode:vertical-rl;font:600 10.6px/17.6px {F};color:#fff;letter-spacing:.08em;text-shadow:0 0 2px rgba(0,0,0,.55)}}.vt.k{{color:{BK};text-shadow:none}}
.pf,.pb,.pt{{position:absolute;white-space:nowrap}}.pf{{border:1.1px solid {PK}}}.pb{{background:{PL}}}.pt{{text-align:center;font:700 12px/26px {R};color:#fff;letter-spacing:.1em}}.pt b{{font:900 17.5px/1 {R};color:#2a0a14;letter-spacing:.05em;margin:0 3.5px;-webkit-text-stroke:2.6px #fff;paint-order:stroke fill;vertical-align:-2px}}
.tg s{{position:absolute;width:100%;height:100%;border:1px solid}}.tg u{{position:absolute;inset:0}}.tg span{{position:absolute;inset:0;text-align:center;white-space:nowrap}}
.ul div,.vl{{white-space:nowrap}}.ul span{{font-family:{T};font-weight:700;background:#fff;border-bottom:1.3px solid {PK};padding:0 3px;line-height:1.5;display:inline-block;letter-spacing:.13em;-webkit-text-stroke:.25px}}.vl{{writing-mode:vertical-rl}}.vl span{{font-family:{T};font-weight:700;background:#fff;border-left:1.3px solid {PK};padding:3px 1.5px 3px 2.5px;line-height:1.3;display:inline-block;letter-spacing:.13em;-webkit-text-stroke:.25px}}
.bx{{border:2.2px solid {PK};background:rgba(255,255,255,.93)}}.cd{{background:#fff;border:1px solid {PALE};box-shadow:0 0 0 2.4px #fff}}.ct{{font:900 11.2px/16px {R};background:{PALE};border-radius:8px;padding:0 9px;white-space:nowrap;letter-spacing:.02em}}
.gb{{background:{PALE};padding:4px 6px 4.5px;font:500 7.4px/10.5px {F};text-align:left}}.gb b{{background:#fff;color:{G};font:700 6.4px/8.4px {F};border-radius:5px;padding:.7px 5px 0;margin-right:3px;display:inline-block;vertical-align:.4px}}
.ov{{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;text-align:center;font-family:{H};line-height:1.42;-webkit-text-stroke:.3px;letter-spacing:.06em}}
.fo{{font:700 10.4px/1 {S};letter-spacing:.02em;white-space:nowrap}}
svg text{{font-family:{F}}}.gb{{display:grid;grid-template-columns:176px 1fr;gap:2px 8px;padding:5px 7px!important}}.gb div{{position:static!important;padding-left:44px;text-indent:-44px}}.gb b{{width:41px;text-align:center;text-indent:0;padding:.7px 0 0!important}}
'''
def tight(b): return re.sub(r">[^<>]+<",lambda m:sp(m[0]),b)
