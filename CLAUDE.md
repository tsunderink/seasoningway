@AGENTS.md

## 在 Claude Code 審查 PR

[AGENTS.md「改動流程」](AGENTS.md#改動流程)第 4 步的審查，由負責審查的 session 照這個順序做（使用者 2026-11-29 指定）。PR 分支最新的 commit 或目標分支變了，或在 PR 說明寫了對 `important` 的異議，就從第 1 步重跑；其他只改 PR 說明的不算：

1. `git fetch origin`，記下 PR 分支在遠端最新的 commit，派 subagent 對 PR 跑 `/code-review <effort> <PR 編號>`。
   - 一律寫明 effort：不寫會沿用之前打過的等級，看不出這次是哪一級。平常用 `high`；改到下載或執行外部程式、git 操作、個資檢查、發布流程時用 `xhigh`，例如 `fetch.py`、`tripmap/`、`gitops.py`、`save.py`、`hooks.py`、`pii.py`、`adapters.py`、`templates/adapters/`（含 `sw.py`）、`action.yml`、`.github/workflows/`、`__version__`；使用者指定時照使用者的。
   - 給 subagent 的訊息只寫 effort、PR 編號和記下的 commit，並請它先確認 PR 最新的 commit 就是這個、讀 PR 說明裡不修或有異議的 finding，最後回報審了哪個 commit；不附自己的結論、不限縮審查範圍。skill 沒標等級時，請 subagent 標成 `important`（這個 PR 造成或變嚴重、合併前該修的問題）、`pre_existing`（原本就有的問題）或 `nit`（小問題）。這個 subagent 只回報結果，不做第 2、3 步。
   - 沒有 `important` 就算過。認為某個 `important` 不成立時，把證據寫在 PR 說明再重跑；仍是 `important` 就請使用者決定，決定寫在 PR 說明。使用者判定不成立、也沒有其他 `important`，就算過。
   - `nit`、`pre_existing` 能順手修就修，不修的在 PR 說明寫原因，下一輪不要再報。只剩這兩種時：沒有要修的就進第 2 步；有就一次修完再重跑一輪，這輪若又只剩這兩種，不再修，寫在 PR 說明就進第 2 步。這輪若有 `important`，修完後重新照這條算。
2. code-review 過了，`git fetch origin`，確認記下的 commit 仍是 PR 分支最新的 commit（不是就從第 1 步重跑），把本機切到這個 commit、工作區保持乾淨，再跑 `/security-review`。它只看目前分支相對 `origin/HEAD` 已 commit 的改動；沒有 `origin/HEAD` 時先執行 `git remote set-head origin -a`。
3. security-review 過了，照 AGENTS.md 第 4 步合併，合併時指定記下的 commit。
