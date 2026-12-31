"""美食頁：六格，每格一道菜。內容全部來自 booklet/dishes.json，重新輸出時內容不變。"""
from parts import *
DISHES={d["id"]:d for d in json.loads((BOOK/"dishes.json").read_text(encoding="utf-8"))} if (BOOK/"dishes.json").is_file() else {}
def rule(x,y,w): return f'<svg style="{st(x,y,None,None,4)}" width="{w}" height="6"><path d="M3 3H{w-3}" stroke="{DG}" stroke-width="1"/><circle cx="3" cy="3" r="2.3" fill="{DG}"/><circle cx="{w-3}" cy="3" r="2.3" fill="{DG}"/></svg>'
def star(x,y,s):
    "類別徽章，兩個字"
    p=" ".join(f"{20+(20 if k%2 else 17.4)*math.cos(k*math.pi/16):.1f},{20+(20 if k%2 else 17.4)*math.sin(k*math.pi/16):.1f}" for k in range(32))
    return f'<svg style="{st(x,y,None,None,8)}" width="40" height="40"><polygon points="{p}" fill="{CO["star"]}" stroke="{DG}" stroke-width=".8"/><text x="20" y="23.4" text-anchor="middle" style="font:900 10.4px Chiron Hei HK" fill="{DG}">{s}</text></svg>'
def dish(x,y,k):
    """一格 299×264：左邊主照片、菜名標籤、推薦吃法；右邊店名、介紹、用餐建議、資訊、第三張照片。"""
    d=DISHES[k];ph3=d["photos"];sh=lambda q:dict(fx=q.get("focus",[.5,.5])[0],fy=q.get("focus",[.5,.5])[1],zoom=q.get("zoom",1))
    m,o,r=ph3["main"],ph3["detail"],ph3["extra"];tw=len(d["tag"])*12.6+30
    h=rule(x,y,299)+star(x-14,y+8,d["type"])+tag(x+20,y+12,tw,21,d["tag"],OR,DG,-3,7,"ot")+ph(m["file"],x,y+24,155,170,z=3,**sh(m))
    h+=tx(x+163,y+16,137.6,(f'<p class="k">{pz(d["kicker"])}</p>' if d.get("kicker") else "")+nm(d["name"])+P(d["about"])+TP(*d["tips"])+(MP(d["stop"]) if d.get("stop") else "")+I(*d["info"]))
    h+=div(x+4,y+184,76,None,9,"＼ 推薦吃法 ／","mh")+div(x,y+194,84,77,6,f'<b>{d["order"]["name"]}</b>{pz(d["order"]["how"])}',"mn")
    h+=ph(o["file"],x+87,y+188,71,54,z=5,cls="e",**sh(o))+cap(x+87,y+247,73,AR+o["caption"],6)
    return h+ph(r["file"],x+163,y+178,136,66,z=4,**sh(r))+cap(x+163,y+247,137.6,AR+r["caption"],5)
GRID=[(54,116),(373,116),(54,398),(373,398),(54,680),(373,680)]  # 六格的位置，照行程先後放
FOODCSS=f'''.ot span{{font:900 11.2px/21px {F};color:#fff;letter-spacing:.12em}}.k{{font:500 8.6px/12.5px {F}}}
.mh{{font:900 8.6px/15px {F};color:{DG};text-align:center;white-space:nowrap;background:{PAPER};border-radius:6px}}.mn{{background:{TIP};border-radius:4px;padding:12px 6px 3px 7px;font:500 8.6px/11.8px {F}}}.mn b{{color:{CO["order"]};font-weight:900;display:block;line-height:12.5px}}
.gt{{display:flex;align-items:center;white-space:nowrap}}.gt b{{font:700 48px/58px {F};color:{OR};letter-spacing:.06em}}.gt em{{font:400 82px/84px {H};font-style:normal;color:#fff;margin:-6px 8px 0 7px;transform:rotate(-5deg) skewX(-8deg);-webkit-text-stroke:7px {OR};paint-order:stroke fill;letter-spacing:-.02em}}'''
def food_title(x,y,a,b,c): return f'<div class="gt" style="{st(x,y,None,None,5)}"><b>{a}</b><em>{jit(b,4,.03,.03,seed=3)}</em><b>{c}</b></div>'

def food_page(inner):
    "美食頁的底：很淡的水彩，上面一張有花邊的紙。字都放在紙上"
    return f'<img src="{uri(ART_DIR/"page.jpg",1480,84)}" style="{st(0,0,740,1000,0)}"><svg style="{st(26,24,None,None,1)}" width="672" height="944"><path d="M0 14{"q14 -22 28 0"*24}V944H0Z" fill="{PAPER}"/></svg><div style="{st(254,-76,196,196,2)}border-radius:50%;background:{CO["moon"]}"></div>'+inner
