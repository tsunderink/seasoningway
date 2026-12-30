# 地圖頁適用的蘋果設計指南

使用者主要在 iPhone 和 iPad 上看地圖頁，所以改 `tripmap/template.html` 的介面時，以蘋果的 [Human Interface Guidelines](https://developer.apple.com/design/human-interface-guidelines)（HIG）為參考標準。本檔只列適用於這個網頁的條目；原生 App 才有的（系統元件、SF Symbols、Liquid Glass、小工具、Siri）不適用。

和 [tripmap-ui.md](tripmap-ui.md) 衝突時以 tripmap-ui.md 為準，那是使用者定案的行為。要照 HIG 改掉已定案的行為，先問使用者。

## 讀原文

網頁由 JavaScript 產生，直接抓只有空殼。每一頁的內容在 `https://developer.apple.com/tutorials/data/design/human-interface-guidelines/<頁名>.json`，頁名同網址最後一段。碰到下表沒寫到的元件時讀對應的頁，例如 `sheets`、`menus`、`searching`。

## 適用的條目

查詢於 2026-12-30。

| 項目 | 要求 | 來源 |
|---|---|---|
| 觸控範圍 | 預設 44×44，最小 28×28（CSS px）。量實際按得到的範圍，不是看起來的大小 | [Accessibility](https://developer.apple.com/design/human-interface-guidelines/accessibility)、[Buttons](https://developer.apple.com/design/human-interface-guidelines/buttons) |
| 按鈕間距 | 有外框的四周留約 12，沒有外框的約 24 | Accessibility |
| 字級 | 內文預設 17，最小 11；避免細字重 | [Typography](https://developer.apple.com/design/human-interface-guidelines/typography) |
| 放大文字 | 放大到 200% 仍能讀、能操作，不截字、不重疊 | Accessibility、[Layout](https://developer.apple.com/design/human-interface-guidelines/layout) |
| 文字對比 | 17 以下至少 4.5:1；18 以上或粗體至少 3:1。淺色、深色、每個版型都要符合；自訂顏色的小字盡量到 7:1 | Accessibility、[Dark Mode](https://developer.apple.com/design/human-interface-guidelines/dark-mode) |
| 顏色 | 不只靠顏色傳達資訊，另有文字、形狀或圖示；同一個顏色不表示兩件事 | [Color](https://developer.apple.com/design/human-interface-guidelines/color) |
| 按鈕狀態 | 按下時有變化；不能按的看得出來不能按 | Buttons、[Gestures](https://developer.apple.com/design/human-interface-guidelines/gestures) |
| 手勢 | 拖曳等手勢另有按鈕能做到同一件事；不佔用系統手勢 | Gestures、[Drag and drop](https://developer.apple.com/design/human-interface-guidelines/drag-and-drop) |
| 拖曳 | 看得出能不能放；放錯地方有回應；做完能復原 | Drag and drop |
| 復原 | 說明會復原什麼，復原後看得到結果，能連續復原多次 | [Undo and redo](https://developer.apple.com/design/human-interface-guidelines/undo-and-redo) |
| 自動消失的提示 | 少用；讀得慢的人來不及看，改成由使用者關閉 | Accessibility |
| 動態 | 短、有目的，不必等它播完就能操作；開了「減少動態效果」時改成淡入淡出或不動 | [Motion](https://developer.apple.com/design/human-interface-guidelines/motion) |
| 半透明 | 只用在浮在內容上的控制項，不用在內容本身；開了「降低透明度」時改成不透明 | [Materials](https://developer.apple.com/design/human-interface-guidelines/materials) |
| 分段控制 | 手機最多約 5 段，各段等寬，用名詞，文字和圖示不混用 | [Segmented controls](https://developer.apple.com/design/human-interface-guidelines/segmented-controls) |
| 浮出面板 | 一次只開一個，點外面就關；窄畫面改用由下往上的面板 | [Popovers](https://developer.apple.com/design/human-interface-guidelines/popovers) |
| 地圖 | 能縮放、移動；重疊的點合成一個，放大後展開；選中的點有明顯樣式；控制項和底圖分得出來；出處不能一直被蓋住 | [Maps](https://developer.apple.com/design/human-interface-guidelines/maps) |
| 載入 | 先顯示能看的東西，載入時其他部分照常能用 | [Loading](https://developer.apple.com/design/human-interface-guidelines/loading) |
| 版面 | 依可用寬度決定，不依裝置種類；不同寬度的功能相同；避開安全區域 | Layout |

## 刻意不照做的

| HIG 的建議 | 地圖頁的做法 | 理由 |
|---|---|---|
| 不提供 App 自己的深淺色設定 | 有「外觀」選單，預設仍跟隨系統 | 使用者要求：系統用深色時也想看淺色 |
| 兩種外觀都要好看 | 小鎮插畫、彩色索引只有淺色 | 使用者決定 |
| 觸控範圍 44×44 | 拖曳把手較窄 | 見 [tripmap-ui.md「我的行程」](tripmap-ui.md#我的行程)的拖曳把手 |
| 內容多時先收起一部分 | 地點卡片全部列出，不摺疊 | 使用者決定 |

## 檢查

改到介面時，在 375×667（iPhone SE）和 834×1194（iPad Pro 11）量這次碰到的部分，淺色、深色和各版型都量：

- 觸控範圍：從元素中心往四邊用 `elementFromPoint` 找邊界，才會算進用 `::after` 撐大的範圍；被固定列蓋住的先捲開。瀏覽器測試（`test_page.js` 的 `hitAreas`）已逐一量按鈕，加新的按鈕或面板時確認有量到。
- 對比：疊上各層背景和 `opacity` 之後再算。不能按的按鈕不受此限。
- 放大 200%：375 寬的畫面改成 188 寬，頁面不比視窗寬，文字不截斷。

已知不符合的列在 [roadmap.md](roadmap.md#地圖頁和蘋果設計指南的落差)。
