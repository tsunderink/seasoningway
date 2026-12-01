"""建立資料 repo，並從同一份流程產生各工具的轉接檔。"""
import errno
import json
import os
import re
import shutil
import sys
import tomllib
from enum import Enum
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import __version__, config, storage
from .common import CONFIG, LAUNCHER, RUN, TRIPS, VENV, Problem
from .files import replace_paths, write_text
from .gitops import checked_git, enable_hooks, git_repo_problem, identity_problem, run_git, trust, \
    distrust
from .guides import TOPICS, guide
from .project import OLDEST, TEMPLATES, migrate, template_files

GENERATED = "由 seasoningway 產生，不要手改"
CLAUDE_SETTINGS = ".claude/settings.json"
# 不再產生，但仍屬轉接檔路徑，讓 upgrade 刪掉舊版產生的檔案。
RETIRED_FILES = (".codex/hooks.json",)
GIT_EVENTS = ("pre-commit", "pre-push")
AGENTS = {
    "spot-scout": (
        "蒐集一個地區的候選景點和餐廳，每個地點寫成一份地點檔。",
        "WebSearch, WebFetch, Read, Grep, Glob",
        "scout",
        "依主 session 指定的地區，照下方「蒐集一個地區」和「回報」執行。"
        "你不寫檔：地點檔的內容放在回報裡，由主 session 寫入。",
    ),
    "fact-checker": (
        "重查筆記和資料檔裡過期或待確認的事實，更新內容和查詢日期。",
        "WebSearch, WebFetch, Read, Grep, Glob",
        "recheck",
        "依主 session 指定的範圍，照下方「重查做法」「分工」「回報」執行。"
        "你不寫檔：修改放在回報裡，由主 session 寫入。",
    ),
    "page-checker": (
        "在手機、平板和桌面尺寸操作產生的網頁，截圖並回報。",
        "Bash, Read, Write, Glob, Grep",
        "check-page",
        f"執行 {RUN} guide check-page，照其中的「檢查做法」「分工」「回報」執行。"
        "腳本與截圖放在 repo 外的暫存目錄。",
    ),
}
SKILL_DIRS = (".agents/skills", ".claude/skills")
ADAPTER_DIRS = (".claude/agents", ".codex/agents", ".githooks", *SKILL_DIRS)
ADAPTER_FILES = ("AGENTS.md", "CLAUDE.md", LAUNCHER, ".github/workflows/check.yml", CLAUDE_SETTINGS, *RETIRED_FILES)
ENGINE_LINE = re.compile(
    r"""(?m)^([ \t]*(?:engine|"engine"|'engine')[ \t]*=[ \t]*)(?:"(?:\\.|[^"\\\n])*"|'[^'\n]*')(?=[ \t]*(?:#|$))"""
)


def claude_settings() -> dict:
    # JSON 沒有註解，產生標記放在 Claude 不認得但會略過的 $comment。
    return {"$comment": GENERATED, "permissions": {
        # Claude Code 在 Windows 用 Git Bash，路徑寫斜線
        "allow": ["Bash(python3 sw.py:*)", "Bash(py sw.py:*)",
                  "Bash(.venv/bin/python sw.py:*)", "Bash(.venv/Scripts/python.exe sw.py:*)"],
        "deny": [
            "mcp__claude-in-chrome__*",
            "mcp__Claude_Browser__*",
            "mcp__computer-use__*",
            "mcp__remote-devices__Claude_Browser*",
            "mcp__remote-devices__computer*",
        ],
    }}


def template(resource: str, **values: str) -> str:
    text = TEMPLATES.joinpath("adapters", resource).read_text(encoding="utf-8")
    fields = {"generated": GENERATED, **values}
    return re.sub(r"\{\{(\w+)\}\}", lambda match: fields[match[1]], text)


def adapter_files(engine: str) -> dict[str, str]:
    topics = "\n".join(f"- {topic}：{description}" for topic, description in TOPICS.items())
    result = {
        "AGENTS.md": template("AGENTS.md", topics=topics),
        "CLAUDE.md": template("CLAUDE.md"),
        LAUNCHER: template(LAUNCHER),
        ".github/workflows/check.yml": template("check.yml", engine=engine),
    }
    result[CLAUDE_SETTINGS] = json.dumps(claude_settings(), ensure_ascii=False, indent=2) + "\n"
    for event in GIT_EVENTS:
        result[f".githooks/{event}"] = template("git-hook.sh", event=event)
    for name, description in TOPICS.items():
        for folder in SKILL_DIRS:
            result[f"{folder}/{name}/SKILL.md"] = template("skill.md", name=name, description=description)
    for name, (description, tools, topic, instructions) in AGENTS.items():
        no_shell = name != "page-checker"
        if no_shell:
            instructions += "\n\n" + guide(topic).rstrip()
        result[f".claude/agents/{name}.md"] = template(
            "claude-agent.md", name=name, description=description, tools=tools, instructions=instructions,
        )
        fields = {"name": name, "description": description, "developer_instructions": instructions}
        if no_shell:
            fields["web_search"] = "live"
        toml = "\n".join(f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in fields.items())
        features = "\n[features]\nshell_tool = false\n" if no_shell else ""
        result[f".codex/agents/{name}.toml"] = f"# {GENERATED}\n{toml}\n{features}"
    return result


class State(Enum):
    """一個路徑相對於這版引擎產生的內容。"""
    SAME = "same"  # 逐位元組相同
    MARKED = "marked"  # 含產生標記但內容不同：舊版產生的，或被改過
    CUSTOM = "custom"  # 不含產生標記
    MISSING = "missing"
    IRREGULAR = "irregular"  # 連結，或不是一般檔案


def adapter_state(path: Path, expected: str | None = None) -> State:
    """check、init、upgrade 判斷轉接檔，save 收新增的轉接檔與 Git 設定檔，status 認下載的 sw.py，都用這裡的結果。

    只比對位元組，不解碼也不轉換換行：不是 UTF-8 的檔案照樣判定，CRLF 版本算內容不同。
    expected 是這版引擎為該路徑產生的內容；這版不產生的路徑不傳。
    """
    if path.is_symlink() or path.is_junction():
        return State.IRREGULAR
    if not path.exists():
        return State.MISSING
    if not path.is_file():
        return State.IRREGULAR
    data = path.read_bytes()
    if expected is not None and data == expected.encode("utf-8"):
        return State.SAME
    return State.MARKED if GENERATED.encode("utf-8") in data else State.CUSTOM


def adapter_problems(root: Path, engine: str) -> list[str]:
    """轉接檔要和這版引擎產生的逐位元組相同。engine 不是這版時內容本來就可能不同，交給版本提醒。

    還沒有任何產生的轉接檔（例如還沒 init 的目錄）時不比對。
    """
    if engine != __version__:
        return []
    states = {name: adapter_state(root / name, text) for name, text in adapter_files(__version__).items()}
    if not any(state in (State.SAME, State.MARKED) for state in states.values()):
        return []
    restore = f"執行 {RUN} upgrade 還原；個人規則寫在 profile/"
    messages = {
        State.IRREGULAR: f"：不是一般檔案，刪掉後{restore}",
        State.MISSING: f" 不見了，{restore}",
        State.MARKED: f" 被改過，{restore}",
        State.CUSTOM: f"：已有自訂檔案，請先備份並把個人規則移到 profile/，再執行 {RUN} upgrade",
    }
    problems = []
    for name, state in states.items():
        if linked := linked_parent(root, name):
            problems.append(f"{name}：上層的 {linked} 是連結，換成一般目錄後{restore}")
        elif state is not State.SAME:
            problems.append(name + messages[state])
        elif name.startswith(".githooks/") and os.name != "nt" and not os.stat(root / name).st_mode & 0o100:
            problems.append(f"{name}：沒有執行權限，Git 不會執行它；{restore}")  # Windows 由 save 寫進 Git 索引
    return list(dict.fromkeys(problems))


def linked_parent(root: Path, name: str) -> str | None:
    """轉接檔在 repo 內的上層目錄中，第一個是連結的（相對路徑）；都不是時回傳 None。"""
    for parent in reversed(Path(name).parents[:-1]):
        path = root / parent
        if path.is_symlink() or path.is_junction():
            return parent.as_posix()
    return None


def adapter_path(rel: str) -> bool:
    """這些路徑由 init、upgrade 維護，也保護資料 repo 過去產生的同類轉接檔。"""
    if os.name == "nt":
        rel = rel.lower()
        files = tuple(name.lower() for name in ADAPTER_FILES)
    else:
        files = ADAPTER_FILES
    return rel in files or rel.startswith(tuple(folder + "/" for folder in ADAPTER_DIRS))


def project_files() -> dict[str, str]:
    result = {}
    for name, source in template_files(TEMPLATES / "project"):
        path = f".{name}" if name.as_posix() == "gitignore" else name.as_posix()
        text = source.read_text(encoding="utf-8")
        if path == CONFIG:
            text = text.replace("{{engine}}", __version__).replace("format = 0", f"format = {config.FORMAT}")
        result[path] = text
    return result


def gitignore_update(root: Path) -> str | None:
    """缺 .gitignore 或缺少範本的規則時，回傳補上後的內容。"""
    path = safe_destination(root, ".gitignore")
    if not path.is_file():
        return project_files()[".gitignore"]
    data = path.read_bytes()
    lines = data.splitlines()
    missing = [line for line in project_files()[".gitignore"].splitlines() if line.encode("utf-8") not in lines]
    if not missing:
        return None
    try:
        previous = data.decode("utf-8")
    except UnicodeError:
        raise Problem(".gitignore：不是 UTF-8，無法補上忽略規則，請先轉成 UTF-8") from None
    return previous.rstrip("\n") + "\n" + "".join(f"{line}\n" for line in missing)


def safe_destination(root: Path, name: str) -> Path:
    path = root / name
    if path.is_symlink() or path.resolve() != path or any(
        part.is_symlink() or (part.exists() and not part.is_dir()) for part in path.parents if part != root
        and part.is_relative_to(root)
    ):
        raise Problem(f"{name}：無法寫入連結或非目錄的上層路徑")
    if path.exists() and not path.is_file():
        raise Problem(f"{name}：已有同名的非普通檔案")
    return path


def adapter_updates(root: Path) -> dict[str, str]:
    result = adapter_files(__version__)
    for name, text in result.items():
        if adapter_state(safe_destination(root, name), text) is State.CUSTOM:
            raise Problem(f"{name}：已有自訂檔案，請先備份並把個人規則移到 profile/")
    return result


def obsolete_adapters(root: Path, updates: dict[str, str]) -> tuple[list[str], list[str]]:
    """轉接檔路徑內這版不產生的檔案：含產生標記的要刪，其餘保留並提醒。"""
    current = {root / name for name in updates}
    candidates = {root / name for name in ADAPTER_FILES}
    for name in ADAPTER_DIRS:
        folder = root / name
        if folder.is_dir() and folder.resolve() == folder and not folder.is_symlink() and not folder.is_junction():
            pending = [folder]
            while pending:
                for path in pending.pop().iterdir():
                    if not (path.is_symlink() or path.is_junction()) and path.is_dir():
                        pending.append(path)
                    else:
                        candidates.add(path)

    obsolete, custom = [], []
    for path in sorted(candidates - current):
        state = State.IRREGULAR if path.resolve() != path else adapter_state(path)
        if state is State.MARKED:
            obsolete.append(path.relative_to(root).as_posix())
        elif state is not State.MISSING:
            custom.append(path.relative_to(root).as_posix())
    return obsolete, custom


def prune_adapter_dirs(root: Path, obsolete: list[str]) -> None:
    directories = set()
    for name in obsolete:
        for parent in Path(name).parents:
            rel = parent.as_posix()
            if rel in ADAPTER_DIRS or adapter_path(rel):
                directories.add(root / parent)
    for directory in sorted(directories, reverse=True):
        if directory.resolve() != directory or directory.is_symlink() or directory.is_junction():
            continue
        try:
            directory.rmdir()
        except OSError as error:
            if error.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT):
                raise


def write_files(root: Path, updates: dict[str, str], *, remove: tuple[str, ...] = ()) -> None:
    with TemporaryDirectory(prefix=".seasoningway-adapters-", dir=root) as folder:
        stage = Path(folder)
        paths = {}
        for index, (name, text) in enumerate(updates.items()):
            target = safe_destination(root, name)
            source = stage / str(index)
            source.write_text(text, encoding="utf-8", newline="\n")
            if name.startswith(".githooks/"):
                source.chmod(0o755)
            paths[source] = target
        replace_paths(stage, paths, remove=[safe_destination(root, name) for name in remove])


def initialize_git(root: Path) -> None:
    existing = run_git(root, "rev-parse", "--show-toplevel")
    if existing.returncode:
        if (root / ".git").exists():
            raise Problem("讀不到既有 Git 工作區，請先檢查 Git 設定")
        checked_git(root, "init", "--initial-branch=main")
    if error := git_repo_problem(root):
        raise Problem(error)


def engine_checkout(folder: Path) -> bool:
    """folder 是不是引擎原始碼的 clone（pyproject.toml 的專案名稱是 seasoningway）。"""
    try:
        project = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8")).get("project")
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        return False
    return isinstance(project, dict) and project.get("name") == "seasoningway"


def create_repo(root: Path, *, mode: str = "") -> None:
    """寫入轉接檔與資料範本，啟用 git hooks。新建的 seasoningway.toml 照 mode 設定 git.mode。"""
    if (root / CONFIG).exists():
        cfg = config.load_config(root)
        if cfg.engine != __version__ or cfg.format != config.FORMAT:
            raise Problem(f"{CONFIG} 已存在，請執行 {RUN} upgrade")
    updates = adapter_updates(root)
    for name, text in project_files().items():
        path = safe_destination(root, name)
        if name == CONFIG and mode:
            text = text.replace('# mode = "main"', f'mode = "{mode}"')
        if not path.is_file():
            updates[name] = text
        elif name == ".gitignore" and (text := gitignore_update(root)):
            updates[name] = text
    trips = root / TRIPS
    if trips.is_symlink() or (trips.exists() and not trips.is_dir()):
        raise Problem(f"{TRIPS}/：需要一般目錄")
    initialize_git(root)
    write_files(root, updates)
    trips.mkdir(exist_ok=True)
    enable_hooks(root)


def has_origin(root: Path) -> bool:
    return root.is_dir() and not run_git(root, "remote", "get-url", "origin").returncode


def update_folder_launcher() -> None:
    path = storage.data_dir() / LAUNCHER
    text = adapter_files(__version__)[LAUNCHER]
    if adapter_state(path, text) is not State.SAME:
        write_text(path, text)


CREATOR_KEY = "seasoningway.creator"  # data.git 的設定：建立它的 init 寫入的代碼，復原時只刪自己建的


def undo_project(bare: Path, clone: Path, token: str, launcher_existed: bool = False) -> None:
    """第一次推送前失敗時復原，讓 init --project 能重來。遠端已有分支、或 data.git 不是這次（token）建的
    （另一個對話同時建立）就不動；資料夾的 sw.py 只在這次之前沒有時才刪。"""
    if bare.is_dir() and (run_git(bare, "for-each-ref", "--count=1").stdout.strip()
                          or run_git(bare, "config", CREATOR_KEY).stdout.strip() != token):
        return
    shutil.rmtree(bare, ignore_errors=True)
    if bare.exists():  # 留下半個 data.git 會被當成已有資料
        print(f"提醒：刪不掉沒建完的 {bare}，請刪除後再執行一次", file=sys.stderr)
    if not launcher_existed:
        (storage.data_dir() / LAUNCHER).unlink(missing_ok=True)
    if clone.is_dir() and not clone.is_symlink():
        for child in clone.iterdir():
            if child.name != VENV:
                shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()


def create_shared_repo(bare: Path, token: str) -> None:
    """先在不重複的暫存名稱建好 bare repo 再改名：兩個對話同時建立時，晚一步的改名失敗而停下，
    不會各自推送不相干的歷史，也不動對方建好的 data.git。
    POSIX 的改名會蓋掉空目錄，但對方的 data.git 也是改名建成、一定有內容，所以不會被蓋掉。
    暫存名稱靠 uuid4 不重複，不另外獨佔建立。各對話的容器是同一個 uid，data.git 照 umask 建立、不加 --shared。"""
    # 不用 mkdtemp：它建出 0700 的目錄，改名後 data.git 也是 0700；交給 git init 依 umask 建立
    staging = storage.data_dir() / f".{bare.name}-{uuid4().hex}"
    try:
        trust(staging)
        checked_git(staging.parent, "init", "--bare", "--initial-branch=main", staging.name)
        # 保留分支的移動紀錄供救回；不自動 gc，避免兩個對話同時改寫共用的 packed-refs
        checked_git(staging, "config", "core.logAllRefUpdates", "true")
        checked_git(staging, "config", "gc.auto", "0")
        checked_git(staging, "config", CREATOR_KEY, token)
        try:
            staging.rename(bare)
        except OSError as error:
            if error.errno in (errno.EEXIST, errno.ENOTEMPTY) or bare.exists():
                raise Problem(storage.init_route(False)) from None
            raise Problem(f"沒能在 {storage.data_dir()} 建立 data.git（{error}）：確認 project 資料夾可以寫入後再執行一次") from None
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        distrust(staging)


BACK = "重新發第二張卡（「要把 Seasoningway 安裝至哪裡？」）"


SCP_RE = re.compile(r"(?:(?P<user>[^@/:]+)@)?[^@/:]+:(?!//)")  # git@github.com:<帳號>/<repo>.git
EXAMPLE = "例如 https://github.com/<帳號>/<repo>.git"


def local_url(url: str) -> bool:
    """不是網址、也不是 scp 寫法的 repo 位置：本機路徑。照 git 的判斷：第一個 / 之前有 : 的是 scp 寫法（Windows 的磁碟代號除外）。"""
    if "://" in url:
        return False
    colon, slash = url.find(":"), url.find("/")
    return colon < 0 or 0 <= slash < colon or bool(re.match(r"[a-z]:[\\/]", url, re.I))


def repo_destination(url: str) -> Path:
    """檢查 repo 網址，回傳要 clone 到的家目錄子目錄。只接受 https、http、ssh、file 網址、scp 寫法與本機路徑。"""
    if url.startswith("-"):  # 不讓 git 當成選項（例如 --upload-pack）
        raise Problem(f"{url} 不是 repo 網址，{EXAMPLE}")
    scheme = re.match(r"([a-z][a-z0-9+.-]*)://", url, re.I)
    scp = None if scheme or local_url(url) else SCP_RE.match(url)
    if "::" in url.split("/")[0] or not (scheme and scheme[1].lower() in ("https", "http", "ssh", "file") or scp or local_url(url)):
        raise Problem(f"{url} 不是 repo 網址，{EXAMPLE}")
    # 帳號欄常放 token；ssh 只接受 git 這個使用者名稱
    user = re.match(r"[a-z][a-z0-9+.-]*://([^/@]*)@", url, re.I)
    if "?" in url or (user and not (scheme[1].lower() == "ssh" and user[1] == "git")) or (scp and scp["user"] not in (None, "git")):
        raise Problem("repo 網址不要含帳號、密碼或 token，改用不含它們的網址再執行一次")
    page = re.match(r"https?://[^/]+((?:/[^/]+){3,})", url.rstrip("/"), re.I)
    if page and not url.rstrip("/").endswith(".git"):  # 網頁網址（/tree/、/issues、GitLab 的 /-/ 等）在 host 後超過兩段
        raise Problem(f"{url} 看起來是網頁網址，請改用 repo 網址，{EXAMPLE}；"
                      "repo 真的在子群組裡時，用結尾是 .git 的網址")
    name = re.sub(r"[^A-Za-z0-9._-]", "-", re.split(r"[/:]", url.rstrip("/"))[-1].removesuffix(".git")).strip(".-")
    dest = Path.home() / (name or "seasoningway-repo")
    if dest.name.lower() == storage.CLONE.lower():  # project 模式的 clone 位置；不分大小寫的檔案系統也會撞到
        dest = dest.with_name(dest.name + "-repo")
    if dest.is_symlink() or (dest.exists() and (not dest.is_dir()
                                                or {child.name for child in dest.iterdir()} - {VENV})):
        if not same_clone(dest, url):
            raise Problem(f"{dest} 已有其他檔案：請使用者確認後移走再執行一次，或{BACK}")
    return dest


def same_clone(dest: Path, url: str) -> bool:
    """dest 是之前 init --repo 建好的、同一個 url 的 clone（同一個容器裡換回這個 repo）。"""
    return (not dest.is_symlink() and dest.is_dir() and (dest / CONFIG).is_file() and (dest / ".git").exists()
            and run_git(dest, "remote", "get-url", "origin").stdout.strip() == url)


def remote_head(cwd: Path, remote: str, url: str) -> str:
    """讀遠端的 HEAD；讀不到就請 agent 重新發第二張卡（安裝位置）。"""
    head = run_git(cwd, "ls-remote", "--symref", remote, "HEAD")
    if head.returncode:
        reason = (head.stderr.strip().splitlines() or ["git ls-remote 失敗"])[-1]
        raise Problem(f"讀不到 {url}（{reason}）：使用者沒有這個 repo，或這裡沒有權限讀取。{BACK}")
    return head.stdout


def init_preview(args) -> int:
    """只檢查並印出 project 指示與貼上步驟，不建立任何東西。"""
    if args.project and storage.data_git().exists():
        # 換回 project 資料夾（使用者決定：換位置＝重新安裝）：已有資料就沿用，只重新加 project 指示
        print(f"這個 project 資料夾已有旅程資料（{storage.data_git()}），不重建：剛裝好就直接用，"
              "從別的位置換回這裡也沿用那份資料。")
        text = storage.project_instructions()
        check = command = f"{storage.folder_launcher()} status"
    elif args.project:
        check_project()
        text, check, command = (storage.project_instructions(), f"{storage.folder_launcher()} status",
                                f"{RUN} init --project")
    elif getattr(args, "repo", None):
        if not storage.shared_folder().is_dir():
            raise Problem(f"不在 Claude Code project 裡，不用貼 project 指示：直接執行 {RUN} init --repo <網址>")
        dest = repo_destination(args.repo)
        if error := identity_problem(Path.home()):
            raise Problem(error)
        remote_head(Path.home(), args.repo, args.repo)
        if storage.data_git().exists():
            print(f"這個 project 資料夾已有旅程資料（{storage.data_git()}）。改存到 repo 是重新安裝，"
                  "舊資料留在原處、不會搬移或刪除，請告訴使用者。")
        text, check, command = (storage.repo_instructions(args.repo, f"~/{dest.name}"), f"git clone {args.repo}",
                                f"{RUN} init --repo {args.repo}")
    else:
        raise Problem("--preview 要和 --project 或 --repo 一起用")
    print(storage.paste_steps(check, command))
    print(text)
    return 0


def init_repo(url: str, today) -> int:
    """把使用者的 GitHub repository clone 到家目錄，建成 repo 模式的資料 repo 並推送第一個 commit。"""
    dest = repo_destination(url)
    if error := identity_problem(Path.home()):
        raise Problem(error)
    if same_clone(dest, url):  # 換回之前裝過的 repo：沿用這個 clone，不清除
        print(f"{url} 已有旅程資料，工作用的 clone 在 ~/{dest.name}/：先在那裡執行 {RUN} status 同步，再執行 {RUN} upgrade。")
        return repo_done(url, f"~/{dest.name}")
    dest.mkdir(parents=True, exist_ok=True)
    try:
        checked_git(dest, "init", "--initial-branch=main")
        checked_git(dest, "remote", "add", "origin", url)
        head = remote_head(dest, "origin", url)
        found = re.search(r"^ref: refs/heads/(\S+)\s+HEAD$", head, re.M)
        branch = found[1] if found else None
        if not found:
            heads = run_git(dest, "ls-remote", "--heads", "origin")
            if heads.returncode:
                reason = (heads.stderr.strip().splitlines() or ["git ls-remote 失敗"])[-1]
                raise Problem(f"讀不到 {url} 的分支（{reason}）：稍後再執行一次，或{BACK}")
            branch = head_branch(head, heads.stdout)
            if heads.stdout.strip() and not branch:
                raise Problem(f"讀不到 {url} 的預設分支：請使用者在 GitHub 設定預設分支後再執行一次，或{BACK}")
        if branch:
            checked_git(dest, "fetch", "--quiet", "origin", branch)
            checked_git(dest, "checkout", "--quiet", "-B", branch, "--track", f"origin/{branch}")
        existing = (dest / CONFIG).exists()
        if not existing:
            create_repo(dest, mode="main" if branch in (None, "main") else "branch")  # None：空的 repo，第一次保存建 main
            from argparse import Namespace
            from .save import cmd_save
            cmd_save(Namespace(check=False, message="建立旅程資料"), dest, today)
    except BaseException as error:
        for child in dest.iterdir():
            if child.name != VENV:
                shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
        if isinstance(error, Problem) and BACK not in str(error):
            message = str(error).rstrip().rstrip("。")
            raise Problem(f"{message}{chr(10) if chr(10) in message else '。'}"
                          f"這個 repo 沒有安裝成功，本機的 clone 已清除，不必移動裡面的檔案：{BACK}") from None
        raise
    where = f"~/{dest.name}"
    print(f"{url} {'已有旅程資料' if existing else '已建成旅程資料 repo'}（引擎 {__version__}），工作用的 clone 在 {where}/。"
          f"之後在 {where}/ 用 {RUN} <指令> 執行引擎{'，先執行 ' + RUN + ' upgrade' if existing else ''}。")
    return repo_done(url, where)


def head_branch(head: str, heads: str) -> str | None:
    """遠端沒回傳 HEAD 的 symref（dumb HTTP、舊版或自架伺服器）時，用 HEAD 的 commit 對照分支推出預設分支；
    好幾個分支指著同一個 commit 時優先 main、master，仍分不出來就回傳 None。"""
    sha = re.search(r"^([0-9a-f]{40,64})\s+HEAD$", head, re.M)
    names = [m[1] for m in re.finditer(rf"^{sha[1]}\s+refs/heads/(\S+)$", heads, re.M)] if sha else []
    for name in ("main", "master"):
        if name in names and len(names) > 1:
            return name
    return names[0] if len(names) == 1 else None


def repo_done(url: str, where: str) -> int:
    if storage.shared_folder().is_dir():
        print("安裝完成，告知使用者。下面的 project 指示應已加進 Project settings；還沒加的話，"
              f"照 {RUN} init --repo <網址> --preview 印出的第 5 步請使用者補上並確認，確認之前不開始規劃。\n")
        print(storage.repo_instructions(url, where))
        print(OFFER + storage.RELAY_PREFERENCE + "\n")
    else:
        print(f"安裝完成，告知使用者之後從 {url} 開新的 session 接續。")
    print(f"接著在 {where}/ 執行 {RUN} guide plan-trip 設定偏好。")
    return 0


def check_project() -> None:
    """init --project 建立前的檢查；--preview 也照做，確認加入後的建立才不會失敗。"""
    folder, bare, clone = storage.shared_folder(), storage.data_git(), storage.clone_dir()
    if not folder.is_dir():
        raise Problem(f"找不到 project 資料夾 {folder}：--project 只能在 Claude Code project 的對話裡用")
    if bare.exists():
        raise Problem(storage.init_route(False))
    # 和資料夾的 sw.py 一樣只接受空目錄；.venv/ 是在這裡執行 sw.py 時留下的引擎
    if clone.is_symlink() or (clone.exists() and (not clone.is_dir()
                                                  or {child.name for child in clone.iterdir()} - {VENV})):
        raise Problem(f"{clone} 已有其他檔案：請使用者確認後移走，再執行一次")
    if error := identity_problem(folder):
        raise Problem(error)


OFFER = ("安裝完成後問一次（可略過，不影響安裝）：使用者想要主對話完整轉達 thread 的內容時，"
         "給他下面這則可以直接複製、自己傳到主對話的訊息。" + storage.STYLE + "\n")


def init_project(today) -> int:
    """在 project 資料夾建立 bare repo 當 origin，在容器家目錄建立工作 clone，保存並推送第一個 commit。"""
    bare, clone = storage.data_git(), storage.clone_dir()
    check_project()
    storage.data_dir().mkdir(exist_ok=True)
    trust(bare)
    token, launcher_existed = uuid4().hex, (storage.data_dir() / LAUNCHER).exists()
    try:
        create_shared_repo(bare, token)  # 放在 try 裡：改名後、推送前被中斷也復原
        clone.mkdir(parents=True, exist_ok=True)
        checked_git(clone, "init", "--initial-branch=main")
        checked_git(clone, "remote", "add", "origin", bare.as_posix())
        create_repo(clone, mode="main")
        update_folder_launcher()
        from argparse import Namespace
        from .save import cmd_save
        cmd_save(Namespace(check=False, message="建立旅程資料"), clone, today)
    except BaseException:
        undo_project(bare, clone, token, launcher_existed)
        raise
    print(f"已在 project 資料夾建立旅程資料（引擎 {__version__}），工作用的 clone 在 ~/{storage.CLONE}/。\n"
          "安裝完成，告知使用者：旅程資料已建立在這個 Project 的資料夾，這個 Project 之後的每個對話都能接續。"
          "下面的 project 指示應已加進 Project settings；還沒加的話，"
          f"照 {RUN} init --project --preview 印出的第 5 步請使用者補上並確認，確認之前不開始規劃。\n")
    print(storage.project_instructions())
    print("\n" + OFFER + storage.RELAY_PREFERENCE)
    print(f"\n接著在 ~/{storage.CLONE}/ 執行 {RUN} guide plan-trip 設定偏好。")
    return 0


def cmd_init(args, root: Path, today) -> int:
    if getattr(args, "repo", None) is not None and not args.repo.strip():
        raise Problem("--repo 要接 repo 網址，例如 https://github.com/<帳號>/<repo>.git")
    chosen = [flag for flag in ("project", "here", "repo") if getattr(args, flag, None)]
    if len(chosen) > 1:
        raise Problem("--project、--here、--repo 只能選一個")
    if getattr(args, "repo", None) and getattr(args, "root", None) is not None:
        raise Problem("--repo 把 repo clone 到家目錄，不能和 --root 一起用")
    if getattr(args, "repo", None) and local_url(args.repo) and not args.repo.startswith("-"):
        # 相對路徑照目前目錄解讀：--preview 在家目錄檢查、建立時在 clone 裡加成 origin，兩邊才會指到同一個 repo
        args.repo = Path(os.path.abspath(args.repo)).as_posix()
    if getattr(args, "preview", False):
        return init_preview(args)
    if args.project:
        return init_project(today)
    if getattr(args, "repo", None):
        return init_repo(args.repo, today)
    root = root.absolute()
    for folder in (root, *root.parents):
        if engine_checkout(folder):
            raise Problem(f"{folder} 是 seasoningway 引擎的原始碼，不是資料 repo。回到 workspace 根目錄執行 init；"
                          "workspace 本身就是引擎 repo 時，改用私人資料 repo 開 session。規劃旅程不需要 clone 引擎。")
    # 已有 seasoningway.toml 的資料 repo 早已選好存放方式：只補缺的轉接檔，告知已安裝
    installed = (root / CONFIG).exists()
    if not args.here and not installed:
        origin = has_origin(root)
        # 使用者決定：像安裝程式，先發選項卡，選之前不建立任何東西。目前目錄是有 origin 的 repo
        # （從使用者的資料 repo 開的 session）照舊建立；指定 --root 時照 init_route 停下
        if not origin and getattr(args, "root", None) is None and not storage.data_git().exists():
            print(storage.installer())
            return 0
        if stop := storage.init_route(origin):
            raise Problem(stop)
    clones = sorted(child.name for child in root.iterdir() if child.is_dir() and engine_checkout(child)) \
        if root.is_dir() else []
    root.mkdir(parents=True, exist_ok=True)
    create_repo(root)
    if installed:
        # 不問要不要覆蓋：init 不覆蓋資料；換安裝位置由選項卡的流程處理
        print(f"這裡已經安裝了 Seasoningway（引擎 {__version__}），不需要重新安裝；只補上缺少的檔案、更新轉接檔，旅程資料沒有變動。"
              f"告訴使用者已經裝好，接著執行 {RUN} status，照 AGENTS.md 工作。")
    else:
        print(f"資料 repo 已備妥（引擎 {__version__}）。之後用 {RUN} <指令> 執行引擎，"
              f"先執行 {RUN} guide plan-trip 設定偏好。")
    for name in clones:
        print(f"提醒：{name}/ 是 clone 下來的引擎原始碼，規劃旅程用不到。刪掉它，否則 save 會因為它的檔案停下。")
    return 0


def upgrade_config(text: str) -> str:
    original = tomllib.loads(text)
    expected = {**original, "engine": __version__}
    if original == expected:
        return text
    if "engine" not in original:
        return f'engine = "{__version__}"\n' + text
    for match in ENGINE_LINE.finditer(text):
        new = text[:match.start() + len(match[1])] + json.dumps(__version__) + text[match.end():]
        if tomllib.loads(new) == expected:
            return new
    raise Problem(f'{CONFIG}：請將 engine 設定整理為一行 engine = "X.Y.Z" 後再升級')


def upgrade_repo(root: Path) -> None:
    """更新轉接檔、engine 版本並遷移資料；不保存。"""
    path = safe_destination(root, CONFIG)
    if not path.is_file():
        raise Problem(f"找不到 {CONFIG}：請先執行 {RUN} init")
    cfg = config.load_config(root, validate=False)
    if not OLDEST <= cfg.format <= config.FORMAT:
        raise Problem(f"{CONFIG} 的格式為第 {cfg.format} 版；這版引擎可升級第 {OLDEST} 至 {config.FORMAT} 版")
    if error := git_repo_problem(root):
        raise Problem(error)
    if cfg.format < config.FORMAT and (bad := not_utf8_trip_files(root, cfg.format)):  # migrate 讀不了，先擋下，不停在升級到一半
        raise Problem("這些檔案不是 UTF-8，migrate 讀不了，用 UTF-8 重新存檔後再升級：\n" + "\n".join(bad))
    updates = adapter_updates(root)
    obsolete, custom = obsolete_adapters(root, updates)
    updates[CONFIG] = upgrade_config(path.read_text(encoding="utf-8"))
    if ignore := gitignore_update(root):
        updates[".gitignore"] = ignore
    write_files(root, updates, remove=tuple(obsolete))
    for name in obsolete:
        print(f"已刪除舊轉接檔：{name}")
    prune_adapter_dirs(root, obsolete)
    for name in custom:
        print(f"提醒：保留自訂轉接檔 {name}")
    migrate(root)
    enable_hooks(root)
    if storage.is_project_url(run_git(root, "remote", "get-url", "origin").stdout, root) and storage.data_git().is_dir():
        update_folder_launcher()


def not_utf8_trip_files(root: Path, fmt: int) -> list[str]:
    """從第 fmt 版升級時 migrate 會讀的檔案中，不是 UTF-8 的（相對路徑）：旅程裡的 Markdown 與 JSON，
    升到第 4 版時還有 .gitignore、.gitattributes 與旅程的 map/index.html（migration.upgrade_v4）。"""
    bad = []
    old = fmt < 4
    for path in [*([root / ".gitignore", root / ".gitattributes"] if old else []), *sorted((root / TRIPS).rglob("*"))]:
        page = old and path.parent.name == "map" and path.name == "index.html" and path.parent.parent.parent == root / TRIPS
        if (path.suffix in (".md", ".json") or path.parent == root or page) and path.is_file():
            try:
                path.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                bad.append(path.relative_to(root).as_posix())
    return bad


def cmd_upgrade(args, root: Path, today) -> int:
    upgrade_repo(root)
    print(f"已更新為引擎 {__version__}，請執行 {RUN} save 保存。")
    return 0
