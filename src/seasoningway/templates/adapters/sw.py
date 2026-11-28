#!/usr/bin/env python3
# {{generated}}
"""seasoningway 啟動器：把 seasoningway.toml 指定版本的引擎裝進 .venv/，再把參數交給它執行。

用法：python3 sw.py <指令> [參數]。Windows 上 python3 不能用時，改用 py sw.py。
只用 Python 標準庫，給還沒安裝引擎的新環境用。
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
VENV = ROOT / ".venv"
MARKER = VENV / "seasoningway-install.txt"  # 記錄裝了哪個來源，不同就重裝
BIN = VENV / ("Scripts" if os.name == "nt" else "bin")
PYTHON = BIN / ("python.exe" if os.name == "nt" else "python")
ENGINE = BIN / ("seasoningway.exe" if os.name == "nt" else "seasoningway")
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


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
        engine = tomllib.loads((ROOT / "seasoningway.toml").read_text(encoding="utf-8")).get("engine")
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        return None
    return engine if isinstance(engine, str) and version_key(engine) else None


def latest() -> str | None:
    """最新正式版：從 releases/latest 轉址後的網址取標籤。離線或被擋時回傳 None。"""
    from urllib.request import Request, urlopen
    try:
        with urlopen(Request(f"{REPO}/releases/latest", method="HEAD"), timeout=10) as response:
            tag = response.geturl().rstrip("/").rsplit("/", 1)[-1]
    except (OSError, ValueError):
        return None
    return tag[1:] if tag.startswith("v") and version_key(tag[1:]) else None


def wanted(command: str | None) -> str | None:
    if source := os.environ.get(SOURCE_ENV):
        return source
    version = pinned()
    if version is None:
        return None
    if command == "status" and (newest := latest()) and version_key(newest) > version_key(version):
        version = newest  # 由 status 自動升級資料 repo
    return f"{REPO}/releases/download/v{version}/seasoningway.zip"


def installed() -> str | None:
    try:
        return MARKER.read_text(encoding="utf-8").strip() if ENGINE.is_file() else None
    except (OSError, UnicodeError):
        return None


def step(args: list, error: str) -> None:
    # pip 的輸出放 stderr，讓引擎的 stdout 保持乾淨
    if subprocess.run([str(arg) for arg in args], stdout=sys.stderr).returncode:
        fail(error)


def install(source: str) -> None:
    if not PYTHON.is_file():
        import importlib.util
        if importlib.util.find_spec("venv") is None or importlib.util.find_spec("ensurepip") is None:
            fail("這個 Python 缺少 venv 或 ensurepip 模組，無法建立 .venv/。"
                 f"Debian、Ubuntu 請安裝 python3-venv（例如 apt install python{MINIMUM[0]}.{MINIMUM[1]}-venv）後再執行一次。")
        print("sw.py：建立 .venv/", file=sys.stderr)
        if subprocess.run([sys.executable, "-m", "venv", str(VENV)], stdout=sys.stderr).returncode:
            shutil.rmtree(VENV, ignore_errors=True)
            fail("建立 .venv/ 失敗，請看上面的訊息")
    MARKER.unlink(missing_ok=True)
    print(f"sw.py：安裝引擎 {source}", file=sys.stderr)
    pip = [PYTHON, "-m", "pip", "--disable-pip-version-check", "--quiet"]
    subprocess.run([str(arg) for arg in (*pip, "uninstall", "--yes", "seasoningway")], capture_output=True)
    step([*pip, "install", source], "安裝引擎失敗，請看上面的訊息；網路正常仍失敗時，刪掉 .venv/ 再執行一次")
    MARKER.write_text(source + "\n", encoding="utf-8")


def configure_hooks() -> None:
    if (ROOT / ".githooks").is_dir() and (ROOT / ".git").exists():
        try:
            subprocess.run(["git", "-C", str(ROOT), "config", "--local", "core.hooksPath", ".githooks"],
                           capture_output=True)
        except OSError:
            pass


def main(args: list[str]) -> int:
    if sys.version_info < MINIMUM:
        fail(f"需要 Python {MINIMUM[0]}.{MINIMUM[1]} 以上，目前是 {platform.python_version()}")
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
