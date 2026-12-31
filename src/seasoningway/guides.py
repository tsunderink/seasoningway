"""資料 repo 的共用流程，由指令與各工具的轉接檔共用。"""
from importlib.resources import files

TOPICS = {
    "plan-trip": "初始化資料 repo、開新旅程與規劃行程。剛建立資料 repo、使用者提出新旅程或要開始規劃、旅程日期變動時用。",
    "scout": "蒐集景點、餐廳並整理成地點檔。要替旅程找候選點，或補充某個地區的點時用。",
    "recheck": "重查事實並更新查詢日期。檢查提醒資訊、估價或匯率過期，要依待確認的資訊做決定，或出發前 14 天內要重查入境規定時用。",
    "check-page": "在手機、平板與桌面尺寸操作網頁並截圖。改動地圖等產生頁面，或使用者要確認頁面的實際效果時用。",
    "booklet": "把行程做成沒有網路也能看的旅行手冊（PDF）。使用者要離線行程、手冊、PDF 或要列印行程時用。",
    "decide": "當回合更新決定、預訂與下一步。使用者對旅程的待決定事項選定方案時用。",
    "retro": "記錄旅後回顧及經使用者確認的心得。旅程狀態改為已結束，或使用者要回顧旅程時用。",
    "rewrite-cards": "照卡片文字的規則改寫既有的地點檔。檢查提醒地點卡片的文字要改寫時用。",
}
# 主題後面接的共用段落：沒有 shell 的 subagent 執行不了 guide，拿到的指引要自己完整
APPENDED = {"scout": ("scout-region", "card-text"), "recheck": ("card-text",), "rewrite-cards": ("card-text",),
            "booklet": ("booklet-kit",)}


def guide(topic: str) -> str:
    folder = files("seasoningway").joinpath("guides")
    return "\n".join(folder.joinpath(f"{name}.md").read_text(encoding="utf-8") for name in (topic, *APPENDED.get(topic, ())))


def cmd_guide(args, root, today) -> int:
    print(guide(args.topic), end="")
    return 0
