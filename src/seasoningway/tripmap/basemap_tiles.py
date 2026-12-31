"""準備地圖頁的向量底圖：OpenStreetMap 資料（Protomaps 每日建置）＋ AWS Terrain Tiles 山影＋鐵路。

哪個地區都能畫。範圍、縮放取地圖設定 map/config.json 的 basemap；沒寫範圍就照地點的經緯度算（auto_ranges）。
鐵路：沒給檔案時取細緻範圍內 OSM 的一般鐵路（rail_from_tiles）；日本可以給國土數值情報 N02，分新幹線、JR、其他三種畫法。
地名：預設取當地寫法（OSM 的 name），地圖設定的 basemap.name_langs 可以指定優先的語言；
有 map/regions.json（行政區界，GeoJSON，properties 有 zh＝名稱、focus＝是不是重點地區）時只畫界線範圍內的地名。

不在這裡畫圖：從遠端 PMTiles 只讀範圍內的向量圖磚（HTTP Range），拿掉頁面用不到的圖層和屬性，由地圖頁用 MapLibre 即時畫，
配色、線寬在 template.html 的 glStyle。只有山影是先算好的半透明 WebP（頁面即時算要多下載約 2.5 倍的地形資料）。
套件（用 python3 sw.py fetch <旅程> basemap 時由 fetch.prepare_basemap_tools 自動裝）：pmtiles shapely mapbox-vector-tile requests pillow numpy
直接執行：
  python3 -m seasoningway.tripmap.basemap_tiles trips/<旅程> <下載快取資料夾> [--rail <N02-24_RailroadSection.geojson>] [--date <Protomaps 建置日期 YYYYMMDD>]

輸出 cache/base/（render.py 讀）：
  data.bin     向量圖磚（gzip 的 MVT）、山影 WebP、鐵路 GeoJSON 接成的一個檔。render 轉成 base64 的 base/data.txt 發布
               （artifact 只收文字、圖片這類檔；資料 repo 裡存原始位元組，git 壓得比較小）。每段從 3 的倍數位元組開始，
               在 base64 裡也就從整數個字元開始：頁面只用 HTTP Range 讀畫面要的那幾段，整趟旅程的底圖只佔一個檔（artifact 一版最多 512 個檔）
  tiles.json   各層的縮放與範圍、每段在 data.bin 的位置（頁面內嵌，不必先下載索引）、資料日期
  preview.webp 景點一帶的低解析底圖：頁面等繪圖程式和圖磚時先顯示（模糊），內嵌進頁面
  places.json  地名（市、町）：圖磚不畫字，地圖頁照分級另外畫

圖磚分幾層，每層是一個 MapLibre 來源，地圖頁由下往上疊，上層沒有的地方露出下層放大的圖：
  w 外圍（拉遠看全程）、f 細緻（景點所在的地區，最大縮放由引擎選，張數不超過 FINE_TILES）、
  d 景點附近 DETAIL_KM 公里（加到街道層級，總量到 BUDGET 為止）；h 山影。
縮放：向量圖磚以 512px 顯示，地圖頁（Leaflet，256px）的縮放 p 用的是第 p−1 級向量圖磚；設定裡的縮放都是地圖頁的。"""
import argparse, datetime, functools, gzip, io, json, math, ssl, sys, threading, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# numpy、requests、Pillow、pmtiles、mapbox_vector_tile、shapely 只有準備底圖時才裝，在用到的函式裡才 import（算範圍的函式和測試不需要）

from ..common import Problem
from .data import MapTrip
from .render import blank_bounds

MAP = BASE_DIR = WIDE = FINE = None  # main() 依地圖設定填：旅程的 map/、外圍和細緻的範圍 [基準縮放, x 起, x 迄, y 起, y 迄]
WIDE_ZOOMS = (4, 7)             # 外圍的地圖頁縮放（設定的 wide_zooms）
FINE_MAX = 12                   # 細緻範圍（整個矩形）最大到這個縮放，再上去只取景點附近
FINE_TILES = 400                # 細緻範圍的向量圖磚張數上限（引擎自己選縮放時）；手寫的縮放超過 FINE_HARD 張擋下
FINE_HARD = 3000
DETAIL_MAX, DETAIL_KM = 15, 1.5  # 景點附近：最大縮放（Protomaps 向量圖磚到第 14 級＝地圖頁 15）、景點周圍幾公里
LIMIT = 25_000_000              # data.bin 的硬上限：轉成 base64（×4/3）要在發布工具一個檔 32 MiB 內
BUDGET = 16_000_000             # data.bin 的大小上限（轉成 base64 約 21 MB）：發布工具一個檔最多 32 MiB；景點附近的縮放加到這裡為止
HILL_ZOOMS = (5, 9)             # 山影（256px）的縮放；外圍範圍畫到 WIDE_ZOOMS 的最大，再上去畫細緻範圍
HILL_TILES = 400                # 山影一個縮放超過這麼多張就不畫那一級
HILL_QUALITY = 55
PREVIEW_PX, PREVIEW_QUALITY = 640, 50  # 預覽圖的寬（或高）、WebP 品質：手機上約 20–40 KB
RAIL_Z, RAIL_MAX = 11, 4000     # 鐵路取自第 11 級向量圖磚（更小的沒有鐵路）；細緻範圍超過這麼多張就不抓
THREADS = 16
# 圖磚只留地圖頁會畫的圖層和屬性（文字、地名、建築、POI 都不畫），點也不要：一張約小一半。
# boundaries 只留第一級行政區界，地圖頁不畫，給旅行手冊的地圖用（booklet/kit/maps.py）
KEEP_LAYERS = ("earth", "landcover", "landuse", "water", "roads", "boundaries")
KEEP_KEYS = ("kind", "kind_detail", "is_tunnel", "service")
# 預覽圖的配色：和 template.html 標準版型淺色的 glStyle 一樣
PREVIEW_COLORS = {"water": (211, 225, 235), "earth": (245, 243, 238), "wood": (230, 236, 220), "park": (225, 234, 216),
                  "farm": (242, 241, 232), "urban": (235, 232, 226), "hw": (244, 197, 122), "maj": (217, 196, 140)}
# 要連的網域和用來檢查的網址：開始前一次檢查，被擋的一次列出來
HOSTS = {"build.protomaps.com": "https://build.protomaps.com/",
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


def range_box(base):
    """範圍 [基準縮放, x 起, x 迄, y 起, y 迄] 的經緯度 [西, 南, 東, 北]。四捨五入：各平台的數學函式庫最後一位可能不同。

    >>> range_box((1, 0, 1, 0, 0))
    [-180.0, 0.0, 180.0, 85.051129]
    """
    z, x0, x1, y0, y1 = base
    w, n = tile_lonlat(x0, y0, z); e, s = tile_lonlat(x1 + 1, y1 + 1, z)
    return [round(v, 6) for v in (w, s, e, n)]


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


# 自動算的細緻範圍從地點往外留幾度：以景點為中心放大到 iPad 橫放約 z11、手機約 z10 以上時，整個畫面都在細緻範圍裡，
# 不會一邊清楚、一邊是外圍層放大的粗略圖。z8 的圖磚約 1.4 度寬，多數旅程不會因此多涵蓋圖磚
FINE_PAD = 0.4


def all_tiles(rng):
    x0, x1, y0, y1 = rng
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def near_tiles(rng, z, spots, km=DETAIL_KM):
    """範圍內、景點周圍 km 公里的圖磚。spots 是 (經度, 緯度)。

    >>> near_tiles((0, 2 ** 15 - 1, 0, 2 ** 15 - 1), 15, [(0.0, 0.0)], km=0.1)
    [(16383, 16383), (16383, 16384), (16384, 16383), (16384, 16384)]
    """
    x0, x1, y0, y1 = rng
    out = set()
    for lon, lat in spots:
        dlat = km / 111.32; dlon = dlat / max(math.cos(math.radians(lat)), 0.01)
        tx0, ty0 = lonlat_tile(lon - dlon, lat + dlat, z); tx1, ty1 = lonlat_tile(lon + dlon, lat - dlat, z)
        out.update((x, y) for x in range(max(tx0, x0), min(tx1, x1) + 1) for y in range(max(ty0, y0), min(ty1, y1) + 1))
    return sorted(out)


def plan_tiles(basemap, wide, fine, spots):
    """每層每個向量縮放要哪些圖磚：回傳 {"w": {z: [(x, y), …]}, "f": {…}, "d": {…}}，縮放是向量圖磚的（地圖頁的減 1）。
    細緻的最大縮放不寫死：從 FINE_MAX 往下取張數不超過 FINE_TILES 的最高那級；手寫的 fine_zooms 照用，太多時擋下。
    景點附近從細緻的上一級排到 DETAIL_MAX，實際取到哪級看大小（main 依 BUDGET 停）。

    >>> tohoku = ((7, 109, 117, 45, 52), (9, 451, 458, 190, 203))
    >>> p = plan_tiles({}, *tohoku, [(140.9, 38.3)]); sorted(p["w"]), sorted(p["f"]), sorted(p["d"])
    ([3, 4, 5, 6], [7, 8, 9], [10, 11, 12, 13, 14])
    >>> city = ((6, 49, 51, 31, 32), (8, 201, 202, 126, 127))
    >>> p = plan_tiles({}, *city, [(103.85, 1.29)]); max(p["f"]), len(p["f"][10]), min(p["d"]), len(p["d"][14])
    (11, 64, 12, 4)
    >>> plan_tiles({"fine_zooms": [8, 15]}, *city, [(103.85, 1.29)])
    Traceback (most recent call last):
    ...
    seasoningway.common.Problem: 地圖設定的 basemap 指定的縮放要 21846 張向量圖磚，超過 3000 張的上限：拿掉 fine_zooms 讓引擎自己選（景點附近會自動加到街道層級）
    """
    wz = basemap.get("wide_zooms", WIDE_ZOOMS)
    plan = {"w": {z - 1: all_tiles(tile_range(wide, z - 1)) for z in range(wz[0], wz[1] + 1)}}
    fine_plan = lambda lo, hi: {z - 1: all_tiles(tile_range(fine, z - 1)) for z in range(lo, hi + 1)}
    count = lambda p: sum(map(len, p.values()))
    lo = wz[1] + 1
    if "fine_zooms" in basemap:
        lo, hi = basemap["fine_zooms"]
        plan["f"] = fine_plan(lo, hi)
        if count(plan["f"]) > FINE_HARD:
            raise Problem(f"地圖設定的 basemap 指定的縮放要 {count(plan['f'])} 張向量圖磚，超過 {FINE_HARD} 張的上限："
                          "拿掉 fine_zooms 讓引擎自己選（景點附近會自動加到街道層級）")
    else:
        hi = max(lo, FINE_MAX)
        while hi > lo and count(fine_plan(lo, hi)) > FINE_TILES:
            hi -= 1
        plan["f"] = fine_plan(lo, hi)
    plan["d"] = {z - 1: near_tiles(tile_range(fine, z - 1), z - 1, spots) for z in range(hi + 1, DETAIL_MAX + 1)}
    return plan


def hill_plan(wide, fine, wide_max=WIDE_ZOOMS[1]):
    """山影每個縮放的範圍：外圍範圍到 wide_max，再上去是細緻範圍；張數超過 HILL_TILES 的那級起不畫。

    >>> sorted(hill_plan((7, 109, 117, 45, 52), (9, 451, 458, 190, 203)).items())
    [(5, (27, 29, 11, 13)), (6, (54, 58, 22, 26)), (7, (109, 117, 45, 52)), (8, (225, 229, 95, 101)), (9, (451, 458, 190, 203))]
    """
    out = {}
    for z in range(HILL_ZOOMS[0], HILL_ZOOMS[1] + 1):
        rng = tile_range(wide if z <= wide_max else fine, z)
        if len(all_tiles(rng)) > HILL_TILES: break
        out[z] = rng
    return out


def cert_error(error) -> bool:
    """憑證驗證失敗：urllib 有時包在 URLError 裡、有時只給字串的 reason。"""
    reason = getattr(error, "reason", error)
    return isinstance(reason, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(reason)


def check_hosts(hosts=HOSTS):
    """開始前一次檢查要連的網域：連得到伺服器（不管回什麼狀態碼）就算通；被網路設定擋下、連不上的一次列出來。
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
        raise Problem(f"連不上 {'、'.join(blocked)}：準備底圖要連這些網域。雲端環境請使用者把它們一次加進網路的允許清單，"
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


class Remote:
    """遠端檔案：每個執行緒一個 requests 連線，失敗重試；下載過的存在 cache 資料夾（再執行時不重抓）。"""

    def __init__(self, cache: Path):
        self.cache, self.local = cache, threading.local()

    def session(self):
        import requests
        if not hasattr(self.local, "s"): self.local.s = requests.Session()
        return self.local.s

    def get(self, url, headers=None, ok=(200,)):
        import requests
        for _ in range(5):
            try:
                r = self.session().get(url, headers={"User-Agent": "seasoningway", **(headers or {})}, timeout=60)
                if r.status_code in ok: return r.content
                if r.status_code in (403, 404): return None
            except requests.RequestException as e:
                print("重試", e, file=sys.stderr)
        raise Problem(f"下載失敗：{url}（確認網路後再執行一次，下載過的會沿用）")

    def cached(self, rel, fetch):
        path = self.cache / rel
        if path.is_file(): return path.read_bytes()
        data = fetch()
        if data is None: return None
        # 幾個執行緒可能同時抓同一個檔：暫存檔各用各的名字，不然一個改完名，另一個就找不到
        path.parent.mkdir(parents=True, exist_ok=True); tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
        tmp.write_bytes(data); tmp.replace(path)
        return data


class PMTiles(Remote):
    """用 HTTP Range 讀遠端 PMTiles 的一張圖磚（解壓後的 MVT；沒有這張回 b""）。目錄解開後留著，同一區的圖磚不必重讀。"""

    def __init__(self, url, cache: Path):
        super().__init__(cache); self.url = url
        from pmtiles.tile import deserialize_header
        self.header = deserialize_header(self.bytes(0, 127))
        self.lock = threading.Lock()

    def bytes(self, off, ln):
        data = self.get(self.url, {"Range": f"bytes={off}-{off + ln - 1}"}, ok=(206,))
        if data is None or len(data) != ln: raise Problem(f"讀不到 {self.url}：確認網路後再執行一次")
        return data

    @functools.lru_cache(maxsize=256)
    def directory(self, off, ln):
        from pmtiles.tile import deserialize_directory
        return deserialize_directory(self.bytes(off, ln))

    def raw(self, z, x, y):
        from pmtiles.tile import find_tile, zxy_to_tileid
        h, tid = self.header, zxy_to_tileid(z, x, y)
        off, ln = h["root_offset"], h["root_length"]
        for _ in range(4):
            with self.lock: d = self.directory(off, ln)
            e = find_tile(d, tid)
            if e is None: return b""
            if e.run_length: return self.bytes(h["tile_data_offset"] + e.offset, e.length)
            off, ln = h["leaf_directory_offset"] + e.offset, e.length
        return b""

    def tile(self, z, x, y):
        def fetch():
            t = self.raw(z, x, y)
            return gzip.decompress(t) if t[:2] == b"\x1f\x8b" else t
        return self.cached(f"vt/{z}/{x}/{y}.mvt", fetch)


def slim(data):
    """只留 KEEP_LAYERS 的圖層、屬性和線、面，壓成 gzip；什麼都不剩回傳 None。直接改 protobuf，幾何不動。"""
    from mapbox_vector_tile.Mapbox import vector_tile_pb2 as pb
    if not data: return None
    t = pb.tile(); t.ParseFromString(data); out = pb.tile()
    for L in t.layers:
        if L.name not in KEEP_LAYERS: continue
        keep = {i for i, k in enumerate(L.keys) if k in KEEP_KEYS}
        n = out.layers.add(); n.name, n.version, n.extent = L.name, L.version, L.extent
        kmap, vmap = {}, {}
        for f in L.features:
            if f.type not in (pb.tile.LineString, pb.tile.Polygon): continue
            if L.name == "boundaries" and not any(L.keys[k] == "kind" and L.values[v].string_value == "region"
                                                  for k, v in zip(f.tags[::2], f.tags[1::2])): continue
            nf = n.features.add(); nf.type = f.type; nf.geometry.extend(f.geometry)
            for k, v in zip(f.tags[::2], f.tags[1::2]):
                if k not in keep: continue
                if k not in kmap: kmap[k] = len(n.keys); n.keys.append(L.keys[k])
                if v not in vmap: vmap[v] = len(n.values); n.values.add().CopyFrom(L.values[v])
                nf.tags.extend((kmap[k], vmap[v]))
        if not n.features: del out.layers[-1]
    return gzip.compress(out.SerializeToString(), 9, mtime=0) if out.layers else None


def fetch_set(src, zooms, budget=None):
    """依序取每個縮放的圖磚並瘦身：回傳 {(z, x, y): gzip MVT}。給 budget（位元組，整個檔剩下的空間）時，加上下一級就超過的那級起不取。"""
    out = {}
    with ThreadPoolExecutor(THREADS) as pool:
        for z in sorted(zooms):
            got = zip(zooms[z], pool.map(lambda xy: slim(src.tile(z, *xy)), zooms[z]))
            more = out | {(z, *xy): v for xy, v in got if v}
            if budget is not None and packed_size(more) > budget:
                print(f"景點附近取到第 {z - 1} 級（地圖頁 z{z}），再加第 {z} 級整個底圖檔會超過 {BUDGET / 1e6:.0f} MB")
                break
            out = more
    return out


def hill_tiles(remote, plan):
    """山影：AWS Terrain Tiles（terrarium）算成半透明圖磚，陰影黑、亮面白，透明度是強度；整個縮放拼起來算，接縫才不會斷。
    幾乎平的圖磚不存。回傳 {(z, x, y): WebP}。"""
    import numpy as np
    from PIL import Image
    out = {}
    with ThreadPoolExecutor(THREADS) as pool:
        for z, (x0, x1, y0, y1) in plan.items():
            xy = all_tiles((x0, x1, y0, y1))
            dem = pool.map(lambda p: remote.cached(f"dem/{z}/{p[0]}/{p[1]}.png", lambda: remote.get(
                f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{p[0]}/{p[1]}.png")), xy)
            W, H = (x1 - x0 + 1) * 256, (y1 - y0 + 1) * 256
            e = np.zeros((H, W), np.float32)
            for (x, y), png in zip(xy, dem):
                if not png: continue
                a = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"), np.float32)
                e[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
            e = np.maximum(e, 0)
            rows = (np.arange(H) + .5 + y0 * 256) / (256 * 2 ** z)
            mpp = 40075016 * np.cos(np.arctan(np.sinh(np.pi * (1 - 2 * rows)))) / (256 * 2 ** z)  # 每列的公尺／像素
            gy, gx = np.gradient(e)
            gy /= mpp[:, None]; gx /= mpp[:, None]
            ex = 1.6 if z < 8 else 1.3
            slope = np.arctan(ex * np.hypot(gx, gy)); aspect = np.arctan2(-gx, gy)
            az, alt = math.radians(315), math.radians(45)
            hs = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
            shade = np.clip((math.sin(alt) - hs) / math.sin(alt), 0, 1)
            light = np.clip((hs - math.sin(alt)) / (1 - math.sin(alt)), 0, 1)
            a = np.clip(shade * 200 + light * 110, 0, 255).astype(np.uint8)
            v = np.where(light > shade, 255, 0).astype(np.uint8)
            img = np.dstack([v, v, v, a])
            for x, y in xy:
                tile = img[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256]
                if tile[..., 3].max() < 8: continue
                b = io.BytesIO(); Image.fromarray(tile, "RGBA").save(b, "WEBP", quality=HILL_QUALITY, alpha_quality=60, method=6)
                out[(z, x, y)] = b.getvalue()
    return out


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


def rail_from_tiles(src):
    """沒給鐵路檔：取細緻範圍內 OSM 的一般鐵路，全部畫成同一種線（kind＝jr）。外圍沒有（拉遠時只看得到細緻範圍內的）。
    回傳 GeoJSON 的 dict。"""
    import mapbox_vector_tile
    from shapely.geometry import LineString, mapping
    todo = all_tiles(tile_range(FINE, RAIL_Z))
    if len(todo) > RAIL_MAX:
        print(f"細緻範圍太大（第 {RAIL_Z} 級有 {len(todo)} 張圖磚），不畫鐵路；要畫請用 --rail 給鐵路的 GeoJSON")
        todo = []

    def get(xy):
        data = src.tile(RAIL_Z, *xy)
        if not data: return []
        layer = mapbox_vector_tile.decode(data, default_options={"y_coord_down": True}).get("roads", {})
        return rail_lines(layer, xy[0], xy[1], RAIL_Z)
    with ThreadPoolExecutor(THREADS) as pool:
        lines = [line for found in pool.map(get, todo) for line in found]
    feats = []
    if lines:
        feats.append({"type": "Feature", "properties": {"kind": "jr"}, "geometry": mapping(merge_lines([LineString(l) for l in lines if len(l) > 1]))})
    print(f"鐵路：{len(lines)} 段（OpenStreetMap，第 {RAIL_Z} 級圖磚 {len(todo)} 張）")
    return {"type": "FeatureCollection", "features": feats}


def merge_lines(geoms):
    """多段線合併後簡化。只有一段時 unary_union 回傳 LineString，linemerge 不收，直接用。"""
    from shapely.ops import linemerge, unary_union
    joined = unary_union(geoms)
    return (linemerge(joined) if joined.geom_type == "MultiLineString" else joined).simplify(0.0003)


def rail(src):
    """國土數值情報 N02：新幹線、JR 在來線、其他普通鐵道，合併簡化成三條多段線。回傳 GeoJSON 的 dict。"""
    from shapely.geometry import shape, mapping, box
    area = box(*range_box(WIDE))
    groups = {"shinkansen": [], "jr": [], "other": []}
    for f in json.loads(Path(src).read_text(encoding="utf-8"))["features"]:
        p = f["properties"]
        if p["N02_002"] == "1": k = "shinkansen"
        elif p["N02_001"] not in ("11", "12"): continue  # 只留普通鐵道（不含纜車、路面電車、單軌）
        else: k = "jr" if p["N02_002"] == "2" else "other"
        g = shape(f["geometry"])
        if g.intersects(area): groups[k].append(g)
    return {"type": "FeatureCollection",
            "features": [{"type": "Feature", "properties": {"kind": k}, "geometry": mapping(merge_lines(gs))} for k, gs in groups.items() if gs]}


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


def places(src, langs=()):
    """從 OSM 資料取地名（市、町），給地圖頁畫：細緻範圍用第 9 級圖磚裡的全部市町，外圍用第 6 級的首府和大城市。
    分級 t：1＝首都和一級行政區首府（日本是縣廳所在地和東京）、2＝人口 10 萬以上的市、3＝其他的市、4＝町；不要村和東京 23 區（太擠）。
    名稱照 place_name。有 map/regions.json 時只要界線範圍內的。"""
    import mapbox_vector_tile
    from shapely.geometry import shape, Point
    from shapely.ops import unary_union
    regions = MAP / "regions.json"
    inside = unary_union([shape(f["geometry"]).buffer(0.08) for f in json.loads(regions.read_text(encoding="utf-8"))["features"]]) if regions.is_file() else None
    out = {}
    for base, z in ((WIDE, 6), (FINE, 9)):
        xy = all_tiles(tile_range(base, z))
        with ThreadPoolExecutor(THREADS) as pool:
            datas = list(pool.map(lambda p: src.tile(z, *p), xy))
        for (x, y), data in zip(xy, datas):
            if not data: continue
            L = mapbox_vector_tile.decode(data, default_options={"y_coord_down": True}).get("places", {})
            ext = L.get("extent", 4096)
            for ft in L.get("features", []):
                p = ft["properties"]
                if p.get("kind") != "locality" or p.get("kind_detail") not in ("city", "town"): continue
                gx, gy = ft["geometry"]["coordinates"]
                lon, lat = tile_lonlat(x + gx / ext, y + gy / ext, z)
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
    print(len(rows), "個地名", {t: sum(r["t"] == t for r in rows) for t in (1, 2, 3, 4)})
    return rows


def preview_box(spots):
    """預覽圖涵蓋的範圍 [西, 南, 東, 北]：景點外擴範圍的 35%（至少 0.05 度），手機、桌面一打開看到的大致都在裡面。

    >>> preview_box([(103.8, 1.3), (104.0, 1.4)])
    [103.73, 1.25, 104.07, 1.45]
    """
    lon = [p[0] for p in spots]; lat = [p[1] for p in spots]
    px = max((max(lon) - min(lon)) * .35, .05); py = max((max(lat) - min(lat)) * .35, .05)
    return [round(v, 4) for v in (min(lon) - px, max(min(lat) - py, -85), max(lon) + px, min(max(lat) + py, 85))]


def preview(sets, box):
    """畫預覽圖：拿已取的向量圖磚裡，寬度約 PREVIEW_PX 的那級，只畫陸地、水、綠地和高速公路、國道（頁面會模糊顯示）。
    只用外圍、細緻兩組（整個範圍都有圖磚）。回傳 WebP；那級沒有圖磚時回傳 None。"""
    import mapbox_vector_tile
    from PIL import Image, ImageDraw
    w, s, e, n = box
    mx = lambda lon: (lon + 180) / 360
    my = lambda lat: (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2
    span = max(mx(e) - mx(w), my(s) - my(n))
    sets = {k: sets.get(k, {}) for k in ("w", "f")}  # 景點附近那組只有景點周圍幾塊，拿來畫的話其他地方都是海
    have = sorted({k[0] for t in sets.values() for k in t})
    if not have: return None
    z = max([z for z in have if span * 512 * 2 ** z <= PREVIEW_PX * 1.5] or have[:1])
    K = 2  # 先畫兩倍大再縮小（反鋸齒）
    scale = 512 * 2 ** z * K / 2  # 每單位（0–1 的墨卡托座標）多少像素；預覽圖以 256px 顯示的縮放算，地圖頁縮放 z+1 時大小剛好
    W, H = max(1, round((mx(e) - mx(w)) * scale)), max(1, round((my(s) - my(n)) * scale))
    img = Image.new("RGB", (W, H), PREVIEW_COLORS["water"])
    tiles = {}
    for name in ("w", "f"):  # 上層的蓋過下層的
        tiles.update({k: v for k, v in sets.get(name, {}).items() if k[0] == z})
    layers = {k: [] for k in ("earth", "landcover", "landuse", "water", "roads")}
    for (tz, x, y), data in tiles.items():
        x0, y0 = x / 2 ** tz, y / 2 ** tz
        if x0 > mx(e) or (x + 1) / 2 ** tz < mx(w) or y0 > my(s) or (y + 1) / 2 ** tz < my(n): continue
        dec = mapbox_vector_tile.decode(gzip.decompress(data), default_options={"y_coord_down": True})
        for lname, items in layers.items():
            L = dec.get(lname)
            if not L: continue
            ext = L.get("extent", 4096)
            pt = lambda c: ((x0 + c[0] / ext / 2 ** tz - mx(w)) * scale, (y0 + c[1] / ext / 2 ** tz - my(n)) * scale)
            for f in L["features"]:
                g = f["geometry"]
                polys = [g["coordinates"]] if g["type"] in ("Polygon", "LineString") else g["coordinates"] if g["type"].startswith("Multi") else []
                items.append((f["properties"], g["type"].replace("Multi", ""), [[pt(c) for c in r] for r in polys] if "Line" in g["type"] else
                              [[[pt(c) for c in ring] for ring in p] for p in polys]))
    draw = ImageDraw.Draw(img)

    def fill(color, polys):
        mask = Image.new("L", (W, H), 0); d = ImageDraw.Draw(mask)
        for rings in polys:
            for i, ring in enumerate(rings):
                if len(ring) > 2: d.polygon(ring, fill=0 if i else 255)
        img.paste(color, (0, 0, W, H), mask)
    C = PREVIEW_COLORS
    fill(C["earth"], [p for props, t, geo in layers["earth"] if t == "Polygon" for p in geo])
    cover = {"urban_area": "urban", "farmland": "farm", "grassland": "farm", "barren": "farm"}
    for key in ("wood", "farm", "urban"):
        fill(C[key], [p for props, t, geo in layers["landcover"] if t == "Polygon" and cover.get(props.get("kind"), "wood") == key for p in geo])
    fill(C["park"], [p for props, t, geo in layers["landuse"] if t == "Polygon" and props.get("kind") in
                     ("park", "forest", "nature_reserve", "national_park", "protected_area", "wood", "golf_course") for p in geo])
    fill(C["water"], [p for props, t, geo in layers["water"] if t == "Polygon" for p in geo])
    for kind, color, width in (("major_road", C["maj"], 1.2), ("highway", C["hw"], 2)):
        for props, t, geo in layers["roads"]:
            if t == "LineString" and props.get("kind") == kind and (kind == "highway" or props.get("kind_detail") in ("trunk", "primary")):
                for line in geo:
                    if len(line) > 1: draw.line(line, fill=color, width=round(width * K))
    k = PREVIEW_PX / max(W, H) if max(W, H) / K > PREVIEW_PX else 1 / K
    img = img.resize((max(1, round(W * k)), max(1, round(H * k))), Image.LANCZOS)
    b = io.BytesIO(); img.save(b, "WEBP", quality=PREVIEW_QUALITY, method=6)
    return b.getvalue()


def pack(entries):
    """把 [(鍵, 位元組)] 接成一段：每段補到 3 的倍數（base64 才從整數個字元開始），相同內容只存一份。
    回傳 (位元組, {鍵: [起點, 長度]})。

    >>> body, idx = pack([("a", b"xy"), ("b", b"1234"), ("c", b"xy")]); body, idx
    (b'xy\\x001234\\x00\\x00', {'a': [0, 2], 'b': [3, 4], 'c': [0, 2]})
    """
    body, idx, seen = bytearray(), {}, {}
    for key, data in entries:
        if data not in seen:
            seen[data] = len(body); body += data + b"\0" * (-len(data) % 3)
        idx[key] = [seen[data], len(data)]
    return bytes(body), idx


def packed_size(*groups):
    """幾組圖磚接成一個檔的大小：含補位，相同內容只算一份。

    >>> packed_size({(1, 0, 0): b"xy"}, {(2, 0, 0): b"1234", (2, 0, 1): b"xy"})
    9
    """
    return len(pack(((i, key), data) for i, tiles in enumerate(groups) for key, data in tiles.items())[0])


def order(tiles):
    """圖磚照 PMTiles 的順序（同一級裡沿 Hilbert 曲線）：相鄰的圖磚在檔裡也相鄰，頁面一次請求可以讀到好幾張。"""
    from pmtiles.tile import zxy_to_tileid
    return sorted(tiles.items(), key=lambda kv: zxy_to_tileid(*kv[0]))


def main(argv, *, output: Path | None = None):
    global MAP, BASE_DIR, WIDE, FINE
    parser = argparse.ArgumentParser(prog="basemap_tiles", description="準備地圖頁的向量底圖")
    parser.add_argument("trip", type=Path, help="trips/<旅程>")
    parser.add_argument("work", type=Path, help="下載快取的資料夾")
    parser.add_argument("--rail", help="國土數值情報 N02 鐵路 GeoJSON（日本）；沒給就取 OpenStreetMap 的鐵路")
    parser.add_argument("--date", help="Protomaps 建置日期 YYYYMMDD；沒給就用最近的")
    args = parser.parse_args(argv)
    t = MapTrip(args.trip)
    b = t.config.get("basemap", {})
    if ("wide" in b) != ("fine" in b):
        raise Problem("地圖設定的 basemap：wide、fine 要一起寫，或都不寫（照地點自動算）")
    if not t.places:
        raise Problem("準備底圖需要至少一個地點")
    spots = [(p["location"]["lon"], p["location"]["lat"]) for p in t.places]
    WIDE, FINE = (tuple(b["wide"]), tuple(b["fine"])) if "wide" in b else auto_ranges([p["location"] for p in t.places])
    plan = plan_tiles(b, WIDE, FINE, spots)
    MAP = t.map
    BASE_DIR = output if output is not None else t.cache / "base"
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    build = args.date or latest_build()
    work = args.work.resolve() / build
    src = PMTiles(f"https://build.protomaps.com/{build}.pmtiles", work)
    print(f"外圍 {WIDE}，細緻 {FINE}，地圖頁 z{min(plan['w']) + 1}–{max(plan['f']) + 1}，景點附近最多到 z{max(plan['d'], default=max(plan['f'])) + 1}，"
          f"Protomaps {build}", flush=True)
    sets = {"w": fetch_set(src, plan["w"]), "f": fetch_set(src, plan["f"])}
    hill = hill_tiles(Remote(args.work.resolve()), hill_plan(WIDE, FINE, b.get("wide_zooms", WIDE_ZOOMS)[1]))
    railway = rail(args.rail) if args.rail else rail_from_tiles(src)
    rail_bytes = json.dumps(railway, separators=(",", ":")).encode() if railway["features"] else b""
    used = packed_size(*sets.values(), hill, {"rail": rail_bytes})
    sets["d"] = fetch_set(src, plan["d"], budget=max(0, BUDGET - used)) if plan["d"] else {}
    names = places(src, b.get("name_langs", ()))
    pv = preview(sets, preview_box(spots))
    entries = [(f"{name}/{z}/{x}/{y}", data) for name in ("w", "f", "d") for (z, x, y), data in order(sets[name])]
    entries += [(f"h/{z}/{x}/{y}", data) for (z, x, y), data in order(hill)]
    if rail_bytes:
        entries.append(("rail", rail_bytes))
    body, index = pack(entries)
    if len(body) > LIMIT:
        raise Problem(f"底圖（外圍、細緻、景點附近、山影和鐵路合計）有 {len(body) / 1e6:.1f} MB，轉成 base64 後超過發布工具一個檔 32 MiB 的上限："
                      "把地圖設定 basemap 的 fine_zooms、wide_zooms 最大值調低，或縮小 fine、wide 範圍，再執行一次")
    zooms = lambda tiles: [min(k[0] for k in tiles), max(k[0] for k in tiles)] if tiles else None
    meta = {"format": "vector", "source": f"Protomaps {build}", "date": f"{build[:4]}-{build[4:6]}-{build[6:]}",
            "wide": range_box(WIDE), "fine": range_box(FINE),
            "sets": {name: z for name, z in (("w", zooms(sets["w"])), ("f", zooms(sets["f"])), ("d", zooms(sets["d"])), ("h", zooms(hill))) if z},
            "index": index}
    if pv:
        meta["preview"] = preview_box(spots)
        (BASE_DIR / "preview.webp").write_bytes(pv)
    (BASE_DIR / "data.bin").write_bytes(body)
    (BASE_DIR / "tiles.json").write_text(json.dumps(meta, separators=(",", ":")), encoding="utf-8", newline="\n")
    (BASE_DIR / "places.json").write_text(json.dumps(names, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")
    counts = "、".join(f"{label} {len(sets[k]) if k in sets else len(hill)} 張" for k, label in (("w", "外圍"), ("f", "細緻"), ("d", "景點附近"), ("h", "山影")))
    print(f"底圖：{counts}，共 {len(body) / 1e6:.1f} MB（發布的 data.txt {len(body) * 4 / 3 / 1e6:.1f} MB），預覽圖 {len(pv or b'') // 1000} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
