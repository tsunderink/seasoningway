"""把頁面資料（data.page_data）、行政區界（map/regions.json）、底圖圖磚清單（cache/base/）合成 index.html。"""
import datetime
import hashlib
import html
import json
import math
import re
import urllib.parse
from dataclasses import dataclass

from importlib.resources import files
from pathlib import PurePosixPath

from ..common import Problem

from .data import MapTrip, drives

ASSETS = files(__package__)


def centroid(ring):
    a = cx = cy = 0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
        c = x0 * y1 - x1 * y0; a += c; cx += (x0 + x1) * c; cy += (y0 + y1) * c
    a /= 2
    return (cx / (6 * a), cy / (6 * a), abs(a)) if a else (ring[0][0], ring[0][1], 0)


def dates_text(start: str, end: str) -> str:
    """「2099 年 1 月 3 日至 8 日，共 6 天。」；跨月、跨年寫完整。"""
    a, b = datetime.date.fromisoformat(start), datetime.date.fromisoformat(end)
    head = f"{a.year} 年 {a.month} 月 {a.day} 日至"
    tail = f" {b.day} 日" if (a.year, a.month) == (b.year, b.month) else \
        f" {b.month} 月 {b.day} 日" if a.year == b.year else f" {b.year} 年 {b.month} 月 {b.day} 日"
    return f"{head}{tail}，共 {(b - a).days + 1} 天。"


def credits_html(credits: list[dict]) -> str:
    """頁尾出處：地圖設定 basemap.credits 列的資料（引擎畫底圖固定用的 OSM、Protomaps、山影寫在模板裡）。"""
    out = ""
    for c in credits:
        src = f'<a href="{html.escape(c["url"])}">{html.escape(c["source"])}</a>' if c.get("url") else html.escape(c["source"])
        out += f'<span class="sep" aria-hidden="true">・</span>{html.escape(c["what"])} 出典：{src}'
    return out


def script_json(value, compact: bool = False) -> str:
    """放進 inline <script> 的 JSON。< > & 轉成 \\u 跳脫：地點的文字可能抄自網頁，含 </script> 會跳出 script 執行。"""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":") if compact else None)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


# 標題字體：只向 Google Fonts 要頁面用得到的字（text= 參數），整套中文字體每種粗細都有一兩 MB。
# text= 的字太多（約 850 字以上）時 Google Fonts 不理會，照樣給整套：每 FONT_CHUNK 個字分成一個請求
DISPLAY_FONT = "Noto+Serif+TC:wght@600;700"
FONT_CHUNK = 600
COMMENT_RE = re.compile(r"/\*.*?\*/|<!--.*?-->|(?<!:)//[^\n]*", re.S)


def display_text(template: str, texts: list[str]) -> list[str]:
    """標題字體會用到的字，每 FONT_CHUNK 個一組：模板裡固定的字（例如「第」「天」「住」）、texts（標題、地點名稱與簡稱、每天的備註、地名）裡的
    中日文字與全形標點，加上 ASCII 可印字元。沒涵蓋到的字（例如符號）由下一個字體補上，不會缺字，只是字形不同。"""
    texts = [COMMENT_RE.sub("", template), *texts]
    cjk = lambda c: "\u3000" <= c <= "\u9fff" or "\uf900" <= c <= "\uffef" or "\U00020000" <= c <= "\U0003ffff"
    chars = "".join(sorted({c for text in texts for c in text if cjk(c)} | {chr(c) for c in range(0x21, 0x7f)}))
    return [chars[i:i + FONT_CHUNK] for i in range(0, len(chars), FONT_CHUNK)]


def display_font_links(chunks: list[str]) -> str:
    return "\n".join(f'<link href="{html.escape(href)}" rel="stylesheet">' for href in (
        f"https://fonts.googleapis.com/css2?family={DISPLAY_FONT}&text={urllib.parse.quote(text, safe='')}&display=swap"
        for text in chunks))


def file_version(path) -> str:
    """內容的雜湊：頁面把看過的照片、大圖存在瀏覽器，換了內容（檔名相同）時靠它認出舊的那份。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


@dataclass
class MapPage:
    trip: MapTrip
    data: dict
    geo: dict
    labels: list[dict]
    base: dict
    road_data: str | None


def load_page(t: MapTrip, data: dict) -> MapPage:
    """驗證地圖來源與快取並整理頁面所需資料。"""
    where = f"trips/{t.dir.name}/map"
    for parent in (t.map, t.cache):
        if not parent.resolve().is_relative_to(t.dir):
            raise Problem(f"{where}：地圖來源或快取目錄指向旅程外")
    base_files = (t.cache / "base/tiles.json", t.cache / "base/places.json")
    # 沒畫過底圖（cache/base/ 沒有檔）：照樣產生地圖頁，只是沒有底圖。只剩圖磚、兩個 JSON 不見時照缺檔報。
    # 行政區界（map/regions.json）可有可無
    blank = not any(p.is_file() for p in (t.cache / "base").rglob("*"))
    required = () if blank else base_files
    missing = [p.relative_to(t.dir).as_posix() for p in required if not p.is_file()]
    roads_path = t.cache / "roads.txt"
    # 不開車的旅程（設定沒有 drive）不內嵌路網、不列路網出處，以前抓過的快取（連結也一樣）不讀也不檢查
    drive = drives(t.config)
    if drive and roads_path.is_symlink():
        raise Problem(f"{where}：cache/roads.txt 不能是檔案連結")
    has_road_data = drive and roads_path.is_file()
    has_road_metadata = drive and (t.cache / "roads.json").is_file()
    if has_road_data != has_road_metadata:
        missing.append("cache/roads.txt" if has_road_metadata else "cache/roads.json")
    if missing:
        raise Problem(f"trips/{t.dir.name}/ 還缺 {'、'.join(missing)}，地圖頁產生不了。見 docs/tripmap.md。")
    regions = t.map / "regions.json"
    geo = json.loads(regions.read_text(encoding="utf-8")) if regions.is_file() else {"type": "FeatureCollection", "features": []}
    if not isinstance(geo.get("features"), list):
        raise Problem(f"{where}/regions.json：features 要是陣列")
    labels = []
    for f in geo["features"]:
        best = max((centroid(p[0]) for p in f["geometry"]["coordinates"]), key=lambda c: c[2])
        labels.append({"zh": f["properties"]["zh"], "lon": round(best[0], 3), "lat": round(best[1], 3), "focus": f["properties"].get("focus", False)})
    if blank:
        base = {"blank": True, "roads": has_road_data, **blank_bounds(data["spots"]), "places": []}
        return finish(t, data, geo, labels, base, roads_path, has_road_data, where)
    # 底圖：base/tiles.json（basemap_tiles.py 產生）＝外圍、細緻兩層圖磚每個縮放的範圍，和有哪些 4×4 拼成的大圖（全是海的沒存）
    tiles = json.loads((t.cache / "base" / "tiles.json").read_text(encoding="utf-8"))
    zs = sorted(int(z) for z in tiles["ranges"])
    if not zs or any(not 0 <= z <= 30 for z in zs):
        raise Problem(f"{where}：cache/base/tiles.json 的縮放範圍無效")
    fine = tiles["fine_min"]
    if type(fine) is not int or fine not in zs or fine - 1 not in zs:
        raise Problem(f"{where}：cache/base/tiles.json 缺少細緻或外圍縮放資料")
    if not isinstance(tiles["have"], dict) or type(tiles["atlas"]) is not int or tiles["atlas"] < 1:
        raise Problem(f"{where}：cache/base/tiles.json 的圖磚索引格式錯誤")
    versions = {}
    for zoom, values in tiles["have"].items():
        if zoom not in tiles["ranges"] or not isinstance(values, list):
            raise Problem(f"{where}：cache/base/tiles.json 的圖磚索引格式錯誤")
        for value in values:
            if not isinstance(value, str) or not re.fullmatch(r"\d+/\d+", value):
                raise Problem(f"{where}：cache/base/tiles.json 的圖磚索引格式錯誤")
            relative = f"base/tiles/light/{zoom}/{value.replace('/', '-')}.webp"  # 深色由頁面調色，以前畫的深色圖磚不用
            if not (t.cache / relative).is_file():
                raise Problem(f"{where}：缺少 cache/{relative}")
            versions[f"{zoom}/{value.replace('/', '-')}"] = file_version(t.cache / relative)

    def bounds(z):
        x0, x1, y0, y1 = tiles["ranges"][str(z)]
        if not all(type(v) is int and 0 <= v < 2 ** z for v in (x0, x1, y0, y1)) or x1 < x0 or y1 < y0:
            raise Problem(f"{where}：cache/base/tiles.json 的 bounds 格式錯誤")
        lat = lambda y: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / 2 ** z))))
        # 四捨五入：各平台的數學函式庫最後一位可能不同（Windows 和 Linux 產生的頁面要一樣）
        return {k: round(v, 6) for k, v in {"north": lat(y0), "south": lat(y1 + 1), "west": x0 / 2 ** z * 360 - 180,
                                             "east": (x1 + 1) / 2 ** z * 360 - 180}.items()}
    detail = tiles.get("detail_min")  # 補細節的縮放（只畫了景點附近）：缺的大圖由下層放大補上
    if detail is not None and (type(detail) is not int or detail not in zs or detail <= fine):
        raise Problem(f"{where}：cache/base/tiles.json 的 detail_min 無效")
    base = {"fine": bounds(zs[-1]), "wide": bounds(tiles["fine_min"] - 1),
            "tiles": {"date": tiles["date"], "fine_min": tiles["fine_min"], "max": zs[-1], "atlas": tiles["atlas"],
                      "ranges": tiles["ranges"], "have": tiles["have"], "v": versions,
                      **({"detail_min": detail} if detail is not None else {})}}
    # 地名（base/places.json，basemap_tiles.py 產生）：圖磚裡不畫字，地圖頁照分級畫
    base["places"] = json.loads((t.cache / "base" / "places.json").read_text(encoding="utf-8"))
    if not isinstance(base["places"], list):
        raise Problem(f"{where}：cache/base/places.json 要是陣列")
    return finish(t, data, geo, labels, base, roads_path, has_road_data, where)


def blank_bounds(spots: list[dict]) -> dict:
    """沒有底圖時地圖的範圍：細緻＝所有地點外擴 0.2 度，外圍＝再外擴 3 度（拉遠看全程時能移動的範圍）。"""
    lat = [s["lat"] for s in spots]; lon = [s["lon"] for s in spots]
    box = lambda pad: {"north": round(min(max(lat) + pad, 85), 6), "south": round(max(min(lat) - pad, -85), 6),
                       "west": round(max(min(lon) - pad, -180), 6), "east": round(min(max(lon) + pad, 180), 6)}
    return {"fine": box(0.2), "wide": box(3.2)}


def finish(t: MapTrip, data: dict, geo: dict, labels: list[dict], base: dict, roads_path, has_road_data: bool, where: str) -> MapPage:
    for spot in data["spots"]:
        if (photo := spot.get("photo")) is not None:
            relative = photo["file"]
            path = PurePosixPath(relative)
            if (not path.parts or path.parts[0] != "photos" or ".." in path.parts or "\\" in relative
                    or not (t.map / relative).is_file()):
                raise Problem(f"{where}：{spot['id']} 的照片要指向 map/photos/ 的檔案")
            spot["photo"] = {**photo, "v": file_version(t.map / relative)}
    road_data = roads_path.read_text(encoding="utf-8").strip() if has_road_data else None
    return MapPage(t, data, geo, labels, base, road_data)


OSM = '<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap 貢獻者</a>（ODbL）'
SEP = '<span class="sep" aria-hidden="true">・</span>'
BASE_CREDIT = (f'底圖 {OSM}，<a href="https://protomaps.com/">Protomaps</a> <span id="tiles-date"></span> 版，Claude 繪製{SEP}'
               '山影 <a href="https://registry.opendata.aws/terrain-tiles/">Terrain Tiles on AWS</a>（Mapzen）')
BLANK_CREDIT = "這個地區還沒有底圖"
ROADS_CREDIT = f"路網 {OSM}"


def render(page: MapPage) -> str:
    """用驗證過的地圖資料產生 index.html。"""
    t, data, geo, labels, base = page.trip, page.data, page.geo, page.labels, page.base
    cfg = t.config
    texts = data["page"]["texts"]
    slots = {f"<!--__{key}__-->": html.escape(value, quote=False) for key, value in {
        "TITLE": cfg["title"], "HEADING": cfg.get("heading", cfg["short_title"] + "：我的行程"),
        "DATES": dates_text(t.start, t.end), "DRIVE_NOTE": texts["drive_note"],
        "RATINGS_NOTE": cfg.get("ratings_note", ""),
    }.items()}
    slots["<!--__CREDITS__-->"] = credits_html(data["page"]["credits"])
    # 頁尾的底圖出處寫進 HTML，不靠 JS 改寫：關掉 JS 時也對
    slots["<!--__BASE_CREDIT__-->"] = ((BLANK_CREDIT + (SEP + ROADS_CREDIT if base["roads"] else "")) if base.get("blank")
                                       else BASE_CREDIT)
    slots["/*__LEAFLET_CSS__*/"] = (ASSETS / "leaflet-1.9.4.css").read_text(encoding="utf-8")
    slots |= {"/*__DATA__*/null": script_json(data), "/*__GEO__*/null": script_json(geo, compact=True),
              "/*__LABELS__*/null": script_json(labels), "/*__BASE__*/null": script_json(base, compact=True),
              "/*__ROADS__*/null": script_json(page.road_data)}
    page = (ASSETS / "template.html").read_text(encoding="utf-8")
    font_text = display_text(page, [cfg["title"], cfg.get("heading", ""), cfg["short_title"],
                                     *(s["name"] for s in data["spots"]), *(s.get("label", "") for s in data["spots"]),
                                     *data["trip"]["notes"].values(), *(l["zh"] for l in labels)])
    slots |= {"<!--__DISPLAY_FONT__-->": display_font_links(font_text), "/*__FONT_TEXT__*/[]": script_json(font_text, compact=True)}
    # 一次換完：分次 replace 的話，前面塞進去的文字裡如果有後面的佔位符，也會被換掉
    return re.sub("|".join(map(re.escape, slots)), lambda m: slots[m[0]], page)
