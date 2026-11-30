# 路線圖

未排程的候選項目；動工前與使用者確認。完成的項目從本檔刪除，並更新對應的規格文件。

## 地圖頁仍依賴日本資料或自駕的部分

地圖頁的標題、類別、評分網站、季節推薦度、開車參數、底圖範圍已由 `map/config.json` 設定（[tripmap.md](tripmap.md)）。尚未通用化：

| 位置 | 依賴 |
|---|---|
| `basemap_tiles.py` | 鐵路讀國土數值情報 N02、地名取 `name:ja`、排除東京 23 區（日本限定）；範圍須手寫在設定的 `basemap`。其他地區暫用線上圖磚，在 artifact 裡顯示不出來 |
| `map/regions.json` | 每趟自行準備，沒有產生程式（日本的可由 dataofjapan/land 轉換） |
| 開車 | 只算自駕（取還車點之間）；大眾運輸未實作 |
| `roads.py` | 冬季封路月份固定為北半球的 12–3 月（`WINTER`） |
| `plan_drive.py` | 使用 OSRM 公開伺服器；公休只辨識中文「週X」「星期X」「禮拜X」與日文「X曜」（含第幾個、月份範圍與季節），假日順延不判斷 |
| `place_ids.py` | Google Maps demo key 額度有限，只查排進行程的點 |
| `template.html` | 介面文字為繁體中文；類別圖示內建一組，設定的類別沒有對應圖示時畫圓點 |
| 照片 | 搜尋與下載腳本未納入 repo |

## 之後的方向

依第二趟旅程的實際需求決定哪些項目改為可設定，不以單一案例推測。

- 底圖範圍依地點的經緯度自動計算（細緻一層加外圍一層，外圍須涵蓋全程）。OpenStreetMap（Protomaps）全球通用；日本以外只需更換鐵路與行政界的資料，並先確認授權。
- 大眾運輸改用車站距離或步行時間。
- 照片腳本、`regions.json` 的產生程式納入 repo。

## 其他

- `render`、`fetch`、`upgrade` 成功後自動保存：尚未評估；目前由資料 repo 的 `AGENTS.md` 指示每完成一件事執行 `save`。
- 個人資料與願望清單改為 JSON 紀錄（`profile/profile.json`、`wishlist.json`）。
