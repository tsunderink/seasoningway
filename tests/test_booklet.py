"""booklet：旅行手冊的內容、照片與輸出。"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from seasoningway import cli
from seasoningway.booklet import basemap, build
from seasoningway.common import Problem

HAS_PIL = importlib.util.find_spec("PIL") is not None
HAS_TILES = importlib.util.find_spec("mapbox_vector_tile") is not None
SLUG = "2099-01-example-city"
SCHEMA = "https://raw.githubusercontent.com/tsunderink/seasoningway/main/src/seasoningway/schemas/booklet.schema.json"
PLACE = {"id": "temple", "name": "範例寺（本堂）", "location": {"lat": 30.0, "lon": 140.0}}


def photo(path: Path, size: tuple[int, int], color=(200, 210, 220)) -> None:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


class TextTest(unittest.TestCase):
    def test_links_and_escaping(self):
        self.assertEqual(build.md("[官網](https://example.com/?a=1&b=2) <b>"),
                         '<a href="https://example.com/?a=1&amp;b=2">官網</a> &lt;b&gt;')
        self.assertEqual(build.md("飯店 A（[住宿候選](research/lodging.md)），見 [筆記](research/a.md)"), "飯店 A，見 筆記")
        self.assertNotIn("<a", build.md("[x](javascript:alert)"))

    def test_dates(self):
        self.assertEqual(build.span_text("2099-01-30", "2099-02-02"), "1 月 30 日至 2 月 2 日")
        self.assertEqual(build.day_text("2099-01-15"), "1/15（四）")
        self.assertEqual([build.numeral(n) for n in (1, 10, 11, 20, 31)], ["一", "十", "十一", "二十", "三十一"])

    def test_day_falls_back_to_records(self):
        day = {"date": "2099-01-15", "plan": "看雪", "places": ["temple"]}
        title = build.day_blocks(1, day, {}, {"temple": PLACE}, [], None)[0]
        self.assertIn("</span>範例寺</h2><p>看雪</p>", title)
        title = build.day_blocks(1, {"date": "2099-01-15", "plan": "看雪"}, {}, {}, [], None)[0]
        self.assertIn("</span>看雪</h2>", title)
        self.assertNotIn("<p>看雪", title)
        title = build.day_blocks(1, day, {"title": "雪", "text": "a<b"}, {"temple": PLACE}, [], None)[0]
        self.assertIn("</span>雪</h2><p>a&lt;b</p>", title)

    def test_day_rows(self):
        place = PLACE | {"facts": [{"label": "營業", "value": "9:00–17:00"}, {"label": "停車", "value": "免費"},
                                   {"label": "費用", "items": [{"name": "大人", "value": "¥500"}]}], "season": {"notes": ["路滑"]}}
        hotel = {"id": "inn", "name": "範例旅館", "lodging": {"area": "範例"}, "facts": [{"label": "入住", "value": "15:00"}],
                 "contact": {"address": "範例町 1"}}
        day = {"date": "2099-01-15", "travel": "巴士", "places": ["temple"], "stay_place": "inn"}
        bookings = [{"id": "a", "item": "體驗", "date": "2099-01-15", "status": "待訂", "when": "12 月底前"},
                    {"id": "b", "item": "旅館", "date": "2099-01-15", "status": "已訂", "place": "inn"},
                    {"id": "c", "item": "別天", "date": "2099-01-16", "status": "已訂"}]
        both = {"temple": place, "inn": hotel}
        rows = build.day_blocks(1, day, {}, both, bookings, None)[1:]
        self.assertEqual([row[8:10] for row in rows], ["交通", "時間", "費用", "注意", "預訂", "住宿"])
        self.assertIn("<dd>9:00–17:00</dd>", rows[1])  # 只有一個地點時不寫名稱
        self.assertIn('體驗，<b class="no">還沒訂</b>，12 月底前', rows[4])
        self.assertIn("<b>範例旅館</b>，入住 15:00，範例町 1", rows[5])
        self.assertIn("續住範例旅館", build.day_blocks(2, day, {}, both, [], "inn")[-1])
        two = build.day_blocks(1, day | {"places": ["temple", "inn"]}, {}, both, [], None)
        self.assertIn("範例寺 9:00–17:00", "".join(two))

    def test_stays(self):
        days = [{"date": "2099-01-15", "stay_place": "inn"}, {"date": "2099-01-16", "stay_place": "inn"}, {"date": "2099-01-17", "stay": "夜車"}]
        bookings = [{"id": "b", "item": "旅館", "date": "2099-01-15", "status": "已訂", "place": "inn", "cancel_by": "2099-01-10"},
                    {"id": "a", "item": "體驗", "status": "待訂"}, {"id": "d", "item": "租車", "status": "已訂"}]
        self.assertEqual(build.stay_lines(days, {"inn": {"name": "範例旅館"}}, bookings), [
            "1/15（四）起 2 晚，範例旅館，<b>已訂</b>，1/10（六）前可免費取消。",
            "1/17（六）起 1 晚，夜車。",
            '體驗，<b class="no">還沒訂</b>。'])


class MapTest(unittest.TestCase):
    def test_frame_keeps_every_point_inside(self):
        points = [basemap.mercator(lon, lat) for lon, lat in ((140, 30), (140.2, 30.1), (140.1, 30.5))]
        left, top, k = basemap.frame(points, 300, 200, 30)
        for x, y in points:
            self.assertTrue(30 - 1e-6 <= (x - left) * k <= 270 + 1e-6 and 30 - 1e-6 <= (y - top) * k <= 170 + 1e-6)
        _, _, k = basemap.frame(points[:1], 300, 200, 30)
        self.assertAlmostEqual(300 / k * 40075, 8)  # 只有一個點時約 8 公里寬

    def test_no_basemap(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(basemap.draw(Path(directory), (0, 0, 1000), 300, 200))

    @unittest.skipUnless(HAS_PIL and HAS_TILES, "沒有 Pillow 或 mapbox-vector-tile（做手冊時才裝）")
    def test_draws_coarse_tile_without_huge_image(self):
        """外圍圖磚放大幾百倍時只畫看得到的部分：整張展開會用掉幾 GB 記憶體。"""
        import gzip

        import mapbox_vector_tile
        from PIL import Image

        square = "POLYGON((0 0, 4096 0, 4096 4096, 0 4096, 0 0))"
        tile = gzip.compress(mapbox_vector_tile.encode([{"name": "earth", "features": [{"geometry": square, "properties": {"kind": "earth"}}]}]))
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "data.bin").write_bytes(tile)
            (base / "tiles.json").write_text(json.dumps({"format": "vector", "sets": {"w": [0, 0]}, "index": {"w/0/0/0": [0, len(tile)]}}))
            sizes, new = [], Image.new
            with mock.patch.object(Image, "new", side_effect=lambda mode, size, *a: (sizes.append(size), new(mode, size, *a))[1]):
                data = basemap.draw(base, (.5, .4, 300 / .0002), 300, 200)
        self.assertLessEqual(max(w * h for w, h in sizes), 900 * 600)
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(image.size, (900, 600))
            self.assertLess(max(abs(a - b) for a, b in zip(image.getpixel((450, 300)), basemap.PAPER)), 4)


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "data"
        shutil.copytree(Path(__file__).parent / "fixtures/demo", self.root)
        self.trip = self.root / "trips" / SLUG

    def config(self, **data) -> None:
        path = self.trip / "booklet/config.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"$schema": SCHEMA, **data}, ensure_ascii=False), encoding="utf-8")

    def run_cli(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(list(argv), root=self.root, today=date(2098, 11, 15))
        return code, out.getvalue()

    def test_config_is_checked(self):
        self.config(title="範例", days={"2099-01-16": {"title": "老街"}})
        self.assertEqual(self.run_cli("check")[0], 0)
        self.config(days={"2099-01-25": {"title": "老街"}})
        code, out = self.run_cli("check")
        self.assertEqual(code, 1)
        self.assertIn("days.2099-01-25：itinerary.json 沒有這一天", out)
        self.config(cover={"file": "booklet/photos/none.jpg"})
        self.assertEqual(self.run_cli("check")[0], 1)
        self.config(cover={"file": "../other/photo.jpg"})
        self.assertEqual(self.run_cli("booklet", SLUG)[0], 1)
        self.assertFalse((self.root / "out").exists())

    def test_refusals(self):
        code, out = self.run_cli("booklet", SLUG, "--copy-to", str(self.root / "x"))
        self.assertEqual(code, 1)
        self.assertIn("資料 repo 裡", out)
        with mock.patch.object(build, "find_browser", return_value=None):
            code, out = self.run_cli("booklet", SLUG)
        self.assertEqual(code, 1)
        self.assertIn("SEASONINGWAY_BROWSER", out)

    @unittest.skipIf(os.name == "nt", "假的瀏覽器是 shell 腳本")
    def test_retries_without_sandbox(self):
        browser = Path(self.tmp.name) / "browser"
        browser.write_text("""#!/bin/sh
case "$*" in *--no-sandbox*) ;; *) echo "[1:FATAL:zygote.cc] No usable sandbox!" >&2; echo "r14: 0" >&2; exit 134;; esac
for a in "$@"; do case "$a" in --print-to-pdf=*) echo %PDF > "${a#--print-to-pdf=}";; esac; done
echo 'seasoningway-booklet {"sheets": 1}' >&2
""", encoding="utf-8")
        browser.chmod(0o755)
        folder = Path(self.tmp.name)
        with mock.patch.object(os, "geteuid", return_value=1000):
            self.assertEqual(build.print_pdf(str(browser), folder / "page.html", folder / "a.pdf", folder / "profile"), {"sheets": 1})
        self.assertIn("No usable sandbox", build.browser_error("[1:FATAL:zygote.cc] No usable sandbox!\n" + "r14: 0\n" * 9))

    def test_failed_print_leaves_nothing(self):
        with mock.patch.object(build, "find_browser", return_value="/bin/false"), \
                mock.patch.object(build, "compose", return_value=("<p>", [])):
            self.assertEqual(self.run_cli("booklet", SLUG)[0], 1)
        self.assertEqual([p for p in (self.root / "out").rglob("*") if p.is_file()], [])

    @unittest.skipUnless(HAS_PIL, "沒有 Pillow（做手冊時才裝）")
    def test_photo_becomes_small_jpeg(self):
        photo(self.trip / "booklet/photos/a.webp", (3000, 1500), (20, 20, 20))
        trip = build.load_trip(self.root, SLUG)
        loaded = build.load_photo(trip, {"file": "booklet/photos/a.webp", "focus": [0, 1]}, 1100)
        self.assertTrue(loaded["src"].startswith("data:image/jpeg;base64,"))
        self.assertEqual((loaded["ratio"], loaded["width"], loaded["dark"], loaded["busy"], loaded["x"], loaded["y"]), (2, 3000, True, False, 0, 1))
        (self.trip / "booklet/photos/bad.jpg").write_bytes(b"x")
        with self.assertRaisesRegex(Problem, "讀不到照片"):
            build.load_photo(trip, {"file": "booklet/photos/bad.jpg"}, 1100)

    @unittest.skipUnless(HAS_PIL, "沒有 Pillow（做手冊時才裝）")
    def test_map_photos_stand_in(self):
        photo(self.trip / "map/photos/old-town.webp", (720, 480))
        (self.trip / "map/photos.json").write_text('{"old-town": {"file": "photos/old-town.webp", "credit": "老街（CC0）"}}', encoding="utf-8")
        with mock.patch.object(build, "font_css", return_value=""):
            page, warnings = build.compose(self.root, build.load_trip(self.root, SLUG))
        self.assertIn('"credits":["老街（CC0）"]', page)
        self.assertIn("封面照片只有 720 px 寬", warnings[0])
        (self.trip / "map/photos.json").write_text("[", encoding="utf-8")
        with self.assertRaisesRegex(Problem, "photos.json 讀不到"):
            build.map_photos(build.load_trip(self.root, SLUG))

    @unittest.skipUnless(HAS_PIL, "沒有 Pillow（做手冊時才裝）")
    def test_prints_pdf(self):
        """實際用 Chromium 排頁：頁數、照片用完、沒有超出頁面。CI 設 SEASONINGWAY_BROWSER_TEST=require，缺瀏覽器就算失敗。"""
        if build.find_browser() is None:
            if os.environ.get("SEASONINGWAY_BROWSER_TEST") == "require":
                self.fail("找不到瀏覽器")
            self.skipTest("找不到瀏覽器")
        for name in "abcd":
            photo(self.trip / f"booklet/photos/{name}.jpg", (1600, 1200))
        shot = lambda name: {"file": f"booklet/photos/{name}.jpg", "credit": f"照片 {name}（CC0）"}
        self.config(title="範例市", lead="</script><b>雪</b>", cover=shot("a"), days={
            "2099-01-15": {"photos": [shot("b")]}, "2099-01-16": {"photos": [shot("c")]}, "2099-01-17": {"photos": [shot("d")]}})
        copied = Path(self.tmp.name) / "copy"
        with mock.patch.object(build, "font_css", return_value=""):
            code, out = self.run_cli("booklet", SLUG, "--copy-to", str(copied))
        self.assertEqual(code, 0, out)
        self.assertIn("1 張（2 頁）", out)
        self.assertNotRegex(out, "留白|放不下|超出")
        pdf = self.root / "out" / SLUG / f"{SLUG}-booklet.pdf"
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))
        self.assertEqual((copied / pdf.name).read_bytes(), pdf.read_bytes())
        self.assertEqual([p.name for p in (self.root / "out").iterdir()], [SLUG])


class FontTest(unittest.TestCase):
    def test_only_needed_characters(self):
        asked = []

        def download(url: str) -> bytes:
            asked.append(build.urllib.parse.unquote_plus(url))
            return b"src: url(https://fonts.gstatic.com/x.ttf)" if "googleapis" in url else b"font"

        with mock.patch.object(build, "download", side_effect=download):
            css = build.font_css("雪 歩 한")
        sheets = [url for url in asked if "googleapis" in url]
        self.assertEqual(len(sheets), 12)  # 四種粗細，各有繁中、日文、韓文
        self.assertTrue(all("text=歩" in url for url in sheets if " JP" in url))
        self.assertIn("U+96EA", css)

    def test_offline(self):
        with mock.patch.object(build, "download", side_effect=OSError("連不上")), self.assertRaisesRegex(Problem, "fonts.googleapis.com"):
            build.font_css("雪")


if __name__ == "__main__":
    unittest.main()
