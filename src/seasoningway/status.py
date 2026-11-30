"""顯示資料 repo 狀態與待處理事項。"""
import argparse
import json
import re
from datetime import date, datetime, timedelta
from importlib import metadata
from pathlib import Path

from . import __version__
from .adapters import State, adapter_files, adapter_state, upgrade_repo
from .budget import PLAN_STATUSES, committed_line, compute_budget, target_line, total
from .checks import print_issues, run_check
from .common import LAUNCHER, RUN, TRIPS, VENV, Problem
from .config import FORMAT, Config, config_problems, engine_warning, load_config
from .files import write_text
from .save import cmd_save, names, pull_main
from .gitops import (active_operation, checked_git, contains, dirty, enable_hooks, git_path, git_repo_problem,
                     git_sync, identity_problem, remote_sessions, run_git, sync_target)
from .storage import SESSION_DAYS, SESSIONS
from .trips import load_trips, section_lines


def print_active_trips(root: Path) -> int:
    active = [t for t in load_trips(root) if t.active]
    if not active:
        print("目前沒有進行中的旅程。")
    for t in active:
        print(f"- {t.slug}｜{t.title}｜{t.status}｜{t.dates()}")
        try:
            if t.budget_target is not None and (t.path / "budget.json").exists():
                b = compute_budget(t, root)
                print("    " + target_line(t, total(b.lines, None, PLAN_STATUSES)) + "；" + committed_line(b))
        except Problem as e:
            print(f"    預算算不出來：{e}")
        steps = section_lines(t.path / "README.md", "下一步")
        for line in steps[:LIST_STEPS]:
            print(f"    下一步 {brief(line)}")
        if len(steps) > LIST_STEPS:
            print(f"    ……還有 {len(steps) - LIST_STEPS} 項")
        if steps:
            print(f"    （每項只列開頭，全文在 {TRIPS}/{t.slug}/README.md）")
    return 0


LIST_STEPS = 8
BRIEF_CHARS = 70


def brief(line: str, limit: int = BRIEF_CHARS) -> str:
    """每個 session 開場的 status 都會印 list，所以每項只留開頭，省 context。"""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line.strip().removeprefix("- "))
    return text if len(text) <= limit else text[: limit - 1] + "…"


def prune_sessions(root: Path, remote: str, today: date) -> None:
    """刪除已併進 main、最後 commit 超過 SESSION_DAYS 天的 sessions/*。刪不掉就留到下次。"""
    cutoff = datetime.combine(today - timedelta(days=SESSION_DAYS), datetime.min.time()).timestamp()
    for ref, stamp in remote_sessions(root, remote):
        if stamp < cutoff and contains(root, ref, f"refs/remotes/{remote}/main"):
            branch = f"refs/heads/{SESSIONS}" + ref.rsplit("/" + SESSIONS, 1)[1]
            sha = checked_git(root, "rev-parse", ref).strip()
            # 只在遠端仍是抓到的那個 commit 時刪：期間有新 push 就留著
            run_git(root, "push", f"--force-with-lease={branch}:{sha}", remote, f":{branch}")


def sync_project(root: Path, target, today: date) -> bool:
    """project 模式：照 save 的方式在本地併入 main 與還沒進 main 的 sessions/*，先於升級判斷。
    回傳本地是否有 main 沒有的 commit，有的話由 cmd_status 交給 save 驗證並推送。"""
    pull_main(root, target, git_path(root, "seasoningway-sync"))
    if run_git(root, "show-ref", "--verify", "--quiet", target.tracking).returncode:
        return False  # 遠端還沒有 main：下一次 save 建立
    prune_sessions(root, target.remote, today)
    return not contains(root, "HEAD", target.tracking)


def sync_status(root: Path, mode: str, today: date) -> bool:
    """快轉同步；回傳 project 模式是否還要 save 併回。"""
    if error := git_repo_problem(root):
        raise Problem(error)
    if operation := active_operation(root):
        raise Problem(f"Git 正在執行 {operation}，請先結束這個操作")
    enable_hooks(root)
    # 舊資料 repo 剛下載的 sw.py 和它建的 .venv/（舊 .gitignore 沒有 /.venv/）不擋同步和自動升級：
    # 升級會補上 .gitignore 的 /.venv/，保存時收進 sw.py
    launcher, path = adapter_files(__version__)[LAUNCHER], root / LAUNCHER
    untracked = names(checked_git(root, "ls-files", "-z", "--others", "--exclude-standard"))
    downloaded = LAUNCHER in untracked and adapter_state(path, launcher) is State.SAME
    blocking = {name for name in untracked if not name.startswith(f"{VENV}/")} - ({LAUNCHER} if downloaded else set())
    if blocking or checked_git(root, "status", "--porcelain", "-z", "--untracked-files=no"):
        raise Problem("工作區有未保存的改動，請先處理")
    target = sync_target(root, mode)
    if not target:
        return False
    if target.project:
        return sync_project(root, target, today)
    git_sync(root, "fetch", target.remote, target.ref)
    # 遠端已追蹤 sw.py 時，Git 不覆蓋未追蹤的同名檔，快轉會失敗：抓完才移開，網路重試時 sw.py 還在
    moved = downloaded and not run_git(root, "cat-file", "-e", f"FETCH_HEAD:{LAUNCHER}").returncode
    if moved:
        path.unlink()
    try:
        checked_git(root, "merge", "--ff-only", "FETCH_HEAD")
    finally:
        if moved and not path.exists():  # 快轉失敗
            write_text(path, launcher)
    return False


def version_key(text: str) -> tuple[int, ...] | None:
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", text)
    return tuple(map(int, match.groups())) if match else None


def editable_install() -> bool:
    """從原始碼或可編輯安裝執行時，版本號可能還沒發布，不自動升級。"""
    try:
        text = metadata.distribution("seasoningway").read_text("direct_url.json")
    except metadata.PackageNotFoundError:
        return True
    try:
        info = json.loads(text or "{}")
    except ValueError:
        return False
    return isinstance(info, dict) and isinstance(info.get("dir_info"), dict) and bool(info["dir_info"].get("editable"))


def upgrade_due(cfg: Config) -> bool:
    """安裝的引擎是已發布、且比 engine 新的版本。"""
    pinned, installed = version_key(cfg.engine), version_key(__version__)
    return bool(pinned and installed and installed > pinned) and not editable_install()


def auto_upgrade(root: Path, today: date) -> str | None:
    cfg = load_config(root, validate=False)  # 剛快轉同步過，可能已由別處升級
    if not upgrade_due(cfg):
        return engine_warning(cfg)
    try:
        upgrade_repo(root)
    except (Problem, OSError, UnicodeError) as error:
        raise Problem(f"自動升級到引擎 {__version__} 沒有完成：{error}") from error
    try:
        cmd_save(argparse.Namespace(check=False, message=f"升級引擎到 {__version__}"), root, today)
    except Problem as error:
        raise Problem(f"已自動升級到引擎 {__version__}，但保存失敗：{error}\n修正後執行 {RUN} save") from error
    return f"已自動把資料 repo 從引擎 {cfg.engine} 升級到 {__version__} 並保存"


def cmd_status(args, root: Path, today: date) -> int:
    print("[旅程 repo]")
    cfg, config_errors = config_problems(root)
    notes = []
    # 格式較舊只是還沒 migrate，upgrade 會一起處理；其他設定問題先修
    due = upgrade_due(cfg) and (not config_errors or 0 < cfg.format < FORMAT)
    # 沒有 Git 作者時升級了也保存不了，先不改檔；開場就提醒，讓 agent 先問使用者
    identity = None if git_repo_problem(root) else identity_problem(root)
    if identity:
        notes.append(f"還沒自動升級到引擎 {__version__}：{identity}" if due else identity)
    upgrade = due and not identity
    if not due and (warning := engine_warning(cfg)):
        notes.append(warning)
    elif upgrade or not config_errors:
        try:
            pending = sync_status(root, cfg.git_mode or "local", today)
        except Problem as error:
            notes.append(f"還沒自動升級到引擎 {__version__}：{error}" if upgrade else str(error))
        else:
            if upgrade:
                try:
                    notes.append(auto_upgrade(root, today))
                except Problem as error:
                    notes.append(str(error))
            # 併入的 commit 還沒推（沒有升級、升級不必保存或升級失敗）：工作區乾淨就保存推送
            if pending and not dirty(root) and not contains(root, "HEAD", "refs/remotes/origin/main"):
                try:
                    cmd_save(argparse.Namespace(check=False, message="併回其他對話的保存"), root, today)
                except Problem as error:
                    notes.append(f"併回其他對話的保存沒有完成：{error}")
    notes = [note for note in notes if note]
    print_active_trips(root)
    problems, warnings = run_check(root, today)
    print_issues(problems, notes + warnings)
    return int(bool(problems))
