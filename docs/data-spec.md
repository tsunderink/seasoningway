# 資料規範

資料 repo 內資料的存放、引用、驗證與個資規則。架構見 [design.md](design.md)。

## 1. 原則

資料是文字檔，格式由 schema 定義；寫入後、commit 前、CI 以同一份 schema 驗證；給人看的頁面由資料產生。

JSON Schema 2020-12（Python 的 `jsonschema`）負責型別、必填、列舉、格式、禁止未定義欄位。引擎只實作 schema 無法表達的領域規則：跨欄位與跨檔案的一致性、過期、個資。

## 2. 四類資料

| 類 | 格式 | 修改者 | 驗證 |
|---|---|---|---|
| 設定 | `seasoningway.toml` | 使用者、規劃助理 | [config.schema.json](../src/seasoningway/schemas/config.schema.json) |
| 紀錄 | JSON | 規劃助理、工具 | [schemas/](../src/seasoningway/schemas/) 與領域規則 |
| 筆記 | Markdown；旅程 README 開頭的設定以 `trip.schema.json` 驗證 | 規劃助理 | 引用格式、連結。只放理由、比較、結論；事實放紀錄 |
| 視圖 | 由紀錄產生，寫入 `out/` | `python3 sw.py render` | 先驗證來源再產出 |

repo 以外的狀態：

- API 金鑰存在雲端環境的網路密鑰；使用者在對話中提供的個資只供當下使用。
- artifact 資料庫只存使用者在頁面上的輸入（行程、星號）和頁面的外觀設定，前兩者是工作副本。它是文件型資料庫，沒有型別與外鍵，只能從頁面與 claude.ai 的 Claude 存取。規劃助理讀到新的行程或星號時，同一回合寫進 `itinerary.json`；repo 才是事實來源。
- 頁面以 repo 的資料為準：資料庫中指向不存在 id 的項目直接略過。因此地點的 id 不可變更。

## 3. 紀錄

| 種類 | 位置 | schema | 視圖 |
|---|---|---|---|
| 預算、匯率 | `trips/<旅程>/budget.json`（`items`、`rates`） | `budget` | `budget.md` |
| 預訂 | `trips/<旅程>/bookings.json` | `bookings` | `bookings.md`；已訂且有 `place` 的項目另外顯示在地圖頁那張卡片，待訂、看需要的項目顯示在地圖頁頁首 |
| 行程 | `trips/<旅程>/itinerary.json`，每天一項 | `itinerary` | `itinerary.md` |
| 地點 | `trips/<旅程>/places/<id>.json`，一筆一檔 | `place` | 地圖頁（[tripmap.md](tripmap.md)） |
| 地圖設定 | `trips/<旅程>/map/config.json` | `map` | 地圖頁 |
| 手冊設定 | `trips/<旅程>/booklet/config.json`（選用） | `booklet` | 旅行手冊（[booklet.md](booklet.md)） |
| 發布紀錄 | `trips/<旅程>/published.json` | `published` | — |

- 每筆紀錄最上層有 `$schema`，指向引擎 repo 公開的對應 schema（`records.schema_url`）。
- 物件一律 `additionalProperties: false`，未定義的欄位不能存。填法寫在欄位的 `description`；檔案內不放註解。
- 數量多、個別修改的紀錄一筆一檔（地點），差異與合併以一筆為單位；數量少、整份檢視的放單一檔案（預訂、行程）。
- 寫法：2 格縮排、UTF-8、中文不轉義、結尾換行（`records.dump_json`）。`check` 只驗內容，不驗寫法。
- 領域規則：id、日期、幣別不重複（`records.RECORD_RULES`）；地點的 id 與檔名相同、電話只放 `contact`（`records.place_rules`）；行程依日期排序；手冊設定 `days` 的日期要在行程裡（`records.ref_problems`）；預訂的 `end_date` 不早於 `date`；非基準幣別與 `show_also` 的幣別須有匯率（`budget.compute_budget`）；待訂項目超過 `book_on` 時提醒（`views.booking_warnings`）。
- 視圖的連結由 `check` 檢查，錯誤訊息指向來源的 JSON。
- 卡片文字：地點檔顯示在地圖頁卡片上的欄位，寫法與上限定義在 `guides/card-text.md`（`guide scout`、`recheck`、`rewrite-cards` 都附上它）。`check` 以 ⚠️ 提醒（`checks.card_warnings`），只看還沒結束的旅程，一趟旅程一條規則彙整成一行，排進行程的地點列在前面；上限的數字在 `checks.CARD_PROSE`、`CARD_NOTES`、`CARD_FACT`，測試確認與指引的表一致。固定項目的同義名稱取自 `migration.CORE_SYNONYMS`。這趟訂了什麼不寫進地點檔：寫在 `bookings.json` 並以 `place` 指向地點，卡片文字提到訂好的事而預訂清單沒有已訂且指向它的項目時提醒。

## 4. id 與交叉引用

- 每筆紀錄有固定的 id（小寫英數字，以 `-` 連接；地點另可用 `_`）。改名不改 id；一筆一檔的檔名即 id。
- 紀錄之間以 id 欄位互連：`itinerary.json` 每天的 `places`、`stay_place`、`bookings.json` 各項的 `place` 與地圖設定的 `home` 指向地點；地點的 `categories` 指向地圖設定的類別；來源的 `url` 可為研究筆記的相對路徑。地圖的初始行程取自 `itinerary.json`（[tripmap-ui.md](tripmap-ui.md#我的行程)）。
- schema 以 `x-ref` 註記所指的種類（`records.REF_KINDS`：`place`、`category`、`file`），`check` 確認指得到（`records.ref_problems`）。JSON Schema 本身不檢查資料之間的引用。
- `x-` 開頭的註記由 `records.annotated` 沿 schema 尋找（跟隨 `$ref`、`properties`、`items`、`allOf` 等）；驗證器略過它們。
- 筆記以一般的相對連結指向紀錄，由連結檢查確認存在。

## 5. 來源與過期

- 來源是 `{url, title, as_of, via}`（`common.schema.json` 的 `source`）；`via` 註明只讀到搜尋摘要或二手轉述。查詢日期是該筆的 `as_of`，單獨重查的來源另記在來源的 `as_of`。筆記採資料 repo `AGENTS.md`「研究與引用」的行內寫法，語意相同。
- 每項事實帶自己的來源，不以整筆共用一個日期。
- 過期：查詢日期欄位都引用 `common.schema.json` 的 `as_of`，天數只定義在它的 `x-freshness-days`（30），由 `records.STALE_DAYS` 讀取。提醒的範圍：預算的估價與匯率；行程用到的地點（`places`、`stay_place`，`checks.stale_plan_places`）；「待決定」連到的研究筆記中的引用。未排進行程的地點不提醒，以免雜訊。來源自己的 `as_of`（單獨重查的日期，由 `recheck` 填；升到第 6 版時 `migrate` 也從來源標題的「（查詢於 日期）」搬入）只供顯示與重查參考，不計入過期：過期只看紀錄的 `as_of`（地點另有 `visit.as_of`），重查以整筆為單位。
- 入境規定於出發前 14 天內重查（`checks.ENTRY_RECHECK_DAYS`）。

## 6. 個資

- 白名單：schema 沒有的欄位不能存，因此名字、證件號碼、訂位代號、付款資訊、密碼、住家地址無處可放。
- 同行者只用角色代稱（`seasoningway.toml` 的 `people.roles`）。
- 自由文字欄位仍掃描個資格式（`pii.PII_COMMON`、`pii.PII_REGIONS`；新增國家的格式時加在 `PII_REGIONS` 並補測試）。電話、地址只能放在地點紀錄的 `contact`（公開的店家資料，出自該筆的來源）；地點的其他欄位出現電話格式時 `check` 擋下。
- 確認為誤判並經使用者同意後，在該行加 `pii-ok` 略過。

## 7. 讀寫

- 讀：直接讀檔；跨多筆查詢用 Grep 或 `jq`；給人看的總表是視圖。
- 寫：直接寫 JSON 檔，再執行 `python3 sw.py check`（[品質關卡](design.md#5-品質關卡)）。
- 視圖與快取的位置見 [design.md](design.md#4-產物與快取)，格式升級見 [design.md](design.md#7-版本與升級)。

## 8. 已知弱點

- 刪除：git 歷史永久保留，個資 commit 後刪檔仍在，須改寫歷史並 force push（須使用者同意）。重點在寫入前擋下，不在事後刪除。
- 備份：只有 GitHub 一份；雲端容器用畢即回收。
- 存取控制只有 repo 一層，能讀 repo 即可讀全部；對 GitHub 與讀 repo 的 AI 是明文。敏感資料的原則是不存，而非加密後存。
