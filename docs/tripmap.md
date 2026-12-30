# 地圖頁

將一趟旅程的地點產生為互動地圖頁（單一 `index.html`，發布成私人 artifact），含「我的行程」「景點清單」「住宿清單」三個分頁。使用者在頁面上排行程、加星號，資料存在 artifact 資料庫與瀏覽器。

限制：開車時數只算自駕，不開車的旅程在 `map/config.json` 不寫 `drive`，地圖頁就不顯示開車時數，`fetch drive`、`fetch roads` 也不跑；還沒畫底圖的旅程，地圖頁沒有底圖（[tripmap-ui.md](tripmap-ui.md) 的「底圖」）。完整清單見 [roadmap.md](roadmap.md)。介面行為見 [tripmap-ui.md](tripmap-ui.md)（修改 `tripmap/template.html` 前必讀）。

## 一趟旅程的檔案

路徑相對於 `trips/<旅程>/`。保存規則見 [design.md](design.md#4-產物與快取)。

| 檔案 | 內容 | 來源 |
|---|---|---|
| `places/<id>.json` | 地點，一筆一檔（[place.schema.json](../src/seasoningway/schemas/place.schema.json)） | 規劃助理（內容可來自 `spot-scout` 的回報） |
| `map/config.json` | 頁面設定：標題、類別、評分網站、季節推薦度、開車參數、底圖範圍（[map.schema.json](../src/seasoningway/schemas/map.schema.json)）。有此檔的旅程才產生地圖 | 手寫 |
| `README.md` 開頭的 `start`、`end` | 頁面的日期 | 手寫 |
| `itinerary.json` | 每天的 `places`、`stay_place` 作為初始行程 | 手寫 |
| `bookings.json` | 已訂且 `place` 指向地點的項目，顯示在那張卡片的「你的預訂」；待訂、看需要的項目，以及快到免費取消期限的已訂項目，列在頁首「下一個要做的事」；沒有這個檔就都不顯示 | 手寫 |
| `map/regions.json` | 一級行政區界（GeoJSON），`properties` 須有 `zh`（名稱）、`focus`（是否重點地區）；拉遠時在圖磚上畫界線與名稱；有此檔時底圖只取界線範圍內的地名。可省略 | 自行政區界開放資料轉換，出處寫進設定的 `basemap.credits` |
| `map/photos.json`、`map/photos/` | 照片與授權資訊（選用），`photos.json` 的鍵是地點 id；照片用 `photos` 縮成 WebP | 手動 |
| `map/README.md` | 這趟旅程的地圖說明：artifact 連結、照片進度、底圖已知限制 | 手寫 |
| `cache/base/` | 底圖：`data.bin` 所有圖磚接成的一個檔、`tiles.json` 範圍與索引、`places.json` 地名、`preview.webp` 預覽圖。沒有則地圖頁不畫底圖 | `fetch basemap` |
| `cache/roads.txt`、`cache/roads.json` | 開車路網與每個地點接上的路口（選用；沒有則全用直線估算） | `fetch roads` |
| `cache/place_ids.json` | Google 地圖的 Place ID（選用）；只存 ID，不存 Google 的名稱、座標 | `fetch place-ids` |
| `cache/drive.txt` | 逐日開車試算 | `fetch drive` |
| `published.json` | 上次發布的 artifact slug、版本，以及來源與快取的雜湊 | `published` |
| `out/<旅程>/map/`（資料 repo 根目錄下） | 地圖頁 `index.html`，連同圖磚與照片 | `render` |

## 指令

| 指令 | 輸入與結果 |
|---|---|
| `python3 sw.py render <旅程>` | 驗證後產生 `out/<旅程>/map/`。地圖頁只由此產生，不手寫 HTML |
| `python3 sw.py fetch <旅程> drive` | 以 OSRM 試算逐日開車，寫入 `cache/drive.txt`；改讀使用者在地圖頁排的行程見[「讀取使用者在頁面上的資料」](#讀取使用者在頁面上的資料) |
| `python3 sw.py fetch <旅程> roads --pbf <檔案>` | 以已擷取旅程範圍的 OSM PBF 建路網。須另外安裝 `osmium` |
| `python3 sw.py fetch <旅程> basemap` | 準備向量底圖，哪個地區都能做，約半分鐘。範圍、地名語言見 map schema 的 `basemap`，鐵路與建置日期的選項見 `--help`；用 `--rail` 時出處寫進 `basemap.credits`。Protomaps 每日建置只保留最近幾天，預設用最近的一個。抓的圖磚分四組：外圍（頁面 z4–7）、細緻（到 z12，最多 400 塊，超過就降低最大縮放）、景點附近 1.5 公里（到 z15，連同其他三組和鐵路整個檔最多 16 MB，超過時從最大縮放往下減）、山影（z5–9）。整個檔（四組圖磚加鐵路）超過 25 MB（轉成 base64 會超過發布工具一個檔 32 MiB 的上限）時擋下，不寫出檔案（多半是手寫的縮放或範圍太大）。圖磚只留頁面畫得到的圖層與屬性；鐵路簡化後另存一份 GeoJSON。另外畫一張模糊預覽圖，內嵌在頁面裡 |
| `python3 sw.py photos <旅程>` | 把 `photos.json` 列的照片縮成 720 px 寬的 WebP（品質 30，使用者看過對比圖後選定），改寫 `photos.json` 的檔名；已是夠小的 WebP 就不動。原本 900 px 的 JPEG 每張約 120 KB，縮後約 35 KB。缺 Pillow 時自動安裝。`render` 對還沒縮的照片提醒 |
| `python3 sw.py fetch <旅程> place-ids --ids <ID …>` | 查指定地點的 Place ID；只查排進行程的點（demo key 額度有限）；一次最多 50 個，超過就一個都不查。每查到一個就存進快取，中途出錯時錯誤訊息列出還沒查的點（連同原本的 `--accept`），接著只查那些。其他選取方式與接受較遠候選的參數見 `python3 sw.py fetch <旅程> place-ids --help`。金鑰取自環境變數 `GOOG_MAPS_DEMO_KEY`，未設定時由環境的網路密鑰補上。查完重新 `render` 並發布 |

底圖工具的需求：網路。開始前一次檢查 `build.protomaps.com`、`s3.amazonaws.com`（山影的高程）連不連得到，被擋的一次列出（雲端環境要使用者加進網路允許清單）。缺的 Python 套件 `pmtiles shapely mapbox-vector-tile requests pillow numpy` 由 `fetch basemap` 自動裝進執行引擎的環境；下載的原始圖磚快取在工作目錄（`--work`，預設見 `--help`）。不需要 Node 或瀏覽器。細節見 [basemap_tiles.py](../src/seasoningway/tripmap/basemap_tiles.py)。

`render` 對還沒畫底圖的地圖頁印出提醒，並列出發布時要上傳的檔數：地圖頁是 `index.html` 加 `base/data.txt`（底圖，`data.bin` 轉成 base64，發布工具只收文字檔）、照片，只傳 `index.html` 就沒有底圖。底圖是舊的圖片格式的地圖頁也印提醒，要重新 `fetch basemap`。

測試：[tests/test_tripmap.py](../tests/test_tripmap.py) 以虛構資料 render。瀏覽器測試（`tripmap/test_page.js`）需要 Node 的 Playwright 與 maplibre-gl 5.24.0，在桌面與手機尺寸操作三個分頁、展開一張地點卡片，檢查 JS 錯誤、按鈕按得到的範圍、重疊的點挪開後的位置與最大縮放等，項目見 `test_page.js` 各段開頭的註解；缺少時略過，CI 設 `SEASONINGWAY_BROWSER_TEST=require` 使其必跑。

## 發布

發布工具只讀得到對話的工作資料夾（例如 Claude Code 的主要工作目錄），資料 repo 的 clone（如 `~/seasoningway-data/`）不一定在裡面。這時用 `python3 sw.py render <旅程> --copy-to <工作資料夾>`，從 `<工作資料夾>/<旅程>-map/` 發布（`.seasoningway-copy` 是複製標記，不發布）；不要把頁面複製進 project 資料夾（所有對話共用，只放 `data.git` 與 `sw.py`）。

1. 首次：發布 `out/<旅程>/map/`（或 `--copy-to` 的那份）裡的全部檔案（`index.html`、`base/data.txt` 與照片），再執行 `python3 sw.py published <旅程> <版本號> --slug <slug>`。
2. 更新：`check` 指出變動的來源與快取。重新 `render`（首次用 `--copy-to` 的，這次也用，否則發布的是舊的那份）並發布，移除已從產物刪除的檔案，再執行 `python3 sw.py published <旅程> <新版本號>`。

artifact 的一個版本最多 512 個檔，頁面、照片、底圖合計須在此限內，因此所有圖磚接成一個檔，頁面用 HTTP Range 只讀需要的那段（base64 每 3 個位元組對到 4 個字元，所以每段從 3 的倍數開始）；主機不支援 Range 時下載整個檔一次。

## 讀取使用者在頁面上的資料

以 db_get 讀 artifact 資料庫；使用者也可直接貼上「複製星號清單」或「複製行程文字」的內容。瀏覽器另存一份（localStorage `<storage_prefix>-stars`、`<storage_prefix>-plan`）。

- `plan/stars`：`ids` 是加星號的地點 id，`updated` 是更新時間。
- `plan/itinerary`：`days` 以日期為鍵；每天的 `ids` 是依序排列的地點 id，`stay` 是住宿 id。
- 將 `plan/itinerary` 存成檔案後執行 `fetch <旅程> drive --plan <JSON>`，得到逐天的開車里程、時數、高速里程與預計抵達住處的時間。三種情況標 ⚠️：超過每日開車上限、晚於設定的 `arrive_by` 抵達、遇到公休日。

## 路況

設定的 `drive.road_info` 讓地圖頁顯示封路：頁首的「路況」卡片與地圖上的紅線。artifact 連不到外部網站，因此資料由規劃助理查公告後以 db_write 寫進資料庫的 `live/roads`，開著的頁面隨即更新，不需重新發布。介面見 [tripmap-ui.md](tripmap-ui.md#頁首卡片)。

`live/roads` 每次整份覆寫（`set`）：

| 欄位 | 內容 |
|---|---|
| `checked` | 查詢時間，ISO 8601 含時區。只在真的查過時才更新；查不到的來源寫進 `note` |
| `note` | 選填，一句話，例如哪個來源這次讀不到 |
| `items` | 封路與管制，沒有就寫空陣列 |

`items` 每筆：

| 欄位 | 內容 |
|---|---|
| `road`、`section` | 路名、區間。漏寫 `road` 時頁面列成「路名不明」 |
| `state` | `closed` 封閉（實線）、`restricted` 管制或可能封閉（虛線） |
| `express` | 高速公路寫 `true`：只沿高速公路畫；其他只沿一般道路畫 |
| `points` | 依序的 `[緯度, 經度]`，至少兩端；中間有好幾條路可走時加中途點。取封閉起訖點的實際座標：高速公路離路 1 公里內、一般道路 300 公尺內才接得上；頁面沿最短的路連起來、兩端切在最近的位置，一般道路只考慮和最近的路相差 60 公尺內的。接不上、或繞得比直線遠很多（1.5 倍加 1 公里）的那段畫直線，所以彎多的山路、60 公尺內另有平行的路或彎道另一側時要加中途點；線的兩端在路口附近是約略位置：封閉起訖點離路口很近時，可能停在路口少畫一段，或沿路口另一條路多畫到座標旁邊。座標離路愈遠差得愈多，可達幾百公尺，路在這裡急彎折回時更長。所以座標要取在封閉的路上，路口附近再加中途點。中途點取在離路口較遠、只有封閉的路經過的位置；端點本身接錯時，中途點修不了。高速公路的座標取在封閉方向的車道上：離對向車道較近、終點外不遠處又有連接道時，線會多畫到對向。確切範圍寫在 `section`。路網不收旅行期間封閉的路（`drive.closed_roads`）。沒寫就只列在卡片 |
| `reason`、`period` | 原因、期間，短句 |
| `days` | 受影響的旅程日期（YYYY-MM-DD） |
| `source` | `{title, url}`，公告的網址，只收 `https` |

只寫事實並用自己的話，附公告連結；不轉貼原文、地圖或圖片（路況網站的條款多半禁止轉載）。

## 改地點

- 一個地點一個檔：`places/<id>.json`。修改後執行 `python3 sw.py check`。
- `id` 與檔名不可變更：使用者的行程、星號、`photos.json`、`place_ids.json` 都以 id 記錄。刪除地點前確認行程與星號未使用它。
- `as_of` 是整筆資料的查詢日期：整筆的來源都重新核對後才更新；只改推薦度這類規劃助理自己的評估時不更新。`visit.as_of` 是停留時間的查詢日期，另外記錄。
- 新增：依 schema 寫新檔，檔名即 `id`。蒐集經過（使用者要求、候選來源、挑選標準、排除項目、未確認事項）寫進旅程的 `research/scouting.md`。
- 新增地點後重跑 `fetch roads`，否則未接上路網的路段以直線估算。只加一兩個點時，可直接在 `cache/roads.json` 的 `snap` 填最近的路口編號；選擇不只接高速、也不是單行道的路口。
- 欄位用法（完整定義在 schema 的 `description`）：
  - `categories`：第一個是主要類別，都須定義在設定的 `categories`。
  - `season.tier`：旅行月份的推薦度 1–5，各級的意義寫在設定的 `season.tiers`。住宿與租車點不填。
  - `facts`：公休的 `label` 以「休息」開頭，星期寫「週二」或原文（例如「火曜定休」「第2・4火曜日」），日期寫 YYYY-MM-DD，`fetch drive` 才比對得到；比對只看值和選項，不看條件（`note`）。
  - `contact`：地址、電話。
  - `website`：地點自己經營的官網；比價、訂房、旅遊情報網站不算。
  - `visit`：預計停留時間，排進行程的點才加。單位是分鐘，含排隊、買票、從停車場步行，不含開車。時間由誰定記在 `by`。
  - `map_query`：地圖 App 的搜尋文字，預設是「原文名稱＋地區」。名稱過長或含兩個地名時自行指定；泛指一類的店、列車等搜不到特定地點的填 `false`，改用座標。
  - `lodging`：住宿，填 `area`（溫泉鄉或城市）。使用者指名才加，規劃助理不代選旅館。訂了哪種房型、哪幾晚不寫在地點檔：寫進 `bookings.json` 那一筆並以 `place` 指向這個地點。
  - `rental`：租車的取車點填 `pickup`，還車點填 `dropoff`。
