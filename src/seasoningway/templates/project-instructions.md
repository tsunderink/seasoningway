旅程資料存在這個 project 的資料夾，由 seasoningway 管理。每個對話開始時：

1. 執行 `{{launcher}} status`。容器裡還沒有資料時，它會先 clone 到 `{{clone}}/`。
2. 之後在 `{{clone}}/` 照其 `AGENTS.md` 工作，引擎指令在那裡用 `python3 sw.py <指令>` 執行。

旅程資料只透過 `python3 sw.py save` 寫回 project 資料夾，不要直接改資料夾裡的 `data.git`。
