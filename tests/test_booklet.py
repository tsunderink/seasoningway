"""booklet：旅行手冊的輸入檢查、留空檢查、排頁與輸出。"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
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
