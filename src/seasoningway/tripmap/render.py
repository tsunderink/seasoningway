"""把頁面資料（data.page_data）、行政區界（map/regions.json）、底圖圖磚清單（cache/base/）合成 index.html。"""
import base64
import datetime
import hashlib
import html
import json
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


# 搜尋景點時當成同一個字的漢字，兩字一組：前面的（多半是繁體）換成後面的（多半是日文）。換過去的字不能又是另一組的前面。
# 不寫在模板裡：display_text 會把模板的字都算成標題字體要用的字，多下載幾百個字
HAN_VARIANTS = (
    "稻稲姬姫驒騨冨富烟煙淵渕籠篭礪砺濵浜藪薮亞亜惡悪壓圧圍囲醫医壹壱飮飲隱隠榮栄營営衞衛驛駅圓円鹽塩緣縁艷艶應応歐欧毆殴櫻桜奧奥橫横溫温穩穏假仮價価畫画會会繪絵懷懐"
    "壞壊擴拡殼殻覺覚學学嶽岳樂楽卷巻陷陥勸勧寬寛觀観關関歸帰氣気龜亀戲戯犧犠據拠擧挙舉挙虛虚峽峡挾挟狹狭鄕郷鄉郷曉暁勳勲薰薫徑径惠恵溪渓經経繼継莖茎螢蛍輕軽鷄鶏雞鶏"
    "藝芸擊撃縣県儉倹劍剣險険圈圏檢検權権獻献硏研縯演顯顕驗験嚴厳廣広效効恆恒黃黄鑛鉱礦鉱號号國国黑黒濟済碎砕劑剤齋斎齊斉冰氷雜雑參参慘惨棧桟蠶蚕贊賛殘残絲糸齒歯兒児"
    "辭辞濕湿實実舍舎寫写釋釈壽寿收収從従澀渋獸獣縱縦肅粛處処緖緒敍叙奬奨將将燒焼稱称證証乘乗剩剰壤壌孃嬢條条淨浄狀状疊畳讓譲釀醸囑嘱觸触寢寝愼慎眞真盡尽圖図粹粋醉酔"
    "隨随髓髄數数樞枢瀨瀬聲声靜静竊窃攝摂專専戰戦淺浅潛潜纖繊踐践錢銭禪禅雙双壯壮搜捜插挿爭争總総聰聡莊荘裝装騷騒藏蔵臟臓屬属續続墮堕體体對対帶帯滯滞臺台瀧滝擇択澤沢"
    "單単擔担膽胆團団彈弾斷断癡痴遲遅晝昼蟲虫鑄鋳廳庁聽聴鎭鎮遞逓鐵鉄轉転點点傳伝黨党盜盗燈灯當当鬭闘鬥闘德徳獨独讀読屆届繩縄貳弐惱悩腦脳霸覇廢廃拜拝賣売麥麦發発髮髪"
    "拔抜蠻蛮祕秘濱浜甁瓶拂払佛仏竝並倂併變変邊辺邉辺辨弁辯弁瓣弁寶宝豐豊襃褒萬万滿満默黙彌弥藥薬譯訳豫予餘余與与譽誉搖揺樣様謠謡來来賴頼亂乱覽覧龍竜兩両獵猟綠緑壘塁"
    "淚涙勵励禮礼隸隷靈霊齡齢戀恋爐炉勞労樓楼郞郎祿禄錄録灣湾峯峰嶋島舘館裡裏埜野﨑崎髙高曾曽增増每毎步歩涉渉歷歴曆暦產産靑青淸清渴渇揭掲歡歓鷗鴎麵麺餠餅遙遥瑤瑶堯尭"
    "槇槙舖舗鋪舗甎磚爲為僞偽戶戸戾戻內内吳呉娛娯拋抛凉涼决決查査敎教旣既卽即巢巣蔥葱焰焔炎焔巖巌岩巌竈灶釜灶竃灶蹟跡壺壷檜桧舊旧晚晩鄰隣强強歲歳稅税說説絕絶脫脱悅悦"
    "蘆芦穗穂蠟蝋廻回顏顔濤涛廚厨麴麹眾衆敕勅搔掻銳鋭閱閲盃杯亙亘剎刹勻匀區区卻却咒呪啞唖噓嘘嚙噛妝粧廁厠彎弯彥彦徵徴摑掴攪撹敘叙晉晋暨曁枡桝棱稜榆楡污汙汚汙沒没潑溌"
    "溼湿濾沪牀床疎疏痹痺瘦痩皋皐禦御禱祷穎頴穰穣糉粽繫繋繡繍纔才缺欠罐缶羣群聯連脣唇腳脚荔茘菸煙萊莱蔣蒋貓猫贗贋輛輌酢醋醱醗醬醤鍊錬驅駆鱉鼈鹼鹸麪麺啓啟喫吃嫺嫻嬀媯"
    "擡抬檐簷泄洩潙溈潨潀皁皂着著睾睪繮韁蔘参蔿蒍覈核踊踴鉢缽鍼針鮎鯰齶顎豬猪鐮鎌兔兎攜携礒磯湧涌癒愈曬晒鱷鰐槍鎗"
)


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
    """內容的雜湊：頁面把看過的照片、底圖存在瀏覽器，換了內容（檔名相同）時靠它認出舊的那份。"""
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
    base_dir = t.cache / "base"
    base_files = (base_dir / "tiles.json", base_dir / "places.json", base_dir / "data.bin")
    # 沒準備過底圖（cache/base/ 沒有檔）：照樣產生地圖頁，只是沒有底圖。以前的圖片底圖（tiles.json 不是向量格式）也一樣，提醒重新準備。
    # 只剩部分檔案時照缺檔報。行政區界（map/regions.json）可有可無
    tiles = None
    if (base_dir / "tiles.json").is_file():
        tiles = json.loads((base_dir / "tiles.json").read_text(encoding="utf-8"))
        if not isinstance(tiles, dict):
            raise Problem(f"{where}：cache/base/tiles.json 要是物件")
    old = tiles is not None and tiles.get("format") != "vector" and "ranges" in tiles and "have" in tiles
    blank = old or not any(p.is_file() for p in base_dir.rglob("*"))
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
        base = {"blank": True, "roads": has_road_data, **blank_bounds(data["spots"]), "places": [], **({"old": True} if old else {})}
        return finish(t, data, geo, labels, base, roads_path, has_road_data, where)
    base = vector_base(tiles, base_dir, t.dir, where) | {"store": t.config["storage_prefix"], "start": start_box(data, drive)}
    # 地名（base/places.json，basemap_tiles.py 產生）：圖磚裡不畫字，地圖頁照分級畫
    base["places"] = json.loads((base_dir / "places.json").read_text(encoding="utf-8"))
    if not isinstance(base["places"], list):
        raise Problem(f"{where}：cache/base/places.json 要是陣列")
    return finish(t, data, geo, labels, base, roads_path, has_road_data, where)


def box_bounds(box) -> dict:
    w, s, e, n = box
    return {"north": n, "south": s, "west": w, "east": e}


def valid_box(box) -> bool:
    return (isinstance(box, list) and len(box) == 4 and all(type(v) in (int, float) for v in box)
            and -180 <= box[0] < box[2] <= 180 and -90 <= box[1] < box[3] <= 90)


def vector_base(tiles: dict, base_dir, trip_dir, where: str) -> dict:
    """向量底圖（basemap_tiles.py 產生的 tiles.json、data.bin、preview.webp）：檢查格式，整理成頁面的 BASE。
    每段的位置要落在 data.bin 裡；頁面用它們讀發布的 base/data.txt（data.bin 的 base64）的一部分（HTTP Range）。"""
    bad = lambda what: Problem(f"{where}：cache/base/tiles.json 的{what}格式錯誤")
    sets, index = tiles.get("sets"), tiles.get("index")
    if not isinstance(sets, dict) or not sets or any(k not in ("w", "f", "d", "h") or not isinstance(v, list) or len(v) != 2
                                                    or not all(type(z) is int and 0 <= z <= 22 for z in v) or v[0] > v[1] for k, v in sets.items()):
        raise bad("縮放範圍")
    if not ("w" in sets or "f" in sets):
        raise bad("縮放範圍")
    for key in ("wide", "fine"):
        if not valid_box(tiles.get(key)):
            raise bad("範圍")
    data = base_dir / "data.bin"
    if data.is_symlink() or not data.resolve().is_relative_to(trip_dir):  # 讀內容之前先擋，check、status 也才報得出來
        raise Problem(f"{where}：cache/base/data.bin 不能是檔案連結，也不能在旅程外")
    size = data.stat().st_size
    if not isinstance(index, dict) or not all(
            isinstance(k, str) and re.fullmatch(r"[wfdh]/\d+/\d+/\d+|rail", k) and isinstance(v, list) and len(v) == 2
            and all(type(n) is int and n >= 0 for n in v) and v[0] % 3 == 0 and v[0] + v[1] <= size for k, v in index.items()):
        raise bad("圖磚索引")
    if not isinstance(tiles.get("date"), str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", tiles["date"]):
        raise bad("資料日期")
    base = {"vector": True, "date": tiles["date"], "v": file_version(data),
            "wide": box_bounds(tiles["wide"]), "fine": box_bounds(tiles["fine"]), "sets": sets, "index": index,
            "max": max(v[1] for k, v in sets.items() if k != "h")}
    preview = base_dir / "preview.webp"
    if preview.is_file() and valid_box(tiles.get("preview")):
        base["pv"] = {"src": "data:image/webp;base64," + base64.b64encode(preview.read_bytes()).decode(), "b": tiles["preview"]}
    return base


def start_box(data: dict, drive: bool) -> list:
    """地圖頁打開時「全程」的範圍 [西, 南, 東, 北]：行程（itinerary.json）排了的點，不到兩個就用所有地點。
    從出發點就開車（沒排取車點）時，路線從出發點畫起，頁面的「全程」也包含它。
    頁面用它估第一個畫面，先讀那幾張圖磚。"""
    spots = {s["id"]: s for s in data["spots"]}
    ids = {i for day in data["trip"]["preset"].values() for i in [*day.get("ids", []), *([day["stay"]] if day.get("stay") else [])]}
    if ids and drive and not any(spots[i].get("rental") == "pickup" for i in ids if i in spots):
        ids.add(data["trip"]["home"])
    pts = [spots[i] for i in ids if i in spots]
    if len(pts) < 2:
        pts = data["spots"]
    lat = [s["lat"] for s in pts]; lon = [s["lon"] for s in pts]
    return [round(min(lon), 4), round(min(lat), 4), round(max(lon), 4), round(max(lat), 4)]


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
    slots["/*__LEAFLET_JS__*/"] = (ASSETS / "leaflet-1.9.4.js").read_text(encoding="utf-8")
    slots["/*__HAN__*/{}"] = script_json(dict(zip(HAN_VARIANTS[::2], HAN_VARIANTS[1::2])), compact=True)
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
