# seasoningway 引擎 repo

本檔供開發引擎的 agent 使用。要以 seasoningway 規劃旅程，改照 [README「給 AI agent」](README.md#給-ai-agent)。

本 repo 公開。使用者的旅程資料在各自的私人資料 repo 或 Claude Code project 資料夾，不在此處。

## 硬性限制

- **旅程資料不進本 repo**：地名組合、日期、預算、預訂、個人偏好，以及從使用者資料 repo 讀到的任何內容。測試只用 `tests/fixtures/` 的虛構資料。
- 不寫入任何人的名字、電話、證件號碼、付款資訊、訂位代號、住址。
- 不 force push `main`。

## 文件

工作項目由使用者指定。依任務讀取對應文件，不必全讀：

| 任務涉及 | 文件 |
|---|---|
| 指令、`status`、`save`、品質關卡、CI 與發布、版本與升級、已否決的方案 | [docs/design.md](docs/design.md) |
| 轉接檔範本、`sw.py`、git hooks、subagent 定義 | [docs/adapters.md](docs/adapters.md) |
| schema、紀錄、引用、過期、個資規則 | [docs/data-spec.md](docs/data-spec.md) |
| 地圖的資料檔、`fetch`、發布 | [docs/tripmap.md](docs/tripmap.md) |
| `tripmap/template.html` 的介面行為 | [docs/tripmap-ui.md](docs/tripmap-ui.md) |
| 旅行手冊（離線 PDF）的資料、排頁與輸出 | [docs/booklet.md](docs/booklet.md) |
| 改動地圖頁介面時參考的蘋果設計指南 | [docs/tripmap-hig.md](docs/tripmap-hig.md) |
| 未排程的候選項目 | [docs/roadmap.md](docs/roadmap.md) |

撰寫規則：

- 只述現況。設計變動時直接改寫對應條目，不留日期、修訂註記或「原本是」；歷史查 `git log`。
- 仍影響後續決策的理由寫在該條；評估後不採用的方案記入 design.md「不採用」。
- 每件事只寫在一處，其他地方以連結指向。`--help`、程式或設定檔可直接查到的內容不重述。
- 讀者是接手的 agent：簡短、精確，使用文件語體。
- 新增文件時在上表加一列；工具專屬的文件改由該工具的入口檔（如 `CLAUDE.md`）指向。

## 改動流程

1. 從最新的 `main` 開分支：`<工具>/<主題>`，例如 `codex/port-schemas`、`claude/review-save`。
2. 改程式要附測試。執行 `pip install -e .`、`python3 -m unittest discover -s tests`，全部通過。
3. commit 訊息用 Conventional Commits，說明用繁體中文：`feat(cli): 實作 render`。範圍用模組名稱（`cli`、`render`、`save`、`schemas`、`tripmap`、`adapters`、`docs` 等）。
4. push 分支，開 PR 到 `main`。開發、審查、合併不分工具：使用者把 PR 交給任一 agent 審查；審查沒有問題且 CI 通過後，由審查的 agent 合併。
5. 行為或設計有變時，在同一個 PR 更新對應文件；完成 roadmap 的項目即從 roadmap 刪除。
6. 發新版：在 PR 裡改 `src/seasoningway/__init__.py` 的 `__version__`（semver）；合併後自動發布（[design.md 第 6 節](docs/design.md#6-引擎-repo-的-ci-與發布)）。

## 語言與環境

- 程式、檔名、識別字用英文；文件、訊息、commit 說明用繁體中文。
- Python 3.13 以上。第三方依賴只有 `jsonschema`；新增依賴前，先在 design.md 記錄理由。
