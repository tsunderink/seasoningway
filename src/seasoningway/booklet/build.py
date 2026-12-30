"""booklet：把 trips/<旅程>/booklet/ 裡排好的頁面印成旅行手冊 PDF，並檢查版面。

頁面由 agent 照 guide booklet 逐頁寫成 pages/p*.py，用 kit/ 的元件組成。kit 在另一個行程執行：
頁面檔以 `from parts import *` 取用元件，元件載入時就讀這趟的主題，一個行程只做一份手冊。
"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from ..checks import inspect_data, print_issues
from ..common import OUT, Problem
from ..files import replace_paths
from ..trips import Trip, load_trip

KIT = Path(__file__).parent / "kit"
PYTHON = {"PIL": "pillow", "numpy": "numpy", "scipy": "scipy", "pypdf": "pypdf", "pypdfium2": "pypdfium2",
          "mapbox_vector_tile": "mapbox-vector-tile"}  # 模組 → 套件：做手冊時才裝（design.md「指令」）
BROWSERS = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome", "msedge", "microsoft-edge")
BROWSER_PATHS = ("/opt/pw-browsers/chromium", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                 "C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
CHECKS = (("check.js", (".pg", "375")), ("edge.js", ()), ("lines.js", ()))  # 需要 Node 和 Playwright
MUST = "## 必修"  # check.js 必修那一段的標題


def configure_booklet(p: argparse.ArgumentParser) -> None:
    p.add_argument("slug", help="旅程代號")
    p.add_argument("--copy-to", type=Path, metavar="資料夾",
                   help="PDF 另外複製一份到這個資料夾，給只能附上特定資料夾檔案的對話用（不能在資料 repo 裡）")


def prepare_tools() -> None:
    from ..fetch import install

    missing = [package for module, package in PYTHON.items() if importlib.util.find_spec(module) is None]
    if missing:
        print(f"安裝製作手冊用的 Python 套件：{' '.join(missing)}", file=sys.stderr, flush=True)
        install([sys.executable, "-m", "pip", "install", "--quiet", *missing], "Python 套件", purpose="製作手冊",
                fallback="裝不了就告訴使用者手冊做不出來和原因")
        importlib.invalidate_caches()


def find_browser() -> str | None:
    override = os.environ.get("SEASONINGWAY_BROWSER")
    if override:
        return override
    for name in BROWSERS:
        if found := shutil.which(name):
            return found
    return next((path for path in BROWSER_PATHS if Path(path).is_file()), None)


def read_json(path: Path, kind: type):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Problem(f"{path.name} 讀不到（{error}）") from None
    if not isinstance(data, kind):
        raise Problem(f"{path.name} 的最外層應為{'物件' if kind is dict else '清單'}")
    return data


def check_source(trip: Trip) -> None:
    """缺檔、格式錯先講清楚：進了 kit 才發現時只剩一段 Python 錯誤。"""
    book = trip.path / "booklet"
    if not (book / "theme.json").is_file() or not any((book / "pages").glob("p*.py")):
        raise Problem(f"trips/{trip.slug}/booklet/ 還沒有 theme.json 和 pages/p*.py：先照 `guide booklet` 排頁")
    theme = read_json(book / "theme.json", dict)
    if missing := [k for k in ("title", "footer", "badge", "season") if k not in theme]:
        raise Problem(f"booklet/theme.json 缺少 {'、'.join(missing)}（寫法見 `guide booklet`）")
    for name, kind in (("credits.json", dict), ("dishes.json", list)):
        if (book / name).is_file():
            read_json(book / name, kind)


def compose(trip: Trip, stage: Path, browser: str) -> str:
    """執行 kit/build.py，回傳它印出的結果；PDF、page.html、檢查圖都在 stage。"""
    # -P：不把目前的資料夾放進模組路徑；-B：不在使用者的資料旁邊留 __pycache__
    done = subprocess.run([sys.executable, "-P", "-B", str(KIT / "build.py"), str(trip.path), "--out", str(stage)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env={**os.environ, "SEASONINGWAY_BROWSER": browser, "PYTHONIOENCODING": "utf-8"})
    if done.returncode:
        raise Problem("手冊做不出來：\n" + "\n".join(done.stderr.strip().splitlines()[-12:]))
    return done.stdout.strip()


def node_env() -> dict[str, str] | None:
    """能載入 Playwright 的環境；沒有 Node 或 Playwright 時回傳 None。"""
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node:
        return None
    env = dict(os.environ)
    if npm and "NODE_PATH" not in env:
        env["NODE_PATH"] = subprocess.run([npm, "root", "-g"], capture_output=True, text=True).stdout.strip()
    found = subprocess.run([node, "-e", "require('playwright')"], env=env, capture_output=True)
    return env if found.returncode == 0 else None


def layout_checks(stage: Path, browser: str) -> tuple[str, str] | None:
    """執行 kit 的三個檢查，回傳（要當場看的必修段落, 完整結果）；不能執行時回傳 None。"""
    env = node_env()
    if env is None:
        return None
    env["SEASONINGWAY_BROWSER"] = browser
    parts = []
    for script, extra in CHECKS:
        done = subprocess.run([shutil.which("node"), str(KIT / script), str(stage / "page.html"), *extra], env=env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        # check.js 有必修時結束碼是 1；其他結束碼、或沒有輸出必修段落，才是檢查本身失敗
        if done.returncode and not (script == "check.js" and done.returncode == 1 and MUST in done.stdout):
            raise Problem(f"版面檢查 {script} 執行失敗：{done.stderr.strip()[-600:]}")
        parts.append(f"# {script}\n{done.stdout.strip()}\n")
    must = re.search(rf"{MUST}.*?(?=\n## |\Z)", parts[0], re.S)
    return must[0].strip(), "\n".join(parts)


def cmd_booklet(args: argparse.Namespace, root: Path, today: date) -> int:
    trip = load_trip(root, args.slug)
    copy_to = args.copy_to.expanduser().resolve() if args.copy_to else None
    if copy_to and copy_to.is_relative_to(root.resolve()):
        raise Problem("--copy-to 不能指向資料 repo 裡：改用對話能附上檔案的資料夾")
    report = inspect_data(root, today)
    if report.problems:
        print_issues(report.problems, [])
        return 1
    check_source(trip)
    browser = find_browser()
    if browser is None:
        raise Problem("找不到 Chromium、Chrome 或 Edge，印不出 PDF：裝好其中一個，或把執行檔路徑寫進環境變數 SEASONINGWAY_BROWSER；"
                      "都不行就告訴使用者這個環境做不出手冊")
    prepare_tools()
    out = root / OUT
    if out.is_symlink() or out.is_junction():
        raise Problem(f"{OUT}/ 必須是資料 repo 裡的實際目錄")
    target = out / trip.slug / "booklet"
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".booklet-", dir=out) as directory:
        stage = Path(directory) / "booklet"
        stage.mkdir()
        print(compose(trip, stage, browser))
        checked = layout_checks(stage, browser)
        if checked:
            (stage / "checks.txt").write_text(checked[1], encoding="utf-8", newline="\n")
        replace_paths(Path(directory), {stage: target})
    if checked:
        print(checked[0])
        print("完整的檢查結果在 checks.txt（對比、跨過邊的字、所有斷行），逐項看過")
    else:
        print("⚠️ 沒有 Node 或 Playwright，沒有檢查字疊字和被蓋住的字：把 sheet-*.png 每頁放大看過")
    print(f"成果在 {OUT}/{trip.slug}/booklet/，元件的程式在 {KIT}")
    if copy_to:
        copy_to.mkdir(parents=True, exist_ok=True)
        for pdf in sorted(target.glob("*.pdf")):
            shutil.copyfile(pdf, copy_to / pdf.name)
            print(f"另存一份在 {copy_to / pdf.name}，附給使用者用這份")
    return 0
