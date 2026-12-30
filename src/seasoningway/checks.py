"""資料 repo 的驗證與整理提醒。"""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from .adapters import adapter_problems
from .common import CONFIG, ENGINE_DOCS, RUN, TRIPS, Problem, real_date
from .config import ASSISTANTS, Config, config_problems
from .gitops import files_to_scan
from .migration import CORE_SYNONYMS
from .pii import check_pii
from .published import published_states, unpublished
from .records import (STALE_DAYS, missing_dependency, record_kind, record_paths,
                      record_problems, ref_problems, stale_values)
from .trips import Trip, load_trips, section_lines
from .tripmap import build as map_build
from .tripmap.data import drive_warnings
from .tripmap.render import MapPage
from .views import VIEW_SOURCES, trip_views


ACCESSED_RE = re.compile(r"查詢於\s*(\d{4}-\d{2}-\d{2})")


def research_problems(root: Path, path: Path) -> list[str]:
    rel = path.relative_to(root).as_posix()
    problems = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        sources = line.replace(f"]({ENGINE_DOCS}", "](")  # 連到引擎說明的不算來源
        if ("http://" in sources or "https://" in sources) and not ACCESSED_RE.search(line):
            problems.append(f"{rel}:{n}：有來源連結，但同一行沒有「查詢於 YYYY-MM-DD」")
        problems += [f"{rel}:{n}：「查詢於 {d}」不是存在的日期" for d in ACCESSED_RE.findall(line) if not real_date(d)]
    return problems


def check_research(root: Path) -> list[str]:
    return [p for path in sorted((root / TRIPS).glob("*/research/**/*.md")) for p in research_problems(root, path)]


# ---------------------------------------------------------------- 整理債（hygiene）
# repo 只有規劃助理在讀。能用程式判斷的整理規則寫在這裡，不只寫在 AGENTS.md（AGENTS.md 只寫原則，指到這裡）。
# ✗ 擋下：壞的相對連結、合併衝突留下的標記。
# ⚠️ 提醒（開場的 status 會列出，碰到那個檔案的回合順手修）：同一段重複引用同一來源、沒人連到或提到的研究筆記、
#   Markdown 裡提到不存在的研究筆記、
#   「已決定」裡的「見下」、README 各段項數、字數預算、「待決定」連到的筆記有過期引用、
#   旅程資料夾裡同層沒有 README、或 README 沒提到的程式（.py、.mjs）、「已決定」開頭沒寫日期、「下一步」開頭沒寫誰做、
#   不是助理（ASSISTANTS）做的「下一步」要訂東西卻沒連到 bookings.json、待訂的項目過了 book_on、artifact 的檔案改了還沒重新發布（published.json）、出發前 60 天內還沒有入境規定的筆記。

# Markdown 連結的 ](目標)：目標可用角括號包住（可含空白），或不含空白、括號最多一層且成對；後面可接 "標題"。
# 括號沒成對的（](a(1.md)）照 CommonMark 不是連結，顯示成原文，所以不檢查
LINK_RE = re.compile(r"""\]\([ \t]*(?:<(?P<angle>[^<>\n]+)>|(?P<bare>(?:[^()\s]|\([^()\s]*\))+))"""
                     r"""(?:[ \t]+(?:"[^"\n]*"|'[^'\n]*'|\([^()\n]*\)))?[ \t]*\)""")
PATH_TOKEN_RE = re.compile(r"[A-Za-z0-9_./%-]+")  # 一串路徑字元；提及從裡面挑（research_refs）
# 網址：到空白、非 ASCII 字元或右括號（Markdown 連結的結尾）為止。前面的條件讓一長串英數字只從開頭試一次
URL_RE = re.compile(r"(?<![A-Za-z0-9+.-])[a-z][a-z0-9+.-]*://[!-(*-~]+", re.I)
CONFLICT_RE = re.compile(rb"^(?:<{7}|>{7})(?: |$)", re.M)
BINARY_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".pdf", ".bin")
# 行內程式碼：前後的 ` 一樣多，不跨段落（空行）、清單項或標題
CODE = r"(?<!`)(?P<code>`+)(?!`)(?:(?!\n[ \t]*(?:\n|(?:[-*+]|\d{1,9}[.)])[ \t]|#)).)*?(?<!`)(?P=code)(?!`)"
# 圍起來的程式碼區塊（``` 或 ~~~，前面最多三個空白；``` 那一行後面還有 ` 的是行內程式碼），用同一種字元關上，沒關的延伸到檔尾。
# 和 HTML 註解、行內程式碼從前往後一起找，先出現的算：程式碼區塊和行內程式碼裡的 <!-- 不是註解，註解裡的 ``` 也不是區塊。
# 縮排 4 格的程式碼區塊不認：清單裡縮排的子項目會被誤認，資料 repo 的程式碼一律用 ```
FENCE = r"^ {0,3}(?:(?P<bt>`{3,})[^`\n]*(?=\n|\Z)|(?P<tl>~{3,})[^\n]*)(?:.*?\n {0,3}(?:(?P=bt)`*|(?P=tl)~*)[ \t]*(?=\n|\Z)|.*\Z)"
BLOCK_RE = re.compile(FENCE + r"|<!--.*?-->|" + CODE, re.M | re.S)
ESCAPE_RE = re.compile(r"\\([!-/:-@\[-`{-~])")  # Markdown 的跳脫，例如 \_
REPEAT_CITES = 3
CHAR_BUDGET = (  # （路徑樣式, 字數上限）：超過就提醒精簡，第一個符合的算數（PurePath.full_match，** 可以是零層）
    ("AGENTS.md", 5000),  # 兩個助理每個 session 都讀；Claude 另外讀 .claude/CLAUDE.md
    ("CLAUDE.md", 1500),
    (f"{TRIPS}/*/README.md", 7000),
    (f"{TRIPS}/*/research/**/*.md", 9000),
    ("**/*.md", 12000),
)
SECTION_LIMITS = (("已決定", 30), ("待決定", 15), ("下一步", 15))
DECIDED_RE = re.compile(r"\d{4}-\d{2}-\d{2}")  # 「已決定」每項的開頭


def link_targets(text: str) -> list[str]:
    return [m["angle"] or m["bare"] for m in LINK_RE.finditer(text)]


def prose(text: str) -> str:
    """去掉 HTML 註解、程式碼區塊和行內程式碼，裡面的範例連結不算。跨行的只留下換行，後面的行號不變。"""
    keep_lines = lambda m: "\n" * m[0].count("\n")
    return BLOCK_RE.sub(keep_lines, text)


def unclosed_fence(text: str) -> int | None:
    """沒關上的 ``` 或 ~~~ 從第幾行開始：它延伸到檔尾，後面的連結都不檢查（和渲染一致）。"""
    for m in BLOCK_RE.finditer(text):
        fence = m["bt"] or m["tl"]
        if fence and not re.fullmatch(r" {0,3}" + re.escape(fence) + re.escape(fence[0]) + r"*[ \t]*", m[0].split("\n")[-1]) \
                or fence and "\n" not in m[0]:
            return text.count("\n", 0, m.start()) + 1
    return None


def research_refs(text: str, slug: str) -> list[str]:
    """文字裡沒加連結、提到這一趟（slug）研究筆記的路徑，回傳相對於旅程資料夾的寫法：research/….md、./research/….md，
    或從 repo 根目錄寫起的 trips/<slug>/research/….md（check 的提醒和指引用這種寫法）。
    整串路徑要剛好是這幾種：別趟旅程的路徑、網址、x.md.bak、含 .. 的不算。註解、行內程式碼和程式碼區塊裡的照算，漏提醒比誤報「沒用就刪」好。"""
    refs = []
    for token in PATH_TOKEN_RE.findall(URL_RE.sub(" ", text)):
        ref = unquote(token.rstrip("_.").lstrip("_")).removeprefix("./").removeprefix(f"{TRIPS}/{slug}/")
        if ref.startswith("research/") and ref.endswith(".md") and ".." not in ref.split("/") and "\0" not in ref:
            refs.append(ref)
    return refs


def json_strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    children = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
    return [s for child in children for s in json_strings(child)]


def mention_text(path: Path, text: str) -> str:
    """找提及用的文字。Markdown 去掉連結的目標（換成空白，緊接的提及才分得開）並解開跳脫：連結相對於所在的檔案，linked_notes 另外算。
    JSON 取解析後的字串值：原始文字裡 \\n 這類跳脫會黏在路徑前面，鍵也不算
    （發布紀錄的 inputs 以旅程的每個檔案為鍵）；解析不了就用原始文字。"""
    if path.suffix != ".json":
        return ESCAPE_RE.sub(r"\1", LINK_RE.sub(" ", text))
    try:
        return "\n".join(json_strings(json.loads(text)))
    except (ValueError, RecursionError):
        return text


def is_utf8(path: Path) -> bool:
    try:
        path.read_bytes().decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def hygiene_files(root: Path) -> list[Path]:
    return [p for p in files_to_scan(root) if p.suffix in (".md", ".json")]


def link_problems(root: Path, path: Path, text: str | None = None) -> list[str]:
    rel = path.relative_to(root).as_posix()
    if path.suffix != ".md":
        return []
    if text is None:
        text = path.read_text(encoding="utf-8")
    problems = []
    for n, line in enumerate(prose(text).splitlines(), 1):
        for target in link_targets(line):
            if re.match(r"[a-z][a-z0-9+.-]*:|#|//", target, re.I):
                continue
            try:
                found = (path.parent / link_path(target)).exists()
            except (OSError, ValueError):  # 含 %00、檔名太長
                problems.append(f"{rel}:{n}：連結 {target} 不是可用的路徑")
                continue
            if not found:
                problems.append(f"{rel}:{n}：連結 {target} 指向不存在的檔案")
    return problems


def link_path(target: str) -> str:
    """Markdown 連結的目標去掉 #錨點、解開 %20 這類編碼，得到相對路徑。"""
    return unquote(target.split("#")[0])


def check_links(root: Path, files: list[Path]) -> list[str]:
    return [p for path in files for p in link_problems(root, path)]


def check_conflicts(root: Path) -> list[str]:
    """merge、rebase 解衝突時漏刪的標記：JSON 會解析失敗，Markdown 不會，要另外擋。"""
    problems = []
    for path in files_to_scan(root):
        if path.suffix.lower() in BINARY_SUFFIXES:
            continue
        data = path.read_bytes()
        m = CONFLICT_RE.search(data)
        if m:
            n = data.count(b"\n", 0, m.start()) + 1
            problems.append(f"{path.relative_to(root).as_posix()}:{n}：還有合併衝突的標記（<<<<<<<、>>>>>>>）：整合兩邊，刪掉標記")
    return problems


def linked_notes(root: Path, texts: dict[Path, str]) -> set[Path]:
    """有別的檔案連到或提到的筆記：Markdown 的相對連結（相對於所在的檔案），以及同一趟旅程的檔案裡寫到的
    research/….md（JSON 的連結和來源、README 裡沒加連結的提及，都相對於旅程資料夾）。"""
    linked = set()
    for path, text in texts.items():
        targets = set()
        if path.suffix == ".md":
            targets |= {t for t in (safe_resolve(path.parent / link_path(t)) for t in link_targets(prose(text))
                                    if not re.match(r"[a-z]+:|#", t)) if t}
        parts = path.relative_to(root).parts
        if parts[:1] == (TRIPS,) and len(parts) > 2:
            targets |= {t for t in (safe_resolve(root.joinpath(*parts[:2]) / r) for r in research_refs(mention_text(path, text), parts[1])) if t}
        linked |= targets - {path.resolve()}
    return linked


def safe_resolve(path: Path) -> Path | None:
    """壞的路徑（含 %00、檔名太長）回傳 None：連結檢查另外報。"""
    try:
        return path.resolve()
    except (OSError, ValueError):
        return None


def safe_is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except (OSError, ValueError):  # 含 %00、檔名太長
        return False


def without_section(text: str, heading: str) -> str:
    """去掉 ## 標題那一段（換成空行，行號不變）。段內的 ### 小標題不結束這一段，下一個 # 或 ## 標題才結束。"""
    return re.sub(rf"^##[ \t]+{heading}[ \t]*\n.*?(?=^##?[ \t]|\Z)", lambda m: "\n" * m[0].count("\n"), text, flags=re.M | re.S)


def missing_mentions(root: Path, texts: dict[Path, str]) -> list[str]:
    """旅程裡的 Markdown 沒加連結提到的研究筆記不存在。註解、程式碼裡的不算；旅程 README「下一步」常寫還沒寫的筆記，也不算。
    JSON 指向筆記的欄位由 x-ref 檢查（records.ref_problems）。"""
    warnings = []
    for path, text in texts.items():
        parts = path.relative_to(root).parts
        if path.suffix != ".md" or parts[:1] != (TRIPS,) or len(parts) <= 2:
            continue
        trip = root.joinpath(*parts[:2])
        text = prose(text)
        if len(parts) == 3 and path.name == "README.md":
            text = without_section(text, "下一步")
        linked = {safe_resolve(path.parent / link_path(t)) for t in link_targets(text)}  # [research/x.md](x.md)：連結檢查已經報了
        for ref in dict.fromkeys(research_refs(mention_text(path, text), parts[1])):
            if safe_resolve(trip / ref) not in linked and not safe_is_file(trip / ref):
                warnings.append(f"{path.relative_to(root).as_posix()}：提到的 {ref} 不存在；改成現有的筆記，或刪掉這段提及")
    return warnings


def note_warnings(rel: str, text: str, linked: set[Path], path: Path) -> list[str]:
    """一份 Markdown 的字數預算；研究筆記另查同段重複引用和有沒有被連到。"""
    warnings = []
    limit = next(n for pattern, n in CHAR_BUDGET if PurePosixPath(rel).full_match(pattern))
    if len(text) > limit:
        warnings.append(f"{rel}：{len(text):,} 字，超過 {limit:,} 字的預算，精簡或拆檔")
    if (line := unclosed_fence(text)) is not None:
        warnings.append(f"{rel}:{line}：``` 或 ~~~ 沒有關上，後面整個檔案都當成程式碼，連結不檢查；補上結尾那一行")
    if "/research/" not in rel:
        return warnings
    section, counts = "", {}
    for line in text.splitlines() + ["#"]:
        if line.startswith("#"):
            if any(c >= REPEAT_CITES for c in counts.values()):
                warnings.append(f"{rel}「{section}」：同一來源引用了 {max(counts.values())} 次，改成段首一行「來源：…」")
            section, counts = line.lstrip("# ").strip(), {}
        elif ACCESSED_RE.search(line) and not line.startswith("來源："):
            for u in set(re.findall(r"\]\((https?://[^)\s]+)\)", line)):
                counts[u] = counts.get(u, 0) + 1
    if path.resolve() not in linked:
        warnings.append(f"{rel}：沒有任何檔案連到它；還有用就從 README 或相關筆記連過來，沒用就刪")
    return warnings


def script_warnings(root: Path) -> list[str]:
    """旅程資料夾裡的程式要列在同層 README。"""
    warnings = []
    for script in sorted(p for ext in ("*.py", "*.mjs") for p in (root / TRIPS).glob(f"*/**/{ext}")):
        readme, rel = script.parent / "README.md", script.relative_to(root).as_posix()
        if "__pycache__" in script.parts or script.relative_to(root / TRIPS).parts[1] == "booklet":
            continue  # 手冊的頁面檔（pages/、ornaments.py）由 guide booklet 說明
        if not readme.is_file():
            warnings.append(f"{rel}：同資料夾沒有 README.md；還有用就寫一份列出每支程式，沒用就刪")
        elif script.name not in readme.read_text(encoding="utf-8"):
            warnings.append(f"{rel}：同資料夾的 README.md 沒提到它；還有用就寫進檔案表，沒用就刪")
    return warnings


def readme_warnings(trip: Trip, cfg: Config) -> list[str]:
    """旅程 README「已決定」「待決定」「下一步」的寫法（AGENTS.md「事實來源」）。"""
    readme, where = trip.path / "README.md", f"{TRIPS}/{trip.slug}/README.md"
    sections = {heading: section_lines(readme, heading) for heading in ("已決定", "待決定", "下一步")}
    warnings = []
    for heading, limit in SECTION_LIMITS:
        lines = [l for l in sections[heading] if l.startswith("- ")]
        if len(lines) > limit:
            warnings.append(f"{where}「{heading}」有 {len(lines)} 項（上限 {limit}）：合併、刪掉做完或被取代的")
    for line in sections["已決定"]:
        if line.startswith("- ") and not DECIDED_RE.match(line[2:]):
            warnings.append(f"{where}「已決定」要以決定的日期開頭（YYYY-MM-DD：）：{line[2:22]}…")
    for line in sections["下一步"]:
        if line.startswith("- ") and not line[2:].startswith(cfg.actors):
            warnings.append(f"{where}「下一步」要先寫誰做（{'、'.join(cfg.actors)}；"
                            f"角色代稱寫在 {CONFIG} 的 people.roles）：{line[2:22]}…")
        elif not line[2:].startswith(ASSISTANTS) and re.search(r"(?<![補已])訂(?!單)", line) and "bookings.json" not in line:
            warnings.append(f"{where}「下一步」：要訂的東西寫進 bookings.json（附建議預訂時間、連結），再連到 bookings.json：{line[2:22]}…")
    if any("見下" in l for l in sections["已決定"]):
        warnings.append(f"{where}「已決定」有「見下」：決定改了就改原來那一條")
    return warnings


def hygiene_warnings(root: Path, files: list[Path], today: date, cfg: Config) -> list[str]:
    texts = {p: p.read_text(encoding="utf-8") for p in files}
    linked = linked_notes(root, texts)
    warnings = [w for path, text in texts.items() if path.suffix == ".md"
                for w in note_warnings(path.relative_to(root).as_posix(), text, linked, path)]
    warnings += missing_mentions(root, texts)
    warnings += script_warnings(root)
    for trip in load_trips(root):
        warnings += readme_warnings(trip, cfg)
        if trip.active:
            warnings += stale_for_decisions(root, trip, today)
            warnings += entry_missing(trip, today)
    return warnings


ENTRY_DAYS = 60  # 出發前幾天開始提醒要有入境規定的筆記
ENTRY_RECHECK_DAYS = 14  # 入境規定要在出發前幾天內重查（AGENTS.md「研究與引用」）


def entry_missing(trip: Trip, today: date) -> list[str]:
    """出發前 ENTRY_DAYS 天內，research/ 沒有一份寫到「入境」的筆記就提醒；
    出發前 ENTRY_RECHECK_DAYS 天內，這些筆記最新的「查詢於」早於那天也提醒。"""
    try:
        start = date.fromisoformat(trip.meta.get("start", ""))
    except ValueError:
        return []
    days = (start - today).days
    if not 0 <= days <= ENTRY_DAYS:
        return []
    notes = [t for t in (p.read_text(encoding="utf-8") for p in (trip.path / "research").rglob("*.md")) if "入境" in t]
    if not notes:
        return [f"{TRIPS}/{trip.slug}：再 {days} 天出發，research/ 還沒有入境規定（簽證、停留天數、入境手續）的筆記；"
                f"出發前 {ENTRY_RECHECK_DAYS} 天內要再重查"]
    due = start - timedelta(days=ENTRY_RECHECK_DAYS)
    latest = max((d for t in notes for d in ACCESSED_RE.findall(t)), default="")
    if days <= ENTRY_RECHECK_DAYS and latest < due.isoformat():
        return [f"{TRIPS}/{trip.slug}：再 {days} 天出發，入境規定的筆記最後查詢於 {latest or '（沒有日期）'}，"
                f"{due.isoformat()} 以後要重查（簽證、入境規定出發前 {ENTRY_RECHECK_DAYS} 天內重查）"]
    return []


def stale_for_decisions(root: Path, trip: Trip, today: date) -> list[str]:
    """「待決定」連到的研究筆記有超過 STALE_DAYS 天的引用：做決定前要重查。其他筆記不提醒，免得雜訊蓋過重點。"""
    targets = []
    for line in section_lines(trip.path / "README.md", "待決定"):
        for target in link_targets(prose(line)):
            path = trip.path / link_path(target)
            if "/research/" in path.as_posix() and path.suffix == ".md" and safe_is_file(path) and path not in targets:
                targets.append(path)
    warnings = []
    for path in targets:
        old = [d for d in ACCESSED_RE.findall(path.read_text(encoding="utf-8"))
               if (when := real_date(d)) and (today - when).days > STALE_DAYS]  # 不存在的日期由 research_problems 擋
        if old:
            warnings.append(f"{path.relative_to(root).as_posix()}：「待決定」用到它，有 {len(old)} 處引用超過 {STALE_DAYS} 天"
                            f"（最舊 {min(old)}），做決定前重查（照 recheck skill）")
    return warnings


def check_records(root: Path, trips: list[Trip]) -> tuple[list[str], set[Path]]:
    """子資料夾的紀錄（地點、地圖設定）用 schema 驗；所有紀錄的 x-ref 要指得到東西。
    回傳（問題, 紀錄有問題的旅程資料夾）。旅程資料夾直下的紀錄檔由 trip_views 驗，這裡不重複報。"""
    problems, bad = [], set()
    for t in trips:
        for path in record_paths(t.path):
            rel = path.relative_to(root).as_posix()
            text = path.read_text(encoding="utf-8")
            invalid = record_problems(rel, text)
            if invalid:
                bad.add(t.path)
                problems += invalid if path.parent != t.path else []
                continue
            refs = ref_problems(root, rel, record_kind(rel), json.loads(text))
            problems += refs
            if refs and (path.parent != t.path or path.name == "itinerary.json"):
                bad.add(t.path)
    return problems, bad


def plan_place_ids(trip: Trip) -> list[str]:
    """行程（itinerary.json）用到的地點 id，照出現的順序。壞掉、型別不對的紀錄由 check_records 擋，這裡當作沒有。"""
    try:
        days = json.loads((trip.path / "itinerary.json").read_text(encoding="utf-8"))["days"]
        return list(dict.fromkeys(i for d in days for i in [*d.get("places", []), d.get("stay_place")] if isinstance(i, str) and i))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def stale_plan_places(root: Path, trip: Trip, today: date) -> list[str]:
    """行程（itinerary.json）用到的地點，查詢日期過期了：做決定前要重查。沒排進行程的點不提醒，免得雜訊。"""
    stale = {}
    for i in plan_place_ids(trip):
        place = trip.path / "places" / f"{i}.json"
        try:
            old = stale_values("place", json.loads(place.read_text(encoding="utf-8")), today) if place.is_file() else []
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        if old:
            stale[i] = min(d for _, d in old)
    if not stale:
        return []
    more = f" 等 {len(stale)} 個" if len(stale) > 5 else ""
    return [f"{TRIPS}/{trip.slug}/itinerary.json 用到的地點查詢超過 {STALE_DAYS} 天（最舊 {min(stale.values())}）："
            f"{'、'.join(list(stale)[:5])}{more}，做決定前重查 places/ 裡的這幾筆（照 recheck skill）"]


# 地點卡片的文字（guides/card-text.md 的上限表）：欄位 →（最多幾句, 最多幾字）
CARD_PROSE = {"season.why": (1, 50), "summary": (1, 60), "detail": (3, 160), "visit.note": (1, 60)}
CARD_NOTES = (5, 40)  # season.notes 最多幾條、每條幾字
CARD_FACT = {"label": 5, "value": 40, "name": 12, "item_value": 16, "note": 40}  # 實用資訊各欄最多幾字
CARD_ASIDE = re.compile(r"[（(][^（）()]*[）)]|「[^「」]*」")  # 括號、引號裡的句號和分號不算
# 助理名稱只在它當主詞做規劃的事時才算（「Claude 估計」），人名裡的同一個字（Claude Monet）不算
CARD_PROCESS = re.compile(r"使用者|(?:" + "|".join(ASSISTANTS) + r")\s*(?:估|評估|推算|抓|查|找|認為|判斷|建議|排)|查詢於|搜尋摘要|二手轉述|沒有找到|[\w-]+\.(?:json|md)\b")
CARD_LINK = re.compile(r"\[([^\]]*)" + LINK_RE.pattern)  # 卡片上只看得到連結文字：字數和用語都照連結文字算
CARD_BOOKED = re.compile(r"已訂(?!滿)|已預訂(?!滿)|已預約(?!滿)|已經?訂好|(?:訂|預訂|預約)好了(?!再)|(?<!難)訂到了|已付")
# 「常已訂滿」「很難訂到了」說的是地點、「要提早訂好」「訂好了再出發」是建議，不是這趟
CARD_RULES = {  # 規則 → 提醒的說法；一趟旅程一條規則彙整成一行
    "prose": "的判斷、介紹或停留依據要改寫（各欄只寫規定的句數、不用分號串句、不超過上限）",
    "notes": "的「要注意」超過 {0} 條或有一條超過 {1} 字".format(*CARD_NOTES),
    "facts": "的實用資訊有名稱或值太長（好幾個選項擠在一個值的拆成 items）",
    "labels": "的實用資訊沒用固定的項目名稱、名稱結尾帶括號，或同一個名稱出現兩次",
    "process": "的卡片文字寫了查證過程或檔名（搬到 agent_notes）",
    "roles": "的卡片文字提到同行者（這趟的安排寫進行程或預訂清單）",
    "titles": "的來源標題寫了查詢日期（搬到那個來源的 as_of）",
    "booked": "的卡片文字寫了訂好的事，預訂清單卻沒有已訂且指向它的項目（寫進 bookings.json 並填 place，或把那筆改成已訂，卡片會顯示「你的預訂」；再刪掉地點檔裡的）",
}


def card_rules(place: dict, roles: tuple[str, ...], in_bookings: bool = True) -> set[str]:
    """一筆地點的卡片文字違反了哪幾條規則（CARD_RULES 的鍵）；in_bookings＝預訂清單有沒有指向它的項目。
    型別由 schema 擋，這裡遇到不對的就跳過。"""
    hit, shown = set(), []
    season, visit = place.get("season") or {}, place.get("visit") or {}
    prose = {"season.why": season.get("why"), "summary": place.get("summary"), "detail": place.get("detail"), "visit.note": visit.get("note")}
    for key, text in prose.items():
        if not isinstance(text, str):
            continue
        text = CARD_LINK.sub(r"\1", text)
        shown.append(text)
        plain = text
        while (stripped := CARD_ASIDE.sub("", plain)) != plain:  # 巢狀的括號由內往外去掉
            plain = stripped
        sentences, length = CARD_PROSE[key]
        if len(text) > length or len([part for part in re.split(r"[。！？\n]", plain) if part.strip()]) > sentences or re.search("[；;]", plain):
            hit.add("prose")
    notes = [CARD_LINK.sub(r"\1", note) for note in season.get("notes") or [] if isinstance(note, str)]
    shown += notes
    sentences = list(shown)  # 同行者只查句子：實用資訊的「小孩」「長輩」是票種，不是這趟的人
    if len(notes) > CARD_NOTES[0] or any(len(note) > CARD_NOTES[1] for note in notes):
        hit.add("notes")
    facts = [fact for fact in place.get("facts") or [] if isinstance(fact, dict)]
    labels = [fact["label"] for fact in facts if isinstance(fact.get("label"), str)]
    if any(label in CORE_SYNONYMS or label.endswith(("）", ")")) for label in labels) or len(set(labels)) < len(labels):
        hit.add("labels")
    for fact in facts:
        items = [item for item in fact.get("items") or [] if isinstance(item, dict)]
        sized = [("label", fact.get("label")), ("value", fact.get("value")), ("note", fact.get("note")),
                 *((limit, item.get(key)) for item in items for limit, key in (("name", "name"), ("item_value", "value"), ("note", "note")))]
        texts = [(limit, text) for limit, text in sized if isinstance(text, str)]
        shown += [text for _, text in texts]
        if any(len(text) > CARD_FACT[limit] for limit, text in texts):
            hit.add("facts")
    if any(CARD_PROCESS.search(text) for text in shown):
        hit.add("process")
    if any(role in text for role in roles if role.strip() for text in sentences):
        hit.add("roles")
    if not in_bookings and any(CARD_BOOKED.search(text) for text in shown):
        hit.add("booked")
    sources = [*(place.get("sources") or []), *(visit.get("sources") or [])]
    if any(isinstance(source, dict) and isinstance(source.get("title"), str) and re.search(r"查詢於", source["title"]) for source in sources):
        hit.add("titles")
    return hit


def card_warnings(trip: Trip, roles: tuple[str, ...]) -> list[str]:
    """地點卡片的文字沒照 guides/card-text.md 寫的：一條規則一行，排進行程的地點列在前面。只提醒，不擋保存。"""
    folder = trip.path / "places"
    if not folder.is_dir():
        return []
    planned = plan_place_ids(trip)
    try:
        linked = {b.get("place") for b in json.loads((trip.path / "bookings.json").read_text(encoding="utf-8"))["items"] if b.get("status") == "已訂"}  # 和卡片的「你的預訂」同一個條件
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        linked = set()
    ids = sorted((path.stem for path in folder.glob("*.json")), key=lambda i: (planned.index(i) if i in planned else len(planned), i))
    found: dict[str, list[str]] = {rule: [] for rule in CARD_RULES}
    for i in ids:
        try:
            place = json.loads((folder / f"{i}.json").read_text(encoding="utf-8"))
            rules = card_rules(place, roles, i in linked) if isinstance(place, dict) else set()
        except (OSError, ValueError, TypeError, AttributeError):  # 壞掉的紀錄由 check_records 擋
            continue
        for rule in rules:
            found[rule].append(i)
    return [f"{TRIPS}/{trip.slug}/places：{len(hit)} 個地點{CARD_RULES[rule]}：{'、'.join(hit[:5])}{f' 等 {len(hit)} 個' if len(hit) > 5 else ''}"
            f"，照 {RUN} guide rewrite-cards 改" for rule, hit in found.items() if hit]


@dataclass
class CheckReport:
    problems: list[str]
    warnings: list[str] = field(default_factory=list)
    pages: dict[str, dict[str, str]] = field(default_factory=dict)
    maps: dict[str, MapPage] = field(default_factory=dict)


def inspect_data(root: Path, today: date) -> CheckReport:
    cfg, problems = config_problems(root)
    report = CheckReport(problems)
    warnings = report.warnings
    if not cfg.format:  # 還沒初始化，其他的問題都是它的後果
        return report
    if not cfg.git_mode:
        warnings.append(f"{CONFIG} 還沒設定 git.mode：問使用者回合結束怎麼保存（main：直接 push 到 main；branch：push 到目前分支；"
                        "local：只 commit），寫進 [git] mode。設定前照 local 做，雲端 session 沒 push 的改動會隨容器消失")
    problems += adapter_problems(root, cfg.engine)
    trips_dir = root / TRIPS
    if trips_dir.is_dir():
        problems += [
            f"{TRIPS}/{d.name}：缺少 README.md（新旅程請用 {RUN} new 建立）"
            for d in sorted(trips_dir.iterdir())
            if d.is_dir() and not (d / "README.md").is_file()
        ]
    missing = missing_dependency()
    if missing:
        problems.append(missing)
        return report
    not_utf8 = [f"{p.relative_to(root).as_posix()}：不是 UTF-8，用 UTF-8 重新存檔" for p in hygiene_files(root) if not is_utf8(p)]
    if not_utf8:  # 後面的檢查都當 UTF-8 讀
        problems.extend(not_utf8)
        return report
    trips = load_trips(root)
    record_issues, bad = check_records(root, trips)
    problems += record_issues
    for t in trips:
        views, trip_problems, trip_warnings = trip_views(t, root, today)
        problems += trip_problems
        warnings += trip_warnings
        for name, text in views.items():
            source = VIEW_SOURCES[name][0] if name in VIEW_SOURCES else "budget.json"
            problems += [f"{p}（改 {source}）" for p in link_problems(root, t.path / name, text)]
        if not trip_problems and t.path not in bad and (t.path / "map/config.json").exists():
            try:
                report.maps[t.slug] = map_build.load_page(t.path)
                warnings += drive_warnings(report.maps[t.slug].trip)
            except Problem as error:
                problems.extend(str(error).splitlines())
        report.pages[t.slug] = views
    warnings += [w for t in trips for w in stale_plan_places(root, t, today)]
    warnings += [w for t in trips if t.active for w in card_warnings(t, cfg.roles)]  # 結束的旅程不必改寫
    problems += check_research(root)
    problems += check_pii(root)
    problems += check_conflicts(root)
    states, publication_problems = published_states(root)
    problems += publication_problems
    if cfg.publish == "artifact":
        warnings += unpublished(root, states)
    files = hygiene_files(root)
    problems += check_links(root, files)
    warnings += hygiene_warnings(root, files, today, cfg)
    report.problems = list(dict.fromkeys(problems))
    return report


def run_check(root: Path, today: date) -> tuple[list[str], list[str]]:
    report = inspect_data(root, today)
    return report.problems, report.warnings


def print_issues(problems: list[str], warnings: list[str]) -> None:
    for w in warnings:
        print(f"⚠️ {w}")
    for p in problems:
        print(f"✗ {p}")


def cmd_check(args: argparse.Namespace, root: Path, today: date) -> int:
    problems, warnings = run_check(root, today)
    print_issues(problems, warnings)
    print("check 通過" if not problems else f"check 沒通過：{len(problems)} 個問題")
    return 1 if problems else 0
