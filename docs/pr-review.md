# Claude Code 的 PR 審查程序

適用於使用者交付審查 PR 的 Claude Code session，即 [AGENTS.md「改動流程」](../AGENTS.md#改動流程)第 4 步的審查。本程序由使用者指定。被派去執行 `/code-review` 的 subagent 不適用本檔，照收到的訊息執行。

PR 的 head commit 變動、base 改為其他分支，或 PR 說明對 `important` 提出異議時，從第 1 步重跑。

## 1. 程式碼審查

`git fetch origin`，記下 PR 的 head commit，派 subagent 執行 `/code-review <effort> <PR 編號>`。

**effort** 一律寫明（省略會沿用上次輸入的等級）；使用者指定的優先。

- `high`：預設。
- `xhigh`：改到連網或執行外部程式、git、個資檢查、發布流程，例如 `fetch.py`、`tripmap/`、`gitops.py`、`save.py`、`hooks.py`、`pii.py`、`adapters.py`、`templates/adapters/`、`action.yml`、`.github/workflows/`、`__version__`。

**給 subagent 的訊息**：給 effort、PR 編號與記下的 commit；不附自己的結論，不限縮範圍。寫明要它做的事，不假設它讀過本檔：

- 先確認 PR 的 head 是這個 commit。
- 讀 PR 說明：已說明不修的 `nit`、`pre_existing` 不再報；有異議的項目參考證據重新判定。
- skill 未標等級時自行標示：`important`（這個 PR 造成或加重、合併前該修）、`pre_existing`（原本就有）、`nit`。
- 回報結果與審查的 commit；不做第 2、3 步。

**判定**：

- 沒有 `important` 即通過。
- 對 `important` 有異議：把證據寫進 PR 說明；重跑後仍是 `important` 就請使用者決定，並把決定寫進 PR 說明。使用者判定不成立的不計。
- `nit`、`pre_existing`：能順手修就修，不修的在 PR 說明寫原因。要修的一次修完再重跑一輪；該輪又只剩這兩種就不再修；該輪若有 `important`，修完後重新依本節判定。

## 2. 安全審查

第 1 步通過後再 `git fetch origin`，確認記下的 commit 仍是 PR 的 head；本機切到該 commit、工作區乾淨，執行 `/security-review`。它只看相對 `origin/HEAD` 已 commit 的改動；沒有 `origin/HEAD` 時先執行 `git remote set-head origin -a`。

## 3. 合併

第 2 步通過後照 AGENTS.md 第 4 步合併，指定記下的 commit。
