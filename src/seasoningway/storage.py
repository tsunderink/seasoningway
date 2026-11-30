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
