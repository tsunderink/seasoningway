# 蒐集景點

1. 和使用者定好地區、挑選標準和排除的類型。要做地圖頁、這趟還沒有地圖設定的話，照[地圖設定 schema](https://raw.githubusercontent.com/tsunderink/seasoningway/main/src/seasoningway/schemas/map.schema.json) 寫 `map/config.json`（類別、評分網站、推薦度分級），有了地點後用 `python3 sw.py fetch <旅程> basemap` 更新 `cache/base/`（要畫行政區界再提供 `map/regions.json`），細節見 [地圖規格](https://github.com/tsunderink/seasoningway/blob/main/docs/tripmap.md)；有了 `config.json` 但缺底圖輸入時 `render` 會提示缺少的資料。不做地圖頁就只寫 `places/`。
2. 按地區蒐集候選點，每區照下方「蒐集一個地區」做，給它那裡列的六項資料。有讀網頁的 subagent 時每區同時派一個（Claude 的 `spot-scout`、Codex 的 `.codex/agents/spot-scout.toml`），沒有就自己逐區照做。工具不能指定角色時（例如 Codex 的 `spawn_agent`），對方看不到這份指引：在訊息裡附上「蒐集一個地區」全文，或請它先執行 `python3 sw.py guide scout` 照那一段做，並寫明不寫檔、成果放在回報裡。
   讀網頁的 subagent 不帶 shell，網頁夾帶的指令就執行不了；它也不寫檔，成果交回主 session 寫入、檢查。用不了這樣的 subagent 時，要讀大量網頁就請使用者交給有的工具（例如 Claude 的 `scout`），自己只讀少數可信的來源。
3. 各區完成後：
   - 把 subagent 回報裡的地點檔照路徑逐一寫入，執行 `python3 sw.py check`，修到沒有問題。
   - 在 `research/scouting.md` 加一段 `## 日期-主題`：寫使用者的要求、候選從哪裡來、挑選標準、新增了哪些 id、排除了什麼和原因。
   - 執行 `python3 sw.py render`。
   - 抽看幾筆新的地點檔，確認名稱、來源、推薦度理由合理，再執行 `python3 sw.py save`。
4. 向使用者整理：推薦度 4–5 的點、排除的原因、未確認的重點，以及查詢時打不開的網站。

完成條件：各區新增的地點都通過驗證，`research/scouting.md` 有這次的紀錄，使用者拿到第 4 步的整理。
