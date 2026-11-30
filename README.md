# seasoningway

供 AI agent 規劃旅程的引擎。

## 建立資料 repo

> **實驗分支**：這是 `claude/project-thread-o73tzy` 分支，測試新的安裝卡片流程，不會合併。第 1 步請從本分支下載 `sw.py`（下面的網址），它會從本分支安裝引擎；不要改用正式版的 `sw.py`。下載本分支的安裝包被擋（例如 HTTP 403）時，用 `git clone -b claude/project-thread-o73tzy` 把本分支 clone 到暫存目錄，每個 `sw.py` 指令前加 `SEASONINGWAY_INSTALL=<clone 的路徑>`。

供受託以 seasoningway 規劃旅程的 agent：在 workspace 根目錄執行下列三步。`python3` 不能用時改用 `py`，兩者都不能用時用任何 3.13 以上的 Python；指令被沙箱擋下（沒有網路、`.git` 唯讀）時，請使用者核准在沙箱外執行同一個指令。

1. 沒有 `sw.py` 時下載它。不要 clone 本 repo，也不要用 pip 安裝。在 Claude Code project 裡，下載到暫存目錄執行；安裝完成前不在 project 資料夾（`/mnt/project-files/`）建立任何檔案。
   ```
   python3 -c "import urllib.request as u; u.urlretrieve('https://raw.githubusercontent.com/tsunderink/seasoningway/claude/project-thread-o73tzy/src/seasoningway/templates/adapters/sw.py', 'sw.py')"
   ```
2. 沒有 `seasoningway.toml` 時執行 `python3 sw.py init`，照它的訊息做。它先用選項卡問使用者要不要安裝，再問安裝位置（Claude Code project 裡預設是 project 資料夾，也可以用自己的 GitHub repo），選之前不建立任何東西。
3. 執行 `python3 sw.py status`（在 project 裡建立後改用 `init` 印出的 project 指示），再照資料 repo 根目錄的 `AGENTS.md` 執行。

## 指令

| 指令 | 用途 |
|---|---|
| `python3 sw.py status` | 開場：列出旅程、下一步與待處理的問題 |
| `python3 sw.py render [旅程]` | 驗證資料，再將頁面寫到 `out/` |
| `python3 sw.py save` | 驗證、commit、同步 |
| `python3 sw.py guide <主題>` | 印出規劃流程的說明 |

完整清單見 `python3 sw.py --help`，行為與設計理由見 [docs/design.md](docs/design.md)。

## 開發

規則與文件索引見 [AGENTS.md](AGENTS.md)。
