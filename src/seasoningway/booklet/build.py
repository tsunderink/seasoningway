"""booklet：把一趟旅程排成旅行手冊，用 Chromium 印成 PDF。

文字、時間、費用、住宿、預訂取自旅程的紀錄；標題、短文、照片取自 booklet/config.json（可以沒有）。
HTML 不連網：照片、字型、地圖都內嵌。排頁由 template.html 的程式量過文字高度後決定。
"""
import argparse
import base64
import html
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import date
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory

from ..checks import inspect_data, print_issues
from ..common import OUT, Problem
from ..files import replace_paths
from ..photos import size_text
from ..records import read_record
from ..tripmap.render import script_json
from ..trips import Trip, load_trip
from . import basemap

MAP_SIZE, MAP_COVER = (305, 195), (707, 600)  # 地圖的 CSS px：封面照片下的小地圖；沒有照片時當封面的大地圖
TITLE_ROOM = 130  # 當封面時上面留給標題的高度
COVER_PX, PHOTO_PX, JPEG_QUALITY = 1800, 1100, 84  # 照片縮到這個寬：手機上會放大看，所以比版面大
MIN_COVER_PX = 1200
BUSY = 45  # 標題底下的亮度標準差超過這個值就算雜亂
FONTS = {"Noto Serif TC": (300, 500), "Noto Sans TC": (400, 700)}
FONT_CHUNK = 600  # 一次要太多字時 Google Fonts 會給整套字型（tripmap/render.py）
FACTS = (("營業", "時間"), ("休息", "公休"), ("費用", "費用"), ("預約", "預約"))  # 地點實用資訊的開頭 → 手冊的列
BROWSERS = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome", "msedge", "microsoft-edge")
BROWSER_PATHS = ("/opt/pw-browsers/chromium", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                 "C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
READY = "seasoningway-booklet"  # template.html 排完頁印在 console 的開頭
LINK = re.compile(r"\[([^\]]*)\]\(<?([^)>]*)>?\)")
NOTE_LINK = re.compile(r"（\[[^\]]*\]\((?!https?://)[^)]*\)）")  # 「（[住宿候選](research/lodging.md)）」：離線打不開，整個拿掉


def configure_booklet(p: argparse.ArgumentParser) -> None:
    p.add_argument("slug", help="旅程代號")
    p.add_argument("--copy-to", type=Path, metavar="資料夾",
                   help="PDF 另外複製一份到這個資料夾，給只能附上特定資料夾檔案的對話用（不能在資料 repo 裡）")


# ---------------------------------------------------------------- 文字


def md(text: str) -> str:
    """紀錄裡的短 Markdown → HTML：網址留成連結，指向資料檔的只留文字，括號裡只有這種連結時連括號拿掉。"""
    text, out, at = NOTE_LINK.sub("", text), "", 0
    for m in LINK.finditer(text):
        label = html.escape(m[1])
        out += html.escape(text[at:m.start()]) + (f'<a href="{html.escape(m[2])}">{label}</a>' if re.match(r"https?://", m[2]) else label)
        at = m.end()
    return out + html.escape(text[at:])


def numeral(n: int) -> str:
    """第幾天的中文數字。

    >>> [numeral(n) for n in (1, 10, 14, 20, 31)]
    ['一', '十', '十四', '二十', '三十一']
    """
    digits = "一二三四五六七八九"
    if n >= 100:
        return str(n)
    tens, ones = divmod(n, 10)
    return ("" if not tens else "十" if tens == 1 else digits[tens - 1] + "十") + (digits[ones - 1] if ones else "")


def day_text(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.month}/{d.day}（{'一二三四五六日'[d.weekday()]}）"


def span_text(start: str, end: str) -> str:
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    return f"{a.month} 月 {a.day} 日至 " + (f"{b.month} 月 " if (a.year, a.month) != (b.year, b.month) else "") + f"{b.day} 日"


def short(place: dict) -> str:
    return place.get("short_name") or re.sub(r"[（(].*?[）)]", "", place["name"])


def fact_text(fact: dict) -> str:
    text = "、".join(f"{i['name']} {i['value']}" + (f"（{i['note']}）" if "note" in i else "") for i in fact["items"]) if "items" in fact else fact["value"]
    return text + (f"（{fact['note']}）" if "note" in fact else "")


def booking_text(b: dict) -> str:
    """一筆預訂的說明（HTML）：項目、明細、期限、平台。"""
    parts = [md(b["item"]), *(html.escape(f"{d['label']} {d['value']}") for d in b.get("details", []))]
    if b["status"] == "已訂":
        parts.append("已訂")
    else:
        parts.append(f'<b class="no">{"還沒訂" if b["status"] == "待訂" else "看需要"}</b>')
        if "when" in b:
            parts.append(md(b["when"]))
        elif "book_on" in b:
            parts.append(f"預計 {day_text(b['book_on'])}訂")
    if "status_note" in b:
        parts.append(md(b["status_note"]))
    if b["status"] == "已訂" and "cancel_by" in b:
        parts.append(f"{day_text(b['cancel_by'])}前可免費取消")
    if "platform" in b:
        parts.append(md(b["platform"]))
    if "note" in b:
        parts.append(md(b["note"]))
    return "，".join(parts)


def row(label: str, value: str) -> str:
    return f"<dl><dt>{html.escape(label)}</dt><dd>{value}</dd></dl>"


def day_blocks(n: int, day: dict, copy: dict, places: dict, bookings: list[dict], previous_stay: str | None) -> list[str]:
    """一天的內容，切成排頁時可以分開的小段：第一段是標題和短文，之後一列一段。"""
    spots = [places[i] for i in day.get("places", [])]
    plan = day.get("plan", "")
    names = "，".join(dict.fromkeys(short(p) for p in spots))
    title = html.escape(copy.get("title") or names) or md(plan) or "還沒排"
    text = html.escape(copy["text"]) if "text" in copy else md(plan) if copy.get("title") or names else ""
    note = f"，{html.escape(day['day_note'])}" if "day_note" in day else ""
    out = [f'<p class="when">{day_text(day["date"])}{note}</p><h2><span>{numeral(n)}</span>{title}</h2>' + (f"<p>{text}</p>" if text else "")]
    if "travel" in day:
        out.append(row("交通", md(day["travel"])))
    for prefix, label in FACTS:
        found = [(short(p), fact_text(f)) for p in spots for f in p.get("facts", []) if f["label"].startswith(prefix)]
        if found:
            out.append(row(label, "；".join(html.escape(text if len(spots) == 1 else f"{name} {text}") for name, text in found)))
    notes = [(short(p), "、".join(p["season"]["notes"])) for p in spots if p.get("season", {}).get("notes")]
    if notes:
        out.append(row("注意", "；".join(html.escape(text if len(spots) == 1 else f"{name} {text}") for name, text in notes)))
    lodgings = {i for i, p in places.items() if "lodging" in p}
    for b in bookings:
        if b.get("date") == day["date"] and b["status"] != "不需要" and b.get("place") not in lodgings:
            out.append(row("預訂", booking_text(b)))
    stay = day.get("stay_place") or day.get("stay")
    if stay:
        name = html.escape(places[stay]["name"]) if stay in places else md(day["stay"])
        if stay == previous_stay:
            out.append(row("住宿", f"續住{name}"))
        else:
            facts = {f["label"]: fact_text(f) for f in places.get(stay, {}).get("facts", [])}
            contact = places.get(stay, {}).get("contact", {})
            more = [f"{label} {facts[label]}" for label in ("入住", "退房", "餐食") if label in facts]
            more += [contact[key] for key in ("address", "phone") if key in contact]
            out.append(row("住宿", "，".join([f"<b>{name}</b>", *map(html.escape, more)])))
    return out


def stay_lines(days: list[dict], places: dict, bookings: list[dict]) -> list[str]:
    """封面頁的「住宿與預訂」：依入住順序列每一處住幾晚、訂了沒、取消期限；再列其他還沒訂的。"""
    runs = []
    for day in days:
        stay = day.get("stay_place") or day.get("stay")
        if stay and runs and runs[-1][0] == stay:
            runs[-1][2] += 1
        elif stay:
            runs.append([stay, day["date"], 1])
        else:
            runs.append([None, day["date"], 0])
    out, used = [], set()
    for stay, start, nights in runs:
        if stay is None:
            continue
        b = next((b for b in bookings if b.get("place") == stay and b["status"] != "不需要" and b["id"] not in used
                  and b.get("date", start) <= start <= b.get("end_date", start)), None)
        name = html.escape(places[stay]["name"]) if stay in places else md(stay)
        text = f"{day_text(start)}起 {nights} 晚，{name}"
        if b:
            used.add(b["id"])
            text += "，" + ("<b>已訂</b>" if b["status"] == "已訂" else '<b class="no">還沒訂</b>' + (f"，{md(b['when'])}" if "when" in b else ""))
            if b["status"] == "已訂" and "cancel_by" in b:
                text += f"，{day_text(b['cancel_by'])}前可免費取消"
            extra = [html.escape(f"{d['label']} {d['value']}") for d in b.get("details", [])]
            text += ("，" + "，".join(extra)) if extra else ""
        out.append(text + "。")
    out += [booking_text(b) + "。" for b in bookings if b["id"] not in used and b["status"] in ("待訂", "看需要")]
    return out


# ---------------------------------------------------------------- 照片、字型、地圖


def data_uri(kind: str, data: bytes) -> str:
    return f"data:{kind};base64,{base64.b64encode(data).decode()}"


def prepare_tools(with_map: bool) -> None:
    from ..fetch import install

    wanted = {"PIL": "pillow", **({"mapbox_vector_tile": "mapbox-vector-tile"} if with_map else {})}
    missing = [package for module, package in wanted.items() if importlib.util.find_spec(module) is None]
    if missing:
        print(f"安裝製作手冊用的 Python 套件：{' '.join(missing)}", file=sys.stderr, flush=True)
        install([sys.executable, "-m", "pip", "install", "--quiet", *missing], "Python 套件", purpose="製作手冊",
                fallback="裝不了就告訴使用者手冊做不出來和原因")
        importlib.invalidate_caches()


def load_photo(trip: Trip, photo: dict, width: int) -> dict:
    """照片縮小、轉成 JPEG（PDF 直接收 JPEG；WebP 會被展開成很大的無損圖）並內嵌。"""
    from PIL import Image, ImageOps, ImageStat

    path = trip.path / photo["file"]
    where = f"trips/{trip.slug}/{photo['file']}"
    if not path.resolve().is_relative_to(trip.path.resolve()) or not path.is_file():
        raise Problem(f"{where}：手冊的照片要是旅程資料夾裡的檔案")
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise Problem(f"{where}：讀不到照片（{error}）") from None
    original = image.width
    if image.width > width:
        image = image.resize((width, max(1, round(image.height * width / image.width))), Image.LANCZOS)
    x, y = photo.get("focus", (.5, .5))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=JPEG_QUALITY)
    # 封面標題疊在照片左上角：那一塊亮就用深色字，暗就用淺色字；明暗雜亂時照片上緣另外壓暗，字才讀得到
    corner = ImageStat.Stat(image.convert("L").crop((0, 0, max(1, image.width * 2 // 5), max(1, image.height // 4))))
    busy = corner.stddev[0] > BUSY
    return {"src": data_uri("image/jpeg", out.getvalue()), "x": float(x), "y": float(y), "ratio": image.width / image.height,
            "dark": busy or corner.mean[0] < 128, "busy": busy, "credit": photo.get("credit", ""), "width": original}


def map_photos(trip: Trip) -> dict[str, dict]:
    """地圖頁的照片（map/photos.json），沒有手冊設定時代用。"""
    path = trip.path / "map/photos.json"
    if not path.is_file():
        return {}
    try:
        listed = dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError) as error:
        raise Problem(f"trips/{trip.slug}/map/photos.json 讀不到（{error}）") from None
    return {pid: {"file": f"map/{p['file']}", **({"credit": p["credit"]} if isinstance(p.get("credit"), str) else {})}
            for pid, p in listed.items() if isinstance(p, dict) and isinstance(p.get("file"), str)}


def download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as response:
        return response.read()


def font_face(family: str, weight: int, chars: str) -> str:
    """一種粗細、一段字的 @font-face。不帶瀏覽器名稱時 Google Fonts 給固定粗細的 TrueType；給瀏覽器的可變字型印成 PDF 會變成很大的輪廓。"""
    query = urllib.parse.urlencode({"family": f"{family}:wght@{weight}", "text": chars})
    sheet = download(f"https://fonts.googleapis.com/css2?{query}").decode()
    url = re.search(r"url\((https://fonts\.gstatic\.com/[^)]+)\)", sheet)
    if not url:
        raise Problem("下載手冊的字型失敗：Google Fonts 的回應格式變了，回報給引擎的維護者")
    span = ",".join(f"U+{ord(c):X}" for c in chars)
    return f'@font-face{{font-family:"{family}";font-weight:{weight};src:url({data_uri("font/ttf", download(url[1]))});unicode-range:{span}}}\n'


def in_big5(char: str) -> bool:
    try:
        return bool(char.encode("big5hkscs"))
    except UnicodeEncodeError:
        return False


def font_css(text: str) -> str:
    """只下載用得到的字。繁中字型沒有的日文漢字、諺文用同一套設計的日文、韓文字型補；還是沒有的字用電腦上的字型。"""
    chars = "".join(sorted({c for c in text if not c.isspace()} | {chr(c) for c in range(0x21, 0x7F)}))
    extra = "".join(c for c in chars if ord(c) > 0x2E80 and not in_big5(c))
    hangul = "".join(c for c in extra if 0xAC00 <= ord(c) <= 0xD7A3)
    kanji = "".join(c for c in extra if c not in hangul)
    css = ""
    for family, weights in FONTS.items():
        for weight in weights:
            try:
                for i in range(0, len(chars), FONT_CHUNK):
                    css += font_face(family, weight, chars[i:i + FONT_CHUNK])
            except OSError as error:
                raise Problem(f"下載手冊的字型失敗（{error}）：確認環境可以連到 fonts.googleapis.com 和 fonts.gstatic.com，"
                              "不能就請使用者開放這兩個網域") from None
            for region, some in (("JP", kanji), ("KR", hangul)):
                try:
                    css += "".join(font_face(family.replace("TC", region), weight, some[i:i + FONT_CHUNK]) for i in range(0, len(some), FONT_CHUNK))
                except OSError:  # 這種語言也沒有這些字
                    pass
    return css


def map_data(trip: Trip, days: list[dict], places: dict, cover: bool) -> dict | None:
    """地圖：底圖、每個點的位置和第幾天去、每天的路線。沒有任何地點時不畫。cover＝放大當封面。"""
    first, stays, stops = {}, [], []
    for n, day in enumerate(days, 1):
        for i in day.get("places", []):
            first.setdefault(i, n)
            stops.append(i)
        if "stay_place" in day:
            stays.append(day["stay_place"])
            stops.append(day["stay_place"])
    if not stops:
        return None
    where = {i: basemap.mercator(places[i]["location"]["lon"], places[i]["location"]["lat"]) for i in dict.fromkeys(stops)}
    (width, height), above = (MAP_COVER, TITLE_ROOM) if cover else (MAP_SIZE, 0)
    left, top, k = basemap.frame(list(where.values()), width, height - above, 50 if cover else 30)
    view = left, top, k = left, top - above / k, k
    image = basemap.draw(trip.path / "cache/base", view, width, height)
    spot = lambda i: {"x": round((where[i][0] - left) * k, 1), "y": round((where[i][1] - top) * k, 1), "name": short(places[i]),
                      "day": "" if i in stays else numeral(first[i]), "stay": i in stays}
    return {"width": width, "height": height, "image": data_uri("image/jpeg", image) if image else None, "spots": [spot(i) for i in sorted(where, key=lambda i: i not in stays)],
            "path": [[spot(i)["x"], spot(i)["y"]] for i in stops]}


# ---------------------------------------------------------------- 組成與輸出


def compose(root: Path, trip: Trip) -> tuple[str, list[str]]:
    """回傳（HTML, 給 agent 的提醒）。"""
    if not trip.meta.get("start") or not trip.meta.get("end"):
        raise Problem(f"trips/{trip.slug}/README.md 開頭要有 start、end，手冊才有日期")
    days = read_record(root, trip.path / "itinerary.json")["days"]
    if not days:
        raise Problem(f"trips/{trip.slug}/itinerary.json 還沒有任何一天，沒有內容可以做成手冊")
    bookings_path, config_path = trip.path / "bookings.json", trip.path / "booklet/config.json"
    bookings = sorted(read_record(root, bookings_path)["items"], key=lambda b: b.get("date", "9999")) if bookings_path.is_file() else []
    config = read_record(root, config_path) if config_path.is_file() else {}
    places = {p.stem: read_record(root, p) for p in sorted((trip.path / "places").glob("*.json"))}
    prepare_tools((trip.path / "cache/base/data.bin").is_file())

    spare, warnings = map_photos(trip), []
    flow, stay, photos = [], None, []
    for n, day in enumerate(days, 1):
        copy = config.get("days", {}).get(day["date"], {})
        flow.append(day_blocks(n, day, copy, places, bookings, stay))
        stay = day.get("stay_place") or day.get("stay")
        photos.append(copy.get("photos") or [spare[i] for i in day.get("places", []) if i in spare][:2])
    cover = config.get("cover") or next((p for group in photos for p in group), None)
    credits, seen = [], set()

    def use(photo: dict, width: int) -> dict:
        loaded = load_photo(trip, photo, width)
        if loaded["credit"] and loaded["credit"] not in seen:
            seen.add(loaded["credit"])
            credits.append(loaded["credit"])
        return loaded

    page = {"days": flow, "photos": [], "cover": None}
    if cover:
        page["cover"] = use(cover, COVER_PX)
        if page["cover"]["width"] < MIN_COVER_PX:
            warnings.append(f"封面照片只有 {page['cover']['width']} px 寬，放大會糊：在 booklet/config.json 的 cover 換成至少 1600 px 寬的")
    else:
        warnings.append("手冊沒有照片：照 guide booklet 找照片，寫進 booklet/config.json")
    page["photos"] = [[use(p, PHOTO_PX) for p in group if p["file"] != (cover or {}).get("file")] for group in photos]
    empty = [day_text(day["date"]) for day, group in zip(days, page["photos"]) if not group]
    if cover and empty:
        warnings.append(f"{'、'.join(empty)}沒有自己的照片，版面可能留白")

    page["map"] = map_data(trip, days, places, cover is None)
    if page["map"] and not page["map"]["image"]:
        warnings.append(f"小地圖沒有底圖，只畫了點和路線：先執行 `python3 sw.py fetch {trip.slug} basemap`")
    title = config.get("title") or trip.title
    page |= {"title": title, "subtitle": config.get("subtitle", ""), "dates": span_text(trip.meta["start"], trip.meta["end"]),
             "lead": config.get("lead", ""), "stays": stay_lines(days, places, bookings), "credits": credits,
             "basemap": bool(page["map"] and page["map"]["image"])}
    template = (files(__package__) / "template.html").read_text(encoding="utf-8")
    # 字型只含頁面上的字：從排好的內容（照片除外）和範本收集
    text = re.sub(r"<[^>]+>", "", json.dumps({k: v for k, v in page.items() if k not in ("photos", "cover")} | {"map": [
        s["name"] + s["day"] for s in (page["map"] or {}).get("spots", [])]}, ensure_ascii=False)) + re.sub(r"[\x00-\x7f]", "", template)
    slots = {"<!--TITLE-->": html.escape(title), "/*FONTS*/": font_css(html.unescape(text)), "/*DATA*/null": script_json(page, compact=True)}
    return re.sub("|".join(map(re.escape, slots)), lambda m: slots[m[0]], template), warnings


def find_browser() -> str | None:
    override = os.environ.get("SEASONINGWAY_BROWSER")
    if override:
        return override
    for name in BROWSERS:
        if found := shutil.which(name):
            return found
    return next((path for path in BROWSER_PATHS if Path(path).is_file()), None)


def run_browser(command: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Problem(f"瀏覽器印不出手冊（{error}）") from None


def browser_error(stderr: str) -> str:
    """瀏覽器當掉時最後幾百字是暫存器的傾印，原因在前面的 FATAL 行。"""
    lines = stderr.strip().splitlines()
    return "\n".join([line for line in lines if "FATAL" in line][:3] or lines[-5:])[:800]


def print_pdf(browser: str, page: Path, pdf: Path, profile: Path) -> dict:
    """印成 PDF，回傳排頁結果（template.html 印在 console 的 JSON）。"""
    command = [browser, "--headless", "--disable-gpu", "--disable-extensions", "--no-first-run", f"--user-data-dir={profile}",
               "--enable-logging=stderr", "--virtual-time-budget=20000", "--no-pdf-header-footer", "--generate-pdf-document-outline",
               f"--print-to-pdf={pdf}"]
    # 以 root 執行，或系統不准一般程式開沙箱（Ubuntu 的 AppArmor、部分容器）時，Chromium 不關沙箱就不啟動。
    # 頁面是自己產生的，也不連網，所以只在這兩種情況關掉
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        command.append("--no-sandbox")
    done = run_browser([*command, page.as_uri()])
    if done.returncode and "No usable sandbox" in done.stderr:
        done = run_browser([*command, "--no-sandbox", page.as_uri()])
    found = re.search(re.escape(READY) + r" (\{.*?\})", done.stderr)
    if done.returncode or not found or not pdf.is_file():
        raise Problem(f"瀏覽器印不出手冊（結束碼 {done.returncode}）：{browser_error(done.stderr)}")
    return json.loads(found[1])


def cmd_booklet(args: argparse.Namespace, root: Path, today: date) -> int:
    trip = load_trip(root, args.slug)
    copy_to = args.copy_to.expanduser().resolve() if args.copy_to else None
    if copy_to and copy_to.is_relative_to(root.resolve()):
        raise Problem("--copy-to 不能指向資料 repo 裡：改用對話能附上檔案的資料夾")
    report = inspect_data(root, today)
    if report.problems:
        print_issues(report.problems, [])
        return 1
    browser = find_browser()
    if browser is None:
        raise Problem("找不到 Chromium、Chrome 或 Edge，印不出 PDF：裝好其中一個，或把執行檔路徑寫進環境變數 SEASONINGWAY_BROWSER；"
                      "都不行就告訴使用者這個環境做不出手冊")
    page, warnings = compose(root, trip)
    out = root / OUT
    if out.is_symlink() or out.is_junction():
        raise Problem(f"{OUT}/ 必須是資料 repo 裡的實際目錄")
    (out / trip.slug).mkdir(parents=True, exist_ok=True)
    name = f"{trip.slug}-booklet.pdf"
    with TemporaryDirectory(prefix=".booklet-", dir=out) as directory:
        stage = Path(directory)
        (stage / "page.html").write_text(page, encoding="utf-8", newline="\n")
        result = print_pdf(browser, stage / "page.html", stage / name, stage / "profile")
        replace_paths(stage, {stage / name: out / trip.slug / name})
    pdf = out / trip.slug / name
    print(f"已產生 {OUT}/{trip.slug}/{name}：{result['sheets']} 張（{result['pages']} 頁），{size_text(pdf.stat().st_size)}")
    if copy_to:
        copy_to.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pdf, copy_to / name)
        print(f"另存一份在 {copy_to / name}，附給使用者用這份")
    if result["blank"]:
        warnings.append(f"有 {result['blank']} 欄因為照片不夠而留白：在 booklet/config.json 替那幾天加照片")
    if result["unused"]:
        warnings.append(f"有 {result['unused']} 張照片放不下，沒有用上")
    if result["overflow"]:
        warnings.append(f"有 {result['overflow']} 段文字超出頁面：縮短 booklet/config.json 的短文，或把紀錄裡過長的一項拆開")
    print_issues([], warnings)
    return 0
