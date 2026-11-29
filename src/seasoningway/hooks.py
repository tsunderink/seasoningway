"""git hooks 的檢查，以及舊版 Claude Code、Codex hooks 的相容處理。"""
import io
import json
import os
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from .adapters import GIT_EVENTS
from .checks import cmd_check
from .common import CONFIG, OUT, Problem
from .config import find_root
from .gitops import checked_git, git_repo_problem, run_git
from .pii import added_pii, scan_text
from .status import cmd_status

# 0.5.0 起不再產生 Claude、Codex 的 hooks。還沒 upgrade 的資料 repo 仍會呼叫這些事件；
# 參數解析失敗會以代碼 2 結束，Claude 會當成阻擋，所以保留到 0.7.0 再移除。
LEGACY_EVENTS = ("session-start", "pre-edit", "post-edit", "stop")
GIT_OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def read_payload() -> dict:
    try:
        stream = sys.stdin
        text = stream.buffer.read().decode("utf-8-sig") if hasattr(stream, "buffer") else stream.read()
        payload = json.loads(text) if text.strip() else {}
    except (OSError, UnicodeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def legacy_agent_hook(args, root: Path | None, today) -> int:
    """session-start 照舊執行 status，讓舊 repo 自動升級並拿掉 hooks；其他事件什麼都不做。"""
    tool = args.tool
    if args.event != "session-start":
        if tool == "codex":
            print("{}")
        return 0
    payload = read_payload()
    try:
        project = os.environ.get("CLAUDE_PROJECT_DIR") if tool == "claude" else None
        cwd = Path(payload.get("cwd") or project or root or Path.cwd()).resolve()
        root = root or find_root(Path(project) if project else cwd)
        if root is None:
            text = f"找不到 {CONFIG}，可用 seasoningway init 建立資料 repo。"
        else:
            output = io.StringIO()
            with redirect_stdout(output):
                cmd_status(args, root, today)
            text = output.getvalue().rstrip()
    except (Problem, OSError, UnicodeError, KeyError, TypeError, ValueError) as error:
        text = f"seasoningway hook session-start 無法完成：{error}"
    if tool == "codex":
        # ASCII JSON 可經 Windows 的 PowerShell 管線而保留中文內容。
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
    else:
        print(text)
    return 0


def pre_commit(args, root: Path, today) -> int:
    if checked_git(root, "ls-files", "-z", "--", OUT):
        raise Problem(f"不能提交 {OUT}/ 裡的產物")
    with TemporaryDirectory(prefix="seasoningway-index-") as folder:
        # 驗證索引快照，避免未暫存的修正掩蓋即將提交的問題。
        checked_git(root, "checkout-index", "--all", "--ignore-skip-worktree-bits", f"--prefix={Path(folder).as_posix()}/")
        return cmd_check(args, Path(folder), today)


def pre_push(root: Path, remote: str, updates: str) -> int:
    commits = set()
    tracking = f"--remotes={remote}" if remote and not run_git(root, "remote", "get-url", remote).returncode else None
    for line in updates.splitlines():
        fields = line.split()
        if len(fields) != 4 or not all(GIT_OID.fullmatch(fields[i]) for i in (1, 3)):
            raise Problem("Git pre-push 收到無效的 ref 更新")
        ref, local, _, previous = fields
        if not local.strip("0"):  # 刪除遠端 ref
            continue
        old = f"{previous}^{{commit}}"
        known = previous.strip("0") and not run_git(root, "cat-file", "-e", old).returncode
        tip = run_git(root, "rev-parse", "--verify", f"{local}^{{commit}}")
        if tip.returncode:
            if ref.startswith("refs/tags/") and not run_git(root, "cat-file", "-e", local).returncode:
                continue  # 非 commit 的 tag 沒有 commit 可以掃描
            raise Problem(f"無法讀取 {ref} 要推送的 commit")
        exclude = ([tracking] if tracking else []) + ([old] if known else [])
        commits.update(checked_git(root, "rev-list", tip.stdout.strip(), "--not", *exclude).splitlines())
    problems = []
    for sha in sorted(commits):
        message = checked_git(root, "show", "-s", "--format=%B", sha)
        hits = added_pii(root, sha) + [f"commit 訊息第 {n} 行：{kind}" for n, kind in scan_text(message)]
        problems += [f"{sha[:12]} {hit}" for hit in hits]
    for problem in problems:
        print(f"pre-push：疑似個資 {problem}", file=sys.stderr)
    return int(bool(problems))


def cmd_hook(args, root: Path | None, today) -> int:
    events = GIT_EVENTS if args.tool == "git" else LEGACY_EVENTS
    if args.event not in events:
        raise Problem(f"hook {args.tool} 支援的事件：{'、'.join(events)}")
    if args.tool != "git":
        return legacy_agent_hook(args, root, today)
    root = root or find_root(Path.cwd())
    if root is None:
        raise Problem(f"找不到 {CONFIG}")
    if error := git_repo_problem(root):
        raise Problem(error)
    if args.event == "pre-commit":
        return pre_commit(args, root, today)
    return pre_push(root, args.hook_args[0] if args.hook_args else "", sys.stdin.read())
