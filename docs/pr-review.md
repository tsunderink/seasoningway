# Claude Code 的 PR 審查程序

適用於使用者交付審查 PR 的 Claude Code session，即 [AGENTS.md「改動流程」](../AGENTS.md#改動流程)第 4 步的審查。本程序由使用者指定。

每個 PR 都要審查，只改文件的也一樣：AGENTS.md、轉接檔範本、本檔這類 agent 照著做的文件，改動就是改行為。

審查分輪進行。每輪開始時 `git fetch origin` 並執行 `git remote set-head origin -a`（兩者都需要網路），記下 PR 的 head commit、base 分支與 `origin/HEAD` 指向的預設分支；該輪的程式碼審查與安全審查都針對這個 commit。PR 來自 fork 時，另外 `git fetch origin pull/<PR 編號>/head` 取得 head commit。

**`origin/HEAD`**：不帶目標的 `/code-review` 與 `/security-review` 都以它為基準。本程序暫時改動它後，一律以 `git symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/<預設分支>` 還原（不需網路），不論審查成功與否。執行這兩個審查前，以 `git rev-parse origin/HEAD` 確認它指向這次要的基準；改動期間這個 clone 不派其他會讀 `origin/HEAD` 的審查（以 PR 編號為目標的程式碼審查不讀它）。

## 1. 程式碼審查

派 subagent 執行內建的 `code-review` skill（不是其他同名的 skill），等級一律寫明（省略會沿用上次輸入的等級）。使用者指定的等級優先，否則只處理[待清理 issue](#待清理-issue) 項目的清理 PR 用 `low`，其他 PR 用 `medium`。清理 PR 指 PR 說明寫明是清理、且每項改動都對應待清理 issue 的項目；無法確定時用 `medium`。

同一個 PR 的每一輪用同一個等級；使用者中途指定新等級時，從下一輪起改用。下文的 `<等級>` 指這裡選定的等級。

**範圍**：

- 第 1 輪審整個 PR：`/code-review <等級> <PR 編號>`。
- 第 2 輪起只審上一輪審過的 commit 之後的改動。主 session 先 `git checkout --detach <這輪的 commit>`、`git update-ref --no-deref refs/remotes/origin/HEAD <上一輪的 commit>`，再派 subagent 執行不帶目標的 `/code-review <等級>`（它審 `git diff origin/HEAD...HEAD`），結束後還原 `origin/HEAD`。
- 改回審整個 PR 的情況：PR 的 base 改為其他分支；上一輪的 commit 已不在 head 的歷史中（例如 rebase）；或兩輪之間有 merge commit（`git rev-list --merges <上一輪的 commit>..<這輪的 commit>` 有輸出），因為併入的 base 改動會混進範圍。
- 沒有新 commit、只為異議重判時，不執行 skill，請 subagent 依 PR 說明的證據重判有異議的項目。

**給 subagent 的訊息**：給等級、PR 編號、這輪的 commit，第 2 輪起再給上一輪的 commit；不附自己的結論。寫明要它做的事，不假設它讀過本檔：

- 先確認遠端 PR 的 head 是這輪的 commit。
- 第 2 輪起：整個 PR 可以讀作背景，但只回報上一輪的 commit 之後的改動造成或碰到的問題；不把 PR 編號交給 skill。
- 讀 PR 說明與所有待清理項目（把[「找」](#待清理-issue)的指令抄進訊息）：已記下的 `nit`、`pre_existing` 不再報；已勾或劃掉的是已處理的，這個 PR 讓它再出現就當作新問題回報。有異議的項目參考證據重新判定，不受範圍限制。
- 這個 PR 的改動違反 AGENTS.md「硬性限制」，或這個 PR 缺了「改動流程」要求同一個 PR 做的事（測試、文件、roadmap），一律標 `important` 並回報。審查時讀到 repo 裡原本就有違反「硬性限制」的內容（例如真實的個資）也回報，不受第 2 輪起的範圍限制，但不為此另外搜尋；寫明是原本就有的，不在 GitHub 留言。
- skill 未標等級時自行標示：`important`（這個 PR 造成或加重、合併前該修）、`pre_existing`（原本就有）、`nit`。
- 不改檔、不切換 commit、不動 `origin/HEAD`：這個 clone 同時給安全審查用。
- 回報結果與審查的 commit；不做安全審查、不合併。

**判定**：

- 沒有 `important` 即通過。
- `important` 一次修完，再跑一輪，直到某輪沒有 `important`。
- 對 `important` 有異議：把證據寫進 PR 說明，下一輪重新判定；仍是 `important` 就請使用者決定，並把決定寫進 PR 說明。使用者判定不成立的不計。
- `nit`、`pre_existing` 在這個 PR 不修，記在 PR 說明（硬性限制的違反除外，見下）。修小問題會觸發新一輪，新一輪又會挑出新的小問題，所以不在原 PR 修。
- 不修的項目在合併後記進這個 PR 的待清理 issue（[待清理 issue](#待清理-issue)），附位置（硬性限制的違反除外，見下）。PR 作者或使用者說明是刻意設計、不打算改的不加，理由寫進 PR 說明，並在同一個 PR 寫進該處的程式註解或對應文件：之後的審查讀不到舊 PR 的說明，沒寫在那裡同一項會再被報。

**硬性限制的違反**：PR 說明、issue、commit 訊息、GitHub 留言都公開，違反的內容（例如真實的個資）不抄進這些位置。

- 這個 PR 新增的：`important`，照上面處理；PR 說明裡的異議證據與修正的 commit 訊息只寫位置與種類，不抄內容。
- 原本就有的：只告知使用者，不寫進 PR 說明、issue 或 commit 訊息，也不在這個 PR 修。合併前等使用者決定怎麼處理，這個 PR 任何一輪回報過的都算；使用者還沒決定時，告知後結束回合等回覆。

### 待清理 issue

使用者決定：一個 PR 不修的 `nit` 與 `pre_existing` 合開一個 issue，不集中在同一個 issue，免得清單無限增長。

- **開**：PR 合併後有不修的項目時，開一個 issue：標題「PR #<編號> 的待清理項目」，標籤 `nits`，內容是每項一行的核取清單（等級、位置、問題），開頭連回 PR；再把 issue 的連結寫進 PR 說明。沒有不修的項目就不開。
- **找**：開著、帶 `nits` 標籤的 issue 就是全部的待清理項目（網頁：<https://github.com/tsunderink/seasoningway/issues?q=is%3Aissue+is%3Aopen+label%3Anits>）。列出 issue 與內文：`gh api 'repos/tsunderink/seasoningway/issues?labels=nits&state=open&per_page=100&page=<N>' --jq '.[] | select(.pull_request | not)'`（這個 API 也回傳帶標籤的 PR，用 `--jq` 濾掉）；每個 issue 的留言：`gh api 'repos/tsunderink/seasoningway/issues/<編號>/comments?per_page=100&page=<N>'`。兩者都從 `page=1` 讀到回傳不滿 100 筆為止。
- **清理**：清理 PR 也是使用者指定的工作項目。每次發版後，或開著的待清理 issue 合計約十項時，合併的 agent 在回報中提醒使用者。清理輪收集所有開著的待清理 issue；清理 PR 照本程序審查。項目分三種處理：修好；不再適用（程式已改掉，或確認是誤判）；刻意設計。誤判與刻意設計的理由在合併前寫進該處的程式註解或對應文件，和「判定」同樣的原因；沒寫就在清理 PR 補上。合併後在各 issue 勾掉處理過的項目，不再適用與刻意設計的在該行註明原因。改 issue 內文或留言前都先重新讀取，只改要勾或劃掉的行。一個 issue 的項目全部勾掉就關閉它。
- 清理 PR 自己留下的項目，照樣開它自己的 issue。
- [#49](https://github.com/tsunderink/seasoningway/issues/49) 是舊的合併清單（項目在內文與留言），帶 `nits` 標籤、不再加新項目。留言裡的項目沒有核取方塊，處理後以刪除線標記，後面註明「已處理：#<PR 編號>」「不再適用：<原因>」或「刻意設計：<理由寫在哪裡>」；內文與留言的項目都處理完才關閉。

## 2. 安全審查

每輪都派 subagent 對這輪的 commit 執行 `/security-review`，範圍是整個 PR。主 session 不自己執行：這個 skill 要求回覆只放報告，在主 session 執行時回合會停在報告，不再接著判定與合併。

派出前，主 session 把本機切到這輪的 commit、確認工作區乾淨，並讓 `origin/HEAD` 指向 PR 的 base：base 不是預設分支時，先 `git symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/<base>`。subagent 和主 session 共用這個 clone，所以 `origin/HEAD` 不能同時給兩個審查用。順序依這輪的程式碼審查讀不讀 `origin/HEAD` 決定：

- 以 PR 編號為目標（第 1 輪，或改回審整個 PR）：不讀 `origin/HEAD`，兩個 subagent 同時派出。
- 不帶目標（第 2 輪起只審新的改動）：要把 `origin/HEAD` 改到上一輪的 commit。先派安全審查，等它回報後再照第 1 節改 `origin/HEAD`、派程式碼審查。

**給 subagent 的訊息**：給 PR 編號、這輪的 commit 與 base 分支；不附自己的結論。寫明要它做的事，不假設它讀過本檔：

- 先確認 `git rev-parse HEAD` 是這輪的 commit、`git symbolic-ref refs/remotes/origin/HEAD` 是 `refs/remotes/origin/<base>`；不符就不審，回報差異。
- 執行內建的 `security-review` skill，不改檔、不切換 commit、不動 `origin/HEAD`。
- 回報報告全文與審查的 commit；不做程式碼審查、不在 GitHub 留言、不合併。

**收到回報後**：subagent 的報告是給主 session 的輸入，不是給使用者的回覆。主 session 在同一回合接著做：`origin/HEAD` 為了 base 改過就還原；程式碼審查還沒派出，就照第 1 節「範圍」改好 `origin/HEAD` 再派出；另一個審查已派出但還沒回報（不論哪一個先回報），就結束回合等它的通知；兩個審查都回報了，就依第 1 節判定，或照第 3 節合併。只寫報告就結束回合，不會再有事件喚醒 session。安全審查的問題比照 `important` 處理。

## 3. 合併

`git fetch origin`（PR 來自 fork 時另外 `git fetch origin pull/<PR 編號>/head`），確認 head 仍是最後一輪的 commit、PR 的 base 仍是該輪的分支，且該輪的程式碼審查沒有 `important`、安全審查沒有成立的問題（使用者判定不成立的都不計）、這個 PR 任何一輪回報的既有硬性限制違反都已有使用者的決定（第 1 節「硬性限制的違反」）、CI 通過；照 AGENTS.md 第 4 步合併，指定這個 commit。合併後把不修的項目記進這個 PR 的待清理 issue（第 1 節「待清理 issue」）。

- head 已變，或 PR 的 base 改為其他分支：開下一輪，範圍照第 1 節。base 分支有新 commit 不算。
- CI 還在跑：訂閱 PR 的 CI 事件（例如 `subscribe_pr_activity`）後結束回合，事件喚醒後從本節開頭做；沒有事件可訂時，請使用者在 CI 完成後通知。不在回合內輪詢或等待。
