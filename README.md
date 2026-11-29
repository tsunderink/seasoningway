# seasoningway

讓 AI agent 規劃旅程的引擎。名字取 season（依季節走的旅程）和 seasoning（替旅程調味）的雙關。

旅程資料放在你自己的私人 repo（資料 repo），由任何會讀檔、會跑指令的 AI agent（Claude Code、Codex 或其他）規劃。seasoningway 負責驗證資料、產生頁面、保存到 git，讓不同的 agent 交出同樣工整的成果。

## 建立資料 repo

寫給被請來「用 seasoningway 規劃旅程」的 agent。資料 repo 的根目錄就是使用者為這個 session 開的 workspace 根目錄，通常是使用者自己的私人 repo；shell 在子目錄時先回到根目錄。

**不要 clone 本 repo。** 引擎是套件，安裝就能用；clone 下來的 `AGENTS.md` 是寫給開發引擎的 agent 看的。已經 clone 到子目錄時，刪掉那個目錄，回到 workspace 根目錄。

| 根目錄的狀態 | 做法 |
|---|---|
| 有 `seasoningway.toml` | 讀根目錄的 `AGENTS.md`，照它開場（`python3 sw.py status`）後接續規劃。 |
| 空的，或有檔案但沒有 `seasoningway.toml` | 照[安裝](#安裝)裝好套件，在根目錄執行 `seasoningway init`。既有的檔案會保留；已有同名的轉接檔（例如自己寫的 `AGENTS.md`）時，`init` 會請你先備份。 |

`init` 之後：

1. 讀剛產生的 `AGENTS.md`。之後一律用 `python3 sw.py <指令>` 執行引擎，`sw.py` 會自己把對應的版本裝進 `.venv/`。
2. 執行 `python3 sw.py guide plan-trip`，照著開始規劃。
3. 這個 session 結束前執行 `python3 sw.py save`，把資料 repo 保存下來。之後從同一個 repo 開新 session 接續。

新版引擎發布後，下次用 `python3 sw.py status` 開場時，`sw.py` 會裝上最新版，接著自動升級並保存（[設計第 7 節](docs/design.md#7-版本)）。也可以手動執行 `python3 sw.py upgrade` 和 `python3 sw.py save`。

## 安裝

需要 Python 3.13 以上。安裝或更新到最新的 GitHub 正式發布版：

```bash
pip install --upgrade "https://github.com/tsunderink/seasoningway/releases/latest/download/seasoningway.zip"
```

需要指定版本時，使用完整的 Git 標籤，例如 `v0.4.0`：

```bash
pip install "git+https://github.com/tsunderink/seasoningway@v0.4.0"
```

## 指令

在資料 repo 裡把 `seasoningway` 換成 `python3 sw.py`，效果相同。

| 指令 | 做什麼 |
|---|---|
| `seasoningway status` | 開場：列出旅程、下一步和要處理的問題 |
| `seasoningway render [旅程]` | 驗證資料，再將頁面寫到 `out/` |
| `seasoningway save` | 驗證、commit、同步 |
| `seasoningway save --check` | 只讀檢查驗證、工作區與推送狀態 |
| `seasoningway fetch <旅程> <種類>` | 更新駕車、路網、底圖或地點 ID 快取 |
| `seasoningway guide <主題>` | 印出規劃流程的說明 |
| `seasoningway init` / `upgrade` | 建立資料 repo、換版本後更新 |

完整清單：`seasoningway --help`。設計和理由見 [docs/design.md](docs/design.md)。

## 開發

```bash
pip install -e .
python3 -m unittest discover -s tests
```

規則見 [AGENTS.md](AGENTS.md)。

## 授權

MIT
