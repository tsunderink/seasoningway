# 旅行手冊

把一趟旅程排成像旅遊情報誌的手冊 PDF，沒有網路也能看。頁面由 agent 逐頁排；引擎提供元件、字級、地圖、印製和檢查。分頁、文案、版面的規則是 agent 的做法，只寫在 `guide booklet`（`guides/booklet.md`、`booklet-kit.md`）。

## 指令

`booklet <旅程> [--copy-to <資料夾>]`：驗證（同 `check`）→ 執行 `kit/build.py` 印成 PDF → 執行版面檢查。結果整個換掉 `out/<旅程>/booklet/`，中途失敗時保留上一份。

| 產物 | 用途 |
|---|---|
| `<旅程>-booklet.pdf`、`<旅程>-booklet-phone.pdf` | 兩頁一張、一頁一張，交給使用者 |
| `page.html`、`sheet-*.png`、`checks.txt` | 給檢查程式、給 agent 看、完整的檢查結果 |

- `render` 整個換掉 `out/<旅程>/`，手冊會一起消失，因此不會留下和紀錄不一致的舊手冊。
- `--copy-to` 只複製 PDF，供只能附上特定資料夾檔案的對話使用；資料 repo 內拒絕。
- 需要連網：Google Fonts，以及第一次安裝套件（`build.PYTHON`）。
- Chromium 依序找：環境變數 `SEASONINGWAY_BROWSER`、`PATH`、`build.BROWSER_PATHS`（Chrome、Edge 都可以）。找不到就停下。
- 檢查用 Node 和 Playwright；沒有時手冊照樣產生，並提醒少了檢查。檢查程式本身失敗時指令失敗，不當成沒有問題。

## 來源

都在 `trips/<旅程>/booklet/`：`theme.json`、`dishes.json`、`credits.json`、`ornaments.py`、`pages/p*.py`、`photos/`。格式見 `guide booklet`。

- 頁面是 Python 檔，指令會執行它們；資料 repo 是使用者自己的私人 repo。這些檔不是紀錄，沒有 schema：`build.check_source` 只檢查缺檔、缺欄位和最外層的型別。
- `checks.script_warnings` 不要求 `booklet/` 裡的程式列在 README。
- 手冊不發布，`booklet/` 不列入發布紀錄的雜湊（`published.publish_hashes`）。

## `kit/`

在另一個行程執行：頁面檔以 `from parts import *` 取用元件，元件載入時就讀這趟的主題，一個行程只做一份手冊。

| 檔案 | 內容 |
|---|---|
| `build.py` | 收集頁面、印 PDF、列出地圖相碰、假名、要核對的車程、留空 |
| `parts.py`、`food.py` | 文字、照片、標題、標籤；美食頁 |
| `maps.py`、`pins.py`、`geomap.py`、`detail.py`、`icons.py` | Q 版地圖：繪製、小圖和站名的位置、投影與推開、從 `cache/base` 取地形、圖示 |
| `seasons.py`、`watercolor.py`、`theme_winter.py` | 四季的顏色、水彩筆觸、冬天的裝飾 |
| `fonts.py` | 只含用到的字的字型 |
| `gaps.py` | 找大片留空 |
| `check.js`、`edge.js`、`lines.js` | 字疊字、被蓋住、對比；跨過邊的字；斷行 |
| `example.py` | 示範頁，測試實際產生它 |

- **留空**：看印出來的圖，不看 HTML，所以照片、水彩、花紋都算有東西；地圖的框和照片出處那一頁不看。門檻在 `gaps.py`。
- **`col`**：固定高度的一欄，照片吃掉剩下的高度，欄底一定對齊；放不下時 `check.js` 列為必修。
- 手感（白紙、淡色水彩、元件形狀）、字級、地圖的規則由使用者看過樣張確認；要改先給使用者看。

## PDF 的限制

- 以 4 倍大小排版再縮回來：直接用原尺寸，瀏覽器會把行高捨入成整數，行距忽大忽小。CSS 漸層縮放後會壞掉，壓暗直接做進照片。
- 照片轉成 JPEG 內嵌：Chromium 把 JPEG 原樣放進 PDF，WebP 會展開成很大的無損圖。
- 字型用不帶瀏覽器名稱的請求取得固定粗細的 TrueType；可變字型會變成 Type 3，檔案大好幾倍。繁中字型沒有的日文漢字與諺文用日文、韓文字型。
