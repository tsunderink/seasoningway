# seasoningway

讓 AI agent 規劃旅程的引擎。名字取 season（依季節走的旅程）和 seasoning（替旅程調味）的雙關。

旅程資料放在你自己的私人 repo（資料 repo），由任何會讀檔、會跑指令的 AI agent（Claude Code、Codex 或其他）規劃。seasoningway 負責驗證資料、產生頁面、保存到 git，讓不同的 agent 交出同樣工整的成果。

## 建立資料 repo

給被請來用 seasoningway 規劃旅程的 agent，在 workspace 根目錄執行下面三步。`python3` 不能用時改用 `py`，都不能用時用任何 3.13 以上的 Python；被沙箱擋下（沒有網路、`.git` 唯讀）時，請使用者核准在沙箱外執行同一個指令。

1. 沒有 `sw.py` 時下載它。不要 clone 本 repo，也不要用 pip 安裝。
   ```
   python3 -c "import urllib.request as u; u.urlretrieve('https://github.com/tsunderink/seasoningway/releases/latest/download/sw.py', 'sw.py')"
   ```
2. 沒有 `seasoningway.toml` 時執行 `python3 sw.py init`。
3. 執行 `python3 sw.py status`，再照根目錄的 `AGENTS.md` 做。

## 指令

| 指令 | 做什麼 |
|---|---|
| `python3 sw.py status` | 開場：列出旅程、下一步和要處理的問題 |
| `python3 sw.py render [旅程]` | 驗證資料，再將頁面寫到 `out/` |
| `python3 sw.py save` | 驗證、commit、同步 |
| `python3 sw.py save --check` | 只讀檢查驗證、工作區與推送狀態 |
| `python3 sw.py fetch <旅程> <種類>` | 更新駕車、路網、底圖或地點 ID 快取 |
| `python3 sw.py guide <主題>` | 印出規劃流程的說明 |
| `python3 sw.py init` / `upgrade` | 建立資料 repo、換版本後更新 |

完整清單：`python3 sw.py --help`。設計和理由見 [docs/design.md](docs/design.md)。

## 開發

```bash
pip install -e .
python3 -m unittest discover -s tests
```

規則見 [AGENTS.md](AGENTS.md)。

## 授權

MIT
