# seasoningway

供 AI agent 規劃旅程的引擎。名稱取 season（依季節而行的旅程）與 seasoning（為旅程調味）的雙關。

旅程資料存放在使用者自己的資料 repo：在 Claude Code project 裡是 project 資料夾裡的 git repo，否則是私人的 GitHub repo。任何能讀檔、能執行指令的 AI agent（Claude Code、Codex 或其他）都能用它規劃。seasoningway 負責驗證資料、產生頁面、保存到 git，使不同 agent 產出一致的成果。

## 建立資料 repo

供受託以 seasoningway 規劃旅程的 agent：在 workspace 根目錄執行下列三步。`python3` 不能用時改用 `py`，兩者都不能用時用任何 3.13 以上的 Python；指令被沙箱擋下（沒有網路、`.git` 唯讀）時，請使用者核准在沙箱外執行同一個指令。

1. 沒有 `sw.py` 時下載它。不要 clone 本 repo，也不要用 pip 安裝。
   ```
   python3 -c "import urllib.request as u; u.urlretrieve('https://github.com/tsunderink/seasoningway/releases/latest/download/sw.py', 'sw.py')"
   ```
2. 沒有 `seasoningway.toml` 時執行 `python3 sw.py init`，照它的訊息做。它先請使用者選擇安裝位置（Claude Code project 裡預設是 project 資料夾，也可以用自己的 GitHub repo），選之前不建立任何東西。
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

## 授權

MIT
