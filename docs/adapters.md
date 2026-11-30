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

## 比對

每個轉接檔路徑的狀態只由 `adapters.adapter_state` 判定。它比對檔案的位元組，不解碼、不轉換換行：不是 UTF-8 的檔案照常判定，CRLF 版本視為內容不同。

| 狀態 | 條件 |
|---|---|
| `SAME` | 與這版引擎產生的內容逐位元組相同 |
| `GENERATED` | 含標記但內容不同：舊版產生，或被改過 |
| `CUSTOM` | 不含標記 |
| `MISSING` | 不存在 |
| `IRREGULAR` | 連結，或不是一般檔案 |

- `check`：要求每個轉接檔都是 `SAME`，其他狀態都算問題，因此 `save` 與 `pre-commit` 不會保存。`engine` 不是這版引擎，或 repo 尚無任何含標記的轉接檔時不比對。
- `init`、`upgrade`：重寫全部轉接檔；任何一個是 `CUSTOM` 就停止，不寫入任何檔案。連結、非一般檔案與上層路徑是連結的情況，寫入前由 `adapters.safe_destination` 擋下。
- `upgrade` 對轉接檔路徑內這版不產生的檔案：刪除 `GENERATED`，其餘保留並列出。
- `save`：資料路徑外的新檔只接受 `SAME` 的轉接檔與初始化用的 Git 設定檔（`.gitignore`、`.gitattributes`）。
- `status`：未追蹤的 `sw.py` 是 `SAME` 時不算未保存的改動（[design.md 第 7 節「舊資料 repo」](design.md#7-版本與升級)）。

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

資料 repo 根目錄的啟動器，只用標準庫：把引擎裝進 `.venv/`，再將參數、stdin 與結束碼原樣交給 `.venv` 裡的 `seasoningway`。內容不含版本號，任何版本的資料 repo 都可換用最新的 `sw.py`；Release 也附上它，供[建立資料 repo](../README.md#建立資料-repo)下載。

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

`tests/test_adapters.py`（`init`、`upgrade`、比對、git hooks）、`tests/test_launcher.py`（`sw.py`；`tests/fixture_project.py` 的 `fake_engine` 讓它不建立 venv、不連網）。
