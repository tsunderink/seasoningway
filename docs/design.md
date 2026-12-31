# 架構

本檔描述現況；變更歷史見 `git log`。資料規則見 [data-spec.md](data-spec.md)，轉接檔與啟動器見 [adapters.md](adapters.md)，地圖見 [tripmap.md](tripmap.md)。

## 1. 原則

成品是給使用者看的頁面（地圖、行程、預算）；資料工整是為了頁面可靠。

1. **呈現即關口。** 產生頁面前先驗證，未通過不產出。缺值、異常值明確報錯，不產出看似正常的頁面。錯誤由寫入的 agent 當場修正。
2. **跨 agent 只依賴通用能力：檔案、JSON Schema、shell 指令、git。** 工具專屬功能（hook、skill、subagent）只用於加速，不作為唯一關卡。
3. **與呈現無關的流程由程式處理。** agent 只需遵守：用 `render` 檢視結果，用 `save` 保存。

使用情境：使用者不操作終端機。優先用 Claude Code project：開一個 project，貼上本 repo 網址請 agent 規劃旅程。`init` 像安裝程式：先以選項卡請使用者選擇安裝位置，選之前不建立任何東西；安裝只有「完成」與「沒安裝」兩種結果（使用者決定），project 指示加進 project 設定並確認後才建立資料，取消就什麼都不建立。各步驟由 `init` 與 `init --preview` 的輸出交代 agent。project 指示只寫資料讀寫：含「主對話該怎麼轉達」的規則時，主對話代加會被平台擋下，這類偏好改在安裝完成後另給一則可選的複製訊息。換安裝位置視為重新安裝，舊資料不搬移也不刪除，由 agent 告知位置；之後在同一 project 開新對話接續。沒有 project 時，用使用者的私人 GitHub repository（`init --repo`，或以該 repo 開雲端 agent session），之後從同一 repo 開新 session 接續。每個 session 都是新容器，因此資料 repo 只依賴 `AGENTS.md`、`sw.py` 與 git hooks 運作：不預先安裝引擎，不設定雲端環境的設定腳本，不啟用工具的進階開關。

## 2. 兩個 repo

| | 引擎 repo（本 repo） | 資料 repo |
|---|---|---|
| 公開性 | 公開 | 私人，每位使用者一個 |
| 內容 | Python 套件 `seasoningway`、資料 repo CI 用的 GitHub Action（`action.yml`） | 旅程資料、偏好、設定，以及引擎產生的轉接檔 |
| 修改方式 | 分支、PR、CI | 只用 `save`，依 `git.mode` 保存 |
| 版本 | git tag `vX.Y.Z` | `seasoningway.toml` 的 `engine` 指定引擎版本 |

資料 repo 的目錄：

```
seasoningway.toml      設定：engine、format、git.mode、budget.default_currency、people.roles、publish.target
wishlist.md            尚未成行的想法
profile/               偏好（preferences.md）、心得（lessons.md）
trips/<旅程代號>/      README.md、budget.json、bookings.json、itinerary.json、places/、research/、map/、booklet/、cache/、published.json
out/                   render 的產物（.gitignore）
.venv/                 sw.py 安裝的引擎（.gitignore）
AGENTS.md 等轉接檔     由 init、upgrade 產生（adapters.md）
```

### 資料存放

存放方式只在 `init` 決定，之後由資料 repo 的 `origin` 判斷：指向 project 資料夾的 `data.git` 就是 project 模式，其他都是 repo 模式。不加設定鍵；`status`、`save`、`check` 不偵測環境、不切換模式。repo 模式（GitHub 資料 repo、`init --here` 的本機資料）的行為與提示不受 project 模式影響。

| `init` 時的環境 | 結果 |
|---|---|
| 有 project 資料夾 `/mnt/project-files/`，裡面已有 `seasoningway/data.git` | 不建立，指向資料夾裡的 `sw.py status`；project 指示改用 GitHub repository 時（換過位置），那份是舊資料、不用。換回 project 資料夾時，`--project --preview` 沿用這份資料：印出 project 指示與加入步驟，確認後執行資料夾的 `sw.py status`，不重建。要問換到哪裡時附第二張卡，最後一個選項是「維持原位置」（照常規劃），不是「取消安裝」 |
| 有 project 資料夾，沒有 `data.git` | 不建立，印出選項卡的步驟（使用者決定：像安裝程式）。每張卡的附帶訊息、問題、選項與說明由引擎給定，agent 照抄；第一張問要不要安裝（「安裝」「不安裝」），第二張問安裝位置（「Project」推薦，`--project`；「GitHub repository」，`--repo`；「取消安裝」）。選了位置後執行 `--preview`：只檢查並印出 project 指示與步驟——原文先交給主對話，再發第三張卡問是否同意新增 project 指示（兩種安裝位置共用同一段字眼）（「同意」「不同意，重新選擇安裝位置」）。實測主對話沒有使用者對 project 指示本身的同意時不寫入或被擋，所以第三張卡直接問這件事。主對話等寫入工具回傳後貼回含確認行的那一行才算確認（實測曾在寫入前就回報完成），被擋時在主對話給複製訊息（手機版沒有 Project settings 的欄位）；確認後才執行建立資料的指令。給使用者看的字眼（使用者決定）：Project 大寫、產品名 Seasoningway、中文用全形標點。目前目錄是有 `origin` 的 Git repo 或指定 `--root` 時停下，由 agent 選 `--project`（預設）或 `--here` |
| 沒有 project 資料夾，目前目錄是有 `origin` 的 Git repo | 照舊在目前目錄建立（repo 模式） |
| 都沒有 | 不建立，印出前兩張選項卡的步驟，安裝位置只有「GitHub repository」（推薦）與「取消安裝」；`--here` 才在目前目錄建立只存在本機的資料 |

`--project` 的 `data.git` 先建在暫存名稱再改名，兩個對話同時建立時晚的一方停下。`--repo <網址>` 只接受 https、http、ssh、file 網址、scp 寫法與本機路徑（相對路徑照目前目錄解讀），帳號欄只接受 ssh 的 `git`；把 repo clone 到 `~/<repo 名稱>/`（和 project 的 clone 同名時加 `-repo`；只接受空目錄，可以有 `.venv/`；已是同一個網址的資料 repo 時沿用），預設分支（遠端沒回傳時以 HEAD 的 commit 對照分支推出）是 `main` 或 repo 是空的時 `git.mode = "main"`，否則 `branch`；保存並推送第一個 commit。讀不到 repo 或建立失敗時清掉 clone 的內容，請 agent 重新發第二張卡（安裝位置）；網址含帳號或 token 時拒絕。repo 已有 `seasoningway.toml` 時不重建。在 project 裡時，`--repo <網址> --preview` 先檢查讀得到 repo，再印出 repo 版的 project 指示（`templates/project-instructions-repo.md`）；project 資料夾已有 `data.git` 時先說明舊資料留在那裡。`--preview` 先做建立前的檢查（`--project` 與建立時相同；`--repo` 檢查網址、clone 位置、Git 作者並確認讀得到 repo，預設分支到建立時才檢查），減少確認加入後建立失敗；`--repo --preview` 只在 project 裡可用。在 project 裡 `init --repo` 建立後也印出 project 指示，供還沒加入時補上。

目前目錄已有 `seasoningway.toml` 時不判斷環境，照舊重寫轉接檔。

project 模式：

- project 資料夾是 Claude Code project 每個對話的容器都掛載的同一份目錄（rclone FUSE，後寫者勝、寫入有數秒延遲、沒有 symlink 與執行權限）。`seasoningway/data.git` 是 bare repo，當作 `origin`；`seasoningway/sw.py` 是啟動器的複本，`init` 與 `upgrade` 更新它。
- 工作用的 clone 在容器的 `~/seasoningway-data/`，`git.mode = "main"`。工作區留在容器的磁碟：git 在 FUSE 上直接當工作區會受延遲與後寫者勝影響。
- 資料夾的擁有者與容器使用者不同，Git 要求 `data.git` 列在全域 `safe.directory`（`-c` 無效）。`sw.py`、`save`、`status` 用到它之前，只把這一個路徑加進去；`init --project` 建立 `data.git` 用的暫存路徑暫時加入，建好或失敗後移除。
- 在 project 裡的 `init` 建 bare repo 時設 `core.logAllRefUpdates = true`（分支移動留紀錄，可救回）與 `gc.auto = 0`（避免兩個對話同時改寫 `packed-refs`），接著保存並推送第一個 commit，印出 project 指示（`templates/project-instructions.md`）。clone 的位置只接受空目錄（可以有 `.venv/`）；第一次推送前失敗時刪除這次建的 `data.git`（以寫進它設定的代碼辨認，另一個對話同時建的不動）、這次才寫入的資料夾 `sw.py` 與 clone 的內容，可以直接重新執行。
- 兩個對話同時 push 時，資料夾後寫者勝，`main` 可能指向對方的 commit 而少了自己的；物件以雜湊命名，不會損壞。因此每個 clone 第一次 push 時取隨機名稱，記在本機設定 `seasoningway.session`，之後每次 push 以 `--atomic` 同時更新 `main` 與只有自己會寫的 `sessions/<名稱>`，兩者一起成功或一起失敗。`save` 與 `status` 抓取遠端後，把還沒進 `main` 的 `sessions/*` 逐一合併，衝突照 `save` 的規則停在衝突處。`status` 在本地合併完才判斷自動升級；合併出的 commit 沒有由升級的保存推出去時，工作區乾淨就執行 `save` 驗證並推送。`status` 以 `--force-with-lease` 刪除已進 `main`、最後 commit 超過 7 天的 `sessions/*`，抓取後又有新 push 的留著。被蓋掉的 commit 在下一次 `status` 或 `save` 前不在 `main` 上，但不會遺失。
- `origin` 指向 project 資料夾、資料夾卻不存在（在 project 外開的對話）時，`status`、`save` 拒絕並說明。
- 分享頁與資料分開：要分享時，有發布 artifact 的工具就發布 `render` 的產物（[tripmap.md](tripmap.md)），沒有就告知使用者不能分享。

引擎的程式結構（`src/seasoningway/`）：

| 模組 | 職責 |
|---|---|
| `cli.py` | 指令宣告（`COMMANDS`）、根目錄解析 |
| `common.py`、`config.py` | 路徑常數、`Problem`；讀 `seasoningway.toml`、資料格式版本 `FORMAT` |
| `status.py`、`save.py`、`gitops.py` | `status`、`save`、git 操作 |
| `storage.py` | project 資料夾的路徑、`init` 的環境判斷、project 指示 |
| `checks.py`、`records.py`、`trips.py`、`pii.py` | 驗證流程、紀錄與 schema、旅程 README、個資掃描 |
| `budget.py`、`views.py`、`render.py`、`published.py` | 預算、Markdown 視圖、輸出 `out/`、發布紀錄 |
| `project.py`、`migration.py` | `new`、`migrate` 與各版升級步驟 |
| `adapters.py`、`hooks.py`、`guides.py` | `init`、`upgrade`、轉接檔；git hooks；`guide` |
| `fetch.py`、`tripmap/` | `fetch`；地圖頁 |
| `booklet/` | `booklet`；旅行手冊 PDF（[booklet.md](booklet.md)） |
| `files.py` | 原子寫入與失敗還原（`write_text`、`replace_paths`）；寫入資料、產物、快取、轉接檔時使用 |
| `schemas/`、`guides/`、`templates/` | 隨套件發布的 schema、流程說明、範本 |

- 套件以 `importlib.resources` 讀取 schema、範本與地圖資源；新增資源類型時更新 `pyproject.toml` 的 package data。
- 資料與產物一律 UTF-8；產生的檔案一律 LF，使 Windows 與 Linux 的結果可直接比對。
- 提及引擎指令一律寫成 `python3 sw.py <指令>`（`common.RUN`）；使用者的電腦沒有全域的 `seasoningway` 指令，`tests/test_cli.py` 檢查套件內的檔案與所有文件。

## 3. 指令

每個指令在 `cli.COMMANDS` 宣告一次：參數、處理函式、所需的資料 repo（`Needs`）。`cli.main` 統一解析根目錄並檢查資料格式：`--root`，未指定時從目前目錄往上找 `seasoningway.toml`。參數見 `python3 sw.py <指令> --help`。

| 指令 | 行為 |
|---|---|
| `status` | 開場用。工作區乾淨時快轉同步（`git.mode` 為 `main`、`branch`；project 模式另併回 `sessions/*`），否則只提醒；`save` 會拒絕的同步目標（例如 `branch` 模式沒有 upstream、upstream 是本機分支）也只提醒，不同步、不自動升級；啟用 git hooks；視情況自動升級（第 7 節）；沒有 Git 作者時提醒。接著列出進行中的旅程、下一步與 `check` 的結果 |
| `check` | 只驗證：設定、轉接檔（[adapters.md](adapters.md#比對)）、schema、領域規則、引用、連結、過期、卡片文字、個資、衝突標記、發布狀態。問題（✗）使結束碼為 1，提醒（⚠️）不影響 |
| `render [旅程]` | 驗證（同 `check`），通過才產生 `out/<旅程>/`；未指定旅程時另產生 `out/index.md`。未通過則逐項列出問題，保留既有產物 |
| `save [-m 說明]` | 驗證、commit、同步，見下 |
| `save --check` | 唯讀。回報未通過的驗證、未保存的改動、未 push 的 commit、缺少的 Git 作者 |
| `fetch <旅程> <種類>` | 取得需連網的資料並寫入 `cache/`，種類見 [tripmap.md](tripmap.md#指令) |
| `photos <旅程>` | 把地圖頁的照片縮成 WebP，見 [tripmap.md](tripmap.md#指令) |
| `booklet <旅程>` | 驗證（同 `check`）後把 `booklet/` 的頁面印成旅行手冊 PDF 並檢查版面，寫到 `out/<旅程>/booklet/`，見 [booklet.md](booklet.md#指令) |
| `new <旅程代號>` | 從範本建立旅程 |
| `budget <旅程>` | 計算並印出預算合計；預算頁由 `render` 產生 |
| `published <旅程> <版本>` | 發布後記錄來源與快取的雜湊，首次加 `--slug` |
| `migrate` | 將資料升級到這版引擎的格式（第 7 節） |
| `guide <主題>` | 印出規劃流程說明（`guides/`）；不需要資料 repo |
| `init` | 依環境建立資料 repo（[資料存放](#資料存放)）。`--project` 建在 project 資料夾，`--repo <網址>` 建在使用者的 GitHub repository，`--here` 建在目前目錄；`--preview` 只檢查並印出 project 指示與加入步驟。在引擎原始碼內（含子目錄）拒絕在目前目錄建立；目錄下有引擎的 clone 時提醒刪除。已有 `seasoningway.toml` 時補上缺的檔案並更新轉接檔，告知已安裝、改執行 `status`，不問是否覆蓋；經 `sw.py` 執行時見 [adapters.md](adapters.md#swpy)，要補檔時用 `init --here` |
| `upgrade` | 換引擎版本後重寫轉接檔、更新 `engine`、執行 `migrate`；不保存 |
| `hook git <事件>` | 供 git hooks 呼叫。`pre-commit`：拒絕 `out/` 的產物，對索引快照執行 `check`；`pre-push`：掃描待推送 commit 新增的行與訊息中的個資 |

`fetch basemap` 缺套件時自動安裝準備底圖的 Python 套件（`pmtiles`、`numpy` 等；清單見 `fetch.BASEMAP_PYTHON`），不列為引擎的依賴：只有準備底圖用到，`numpy`、`shapely` 這類編譯套件列為依賴會讓每個 session 安裝引擎都變慢。使用者不操作終端機（第 1 節），所以由引擎代裝，不請使用者自己裝；裝不了時引擎請 agent 告訴使用者這頁沒有底圖和原因。`photos` 缺 Pillow 時同樣自動安裝，不列為依賴：只有縮照片用到；縮不了時頁面照用原檔，只是較耗流量。`booklet` 的套件（`build.PYTHON`）也一樣：Pillow、numpy、scipy 畫水彩和地圖，`mapbox-vector-tile` 讀底圖，pypdf 把放大排版的 PDF 縮回原尺寸，pypdfium2 把 PDF 轉成檢查用的圖。

### `save`

1. 驗證；未通過即停止並列出問題。`-m` 的說明含疑似個資時拒絕。
2. 檢查 Git 作者；未設定即停止，請使用者決定名字和 email，agent 不代填。此時尚未暫存檔案，也尚未接續進行中的 rebase、merge，不會停在半途。
3. 加入已追蹤檔案的改動，以及資料路徑（`common.DATA_DIRS`、`DATA_FILES`）內的新檔；`init`、`upgrade` 新增且內容與範本相同的轉接檔和 Git 設定檔也接受（[adapters.md](adapters.md#比對)）。其他新檔列出後停止，由 agent 移走或加入 `.gitignore`。
4. commit 訊息由程式產生（旅程、檔案種類），`-m` 附加一句說明。
5. 依 `git.mode` 同步。`main`：`pull --rebase` 後 push，本地有未 push 的 merge 時改用 `--no-rebase`；project 模式在 pull 後合併還沒進 `main` 的 `sessions/*`，以 `--atomic` 同時推送 `main` 與自己的 `sessions/<名稱>`；`branch`：push 到目前分支的 upstream（沒有 upstream、upstream 是本機分支時拒絕）；`local`：只 commit。
6. 衝突時停在衝突處，列出衝突檔案，結束碼非 0。agent 整合後再執行 `save` 即接續完成；程式不自動擇一。
7. 網路錯誤退避重試 4 次。不 force push。

## 4. 產物與快取

| 種類 | 例子 | 位置 | commit |
|---|---|---|---|
| 來源 | 紀錄、筆記、設定 | `trips/`、`profile/` | 是 |
| 快取（需連網取得，重抓結果未必相同） | 路線、底圖、地點 ID | `trips/<旅程>/cache/`，由 `fetch` 寫入 | 是，視同資料 |
| 產物（可由前兩者重算） | 預算表、行程表、預訂表、總覽、地圖頁、手冊 | `out/` | 否 |

`out/<旅程>/` 放單趟產物，地圖與相鄰資源在其中的 `map/`。`published.json` 記錄該旅程來源與快取的 SHA-256，`check` 據此提醒尚未重新發布的改動（`publish.target = "artifact"` 時）。`migrate` 為缺少 `inputs` 的 `published.json` 補上空的 `inputs`，保留 slug 與版本：下次執行 `published` 才建立基準，在此之前 `check` 對這份紀錄提醒尚未重新發布。

## 5. 品質關卡

依序由前到後：

1. **schema**：盡量嚴格（列舉、格式、必填、不允許未定義欄位）。文字的長度與寫法不放進 schema，由 `check` 提醒（[data-spec.md](data-spec.md#3-紀錄)「卡片文字」）：`migrate` 改寫不了句子，放進 schema 會讓升級後的資料無法保存。每個 JSON 以 `$schema` 指向引擎 repo 公開的 schema，任何 agent 都能自行驗證；本機驗證用安裝版本隨附的 schema。
2. **寫入後**：寫檔的 agent 執行 `check` 並自行修正；讀網頁的 subagent 的成果也由主 session 寫入與檢查（[adapters.md](adapters.md#subagent)）。
3. **`render`、`save`、git hooks**：驗證未通過即不產出、不保存、不 commit。對任何 agent 都成立。
4. **截圖檢查**：以無頭瀏覽器在手機、平板、桌面尺寸檢視頁面，並以 Impeccable 掃描版面（`guide check-page`）。掃描的發現要對照截圖判斷，不擋 `render`、`save`。
5. **CI**：資料 repo 以 `action.yml` 執行 `check`。最後防線，不是主要關卡。

個資掃描點：`check`（全部檔案）、`save -m` 的說明、`pre-push`（新增的行與 commit 訊息）。規則見 [data-spec.md](data-spec.md#6-個資)。

## 6. 引擎 repo 的 CI 與發布

- `ci.yml`（PR 與 `main`）：驗證 Release 安裝包可安裝、執行單元測試（含地圖頁瀏覽器測試）、以 `action.yml` 檢查 `tests/fixtures/demo`。
- `release.yml`：`main` 的 CI 通過後，`__version__` 對應的標籤尚未發布時，建立標籤與 GitHub Release，附上安裝包 `seasoningway.zip` 與 `sw.py`。已發布的版本不補傳檔案。

## 7. 版本與升級

- 引擎版本的改法見 [AGENTS.md「改動流程」](../AGENTS.md#改動流程)的「發新版」。`0.x` 期間資料格式可變，每次變動必須附 `migrate` 步驟。
- 資料格式以 `format` 記錄。改紀錄 schema 或旅程 README 的欄位時：遞增 `config.FORMAT`，在 `project.MIGRATIONS` 新增自前一版升級的步驟，以虛構資料測試。`migrate` 支援自第 `project.OLDEST` 版起升級。
- 資料 repo 的 `seasoningway.toml` 記 `engine = "X.Y.Z"`。`upgrade` 同步更新它、CI 的 `uses:` 版本與轉接檔。
- 安裝的引擎與 `engine` 的 major.minor 不同時：`status` 提醒，`save` 拒絕保存，避免以錯誤格式寫入。
- 自動升級：安裝的引擎是已發布版本（非可編輯安裝）且比 `engine` 新時，`status` 在快轉同步後執行 `upgrade` 與 `save`。工作區不乾淨、設定有格式以外的問題或沒有 Git 作者時不升級，只提醒。`upgrade` 停下（例如轉接檔路徑上有自訂檔案）時提醒升級沒有完成，照常列出旅程。`sw.py` 在 `status` 時安裝最新正式版（[adapters.md](adapters.md#swpy)），因此以 `python3 sw.py status` 開場即可跟上新版。

舊資料 repo：

| 狀態 | 處理 |
|---|---|
| `engine` 為 0.4.x：沒有 `sw.py`，留有呼叫全域 `seasoningway` 的 Claude、Codex hooks | 照 [README「給 AI agent」](../README.md#給-ai-agent)執行即升級（`sw.py init` 在已安裝的目錄改指向 `status`）。`status` 判斷工作區是否乾淨時略過內容等於範本的未追蹤 `sw.py` 與 `.venv/` 下的未追蹤檔；遠端已追蹤 `sw.py` 時，`git fetch` 後先移開這個未追蹤的 `sw.py` 再快轉（Git 不覆蓋未追蹤的同名檔），快轉失敗就寫回。`upgrade` 刪除舊 hooks。全域安裝為 0.7.0 以後時，舊 hooks 以結束碼 2 失敗、Claude 的編輯被擋下，升級後解除 |
| `sw.py` 為 0.5.0–0.6.0 的版本，且環境的代理阻擋 GitHub 頁面 | 該版查不到最新正式版，不會自動升級。執行一次 `SEASONINGWAY_INSTALL=https://github.com/tsunderink/seasoningway/releases/download/v<版本>/seasoningway.zip python3 sw.py status`，`<版本>` 填 0.7.0 以後的版本；升級後 `sw.py` 換成新版 |

## 8. 不採用

| 方案 | 理由 |
|---|---|
| README「給 AI agent」寫 Windows 與沙箱的備案（`py`、Python 下載、核准在沙箱外執行） | 使用者決定：README 保持精簡；`curl` 或 `python3` 不能用、被沙箱擋下時由 agent 自行處理。安裝後的備案寫在資料 repo 的 `AGENTS.md` |
| MCP 伺服器 | 各工具設定格式不同，需多跑一個伺服器，agent 仍可繞過它直接寫檔。出現沒有 shell 的 agent 時再評估，且只包 `check` 與 `save` |
| 整個引擎做成 skill；全域 skill 或 plugin | 不保證載入，需先安裝，版本難以管理，或只限單一工具。skill 只作入口 |
| 安裝 Impeccable 的 skill 與自動檢查 hook，或放進 CI、每次 `render` 都掃 | 只用它的掃描程式，在檢查頁面時執行。skill 的設計指引以英文網頁為準，hook 會改使用者的 Claude Code 設定；規則含風格意見（例如左側色條），當成關卡會擋下刻意的設計 |
| 產生 Claude、Codex 的 hooks | 屬工具的進階開關，使用情境（第 1 節）不依賴它；例如 Codex 的 hooks 內容一變即被靜默停用。改由 `AGENTS.md` 的指示與 git hooks 把關 |
| 模板 repo | 不產生 hooks 後，主要好處只剩不必 clone；貼網址的流程已足夠 |
| 模板加合併上游、submodule | 前者（含 graft 歷史）是舊引擎已淘汰的流程，由 `sw.py` 與自動升級取代；後者因 `.claude/` 必須在根目錄，放不進 submodule |
| 產物 commit 進 repo | 產物可重算；commit 後需維護產物清單與「是否最新」的檢查 |
| 資料放在資料庫或服務後面 | 需帳號、密鑰與網路，個資交給第三方，失去 git 的歷史、差異與合併；資料庫檔案放進 git 則無法比對與合併。「檔案即事實來源」加 JSON Schema 是版本控制內容的通用做法 |
| 以 JSONL 存放、每次載入記憶體中的 SQLite 驗證 | 載入層須自行實作，且做法少見；改用通用的 JSON Schema |
| 自製 JSON Schema 驗證器以移除 `jsonschema` | 使用者決定：自製會增加維護複雜度 |
| 依賴預先打包進 Release | `jsonschema` 依賴的 `rpds-py` 是編譯套件，需為每種作業系統與 Python 版本各打一包 |
| `init` 偵測全域安裝並提醒 | 要提醒的情況是以殘留的全域安裝執行 `init`，而殘留的版本早於這段偵測，無從提醒；建立資料 repo 的流程以 `sw.py` 執行，不用全域安裝。這樣建出的資料 repo，在首次 `save` 後的 `status` 會自動升級 |
| README 列出各種起始狀態的做法 | 使用者決定：過長降低遵從性，只留三步 |
| 旅程資料存進 artifact 資料庫（不用 git） | 失去 git 的歷史、差異、合併與 git hooks 關卡；只剩 `render` 能把關。資料庫是後寫者勝、沒有內容歷史 |
| 把 git 存進 artifact（bundle、isomorphic-git） | 每個 session 都要讓整份歷史以 base64 經過 agent 的 context，仍無法恢復 git hooks 關卡 |
| 備份、匯出、GitHub 第二遠端 | 使用者決定不要 |
| push 後重讀遠端確認 commit 還在 | 每個容器的資料夾有自己的快取，寫完重讀多半讀到自己剛寫的版本，檢查永遠通過；等多久才夠沒有保證。改用 `sessions/*` |
| 把 project 外做的工作事後併入 | 沒有可靠的識別方式；`init` 在沒有資料夾也沒有 `origin` 時不建立、只印出發安裝選項卡（要不要安裝、裝在哪裡）的步驟，在 project 外討論的內容整理成文字貼進 project 的對話 |
| 底圖預先畫成圖片（例如給不支援 WebGL 的裝置） | 無頭 Chromium 畫一趟要十幾分鐘到一小時以上，檔數逼近一版 512 個的上限，深色要另外換色；看不到向量底圖的只有沒更新系統的很舊裝置（約 2021 年以前），它們仍看得到預覽圖、界線、地名和景點。使用者決定只留向量 |
| 離線行程用單一 HTML 檔 | iPhone 的「檔案」預覽不執行程式，能不能用 Safari 打開本機的 HTML 沒有 Apple 文件可以確認；PDF 在「檔案」與「書籍」直接打開 |
| 手冊由程式自動排版（量文字高度後分欄、分頁） | 使用者看過，版面像作業，不像旅遊雜誌：主從、留白、照片和字的搭配要逐頁判斷。改由 agent 用固定的元件逐頁排，程式負責字級、地圖、檢查 |
| 手冊固定頁數或設頁數上限 | 使用者決定由內容決定頁數：東西多的地方擠在一頁不好讀 |
| 手冊的 PDF 用 Playwright 或 Python 的 PDF 套件產生 | Playwright 只多一層相依，Chromium 的 `--print-to-pdf` 就夠；Python 套件的中文斷行、字型子集與版面能力不足，或需要系統函式庫 |
| 地圖頁整個改用 MapLibre（不用 Leaflet） | 圖釘、路線、地名避讓、拖曳排行程都建在 Leaflet 上，重寫風險大；MapLibre 只當 Leaflet 的一個底圖圖層 |
| 向量圖磚切成很多小檔 | 一趟約 250 個檔，逼近一版 512 個的上限；claude.ai 支援 HTTP Range，合成一個檔只讀需要的部分 |
| 山影在頁面上用地形資料即時算 | 下載量約是預先算好的半透明圖磚的 2.5 倍，打開也較慢 |
| 底圖的字（地名、路名）由 MapLibre 畫 | 要另外下載字形檔，且地名要和景點、圖釘避讓，由頁面另外畫（[tripmap-ui.md](tripmap-ui.md)「地名」） |
| 地圖頁的 `overflow-wrap: anywhere` 只套在個別容器 | 新增的卡片或欄位漏套時，長網址又會把頁面撐寬；套在 `body` 也不會讓英文名稱無故從字中間斷開（[tripmap-ui.md「整體」](tripmap-ui.md#整體)） |
