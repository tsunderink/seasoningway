旅程資料存在這個 project 的資料夾，由 seasoningway 管理。每個對話開始時：

1. 執行 `{{launcher}} status`。容器裡還沒有資料時，它會先 clone 到 `{{clone}}/`。
2. 之後在 `{{clone}}/` 照其 `AGENTS.md` 工作，引擎指令在那裡用 `python3 sw.py <指令>` 執行。

旅程資料只透過 `python3 sw.py save` 寫回 project 資料夾，不要直接改資料夾裡的 `data.git`。

我的偏好：在主對話看 thread 的成果時，我想看到 thread 的問題、行程草案和頁面連結的完整重點，不要只有一句摘要。第一次提到某個 thread 時，請附上以 thread 標題為文字的連結（例如 `[標題](#<thread id>)`），方便我點開看完整內容。
