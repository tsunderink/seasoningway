"""畫地圖頁的底圖圖磚：OpenStreetMap 資料（Protomaps 每日建置）＋ AWS Terrain Tiles 山影＋鐵路。

哪個地區都能畫。範圍、縮放取地圖設定 map/config.json 的 basemap；沒寫範圍就照地點的經緯度算（auto_ranges）。
鐵路：沒給檔案時取細緻範圍內 OSM 的一般鐵路（rail_from_tiles）；日本可以給國土數值情報 N02，分新幹線、JR、其他三種畫法。
地名：預設取當地寫法（OSM 的 name），地圖設定的 basemap.name_langs 可以指定優先的語言；
有 map/regions.json（行政區界，GeoJSON，properties 有 zh＝名稱、focus＝是不是重點地區）時只畫界線範圍內的地名。

準備（只有重畫底圖時才需要；用 python3 sw.py fetch <旅程> basemap 時由 fetch.prepare_basemap_tools 自動裝）：
  工作資料夾裡 npm i maplibre-gl@5 @protomaps/basemaps@5
  pip install pmtiles shapely mapbox-vector-tile requests pillow numpy
直接執行：
  python3 -m seasoningway.tripmap.basemap_tiles trips/<旅程> <工作資料夾> [--rail <N02-24_RailroadSection.geojson>] [--date <Protomaps 建置日期 YYYYMMDD>] [--detail] [--minutes <分鐘>]
輸出 cache/base/tiles/light/{z}/{ax}-{ay}.webp（每張是 4×4 個圖磚拼成的大圖）、cache/base/tiles.json（範圍、有哪些大圖、資料日期）
和 cache/base/places.json（地名：圖磚裡不畫字，地圖頁照分級另外畫），render.py 會讀這兩個 json。

分兩階段，使用者幾分鐘內就看得到底圖：
  初版（不加 --detail）：外圍和細緻兩層，細緻的最大縮放由引擎從高往低選，塊數不超過 QUICK_CHUNKS（一兩分鐘畫完）。
  補細節（--detail）：再往上加縮放（多畫小路、線加粗），只畫景點周圍 DETAIL_KM 公里，加到 DETAIL_MAX 或大圖檔數到 FILE_BUDGET 為止；
  超過 --minutes 就先停，把畫好的部分切成大圖輸出，再執行一次接著畫（畫過的塊圖不重畫）。
大圖檔數不管縮放是不是手寫的，開畫前一律檢查：手寫的超過上限就擋下，引擎自己選的降到最低仍超過時只提醒。
只畫淺色：深色由地圖頁逐點換色。

做法：本機開一個伺服器，把遠端 PMTiles（range 讀取）、地形圖磚、字型快取到工作資料夾；
basemap_tiles_render.mjs 用無頭 Chromium 打開 basemap_tiles.html（配色、圖層在那裡改），一次畫一大塊（6×6 張加四周 256px），
依 CPU 核心數開幾個程序一起畫，再切成 512px 的圖磚（螢幕上顯示成 256px，iPad、手機上字才清楚），每 4×4 張拼成一張大圖：
artifact 一個版本最多 512 個檔，一張一檔放不下。
大圖右邊、下面多留 4px 鄰居的內容，地圖頁每張圖磚多蓋 0.6px 時才有東西可蓋（分數縮放時圖磚之間不露縫）。全是海的大圖不存，地圖頁直接露出背景色。"""
import argparse, datetime, hashlib, ssl, time
import functools, gzip, json, math, os, shutil, subprocess, sys, threading, urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from importlib.resources import as_file, files
from pathlib import Path

# numpy、requests、Pillow、pmtiles 只有畫底圖時才裝，在用到的函式裡才 import（算範圍的函式和測試不需要）

from ..common import Problem
from .data import MapTrip
from .render import blank_bounds

ASSETS = files(__package__)    # basemap_tiles.html、basemap_tiles_render.mjs
MAP = BASE_DIR = WIDE = FINE = None  # main() 依地圖設定填：旅程的 map/、外圍和細緻的範圍 [基準縮放, x 起, x 迄, y 起, y 迄]
N, MG = 6, 256                  # 一塊 6×6 張，四周多畫 256px（邊上的字和線才不會被切掉）
THEMES = ("light",)             # 只畫淺色；深色由地圖頁逐點換色（時間和檔數都少一半）
A, APRON = 4, 4                 # 大圖：4×4 張圖磚，右邊、下面多 4px
RAIL_Z, RAIL_MAX = 11, 4000     # 鐵路取自 z11 的圖磚（更小的縮放沒有鐵路）；細緻範圍超過這麼多張就不抓
FILE_BUDGET = 300               # 大圖檔數的上限：artifact 一版 512 個檔，留給照片和頁面
QUICK_CHUNKS = 30               # 初版最多畫幾塊：一塊約 3–7 秒，幾個程序一起畫，一兩分鐘內畫完
FINE_MAX = 12                   # 初版細緻範圍（整個矩形都畫）最大到這個縮放，再上去只畫景點附近（--detail）
DETAIL_MAX, DETAIL_KM = 15, 1.5  # 補細節：最大縮放（Protomaps 向量圖磚到 z15）、景點周圍幾公里
SECONDS = 10                    # 估時間用：一個程序畫一塊約幾秒（低縮放的塊較慢，街道層級約 5 秒）
QUALITY = 65                    # WebP 品質：比 78 小約兩成，看不出差別
# 自動算的細緻範圍從地點往外留幾度：以景點為中心放大到 iPad 橫放約 z11、手機約 z10 以上時，整個畫面都在細緻範圍裡，
# 不會一邊清楚、一邊是外圍層放大的模糊圖。z8 的圖磚約 1.4 度寬，多數旅程不會因此多涵蓋圖磚
FINE_PAD = 0.4
SEA = {"light": (211, 225, 235)}  # 和 basemap_tiles.html、template.html 的海色一樣
# 畫底圖要連的網域和用來檢查的網址：開畫前一次檢查，被擋的一次列出來
HOSTS = {"build.protomaps.com": "https://build.protomaps.com/",
         "protomaps.github.io": "https://protomaps.github.io/basemaps-assets/sprites/v4/light.json",
         "s3.amazonaws.com": "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/0/0/0.png"}


def tile_range(base, z):
    bz, x0, x1, y0, y1 = base
    if z <= bz:
        k = 2 ** (bz - z); return x0 // k, x1 // k, y0 // k, y1 // k
    k = 2 ** (z - bz); return x0 * k, (x1 + 1) * k - 1, y0 * k, (y1 + 1) * k - 1


def lonlat_tile(lon, lat, z):
    n = 2 ** z
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return min(max(int((lon + 180) / 360 * n), 0), n - 1), min(max(int(y), 0), n - 1)


def tile_lonlat(x, y, z):
    return x / 2 ** z * 360 - 180, math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / 2 ** z))))


def auto_ranges(spots, wide_z=6, fine_z=8):
    """地圖設定沒寫範圍時照地點算：外圍和沒有底圖時的範圍（render.blank_bounds）一樣，細緻範圍是地點外擴 FINE_PAD 度；
    各取涵蓋它的整張圖磚。回傳 (外圍, 細緻)，各是 [基準縮放, x 起, x 迄, y 起, y 迄]。

    >>> auto_ranges([{"lat": 48.85, "lon": 2.35}, {"lat": 45.76, "lon": 4.84}])
    ((6, 31, 33, 21, 23), (8, 129, 131, 87, 91))
    >>> auto_ranges([{"lat": 35.0, "lon": 135.77}])[1]
    (8, 224, 224, 101, 101)
    """
    b = blank_bounds(spots)
    lat = [s["lat"] for s in spots]; lon = [s["lon"] for s in spots]
    fine = {"north": min(max(lat) + FINE_PAD, 85), "south": max(min(lat) - FINE_PAD, -85),
            "west": max(min(lon) - FINE_PAD, -180), "east": min(max(lon) + FINE_PAD, 180)}

    def cover(box, z):
        x0, y0 = lonlat_tile(box["west"], box["north"], z); x1, y1 = lonlat_tile(box["east"], box["south"], z)
        return (z, x0, x1, y0, y1)
    return cover(b["wide"], wide_z), cover(fine, fine_z)


def chunk_of(rng, x, y):
    """圖磚 (x, y) 畫在哪一塊（回傳塊左上角的圖磚）：塊從範圍左上角每 N 張一格；
    範圍外多一張（大圖右、下的鄰邊）算進最後一塊，塊四周多畫的 256px 涵蓋得到。

    >>> chunk_of((10, 21, 0, 5), 10, 0), chunk_of((10, 21, 0, 5), 16, 5), chunk_of((10, 21, 0, 5), 22, 6)
    ((10, 0), (16, 0), (16, 0))
    """
    x0, x1, y0, y1 = rng
    return x0 + min((x - x0) // N, (x1 - x0) // N) * N, y0 + min((y - y0) // N, (y1 - y0) // N) * N


def all_atlases(rng):
    """範圍裡全部的大圖 (ax, ay)。"""
    x0, x1, y0, y1 = rng
    return [(ax, ay) for ax in range((x1 - x0) // A + 1) for ay in range((y1 - y0) // A + 1)]


def atlas_chunks(rng, ax, ay):
    """切出這張大圖要用到的塊（含右、下鄰邊那一張圖磚）。

    >>> sorted(atlas_chunks((0, 11, 0, 3), 0, 0)), sorted(atlas_chunks((0, 11, 0, 3), 1, 0))
    ([(0, 0)], [(0, 0), (6, 0)])
    """
    x0, x1, y0, y1 = rng
    xs = range(x0 + ax * A, min(x0 + ax * A + A, x1 + 1) + 1)
    ys = range(y0 + ay * A, min(y0 + ay * A + A, y1 + 1) + 1)
    return {chunk_of(rng, x, y) for x in xs for y in ys}


def near_atlases(rng, z, spots, km=DETAIL_KM):
    """景點周圍 km 公里內的大圖：補細節只畫這些。spots 是 (經度, 緯度)。

    >>> near_atlases((0, 2 ** 15 - 1, 0, 2 ** 15 - 1), 15, [(0.0, 0.0)], km=0.1)
    [(4095, 4095), (4095, 4096), (4096, 4095), (4096, 4096)]
    """
    x0, x1, y0, y1 = rng
    out = set()
    for lon, lat in spots:
        dlat = km / 111.32; dlon = dlat / max(math.cos(math.radians(lat)), 0.01)
        tx0, ty0 = lonlat_tile(lon - dlon, lat + dlat, z); tx1, ty1 = lonlat_tile(lon + dlon, lat - dlat, z)
        for x in range(max(tx0, x0), min(tx1, x1) + 1):
            for y in range(max(ty0, y0), min(ty1, y1) + 1):
                out.add(((x - x0) // A, (y - y0) // A))
    return sorted(out)


def zoom_chunks(rng, atlases):
    return set().union(*(atlas_chunks(rng, ax, ay) for ax, ay in atlases)) if atlases else set()


def plan_zooms(basemap, wide, fine, spots, detail=False):
    """每個縮放要畫哪些大圖：回傳 ({縮放: (範圍, [(ax, ay), …])}, 細緻的最小縮放, 補細節的最小縮放或 None)。
    縮放不寫死：初版細緻的最大縮放從 FINE_MAX 往下試，取塊數不超過 QUICK_CHUNKS、大圖不超過 FILE_BUDGET 的最高那層；
    --detail 時再往上加，只畫景點附近，加到 DETAIL_MAX 或大圖到 FILE_BUDGET 為止。
    手寫的縮放照用，但大圖超過 FILE_BUDGET 就擋下（發布時放不下）。

    >>> tohoku = ((7, 109, 117, 45, 52), (9, 451, 458, 190, 203))
    >>> plan, fz, dz = plan_zooms({}, *tohoku, [(140.9, 38.3)]); sorted(plan), fz, dz
    ([4, 5, 6, 7, 8, 9, 10], 8, None)
    >>> city = ((6, 49, 51, 31, 32), (8, 201, 202, 126, 127))
    >>> plan, fz, dz = plan_zooms({}, *city, [(103.85, 1.29)]); max(plan), fz, dz
    (11, 8, None)
    >>> plan, fz, dz = plan_zooms({}, *city, [(103.85, 1.29)], detail=True); max(plan), dz, len(plan[15][1])
    (15, 12, 2)
    >>> plan_zooms({"fine_zooms": [8, 14]}, *city, [(103.85, 1.29)])
    Traceback (most recent call last):
    ...
    seasoningway.common.Problem: 地圖設定的 basemap 指定的縮放要 1371 張大圖，超過 300 張的上限（發布時放不下）：拿掉 fine_zooms 讓引擎自己選，要街道層級的細節改用 --detail
    """
    wz = basemap.get("wide_zooms", [4, 7])
    plan = {z: (tile_range(wide, z), all_atlases(tile_range(wide, z))) for z in range(wz[0], wz[1] + 1)}
    files = lambda p: sum(len(a) for _, a in p.values())
    chunks = lambda p: sum(len(zoom_chunks(r, a)) for r, a in p.values())
    fine_plan = lambda lo, hi: {z: (tile_range(fine, z), all_atlases(tile_range(fine, z))) for z in range(lo, hi + 1)}
    lo = wz[1] + 1
    if "fine_zooms" in basemap:
        lo, hi = basemap["fine_zooms"]
        plan |= fine_plan(lo, hi)
        if files(plan) > FILE_BUDGET:
            raise Problem(f"地圖設定的 basemap 指定的縮放要 {files(plan)} 張大圖，超過 {FILE_BUDGET} 張的上限（發布時放不下）："
                          "拿掉 fine_zooms 讓引擎自己選，要街道層級的細節改用 --detail")
    else:
        hi = max(lo, FINE_MAX)
        while hi > lo and (chunks(plan | fine_plan(lo, hi)) > QUICK_CHUNKS or files(plan | fine_plan(lo, hi)) > FILE_BUDGET):
            hi -= 1
        plan |= fine_plan(lo, hi)
        if files(plan) > FILE_BUDGET:
            print(f"提醒：細緻縮放降到 z{lo}–z{hi} 仍有 {files(plan)} 張大圖，超過 {FILE_BUDGET} 張的上限；"
                  "發布時檔案可能太多，可以在地圖設定的 basemap 寫小一點的 wide、fine 範圍", file=sys.stderr)
    detail_min = None
    if detail:
        for z in range(hi + 1, DETAIL_MAX + 1):
            rng = tile_range(fine, z); near = near_atlases(rng, z, spots)
            if files(plan) + len(near) > FILE_BUDGET: break
            plan[z] = (rng, near); detail_min = detail_min or z
        if not detail_min:
            print(f"提醒：初版已有 {files(plan)} 張大圖，再加景點附近的細節就超過 {FILE_BUDGET} 張的上限，這次沒有補細節；"
                  "可以在地圖設定的 basemap 寫小一點的 wide、fine 範圍", file=sys.stderr)
    return plan, lo, detail_min


def cert_error(error) -> bool:
    """憑證驗證失敗：urllib 有時包在 URLError 裡、有時只給字串的 reason。"""
    reason = getattr(error, "reason", error)
    return isinstance(reason, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(reason)


def check_hosts(hosts=HOSTS):
    """開畫前一次檢查要連的網域：連得到伺服器（不管回什麼狀態碼）就算通；被網路設定擋下、連不上的一次列出來。
    分不出代理回的封鎖頁和伺服器自己回的錯誤狀態碼（build.protomaps.com 的根目錄本來就回 404），這種的在下載時才報錯。"""
    blocked = []
    for host, url in hosts.items():
        try:
            urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "seasoningway", "Range": "bytes=0-0"}), timeout=20).close()
        except urllib.error.HTTPError:
            pass
        except (urllib.error.URLError, OSError) as error:
            # urllib 只認系統的 CA，真正下載用的 requests 用 certifi 或 REQUESTS_CA_BUNDLE：系統 CA 不認得時用 requests 再試一次。
            # 會攔截 TLS 的代理用自己的憑證回封鎖頁時，requests 也不認得，算被擋。還沒裝 requests 時當成連得到，下載時才報錯
            if not cert_error(error) or not requests_reach(url): blocked.append(host)
    if blocked:
        raise Problem(f"連不上 {'、'.join(blocked)}：畫底圖要連這些網域。雲端環境請使用者把它們一次加進網路的允許清單，"
                      "其他環境確認網路後再執行一次")


def requests_reach(url) -> bool:
    try:
        import requests
    except ImportError:
        return True
    try:
        requests.get(url, headers={"User-Agent": "seasoningway", "Range": "bytes=0-0"}, timeout=20).close()
        return True
    except requests.RequestException:
        return False


def latest_build(today=None):
    """Protomaps 每日建置只留最近幾天：從今天往回找第一個還在的日期。連續兩次連不上就當成沒有網路，不再往回找。"""
    import requests
    day = today or datetime.datetime.now(datetime.timezone.utc).date()
    failed = 0
    for back in range(15):
        build = (day - datetime.timedelta(days=back)).strftime("%Y%m%d")
        try:
            r = requests.get(f"https://build.protomaps.com/{build}.pmtiles", headers={"Range": "bytes=0-15"}, timeout=20)
        except requests.RequestException as error:
            failed += 1
            if failed >= 2:
                raise Problem(f"連不上 build.protomaps.com（{error}）：確認網路後再執行一次，或用 --date 指定建置日期") from None
            continue
        failed = 0
        if r.status_code == 206: return build
    raise Problem("找不到最近 15 天的 Protomaps 建置，請用 --date 指定日期（https://maps.protomaps.com/builds/）")


def rail_lines(layer, x, y, z):
    """一張向量圖磚的 roads 圖層裡的一般鐵路（不含地鐵、路面電車、站內和機廠的側線），轉成經緯度的線段。

    >>> rail_lines({"extent": 4096, "features": [
    ...     {"properties": {"kind": "rail", "kind_detail": "rail"}, "geometry": {"type": "LineString", "coordinates": [[0, 0], [4096, 4096]]}},
    ...     {"properties": {"kind": "rail", "kind_detail": "rail", "service": "spur"}, "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}},
    ...     {"properties": {"kind": "rail", "kind_detail": "subway"}, "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}},
    ...     {"properties": {"kind": "highway"}, "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}}]}, 0, 0, 1)
    [[(-180.0, 85.05113), (0.0, 0.0)]]
    """
    ext, out = layer.get("extent", 4096), []
    for ft in layer.get("features", []):
        p, g = ft["properties"], ft["geometry"]
        if p.get("kind") != "rail" or p.get("kind_detail") != "rail" or p.get("service"): continue
        parts = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"] if g["type"] == "MultiLineString" else []
        for part in parts:
            pts = [tile_lonlat(x + gx / ext, y + gy / ext, z) for gx, gy in part]
            out.append([(round(lon, 5), round(lat, 5)) for lon, lat in pts])
    return out


def rail_from_tiles(url, out):
    """沒給鐵路檔：取細緻範圍內 OSM 的一般鐵路，全部畫成同一種線。外圍沒有（拉遠時只看得到細緻範圍內的）。"""
    import mapbox_vector_tile, requests
    from concurrent.futures import ThreadPoolExecutor
    from shapely.geometry import LineString, mapping
    x0, x1, y0, y1 = tile_range(FINE, RAIL_Z)
    todo = [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    lines = []
    if len(todo) > RAIL_MAX:
        print(f"細緻範圍太大（z{RAIL_Z} 有 {len(todo)} 張圖磚），不畫鐵路；要畫請用 --rail 給鐵路的 GeoJSON")
        todo = []

    def get(xy):
        r = requests.get(f"{url}/vt/{RAIL_Z}/{xy[0]}/{xy[1]}.mvt", timeout=300)
        if r.status_code == 204 or (r.status_code == 200 and not r.content): return []  # 這張圖磚沒有資料
        if r.status_code != 200: return None
        layer = mapbox_vector_tile.decode(r.content, default_options={"y_coord_down": True}).get("roads", {})
        return rail_lines(layer, xy[0], xy[1], RAIL_Z)
    failed = 0
    with ThreadPoolExecutor(8) as pool:
        for found in pool.map(get, todo):
            if found is None: failed += 1
            else: lines += found
    if failed:  # 不畫缺段的鐵路：塊圖資料夾依鐵路命名（chunk_dir），缺的段不同也會換資料夾整個重畫
        raise Problem(f"鐵路的圖磚有 {failed} 張讀不到：確認網路後再執行一次（畫好的部分會沿用）")
    feats = []
    if lines:
        feats.append({"type": "Feature", "properties": {"kind": "jr"}, "geometry": mapping(merge_lines([LineString(l) for l in lines if len(l) > 1]))})
    Path(out).write_text(json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")), encoding="utf-8", newline="\n")
    print(f"鐵路：{len(lines)} 段（OpenStreetMap，z{RAIL_Z} 圖磚 {len(todo)} 張）")


def merge_lines(geoms):
    """多段線合併後簡化。只有一段時 unary_union 回傳 LineString，linemerge 不收，直接用。"""
    from shapely.ops import linemerge, unary_union
    joined = unary_union(geoms)
    return (linemerge(joined) if joined.geom_type == "MultiLineString" else joined).simplify(0.0003)


def rail(src, out):
    """國土數值情報 N02：新幹線、JR 在來線、其他普通鐵道，合併簡化成三條多段線。"""
    from shapely.geometry import shape, mapping, box
    bz, x0, x1, y0, y1 = WIDE
    lat = lambda y: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / 2 ** bz))))
    area = box(x0 / 2 ** bz * 360 - 180, lat(y1 + 1), (x1 + 1) / 2 ** bz * 360 - 180, lat(y0))
    groups = {"shinkansen": [], "jr": [], "other": []}
    for f in json.load(open(src, encoding="utf-8"))["features"]:
        p = f["properties"]
        if p["N02_002"] == "1": k = "shinkansen"
        elif p["N02_001"] not in ("11", "12"): continue  # 只留普通鐵道（不含纜車、路面電車、單軌）
        else: k = "jr" if p["N02_002"] == "2" else "other"
        g = shape(f["geometry"])
        if g.intersects(area): groups[k].append(g)
    feats = [{"type": "Feature", "properties": {"kind": k}, "geometry": mapping(merge_lines(gs))} for k, gs in groups.items() if gs]
    json.dump({"type": "FeatureCollection", "features": feats}, open(out, "w", newline="\n"), separators=(",", ":"))


TOKYO_WARDS = (139.56, 35.52, 139.92, 35.82)  # 東京 23 區的範圍（西、南、東、北）：這裡以「区」結尾的地名太擠，不畫


def place_name(p, langs=(), at=None):
    """地名要顯示的文字；不畫的（沒有名稱、東京 23 區）回傳 None。
    名稱照 langs 的順序取 name:<語言>，都沒有就用當地寫法（name）；沒有 name 的地點只在 langs 有對應語言時畫。
    東京 23 區：當地寫法或日文名稱以「区」結尾、位置（at＝(經度, 緯度)）在 TOKYO_WARDS 裡；沒給位置時只看名稱。
    東京都顯示成東京：看當地寫法，各語言結尾的「都」都去掉。

    >>> place_name({"name": "Lyon", "name:zh-Hant": "里昂"}), place_name({"name": "Lyon", "name:zh-Hant": "里昂"}, ["ja", "zh-Hant"])
    ('Lyon', '里昂')
    >>> place_name({"name": "新宿区", "name:en": "Shinjuku"}, ["en"]), place_name({}), place_name({"name": "Annecy"}, ["zh-Hant"])
    (None, None, 'Annecy')
    >>> place_name({"name:ja": "新宿区", "name:en": "Shinjuku"}, ["en"]), place_name({"name": "浦东新区"}, at=(121.5, 31.2))
    (None, '浦东新区')
    >>> place_name({"name": "東京都"}), place_name({"name": "東京都", "name:ja": "東京都", "name:en": "Tokyo"}, ["ja"])
    ('東京', '東京')
    >>> place_name({"name": "東京都", "name:zh-Hans": "东京都", "name:en": "Tokyo"}, ["zh-Hans"]), place_name({"name": "東京都", "name:en": "Tokyo"}, ["en"])
    ('东京', 'Tokyo')
    >>> place_name({"name:en": "Foo"}, ["en"]), place_name({"name:en": "Foo"})
    ('Foo', None)
    """
    local = p.get("name") or ""
    in_wards = at is None or (TOKYO_WARDS[0] <= at[0] <= TOKYO_WARDS[2] and TOKYO_WARDS[1] <= at[1] <= TOKYO_WARDS[3])
    if in_wards and any((p.get(k) or "").endswith("区") for k in ("name", "name:ja")): return None
    name = next((p[k] for k in (f"name:{l}" for l in langs) if p.get(k)), local)
    if local == "東京都" and name.endswith("都"): name = name[:-1]
    return name or None


def chunk_dir(work, rail_data: bytes):
    """塊圖的資料夾。畫過的塊圖不重畫（中斷後接著跑）；鐵路和配色、圖層畫在塊圖裡，
    鐵路變了（範圍變大、改給 --rail）或 basemap_tiles.html 改了，就換一個資料夾重畫。

    >>> a, b = chunk_dir(Path("w"), b"rail 1"), chunk_dir(Path("w"), b"rail 2")
    >>> a == chunk_dir(Path("w"), b"rail 1"), a != b, a.parent == Path("w"), a.name.startswith("chunks-")
    (True, True, True, True)
    """
    return work / ("chunks-" + hashlib.sha1(rail_data + (ASSETS / "basemap_tiles.html").read_bytes()).hexdigest()[:12])


def same_place(out, name, lon, lat):
    """沒有 wikidata 的地點用名稱與位置當鍵：同名、相距 0.2 度內的是同一個（不同縮放的圖磚裡位置略有差異），
    再遠的是同名的另一個地方。只比對同樣沒有 wikidata 的項目（tuple 鍵），不併進有 wikidata 的。

    >>> out = {("府中", 139.48, 35.67): {"n": "府中", "lon": 139.48, "lat": 35.67},
    ...        "Q1": {"n": "本町", "lon": 135.5, "lat": 34.68}}
    >>> same_place(out, "府中", 139.5, 35.68), same_place(out, "府中", 133.24, 34.57)
    (('府中', 139.48, 35.67), ('府中', 133.24, 34.57))
    >>> same_place(out, "本町", 135.51, 34.69)
    ('本町', 135.51, 34.69)
    """
    return next((k for k, r in out.items() if isinstance(k, tuple) and r["n"] == name and abs(r["lon"] - lon) <= 0.2 and abs(r["lat"] - lat) <= 0.2),
                (name, round(lon, 2), round(lat, 2)))


def places(url, langs=()):
    """從 OSM 資料取地名（市、町），給地圖頁畫：細緻範圍用 z9 圖磚裡的全部市町，外圍用 z6 的首府和大城市。
    分級 t：1＝首都和一級行政區首府（日本是縣廳所在地和東京）、2＝人口 10 萬以上的市、3＝其他的市、4＝町；不要村和東京 23 區（太擠）。
    名稱照 place_name。有 map/regions.json 時只要界線範圍內的。"""
    import mapbox_vector_tile, requests
    from shapely.geometry import shape, Point
    from shapely.ops import unary_union
    regions = MAP / "regions.json"
    inside = unary_union([shape(f["geometry"]).buffer(0.08) for f in json.loads(regions.read_text(encoding="utf-8"))["features"]]) if regions.is_file() else None
    out = {}
    for base, z in ((WIDE, 6), (FINE, 9)):
        x0, x1, y0, y1 = tile_range(base, z)
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                r = requests.get(f"{url}/vt/{z}/{x}/{y}.mvt", timeout=120)
                if r.status_code != 200 or not r.content: continue
                L = mapbox_vector_tile.decode(r.content, default_options={"y_coord_down": True}).get("places", {})
                ext = L.get("extent", 4096)
                for ft in L.get("features", []):
                    p = ft["properties"]
                    if p.get("kind") != "locality" or p.get("kind_detail") not in ("city", "town"): continue
                    gx, gy = ft["geometry"]["coordinates"]
                    lon = (x + gx / ext) / 2 ** z * 360 - 180
                    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + gy / ext) / 2 ** z))))
                    name = place_name(p, langs, (lon, lat))
                    if not name: continue
                    cap, pop = p.get("capital") in ("yes", "4"), p.get("population") or 0
                    t = 1 if cap else 4 if p["kind_detail"] == "town" else 2 if pop >= 100000 else 3
                    if z == 6 and t > 2: continue
                    if inside is not None and not inside.contains(Point(lon, lat)): continue  # 只要 regions.json 範圍內的
                    key = p.get("wikidata") or same_place(out, name, lon, lat)
                    if key in out and out[key]["z"] >= z: continue
                    out[key] = {"n": name, "lat": round(lat, 4), "lon": round(lon, 4), "t": t, "p": pop, "z": z}
    rows = sorted(out.values(), key=lambda r: (r["t"], -r["p"]))
    for r in rows: del r["z"]
    (BASE_DIR / "places.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")
    print(len(rows), "個地名", {t: sum(r["t"] == t for r in rows) for t in (1, 2, 3, 4)})


def render_script():
    """basemap_tiles_render.mjs 的路徑（context manager）：畫圖和 fetch 的檢查都用它，找 playwright 的起點才相同。"""
    return as_file(ASSETS / "basemap_tiles_render.mjs")


def node_env(work_root):
    """執行 basemap_tiles_render.mjs 的環境：先找工作資料夾的 node_modules，再找原本的 NODE_PATH。"""
    paths = [str(Path(work_root) / "node_modules"), *filter(None, [os.environ.get("NODE_PATH")])]
    return {**os.environ, "NODE_PATH": os.pathsep.join(paths)}


def serve(work, node_modules, pmtiles_url):
    import requests
    from pmtiles.reader import Reader
    cache = work / "cache"; sess = requests.Session()
    # 下載中斷留下的暫存檔（見 cached）：放了一小時以上的才清，免得刪到另一個同時在跑的抓取正在寫的
    stale = datetime.datetime.now().timestamp() - 3600
    for tmp in cache.rglob("*.tmp") if cache.is_dir() else ():
        try:
            if tmp.stat().st_mtime < stale: tmp.unlink()
        except OSError:
            pass

    @functools.lru_cache(maxsize=8192)
    def rng(off, ln):
        for _ in range(5):
            try:
                r = sess.get(pmtiles_url, headers={"Range": f"bytes={off}-{off + ln - 1}"}, timeout=60)
                if r.status_code == 206 and len(r.content) == ln: return r.content
            except requests.RequestException as e:
                print("重試", e, file=sys.stderr)
        raise IOError("PMTiles 讀取失敗")
    reader = Reader(rng)

    def cached(path, fetch):
        if path.exists(): return path.read_bytes()
        data = fetch()
        if data is None: return None
        # 同一個檔可能有兩個請求同時抓（例如兩種配色都要的圖示）：暫存檔各用各的名字，不然一個改完名，另一個就找不到
        path.parent.mkdir(parents=True, exist_ok=True); tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
        tmp.write_bytes(data); tmp.replace(path)
        return data

    def remote(url):
        def f():
            for _ in range(4):
                try:
                    r = sess.get(url, timeout=60)
                    if r.status_code == 200: return r.content
                    if r.status_code == 404: return None
                except requests.RequestException as e:
                    print("重試", e, file=sys.stderr)
            return None
        return f

    def vt(z, x, y):
        def f():
            t = reader.get(z, x, y)
            return b"" if t is None else gzip.decompress(t) if t[:2] == b"\x1f\x8b" else t
        return f

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def send(self, data, ctype):
            if data is None: self.send_response(404); self.end_headers(); return
            if not data: self.send_response(204); self.end_headers(); return
            self.send_response(200); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data)

        def do_GET(self):
            p = requests.utils.unquote(self.path.split("?")[0]).strip("/"); parts = p.split("/")
            try:
                if p == "basemap_tiles.html": return self.send((ASSETS / p).read_bytes(), "text/html; charset=utf-8")
                if p == "rail.geojson": return self.send((work / p).read_bytes(), "application/json")
                if parts[0] == "node_modules" and ".." not in parts:
                    f = node_modules.joinpath(*parts[1:]); return self.send(f.read_bytes() if f.is_file() else None, "text/css" if p.endswith(".css") else "text/javascript")
                if parts[0] == "vt":
                    z, x, y = int(parts[1]), int(parts[2]), int(parts[3].split(".")[0])
                    return self.send(cached(cache / f"vt/{z}/{x}/{y}.mvt", vt(z, x, y)), "application/x-protobuf")
                if parts[0] == "dem":
                    z, x, y = (int(v.split(".")[0]) for v in parts[1:4])
                    return self.send(cached(cache / f"dem/{z}/{x}/{y}.png", remote(f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png")), "image/png")
                if parts[0] in ("fonts", "sprites") and ".." not in parts:
                    rest = "/".join(parts[1:])
                    ctype = "application/json" if rest.endswith(".json") else "image/png" if rest.endswith(".png") else "application/x-protobuf"
                    return self.send(cached(cache / parts[0] / rest, remote(f"https://protomaps.github.io/basemaps-assets/{parts[0]}/{requests.utils.quote(rest)}")), ctype)
            except Exception as e:
                print("錯誤", p, e, file=sys.stderr); self.send_response(500); self.end_headers(); return
            self.send(None, "")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}"


def fill_detail(ranges, plan, detail_min):
    """有畫好任何補細節的縮放時，補上 detail_min 到最大縮放之間每一層的範圍，回傳要不要在 tiles.json 標 detail_min。
    時間到停下時，最低的補細節縮放可能一張都沒畫好：中間沒畫好的縮放也要有範圍，地圖頁才知道往下層找。

    >>> plan = {z: ((0, 0, 0, 0), []) for z in range(10, 16)}
    >>> ranges = {"10": (0, 0, 0, 0), "11": (0, 0, 0, 0), "13": (0, 0, 0, 0)}
    >>> fill_detail(ranges, plan, 12), sorted(ranges, key=int)
    (True, ['10', '11', '12', '13'])
    >>> fill_detail({"10": (0, 0, 0, 0), "11": (0, 0, 0, 0)}, plan, 12), fill_detail({"10": (0, 0, 0, 0)}, plan, None)
    (False, False)
    """
    if not detail_min or not any(int(z) >= detail_min for z in ranges): return False
    ranges.update({str(z): plan[z][0] for z in range(detail_min, max(map(int, ranges)) + 1)})
    return True


def pick_build(work_root, trip_name, today=None, base_dir=None):
    """沒指定建置日期時：這趟旅程畫到一半的建置（有 jobs.json，畫完會刪掉），或補細節時初版用的建置（base_dir 的 tiles.json）
    還在就接著用（塊圖不用重畫，初版和細節的資料一致），否則用最近的。"""
    import requests
    started = []
    if work_root.is_dir():
        started = sorted((d.name for d in work_root.iterdir() if len(d.name) == 8 and d.name.isdigit() and (d / trip_name / "jobs.json").is_file()), reverse=True)[:1]
    if base_dir is not None and (base_dir / "tiles.json").is_file():
        try:
            started.insert(0, json.loads((base_dir / "tiles.json").read_text(encoding="utf-8"))["date"].replace("-", ""))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
    for build in dict.fromkeys(started):
        try:
            if requests.get(f"https://build.protomaps.com/{build}.pmtiles", headers={"Range": "bytes=0-15"}, timeout=20).status_code == 206:
                return build
        except requests.RequestException:
            pass
    return latest_build(today)


def workers(n_jobs, cpus=None):
    """同時開幾個畫圖程序：留一個核心給本機伺服器和切圖，最多 4 個（每個無頭 Chromium 約佔幾百 MB 記憶體）。

    >>> workers(100, 4), workers(100, 1), workers(2, 8), workers(0, 8)
    (3, 1, 2, 1)
    """
    return max(1, min((cpus or os.cpu_count() or 1) - 1, 4, n_jobs))


def run_jobs(jobs, url, work, work_root, deadline):
    """把還沒畫的塊分給幾個程序一起畫；過了 deadline（time.monotonic）就停下，畫好的塊圖留著，下次接著畫。
    回傳是不是因為時間到才停。"""
    todo = [j for j in jobs if not Path(j["out"]).exists()]
    if not todo: return False
    n = workers(len(todo))
    lists = [todo[i::n] for i in range(n)]  # 交錯分配：每個程序都先畫前面（初版、低縮放）的塊
    procs = []
    with render_script() as script:
        for i, part in enumerate(lists):
            f = work / f"jobs-{i}.json"; f.write_text(json.dumps(part), newline="\n")
            procs.append(subprocess.Popen(["node", str(script), url, str(f)], env=node_env(work_root)))
        stopped = False
        while any(p.poll() is None for p in procs):
            if time.monotonic() > deadline:
                stopped = True
                for p in procs: p.terminate()
                for p in procs: p.wait()
                break
            time.sleep(1)
    if not stopped and any(p.returncode for p in procs):
        raise subprocess.CalledProcessError(next(p.returncode for p in procs if p.returncode), "basemap_tiles_render.mjs")
    return stopped


def main(argv, *, output: Path | None = None):
    global MAP, BASE_DIR, WIDE, FINE
    import numpy as np
    from PIL import Image
    parser = argparse.ArgumentParser(prog="basemap_tiles", description="畫地圖頁的底圖圖磚")
    parser.add_argument("trip", type=Path, help="trips/<旅程>")
    parser.add_argument("work", type=Path, help="已安裝 Node 底圖套件的工作資料夾")
    parser.add_argument("--rail", help="國土數值情報 N02 鐵路 GeoJSON（日本）；沒給就取 OpenStreetMap 的鐵路")
    parser.add_argument("--date", help="Protomaps 建置日期 YYYYMMDD；沒給就用最近的")
    parser.add_argument("--detail", action="store_true", help="在景點附近補到街道層級")
    parser.add_argument("--minutes", type=float, default=30, help="最多畫幾分鐘，時間到先輸出畫好的部分")
    args = parser.parse_args(argv)
    start = time.monotonic()
    t = MapTrip(args.trip)
    b = t.config.get("basemap", {})
    if ("wide" in b) != ("fine" in b):
        raise Problem("地圖設定的 basemap：wide、fine 要一起寫，或都不寫（照地點自動算）")
    spots = [(p["location"]["lon"], p["location"]["lat"]) for p in t.places]
    if "wide" in b:
        WIDE, FINE = tuple(b["wide"]), tuple(b["fine"])
    else:
        if not t.places:
            raise Problem("畫底圖需要至少一個地點，或在地圖設定的 basemap 寫 wide、fine")
        WIDE, FINE = auto_ranges([p["location"] for p in t.places])
    plan, fine_min, detail_min = plan_zooms(b, WIDE, FINE, spots, args.detail)
    MAP = t.map
    BASE_DIR = output if output is not None else t.cache / "base"
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    work_root = args.work.resolve()
    # 補細節時沿用初版的建置：fetch 給的 output 是暫存的資料夾，初版的 tiles.json 在旅程的 cache/base/
    build = args.date or pick_build(work_root, t.dir.name, base_dir=t.cache / "base" if args.detail else None)
    work = work_root / build / t.dir.name
    work.mkdir(parents=True, exist_ok=True)
    zs = sorted(plan)
    print(f"外圍 {WIDE} z{zs[0]}–{fine_min - 1}，細緻 {FINE} z{fine_min}–{(detail_min or zs[-1] + 1) - 1}"
          + (f"，景點附近 z{detail_min}–{zs[-1]}" if detail_min else "") + f"，Protomaps {build}")
    url = serve(work, work_root / "node_modules", f"https://build.protomaps.com/{build}.pmtiles")
    if args.rail: rail(args.rail, work / "rail.geojson")
    else: rail_from_tiles(url, work / "rail.geojson")
    chunks = chunk_dir(work, (work / "rail.geojson").read_bytes())
    chunks.mkdir(exist_ok=True)
    jobs = []
    for z in zs:  # 由低到高：時間到停下時，先畫好的是初版和低縮放
        rng, atlases = plan[z]
        for cx, cy in sorted(zoom_chunks(rng, atlases)):
            ws = 256 * 2 ** z; px, py = (cx + N / 2) * 256, (cy + N / 2) * 256
            lon, lat = px / ws * 360 - 180, math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * py / ws))))
            for th in THEMES:
                jobs.append({"theme": th, "z": z, "lon": lon, "lat": lat, "size": N * 256 + 2 * MG, "out": str(chunks / f"{th}-{z}-{cx}-{cy}.png")})
    (work / "jobs.json").write_text(json.dumps(jobs), newline="\n")  # pick_build 靠它認出畫到一半的建置；畫完時刪掉
    todo = sum(not Path(j["out"]).exists() for j in jobs)
    n = workers(todo)
    files = sum(len(a) for _, a in plan.values())
    print(f"要畫 {len(jobs)} 塊（還沒畫 {todo} 塊），{n} 個程序約 {math.ceil(todo * SECONDS / n / 60)} 分鐘"
          f"（第一次畫這個地區要先下載地圖資料，多約 2 分鐘）；大圖最多 {files} 張", flush=True)
    stopped = run_jobs(jobs, url, work, work_root, start + args.minutes * 60)
    done = lambda z, a: all((chunks / f"{THEMES[0]}-{z}-{cx}-{cy}.png").exists() for cx, cy in atlas_chunks(plan[z][0], *a))
    if any(not done(z, a) for z in zs if not detail_min or z < detail_min for a in plan[z][1]):
        raise Problem(f"超過 {args.minutes:g} 分鐘，初版還沒畫完：再執行一次同樣的指令會接著畫（畫好的部分會沿用）")
    places(url, b.get("name_langs", ()))
    out = BASE_DIR / "tiles"
    if out.exists(): shutil.rmtree(out)
    out.mkdir(parents=True)
    have, ranges, total, missing = {}, {}, 0, 0
    for z in zs:
        rng, atlases = plan[z]
        x0, x1, y0, y1 = rng
        cache = {}

        def tile(th, x, y):
            """從畫好的大塊切出一張 512px 圖磚；範圍外（最多多一張，在大塊的四周）照樣切得到，再外面回傳 None。"""
            if not (x0 <= x <= x1 + 1 and y0 <= y <= y1 + 1): return None
            cx, cy = chunk_of(rng, x, y)
            k = (th, cx, cy)
            if k not in cache:
                if len(cache) > 6: cache.clear()
                cache[k] = Image.open(chunks / f"{th}-{z}-{cx}-{cy}.png").convert("RGB")
            bx = ((MG + (x - cx) * 256) * 2, (MG + (y - cy) * 256) * 2)
            return cache[k].crop(bx + (bx[0] + 512, bx[1] + 512))

        for ax, ay in atlases:
            if not done(z, (ax, ay)): missing += 1; continue
            ims = {}
            for th in THEMES:
                im = Image.new("RGB", (A * 512 + APRON, A * 512 + APRON), SEA[th])
                for i in range(A + 1):
                    for j in range(A + 1):
                        t = tile(th, x0 + ax * A + i, y0 + ay * A + j)
                        if t is not None: im.paste(t.crop((0, 0, 512 if i < A else APRON, 512 if j < A else APRON)), (i * 512, j * 512))
                ims[th] = im
            if all(np.ptp(np.asarray(im).reshape(-1, 3), axis=0).max() <= 3 for im in ims.values()): continue  # 全是海
            for th, im in ims.items():
                f = out / th / str(z) / f"{ax}-{ay}.webp"; f.parent.mkdir(parents=True, exist_ok=True)
                im.save(f, "WEBP", quality=QUALITY, method=6); total += f.stat().st_size
            have.setdefault(str(z), []).append(f"{ax}/{ay}")
        if not detail_min or z < detail_min or str(z) in have:
            ranges[str(z)] = rng
    meta = {"source": f"Protomaps {build}", "date": f"{build[:4]}-{build[4:6]}-{build[6:]}", "fine_min": fine_min,
            "atlas": A, "ranges": ranges, "have": {z: sorted(v) for z, v in have.items()}}
    if fill_detail(ranges, plan, detail_min): meta["detail_min"] = detail_min
    (BASE_DIR / "tiles.json").write_text(json.dumps(meta, separators=(",", ":")), encoding="utf-8", newline="\n")
    for old in work.iterdir():  # 鐵路或配色變了之前的塊圖（和舊版的 chunks/）用不到了
        if old.is_dir() and old != chunks and (old.name == "chunks" or old.name.startswith("chunks-")):
            shutil.rmtree(old, ignore_errors=True)
    n = sum(len(v) for v in have.values())
    print(f"{n} 張大圖，共 {total / 1e6:.1f} MB")
    if not missing:
        (work / "jobs.json").unlink(missing_ok=True)  # 畫完了：下次不再當成畫到一半的建置
    if missing:
        print(f"景點附近的細節還有 {missing} 張大圖沒畫完（超過 {args.minutes:g} 分鐘先停）：先用這份發布，再執行一次同樣的指令接著畫")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
