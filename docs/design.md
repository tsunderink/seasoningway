# 設計

定案於 2026-11-27。改動照 [AGENTS.md](../AGENTS.md)「文件」：改原本那一條並換日期。

## 1. 目標與原則

成品是給使用者看的頁面（地圖、行程、預算）。資料要工整，是為了頁面可靠。

1. **呈現就是關口。** 產生頁面前先驗證資料，驗不過就不產出。離頁面越近的環節越嚴格，回饋也越早。錯誤最好由寫的那個 agent 當場修，因為它還記得資料的來龍去脈。
2. **跨 agent 只靠通用的基本功：檔案、JSON Schema、shell 指令、git。** 各工具專屬的功能（hook、skill、subagent）只用來加速，不能是唯一的關卡。
3. **和呈現無關的流程交給程式。** git 和保存的規則不要 agent 記。給 agent 的規則只剩：用 `render` 看結果，用 `save` 保存。

這是業界的慣例：靜態網站產生器的引擎是依賴、產物不 commit；格式工具的規則寫成設定檔，邏輯做成命令列工具，編輯器外掛只負責即時回饋，CI 才是關卡。

使用情境（2026-11-29）：使用者不碰終端機。在 GitHub 開一個空的私人 repo，用它開雲端 agent session，貼上本 repo 的網址請 agent 規劃旅程，之後從同一個 repo 開新 session 接續。每個 session 都是新容器，所以資料 repo 只靠 `AGENTS.md`、`sw.py` 和 git hooks 運作，不需要預先安裝引擎、設定雲端環境的設定腳本或打開工具的進階開關（例如 Codex 的 hooks，內容一改就會被悄悄關掉）。

## 2. 兩個 repo

| | 引擎 repo（這裡） | 資料 repo |
|---|---|---|
| 公開性 | 公開 | 私人，每個使用者一個 |
| 內容 | Python 套件 `seasoningway`、資料 CI 用的 GitHub Action（`action.yml`） | 旅程資料、偏好、設定，加上由引擎產生的轉接檔 |
| 怎麼改 | 分支 + PR + CI | 只用 `save`，依 `git.mode` 保存 |
| 版本 | git tag `vX.Y.Z` | `seasoningway.toml` 的 `engine` 寫明用哪一版 |

資料 repo 的目錄：

```
seasoningway.toml      設定：engine 版本、git.mode、people.roles 等
profile/               偏好、心得
trips/<旅程代號>/      README.md、budget.json、bookings.json、itinerary.json、places/、research/、map/config.json、cache/
out/                   render 的產物（.gitignore）
.venv/                 sw.py 安裝的引擎（.gitignore，2026-11-28）
AGENTS.md 等轉接檔     由 init、upgrade 產生（第 6 節）
```

舊引擎的資料都在 `data/` 底下，是因為引擎和資料放在同一個 repo；資料 repo 只有資料，所以不用這一層。

資料格式與欄位的維護方式見 [資料規範](data-spec.md)。套件從 `importlib.resources` 讀取 schema、範本和地圖資源。資料與產物一律用 UTF-8，產生檔統一使用 LF，讓 Windows 和 Linux 的結果可以直接比對。

## 3. 指令

找資料 repo：`--root`，沒給就從目前目錄往上找 `seasoningway.toml`。`init` 預設在目前目錄建立。`guide` 可在任意目錄執行。每個指令在 `cli.COMMANDS` 宣告一次：參數、處理函式和要哪種資料 repo（`Needs`），找根目錄與格式檢查由 `cli.main` 統一處理（2026-11-27）。

地圖的輸入與測試見 [tripmap.md](tripmap.md)。

| 指令 | 做什麼 | 取代舊引擎的 |
|---|---|---|
| `status` | 列出旅程、下一步、check 的問題；main、branch 模式下工作區乾淨時 `pull --ff-only`，不乾淨只提醒；有 `.githooks/` 時啟用 git hooks（2026-11-29 起已經啟用就不寫，`.git` 唯讀時才不會失敗）；2026-11-27 起依第 7 節自動升級引擎版本；2026-11-29 起 Git 沒有作者時提醒，讓 agent 開場先問使用者；2026-11-29 起判斷工作區乾不乾淨時略過內容等於範本的未追蹤 `sw.py` 和 `.venv/` 底下的未追蹤檔（舊資料 repo 剛下載的，第 7 節），fetch 完、遠端已追蹤 `sw.py` 時才先移開它再快轉（Git 不覆蓋未追蹤的同名檔；fetch 後才移開，網路重試時它還在），快轉失敗就寫回 | `start`、`list` |
| `render [旅程]` | 驗證（同 `check`），通過才把頁面產生到 `out/<旅程>/`；不通過就不產出，逐項列出問題 | `build`、`index` |
| `check` | 只驗證：schema、跨檔案規則、引用、過期、個資；2026-11-28 起也比對轉接檔（第 6 節） | `check` |
| `save [-m 說明]` | 見下 | 回合結束前的手動流程、`finish` |
| `save --check` | 不改任何東西，回報沒通過的驗證、沒保存的改動、沒 push 的 commit；2026-11-29 起也回報沒有 Git 作者 | `finish` |
| `fetch <旅程> <種類>` | 抓要連網的資料（路線、底圖、地點 ID）寫進 `cache/` | `core/tripmap/` 的各個腳本 |
| `new`、`migrate` | 建立旅程、升級既有資料；2026-11-28 起不再從舊模板搬到新目錄（原本 2026-11-27 起有 `--from-template`） | 同名指令 |
| `budget <旅程>` | 計算並印出預算合計，預算頁由 `render` 產生 | `budget` |
| `published <旅程> <版本>` | 發布後記錄來源和快取雜湊，第一次加 `--slug` | `published` |
| `guide <主題>` | 印出流程說明（規劃、蒐集景點、重查、檢查頁面、定案、檢討） | `.agents/skills/` |
| `init`、`upgrade` | 建立資料 repo；換版本後更新轉接檔並跑 `migrate`。2026-11-29 起，`init` 在引擎原始碼裡（`pyproject.toml` 的專案名稱是 `seasoningway`，含其子目錄）拒絕執行，請 agent 回到 workspace 根目錄；根目錄底下有引擎的 clone 時提醒刪掉 | 從模板建立、合併上游 |
| `hook git <事件>` | 給 git hooks 呼叫。2026-11-28 起不再產生 Claude、Codex 的 hooks（第 6 節 `.claude/settings.json` 那一列）；`hook claude\|codex <事件>` 0.7.0 移除（2026-11-29，使用者的資料 repo 都升級完；原本留給還沒升級的資料 repo，`session-start` 執行 `status`、其他事件不做事，更早 pre-edit、post-edit 檢查寫入，stop 執行 `save --check`）。沒升級的資料 repo 的舊 hooks 呼叫裸的 `seasoningway hook …`，只在有全域安裝的電腦上跑得到；裝的是 0.7.0 以後時參數解析失敗、以代碼 2 結束，Claude 每次編輯都會被擋，照 README 三步升級就會刪掉 | `core/hooks.py`、`core/githooks/` |

**`save` 的行為：**

1. 驗證，不通過就停下並列出問題。2026-11-29 起接著檢查 Git 作者，沒有就停下，請使用者決定名字和 email 後自己設定，agent 不自行填入；這時還沒暫存檔案，也還沒繼續進行中的 rebase、merge，不會停在做到一半。
2. 加入已追蹤檔案的改動、`trips/` 和 `profile/` 底下的新檔，以及 `seasoningway.toml` 和 `wishlist.md`（資料路徑定義在 `common.DATA_DIRS`、`DATA_FILES`）。2026-11-27 起也接受 `init`、`upgrade` 新增且內容符合範本的轉接檔與初始 Git 設定檔。其他新檔會列出來並停止保存，由 agent 移走或加進 `.gitignore`。
3. commit 訊息由程式產生（改了哪趟旅程、哪幾種檔），`-m` 可以附一句說明。
4. 依 `git.mode` 同步：`main` 先 `pull --rebase` 再 push；本地有還沒 push 的 merge 時改用 `--no-rebase`。`branch` 推目前分支的 upstream。`local` 只 commit。
5. 有衝突就讓 rebase 停在衝突處，列出衝突的檔案，結束碼不是 0。agent 整合完再執行一次 `save`，`save` 會接著完成。絕不自動選一邊。
6. 網路錯誤退避重試 4 次。從不 force push。

## 4. 產物與快取

| 種類 | 例子 | 放哪 | commit |
|---|---|---|---|
| 來源 | 紀錄、筆記、設定 | `trips/`、`profile/` | 是 |
| 快取（要連網才拿得到、重抓不一定一樣） | 路線、底圖、地點 ID | `trips/<旅程>/cache/`，由 `fetch` 寫入 | 是，當成資料 |
| 產物（可以從上面兩種重算） | 預算表、行程表、預訂表、總覽、地圖頁 | `out/` | 否 |

產物不 commit。全量 `render` 會再產生 `out/index.md`，單趟產物放 `out/<旅程>/`，地圖與相鄰資源放其中的 `map/`。發布紀錄（`published.json`）記的是該旅程來源和快取的 SHA-256；從第 3 版遷移的紀錄保留 slug、版本，等下次實際發布再建立來源基準。

## 5. 品質關卡

由前到後：

1. **schema**：盡量嚴格（列舉值、格式、必填、不准多的欄位）。每個 JSON 用 `$schema` 指向引擎 repo 公開的對應 schema，任何 agent 都能自己驗證。本機使用當前安裝版本隨附的 schema。
2. **寫完一個檔**（2026-11-28，原本是有 hook 的工具在寫入時由 `hook <工具> pre-edit`、`post-edit` 擋下並回饋）：寫檔的 agent 執行 `check` 自己修。讀網頁的 subagent 不寫檔，成果放在回報裡，由主 session 寫入、檢查。
3. **`render`、`save`**：驗不過就不產出、不保存。這一層對任何 agent 都成立。
4. **截圖檢查**：用無頭瀏覽器在手機、平板、桌面尺寸看頁面。
5. **CI**：資料 repo 用 `action.yml` 跑 `check`。這是最後一道防線，不是主要關卡。

`render` 遇到缺值或怪值要明確報錯，不要默默產出一個看起來還可以的頁面。

## 6. 各 agent 的轉接檔

由 `init` 寫入資料 repo、`upgrade` 更新。檔頭標明「由 seasoningway 產生，不要手改」（`.claude/settings.json` 寫在 `$comment`，2026-11-28）。2026-11-28 起，`check` 要求轉接檔和這版引擎產生的內容逐位元組相同，被改過、不見了或換成自訂檔案都算問題，所以 `save` 和 pre-commit hook 不會保存；`engine` 不是這版時不比對。repo 裡還沒有任何產生的轉接檔時也不比對。2026-11-27 起，`upgrade` 移除轉接檔路徑內有產生標記且新版不再產生的檔案和留下的空目錄，列出刪除的檔案與保留的自訂檔案。

| 檔案 | 內容 |
|---|---|
| `AGENTS.md`、`CLAUDE.md` | 硬性規則（個資、只做規劃）、`render` 和 `save` 什麼時候用、`guide` 有哪些主題。2026-11-28 起開場一律執行 `status`、每完成一件事執行 `save`，指令都寫成 `python3 sw.py <指令>`（原本有「hook 未執行時」的條件句）。2026-11-29 起寫明 `python3`、`py` 都不能用時（例如沙箱執行不了 Windows 的 App 執行別名）改用 `.venv` 的 Python 或任何 3.13 以上的 Python，被沙箱擋下時請使用者核准在沙箱外執行；旅程的出發地、目的地、日期、人數、預算只用使用者說過的，代為決定的寫成提議 |
| `sw.py` | 啟動器（2026-11-28），只用標準庫：把 `engine` 指定的版本從 GitHub Release 的 ZIP 裝進 `.venv/`；`status` 時改取最新正式版和 `engine` 中較新的，交給上面的自動升級；最新正式版從 Release 檔案 `releases/latest/download/seasoningway.zip` 第一次轉址的網址取標籤，`status` 查不到時說明這次沒有檢查升級（2026-11-29，原本查 `releases/latest` 頁面、查不到不說：雲端 session 的代理擋頁面、放行 Release 檔案，舊資料 repo 不會升級也看不出來）。2026-11-29 起沒有 `seasoningway.toml`（建立資料 repo 前）時不限指令都取最新正式版，查不到就用 `.venv/` 已裝的引擎，都沒有才停下；內容不帶版本號，Release 也附上它（第 7 節）。`.venv/seasoningway-install.txt` 記錄裝的來源，不同才重裝。2026-11-29 起 `.venv/` 已存在時先檢查：Python 不能執行、低於 3.13，或沒有 pip 而 `ensurepip` 補不上時重建；正在用 `.venv` 的 Python 執行（刪了就沒有 Python 可以重建）或缺 `venv` 模組時停下、不動 `.venv/`。`core.hooksPath` 不是 `.githooks` 時才設定（2026-11-29，原本每次都寫），參數、stdin 和結束代碼原樣傳給 `.venv` 裡的 `seasoningway`。環境變數 `SEASONINGWAY_INSTALL` 給測試和開發用，以任意 pip 安裝來源取代 Release 的 ZIP。Python 低於 3.13、缺 `venv` 模組時說明要裝什麼。執行 console script 而不是 `python -m seasoningway`，因為 Python 會先從目前目錄找模組 |
| `.claude/settings.json` | 只有 `permissions`：預先允許執行 `python3 sw.py`、`py sw.py`、`.venv/bin/python sw.py`、`.venv/Scripts/python.exe sw.py`（2026-11-29 加後兩個；Claude Code 在 Windows 用 Git Bash，路徑寫斜線），拒絕操作瀏覽器和電腦的 MCP 工具。2026-11-28 起不含 hooks，也不再產生 `.codex/hooks.json`，`upgrade` 刪掉舊的（原本兩者的 hook 都呼叫 `seasoningway hook …`，Claude 預先允許的是 `seasoningway`） |
| `.claude/skills/`、`.agents/skills/` | 薄入口：什麼時候用，以及執行 `python3 sw.py guide <主題>`（2026-11-28，原本是 `seasoningway guide`） |
| `.claude/agents/`、`.codex/agents/` | subagent 定義。讀網頁的 subagent 沒有 shell，執行不了 `guide`，所以完整的做法要寫進定義檔。2026-11-28 起它們也不寫檔，地點檔或逐行修改放在回報裡交給主 session：Claude 的定義拿掉 `Write`、`Edit`；Codex 的定義檔不能單獨關掉寫檔（`sandbox_mode` 沿用主 session），只靠指示，轉接檔仍由 `check` 保護。2026-11-29 起 `scout`、`recheck` 指引要求工具不能指定角色時（例如 Codex 的 `spawn_agent`，派出的 subagent 和主 session 工具相同），在訊息裡附上該段全文或請它先執行 `guide`，並寫明不寫檔；`.codex/agents/` 照舊產生，不確定其他 Codex 介面會不會用到 |
| `.githooks/` | 依序試 `.venv` 的 Python、`python3`、`py`、`python`，用第一個能執行且是 3.13 以上的執行 `sw.py hook git <事件>`（2026-11-28，原本直接呼叫 `seasoningway`；2026-11-29 加 `.venv` 的 Python，沙箱可能執行不了 App 執行別名）；`core.hooksPath` 不是 `.githooks` 時，`init`、`upgrade`、`status`、`save` 會設定它（2026-11-29，原本每次都寫） |
| `.github/workflows/check.yml` | `uses: tsunderink/seasoningway@<版本>` |

使用者自己的規則寫在 `profile/`。若同名轉接檔已有自訂內容，先備份並移出產生路徑，再執行 `init` 或 `upgrade`。

不做（2026-11-29）：

- 模板 repo：拿掉 hooks 後，主要的好處只剩不用 clone，貼網址的流程夠用就不做。
- 全域 skill 或 plugin：要先安裝才能用，也不保證每個 session 都會載入。
- `render`、`fetch`、`upgrade` 成功後自動保存：還沒評估，現在由 `AGENTS.md` 指示每完成一件事執行 `save`。

## 7. 版本

- 引擎用 semver。`0.x` 期間資料格式可以變，但每次變都要有 `migrate`。2026-11-28 起，發版流程從通過 main CI 的 commit 建立安裝包，隨 GitHub Release 發布。2026-11-29 起 Release 也附上 `sw.py`，給[建立資料 repo](../README.md#建立資料-repo)下載最新版，任何版本的資料 repo 都能用；已發布的版本不補傳（原本 README 用 pip 安裝最新正式版）。
- 資料格式另用 `format` 記版本。改紀錄 schema 或旅程 README 的欄位時，更新 `config.FORMAT`、在 `project.MIGRATIONS` 新增從前一版升級的步驟，並用虛構資料測試。`migrate` 支援從第 3 版起升級。
- 資料 repo 的 `seasoningway.toml` 寫 `engine = "X.Y.Z"`。`upgrade` 一起改這個版本、CI 的 `uses:` 版本，並重寫轉接檔。
- 安裝的引擎和 `engine` 的 major.minor 不同時：`status` 提醒，`save` 拒絕保存，避免用錯的格式寫資料。
- 自動升級（2026-11-27）：安裝的引擎是已發布的版本（不是可編輯安裝）且比 `engine` 新時，`status` 在快轉同步後執行 `upgrade` 和 `save`。工作區不乾淨、設定有格式以外的問題，或沒有 Git 作者（2026-11-29，升級了也保存不了）就不升級，只提醒。安裝的引擎比較舊時照上一條處理。要跟上新版，只要用 `python3 sw.py status` 開場，`sw.py` 會安裝最新發布版（2026-11-28，原本要靠環境自行安裝，例如雲端環境的設定腳本）。還沒有 `sw.py` 的 0.4.x 資料 repo 照 README 下載 `sw.py`，再執行 `python3 sw.py status` 升級（2026-11-29）。

## 8. 從舊引擎拿掉的

- 引擎和資料分開 commit、引擎 commit 訊息不能寫旅程細節的檢查（`commit-msg`、`commits`）。資料 repo 裡沒有引擎。
- 從模板建立、合併上游（包括 graft 歷史）的流程。改用[建立資料 repo](../README.md#建立資料-repo)的流程和第 7 節的升級流程。
- Codex 專用的引擎分支流程。引擎 repo 改用一般的 PR 流程。
- 產物 commit 進 repo，以及 `.gitattributes` 的產物清單和「產物是不是最新的」檢查。
- 規則檔裡「改了檔案的回合結束前」的手動步驟。改用 `save`。

保留：個資掃描（寫入時、`check`、git pre-push 掃新增的行和 commit 訊息）。

## 9. 不採用的

| 方案 | 為什麼不用 |
|---|---|
| MCP 伺服器 | 每家工具的設定格式不同，又要多跑一個伺服器；agent 還是能繞過它直接寫檔。等真的需要支援沒有 shell 的 agent 再評估，而且只包 `check` 和 `save` |
| 把整個引擎做成 skill | 不保證會載入，版本也難管。skill 只當入口 |
| 各工具的 plugin | 只限單一工具 |
| 模板 + 合併上游、submodule | 前者就是第 8 節拿掉的流程；後者 `.claude/` 必須在根目錄，放不進 submodule |
| 把資料放在服務後面 | 太重，也失去「檔案就是事實來源」的好處 |
| 自製 JSON Schema 驗證器以拿掉 `jsonschema`（2026-11-29） | 使用者：自己造車會增加維護的複雜度 |
| 把依賴預先打包進 Release（2026-11-29） | `jsonschema` 依賴的 `rpds-py` 是編譯過的套件，要為每種作業系統和 Python 版本各打一包 |
| `init` 偵測全域安裝並提醒（2026-11-29） | 殘留的全域安裝是舊版，沒有這段程式；[建立資料 repo](../README.md#建立資料-repo)的流程已經沒有全域安裝。用殘留的 0.5.0 `init` 時，第一次 `save` 之後的 `status` 會自動升級，可以接受 |
| README 列出各種起始狀態的詳細做法（2026-11-29） | 使用者：太長太繁雜反而降低遵從性。README 越短越好，只留三步 |
