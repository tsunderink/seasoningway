#!/usr/bin/env python3
# {{generated}}
"""seasoningway 啟動器：把 seasoningway.toml 指定版本的引擎裝進 .venv/，再把參數交給它執行。
還沒有 seasoningway.toml（建立資料 repo 前）時裝最新正式版。

用法：python3 sw.py <指令> [參數]。python3 不能用時見資料 repo 的 AGENTS.md。
只用 Python 標準庫，給還沒安裝引擎的新環境用。

放在 Claude Code project 資料夾、旁邊有 data.git 時，先把它 clone 到 ~/seasoningway-data/（已有就沿用），
再交給那份 clone 的 sw.py 在 clone 裡執行。
"""
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

MINIMUM = (3, 13)
REPO = "https://github.com/tsunderink/seasoningway"
SOURCE_ENV = "SEASONINGWAY_INSTALL"  # 測試和開發用：pip 安裝來源，取代 GitHub Release 的 ZIP
ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "seasoningway.toml"
VENV = ROOT / ".venv"
MARKER = VENV / "seasoningway-install.txt"  # 記錄裝了哪個來源，不同就重裝
BIN = VENV / ("Scripts" if os.name == "nt" else "bin")
PYTHON = BIN / ("python.exe" if os.name == "nt" else "python")
ENGINE = BIN / ("seasoningway.exe" if os.name == "nt" else "seasoningway")
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")
SHARED = ROOT / "data.git"  # project 資料夾裡的共用資料 repo（bare）
CLONE = "seasoningway-data"  # 容器家目錄下的工作 clone


def fail(message: str) -> None:
    print(f"sw.py：{message}", file=sys.stderr)
    sys.exit(1)


def version_key(text: str) -> tuple[int, ...] | None:
    match = VERSION.fullmatch(text)
    return tuple(map(int, match.groups())) if match else None


def pinned() -> str | None:
    """seasoningway.toml 的 engine；讀不到時回傳 None，交給已安裝的引擎報錯。"""
    import tomllib
    try:
        engine = tomllib.loads(CONFIG.read_text(encoding="utf-8")).get("engine")
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        return None
    return engine if isinstance(engine, str) and version_key(engine) else None


def latest() -> str | None:
    """最新正式版：Release 檔案 releases/latest/download/ 第一次轉址的網址帶標籤。離線或被擋時回傳 None。
    不查 releases/latest 頁面：雲端 session 的代理可能擋頁面、放行 Release 檔案。"""
    from http.client import HTTPException
    from urllib.error import HTTPError
    from urllib.request import HTTPRedirectHandler, build_opener

    class KeepRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None  # 不跟著轉址：之後的下載網址不帶標籤

    try:
        # 用 GET：雲端實測過放行的是 GET；不跟著轉址，所以不會下載檔案
        with build_opener(KeepRedirect).open(f"{REPO}/releases/latest/download/seasoningway.zip", timeout=10):
            return None
    except HTTPError as error:
        location = error.headers.get("Location") or ""
        error.close()
    except (OSError, ValueError, HTTPException):
        return None
    found = re.search(r"/releases/download/v(\d+\.\d+\.\d+)/", location)
    return found[1] if found else None


def release(version: str) -> str:
    return f"{REPO}/releases/download/v{version}/seasoningway.zip"


def wanted(command: str | None) -> str | None:
    """要裝的來源；回傳 None 時用 .venv/ 已裝的引擎。"""
    if source := os.environ.get(SOURCE_ENV):
        return source
    if not CONFIG.exists():
        if newest := latest():
            return release(newest)
        if ENGINE.is_file():
            return None  # 例如 init 中途停下，在沙箱裡離線重試
        fail("找不到 seasoningway.toml，也查不到最新正式版：請確認連得到 github.com，"
             "被沙箱擋下時請使用者核准在沙箱外執行")
    version = pinned()
    if version is None:
        return None
    if command == "status":
        if (newest := latest()) is None:
            print("sw.py：查不到最新正式版，這次沒有檢查引擎升級", file=sys.stderr)
        elif version_key(newest) > version_key(version):
            version = newest  # 由 status 自動升級資料 repo
    return release(version)


def installed() -> str | None:
    try:
        return MARKER.read_text(encoding="utf-8").strip() if ENGINE.is_file() else None
    except (OSError, UnicodeError):
        return None


def step(args: list, error: str) -> None:
    # pip 的輸出放 stderr，讓引擎的 stdout 保持乾淨
    if subprocess.run([str(arg) for arg in args], stdout=sys.stderr).returncode:
        fail(error)


def require_venv_modules(note: str = "") -> None:
    import importlib.util
    if importlib.util.find_spec("venv") is None or importlib.util.find_spec("ensurepip") is None:
        fail("這個 Python 缺少 venv 或 ensurepip 模組，無法建立 .venv/。"
             f"Debian、Ubuntu 請安裝 python3-venv（例如 apt install python{MINIMUM[0]}.{MINIMUM[1]}-venv）後再執行一次。"
             + note)


def create_venv() -> None:
    require_venv_modules()
    print("sw.py：建立 .venv/", file=sys.stderr)
    if subprocess.run([sys.executable, "-m", "venv", str(VENV)], stdout=sys.stderr).returncode:
        shutil.rmtree(VENV, ignore_errors=True)
        fail("建立 .venv/ 失敗，請看上面的訊息")


def venv_python(*args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([str(PYTHON), *args], capture_output=True, text=True)
    except OSError as error:
        return subprocess.CompletedProcess(args, 1, "", str(error))


def venv_problem() -> str | None:
    """已有的 .venv/ 要重建的原因，可以用時回傳 None。沒有 pip 時先試著補上。
    .venv/ 可能是別的工具建的：沒有 pip，或 Python 版本太舊（git hooks 會先試它）。"""
    result = venv_python("-c", "import sys; print('%d.%d' % sys.version_info[:2])")
    found = re.fullmatch(r"(\d+)\.(\d+)", result.stdout.strip()) if not result.returncode else None
    if not found:
        return "Python 不能執行"
    if tuple(map(int, found.groups())) < MINIMUM:
        return f"Python 是 {found[1]}.{found[2]}，需要 {MINIMUM[0]}.{MINIMUM[1]} 以上"
    if venv_python("-m", "pip", "--version").returncode:
        print("sw.py：.venv/ 沒有 pip，補上", file=sys.stderr)
        venv_python("-m", "ensurepip", "--upgrade", "--default-pip")
        if venv_python("-m", "pip", "--version").returncode:
            return "沒有 pip"
    return None


def rebuild_venv(reason: str) -> None:
    """刪掉重建前先確認建得起來，不通過就不動 .venv/。"""
    if Path(sys.prefix).resolve() == VENV.resolve():
        # 刪了就沒有 Python 可以重建，Windows 上 python.exe 還被鎖住、只刪一半
        fail(f".venv/ {reason}：請用 .venv/ 外的 Python {MINIMUM[0]}.{MINIMUM[1]} 以上執行一次 sw.py，讓它重建 .venv/；"
             "沙箱裡沒有別的 Python 時，請使用者核准在沙箱外執行")
    require_venv_modules("沒有動 .venv/。")
    print(f"sw.py：重建 .venv/（{reason}）", file=sys.stderr)
    try:
        shutil.rmtree(VENV)
    except OSError as error:
        fail(f"刪不掉 .venv/（{error}）：關掉正在用它的程式後再執行一次")


def install(source: str) -> None:
    # 懸空的 symlink 不算檔案，但 venv 建不過去，也要走重建
    if (PYTHON.is_file() or PYTHON.is_symlink()) and (reason := venv_problem()):
        rebuild_venv(reason)
    if not PYTHON.is_file():
        create_venv()
    MARKER.unlink(missing_ok=True)
    print(f"sw.py：安裝引擎 {source}", file=sys.stderr)
    pip = [PYTHON, "-m", "pip", "--disable-pip-version-check", "--quiet"]
    subprocess.run([str(arg) for arg in (*pip, "uninstall", "--yes", "seasoningway")], capture_output=True)
    step([*pip, "install", source], "安裝引擎失敗，請看上面的訊息；網路正常仍失敗時，刪掉 .venv/ 再執行一次")
    MARKER.write_text(source + "\n", encoding="utf-8")


def configure_hooks() -> None:
    """已經設好就不寫：.git 唯讀時（例如沙箱）寫入會失敗。"""
    if (ROOT / ".githooks").is_dir() and (ROOT / ".git").exists():
        config = ["git", "-C", str(ROOT), "config", "--local"]
        try:
            current = subprocess.run([*config, "--get", "core.hooksPath"], capture_output=True, text=True).stdout
            if current.strip() != ".githooks":
                subprocess.run([*config, "core.hooksPath", ".githooks"], capture_output=True)
        except OSError:
            pass


def git(*args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True)
    except OSError as error:
        return subprocess.CompletedProcess(args, 1, "", str(error))


def trust(path: Path) -> None:
    """project 資料夾的擁有者與容器使用者不同，Git 要列在全域的 safe.directory 才肯讀（-c 無效）。"""
    current = git("config", "--global", "--get-all", "safe.directory").stdout.splitlines()
    for value in dict.fromkeys((path.as_posix(), path.resolve().as_posix())):
        if value not in current and git("config", "--global", "--add", "safe.directory", value).returncode:
            fail(f"無法把 {value} 加進 Git 的 safe.directory")


def from_project(args: list[str]) -> int:
    clone = Path.home() / CLONE
    trust(SHARED)
    if (clone / ".git").exists():
        origin = git("-C", str(clone), "remote", "get-url", "origin").stdout.strip()
        if not origin or Path(origin).resolve() != SHARED.resolve():
            fail(f"{clone} 不是這個 project 資料的 clone：請使用者確認後移走，再執行一次")
    else:
        # 和 init --project 一樣只接受空目錄或只有 .venv/（在這裡執行過 sw.py 留下的引擎）的目錄
        if clone.is_symlink() or (clone.exists() and (not clone.is_dir() or {c.name for c in clone.iterdir()} - {".venv"})):
            fail(f"{clone} 已有其他檔案：請使用者確認後移走，再執行一次")
        print(f"sw.py：把 project 的旅程資料 clone 到 {clone}", file=sys.stderr)
        if clone.is_dir() and any(clone.iterdir()):  # git clone 不接受非空目錄：建空 repo，下面補拉 main
            result = git("init", "--quiet", str(clone))
            if not result.returncode:
                result = git("-C", str(clone), "remote", "add", "origin", str(SHARED))
        else:
            result = git("clone", "--quiet", str(SHARED), str(clone))
        if result.returncode:
            fail(f"clone 失敗：{result.stderr.strip()}")
    if git("-C", str(clone), "rev-parse", "--verify", "--quiet", "HEAD").returncode:
        # 先前 clone 時資料還沒有第一次保存（clone 是空的）：補拉 main，有了就能接著用
        # 不用 pull：空 clone 的目前分支不一定是 main（舊版 Git 停在 master）
        result = git("-C", str(clone), "fetch", "--quiet", "origin", "main")
        if result.returncode:
            fail(f"讀不到 project 資料夾裡旅程資料的 main（{result.stderr.strip()}）：還沒有第一次保存（建立時沒有完成）的話，"
                 "回到建立資料的對話執行 python3 sw.py save")
        result = git("-C", str(clone), "checkout", "--quiet", "-B", "main", "--track", "origin/main")
        if result.returncode:
            fail(f"讀到了旅程資料的 main，但在 {clone} 切到 main 失敗（{result.stderr.strip()}）：請使用者確認後移走 {clone}，再執行一次")
    launcher = clone / "sw.py"
    if not launcher.is_file():
        fail("project 資料夾裡的旅程資料沒有 sw.py（建立時沒有完成）：回到建立資料的對話執行 python3 sw.py save")
    try:
        return subprocess.run([sys.executable, str(launcher), *args], cwd=clone).returncode
    except KeyboardInterrupt:
        return 130


def main(args: list[str]) -> int:
    if sys.version_info < MINIMUM:
        fail(f"需要 Python {MINIMUM[0]}.{MINIMUM[1]} 以上，目前是 {platform.python_version()}")
    if SHARED.is_dir() and not CONFIG.exists():
        return from_project(args)
    # 只攔 README 安裝步驟的 init：帶參數的（--here 補檔、--preview、--root 等）是 agent 明確選的，照常交給引擎。
    # seasoningway.toml 壞了（沒有有效的 engine）也交給引擎，讓它說哪裡壞
    if args == ["init"] and pinned() is not None:
        # 不交給引擎：資料 repo 指定的可能是還不會這樣回答的舊版；status 會順便升級
        print("這裡已經安裝了 Seasoningway，不需要重新安裝：告訴使用者已經裝好，"
              "接著用執行這個指令的同一個 Python 執行 sw.py status（例如 python3 sw.py status），照 AGENTS.md 工作。"
              "要補回被刪的轉接檔時改執行 sw.py init --here。")
        return 0
    source = wanted(args[0] if args else None)
    if source is None and not ENGINE.is_file():
        fail('讀不到 seasoningway.toml 的 engine 版本，請確認檔案裡有一行 engine = "X.Y.Z"')
    if source is not None and installed() != source:
        install(source)
    configure_hooks()
    try:
        return subprocess.run([str(ENGINE), *args]).returncode
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
