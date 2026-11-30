旅程資料存在這個 project 的資料夾，由 seasoningway 管理。每個對話開始時：

1. 執行 `{{launcher}} status`。容器裡還沒有資料時，它會先 clone 到 `{{clone}}/`。
2. 之後在 `{{clone}}/` 照其 `AGENTS.md` 工作，引擎指令在那裡用 `python3 sw.py <指令>` 執行。

旅程資料只透過 `python3 sw.py save` 寫回 project 資料夾，不要直接改資料夾裡的 `data.git`。

在 project 的主對話轉達 thread 的成果時，thread 提出的問題、行程草案、頁面連結要完整轉述重點，不要壓成一句摘要。第一次轉達時，附上那個 thread 的連結，以 thread 標題當連結文字（例如 `[標題](#<thread id>)`），告訴使用者可以點開看完整內容；不要只寫「這個 thread」。
