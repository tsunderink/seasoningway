# 計劃：0.5.0 實測後的修正（2026-11-29 定案）

待辦清單與完成狀態見 [migration.md 第 8 階段](migration.md#第-8-階段050-實測後的修正)。這份檔案寫發現了什麼、為什麼這樣改和實作細節。全部完成後，把結論改進 [design.md](design.md) 對應條目，再刪掉這份檔案。

## 1. 實測

2026-11-29 由使用者在 Windows 上實測 0.5.0：

- Codex 桌面版 0.171（本機沙箱：預設沒有網路、`.git` 唯讀）：從空目錄建立、規劃、保存，再開新 session 接續。
- Claude Code 桌面版（本機、沒有沙箱）：從空目錄建立，`save` 前停下。

雲端 session 都還沒測（見第 6 節）。

## 2. 問題

| # | 現象 | 原因 |
|---|---|---|
| I | 使用者只說「繼續規劃」，agent 自己定了出發地、目的地、日期、人數和預算目標，寫進旅程檔案並保存 | 指引只規定偏好要經使用者確認，沒規定旅程的硬條件；Codex 的系統指示要它不停下來問 |
| F | 第一次 `init` 前要先有引擎，README 叫 agent 全域 `pip install` | 那時還沒有 `sw.py` |
| C | agent 直接用電腦上殘留的舊版全域安裝執行 `init`，寫出舊轉接檔 | F 的後果 |
| H | 全域 `pip install` 後，`seasoningway` 不在 shell 的 `PATH` 上 | F 的後果 |
| G | 電腦沒設定 Git 作者時 `save` 的 commit 失敗；Codex 一次自己補了假作者，一次停在已暫存未 commit | `save` 先 `git add` 才 commit，也沒先檢查作者 |
| E | `.venv/` 由別的工具建立、裡面沒有 pip 時，`sw.py` 安裝失敗；agent 手寫安裝紀錄檔繞過 | `sw.py` 只在 `.venv/` 不存在時才建立，沒檢查 pip |
| D | Codex 的 Windows 沙箱執行不了 App 執行別名，`python3`、`py` 都不能用；git hooks 也找不到 Python | `.githooks/` 只試 `python3`、`py`、`python` |
| A | `.git` 唯讀時，每次 `status` 都印 `git config 失敗`，`save` 也因此失敗 | `status`、`save` 每次都寫 `core.hooksPath`，即使值已經一樣 |
| B | 沙箱沒網路、`.git` 唯讀，安裝和保存要在沙箱外執行 | 環境限制；Codex 會自己請求核准，但指示沒寫 |
| J | Codex 派出的 subagent 不是 `.codex/agents/spot-scout.toml`，有寫檔工具 | 這版 Codex 的 `spawn_agent` 只有 `task_name`、`message`、`fork_turns`、`model`、`reasoning_effort`，不能指定角色，派出的 subagent 和主 session 工具相同。這次它照指引沒寫檔 |

## 3. 決定

1. **I**：旅程的硬條件只用使用者說過的；代為決定的寫成提議。
2. **F、C、H**：Release 附上 `sw.py`；建立資料 repo 改成下載 `sw.py` 再執行 `python3 sw.py init`，引擎一律由 `sw.py` 裝進資料 repo 自己的 `.venv/`，流程裡沒有全域安裝。0.4.x 的舊資料 repo 用同一個方法升級。
3. **G**：`save` 在暫存任何檔案前檢查作者，沒有就停下並請使用者設定，不自行填入。
4. **E**：`.venv/` 沒有 pip 時先補；補不了或 Python 低於 3.13 就重建，刪除前先確認重建得起來。
5. **D**：`.githooks/` 先試 `.venv` 裡的 Python；資料 repo `AGENTS.md` 寫明 `python3`、`py` 都不能用時怎麼辦。
6. **A**：`core.hooksPath` 已經是 `.githooks` 就不寫。
7. **B**：資料 repo `AGENTS.md` 寫明被沙箱擋下時請使用者核准在沙箱外執行。
8. **J**：只改指引：派 subagent 時在訊息裡寫明照哪一段做、不寫檔。`.codex/agents/` 照舊產生，不確定其他 Codex 介面會不會用到。
9. README 越短越好（使用者 2026-11-29：太長太繁雜反而降低遵從性）。
10. 舊 hooks 的相容處理（`hook claude|codex`）延到 `0.7.0` 才移除，等使用者的資料 repo 升級完（原本定在 `0.6.0`）。它只在有 0.5.0 以後全域安裝的電腦上有用（殘留的，或 agent 照舊 README 用 pip 裝的）：舊 hooks 呼叫裸的 `seasoningway hook …`（design.md 第 6 節 `.claude/settings.json` 那列），沒有全域安裝就找不到指令，相容處理跑不到，Claude 也不當成阻擋（只有結束碼 2 才擋）。有全域安裝而拿掉相容處理時，`pre-edit` 等事件參數解析失敗、以代碼 2 結束，Claude 每次編輯都會被擋。

不做：

- 自製 JSON Schema 驗證器以拿掉 `jsonschema`（使用者 2026-11-29：自己造車會增加維護的複雜度）。
- 把依賴預先打包進 Release：`jsonschema` 依賴的 `rpds-py` 是編譯過的套件，要為每種作業系統和 Python 版本各打一包。
- `init` 偵測全域安裝並提醒：殘留的全域安裝是舊版，沒有這段程式；加進 0.6.0 只對 0.6.0 以後的全域安裝有用，而流程裡已經沒有全域安裝。agent 不照 README、用殘留的全域 0.5.0 `init` 時，寫出的是 0.5.0 的轉接檔和 `sw.py`。`init` 不 commit，工作區不乾淨，第一次 `status` 不會自動升級（只提醒有未保存的改動）；第一次 `save` 之後的 `status` 才升級到最新版。在那之前用 0.5.0 的轉接檔規劃和保存都正常，只是 `sw.py` 會在 0.5.0 和最新版之間重裝（`status` 取最新版，其他指令照 `engine`）。可以接受。0.5.0 以前的全域安裝不會寫出 `sw.py`，使用者電腦上的已經移除。
- 測試環境的問題：agent 讀了同層目錄的舊引擎 clone。

## 4. 實作細節

照 migration.md 第 8 階段的順序，一項一個 PR。路徑從 repo 根目錄算；`gitops.py`、`save.cmd_save` 這類模組名指 `src/seasoningway/` 底下的檔案。測試不連網：用 `fixture_project.py` 的 `fake_engine` 和 `SEASONINGWAY_INSTALL`（#27 修過一個不小心連 GitHub 的測試）。

### PR 1（`0.5.1`）：I、G、A、B、D、E、J

**I**

- `src/seasoningway/guides/plan-trip.md`「規劃步驟」第 2 步最後加：「出發地、目的地、日期、人數、預算只用使用者說過的，缺了就問，不要自己假設。使用者請你代為決定時，把提議寫進旅程 README「待決定」並標明是助理的提議；使用者同意後才寫進 `budget_target`、`itinerary.json`。」
- 同檔「開新旅程」：「有了月份就執行」改成「使用者說了目的地、大概月份和人數就執行」。開旅程只要這三項（`new` 會寫入 `--travelers`，預設 1），其他的照上一條，寫進檔案前要問。同一條加：「使用者請你代選目的地或月份時，還沒有旅程 README 可寫，提議在對話裡說或記進 `wishlist.md` 並標明是助理的提議；使用者同意後才執行 `new`。」
- `src/seasoningway/templates/adapters/AGENTS.md`「事實來源」加一條：「旅程的出發地、目的地、日期、人數、預算只用使用者說過的，缺了就問；代為決定的標明是提議，寫進旅程 README「待決定」，還沒有旅程時寫進 `wishlist.md`。」

**G**

- `gitops.py` 新增 `identity_problem(root) -> str | None`：`git var GIT_AUTHOR_IDENT` 或 `git var GIT_COMMITTER_IDENT` 失敗時回傳：「Git 沒有設定作者：請使用者決定名字和 email，執行 `git config --global user.name "…"` 和 `git config --global user.email "…"`（只用於這個 repo 時去掉 `--global`）。不要自行填入。」
- `save.cmd_save`：在 `git_repo_problem` 之後、`continue_sync` 之前一律檢查，有問題就 `raise Problem`。`rebase/merge --continue`、`commit`、`pull_main` 的 rebase 或 merge 都要作者，工作區乾淨時 `pull_main` 也會跑；這時還沒有 `git add`，也還沒動到進行中的操作，失敗不會停在做到一半。
- `save_check`：列為問題（✗）。
- `status.cmd_status`：在 Git 工作區正常時列為提醒（⚠️），讓 agent 開場就能先問使用者；這時也不自動升級，免得改了檔卻保存不了。
- 測試：`GIT_CONFIG_GLOBAL` 指向空的暫存檔、`GIT_CONFIG_NOSYSTEM=1`、移除 `GIT_AUTHOR_*`、`GIT_COMMITTER_*`、`EMAIL`，再 `git config user.useConfigOnly true`，`git var` 就一定失敗，不受主機名稱影響。斷言：
  - `save` 結束碼非 0、訊息含「Git 沒有設定作者」、`git diff --cached` 是空的。
  - 工作區乾淨、`git.mode = "main"` 時 `save` 也停下，不會 fetch 或 pull。
  - 有可升級的版本時 `status` 不改檔，提醒裡有「Git 沒有設定作者」。
  - `save --check` 和 `status` 都提到它。
  - 設好作者後 `save` 成功。

**A**

- `gitops.py` 新增 `enable_hooks(root)`：有 `.githooks/`，而且 `git config --local --get core.hooksPath` 不是 `.githooks` 時才寫。
- 取代 `status.sync_status`、`save.cmd_save`、`adapters.configure_git` 裡直接寫 `core.hooksPath` 的地方。
- `src/seasoningway/templates/adapters/sw.py` 的 `configure_hooks()` 同樣先讀再寫。
- 測試：
  - 記下 `.git/config` 的 `st_ino`、`st_mtime_ns`，執行 `status` 和沒有改動的 `save`，兩者不變。git 寫設定是寫鎖檔再換名，有寫就會變。
  - 先 `git config --unset core.hooksPath`，`status` 會設回去。

**B**

`src/seasoningway/templates/adapters/AGENTS.md` 在「引擎一律用…」那段後加：「`sw.py` 安裝引擎或 `save` 被沙箱擋下（沒有網路、`.git` 唯讀）時，請使用者核准在沙箱外執行同一個指令。」

建立資料 repo 時還沒有這個檔案，下載 `sw.py` 和 `sw.py init` 最先被擋，同一句也寫進 README（PR 2）。

**D**

- `src/seasoningway/templates/adapters/git-hook.sh`：候選依序是 `.venv/bin/python`、`.venv/Scripts/python.exe`、`python3`、`py`、`python`，一樣實際試跑、要 3.13 以上。git 執行 hook 時目前目錄是工作區根目錄，可以用相對路徑。改註解。
- `src/seasoningway/templates/adapters/AGENTS.md` 的「Windows 上 `python3` 不能用時，改用 `py sw.py`。」改成：「`python3` 不能用時改用 `py sw.py`；兩個都不能用（例如沙箱執行不了 Windows 的 App 執行別名）時，用 `.venv` 裡的 Python（Windows 是 `.venv\Scripts\python.exe`，其他是 `.venv/bin/python`），或任何 3.13 以上的 Python 執行 `sw.py`。」
- `adapters.claude_settings()` 的 `allow` 加 `Bash(.venv/bin/python sw.py:*)`、`Bash(.venv/Scripts/python.exe sw.py:*)`（Claude Code 在 Windows 用 Git Bash，路徑寫斜線），免得照上一條改用 `.venv` 的 Python 時每次都要核准。
- `src/seasoningway/templates/adapters/sw.py` docstring 的「Windows 上 python3 不能用時，改用 py sw.py。」改成「python3 不能用時見資料 repo 的 AGENTS.md。」，只在一處寫做法。
- 測試：延伸 `test_hook_skips_python_that_cannot_run`：`PATH` 上沒有能用的 Python、`.venv/bin/python` 指向 `sys.executable` 時，pre-commit hook 照樣執行。

**E**

`src/seasoningway/templates/adapters/sw.py` 的 `install()`：

- `.venv/` 已存在時先檢查：
  - 用 `PYTHON` 印出版本；執行失敗或低於 `MINIMUM` 就要重建。D 讓 git hooks 先試 `.venv` 的 Python，別的工具建的 `.venv/` 可能是 3.12。
  - 版本可以時用 `PYTHON -m pip --version` 檢查 pip；沒有就執行 `PYTHON -m ensurepip --upgrade --default-pip`，還是沒有就要重建。
- 要重建時依序確認，不通過就失敗、不動 `.venv/`：
  - 不是正在用 `.venv` 的 Python 執行（`Path(sys.prefix).resolve() == VENV.resolve()`，D 會讓 agent 和 git hooks 這樣做）：刪了就沒有 Python 可以重建，Windows 上 `python.exe` 還被鎖住、只刪一半。這時 `.venv` 的 Python 一定是 3.13 以上（`main()` 先檢查過），原因只會是沒有 pip。訊息：「.venv/ 沒有 pip：請用 .venv/ 外的 Python 3.13 以上執行一次 sw.py，讓它重建 .venv/；沙箱裡沒有別的 Python 時，請使用者核准在沙箱外執行」。Codex 的 Windows 沙箱裡唯一能用的可能就是 `.venv` 的 Python（D）。
  - 執行 `sw.py` 的 Python 有 `venv`、`ensurepip` 模組。現在只在建立新 `.venv/` 時檢查；沒有時用同一則訊息（請安裝 python3-venv），再加一句沒有動 `.venv/`。
- 都通過才印「sw.py：重建 .venv/（原因）」，`shutil.rmtree(VENV)` 後重新建立。模組檢查和建立 `.venv/` 抽成函式，和新建時共用。
- 測試：和 `test_missing_venv_module_explains_what_to_install` 一樣在單元測試 mock `subprocess.run`，斷言呼叫順序：
  - 有 pip：直接安裝。
  - `ensurepip` 補上：不重建。
  - 補不上：重建。
  - `.venv` 的 Python 是 3.12：重建。
  - 用 `.venv` 的 Python 執行時停下，訊息提到沙箱外執行。
  - 缺 `venv` 模組時停下。
  - 兩種停下都沒有呼叫 `rmtree`。

**J**

- `src/seasoningway/guides/scout.md` 第 2 步、`src/seasoningway/guides/recheck.md` 主 session 第 2 步各加一句：「工具不能指定角色時（例如 Codex 的 `spawn_agent`），派出時在訊息裡寫明照下方「蒐集一個地區」（`recheck` 是「重查做法」「分工」「回報」）做、不寫檔、成果放在回報裡。」
- design.md 第 6 節 subagent 那列改寫並加日期。

**其他**

- 「0.6.0 移除」改成「0.7.0 移除」：`hooks.py` 的註解、`cli.configure_hook` 的說明、design.md 第 3 節 `hook` 那列（寫上第 3 節第 10 點的理由）。
- design.md 改這些條目並加日期：第 3 節 `status`、`save`；第 6 節 `AGENTS.md`、`.claude/settings.json`、`sw.py`、`.githooks/`、subagent 各列。
- `__version__` 升到 `0.5.1`。

### PR 2（`0.6.0`）：F

**Release 附上 `sw.py`**

`.github/workflows/release.yml`：
- 加 `actions/setup-python`（3.13）。
- `python -m pip install .`，再用 `adapter_files(__version__)[LAUNCHER]` 寫出 `sw.py`（UTF-8、LF）。
- `gh release create "$tag" "$archive" sw.py` 一起上傳。

`sw.py` 的內容不帶版本號，任何版本的資料 repo 都能用最新的。已發布的版本不補傳。

**`sw.py` 沒有設定檔時取最新正式版**

`src/seasoningway/templates/adapters/sw.py` 的 `wanted()`：
- 沒有 `SEASONINGWAY_INSTALL`、而且 `seasoningway.toml` **不存在**時，用 `latest()`，不限指令，`init`、`guide`、`--help` 都適用。
- 查不到時，`.venv/` 已經裝了引擎（`ENGINE` 存在）就用它，例如 `init` 中途停下後在沙箱內離線重試；什麼都沒裝才失敗：「找不到 seasoningway.toml，也查不到最新正式版：請確認連得到 github.com，被沙箱擋下時請使用者核准在沙箱外執行」。
- 檔案存在但讀不到 `engine` 時維持現在的行為。
- `init` 寫出的 `sw.py` 和下載的相同，`save` 照現有規則接受。
- 測試：沒有 `seasoningway.toml`、`latest()` 回傳 `None` 時，已裝引擎就照樣執行、沒裝就失敗。

**舊資料 repo 升級不被擋**

0.4.x 的資料 repo 補上 `sw.py`、執行 `python3 sw.py status` 時，未追蹤的 `sw.py` 和 `.venv/`（舊 `.gitignore` 沒有 `/.venv/`）會讓工作區不乾淨，自動升級就停下。

- `status.sync_status` 判斷工作區乾不乾淨時，略過內容等於範本的未追蹤 `sw.py`，以及 `.venv/` 底下的未追蹤檔。
- 略過了未追蹤的 `sw.py` 又要 `pull` 時，先刪掉它再 `pull --ff-only`，結束後 `sw.py` 不在（遠端沒追蹤，或 pull 失敗）就寫回範本內容。遠端已追蹤 `sw.py`（另一台電腦升級並 push 過）時，Git 不會覆蓋未追蹤的檔案，pull 會失敗。
- `upgrade_repo` 會補上 `.gitignore` 的 `/.venv/`，`save` 會收進 `sw.py`。
- 測試：
  - 用現在的引擎 `init` 並保存。
  - 做出舊 repo 的樣子：`git rm sw.py`、從 `.gitignore` 拿掉 `/.venv/`、`engine` 改成 `"0.4.1"`，commit。
  - 放回未追蹤的 `sw.py`，在 `.venv/` 放一個檔。
  - mock `status.editable_install` 回傳 `False`，執行 `status`。
  - 斷言自動升級並保存、`sw.py` 已追蹤、工作區乾淨。
  - 另一個測試：遠端已追蹤 `sw.py` 並升級過，本地是上面的舊 repo 加未追蹤的 `sw.py`。斷言 `status` 快轉同步成功、`sw.py` 已追蹤、工作區乾淨。

**訊息改成 `python3 sw.py`**

拿掉全域安裝後，電腦上沒有 `seasoningway` 指令，叫 agent 執行裸的 `seasoningway <指令>` 會重演 H。

- `common.py` 放一個常數 `python3 sw.py`，`src/seasoningway/` 裡要 agent 執行指令的文字都用它。main（d9cd1d3）上有：
  - 錯誤和提醒：`adapters.py`（`init` 時已有設定檔、`upgrade` 找不到設定檔）、`checks.py`（缺 README）、`cli.py`（`require_current_format`）、`config.py`、`published.py`、`records.py`、`save.py`、`status.py`。
  - 產物的檔頭：`views.py` 寫進 `out/` 的預訂清單、逐日行程和總覽頁，`budget.py` 寫的 `budget.md`。重新產生時就換掉。
  - 說明文字：`src/seasoningway/schemas/config.schema.json`、`src/seasoningway/schemas/budget.schema.json` 的 `description`，`tripmap/place_ids.py` 的 docstring，`src/seasoningway/guides/plan-trip.md`（見下）。
  - `init` 寫進資料 repo 的範本：`src/seasoningway/templates/project/seasoningway.toml`、`src/seasoningway/templates/project/wishlist.md`、`src/seasoningway/templates/trip/README.md`。
  - `migration.py` 把舊旅程 Markdown 裡的 `python3 core/trips.py build`、`seasoningway build` 改寫成 `python3 sw.py render`。
- 不是叫 agent 執行指令的，改成不帶 `seasoningway`：`hooks.py` 的「`hook session-start` 無法完成」、`tripmap/roads.py` 註解裡的「`check` 的個資規則」。
- 已經寫進資料 repo 的舊文字（範本寫出的說明）不改：資料 repo 的 `AGENTS.md` 每次升級都會重寫，寫明引擎一律用 `python3 sw.py` 執行。
- 測試：`src/seasoningway/` 底下所有檔案（程式、`schemas/`、`templates/`、`guides/`）都沒有 `seasoningway <指令>`，指令名取自 `cli.COMMANDS`。

**README**

「建立資料 repo」整節換成：

````markdown
## 建立資料 repo

給被請來用 seasoningway 規劃旅程的 agent，在 workspace 根目錄執行下面三步。`python3` 不能用時改用 `py`，都不能用時用任何 3.13 以上的 Python；被沙箱擋下（沒有網路、`.git` 唯讀）時，請使用者核准在沙箱外執行同一個指令。

1. 沒有 `sw.py` 時下載它。不要 clone 本 repo，也不要用 pip 安裝。
   ```
   python3 -c "import urllib.request as u; u.urlretrieve('https://github.com/tsunderink/seasoningway/releases/latest/download/sw.py', 'sw.py')"
   ```
2. 沒有 `seasoningway.toml` 時執行 `python3 sw.py init`。
3. 執行 `python3 sw.py status`，再照根目錄的 `AGENTS.md` 做。
````

- 刪掉「安裝」一節。
- 「指令」表的 `seasoningway` 一律寫成 `python3 sw.py`，刪掉「在資料 repo 裡把…換成…」那句；`seasoningway --help` 改成 `python3 sw.py --help`。
- 「開發」一節不變。

開頭那句是因為這時還沒有資料 repo 的 `AGENTS.md`，D 和 B 的說明讀不到；Codex 預設沙箱沒網路，最先擋住的就是下載和 `init`。

第 3 步寫出 `status`，是因為舊資料 repo 的 `AGENTS.md` 還叫 agent 執行 `seasoningway status`，而電腦上沒有那個指令。

合併後到 Release 建好的幾分鐘內，`releases/latest` 還是 0.5.1、沒有 `sw.py`，下載會失敗。可以接受，不另外處理。

**`src/seasoningway/guides/plan-trip.md`**

「初始化」第 1 步的 `seasoningway init` 改成 `python3 sw.py init`。

**design.md**

改這些條目並加日期，指向 `../README.md#安裝` 的連結改指 `#建立資料-repo`：
- 第 3 節 `status`：略過 `sw.py` 和 `.venv/`。
- 第 6 節 `sw.py`：沒有設定檔時取最新版、Release 附帶。
- 第 7 節：發版附 `sw.py`；舊資料 repo 下載 `sw.py` 後執行 `status` 升級。
- 第 8 節：連結。

**其他**

- 刪掉這份計劃檔，migration.md 第 8、9 階段的連結改指 design.md。
- `__version__` 升到 `0.6.0`。

## 5. 驗證

- 單元與情境測試照第 4 節。
- `pip install -e .`、`python3 -m unittest discover -s tests` 全部通過；把 proxy 設成連不上的位址再跑一次，只有建真實 `.venv/` 的 `test_fresh_workspace_installs_engine_into_venv_and_saves` 可以失敗。

## 6. 發布 0.6.0 後的實測（使用者做）

每次測試前確認電腦上沒有全域安裝的 `seasoningway`：`python -m pip uninstall -y seasoningway`，以及 `uv tool uninstall seasoningway`。

1. Codex 本機：新的空目錄，貼本 repo 網址，請它規劃。看它是否照 README 三步做，以及 `save` 被沙箱擋下時是否請求核准。
2. Claude Code 本機：同上，先設好 Git 作者。
3. Claude Code 雲端：用一個空的私人 repo 開 session，同上。
4. 兩個工具各開新 session 說「繼續規劃」：看第一個指令是不是 `python3 sw.py status`，以及沒給目的地時是否先問。
5. 使用者的 0.4.x 資料 repo：請 agent 照 README 三步升級。
