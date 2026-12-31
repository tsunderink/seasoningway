"""把 booklet/pages/*.py 排成 PDF。由引擎的 booklet 指令執行：build.py <旅程資料夾> --out <資料夾>
產出 <旅程>-booklet.pdf（兩頁一張）和 <旅程>-booklet-phone.pdf（一頁一張）；page.html 給檢查程式用；sheet-*.png 給人看。"""
import argparse,html,json,os,re,shutil,subprocess,sys
from pathlib import Path
a=argparse.ArgumentParser();a.add_argument("trip",type=Path);a.add_argument("--out",type=Path,required=True);A=a.parse_args()
trip,out=A.trip.resolve(),A.out.resolve();out.mkdir(parents=True,exist_ok=True)
os.environ["BOOKLET_TRIP"],os.environ["BOOKLET_OUT"]=str(trip),str(out)
sys.path[:0]=[str(Path(__file__).parent),str(trip/"booklet/pages"),str(trip/"booklet")]
sys.dont_write_bytecode=True
import watercolor;watercolor.draw_all()
import fonts,gaps,parts
from maps import MAPCSS,BAD,DRIVE
from food import FOODCSS
from pypdf import PdfReader,PdfWriter
# 每個檔案定義 page()，回傳 (那一頁的 HTML, 底色或 None)；照檔名排序，第一個在左頁
P=[];M=[]
for f in sorted((trip/"booklet/pages").glob("p*.py")):
    parts.MAPS.clear();r=__import__(f.stem).page();M.append([tuple(map(int,q)) for q in parts.MAPS]);P.append(r if isinstance(r,tuple) else (r,parts.PAPER))
if not P: sys.exit("booklet/pages/ 沒有 p*.py")
cred=trip/"booklet/credits.json";C=json.loads(cred.read_text(encoding="utf-8")) if cred.is_file() else {}
ok=lambda c:isinstance(c,dict) and all(isinstance(c.get(q),str) and c[q].strip() for q in("author","license"))
lost=sorted(k for k in parts.SEEN if not ok(C.get(k)));G={}
for k in sorted(set(parts.SEEN)-set(lost)): G.setdefault(C[k]["license"],set()).add(C[k]["author"])
if G: P.append((f'<div style="{parts.st(60,60,620,None,1)}" class="crd"><h6>照片出處</h6><p>照片做過裁切和調色。依授權條款分列作者。</p>'+"".join(f"<h5>{html.escape(l)}</h5><p>{html.escape('、'.join(sorted(v)))}</p>" for l,v in sorted(G.items()))+"</div>",parts.PAPER))
one=lambda i,x:parts.page(x,P[i][0],P[i][1] or parts.PAPER)
spread="".join("<section>"+one(i,0)+(one(i+1,740) if i+1<len(P) else "")+"</section>" for i in range(0,len(P),2))
phone="".join('<section style="width:740px">'+one(i,0)+"</section>" for i in range(len(P)))
chrome=os.environ["SEASONINGWAY_BROWSER"]
def browse(*args):
    # 以 root 執行，或系統不准一般程式開沙箱時，Chromium 不關沙箱就不啟動；頁面是自己產生的，只在這兩種情況關掉
    off=["--no-sandbox"] if hasattr(os,"geteuid") and os.geteuid()==0 else [];cmd=[chrome,"--headless","--disable-extensions","--no-first-run",f"--user-data-dir={out/'profile'}"]
    r=subprocess.run([*cmd,*off,*args],capture_output=True,text=True,errors="replace")
    return subprocess.run([*cmd,"--no-sandbox",*args],capture_output=True,text=True,errors="replace") if not off and "No usable sandbox" in r.stderr else r
CRD=f'.crd h6{{font:600 26px/36px {parts.T};color:{parts.DG};margin-bottom:10px}}.crd h5{{font:900 11.2px/18px {parts.F};color:{parts.G};margin-top:12px}}.crd p{{font:400 11.2px/18px {parts.F}}}'
def make(body,name,w,pdf):
    body=parts.tight(body);t=html.unescape(re.sub(r"<[^>]+>","",re.sub(r'(src|href)="[^"]+"',"",body)))+"↑"
    css=fonts.font_css("1",fonts.LATIN)+fonts.font_css(t)
    # 以 4 倍大小排版再把 PDF 縮回來：直接用原尺寸，瀏覽器會把行高捨入成整數，行距忽大忽小
    for z in(1,4):
        (out/f"{name}{'' if z==1 else z}.html").write_text("<!DOCTYPE html><html lang=zh-Hant-TW><meta charset=utf-8><title>"+html.escape(parts.THEME["title"])+"</title><style>"+css+parts.CSS.replace("size:1480px 1000px",f"size:{w*z}px {1000*z}px").replace("1480px",f"{w}px")+f"section{{zoom:{z}}}"+MAPCSS+FOODCSS+CRD+getattr(parts,"EXTRA_CSS","")+"</style>"+body,encoding="utf-8")
    raw=out/f"{name}4.pdf";raw.unlink(missing_ok=True)
    r=browse("--virtual-time-budget=15000","--no-pdf-header-footer",f"--print-to-pdf={raw}",(out/f"{name}4.html").as_uri())
    if not raw.is_file(): sys.exit("印不出 PDF："+"\n".join([q for q in r.stderr.splitlines() if "FATAL" in q][:3] or r.stderr.splitlines()[-5:]))
    W=PdfWriter()
    for p in PdfReader(raw).pages: W.add_page(p).scale_by(.25)  # 先加進 writer 再縮：pypdf 7 不准改 reader 的頁面
    W.add_metadata({"/Title":parts.THEME["title"]});W.write(pdf);raw.unlink();(out/f"{name}4.html").unlink()
    print(f"已產生 {pdf.name}：{len(W.pages)} 張，{pdf.stat().st_size/1e6:.1f} MB")
make(spread,"page",1480,out/f"{trip.name}-booklet.pdf");make(phone,"phone",740,out/f"{trip.name}-booklet-phone.pdf")
(out/"phone.html").unlink();shutil.rmtree(out/"profile",ignore_errors=True)
for q in dict.fromkeys(BAD): print("必修 "+q+"。用 at、move、mg 調整，或縮短站名")
# 標籤直接拿掉，不換成空格：手寫字和直排標題每個字各有一層標籤
KN=sorted(set(re.findall(r"[\u3041-\u3096\u30a1-\u30fa\u30fc]+",html.unescape(re.sub(r"<[^>]+>","",re.sub(r'(src|href)="[^"]+"',"","".join(q[0] for q in (P[:-1] if G else P))))))))
if KN: print("必修 頁面上還有日文假名，地名、店名改用中文或英文："+"、".join(KN))
for q in dict.fromkeys(DRIVE): print("核對車程 "+q)
if lost: print("這些照片在 credits.json 缺作者或授權，出處頁沒有列，使用者自己拍的才可以："+"、".join(lost))
import pypdfium2
D=pypdfium2.PdfDocument(out/f"{trip.name}-booklet.pdf");empty=0
for i in range(len(D)):
    im=D[i].render(scale=2.667).to_pil();im.save(out/f"sheet-{i+1}.png");k=im.height/1000
    for j in range(2):
        n=i*2+j
        if n>=len(P)-bool(G): break  # 照片出處那一頁不用填滿
        for x,y,w,h in gaps.rectangles(gaps.blank_cells(im.crop((round(740*j*k),0,round(740*(j+1)*k),im.height)),k,M[n])):
            empty+=1;print(f"留空 第 {n+1} 頁 左 {x}、上 {y}，寬 {w}、高 {h} px")
if empty: print(f"有 {empty} 塊放得下幾行字或一張小照片的留空：照 guide booklet「把版面用滿」補內容")
print(f"檢查用的圖：sheet-1.png 到 sheet-{len(D)}.png")
