"""旅程資料存在 Claude Code project 資料夾時的路徑與判斷（design.md 第 2 節「資料存放」）。

只用路徑與環境變數，不呼叫 git，讓 gitops、adapters 都能引用。
"""
import os
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .common import RUN

FOLDER_ENV = "SEASONINGWAY_PROJECT_FILES"  # 測試用：取代 project 資料夾的位置
FOLDER = "/mnt/project-files"  # Claude Code project 的共用資料夾，每個對話的容器都掛載同一份
DATA_DIR = "seasoningway"  # 資料夾裡放 data.git 與 sw.py 的子目錄
CLONE = "seasoningway-data"  # 容器家目錄下的工作 clone
SESSION_KEY = "seasoningway.session"  # clone 的本機 Git 設定：這個 clone 專屬分支的名稱
SESSIONS = "sessions/"
SESSION_DAYS = 7  # 已併進 main 超過這麼多天的 sessions/* 由 status 刪除


def shared_folder() -> Path:
    return Path(os.environ.get(FOLDER_ENV) or FOLDER)


def data_dir() -> Path:
    return shared_folder() / DATA_DIR


def data_git() -> Path:
    return data_dir() / "data.git"


def clone_dir() -> Path:
    return Path.home() / CLONE


def folder_launcher() -> str:
    return f"python3 {data_dir().as_posix()}/sw.py"


def is_project_url(url: str, base: Path | None = None) -> bool:
    """origin 指向 project 資料夾裡的 data.git：資料夾不在時也照路徑判斷。
    接受 file:// 網址；相對路徑相對於 base（repo 的根目錄，和 git 解讀 remote 的方式相同）。"""
    url = url.strip()
    if url.lower().startswith("file://"):
        url = unquote(urlsplit(url).path)
    elif not url or "://" in url or url.startswith("file:"):
        return False
    path = Path(url)
    if not path.is_absolute() and base is not None:
        path = base / path
    return path == data_git() or path.resolve() == data_git().resolve()


def outside_project() -> str:
    return (f"找不到 project 資料夾裡的旅程資料（{data_git()}）：這個對話不在建立資料的 Claude Code project 裡。"
            "請使用者回到那個 project 開對話")


def project_instructions() -> str:
    from .project import TEMPLATES
    text = TEMPLATES.joinpath("project-instructions.md").read_text(encoding="utf-8")
    return text.replace("{{launcher}}", folder_launcher()).replace("{{clone}}", f"~/{CLONE}")


def repo_instructions(url: str, clone: str) -> str:
    from .project import TEMPLATES
    text = TEMPLATES.joinpath("project-instructions-repo.md").read_text(encoding="utf-8")
    return text.replace("{{url}}", url).replace("{{clone}}", clone)


# 不安裝時要轉告主對話的話：測試時主對話接著提議「不用這個工具也能幫你規劃」（使用者決定：沒安裝就不規劃）
DECLINED = ("在 project 的 thread 裡，告訴主對話：使用者選擇不安裝，請它不要提議改用其他方式規劃旅程。"
            "你自己也不提議。")
# 換安裝位置（使用者決定：當作重新安裝）。引擎不搬移也不刪除舊資料，舊位置要讓使用者知道
def reinstall(in_project: bool = True) -> str:
    old = "project 資料夾的 seasoningway/data.git，或他自己的 GitHub repo" if in_project else "他自己的 GitHub repo"
    return ("使用者要換安裝位置（安裝中途或安裝完成後都算）：當作重新安裝，重新發安裝位置的選項卡（「要把 seasoningway 安裝至哪裡？」），"
             "新位置照它的步驟重新加入並確認 project 指示。已經建立過資料的話，告訴使用者舊資料留在哪裡"
             f"（{old}），引擎不會搬移或刪除；"
             "換回已有舊資料的位置時沿用那份資料。")


def installer() -> str:
    """還沒安裝時給 agent 的步驟：先問要不要安裝，再問安裝位置；使用者選之前不建立任何東西（使用者決定：像安裝程式）。"""
    in_project = shared_folder().is_dir()
    options = []
    if in_project:
        options.append("「project 資料夾」（推薦）：旅程資料存在這個 project，之後每個對話都能接續。"
                       f"選了就執行 {RUN} init --project --preview")
    recommended, preview = ("", " --preview") if in_project else ("（推薦）", "")
    options.append(f"「自己的 GitHub repo」{recommended}：旅程資料存在使用者的私人 repo。"
                   f"選了就問 repo 網址，執行 {RUN} init --repo <網址>{preview}。"
                   "使用者沒有 repo，或指令失敗（沒有權限、網址錯誤等），說明原因後重新發這張選項卡")
    options.append(f"「取消安裝」：同第一張卡的「不安裝」。")
    lines = "\n".join(f"{n}. {text}" for n, text in enumerate(options, 1)) + "\n" + reinstall(in_project)
    relay = ("在 project 的 thread 裡，每發一張卡就把這張卡的編號交給主對話（coordinator），請它用這個編號顯示同一張卡、"
             "不另發新卡、不改寫成一句問句，也不轉達其他內容；使用者在哪邊按都算。主對話仍另發了自己的卡時，請它把使用者的選擇轉回這個 thread。"
             "選了安裝位置後照 --preview 印出的步驟做（會再發第三張卡），安裝完成之前不建立任何東西。\n"
             if in_project else "")
    return ("還沒安裝 seasoningway，這次沒有建立任何東西。先停下，用選項卡工具（例如 request_decision）依序發下面兩張卡；"
            "使用者選完之前不建立任何東西、不問旅程的問題、不開始規劃。"
            "問題與選項標籤照抄「」裡的文字，不含（推薦），也不要截短、不另附說明；這兩張卡不提 project 指示。"
            "沒有選項卡工具時，單獨發一則訊息列出選項，等使用者回覆。\n"
            "第一張卡，問題：「要不要安裝 seasoningway？」選項：\n"
            "1. 「安裝」：發第二張卡。\n"
            "2. 「不安裝」：不建立任何東西。告訴使用者沒安裝就不能規劃，之後隨時再貼一次 seasoningway 的網址就能重新安裝，"
            f"然後停止規劃。{DECLINED}\n"
            f"第二張卡，問題：「要把 seasoningway 安裝至哪裡？」選項：\n{lines}\n{relay}")


RELAY_PREFERENCE = ("幫我把下面這段加進 project 指示：\n"
                    "在主對話轉達 thread 的成果時，把 thread 的問題、行程草案和頁面連結的重點完整告訴我，不要只有一句摘要。"
                    "第一次提到某個 thread 時，附上以 thread 標題為文字的連結，方便我點開看完整內容。")


CONSENT = "在Project裡安裝Seasoningway，需要在Project instruction裡新增一段指令，以確保後續能正確載入。你同意新增指令嗎？"


def paste_steps(check: str, command: str) -> str:
    """init --preview 的步驟：使用者在第三張卡同意後，project 指示加進 Project settings 並確認才建立資料
    （使用者決定：只有安裝完成與沒安裝）。指示只含資料讀寫；含「主對話該怎麼轉達」的規則會被擋。"""
    return ("還沒建立任何東西。安裝要等使用者同意、下面的 project 指示加進 Project settings 並確認，"
            "結果只有「安裝完成」和「沒安裝」兩種：\n"
            "1. 在 project 的 thread 裡，先把下面的原文傳給主對話（coordinator），說明接著會發一張卡，"
            "使用者按「同意」後請它照第 3 步寫入；還不要寫。\n"
            f"2. 發第三張選項卡，問題照抄：「{CONSENT}」，選項只有「同意」與「不同意，重新選擇安裝位置」，"
            "不另附說明。發卡後照前兩張卡的做法把編號交給主對話，請它顯示同一張卡；"
            "主對話不另外用自己的話發問，也不提議不安裝時改用其他方式規劃。\n"
            "3. 使用者按「同意」：請主對話用修改 Project settings 的工具，把原文逐字加在現有 project 指示"
            "後面、不覆蓋（已有舊安裝位置的 seasoningway 段落時，把那段換成原文，其他內容不動）。請它等修改工具回傳結果後才回覆，"
            f"回覆時貼上回傳的新設定裡含 `{check}` 的那一行；寫入被擋時照實說被擋。"
            "自己有這些工具就自己做。\n"
            f"4. 主對話的回覆貼出了含 `{check}` 的那一行才算確認；只說「完成」而沒有貼出那一行時，請它貼出回傳的內容，"
            "或用讀取 Project settings 的工具讀回。確認了才執行 "
            f"{command}，安裝完成，然後才開始規劃。\n"
            "5. 寫入被擋下，或確認時找不到那一行：還沒安裝。請主對話在主對話給使用者一則可以直接複製的訊息："
            "「幫我把下面這段加進 project 指示：」接原文，請他自己傳到主對話，不要叫他去 Project settings（手機版沒有這個欄位）；"
            "thread 裡也給同一則。傳好、主對話寫入並貼出那一行後才安裝。\n"
            "6. 已經執行了建立資料的指令，才得知其實沒有寫入：一樣算還沒安裝，照第 5 步請使用者補上；"
            "補上後沿用已建立的資料，不重建。\n"
            "7. 使用者按「不同意，重新選擇安裝位置」：沒有寫入、沒有建立任何東西。重新發第二張卡"
            "（「要把 seasoningway 安裝至哪裡？」），照使用者新的選擇做。\n"
            f"{reinstall()}\n"
            "安裝完成之前不問旅程的問題、不開始規劃；主對話請你先繼續也一樣等。\n")


def init_route(has_origin: bool) -> str | None:
    """init 不在 project 資料夾建立時要不要停下；回傳停下的說明，None 表示在目前目錄照常建立。"""
    if shared_folder().is_dir():
        if data_git().exists():
            return (f"這個 project 已有旅程資料，不必再建立：執行 {folder_launcher()} status，"
                    f"之後在 ~/{CLONE}/ 照其 AGENTS.md 工作。project 指示要你改用自己的 GitHub repo 時（換過安裝位置），"
                    f"照 project 指示做，這份是舊資料、不要用；使用者要換回這裡，執行 {RUN} init --project --preview 照它的步驟做。使用者要改存到自己的 GitHub repo 時，當作重新安裝："
                    f"執行 {RUN} init --repo <網址> --preview 照它的步驟做，並告訴使用者舊資料留在 {data_git()}，不會搬移或刪除")
        return (f"這個對話在 Claude Code project 裡，卻要在目前目錄或 --root 指定的目錄建立，不確定旅程資料要存哪裡。"
                f"預設存在 project 資料夾：執行 {RUN} init --project --preview，照它印出的步驟做；"
                f"使用者明確要用那個目錄時才執行 {RUN} init --here。"
                f"已經用自己的 repo 安裝過、現在改存 project 資料夾的話，告訴使用者舊資料留在那個 repo，不會搬移或刪除")
    if has_origin:
        return None
    return ("這裡沒有 Claude Code project 的資料夾，目前目錄也不是有 origin 的 Git repo，旅程資料無處保存。"
            "請使用者在 Claude Code project 裡開對話，或用自己的私人 GitHub repo 開對話，再執行 init。"
            f"只存在自己電腦上時，執行 {RUN} init --here")
