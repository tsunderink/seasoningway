"""讀地點、地圖設定、逐日行程和旅程日期，整理成地圖頁內嵌的資料。"""
import json
import re
from pathlib import Path
from urllib.parse import urlparse

from ..common import Problem, real_date

from ..records import parse_front_matter, read_record, record_problems, ref_problems
DRIVE_NOTE_REST = ("，不含塞車和天候；實際以每天的「Google 地圖 ↗」為準，"
                   "中途點超過 3 個時請用 App 開。推薦度是 Claude 的評估；停留時間由誰定寫在各張卡片上。")
DEFAULT_TEXTS = {
    "drive_note": "開車路線與時數沿 OpenStreetMap 的主要道路粗估" + DRIVE_NOTE_REST,
    "lodging_note": "放具體的旅館和酒店；想加哪一家，把名字告訴 Claude。",
    "region_word": "地區",
}
# 沒有路網（cache/roads.txt）時時數全是直線估算，頁尾不寫沿道路
STRAIGHT_NOTE = "開車時數以直線距離粗估" + DRIVE_NOTE_REST
# 不開車的旅程（設定沒有 drive）：頁尾不提開車
NO_DRIVE_NOTE = "推薦度是 Claude 的評估；停留時間由誰定寫在各張卡片上。"


def drives(config: dict) -> bool:
    """這趟開不開車：地圖設定有 drive 就開（schema 擋掉 null 和空物件）。data、render、fetch 都用這個判斷。"""
    return "drive" in config


def drive_warnings(t: "MapTrip") -> list[str]:
    """不開車的旅程裡和開車有關、但被略過的設定（check 提醒）。"""
    if drives(t.config):
        return []
    where = f"trips/{t.dir.name}/map/config.json"
    warnings = []
    if "drive_note" in t.config.get("texts", {}):
        warnings.append(f"{where}：沒有 drive（不開車），頁尾仍用自訂的 texts.drive_note；內容提到開車就改寫或刪掉")
    rentals = sorted(p["id"] for p in t.places if "rental" in p)
    if rentals:
        warnings.append(f"{where}：沒有 drive，地圖頁當成不開車的旅程，租車點（{'、'.join(rentals)}）不算開車；"
                        "要開車就加上 drive，不開車就拿掉這些地點的 rental")
    return warnings


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


class MapTrip:
    """一趟旅程的地圖頁輸入。資料有問題就丟 Problem（訊息和 check 的一樣）。"""

    def __init__(self, trip_dir: Path):
        self.dir = trip_dir.resolve()
        self.map = self.dir / "map"
        self.cache = self.dir / "cache"
        root = self.dir.parents[1]  # repo 根目錄（trips/<旅程> 往上兩層）
        problems = []
        sources = [self.map / "config.json", *sorted((self.dir / "places").glob("*.json"))]
        for path in sources:
            problems += record_problems(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8"))
        meta = parse_front_matter((self.dir / "README.md").read_text(encoding="utf-8")) or {}
        if not meta.get("start") or not meta.get("end"):
            problems.append(f"{self.dir.relative_to(root).as_posix()}/README.md 開頭要有 start、end（地圖頁的日期）")
        else:
            start, end = real_date(meta["start"]), real_date(meta["end"])
            if start is None or end is None or end < start:
                problems.append(f"{self.dir.relative_to(root).as_posix()}/README.md：地圖的日期區間錯誤")
        if problems:
            raise Problem("\n".join(problems))
        self.config = load_json(self.map / "config.json")
        self.places = [load_json(p) for p in sources[1:]]
        self.start, self.end = str(meta["start"]), str(meta["end"])
        self.by_id = {p["id"]: p for p in self.places}

    def optional(self, name: str, default=None, *, cached=False):
        path = (self.cache if cached else self.map) / name
        return load_json(path) if path.exists() else default


def map_query(place: dict, cfg: dict) -> str | None:
    """地圖 App 搜尋這個點的文字：原文名稱＋地區，Google 才會顯示景點名而不是地址。
    地點的 map_query 可以指定（名稱有兩個地方、太長），false 表示用座標（泛指一類的店、列車），回傳 None。"""
    q = place.get("map_query")
    if q is False:
        return None
    if isinstance(q, str):
        return q
    name = re.sub(r"【.*?】", "", place.get("local_name", place["name"]))
    name = re.sub(r"[（(](.*?)[）)]", r" \1", name)
    region = place["region"].split("・")[0]
    for old, new in cfg.get("search", {}).get("region_replace", []):
        region = region.replace(old, new)
    return re.sub(r"\s+", " ", f"{name} {region}").strip()


def dur_text(m: int) -> str:
    """分鐘寫成「45 分鐘」「1.5 小時」「1 小時 15 分鐘」（template.html 的 durText 同一套寫法）。"""
    if m < 60:
        return f"{m} 分鐘"
    return f"{m / 60:g} 小時" if m % 30 == 0 else f"{m // 60} 小時 {m % 60} 分鐘"


def visit_text(v: dict) -> str:
    """預計停留時間：「1–1.5 小時」「30–45 分鐘」「45 分鐘–1 小時」。"""
    a, b = v["min"], v["max"]
    if a == b:
        return dur_text(a)
    if b < 60:
        return f"{a}–{b} 分鐘"
    if a >= 60 and a % 30 == 0 and b % 30 == 0:
        return f"{a / 60:g}–{b / 60:g} 小時"
    return f"{dur_text(a)}–{dur_text(b)}"


def links(sources: list[dict], as_of: str) -> list[dict]:
    """頁面上的來源連結 {t, u, d}：只放網址（研究筆記的相對路徑在 artifact 上打不開）；沒有標題的用網域；
    d＝查詢日期，來源自己的 as_of，沒寫就是所屬那一筆的（as_of：地點的，或停留時間的）。"""
    return [{"t": s.get("title") or urlparse(s["url"]).netloc, "u": s["url"], "d": s.get("as_of", as_of)}
            for s in sources if s["url"].startswith("http")]


def page_fact(f: dict) -> dict:
    """實用資訊的一個項目 → 頁面欄位：l＝名稱、v＝單一值或 i＝選項 [名稱, 值, 條件]、n＝共用的條件。出處（source）不進頁面。"""
    out = {"l": f["label"]}
    if "items" in f:
        out["i"] = [[i["name"], i["value"], *([i["note"]] if "note" in i else [])] for i in f["items"]]
    else:
        out["v"] = f["value"]
    if "note" in f:
        out["n"] = f["note"]
    return out


def page_spot(p: dict, cfg: dict, place_ids: dict, photos: dict) -> dict:
    """一筆地點 → 頁面用的精簡欄位（template.html 讀這些名稱）。"""
    s = {"id": p["id"], "name": p["name"], "local": p.get("local_name", p["name"]), "region": p["region"],
         "lat": p["location"]["lat"], "lon": p["location"]["lon"], "cats": p["categories"], "summary": p["summary"]}
    if "short_name" in p:
        s["label"] = p["short_name"]
    if p["location"].get("approximate"):
        s["approx"] = True
    if "detail" in p:
        s["detail"] = p["detail"]
    season = p.get("season", {})
    for key, out in (("tier", "tier"), ("why", "tier_why"), ("notes", "season_notes")):
        if key in season:
            s[out] = season[key]
    facts = [page_fact(f) for f in p.get("facts", [])]
    contact = p.get("contact", {})
    facts += [{"l": label, "v": contact[key]} for key, label in (("address", "地址"), ("phone", "電話")) if key in contact]
    if facts:
        s["facts"] = facts
    order = {r["site"]: i for i, r in enumerate(cfg.get("ratings", []))}
    ratings = sorted((r for r in p.get("ratings", []) if r["site"] in order), key=lambda r: order[r["site"]])
    if ratings:
        s["ratings"] = ratings
    s["sources"] = links(p.get("sources", []), p["as_of"])
    s["as_of"] = p["as_of"]
    if "website" in p:
        s["website"] = p["website"]
    if "visit" in p:
        v = p["visit"]
        s["visit"] = {"min": v["min"], "max": v["max"], "by": v["by"], "note": v["note"], "sources": links(v["sources"], v["as_of"])}
    if "lodging" in p:
        s["lodging"] = p["lodging"]["area"]
    if "rental" in p:
        s["rental"] = p["rental"]
    q = map_query(p, cfg)
    if q:
        s["gq"] = q
        if p["id"] in place_ids:
            s["gpid"] = place_ids[p["id"]]
    if p["id"] in photos:
        s["photo"] = photos[p["id"]]
    return s


def bookings(t: MapTrip) -> list[dict]:
    """bookings.json 的項目；沒有這個檔就是空的。"""
    root, path = t.dir.parents[1], t.dir / "bookings.json"
    if not path.is_file():
        return []
    data = read_record(root, path)
    problems = ref_problems(root, path.relative_to(root).as_posix(), "bookings", data)
    if problems:
        raise Problem("\n".join(problems))
    return data["items"]


def booked_places(items: list[dict]) -> dict[str, list[dict]]:
    """已訂、指向地點的項目 → {地點 id: [頁面欄位]}，卡片的「你的預訂」用：
    i＝項目、d／e＝第一天／最後一天、c＝免費取消期限、p＝平台、r＝明細 [名稱, 值]。"""
    out: dict[str, list[dict]] = {}
    for b in sorted(items, key=lambda b: b.get("date", "9999")):
        if b["status"] != "已訂" or "place" not in b:
            continue
        s = {"i": b["item"], **{short: b[key] for short, key in (("d", "date"), ("e", "end_date"), ("c", "cancel_by"), ("p", "platform")) if key in b}}
        if "details" in b:
            s["r"] = [[d["label"], d["value"]] for d in b["details"]]
        out.setdefault(b["place"], []).append(s)
    return out


def todo_bookings(items: list[dict]) -> list[dict]:
    """還沒訂的項目，頁首「下一個要做的事」用，照 bookings.md 待訂清單的順序（沒寫 book_on 的最前面），「看需要」排在後面：
    i＝項目、k＝狀態、d＝使用的第一天、e＝最後一天（跨好幾天的；過了就不顯示）、b＝打算哪天訂、w＝建議預訂時間、p＝平台。
    i、w、p 是 Markdown，連結由頁面轉（template.html 的 mdHTML）。"""
    out = []
    for status in ("待訂", "看需要"):
        for b in sorted((b for b in items if b["status"] == status), key=lambda b: b.get("book_on", "")):
            out.append({"i": b["item"], "k": status, **{short: b[key] for short, key in (
                ("d", "date"), ("e", "end_date"), ("b", "book_on"), ("w", "when"), ("p", "platform")) if key in b}})
    return out


def cancel_deadlines(items: list[dict]) -> list[dict]:
    """已訂、有免費取消期限的項目，照期限排：i＝項目、c＝免費取消期限、p＝平台。快到期的由頁面照打開那天挑出來放在頁首。"""
    return [{"i": b["item"], "c": b["cancel_by"], **({"p": b["platform"]} if "platform" in b else {})}
            for b in sorted((b for b in items if b["status"] == "已訂" and "cancel_by" in b), key=lambda b: b["cancel_by"])]


def page_data(t: MapTrip) -> dict:
    """頁面內嵌的 DATA：地點、類別、旅程骨架、開車參數、頁面文字。"""
    cfg = t.config
    place_ids = t.optional("place_ids.json", {"ids": {}}, cached=True)["ids"]
    photos = t.optional("photos.json", {})
    drive = cfg["drive"] if drives(cfg) else None  # 不開車的旅程：路網快取留著也不用
    roads = t.optional("roads.json", cached=True) if drive else None
    known = {c["id"] for c in cfg["categories"]}
    unknown = sorted({c for p in t.places for c in p["categories"]} - known)
    if unknown:
        raise Problem(f"{t.map.name}/config.json 的 categories 沒有定義：{'、'.join(unknown)}（地點用到的類別都要列）")
    home = cfg["home"]
    if home not in t.by_id:
        raise Problem(f"map/config.json 指到不存在的地點 {home}（places/{home}.json）")
    root = t.dir.parents[1]
    itinerary_path = t.dir / "itinerary.json"
    itinerary = read_record(root, itinerary_path)
    problems = ref_problems(root, itinerary_path.relative_to(root).as_posix(), "itinerary", itinerary)
    if problems:
        raise Problem("\n".join(problems))
    preset = {
        day["date"]: {target: day[source] for source, target in (("places", "ids"), ("stay_place", "stay")) if source in day}
        for day in itinerary["days"]
    }
    items = bookings(t)
    booked = booked_places(items)
    spots = [page_spot(p, cfg, place_ids, photos) | ({"booked": booked[p["id"]]} if p["id"] in booked else {}) for p in t.places]
    dates = sorted(p["as_of"] for p in t.places)
    lat = [p["location"]["lat"] for p in t.places]
    lon = [p["location"]["lon"] for p in t.places]
    view = cfg.get("view") or {"lat": round((min(lat) + max(lat)) / 2, 2), "lon": round((min(lon) + max(lon)) / 2, 2), "zoom": 6}
    straight = (drive or {}).get("straight", {"express": [1.2, 80], "local": [1.35, 50], "express_km": 40})
    network = (drive or {}).get("network", {"speed": [80, 55, 50, 45, 35, 25], "link": 45})
    return {
        "as_of": f"{dates[0]}～{dates[-1]}" if dates else "",
        "spots": spots,
        "cats": [[c["id"], c["glyph"], c["name"]] for c in cfg["categories"]],
        "trip": {"start": t.start, "end": t.end, "home": home, "holidays": cfg.get("holidays", {}),
                 "notes": cfg.get("notes", {}), "preset": preset, "todo": todo_bookings(items), "cancel": cancel_deadlines(items)},
        "road": {"express": straight["express"], "local": straight["local"], "express_km": straight["express_km"], "net": network},
        "max_h": drive["max_hours"] if drive else None,
        "roads": {"asof": roads["asof"], "snap": roads["snap"]} if roads else None,
        "page": {
            "short": cfg["short_title"], "storage": cfg["storage_prefix"], "view": view,
            "region_order": cfg.get("region_order", []), "season": cfg["season"]["label"], "tiers": cfg["season"]["tiers"],
            "ratings": cfg.get("ratings", []), "credits": cfg.get("basemap", {}).get("credits", []),
            "road_info": drive.get("road_info") if drive else None,
            "texts": {**DEFAULT_TEXTS, **({"drive_note": NO_DRIVE_NOTE} if not drive else {} if roads else {"drive_note": STRAIGHT_NOTE}),
                      **cfg.get("texts", {})},
        },
    }
