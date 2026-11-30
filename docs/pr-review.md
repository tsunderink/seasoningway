# Claude Code 的 PR 審查程序

適用於使用者交付審查 PR 的 Claude Code session，即 [AGENTS.md「改動流程」](../AGENTS.md#改動流程)第 4 步的審查。本程序由使用者指定。

每個 PR 都要審查，只改文件的也一樣：AGENTS.md、轉接檔範本、本檔這類 agent 照著做的文件，改動就是改行為。

審查分輪進行。每輪開始時 `git fetch origin`，記下 PR 的 head commit；該輪的程式碼審查與安全審查都針對這個 commit。

## 1. 程式碼審查

派 subagent 執行內建的 `code-review` skill（不是其他同名的 skill），等級一律寫明 `high`（省略會沿用上次輸入的等級）；使用者指定的等級優先。

**範圍**：

- 第 1 輪審整個 PR：`/code-review high <PR 編號>`。
- 第 2 輪起只審上一輪審過的 commit 之後的改動：主 session 先 `git checkout --detach <這輪的 commit>`、`git reset --soft <上一輪的 commit>`，讓這些改動成為工作區的 diff，subagent 執行不帶目標的 `/code-review high`；回報後主 session 以 `git reset --soft <這輪的 commit>` 還原。整個 PR 仍是背景，subagent 可以讀，但只回報這次改動造成或碰到的問題。
- PR 的 base 改為其他分支，或上一輪的 commit 已不在 head 的歷史中（例如 rebase），改回審整個 PR。

**給 subagent 的訊息**：給等級、PR 編號、這輪的 commit，第 2 輪起再給上一輪的 commit；不附自己的結論。寫明要它做的事，不假設它讀過本檔：

- 先確認 PR 的 head 是這輪的 commit。
- 讀 PR 說明：已說明不修的 `nit`、`pre_existing` 不再報；有異議的項目參考證據重新判定，不受範圍限制。
- skill 未標等級時自行標示：`important`（這個 PR 造成或加重、合併前該修）、`pre_existing`（原本就有）、`nit`。
- 回報結果與審查的 commit；不做安全審查、不合併。

**判定**：

- 沒有 `important` 即通過。
- 對 `important` 有異議：把證據寫進 PR 說明，下一輪重新判定；仍是 `important` 就請使用者決定，並把決定寫進 PR 說明。使用者判定不成立的不計。
- `nit`、`pre_existing`：能順手修就修，不修的在 PR 說明寫原因。要修的和 `important` 一次修完，再跑一輪；該輪只剩 `nit`、`pre_existing` 就不再修。

## 2. 安全審查

第 1 輪和程式碼審查同時進行。本機切到這輪的 commit、工作區乾淨，執行 `/security-review`。它只看相對 `origin/HEAD` 已 commit 的改動；沒有 `origin/HEAD` 時先執行 `git remote set-head origin -a`。第 2 輪起的程式碼審查要改動工作區，安全審查在派 subagent 前跑完，或等它回報並還原後再跑。

## 3. 合併

`git fetch origin`，確認 head 仍是最後一輪的 commit，且該輪程式碼審查通過、安全審查沒有問題、CI 通過；照 AGENTS.md 第 4 步合併，指定這個 commit。head 已變就再跑一輪。
