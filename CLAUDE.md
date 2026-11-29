@AGENTS.md

## 在 Claude Code 審查 PR

負責審查的 session 照下列順序做 [AGENTS.md「改動流程」](AGENTS.md#改動流程)第 4 步的審查（使用者 2026-11-29 指定）。PR 的 head commit 或 base 分支變了，或在 PR 說明對 `important` 提出異議，就從第 1 步重跑。

1. `git fetch origin`，記下 PR 的 head commit，派 subagent 跑 `/code-review <effort> <PR 編號>`。訊息只給 effort、PR 編號和這個 commit，不附自己的結論、不限縮範圍。
   - effort 一律寫明（不寫會沿用上次打過的等級）：平常 `high`；改到連網或執行外部程式、git、個資檢查、發布流程時 `xhigh`，例如 `fetch.py`、`tripmap/`、`gitops.py`、`save.py`、`hooks.py`、`pii.py`、`adapters.py`、`templates/adapters/`、`action.yml`、`.github/workflows/`、`__version__`；使用者指定的優先。
   - subagent 先確認 PR 的 head 是交代的 commit、讀 PR 說明；skill 沒標等級就自己標 `important`（這個 PR 造成、合併前該修）、`pre_existing`（原本就有）或 `nit`；回報結果和審了哪個 commit，不做第 2、3 步。
   - 沒有 `important` 就算過。對 `important` 有異議：證據寫在 PR 說明後重跑，仍是 `important` 就請使用者決定並寫進 PR 說明，使用者判定不成立的不算。
   - `nit`、`pre_existing` 不修的在 PR 說明寫原因，之後不再報。要修的一次修完再重跑一輪；那輪又只剩這兩種就不再修（修過 `important` 後重新算）。
2. 過了再 `git fetch origin`，確認記下的 commit 仍是 PR 的 head，本機切到這個 commit、工作區乾淨，跑 `/security-review`。它只看相對 `origin/HEAD` 已 commit 的改動；沒有 `origin/HEAD` 先執行 `git remote set-head origin -a`。
3. 過了照 AGENTS.md 第 4 步合併，指定記下的 commit。
