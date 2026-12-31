
# 元件

一整頁的寫法看元件程式的 `example.py`：一個主角加三個小地方，沒有必修、沒有留空。不要每頁都照抄它的版型。座標都是 740×1000 的頁面 px，`x, y` 是左上角。頁面檔開頭寫：

```python
from parts import *
from maps import *
from food import *          # 美食頁才要
from ornaments import *     # 這趟的裝飾，在 booklet/ornaments.py
def page():
    return (ph("lake",0,0,478,340,z=1)+badge(28,-18,128,2)+ ... + fol(20,4))
```

| 元件 | 用途 |
|---|---|
| `ph(照片,x,y,w,h,fx,fy,zoom,no=編號,cls=)` | 照片；`fx, fy` 是裁切時留住的位置；`cls` 是 `w` 白邊、`c` 圓形、`e` 橢圓；`np` 是編號的角落 |
| `tx(x,y,w, …)` | 文字欄，裡面依序放 `nm` `P` `TP` `MP` `I`；`cls="l"` 給窄欄 |
| `nm(名稱,小字,字級)` | 景點名稱，只寫中文；小字放型號、所在市鎮這類補充，不放原文 |
| `P(文字)`、`TP(建議,…)` | 介紹；建議（小標籤加一段字，多句會接在一起） |
| `MP(編號)`、`ML("A")`、`I((圖示字,內容),…)` | 對總圖的路線編號、對同頁小地圖的字母、資訊列；圖示用一個字，例如 時、費、休、停、訂 |
| `cap(x,y,w,文字)`、`N(1)`、`AR` | 照片說明、圓圈編號、箭頭 |
| `lead(x,y,w,文字)` | 導言 |
| `bub(x,y,w,h,小字,大字)` | 泡泡標題；大字裡 `<b>` 是重點、`<small>` 是其他 |
| `capsule(x,y,w,h,"<b>地名</b>其他字")` | 直排主標；字距算不下會停下來報錯 |
| `badge(x,y,大小,頁碼,icon="M38 58L62 40…",region="湖區")` | 水彩圓章；`region` 是這一頁的地區名，兩個字；icon 是 160×160 座標的 SVG 路徑，放主題的一筆線畫 |
| `strip`、`ulab`、`arc`、`hd` | 手寫標籤：直排、照片上兩行、圓弧、一般 |
| `plab` 和 `div(x,y,w,h,z,"","bx")` | 重點框的雙層標題和外框 |
| `hexa(x,y,"兩字")`、`tick`、`fol(x,頁碼)` | 六角徽章、分隔線、頁尾 |
| `dish(x,y,菜的 id)`、`GRID`、`food_title(x,y,前,大字,後)`、`food_page(內容)` | 美食頁：格子（299×264）、六格位置、大標、淡薄荷色的底 |
| `div(x,y,w,None,3,"<div><b>時期</b>2 月最好</div><div>…</div>","gb")` | 淡底資訊條，兩欄；寬度約 337 |
| `col(x,y,w,h, …)` | 固定高度的一欄：依序放 `text(nm(…),P(…),…)`（窄欄加 `l=True`）、`grow(照片,fx,fy,share=1,no=編號)`、`note(照片說明)`。照片自動吃掉剩下的高度，欄底一定對齊；至少要有一張 `grow`。補滿後照片變得又細又長，就再加字或多放一張 |
| `trip_map`、`day_map`、`food_map` | 整趟總圖、每日小地圖、美食頁地圖，見下面 |
| `art(圖,x,y,w,rot,op,z)` | 水彩圖：`leaf1`–`leaf3`、`wash1`、`wash2`，和這趟自己畫的 |

`dishes.json` 一道菜：

```json
[{"id":"noodle","place":"noodle-shop","date":"2099-01-16","type":"麵食","tag":"燈會拉麵","kicker":"老街口的老店","name":"範例麵店",
  "about":"湯頭用小魚乾熬，味道清爽。","tips":["11:30 開門就到"],"stop":3,"info":[["日","1/16 中午"],["費","¥900"]],
  "order":{"name":"醬油拉麵","how":"先喝一口湯，再加蔥。"},
  "photos":{"main":{"file":"noodle1"},"detail":{"file":"noodle2","caption":"加蛋也香"},"extra":{"file":"street","caption":"店外的老街"}}}]
```

`theme.json`：

```json
{"title":"書名（PDF 的標題）","footer":"頁尾文字","badge":["圓章第一行","第二行"],"map_page":1,"season":"winter",
 "keep":["不拆行的地名","菜名"]}
```

顏色照 `season` 取自 `seasons.py`。要微調時加 `"colors":{"main":"#…"}`，只寫要換的。

`ornaments.py` 開頭寫 `from theme_winter import *`（冬天）或 `from watercolor import *`（自己用 `water()` 畫，存到 `DIR`），頁面裡用 `art("圖名",…)` 放。

地圖：

```python
S=[dict(n=1,name="出發城",note="1/15",icon="car",place="start-city",stay=True),
   dict(n=2,name="範例湖",note="1/15",icon="lake",place="example-lake",at="r"), …]   # at：站名放小圖的 t 上、b 下、l 左、r 右；不寫就自動找
trip_map(2,530,400,468,S,close=True,                    # close：終點到起點畫虛線；頭尾同一站時改用 order 和 dash
  dash=(0,),                                              # 第 0 段搭電車，畫虛線
  regions={"範例縣":(139.9,37.4)},                       # 縣的中間點（經度,緯度）
  tune_secs=60,                                           # 自動找站的位置；印出的 move 貼回來後拿掉這行
  texts=((44,162,11,"日本海"),),                         # x, y, 字級, 文字
  move={2:(-10,4)},                                      # 自動推開還不夠時才用
  order=[0,1,2,1,3])                                     # 去了又回來：同一站只寫一次，順序裡出現兩次；放 None 就斷開，兩站之間不畫線
day_map(48,828,196,146,"2099-01-16",[dict(n=3,name="老街",note="昨晚住這",icon="inn",place="old-town",stay=True), …])
food_map(526,18,176,94,[dict(n=3,name="拉麵",note="1/16",icon="ramen",place="noodle-shop"), …])
```

里程和時間取自 `itinerary.json` 那天的 `travel`，只認得兩種寫法：開車的日子把全天的里程和時間寫在最前面、連在一起（「49 km，約 45 分鐘，渡輪 20 分鐘」，圖上是「開 49 km，約 45 分鐘」）；不開車的日子整句只有一個時間、沒有別的數字（「巴士約 45 分鐘」）。時間寫「N 小時」「N 小時半」「N 小時 N 分」「N 分鐘」或範圍，後面接標點。前面要寫「全天」這類字時，連「開車」一起寫（「全天開車 49 km」）。其他寫法不顯示，指令會提醒；用 `sub` 自己寫。圖示的名稱和畫法在元件程式的 `icons.py`。

需要 Chromium、Chrome 或 Edge，能連 Google Fonts；Python 套件由指令自動安裝。
