# 規劃旅程

## 初始化

1. 還沒安裝時執行 `python3 sw.py init`，照它印出的安裝步驟做；安裝完成前不問下面的問題、不開始規劃。
2. 問使用者預算基準幣別，依 `seasoningway.toml` 的註解設定。`git.mode` 已設好的（project 資料夾、`init --repo` 建的）不要改；還沒設定的才問使用者要用哪種 Git 保存方式。同行者用角色代稱。
3. 問查簽證所需的國籍與護照種類、出發城市、常用機場、看得懂的語言，記進 `profile/preferences.md` 並附日期。
4. 執行 `python3 sw.py save`。

## 開新旅程

- 沒有大概月份的點子記在 `wishlist.md`。使用者說了目的地、大概月份和人數就執行 `python3 sw.py new YYYY-MM-英文地名 --title 中文標題 --travelers 人數`，並從 wishlist 移除。使用者請你代選目的地或月份時，還沒有旅程 README 可寫，提議在對話裡說或記進 `wishlist.md` 並標明是助理的提議；使用者同意後才執行 `new`。
- 日期變動：用 `git mv` 改資料夾名稱，再 `python3 sw.py render`。
- 進度寫在旅程 README 開頭的 `status`：構想 → 規劃中 → 已訂妥 → 旅行中 → 已結束。
- 地圖頁（含「我的行程」分頁）是給使用者看的行程頁，行程草案定了就做。照 [地圖規格](https://github.com/tsunderink/seasoningway/blob/main/docs/tripmap.md)：先寫 `map/config.json`（不開車的旅程不寫 `drive`，頁面才不顯示開車時數），地點用 `scout` 蒐集，有了地點再用 `fetch <旅程> basemap` 畫初版底圖（哪個地區都能畫，範圍與縮放由引擎算，缺的工具自動安裝；一兩分鐘），`render` 後先發布，讓使用者看到；再在背景執行 `fetch <旅程> basemap --detail` 補景點附近的街道，完成後重新 `render`、發布同一個 artifact（指令印出的預估時間先告訴使用者；印出還沒畫完時再執行一次接著畫）。不手寫 `basemap` 的縮放。被擋的網域照指令的訊息請使用者一次開放。畫不了（例如沒有 Node.js 或網路）時 `render` 照樣產生沒有底圖的地圖頁，交出時告訴使用者這頁沒有底圖和原因；還綁著日本或自駕的地方見 [地圖待辦](https://github.com/tsunderink/seasoningway/blob/main/docs/roadmap.md)。

## 規劃步驟

每一步的結果寫進旅程 README 的「已決定」「待決定」「下一步」或 `research/`。

1. 讀 `profile/`，先問「還沒問的偏好」裡和這趟有關的（同行者、節奏、住宿、預算風格、每天交通上限），答案記進 `profile/preferences.md`。
2. 定硬條件：日期、航班、人數、預算（README 開頭的 `budget_target`）、必去項目、每天移動上限、住宿條件。另外查：
   - 入境規定（簽證、停留天數、入境手續）：寫進 `research/`。`check` 在出發前 60 天還沒有這份筆記、出發前 14 天內還沒重查時會提醒。
   - 當地行事曆：假日、大型考試等會訂滿旅館的日子。

   出發地、目的地、日期、人數、預算只用使用者說過的，缺了就問，不要自己假設。使用者請你代為決定時，把提議寫進旅程 README「待決定」並標明是助理的提議；使用者同意後才寫進 `budget_target`、`itinerary.json`。
3. 找候選景點，附來源和查詢日期。來源要涵蓋三種觀點：外國旅客、當地口碑、美食評分（日本用 japan-guide、じゃらん、食べログ）。季節營業和路況另外查。候選多的時候執行 `python3 sw.py guide scout` 並分區蒐集。
4. 依旅行月份給每個點 1–5 級推薦度，每一級的意思固定，並寫理由。推薦度和整年口碑分開寫清楚。
5. 先問使用者要自己排行程（有地圖頁的話可以在地圖頁排），還是助理先排草案。
6. 排好後助理檢查：
   - 每天的移動時數、入住時間、公休、排隊名店的開門時間。
   - 住宿條件，例如溫泉旅館排平日，避開週五、週六晚。
   - 自駕日的喝酒安排。
   - 要調整的天先試算替代方案，再寫進 `itinerary.json`（一天一項）。
7. `python3 sw.py budget <旅程代號>` 算預算；要預訂的寫進 `bookings.json`，附建議預訂時間和連結。
8. 用 `python3 sw.py render` 產生預覽，改完執行 `python3 sw.py save`。`seasoningway.toml` 的 `publish.target` 是 `"artifact"` 時發布私人 artifact，照[地圖規格的「發布」](https://github.com/tsunderink/seasoningway/blob/main/docs/tripmap.md#發布)：發布工具讀不到資料 repo 時，首次和每次更新都用 `render <旅程> --copy-to <工作資料夾>` 另存一份，從那份發布。發布資料夾裡的全部檔案，不只 `index.html`：圖磚和照片是另外的檔（`.seasoningway-copy` 是複製標記，不發布）；完成後執行 `python3 sw.py published` 記錄版本。`"none"` 時不發布，告知使用者頁面在 `out/<旅程>/map/`。

完成條件：硬條件都在「已決定」，沒定的都在「待決定」，每個要訂的項目都在 `bookings.json`。
