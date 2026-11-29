@AGENTS.md

## 在 Claude Code 審查 PR

[AGENTS.md「改動流程」](AGENTS.md#改動流程)第 4 步的審查，由負責審查的 session 照這個順序做（使用者 2026-11-29 指定）。PR 有改動就從第 1 步重跑：

1. 派 subagent 對 PR 跑 `/code-review <effort> <PR 編號>`，一律寫明 effort：不寫會沿用之前打過的等級，看不出這次是哪一級。平常用 `high`；改到下載或執行外部程式、git 操作、個資檢查、發布流程（`sw.py`、`fetch.py`、`gitops.py`、`save.py`、`hooks.py`、`pii.py`、`.github/workflows/`）時用 `xhigh`；使用者指定時照使用者的。這個 subagent 只回報結果，不做第 2、3 步。沒有 `important` 的 finding 就算過；`nit`、`pre_existing` 能順手修就修，不修的在 PR 寫原因，下一輪告訴 subagent 不要再報。
2. code-review 過了，把本機切到 PR 分支最新的 commit、工作區保持乾淨，再跑 `/security-review`。它只看目前分支相對 `origin/HEAD` 已 commit 的改動；沒有 `origin/HEAD` 時先執行 `git remote set-head origin -a`。
3. security-review 過了，照 AGENTS.md 第 4 步合併，合併時指定審查過的 head commit。
