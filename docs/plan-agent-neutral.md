# 計劃：資料 repo 不依賴工具專屬功能（2026-11-28 定案）

待辦清單與完成狀態見 [migration.md 第 6 階段](migration.md#第-6-階段不依賴工具專屬功能)。這份檔案寫為什麼這樣做和實作細節。全部完成後，把結論改進 [design.md](design.md) 對應條目，再刪掉這份檔案。

## 1. 目標情境

使用者不碰終端機：在 GitHub 開一個空的私人 repo，用它開雲端 agent session（Claude Code 或 Codex），貼上本 repo 的網址，請 agent「用 seasoningway 規劃旅程」。之後都從同一個 repo 開新 session 接續。使用者不需要手動執行 `pip`、`init`，也不需要設定雲端環境的設定腳本或調整工具的進階開關。

## 2. 現在的問題

| # | 問題 | 依據 |
|---|---|---|
| P1 | agent 拿到網址會先 clone，引擎被放到子目錄，讀到的是引擎 repo 寫給開發者的 `AGENTS.md` | 使用者實際遇到 |
| P2 | 在引擎 clone 裡執行 `init`，錯誤訊息是「AGENTS.md：已有自訂檔案，請先備份…」，可能誘導 agent 蓋掉引擎的 `AGENTS.md` | 實測 |
| P3 | 資料 repo 裡沒有引擎（design.md 第 8 節）。雲端每個 session 都是新容器，hooks 和 git hooks 呼叫的 `seasoningway` 不在 `PATH` 上 | 實測：git pre-commit 因找不到指令而失敗 |
| P4 | 資料 repo 的 `AGENTS.md` 寫「開場 hook 未執行時…」「收尾 hook 未執行時…」，agent 無法判斷這兩個條件 | 讀模板 |
| P5 | Codex 的 hooks 是進階開關，hooks 內容一改就被悄悄關掉 | 使用者回報 |
| P6 | agent 改 `AGENTS.md`（保留產生標記），`save` 照常保存、`check` 也通過，改過的規則會留到下次 `upgrade` | 實測 |
| P7 | 讀網頁的 subagent 有寫檔工具（Claude 的 `spot-scout` 有 `Edit`，`fact-checker` 有 `Write, Edit`；Codex 的只關 shell）。只有 pre-edit hook 限制它們能寫的路徑 | 實測產生的定義檔 |

design.md 第 1 條原則規定工具專屬的功能只用來加速，不能是唯一的關卡。P6、P7 正好違反這條。

## 3. 決定

1. **啟動器 `sw.py`**：由 `init` 產生、`upgrade` 更新，是轉接檔的一種。所有給 agent 看的指令和 git hooks 都改成透過它執行，它負責把對應版本的引擎裝進 `.venv/`。解決 P3。
2. **不帶條件的指示**：資料 repo 的 `AGENTS.md` 寫「每個 session 先執行 `python3 sw.py status`」「每完成一件事就執行 `python3 sw.py save`」，拿掉所有「hook 未執行時」的條件句。解決 P4。
3. **不再產生 Claude、Codex 的 hooks**：git hooks 保留。解決 P5。
4. **`check` 比對轉接檔**：被改過就報問題，於是 `save` 拒絕保存。解決 P6。
5. **讀網頁的 subagent 不寫檔**：結果交回主 session，由主 session 寫入、`check`、`save`。解決 P7。代價是主 session 要讀完整的結果；地點檔是精簡的 JSON，可以接受。
6. **入口文件**：README 寫明不要 clone，引擎 `AGENTS.md` 開頭說明它寫給誰，`init` 在引擎 repo 裡執行時給出正確的錯誤。解決 P1、P2。
7. **安裝只用 `venv` 加 pip**，啟動器取名 `sw.py`，指令維持 `check`（使用者 2026-11-28 決定）。

不做：

- 模板 repo：拿掉 hooks 後，主要優勢只剩避免 clone，先觀察貼網址的流程是否足夠。
- `render`、`fetch`、`upgrade` 成功後自動保存：之後另外評估。
- 把引擎放進資料 repo：違反 design.md 第 8 節。
- 全域 skill 或 plugin：要先安裝才能用，而且不保證每個 session 都會載入。

## 4. 實作細節

### `sw.py`

- 只用 Python 標準庫。先檢查 Python 版本至少 3.13，不符合時說明需要的版本。
- 用 `tomllib` 讀 `seasoningway.toml` 的 `engine`。
- 決定要裝的版本：
  - 指令是 `status` 時，查最新正式版：請求 `https://github.com/tsunderink/seasoningway/releases/latest`，從轉址後的網址取出標籤，不用 API token。
  - 查得到就取最新版和 `engine` 中較新的那個；查不到（離線、被擋）就用 `engine`。
  - 裝的版本比 `engine` 新時，`status` 會照 #18 的自動升級邏輯執行 `upgrade` 和 `save`。從 ZIP 網址安裝不會被當成可編輯安裝（`status.editable_install()` 看的是 `direct_url.json` 的 `dir_info.editable`），所以會照常觸發。
- `.venv/` 裡沒有引擎，或版本不對時：
  - 執行 `python -m venv .venv`。系統沒有 `venv` 模組時（部分 Debian、Ubuntu 要另裝 `python3-venv`），清楚說明要裝什麼。
  - 執行 `pip install`，從 `https://github.com/tsunderink/seasoningway/releases/download/v<版本>/seasoningway.zip` 安裝。Release 從 v0.4.1 起才附這個 ZIP。
  - 測試和開發用一個環境變數取代安裝來源（例如指向本機建好的 ZIP），名稱由實作決定，寫進 design.md。
- 每次執行都設定 `core.hooksPath`（有 `.githooks/` 時）。
- 執行 `.venv` 裡的 console script（`bin/seasoningway`，Windows 是 `Scripts\seasoningway.exe`），把參數和結束代碼原樣傳遞。不要用 `python -m seasoningway`，因為 Python 會先從目前目錄找模組。
- `.venv/` 加進 `.gitignore` 範本；`init` 對已有 `.gitignore` 的處理比照現在的 `/out/`。

### 指令的寫法

- 所有給 agent 看的產生文字（`AGENTS.md`、skills、subagent 定義、`guide` 內容）一律寫 `python3 sw.py <指令>`。`AGENTS.md` 補一句：Windows 上 `python3` 不能用時，改用 `py sw.py`。
- `.githooks/*` 改成呼叫 `sw.py`。要先找 `python3`，找不到再找 `py`、`python`，因為 Windows 的 Git Bash 通常沒有 `python3`。
- README 的第一次建立流程照舊直接用 `seasoningway`（pip 安裝後執行 `init`），`init` 寫出 `sw.py` 後就改用 `sw.py`。
- `.claude/settings.json` 的預先允許規則從 `Bash(seasoningway:*)` 改成 `Bash(python3 sw.py:*)`，加上 `Bash(py sw.py:*)`；拒絕清單保留。

### 拿掉 Claude、Codex 的 hooks

- 不再產生 `.codex/hooks.json`，靠 `upgrade` 現有的移除舊轉接檔機制刪掉。`.claude/settings.json` 只留 `permissions`。
- **保留一個 minor 版本的相容處理**：還沒 `upgrade` 的資料 repo，hooks 仍會呼叫 `seasoningway hook claude|codex <事件>`。如果直接移除子指令，參數解析失敗會以代碼 2 結束，Claude 會把它當成阻擋，擋下所有寫檔。所以：
  - `session-start` 照舊執行 `status`，讓舊 repo 自動升級並拿掉 hooks。
  - 其他事件什麼都不做，正常結束；Codex 需要 JSON 回應時回 `{}`。
  - 下一個 minor 版本再整個移除。
- 移除 pre-edit、post-edit、stop 的處理和 `AGENT_WRITES`。`hook git` 不變。

### `check` 比對轉接檔

- 用 `adapter_updates()` 的產生邏輯算出每個轉接檔應有的內容（包括 `sw.py`），跟 repo 裡的完全相同才算通過（`.gitattributes` 已統一 LF 行尾）。
- 不同時報：「`<檔名>` 被改過，執行 `python3 sw.py upgrade` 還原；個人規則寫在 `profile/`。」
- 安裝的引擎版本和 `engine` 不同時，產生的內容本來就可能不同（例如 CI 的 `uses:` 版本），這時跳過比對，沿用現有的版本提醒。
- 沒有產生標記的同名檔案，沿用 `upgrade` 現有的處理，要求先備份。

### subagent

- Claude 的 `.claude/agents/` 裡讀網頁的 subagent 拿掉 `Write`、`Edit`。
- 定義檔和 guide 改成：把地點檔內容（JSON）或逐行的修改放在回報裡，由主 session 寫入，再執行 `check` 和 `save`。回報的行數上限要跟著調整。
- Codex 的 `.codex/agents/*.toml` 目前只用 `shell_tool = false` 關掉 shell。實作時查 Codex 文件，看能不能也關掉寫檔；做不到就只靠指示，轉接檔仍由 `check` 保護。
- page-checker 不讀不可信的網頁，維持現狀。

### 入口文件與 `init`

- README「建立資料 repo」：
  - 寫明「不要 clone 本 repo」；已經 clone 到子目錄時，刪掉那個目錄，回到 workspace 根目錄。
  - 根目錄有檔案但沒有 `seasoningway.toml`：舊模板走「從舊模板遷移」，其他情況直接 `init`。
  - 措辭不針對特定工具；拿掉 Codex `/hooks` 那段。
  - 第一個 session 結束前要執行 `save`。
- 引擎 repo 的 `AGENTS.md` 開頭加一行：「本檔寫給開發引擎的 agent；要用 seasoningway 規劃旅程，照 README『建立資料 repo』做。」
- `init` 發現目前目錄是引擎 repo（例如 `pyproject.toml` 的 `name = "seasoningway"`）時，說明這是引擎 repo，請到 workspace 根目錄執行。

### design.md

改這些條目，換上完成當天的日期：

- 第 3 節指令表的 `status`、`hook`。
- 第 5 節第 2 點（寫入時那一層）。
- 第 6 節轉接檔表：新增 `sw.py`，改 `.claude/settings.json`，移除 `.codex/hooks.json`，改 `.githooks/`。
- 第 7 節自動升級：拿掉「`status`（也就是 SessionStart hook）」和「雲端環境的設定腳本」。

### 版本

轉接檔改變、資料格式不變，所以不需要 `migrate`。最後一個 PR 把版本升到 `0.5.0`，中間的 PR 不改版本。

## 5. 驗證

- 單元測試：
  - `sw.py` 的版本選擇、缺 `venv` 時的訊息、參數和結束代碼的傳遞，用環境變數指向本機的 ZIP。
  - `check` 發現被改過的轉接檔，版本不符時跳過比對。
  - `upgrade` 刪掉 `.codex/hooks.json`，新的 `.claude/settings.json` 不含 `hooks`。
  - 舊的 `hook claude|codex` 事件回傳成功，`session-start` 仍執行 `status`。
  - `init` 在引擎 repo 裡回報正確的錯誤。
- 情境測試：在空目錄模擬「pip 安裝 → `init` → 改用 `sw.py` → 修改 → `save`」，以及新 clone 下來、`.venv/` 不存在時的第一次 `sw.py status`。
- 發布後，實際用 Claude Code cloud 和 Codex 從空 repo 貼網址，跑一次第 1 節的流程。
