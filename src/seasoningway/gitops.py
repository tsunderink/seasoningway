"""讀取 Git 狀態、執行同步與掃描檔案。"""
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from . import storage
from .common import OUT, VENV, Problem


def files_to_scan(root: Path) -> list[Path]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root, capture_output=True, check=True,
        ).stdout.decode("utf-8")
        names = [n for n in out.split("\0") if n]
    except (OSError, subprocess.CalledProcessError):
        names = [p.relative_to(root).as_posix() for p in root.rglob("*")
                 if p.is_file() and not {".git", VENV} & set(p.relative_to(root).parts)]
    names = sorted(set(names))
    return [root / n for n in names if n.split("/")[0] != OUT and (root / n).is_file()]


HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)")
GIT_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def diff_path(header: str) -> str | None:
    """diff 的「+++ b/路徑」標頭裡的路徑。含空白的路徑後面多一個 tab；含引號、反斜線、控制字元的
    整個加上引號、用 C 的跳脫寫法。刪掉的檔（+++ /dev/null）回傳 None。"""
    name = header[4:].removesuffix("\t")
    if name.startswith('"') and name.endswith('"'):
        out, body, i = bytearray(), name[1:-1], 0
        while i < len(body):
            if body[i] == "\\" and body[i + 1:i + 2] in GIT_ESCAPES:
                out.append(GIT_ESCAPES[body[i + 1]])
                i += 2
            elif body[i] == "\\":  # 八進位的位元組，例如 \303
                out.append(int(body[i + 1:i + 4], 8))
                i += 4
            else:
                out += body[i].encode("utf-8")
                i += 1
        name = out.decode("utf-8", "replace")
    return name[2:] if name.startswith("b/") else None


def added_lines(root: Path, sha: str) -> dict[str, list[tuple[int, str]]]:
    """commit 新增的文字，按路徑分組，附上行號。"""
    diff = checked_git(root, "-c", "core.quotePath=false", "diff-tree", "--root", "-r", "-p", "-U0",
                       "--diff-merges=first-parent", "--no-renames", "--no-ext-diff", "--no-textconv",
                       "--no-commit-id", "--no-color", sha)
    added: dict[str, list[tuple[int, str]]] = {}
    path, header, n = None, False, 0
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            path, header = None, True
        elif header and line.startswith("+++ "):
            path = diff_path(line)
        elif m := HUNK_RE.match(line):
            header, n = False, int(m[1])
        elif not header and path and line.startswith("+"):
            added.setdefault(path, []).append((n, line[1:]))
            n += 1
    return added


def run_git(root: Path, *args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never",
           "GIT_OPTIONAL_LOCKS": "0", "GIT_EDITOR": "true"}
    try:
        return subprocess.run(["git", *args], cwd=root, env=env, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        return subprocess.CompletedProcess(args, 1, "", str(error))


def git_error(args: tuple[str, ...], result: subprocess.CompletedProcess[str]) -> Problem:
    detail = (result.stderr or result.stdout).strip() or f"結束碼 {result.returncode}"
    return Problem(f"git {args[0]} 失敗：{detail}")


def checked_git(root: Path, *args: str) -> str:
    result = run_git(root, *args)
    if result.returncode:
        raise git_error(args, result)
    return result.stdout


NETWORK_ERRORS = ("could not resolve", "failed to connect", "connection refused", "connection reset",
                  "connection timed out", "operation timed out", "timed out after", "remote end hung up",
                  "network is unreachable", "temporary failure", "http 502", "http 503", "http 504")


def git_sync(root: Path, *args: str) -> None:
    for attempt in range(5):
        result = run_git(root, *args)
        if not result.returncode:
            return
        detail = (result.stderr + result.stdout).lower()
        if attempt == 4 or not any(error in detail for error in NETWORK_ERRORS):
            raise git_error(args, result)
        time.sleep(2 ** attempt)


def git_repo_problem(root: Path) -> str | None:
    result = run_git(root, "rev-parse", "--show-toplevel")
    if result.returncode or Path(result.stdout.strip()).resolve() != root.resolve():
        return "資料根目錄必須是 Git 工作區的根目錄"
    return None


IDENTITY_PROBLEM = ('Git 沒有設定作者：請使用者決定名字和 email，執行 `git config --global user.name "…"` 和 '
                    '`git config --global user.email "…"`（只用於這個 repo 時去掉 `--global`）。不要自行填入。')


def identity_problem(root: Path) -> str | None:
    """commit、rebase、merge 都要作者；沒有時在動到任何檔案前先停下。"""
    if any(run_git(root, "var", name).returncode for name in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT")):
        return IDENTITY_PROBLEM
    return None


def enable_hooks(root: Path) -> None:
    """有 .githooks/ 時讓 Git 用它。已經設好就不寫：.git 唯讀時（例如沙箱）才不會每次都失敗。"""
    if not (root / ".githooks").is_dir():
        return
    if run_git(root, "config", "--local", "--get", "core.hooksPath").stdout.strip() != ".githooks":
        checked_git(root, "config", "--local", "core.hooksPath", ".githooks")


def git_path(root: Path, name: str) -> Path:
    path = checked_git(root, "rev-parse", "--git-path", name).strip()
    return root / path


def active_operation(root: Path) -> str | None:
    for path, kind in (("rebase-merge", "rebase"), ("rebase-apply", "rebase"),
                       ("MERGE_HEAD", "merge"), ("CHERRY_PICK_HEAD", "cherry-pick"),
                       ("REVERT_HEAD", "revert")):
        if git_path(root, path).exists():
            return kind
    return None


def dirty(root: Path) -> bool:
    return bool(checked_git(root, "status", "--porcelain", "-z", "--untracked-files=all"))


def unmerged(root: Path) -> list[str]:
    return sorted(filter(None, checked_git(root, "diff", "--name-only", "--diff-filter=U", "-z").split("\0")))


@dataclass
class Target:
    remote: str
    ref: str
    tracking: str
    project: bool = False  # origin 是 project 資料夾裡的 data.git：push 時一併更新 sessions/<名稱>


def trust(path: Path) -> None:
    """project 資料夾的檔案擁有者與容器使用者不同，Git 要列在全域的 safe.directory 才肯讀寫（-c 無效）。"""
    cwd = path.parent if path.parent.is_dir() else Path.cwd()
    current = run_git(cwd, "config", "--global", "--get-all", "safe.directory").stdout.splitlines()
    for value in dict.fromkeys((path.as_posix(), path.resolve().as_posix())):
        if value not in current:
            checked_git(cwd, "config", "--global", "--add", "safe.directory", value)


def distrust(path: Path) -> None:
    """移除 trust 加進全域 safe.directory 的暫存路徑；移除失敗（例如 Git 2.30 以前沒有 --fixed-value）只提醒。"""
    for value in dict.fromkeys((path.as_posix(), path.resolve().as_posix())):
        result = run_git(Path.cwd(), "config", "--global", "--fixed-value", "--unset-all", "safe.directory", value)
        if result.returncode not in (0, 5):  # 5：本來就沒有這一行
            print(f"提醒：沒能從 Git 全域設定的 safe.directory 移除 {value}（{result.stderr.strip()}），"
                  "可以用 git config --global --edit 手動刪掉那一行", file=sys.stderr)


def sync_target(root: Path, mode: str) -> Target | None:
    """依 git.mode 決定保存到哪個遠端分支；local 不同步，回傳 None。"""
    if mode == "local":
        return None
    branch = checked_git(root, "branch", "--show-current").strip()
    if mode == "main":
        if branch != "main":
            raise Problem("git.mode = main：請先切到 main")
        project = storage.is_project_url(checked_git(root, "remote", "get-url", "origin"), root)
        if project:
            if not storage.data_git().is_dir():
                raise Problem(storage.outside_project())
            trust(storage.data_git())
        return Target("origin", "refs/heads/main", "refs/remotes/origin/main", project)
    if not branch:
        raise Problem("git.mode = branch：目前是 detached HEAD，請先切到要保存的分支")
    tracking = checked_git(root, "for-each-ref", "--format=%(upstream)%00%(upstream:remotename)%00%(upstream:remoteref)",
                           f"refs/heads/{branch}").strip().split("\0")
    if len(tracking) != 3 or not all(tracking):
        raise Problem(f"{branch} 還沒有 upstream：請先設定這個分支的 upstream")
    if tracking[1] == ".":  # upstream 是本機分支：push 只會更新本機，資料沒到遠端
        raise Problem(f"{branch} 的 upstream 是本機分支 {tracking[2].removeprefix('refs/heads/')}，保存不會推到遠端："
                      f"把 upstream 改成遠端的分支（git branch -u <遠端>/<分支>）")
    return Target(tracking[1], tracking[2], tracking[0])


def unpushed_count(root: Path, target: Target) -> int:
    if run_git(root, "rev-parse", "--verify", "--quiet", "HEAD").returncode:
        return 0
    has_tracking = not run_git(root, "show-ref", "--verify", "--quiet", target.tracking).returncode
    exclude = ["--not", target.tracking] if has_tracking else []
    return int(checked_git(root, "rev-list", "--count", "HEAD", *exclude).strip())


def session_ref(root: Path) -> str:
    """這個 clone 專屬的遠端分支，第一次 push 時取隨機名稱，記在本機 Git 設定。"""
    name = run_git(root, "config", "--local", "--get", storage.SESSION_KEY).stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{8}", name):
        import secrets
        name = secrets.token_hex(4)
        checked_git(root, "config", "--local", storage.SESSION_KEY, name)
    return f"refs/heads/{storage.SESSIONS}{name}"


def remote_sessions(root: Path, remote: str) -> list[tuple[str, int]]:
    """抓取過的 sessions/* 追蹤分支與最後 commit 的時間（Unix 秒）。"""
    out = checked_git(root, "for-each-ref", "--format=%(refname)%00%(committerdate:unix)",
                      f"refs/remotes/{remote}/{storage.SESSIONS}")
    return [(ref, int(stamp)) for ref, stamp in (line.split("\0") for line in out.splitlines() if line)]


def contains(root: Path, ancestor: str, descendant: str) -> bool:
    return not run_git(root, "merge-base", "--is-ancestor", ancestor, descendant).returncode


def unmerged_sessions(root: Path, target: Target, into: str = "HEAD") -> list[str]:
    return [ref for ref, _ in remote_sessions(root, target.remote) if not contains(root, ref, into)]
