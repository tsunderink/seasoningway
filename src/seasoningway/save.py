"""驗證並依資料 repo 的 Git 設定保存。"""
from datetime import date
from pathlib import Path

from . import __version__
from .adapters import GIT_EVENTS, State, adapter_files, adapter_path, adapter_state, gitignore_update, project_files
from .checks import print_issues, run_check
from .common import CONFIG, OUT, PROFILE, RUN, TRIPS, Problem, data_path
from .config import config_problems, engine_warning
from .files import write_text
from .gitops import (Target, active_operation, checked_git, dirty, enable_hooks, git_path, git_repo_problem,
                     git_sync, identity_problem, run_git, session_ref, sync_target, unmerged, unmerged_sessions,
                     unpushed_count)
from .pii import scan_text


def names(text: str) -> set[str]:
    return set(filter(None, text.split("\0")))


def bootstrap_paths(root: Path, paths: set[str]) -> set[str]:
    """允許 init、upgrade 新增的原版轉接檔和初始化用的 Git 設定檔。"""
    candidates = {p for p in paths if adapter_path(p) or p in (".gitignore", ".gitattributes")}
    if not candidates:
        return set()
    expected = {**project_files(), **adapter_files(__version__)}
    allowed = {p for p in candidates if p in expected and adapter_state(root / p, expected[p]) is State.SAME}
    if ".gitignore" in candidates - allowed and adapter_state(root / ".gitignore") is not State.IRREGULAR:
        try:
            if gitignore_update(root) is None:  # init 前就有的自訂 .gitignore，init 補齊了範本的規則
                allowed.add(".gitignore")
        except Problem:
            pass
    return allowed


def new_paths(root: Path) -> set[str]:
    untracked = names(checked_git(root, "ls-files", "-z", "--others", "--exclude-standard"))
    added = names(checked_git(root, "diff", "--cached", "--name-only", "--no-renames", "--diff-filter=A", "-z"))
    return untracked | added


def check_paths(root: Path) -> set[str]:
    if checked_git(root, "ls-files", "-z", "--", OUT):
        raise Problem(f"{OUT}/ 有已追蹤的產物：請先從 Git 索引移除並保留本地檔案")
    paths = new_paths(root)
    outside = {path for path in paths if not data_path(path)} - bootstrap_paths(root, paths)
    adapters = outside & set(adapter_files(__version__))  # 這版不產生的路徑 upgrade 不會還原，照一般新檔提示
    if adapters:
        raise Problem(f"新增的轉接檔和這版引擎產生的不同，執行 {RUN} upgrade 還原；個人規則寫在 profile/：\n"
                      + "\n".join(sorted(adapters)))
    if outside:
        raise Problem("資料路徑外有新檔，請移到資料路徑內或加到 .gitignore：\n" + "\n".join(sorted(outside)))
    return paths


def commit_message(paths: set[str], note: str | None) -> str:
    trips = sorted({p.split("/")[1] for p in paths if p.startswith(f"{TRIPS}/")})
    kinds = set()
    for path in paths:
        parts = path.split("/")
        if path == CONFIG:
            kinds.add("設定")
        elif parts[0] == PROFILE:
            kinds.add("偏好與心得")
        elif parts[0] == TRIPS:
            name = parts[2].lower() if len(parts) > 2 else ""
            kinds.add({
                "readme.md": "旅程說明", "budget.json": "預算", "bookings.json": "預訂",
                "itinerary.json": "行程", "places": "地點", "research": "研究",
                "cache": "快取", "map": "地圖", "published.json": "發布紀錄",
            }.get(name, "旅程檔案"))
        else:
            kinds.add("其他已追蹤檔案")
    subject = "保存" + (" " + "、".join(trips) if trips else "旅程資料") + "（" + "、".join(sorted(kinds)) + "）"
    return subject + (f"\n\n{note.strip()}" if note and note.strip() else "")


def commit_changes(root: Path, paths: set[str], note: str | None) -> bool:
    checked_git(root, "add", "-u")
    existing = sorted(path for path in paths if (root / path).exists() or (root / path).is_symlink())
    if existing:
        checked_git(root, "--literal-pathspecs", "add", "--", *existing)
    if (root / ".githooks").is_dir():
        hooks = (f".githooks/{name}" for name in GIT_EVENTS)
        entries = checked_git(root, "ls-files", "--stage", "-z", "--", *hooks)
        # Windows 的 chmod 不會把執行權寫進 Git，明確更新索引供其他平台使用。
        scripts = [entry.split("\t", 1)[1] for entry in entries.split("\0") if entry.startswith("100644 ")]
        if scripts:
            checked_git(root, "update-index", "--chmod=+x", "--", *scripts)
    staged = names(checked_git(root, "diff", "--cached", "--name-only", "--no-renames", "-z"))
    if not staged:
        return False
    checked_git(root, "commit", "-m", commit_message(staged, note))
    return True


def verify_data(root: Path, today: date) -> None:
    problems, warnings = run_check(root, today)
    mismatch = engine_warning(config_problems(root)[0])
    if mismatch:
        problems.append(mismatch)
    print_issues(problems, warnings)
    if problems:
        raise Problem("資料驗證未通過")


def sync_failure(root: Path, operation: str, error: Problem) -> Problem:
    pending = unmerged(root)
    detail = "\n".join(pending) if pending else str(error)
    return Problem(f"{operation} 尚未完成，整合衝突並確認驗證通過後再執行 {RUN} save\n{detail}")


def continue_sync(root: Path, operation: str, marker: Path) -> None:
    kind = "rebase" if operation.startswith("rebase") else operation
    if kind not in ("rebase", "merge") or not marker.is_file() or marker.read_text(encoding="utf-8").strip() != kind:
        raise Problem(f"Git 正在執行 {operation}：請先處理這個操作")
    pending = unmerged(root)
    if pending:
        checked_git(root, "--literal-pathspecs", "add", "-A", "--", *pending)
    try:
        checked_git(root, kind, "--continue")
    except Problem as error:
        if active_operation(root):
            raise sync_failure(root, kind, error) from None
        raise
    marker.unlink(missing_ok=True)


def synced(root: Path, kind: str, marker: Path, *args: str) -> None:
    """執行 pull 或 merge；衝突時留下 marker，讓下一次 save 接續。"""
    write_text(marker, kind + "\n")
    try:
        git_sync(root, *args)
    except Problem as error:
        if active_operation(root):
            raise sync_failure(root, kind, error) from None
        raise
    finally:
        if not active_operation(root):
            marker.unlink(missing_ok=True)


def pull_main(root: Path, target: Target, marker: Path) -> None:
    git_sync(root, "fetch", "--prune", target.remote)
    if not run_git(root, "show-ref", "--verify", "--quiet", target.tracking).returncode:
        merges = checked_git(root, "rev-list", "--merges", f"{target.tracking}..HEAD")
        # 已推到 sessions/* 但被蓋出 main 的 commit 不會被改寫：pull --rebase 依追蹤分支的 reflog 找分岔點
        kind = "merge" if merges.strip() else "rebase"
        flags = ["--no-rebase", "--ff", "--no-edit"] if kind == "merge" else ["--rebase"]
        synced(root, kind, marker, "pull", *flags, target.remote, "main")
    # 遠端還沒有 main 時不必合併，push 直接建立
    if target.project:
        # 同時 push 時資料夾後寫者勝，main 可能蓋掉別人的 commit；它仍在對方的 sessions/*，在這裡併回
        for ref in unmerged_sessions(root, target):
            synced(root, "merge", marker, "merge", "--no-edit", ref)


def save_check(root: Path, today: date) -> int:
    problems, warnings = run_check(root, today)
    cfg, config_errors = config_problems(root)
    if mismatch := engine_warning(cfg):
        problems.append(mismatch)
    if error := git_repo_problem(root):
        problems.append(error)
    else:
        if identity := identity_problem(root):
            problems.append(identity)
        if operation := active_operation(root):
            problems.append(f"Git 正在執行 {operation}")
        if dirty(root):
            problems.append("有未保存的改動或新檔案")
        if not operation and not config_errors:
            try:
                target = sync_target(root, cfg.git_mode or "local")
                if target and (count := unpushed_count(root, target)):
                    problems.append(f"有 {count} 個 commit 還沒推到 {target.remote}/{target.ref.removeprefix('refs/heads/')}")
            except Problem as error:
                problems.append(str(error))
    print_issues(problems, warnings)
    if not problems:
        print("save --check 通過")
    return int(bool(problems))


def cmd_save(args, root: Path, today: date) -> int:
    if args.check:
        return save_check(root, today)
    if args.message and scan_text(args.message):
        raise Problem("commit 附註含疑似個資，請移除")
    verify_data(root, today)
    if error := git_repo_problem(root):
        raise Problem(error)
    # 在 git add 和繼續 rebase、merge 之前檢查，失敗時不會停在做到一半
    if error := identity_problem(root):
        raise Problem(error)

    cfg, _ = config_problems(root)
    mode = cfg.git_mode or "local"
    marker = git_path(root, "seasoningway-sync")
    paths = check_paths(root)
    if operation := active_operation(root):
        if mode != "main":
            raise Problem(f"Git 正在執行 {operation}：請先處理這個操作")
        continue_sync(root, operation, marker)
        verify_data(root, today)
        paths = check_paths(root)
    else:
        marker.unlink(missing_ok=True)
    target = sync_target(root, mode)
    enable_hooks(root)
    committed = commit_changes(root, paths, args.message)

    if target and not run_git(root, "rev-parse", "--verify", "--quiet", "HEAD").returncode:
        if mode == "main":
            pull_main(root, target, marker)
            verify_data(root, today)
        session = session_ref(root) if target.project else None
        # session 分支上次沒推上（main 推上了）時也要補推，否則 main 被蓋掉後就沒有分支指著這些 commit
        lagging = session and run_git(root, "rev-parse", "--verify", "--quiet",
                                      f"refs/remotes/{target.remote}/{session.removeprefix('refs/heads/')}"
                                      ).stdout.strip() != checked_git(root, "rev-parse", "HEAD").strip()
        if unpushed_count(root, target) or lagging:
            refs = [f"HEAD:{target.ref}"] + ([f"HEAD:{session}"] if session else [])
            git_sync(root, "push", target.remote, *refs)
    print("已保存旅程資料" if committed or target else "沒有需要保存的改動")
    return 0
