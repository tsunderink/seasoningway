"""photos：把地圖頁的照片縮成 WebP。"""
import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from fixture_project import seed_project
from seasoningway import cli, photos

HAS_PIL = importlib.util.find_spec("PIL") is not None
SLUG = "2099-01-test"


def image(width: int, height: int, fmt: str) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height), (200, 120, 40)).save(out, fmt)
    return out.getvalue()


class PhotosTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.today = date(2098, 11, 1)
        seed_project(self.root)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["new", SLUG, "--currency", "TWD"], root=self.root, today=self.today), 0)
        self.map = self.root / "trips" / SLUG / "map"
        (self.map / "photos").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def run_photos(self) -> str:
        with contextlib.redirect_stdout(io.StringIO()) as out, mock.patch.object(photos, "prepare_pillow"):
            self.assertEqual(cli.main(["photos", SLUG], root=self.root, today=self.today), 0)
        return out.getvalue()

    def refused(self, message: str) -> None:
        with mock.patch.object(photos, "prepare_pillow"), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["photos", SLUG], root=self.root, today=self.today), 1)
        self.assertIn(message, err.getvalue())

    def write_list(self, entries: dict) -> None:
        (self.map / "photos.json").write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")

    def test_needs_shrinking(self):
        self.assertTrue(photos.needs_shrinking("photos/a.jpg"))
        self.assertFalse(photos.needs_shrinking("photos/a.WEBP"))

    @unittest.skipUnless(HAS_PIL, "沒有 Pillow")
    def test_shrinks_to_webp_and_updates_the_list(self):
        from PIL import Image

        (self.map / "photos/big.jpg").write_bytes(image(1200, 800, "JPEG"))
        small = image(400, 300, "WEBP")
        (self.map / "photos/small.webp").write_bytes(small)
        (self.map / "photos/unused.png").write_bytes(b"x")  # photos.json 沒列的檔不動
        self.write_list({"a": {"file": "photos/big.jpg", "license": "CC0"}, "b": {"file": "photos/small.webp"}})
        out = self.run_photos()
        self.assertIn("已把 1 張照片縮成 720 px 寬的 WebP", out)
        listed = json.loads((self.map / "photos.json").read_text(encoding="utf-8"))
        self.assertEqual(listed, {"a": {"file": "photos/big.webp", "license": "CC0"}, "b": {"file": "photos/small.webp"}})
        self.assertEqual(sorted(p.name for p in (self.map / "photos").iterdir()), ["big.webp", "small.webp", "unused.png"])
        with Image.open(self.map / "photos/big.webp") as shrunk:
            self.assertEqual((shrunk.format, shrunk.size), ("WEBP", (720, 480)))
        self.assertEqual((self.map / "photos/small.webp").read_bytes(), small)  # 夠小的 WebP 不重新壓縮
        self.assertEqual(self.run_photos(), "照片都已縮成 WebP，不用再縮\n")

    @unittest.skipUnless(HAS_PIL, "沒有 Pillow")
    def test_places_can_share_a_photo(self):
        (self.map / "photos/x.jpg").write_bytes(image(800, 600, "JPEG"))
        self.write_list({"a": {"file": "photos/x.jpg"}, "b": {"file": "photos/x.jpg"}})
        self.assertIn("已把 1 張照片", self.run_photos())
        listed = json.loads((self.map / "photos.json").read_text(encoding="utf-8"))
        self.assertEqual(listed, {"a": {"file": "photos/x.webp"}, "b": {"file": "photos/x.webp"}})
        self.assertEqual([p.name for p in (self.map / "photos").iterdir()], ["x.webp"])

    @unittest.skipUnless(HAS_PIL, "沒有 Pillow")
    def test_refuses_names_that_collide_after_conversion(self):
        (self.map / "photos/a.jpg").write_bytes(image(10, 10, "JPEG"))
        (self.map / "photos/a.png").write_bytes(image(10, 10, "PNG"))
        self.write_list({"x": {"file": "photos/a.jpg"}, "y": {"file": "photos/a.png"}})
        self.refused("轉成 WebP 後同名")
        self.assertTrue((self.map / "photos/a.jpg").is_file())  # 失敗時不改動任何檔

    @unittest.skipUnless(HAS_PIL, "沒有 Pillow")
    def test_refuses_to_overwrite_an_unlisted_webp(self):
        (self.map / "photos/a.jpg").write_bytes(image(10, 10, "JPEG"))
        (self.map / "photos/a.webp").write_bytes(b"keep")  # photos.json 沒列的同名檔
        self.write_list({"x": {"file": "photos/a.jpg"}})
        self.refused("已有沒列在 photos.json 的 photos/a.webp")
        self.assertEqual((self.map / "photos/a.webp").read_bytes(), b"keep")

    @unittest.skipUnless(HAS_PIL, "沒有 Pillow")
    def test_photos_in_subfolders(self):
        (self.map / "photos/day1").mkdir()
        (self.map / "photos/day1/a.jpg").write_bytes(image(800, 600, "JPEG"))
        self.write_list({"x": {"file": "photos/day1/a.jpg"}})
        self.assertIn("已把 1 張照片", self.run_photos())  # render 接受子資料夾，photos 也要接受，提醒才會消失
        listed = json.loads((self.map / "photos.json").read_text(encoding="utf-8"))
        self.assertEqual(listed, {"x": {"file": "photos/day1/a.webp"}})
        self.assertEqual([p.name for p in (self.map / "photos/day1").iterdir()], ["a.webp"])

    @unittest.skipUnless(HAS_PIL, "沒有 Pillow")
    def test_same_file_under_two_names(self):
        """不分大小寫的檔案系統上 A.jpg 和 a.jpg 是同一個檔：以檔案系統的編號認，只縮一次（這裡用硬連結模擬）。"""
        (self.map / "photos/A.jpg").write_bytes(image(800, 600, "JPEG"))
        (self.map / "photos/a.jpg").hardlink_to(self.map / "photos/A.jpg")
        self.write_list({"x": {"file": "photos/A.jpg"}, "y": {"file": "photos/a.jpg"}})
        self.assertIn("已把 1 張照片", self.run_photos())
        listed = json.loads((self.map / "photos.json").read_text(encoding="utf-8"))
        self.assertEqual(listed, {"x": {"file": "photos/A.webp"}, "y": {"file": "photos/A.webp"}})

    @unittest.skipUnless(HAS_PIL, "沒有 Pillow")
    def test_file_systems_without_inode_numbers(self):
        """部分網路磁碟的檔案編號都是 0：不能把不同的照片當成同一張。"""
        for name, size in (("a", 800), ("b", 900)):
            (self.map / f"photos/{name}.jpg").write_bytes(image(size, 600, "JPEG"))
        self.write_list({"x": {"file": "photos/a.jpg"}, "y": {"file": "photos/b.jpg"}, "z": {"file": "photos/b.jpg"}})
        real = Path.stat

        def stat(path, **kwargs):
            st = real(path, **kwargs)
            return os.stat_result((st[0], 0, *st[2:])) if path.suffix == ".jpg" else st
        with mock.patch.object(Path, "stat", stat):
            self.assertIn("已把 2 張照片", self.run_photos())
        listed = json.loads((self.map / "photos.json").read_text(encoding="utf-8"))
        self.assertEqual([listed[k]["file"] for k in "xyz"], ["photos/a.webp", "photos/b.webp", "photos/b.webp"])

    @unittest.skipUnless(HAS_PIL, "沒有 Pillow")
    def test_decompression_bomb_is_unreadable(self):
        from PIL import Image

        (self.map / "photos/a.png").write_bytes(image(100, 100, "PNG"))
        self.write_list({"x": {"file": "photos/a.png"}})
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 10):
            self.refused("讀不到")

    def test_rejects_paths_outside_the_photos_folder(self):
        self.write_list({"x": {"file": "../secret.jpg"}})
        self.refused("要指向 photos/ 裡的檔案")

    def test_trip_without_photos(self):
        (self.map / "photos").rmdir()
        self.refused("沒有照片")


if __name__ == "__main__":
    unittest.main()
