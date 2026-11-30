"""旅程資料存在 Claude Code project 資料夾時的路徑與判斷（design.md 第 2 節「資料存放」）。

只用路徑與環境變數，不呼叫 git，讓 gitops、adapters 都能引用。
"""
import os
from pathlib import Path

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


def is_project_url(url: str) -> bool:
    """origin 指向 project 資料夾裡的 data.git：資料夾不在時也照路徑判斷。"""
    url = url.strip()
    if not url or "://" in url or url.startswith("file:"):
        return False
    path = Path(url)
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


def installer() -> str:
    """還沒安裝時給 agent 的步驟：先發選項卡，使用者選之前不建立任何東西（使用者決定：像安裝程式）。"""
    in_project = shared_folder().is_dir()
    options = []
    if in_project:
        options.append(f"「裝在 project 並加入指示」（推薦）：旅程資料存在這個 project 的資料夾，"
                       "並把 seasoningway 的指示加進 Project settings，之後每個對話都能接續。"
                       f"選了就執行 {RUN} init --project")
    options.append(f"「{'用 GitHub repo 並加入指示' if in_project else '用自己的 GitHub repo」（推薦）'}{'」' if in_project else ''}："
                   f"旅程資料存在使用者的私人 repo{'，並把 seasoningway 的指示加進 Project settings' if in_project else ''}。"
                   f"選了就問 repo 網址，執行 {RUN} init --repo <網址>。使用者沒有 repo，或 init 失敗（沒有權限、網址錯誤等），"
                   "說明原因後回到第一步，重新發這張選項卡")
    options.append("「不安裝」：不建立任何東西。告訴使用者沒安裝就不能規劃，之後隨時再貼一次 seasoningway 的網址就能重新安裝，"
                   "然後停止規劃")
    lines = "\n".join(f"{n}. {text}" for n, text in enumerate(options, 1))
    relay = ("在 project 的 thread 裡，同時請主對話（coordinator）把這張選項卡顯示在主對話，不要改寫成一句問句，"
             "也不轉達其他內容：給它這張卡的編號，請它顯示同一張卡、不另發新卡，使用者在哪邊按都算。"
             "記下這張卡的編號，安裝後交給主對話：選項寫明了加入指示，主對話能以使用者按的選項作為同意。"
             "主對話若另發了自己的卡，請它把使用者的選擇轉回這個 thread，並以它那張卡核對同意。"
             "選項標籤照抄「」裡的文字，不含（推薦），也不要截短。\n" if in_project else "")
    return ("還沒安裝 seasoningway，這次沒有建立任何東西。先停下，用選項卡工具（例如 request_decision）"
            "請使用者選擇；使用者選之前不建立任何東西、不問旅程的問題、不開始規劃。"
            "沒有選項卡工具時，單獨發一則訊息列出選項，等使用者回覆。\n"
            f"問題：「要把 seasoningway 安裝在哪裡？」選項：\n{lines}\n{relay}")


def init_route(has_origin: bool) -> str | None:
    """init 不在 project 資料夾建立時要不要停下；回傳停下的說明，None 表示在目前目錄照常建立。"""
    if shared_folder().is_dir():
        if data_git().exists():
            return (f"這個 project 已有旅程資料，不必再建立：執行 {folder_launcher()} status，"
                    f"之後在 ~/{CLONE}/ 照其 AGENTS.md 工作")
        return (f"這個對話在 Claude Code project 裡，目前目錄另有 Git repo，不確定旅程資料要存哪裡。"
                f"預設存在 project 資料夾：執行 {RUN} init --project，並告知使用者；"
                f"使用者明確要用目前目錄的 repo 時才執行 {RUN} init --here")
    if has_origin:
        return None
    return ("這裡沒有 Claude Code project 的資料夾，目前目錄也不是有 origin 的 Git repo，旅程資料無處保存。"
            "請使用者在 Claude Code project 裡開對話，或用自己的私人 GitHub repo 開對話，再執行 init。"
            f"只存在自己電腦上時，執行 {RUN} init --here")
