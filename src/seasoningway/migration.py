"""升級既有的旅程資料格式。"""
import json
import posixpath
import re
from pathlib import Path
from urllib.parse import unquote

from .common import RUN, Problem, TRIPS, real_date
from .files import write_text
from .published import publication_paths
from .records import dump_json, parse_json, record_kind, record_paths, schema_url

CACHE_FILES = ("roads.txt", "roads.json", "place_ids.json", "base")
VIEWS = ("budget.md", "bookings.md", "itinerary.md")
GENERATED_START = "<!-- 由 seasoningway 產生"
LEGACY_GENERATED_START = "<!-- 由 core/trips.py 產生，請勿手動編輯。"
OLD_ATTRIBUTES = ("trips/*/budget.md", "trips/*/bookings.md", "trips/*/itinerary.md",
                  "trips/*/map/index.html", "trips/*/**/published.json", "/trip-index.md")


def ensure_out_ignored(root: Path) -> bool:
    path = root / ".gitignore"
    original = path.read_text(encoding="utf-8") if path.is_file() else ""
    if "/out/" in original.splitlines():
        return False
    prefix = original.rstrip("\n") + "\n" if original else ""
    write_text(path, prefix + "/out/\n")
    return True


def add_schema(path: Path, rel: str) -> str | None:
    text = path.read_text(encoding="utf-8")
    data = parse_json(text, rel)
    if not isinstance(data, dict):
        raise Problem(f"{rel}：紀錄要是 JSON 物件")
    url = schema_url(record_kind(rel))
    if "$schema" in data:
        if data["$schema"] != url:
            raise Problem(f"{rel}：$schema 應指向 {url}")
        return None
    # 保留原始數字、欄位順序和其他內容。
    marker = '\n  "$schema": ' + json.dumps(url) + ("," if data else "")
    return re.sub(r"\{", lambda _: "{" + marker + ("\n" if "\n" not in text[1:] else ""), text, count=1)


def generated_markdown(text: str) -> bool:
    return text.startswith((GENERATED_START, LEGACY_GENERATED_START))


def update_view_links(text: str, parent: str, converted: dict[str, str]) -> str:
    def replace(match: re.Match) -> str:
        label, target, fragment = match.groups()
        path = posixpath.normpath(posixpath.join(parent, unquote(target)))
        if path not in converted:
            return match[0]
        name = posixpath.basename(target)
        source = posixpath.basename(converted[path])
        return f"[{source if label == name else label}]({target.removesuffix(name)}{source}{fragment or ''})"

    return re.sub(r"(?<!!)\[([^]\n]+)\]\(([^()#\s]+\.(?:md|html))(#[^()\s]*)?\)", replace, text)


def upgrade_v4(root: Path) -> list[str]:
    trips = sorted(path for path in (root / TRIPS).glob("*") if path.is_dir())
    updates, moves = {}, []
    delete = [root / "trip-index.md"]
    for trip in trips:
        if not trip.resolve().is_relative_to(root.resolve()):
            raise Problem(f"{trip.relative_to(root).as_posix()}：旅程目錄指向資料 repo 外")
        for path in record_paths(trip):
            rel = path.relative_to(root).as_posix()
            if (text := add_schema(path, rel)) is not None:
                updates[path] = text
        for path in publication_paths(trip):
            rel = path.relative_to(root).as_posix()
            state = parse_json(path.read_text(encoding="utf-8"), rel)
            if not isinstance(state, dict) or not all(isinstance(state.get(k), str) and state[k] for k in ("slug", "version")):
                raise Problem(f"{rel}：發布紀錄缺少有效的 slug 或 version")
            if "inputs" not in state:
                updates[path] = dump_json({"$schema": schema_url("published"), "slug": state["slug"],
                                           "version": state["version"], "inputs": {}})
        cache = trip / "cache"
        if not cache.resolve().is_relative_to(trip.resolve()):
            raise Problem(f"{cache.relative_to(root).as_posix()}：快取目錄指向旅程外")
        for name in CACHE_FILES:
            source, target = trip / "map" / name, trip / "cache" / name
            if source.exists():
                if target.exists() or target.is_symlink():
                    raise Problem(f"{target.relative_to(root).as_posix()} 已存在：整合兩份快取後再執行 migrate")
                moves.append((source, target))
        converted_views = {}
        for name in VIEWS:
            view = trip / name
            if view.is_file() and generated_markdown(view.read_text(encoding="utf-8")):
                delete.append(view)
            if not view.exists() or view in delete:
                converted_views[name] = Path(name).stem + ".json"
        page = trip / "map/index.html"
        if page.is_file():
            text = page.read_text(encoding="utf-8")
            if "const BASE =" in text and "const DATA =" in text and "id=\"view-days\"" in text:
                delete.append(page)
        if (trip / "map/config.json").is_file() and (page in delete or not page.exists()):
            converted_views["map/index.html"] = "map/config.json"
        # 紀錄的文字欄位也會寫連結（例如行程備註連到 bookings.md），和 Markdown 一樣改到紀錄檔。
        for path in record_paths(trip):
            text = updates.get(path) or path.read_text(encoding="utf-8")
            new = update_view_links(text, path.parent.relative_to(trip).as_posix(), converted_views)
            if new != text:
                updates[path] = new
        for path in trip.rglob("*.md"):
            if path in delete:
                continue
            text = path.read_text(encoding="utf-8")
            new = text.replace("python3 core/trips.py build", f"{RUN} render")
            new = update_view_links(new.replace("seasoningway build", f"{RUN} render"),
                                    path.parent.relative_to(trip).as_posix(), converted_views)
            if new != text:
                updates[path] = new
    changed = []
    for path, text in updates.items():
        write_text(path, text)
        changed.append(path.relative_to(root).as_posix())
    for source, target in moves:
        target.parent.mkdir(parents=True, exist_ok=True)
        source.rename(target)
        changed.append(target.relative_to(root).as_posix())
    for path in delete:
        if path.is_file() and (path.suffix == ".html" or generated_markdown(path.read_text(encoding="utf-8"))):
            path.unlink()
            changed.append(path.relative_to(root).as_posix())
    attrs = root / ".gitattributes"
    if attrs.is_file():
        text = attrs.read_text(encoding="utf-8")
        kept = [line for line in text.splitlines() if next(iter(line.split()), None) not in OLD_ATTRIBUTES]
        trimmed = "\n".join(line for line in kept if line != "# 第 1 階段沿用的產物標記。").rstrip() + "\n"
        if trimmed != text:
            write_text(attrs, trimmed)
            changed.append(attrs.name)
    if ensure_out_ignored(root):
        changed.append(".gitignore")
    return changed


def upgrade_v5(root: Path) -> list[str]:
    """將地圖預排行程合併到逐日行程，保留既有安排。"""
    updates = {}
    changed = []
    for path in sorted((root / TRIPS).glob("*/map/config.json")):
        trip = path.parents[1]
        rel = path.relative_to(root).as_posix()
        if not trip.resolve().is_relative_to(root.resolve()) or not path.resolve().is_relative_to(trip.resolve()):
            raise Problem(f"{rel}：地圖設定指向旅程外")
        cfg = parse_json(path.read_text(encoding="utf-8"), rel)
        if not isinstance(cfg, dict):
            raise Problem(f"{rel}：紀錄要是 JSON 物件")
        if "preset" not in cfg:
            continue
        preset = cfg.pop("preset")
        if not isinstance(preset, dict) or any(
            not real_date(day) or not isinstance(ids, list) or any(not isinstance(pid, str) for pid in ids)
            for day, ids in preset.items()
        ):
            raise Problem(f"{rel}：preset 應為日期對應地點 id 清單")

        if any(preset.values()):
            itinerary_path = trip / "itinerary.json"
            itinerary_rel = itinerary_path.relative_to(root).as_posix()
            if not itinerary_path.is_file() or not itinerary_path.resolve().is_relative_to(trip.resolve()):
                raise Problem(f"{itinerary_rel}：合併 preset 需要旅程內的行程檔")
            itinerary = parse_json(itinerary_path.read_text(encoding="utf-8"), itinerary_rel)
            days = itinerary.get("days") if isinstance(itinerary, dict) else None
            if not isinstance(days, list) or any(
                not isinstance(day, dict) or not isinstance(day.get("date"), str) or not real_date(day["date"])
                or not isinstance(day.get("places", []), list)
                or any(not isinstance(pid, str) for pid in day.get("places", []))
                for day in days
            ):
                raise Problem(f"{itinerary_rel}：days 應為含日期及可選地點清單的逐日紀錄")
            by_date = {day["date"]: day for day in days}
            scheduled = {pid for day in days for pid in day.get("places", [])}
            count, original_days = 0, len(days)
            for iso, ids in sorted(preset.items()):
                for pid in ids:
                    if pid in scheduled:
                        continue
                    if iso not in by_date:
                        by_date[iso] = {"date": iso}
                        days.append(by_date[iso])
                    by_date[iso].setdefault("places", []).append(pid)
                    scheduled.add(pid)
                    count += 1
            if count:
                if len(days) > original_days:
                    days.sort(key=lambda day: day["date"])
                updates[itinerary_path] = dump_json(itinerary)
                changed.append(f"{itinerary_rel}：併入 {count} 個預排地點")

        updates[path] = dump_json(cfg)
        changed.append(f"{rel}：移除 preset")
    for path, text in updates.items():
        write_text(path, text)
    return changed


# 第 6 版：地點卡片的欄位。只搬欄位，不改寫句子。
LABEL_SOURCE = re.compile(r"(.*?)\s*[（(]([^（）()]*)[）)]\s*")
TITLE_DATE = re.compile(r"(.*?)\s*[（(]\s*查詢於\s*(\d{4}-\d{2}-\d{2})\s*[）)]\s*")
# 明確同義的項目名稱 → 固定項目；那個地點已經有固定項目時不改，免得併成兩列同名
CORE_SYNONYMS = {"營業時間": "營業", "開放時間": "營業", "定休日": "休息", "公休": "休息", "公休日": "休息",
                 "門票": "費用", "票價": "費用", "入場費": "費用", "停車場": "停車", "訂位": "預約"}
VISIT_USER = "使用者定的時間"
# 備註有這些字就當估計：有來源的估計（來源只佐證別的事）標成「來源建議」會誤導，反過來只是保守
VISIT_ESTIMATE = re.compile(r"估|沒有找到|沒有寫|沒寫|未提供|Claude|Codex")
OFFICIAL = frozenset({"官網", "官方", "官方網站", "公式", "公式サイト"})
SOURCE_SEP = re.compile(r"[、・,，/／]")


def split_label(label: str, is_source=lambda text: True) -> tuple[str, str]:
    """「營業（官網）」→（「營業」，「官網」）。只拆結尾的括號，連續好幾個都拆；
    is_source 認不出是出處的（例如「費用（大人）」的限定詞）留在名稱裡，卡片上才看得到。"""
    found = []
    while (m := LABEL_SOURCE.fullmatch(label)) and m[1].strip() and m[2].strip() and is_source(m[2].strip()):
        label = m[1].strip()
        found.insert(0, m[2].strip())
    return label, "、".join(found)


LIST_MARK = re.compile(r"^(?:[-*+]\s+|[・•]\s*)")


def split_sentences(text: str) -> list[str]:
    """依句號和換行拆成條列；括號、引號、Markdown 連結文字裡的句號不拆，每條開頭的清單符號（- * ・ •）去掉。"""
    out, depth, current = [], 0, ""
    for ch in text:
        if ch in "（(「『[":
            depth += 1
        elif ch in "）)」』]":
            depth = max(0, depth - 1)
        if ch in "。\n" and not depth:
            out.append(current.strip())
            current = ""
        else:
            current += ch
    return [s for s in (LIST_MARK.sub("", s.strip()) for s in (*out, current)) if s]


def swap_key(record: dict, key: str, pairs: list[tuple]) -> dict:
    """保留欄位順序，把 key 這一欄換成 pairs（零個、一個或好幾個欄位）。"""
    return {k: v for name, value in record.items() for k, v in (pairs if name == key else [(name, value)])}


def card_fields_v6(place: dict, sites: tuple[str, ...] = ()) -> dict[str, int]:
    """就地把一筆地點改成第 6 版的欄位，回傳各種改動的數量；sites 是地圖設定裡評分網站的名稱。
    型別不對的欄位不動，留給 check 報。"""
    done = dict.fromkeys(("source", "synonym", "notes", "by_source", "by_estimate", "by_user", "date"), 0)
    facts = place.get("facts")
    if isinstance(facts, list):
        facts = [fact for fact in facts if isinstance(fact, dict) and isinstance(fact.get("label"), str)]
        known = {*OFFICIAL, *sites}
        for holder in (place, place.get("visit")):
            sources = holder.get("sources") if isinstance(holder, dict) else None
            for s in sources if isinstance(sources, list) else []:
                if isinstance(s, dict) and isinstance(s.get("title"), str):
                    m = TITLE_DATE.fullmatch(s["title"])
                    known.add((m[1] if m else s["title"]).strip())

        def is_source(text: str) -> bool:
            # 括號裡每一段都要正好是官網、評分網站或這筆的來源標題才算出處；
            # 只是包含那些字的（「官方停車場」「平日」）是限定詞，留在名稱裡
            parts = [part.strip() for part in SOURCE_SEP.split(text)]
            return all(part in known for part in parts)
        split = [split_label(fact["label"], is_source) for fact in facts]
        names = [CORE_SYNONYMS.get(label, label) for label, _ in split]
        for fact, (label, source) in zip(facts, split):
            # 拆完會和另一列同名或同義（兩個網站各說各的營業時間）就不拆：留著括號才分得出是誰說的
            if label != fact["label"] and names.count(CORE_SYNONYMS.get(label, label)) == 1:
                fact["label"] = label
                fact.setdefault("source", source)
                done["source"] += 1
        labels = {fact["label"] for fact in facts}
        for fact in facts:
            new = CORE_SYNONYMS.get(fact["label"])
            if new and new not in labels:
                fact["label"] = new
                labels.add(new)
                done["synonym"] += 1
    season = place.get("season")
    if isinstance(season, dict) and isinstance(season.get("note"), str) and "notes" not in season:
        notes = split_sentences(season["note"])
        place["season"] = swap_key(season, "note", [("notes", notes)] if notes else [])
        done["notes"] += 1
    visit = place.get("visit")
    if isinstance(visit, dict) and "by" not in visit:
        note = visit.get("note") if isinstance(visit.get("note"), str) else ""
        if note.startswith(VISIT_USER):
            by = "user"
        elif not visit.get("sources") or VISIT_ESTIMATE.search(note):
            by = "estimate"
        else:
            by = "source"
        place["visit"] = visit = swap_key(visit, "max", [("max", visit["max"]), ("by", by)]) if "max" in visit else {**visit, "by": by}
        done["by_" + by] += 1
    for holder in (place, visit):
        sources = holder.get("sources") if isinstance(holder, dict) else None
        if not isinstance(sources, list):
            continue
        for i, source in enumerate(sources):
            title = source.get("title") if isinstance(source, dict) else None
            m = TITLE_DATE.fullmatch(title) if isinstance(title, str) else None
            if m and real_date(m[2]) and "as_of" not in source:
                sources[i] = swap_key(source, "title", ([("title", m[1])] if m[1] else []) + [("as_of", m[2])])
                done["date"] += 1
    return done


def upgrade_v6(root: Path) -> list[str]:
    """地點卡片的欄位：項目出處、當月注意、停留時間的依據、來源日期各有自己的欄位。"""
    updates, changed = {}, []
    words = {"source": "項目名稱的出處移到 source {} 項", "synonym": "同義的項目改用固定名稱 {} 項", "notes": "season.note 改成條列的 season.notes {} 筆",
             "by_source": "停留時間標成來源建議 {} 筆", "by_estimate": "停留時間標成估計 {} 筆", "by_user": "停留時間標成使用者定的 {} 筆",
             "date": "來源標題裡的查詢日期移到 as_of {} 項"}
    for folder in sorted(path for path in (root / TRIPS).glob("*/places") if path.is_dir()):
        rel_folder = folder.relative_to(root).as_posix()
        if not folder.resolve().is_relative_to(root.resolve()):
            raise Problem(f"{rel_folder}：地點目錄指向資料 repo 外")
        total, files = dict.fromkeys(words, 0), 0
        try:  # 評分網站的名稱：認項目名稱括號裡的出處用。設定檔壞掉由 check 報
            ratings = parse_json((folder.parent / "map/config.json").read_text(encoding="utf-8"), rel_folder)["ratings"]
            sites = tuple(name for r in ratings for name in (r.get("name"), r.get("site")) if isinstance(name, str) and name)
        except (OSError, ValueError, Problem, KeyError, TypeError, AttributeError):
            sites = ()
        for path in sorted(folder.glob("*.json")):
            rel = path.relative_to(root).as_posix()
            if not path.resolve().is_relative_to(folder.resolve()):
                raise Problem(f"{rel}：地點檔指向旅程外")
            place = parse_json(path.read_text(encoding="utf-8"), rel)
            if not isinstance(place, dict):
                raise Problem(f"{rel}：紀錄要是 JSON 物件")
            done = card_fields_v6(place, sites)
            if any(done.values()):
                updates[path] = dump_json(place)
                files += 1
                for key, n in done.items():
                    total[key] += n
        if files:
            parts = "、".join(text.format(total[key]) for key, text in words.items() if total[key])
            changed.append(f"{rel_folder}：{files} 個地點檔改成新欄位（{parts}）")
    for path, text in updates.items():
        write_text(path, text)
    if changed:
        changed.append(f"句子沒有改寫：還沒結束的旅程裡要照新規則改寫的地點由 check 以 ⚠️ 列出，照 {RUN} guide rewrite-cards 分批改")
    return changed

