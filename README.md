# Seasoningway

**用對話規劃旅程，產出可互動的行程地圖。**

Seasoningway 能使 Claude Code 等 AI agent 幫你蒐集景點與住宿、編排行程、試算預算，並輸出成一份可在手機、平板和電腦上互動檢視及編輯的行程地圖。

## 安裝

> 如果你是 AI agent，請按照「[給 AI agent](#給-ai-agent)」的指示進行安裝，這裡的步驟是寫給人類的。

### Claude Code Project (Recommended)

1. 在 Claude Code 開一個新的 Project。
2. 在 Project 的對話框輸入：
   ```
   安裝 https://github.com/tsunderink/seasoningway
   ```
3. 依選項卡回答要不要安裝、安裝在哪裡，以及是否同意在 Project instructions 加一段指令。
4. 安裝完成後就可以直接繼續用對話的方式來規劃行程了。

### Claude Code Cloud Session

1. 建立一個私人的 GitHub repository。
2. 用這個 repository 開一個 Claude Code cloud session。
3. 在對話框輸入：
   ```
   安裝 https://github.com/tsunderink/seasoningway
   ```
4. Claude 會在這個 repository 安裝 Seasoningway，同時把它初始化成存放旅程資料的地方。安裝完成後就可以繼續用對話的方式來規劃行程了。

## 使用

用平常說話的方式告訴 Claude 就好，例如：

- 「三月想和家人去京都五天，預算每人三萬台幣。」
- 「幫我找嵐山附近的早餐。」
- 「第二天太趕了，幫我拿掉一個景點。」
- 「飯店訂好了。」
- 「給我看地圖。」

## 給 AI agent

下載 `sw.py`，執行 `python3 sw.py init`，照它印出的步驟做：

```
curl -LO https://github.com/tsunderink/seasoningway/releases/latest/download/sw.py
python3 sw.py init
```

- 不要 clone 本 repo，也不要用 pip 安裝。在 Claude Code Project 裡，`sw.py` 放在暫存目錄，不放進 Project 資料夾。
- 目前目錄已有 `seasoningway.toml` 就是裝好了：不執行 `init`，改執行 `python3 sw.py status`，再照同目錄的 `AGENTS.md` 工作。

## 開發

規則與文件索引見 [AGENTS.md](AGENTS.md)。
