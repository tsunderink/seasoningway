"""booklet：旅行手冊的輸入檢查、留空檢查、排頁與輸出。"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from seasoningway import cli
from seasoningway.booklet import build
from seasoningway.common import Problem

SLUG = "2099-01-example-city"
THEME = {"title": "範例市冬天手冊", "footer": "範例市冬天", "badge": ["冬天", "的散步"], "season": "winter", "map_page": 2,
         "keep": ["老街", "範例寺", "河堤步道", "紅磚拱橋"]}
HAS_TOOLS = all(importlib.util.find_spec(module) for module in build.PYTHON)


KIT_TEST = """
import io, json, sys, types, urllib.error
sys.path.insert(0, sys.argv[1])
import watercolor; watercolor.draw_all()
import detail, fonts, maps, parts
from PIL import Image

# 手機直拍的照片照 EXIF 轉正
photos = parts.BOOK / "photos"; photos.mkdir()
exif = Image.Exif(); exif[274] = 6
Image.new("RGB", (80, 40)).save(photos / "phone.jpg", exif=exif)
assert parts.open_photo("phone").size == (40, 80)

# 車程：只認得指引寫的兩種寫法，別種交通的時間不算
def drive(text):
    (parts.TRIP / "itinerary.json").write_text(json.dumps({"days": [{"date": "2099-01-15", "travel": text}]}), encoding="utf-8")
    return maps.drive_text("2099-01-15")
for text, want in {
    "開車 120 km，約 3 小時 40 分": "開 120 km，約 3 小時 40 分",
    "49 km、0.7 小時、13:00": "開 49 km，約 0.7 小時",
    "開車 49 km，約 40–45 分鐘，渡輪 20 分鐘": "開 49 km，約 40–45 分鐘",
    "49 km，約 45 分鐘，渡輪 1 小時": "開 49 km，約 45 分鐘",
    "49 km，約 45 分鐘到 1 小時": "開 49 km，約 45 分鐘到 1 小時",
    "120 km（車程：1 小時–1 小時 30 分）": "開 120 km，約 1 小時–1 小時 30 分",
    "49 km，全程約 45 分鐘": "開 49 km，約 45 分鐘",
    "49 km，約 1 小時 30 分到山上": "開 49 km",
    "49 km，約 1 小時半": "開 49 km，約 1 小時半",
    "49 km，約 1 小時又 30 分鐘": "開 49 km",
    "49 km，約 45 分鐘 - 20 分鐘渡輪": "開 49 km",
    "全天開車：49–60 km，約 45 分鐘 ⚠️ 積雪": "開 49–60 km，約 45 分鐘",
    "巴士約 45 分鐘（[時刻表](https://example.com/c1)）": "約 45 分鐘",
    "巴士約 1 小時多": "",
    "全程約 3 km，約 45 分鐘（步行）": "",
    "約 3 km，約 45 分鐘（步行）": "",
    "49 km，約 45 分鐘（步行 5 分鐘另計）": "開 49 km，約 45 分鐘",
    "3 km 步行": "",
    "49 km，約 45 分鐘/渡輪 20 分鐘": "開 49 km，約 45 分鐘",
    "49 km，約 45 分鐘 [路線](https://example.com/a)": "開 49 km，約 45 分鐘",
    "49 km，約 45 分鐘，步行 5 分鐘": "開 49 km，約 45 分鐘",
    "49 km，約 45 分鐘–18:00": "開 49 km",
    "120 km，渡輪 1 小時": "開 120 km",
    "開車 120 km，渡輪 45 分鐘，步行 1 km，約 15 分鐘": "開 120 km",
    "步行 1 km，約 15 分鐘，開車 120 km，約 2 小時": "",
    "巴士約 45 分鐘": "約 45 分鐘",
    "巴士 1–2 小時": "約 1–2 小時",
    "搭 09:10 - 40 分鐘": "",
    "巴士 45 分鐘，再走 5 分鐘": "",
    "巴士 1 小時，再走 5 分鐘": "",
    "": "",
}.items():
    assert drive(text) == want, (text, drive(text))

# 補字的字型：沒有這些字（400）就略過，連不上要停下來
def font(code):
    def face(family, weight, chars, source=None):
        if source and source.startswith("Noto"):
            raise urllib.error.HTTPError("u", 400, "", {}, None) if code == 400 else TimeoutError("逾時")
        return "x"
    fonts.font_face = face
    return fonts.font_css("한")
assert font(400)
try: font(0)
except SystemExit: pass
else: raise AssertionError("逾時沒有停下來")

# 市區範圍的地圖：圖磚放大幾百倍時只展開看得到的部分
tile = io.BytesIO(); Image.new("RGBA", (256, 256), (0, 0, 0, 120)).save(tile, "WEBP")
base = types.SimpleNamespace(sets={"w": [3, 6], "h": [5, 9]}, raw=lambda k: tile.getvalue(), dec=lambda k: {},
                             tiles=lambda name, z: [(2 ** z // 2, 2 ** z // 2, "k")] if name == "h" else [])
k = 3e6
sizes, resize = [], Image.Image.resize
Image.Image.resize = lambda self, size, *a, **kw: (sizes.append(size), resize(self, size, *a, **kw))[1]
hill = detail.raster(base, (k, k, 100 - k * .5001, 60 - k * .5001), detail.Warp([(1, 1)], [(1, 1)]), 200, 120)[2]
assert hill.getpixel((400, 240)) == 120 and max(max(q) for q in sizes) < 2000, sizes
"""


def required() -> bool:
    return os.environ.get("SEASONINGWAY_BROWSER_TEST") == "require"


def load_kit(name: str):
    """kit 的模組平常在另一個行程載入；不依賴旅程的才能在測試裡直接載入。"""
    spec = importlib.util.spec_from_file_location(f"booklet_kit_{name}", build.KIT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(HAS_TOOLS, "沒有做手冊的 Python 套件（用到時才裝）")
class GapTest(unittest.TestCase):
    def page(self, *boxes) -> "Image":
        from PIL import Image, ImageDraw

        image = Image.new("RGB", (740, 1000), "#fcfcfa")
        draw = ImageDraw.Draw(image)
        for y in range(0, 1000, 6):  # 一條條的線代表排滿的字
            draw.line((0, y, 740, y), fill="#222", width=2)
        for x, y, w, h in boxes:
            draw.rectangle((x, y, x + w - 1, y + h - 1), fill="#fcfcfa")
        return image

    def test_finds_holes(self):
        gaps = load_kit("gaps")
        find = lambda *boxes: gaps.rectangles(gaps.blank_cells(self.page(*boxes), 1))
        self.assertEqual(find(), [])
        x, y, w, h = find((200, 400, 160, 80))[0]
        self.assertTrue(abs(x - 200) <= 8 and abs(y - 400) <= 8 and abs(w - 160) <= 8 and abs(h - 80) <= 8, (x, y, w, h))
        self.assertEqual(find((200, 400, 600, 20)), [])  # 段落之間的間隔
        self.assertEqual(find((0, 965, 740, 35)), [])  # 頁尾的留白
        self.assertEqual(len(find((40, 100, 160, 80), (400, 600, 200, 100))), 2)


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "data"
        shutil.copytree(Path(__file__).parent / "fixtures/demo", self.root)
        self.trip = self.root / "trips" / SLUG

    def booklet(self, page: str = "def page():\n    return ''\n", **theme) -> None:
        pages = self.trip / "booklet/pages"
        pages.mkdir(parents=True, exist_ok=True)
        (pages / "p01.py").write_text(page, encoding="utf-8")
        (self.trip / "booklet/theme.json").write_text(json.dumps({**THEME, **theme}, ensure_ascii=False), encoding="utf-8")

    def run_cli(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(list(argv), root=self.root, today=date(2098, 11, 15))
        return code, out.getvalue()

    def test_refusals(self):
        code, out = self.run_cli("booklet", SLUG)
        self.assertEqual(code, 1)
        self.assertIn("guide booklet", out)
        code, out = self.run_cli("booklet", SLUG, "--copy-to", str(self.root / "x"))
        self.assertEqual(code, 1)
        self.assertIn("資料 repo 裡", out)
        self.booklet()
        with mock.patch.object(build, "find_browser", return_value=None):
            code, out = self.run_cli("booklet", SLUG)
        self.assertEqual(code, 1)
        self.assertIn("SEASONINGWAY_BROWSER", out)
        (self.trip / "booklet/theme.json").write_text('{"title": "x"}', encoding="utf-8")
        self.assertIn("缺少 footer、badge、season", self.run_cli("booklet", SLUG)[1])
        (self.trip / "booklet/theme.json").write_text("[", encoding="utf-8")
        self.assertIn("theme.json 讀不到", self.run_cli("booklet", SLUG)[1])
        self.booklet()
        (self.trip / "booklet/credits.json").write_text("[]", encoding="utf-8")
        self.assertIn("credits.json 的最外層應為物件", self.run_cli("booklet", SLUG)[1])
        self.assertFalse((self.root / "out").exists())

    def test_page_files_need_no_readme(self):
        self.booklet()
        self.assertNotIn("p01.py", self.run_cli("check")[1])

    def test_failure_keeps_previous_booklet(self):
        self.booklet()
        old = self.root / "out" / SLUG / "booklet/old.pdf"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"old")
        with mock.patch.object(build, "find_browser", return_value="x"), mock.patch.object(build, "prepare_tools"), \
                mock.patch.object(build, "compose", side_effect=Problem("壞了")):
            self.assertEqual(self.run_cli("booklet", SLUG)[0], 1)
        self.assertEqual([p.name for p in (self.root / "out").rglob("*") if p.is_file()], ["old.pdf"])

    def test_check_failure_is_not_a_pass(self):
        """檢查程式自己壞掉時不能當成沒有問題。"""
        with mock.patch.object(build, "node_env", return_value={}), mock.patch.object(build.shutil, "which", return_value=sys.executable), \
                self.assertRaisesRegex(Problem, "check.js 執行失敗"):
            build.layout_checks(self.root, "x")

    @unittest.skipUnless(HAS_TOOLS or required(), "沒有做手冊的 Python 套件（用到時才裝）")
    def test_kit(self):
        """kit 的元件載入時就讀旅程，所以在另一個行程測。"""
        self.booklet()
        script = Path(self.tmp.name) / "kit_test.py"
        script.write_text(KIT_TEST, encoding="utf-8")
        done = subprocess.run([sys.executable, "-P", "-B", str(script), str(build.KIT)], capture_output=True, text=True, encoding="utf-8",
                              env={**os.environ, "BOOKLET_TRIP": str(self.trip), "BOOKLET_OUT": self.tmp.name, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])

    def test_layout_checks_cover_every_page(self):
        """字跨過邊、建議的斷行：每一頁都要查到，不只視窗裡看得到的前幾頁。"""
        browser = build.find_browser()
        if browser is None or build.node_env() is None:
            self.assertFalse(required(), "沒有瀏覽器或 Playwright")
            self.skipTest("沒有瀏覽器或 Playwright")
        page = ('<div class="pg" style="position:relative;width:740px;height:1000px"><div class="box" style="position:absolute;left:0;top:0;'
                'width:100px;height:40px;background:rgb(255, 0, 0)"></div><p class="ti" style="position:absolute;left:92px;top:8px;width:60px;'
                'font:16px/20px sans-serif">跨過邊的字要列出來</p></div>')
        (self.root / "page.html").write_text("<!DOCTYPE html><meta charset=utf-8><style>*{margin:0}</style>" + page * 5, encoding="utf-8")
        _, text = build.layout_checks(self.root, browser)
        edges, lines = text.split("# edge.js")[1].split("# lines.js")
        self.assertEqual([n for n in range(1, 6) if f"P{n} " in edges], [1, 2, 3, 4, 5])
        self.assertEqual(lines.count("ti: "), 5)

    @unittest.skipUnless(HAS_TOOLS or required(), "沒有做手冊的 Python 套件（用到時才裝）")
    def test_reports_kana_and_missing_credits(self):
        """直排標題每個字各有一層標籤，假名照樣要找到；出處不完整要說，作者名稱的符號要跳脫。"""
        if build.find_browser() is None:
            self.assertFalse(required(), "找不到瀏覽器")
            self.skipTest("找不到瀏覽器")
        from PIL import Image

        self.booklet("from parts import *\ndef page(): return capsule(20,20,60,210,'<b>さく</b>らの')+ph('a',100,0,200,100)+ph('b',300,0,200,100)")
        photos = self.trip / "booklet/photos"
        photos.mkdir()
        for name in "ab":
            Image.new("RGB", (40, 20), "#446688").save(photos / f"{name}.jpg")
        (self.trip / "booklet/credits.json").write_text(json.dumps({"a": {"author": "甲<b>&"}, "b": {"author": "乙<b>&", "license": "CC0"}}), encoding="utf-8")
        code, out = self.run_cli("booklet", SLUG)
        self.assertEqual(code, 0, out)
        self.assertRegex(out, "必修 頁面上還有日文假名.*さくらの")
        self.assertRegex(out, "缺作者或授權.*：a\\n")
        page = (self.root / "out" / SLUG / "booklet/page.html").read_text(encoding="utf-8")
        self.assertIn("乙&lt;b&gt;&amp;", page)

    @unittest.skipUnless(HAS_TOOLS or required(), "沒有做手冊的 Python 套件（用到時才裝）")
    def test_example_page(self):
        """示範頁實際用 Chromium 印一次：沒有必修、沒有留空。字型要從 Google Fonts 下載。"""
        if build.find_browser() is None:
            if required():
                self.fail("找不到瀏覽器")
            self.skipTest("找不到瀏覽器")
        from PIL import Image

        self.booklet((build.KIT / "example.py").read_text(encoding="utf-8"))
        photos = self.trip / "booklet/photos"
        photos.mkdir()
        names = ("hero", "lantern", "river", "bridge", "temple", "sweets")
        for i, name in enumerate(names):
            Image.effect_noise((1200, 800), 60 + i).convert("RGB").save(photos / f"{name}.jpg")
        (self.trip / "booklet/credits.json").write_text(json.dumps(
            {name: {"author": "範例作者", "license": "CC0"} for name in names}, ensure_ascii=False), encoding="utf-8")
        copied = Path(self.tmp.name) / "copy"
        code, out = self.run_cli("booklet", SLUG, "--copy-to", str(copied))
        self.assertEqual(code, 0, out)
        self.assertNotIn("缺作者或授權", out)
        self.assertNotIn("留空", out)
        self.assertNotIn("地圖「", "".join(line for line in out.splitlines() if line.startswith("必修")))
        target = self.root / "out" / SLUG / "booklet"
        self.assertTrue((target / f"{SLUG}-booklet.pdf").read_bytes().startswith(b"%PDF"))
        self.assertEqual({p.name for p in copied.iterdir()}, {f"{SLUG}-booklet.pdf", f"{SLUG}-booklet-phone.pdf"})
        self.assertEqual({p.name for p in target.iterdir() if p.suffix == ".html"}, {"page.html"})
        self.assertEqual([p for p in self.trip.rglob("__pycache__")], [])
        if build.node_env() is None:
            self.assertFalse(required(), "沒有 Playwright")
        else:
            self.assertIn("必修（有一項就不能交）：0", out)
            self.assertTrue((target / "checks.txt").is_file())


if __name__ == "__main__":
    unittest.main()
