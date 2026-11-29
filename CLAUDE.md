@AGENTS.md

## 在 Claude Code 審查 PR

[AGENTS.md「改動流程」](AGENTS.md#改動流程)第 4 步的審查照這個順序做（使用者 2026-11-29 指定）。PR 有改動就從第 1 步重跑：

1. 派 subagent 對 PR 跑 `/code-review`。
2. code-review 過了，在 PR 的分支上跑 `/security-review`（它只看目前分支相對預設分支的改動）。
3. security-review 過了，照 AGENTS.md 第 4 步合併。
