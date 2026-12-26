# 轉接檔與啟動器

轉接檔是引擎寫入資料 repo、供各 agent 工具讀取的檔案。內容由 `adapters.adapter_files` 以 `templates/adapters/` 的範本產生，`init` 寫入、`upgrade` 更新。範本的修改隨下一個發布版本生效：資料 repo 升級到該版時轉接檔被重寫。

## 檔案

| 檔案 | 內容 |
|---|---|
| `AGENTS.md`、`CLAUDE.md` | 資料 repo 的規則：開場執行 `status`、每完成一件事執行 `save`、個資、只做規劃、引用格式、`guide` 的主題。`CLAUDE.md` 只匯入 `AGENTS.md` |
| `sw.py` | 啟動器，見下 |
| `.claude/settings.json` | 只有 `permissions`：預先允許以 `python3`、`py`、`.venv` 的 Python 執行 `sw.py`；拒絕操作瀏覽器和電腦的 MCP 工具。路徑寫斜線（Claude Code 在 Windows 用 Git Bash） |
| `.claude/skills/`、`.agents/skills/` | 每個 `guide` 主題一個薄入口：何時使用，以及執行 `python3 sw.py guide <主題>` |
| `.claude/agents/`、`.codex/agents/` | subagent 定義，見下 |
| `.githooks/pre-commit`、`pre-push` | 依序嘗試 `.venv` 的 Python、`python3`、`py`、`python`，以第一個可執行且為 3.13 以上者執行 `sw.py hook git <事件>`。實際試跑是因為 Windows 的 App 執行別名可能是空殼，沙箱也可能無法執行它 |
| `.github/workflows/check.yml` | `uses: tsunderink/seasoningway@v<engine>` |

- 檔頭標記「由 seasoningway 產生，不要手改」（`adapters.GENERATED`；JSON 寫在 `$comment`）。
- 使用者的規則寫在 `profile/`。同名路徑已有不含標記的自訂檔案時，`init`、`upgrade` 拒絕覆寫，須先備份並移出。
- `upgrade` 刪除轉接檔路徑內含標記而新版不再產生的檔案與留下的空目錄（含 `adapters.RETIRED_FILES`），並列出刪除的檔案與保留的檔案。
- `core.hooksPath` 不是 `.githooks` 時，`init`、`upgrade`、`status`、`save` 與 `sw.py` 才設定它；`.git` 唯讀（沙箱）時重複寫入會失敗。
- project 模式另有不在資料 repo 裡的兩個檔案，何時寫入、由誰加入見 [design.md「資料存放」](design.md#資料存放)與[第 1 節的使用情境](design.md#1-原則)：project 資料夾的 `seasoningway/sw.py`（內容與資料 repo 的 `sw.py` 相同），以及 project 指示（`templates/project-instructions.md`；`init --repo` 用 `templates/project-instructions-repo.md`）。轉接檔的文字只寫兩種模式共通的規則；提到 project 資料夾的只有 `AGENTS.md`「不把頁面和資料寫進 project 資料夾」一條，沒有 project 時不適用。

## 比對

轉接檔路徑的狀態一律由 `adapters.adapter_state` 判定；比對方式、狀態與使用處見它和 `adapters.State` 的說明。

`check` 要求轉接檔與這版引擎產生的內容逐位元組相同；被修改、遺失、換成自訂檔案、不是一般檔案、上層目錄是連結，或 git hook 沒有執行權限（Windows 不查）都算問題，因此 `save` 與 `pre-commit` 不會保存。`engine` 不是這版引擎，或 repo 尚無任何含標記的轉接檔時不比對。

## subagent

| 名稱 | 用途 | 能力 |
|---|---|---|
| `spot-scout` | 蒐集一個地區的候選地點 | 讀網頁；沒有 shell，不寫檔 |
| `fact-checker` | 重查過期或待確認的事實 | 讀網頁；沒有 shell，不寫檔 |
| `page-checker` | 在多種尺寸操作產生的頁面並截圖 | 有 shell；腳本與截圖放在 repo 外 |

- 讀網頁的 subagent 無法執行 `guide`，定義檔內嵌對應主題的全文；成果（地點檔內容、逐行修改）放在回報裡，由主 session 寫入、檢查、保存。
- 讀網頁的 subagent：Claude 的定義不給 `Write`、`Edit`；Codex 的定義檔無法單獨關閉寫檔（`sandbox_mode` 沿用主 session），只靠指示；轉接檔仍受「比對」保護。
- 工具無法指定角色時（例如 Codex 的 `spawn_agent`，派出的 subagent 與主 session 工具相同），`scout`、`recheck` 的流程說明要求在訊息中附上該段全文或請它先執行 `guide`，並寫明不寫檔。`.codex/agents/` 仍照常產生：尚不確定其他 Codex 介面是否使用它。

## `sw.py`

資料 repo 根目錄的啟動器，只用標準庫：把引擎裝進 `.venv/`，再將參數、stdin 與結束碼原樣交給 `.venv` 裡的 `seasoningway`。內容不含版本號，任何版本的資料 repo 都可換用最新的 `sw.py`；Release 也附上它，供 [README「給 AI agent」](../README.md#給-ai-agent)下載。

已有 `seasoningway.toml` 且其中有有效的 `engine` 時，只有參數 `init`（README 的安裝步驟）不交給引擎：印出已經安裝、改執行 `status`（引擎可能是還不會這樣回答的舊版，`status` 會順便升級），要補回被刪的轉接檔時用 `init --here`。帶參數的 `init` 是 agent 明確選的，照常交給引擎；`engine` 讀不到時也交給引擎，由它說明哪裡壞。

同一目錄有 `data.git`、沒有 `seasoningway.toml`（project 資料夾裡的複本）時不安裝引擎：把 `data.git` 加進全域 `safe.directory`，`~/seasoningway-data/` 不存在就 clone，clone 是空的（在第一次保存前 clone 的）就先抓取並切到 `main`（抓不到就停止），再以 clone 為目前目錄執行 clone 裡的 `sw.py`，參數與結束碼原樣傳遞。`~/seasoningway-data/` 已有別的檔案或別的 `origin` 時停止，不動它。

安裝來源，依序判斷：

1. 環境變數 `SEASONINGWAY_INSTALL`：任意 pip 安裝來源，供測試、開發與手動升級。
2. 沒有 `seasoningway.toml`：最新正式版；查不到時用 `.venv/` 已裝的引擎，兩者皆無則停止。
3. 有 `seasoningway.toml`：`engine` 指定的版本。指令是 `status` 時取它與最新正式版中較新者，交給[自動升級](design.md#7-版本與升級)；查不到最新正式版時說明這次未檢查升級。

- 版本一律從 GitHub Release 的 `seasoningway.zip` 安裝。`.venv/seasoningway-install.txt` 記錄已裝的來源，不同才重裝。
- 最新正式版取自 `releases/latest/download/seasoningway.zip` 第一次轉址的網址中的標籤，不查 `releases/latest` 頁面：部分雲端環境的代理阻擋頁面（403）而放行 Release 檔案的轉址。
- `.venv/` 已存在時先檢查：Python 無法執行、低於 3.13，或沒有 pip 且 `ensurepip` 補不上時重建。正以 `.venv` 的 Python 執行，或缺 `venv` 模組時停止，不動 `.venv/`。
- Python 低於 3.13 或缺 `venv` 模組時說明須安裝什麼。
- 執行 console script 而非 `python -m seasoningway`：Python 會先從目前目錄找模組。

## 測試

`tests/test_adapters.py`（`init`、`upgrade`、比對、git hooks）、`tests/test_storage.py`（project 模式：`init` 的環境判斷、在 project 裡建立、`sessions/*`、資料夾的 `sw.py`；`SEASONINGWAY_PROJECT_FILES` 把資料夾換成暫存目錄，`tests/fixture_project.py` 預設讓它指向不存在的路徑）、`tests/test_launcher.py`（`sw.py`；`tests/fixture_project.py` 的 `fake_engine` 讓它不建立 venv、不連網）。
