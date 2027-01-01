"""地圖資料、模板與瀏覽器測試。"""
import base64
import contextlib
import importlib.util
import doctest
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock
from datetime import date
from importlib.resources import as_file, files
from pathlib import Path

from fixture_project import make_symlink, seed_project
from seasoningway import checks, cli, common, records
from seasoningway import render as render_cmd
from seasoningway.tripmap import basemap_tiles, plan_drive, render, roads
from seasoningway.tripmap.data import MapTrip, drive_warnings, links, map_query, page_data, visit_text

CONFIG = {
    "title": "測試地圖 /*__DATA__*/null", "short_title": "測試", "storage_prefix": "test", "home": "station",
    "categories": [{"id": "sight", "glyph": "景", "name": "景點"}, {"id": "base", "glyph": "住", "name": "住宿"}],
    "season": {"label": "1 月", "tiers": {str(i): f"第 {i} 級" for i in range(1, 6)}},
    "ratings": [{"site": "b-site", "name": "B"}, {"site": "a-site", "name": "A", "missing": "沒有 A 的分數"}],
    "search": {"region_replace": [["縣", "県"]]},
    "drive": {"max_hours": 4},
    "basemap": {"wide": [7, 0, 1, 0, 1], "fine": [8, 0, 1, 0, 1],
                "credits": [{"what": "鐵路", "source": "測試<資料>", "url": "https://example.com/rail"}]},
}


# 一張向量圖磚（gzip 的 MVT）：整張陸地、中間一條高速公路。在 135°E、35°N 那張第 8 級圖磚（224, 101）
MVT = base64.b64decode("H4sIAAAAAAAC/5NS5GJNTSwqyRASlmBW4udkaHCQYvhv3+DAAGTxazQoVDBJ6XOxFuUnphQLCQgxMTBIMClxAJUpcAHVSLFkZ+alKHFysWdkpmeUJ1aCNQAA8JihslQAAAA=")
TILES = {"format": "vector", "source": "Protomaps 20990101", "date": "2099-01-01", "wide": [129.375, 31.952162, 140.625, 40.979898],
         "fine": [133.59375, 33.724340, 136.40625, 36.031332], "sets": {"f": [8, 8], "h": [8, 8]}, "preview": [134.9, 34.9, 135.1, 35.1]}
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")  # 1×1 的 PNG
INJECTED = "摘要 A&B </script><script>document.title='INJECTED'</script> /*__BASE__*/null"  # 抄自網頁的文字不能跳出 <script>、不能被當成佔位符


def place(pid: str, **extra) -> dict:
    p = {"id": pid, "name": f"{pid} 名稱", "region": "測試縣", "location": {"lat": 35.0, "lon": 135.0},
         "categories": ["sight"], "summary": "摘要", "season": {"tier": 3, "why": "理由"},
         "sources": [{"url": "https://example.com/" + pid, "title": "來源"}, {"url": "research/a.md"}], "as_of": "2099-01-10"}
    return {**p, **extra}


class MapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.slug = "2099-01-test"
        self.trip = self.root / "trips" / self.slug
        self.today = date(2098, 11, 1)
        seed_project(self.root)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["new", self.slug, "--currency", "TWD"], root=self.root, today=self.today), 0)
        (self.trip / "places").mkdir()
        (self.trip / "map").mkdir()
        (self.trip / "cache/base").mkdir(parents=True)
        (self.trip / "research" / "a.md").write_text("# a\n", encoding="utf-8")
        (self.trip / "README.md").write_text("---\ntitle: 測試\nstatus: 規劃中\nstart: 2099-01-01\nend: 2099-02-02\n"
                                             "travelers: 2\ncurrency: TWD\n---\n# 測試\n", encoding="utf-8")
        self.write("map/config.json", CONFIG)
        self.write("itinerary.json", {"days": [
            {"date": "2099-01-01"},
            {"date": "2099-01-02", "places": ["temple"], "stay_place": "inn"},
            {"date": "2099-01-03", "stay_place": "inn"},
            {"date": "2099-02-02", "places": ["temple", "station"], "stay_place": "inn"},
        ]})
        self.write("places/station.json", place("station", categories=["base"], season={}, local_name="駅",
                                                contact={"address": "某處 1-1", "phone": "+81-3-0000-0000"}))
        self.write("places/inn.json", place("inn", categories=["base"], season={}, lodging={"area": "測試市"}))
        self.write("places/temple.json", place("temple", local_name="寺【本堂】（東）", summary=INJECTED,
                                               website="https://example.com/visit",
                                               sources=[{"url": "https://example.com/temple", "title": "來源"}, {"url": "research/a.md"},
                                                        {"url": "https://www.example.org/untitled"}, {"url": "https://example.com/a", "title": "評分頁"}], ratings=[
            {"site": "a-site", "score": 4.1, "scale": 5, "url": "https://example.com/a"},
            {"site": "b-site", "score": "3.5–3.6", "scale": 5, "url": "https://example.com/b"},
            {"site": "other", "score": 1, "scale": 5, "url": "https://example.com/o"}],
            visit={"min": 60, "max": 90, "by": "source", "note": "依據", "as_of": "2099-01-10",
                   "sources": [{"url": "https://example.com/visit", "title": "時間", "as_of": "2099-01-12"}]},
            season={"tier": 3, "why": "理由", "notes": ["注意一", "注意二"]}, agent_notes=["查證過程"], facts=[
                {"label": "其他", "value": "值"},
                {"label": "費用", "note": "條件", "source": "出處甲", "items": [
                    {"name": "大人", "value": "¥500"}, {"name": "小孩", "value": "¥200", "note": "備註"}]},
                {"label": "營業", "value": "9:00–17:00"}]))
        self.write("cache/place_ids.json", {"asof": "2099-01-10", "note": "測試", "ids": {"temple": "ChIJ-test"}})
        self.write("bookings.json", {"items": [
            {"id": "inn-late", "item": "inn 第二段", "status": "已訂", "place": "inn", "date": "2099-01-20"},
            {"id": "inn", "item": "inn 兩晚", "status": "已訂", "place": "inn", "date": "2099-01-02", "end_date": "2099-01-04",
             "cancel_by": "2098-12-30", "platform": "[訂房網](https://example.com/book)", "details": [{"label": "房型", "value": "和室"}]},
            {"id": "tour", "item": "temple 夜間參拜", "status": "已訂", "place": "temple", "date": "2099-01-02", "platform": "現場",
             "details": [{"label": "時段", "value": "18:30"}]},
            {"id": "garden", "item": "還沒訂的", "status": "待訂", "place": "station"},
            {"id": "pass", "item": "周遊券", "status": "待訂", "date": "2099-01-01", "book_on": "2098-12-01",
             "when": "2098-12-01 前，開賣日 2098-11-15", "platform": "[售票網](https://example.com/pass)"},
            {"id": "ferry", "item": "渡輪", "status": "待訂", "date": "2099-01-01", "end_date": "2099-01-03", "book_on": "2098-12-05",
             "when": "2098-12-05 開賣"},  # book_on 是開賣日：左欄不寫「前」；跨好幾天，最後一天前都列
            {"id": "dinner", "item": "晚餐預約", "status": "看需要", "date": "2099-01-02", "book_on": "2098-12-20", "when": "2098-12-20 前，假日常客滿"},
            {"id": "skip", "item": "不用了", "status": "不需要"},
            {"id": "flight", "item": "機票", "status": "已訂"}]})

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel: str, data) -> None:
        kind = records.record_kind(f"trips/{self.slug}/{rel}")
        payload = {"$schema": records.schema_url(kind), **data} if kind else data
        (self.trip / rel).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def test_page_data_maps_place_records_to_page_fields(self):
        data = page_data(MapTrip(self.trip))
        spots = {s["id"]: s for s in data["spots"]}
        temple, station = spots["temple"], spots["station"]
        self.assertEqual((temple["local"], temple["region"], temple["tier"], temple["tier_why"]), ("寺【本堂】（東）", "測試縣", 3, "理由"))
        self.assertEqual([r["site"] for r in temple["ratings"]], ["b-site", "a-site"])  # 照設定排、設定沒有的網站不放
        self.assertEqual(temple["sources"], [{"t": "來源", "u": "https://example.com/temple", "d": "2099-01-10"},  # 研究筆記的相對路徑不放
                                             {"t": "www.example.org", "u": "https://www.example.org/untitled", "d": "2099-01-10"},  # 沒標題用網域
                                             {"t": "評分頁", "u": "https://example.com/a", "d": "2099-01-10"}])
        self.assertEqual(links([{"url": "https://example.com/x"}, {"url": "research/a.md"}], "2099-01-15"),
                         [{"t": "example.com", "u": "https://example.com/x", "d": "2099-01-15"}])  # 停留時間的來源帶停留時間的查詢日期
        self.assertEqual((temple["gq"], temple["gpid"]), ("寺 東 測試県", "ChIJ-test"))
        self.assertEqual(temple["visit"], {"min": 60, "max": 90, "by": "source", "note": "依據", "sources": [
            {"t": "時間", "u": "https://example.com/visit", "d": "2099-01-12"}]})  # 來源自己的查詢日期，沒寫就是停留時間的
        self.assertEqual(temple["facts"], [{"l": "其他", "v": "值"},  # 出處（source）和 agent_notes 不進頁面
                                           {"l": "費用", "i": [["大人", "¥500"], ["小孩", "¥200", "備註"]], "n": "條件"},
                                           {"l": "營業", "v": "9:00–17:00"}])
        self.assertEqual((temple["season_notes"], temple["as_of"]), (["注意一", "注意二"], "2099-01-10"))
        self.assertNotIn("查證過程", json.dumps(data, ensure_ascii=False))
        self.assertEqual(station["facts"], [{"l": "地址", "v": "某處 1-1"}, {"l": "電話", "v": "+81-3-0000-0000"}])
        self.assertNotIn("tier", station)
        self.assertEqual(spots["inn"]["booked"], [  # 已訂、指向地點的預訂，照日期排
            {"i": "inn 兩晚", "d": "2099-01-02", "e": "2099-01-04", "c": "2098-12-30", "p": "[訂房網](https://example.com/book)", "r": [["房型", "和室"]]},
            {"i": "inn 第二段", "d": "2099-01-20"}])
        self.assertEqual(temple["booked"], [{"i": "temple 夜間參拜", "d": "2099-01-02", "p": "現場", "r": [["時段", "18:30"]]}])
        self.assertNotIn("booked", station)  # 待訂的不算
        self.assertEqual(data["trip"], {"start": "2099-01-01", "end": "2099-02-02", "home": "station", "holidays": {},
                                        "notes": {}, "preset": {
                                            "2099-01-01": {},
                                            "2099-01-02": {"ids": ["temple"], "stay": "inn"},
                                            "2099-01-03": {"stay": "inn"},
                                            "2099-02-02": {"ids": ["temple", "station"], "stay": "inn"},
                                        }, "todo": [  # 還沒訂的：待訂照 book_on（沒寫的最前面），看需要在後面；已訂、不需要的不列
                                            {"i": "還沒訂的", "k": "待訂"},
                                            {"i": "周遊券", "k": "待訂", "d": "2099-01-01", "b": "2098-12-01", "w": "2098-12-01 前，開賣日 2098-11-15",
                                             "p": "[售票網](https://example.com/pass)"},
                                            {"i": "渡輪", "k": "待訂", "d": "2099-01-01", "e": "2099-01-03", "b": "2098-12-05", "w": "2098-12-05 開賣"},
                                            {"i": "晚餐預約", "k": "看需要", "d": "2099-01-02", "b": "2098-12-20", "w": "2098-12-20 前，假日常客滿"}],
                                        "cancel": [{"i": "inn 兩晚", "c": "2098-12-30", "p": "[訂房網](https://example.com/book)"}]})
        self.assertEqual(data["page"]["view"], {"lat": 35.0, "lon": 135.0, "zoom": 6})
        self.assertEqual(data["page"]["texts"]["region_word"], "地區")
        self.assertEqual(data["cats"], [["sight", "景", "景點"], ["base", "住", "住宿"]])

    def test_bad_records_raise_the_same_messages_as_check(self):
        self.write("places/temple.json", place("shrine"))
        with self.assertRaises(common.Problem) as e:
            MapTrip(self.trip)
        self.assertIn("places/temple.json：id shrine 要和檔名（temple）一樣", str(e.exception))
        self.write("places/temple.json", place("temple", categories=["food"]))
        with self.assertRaises(common.Problem) as e:
            page_data(MapTrip(self.trip))
        self.assertIn("categories 沒有定義：food", str(e.exception))
        self.write("places/temple.json", place("temple"))
        self.write("bookings.json", {"items": [{"id": "a", "item": "x", "status": "已訂", "place": "hotel"}]})
        with self.assertRaises(common.Problem) as e:
            page_data(MapTrip(self.trip))
        self.assertIn("bookings.json：items[0].place：地點 hotel 不存在", str(e.exception))
        self.write("bookings.json", {"items": []})
        self.write("map/config.json", {**CONFIG, "home": "airport"})
        with self.assertRaises(common.Problem) as e:
            page_data(MapTrip(self.trip))
        self.assertIn("不存在的地點 airport", str(e.exception))

    def test_bad_itinerary_references_are_reported_once(self):
        self.write_map_inputs()
        self.write("itinerary.json", {"days": [{"date": "2099-01-02", "places": ["garden"], "stay_place": "hotel"}]})
        problems, _ = checks.run_check(self.root, self.today)
        refs = [problem for problem in problems if "itinerary.json" in problem]
        self.assertEqual(len(refs), 2)
        self.assertTrue(any("地點 garden 不存在" in problem for problem in refs))
        self.assertTrue(any("地點 hotel 不存在" in problem for problem in refs))
        with self.assertRaises(common.Problem) as e:
            page_data(MapTrip(self.trip))
        self.assertCountEqual(str(e.exception).splitlines(), refs)

    def test_map_query(self):
        cfg = {"search": {"region_replace": [["縣", "県"]]}}
        base = {"name": "甲", "region": "甲縣・乙縣"}
        self.assertEqual(map_query({**base, "local_name": "【春】乙（丙）"}, cfg), "乙 丙 甲県")
        self.assertEqual(map_query({**base, "map_query": "指定"}, cfg), "指定")
        self.assertIsNone(map_query({**base, "map_query": False}, cfg))
        self.assertEqual([visit_text({"min": a, "max": b}) for a, b in ((30, 45), (60, 90), (45, 60), (75, 75))],
                         ["30–45 分鐘", "1–1.5 小時", "45 分鐘–1 小時", "1 小時 15 分鐘"])

    def write_map_inputs(self) -> None:
        """build 需要、但 page_data 用不到的地圖輸入：縣界、向量底圖（一張向量圖磚）、底圖地名。"""
        ring = [[134.9, 34.9], [135.1, 34.9], [135.1, 35.1], [134.9, 35.1], [134.9, 34.9]]
        self.write("map/regions.json", {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"zh": "測試縣", "focus": True}, "geometry": {"type": "MultiPolygon", "coordinates": [[ring]]}}]})
        (self.trip / "cache/base/data.bin").write_bytes(MVT + b"\0" * (-len(MVT) % 3) + PNG)
        self.write("cache/base/tiles.json", {**TILES, "index": {"f/8/224/101": [0, len(MVT)], "h/8/224/101": [99, len(PNG)]}})
        (self.trip / "cache/base/preview.webp").write_bytes(PNG)
        self.write("cache/base/places.json", [])

    def test_basemap_budget_counts_hill_and_rail_and_stops_too_big_files(self):
        """景點附近的空間扣掉外圍、細緻、山影和鐵路；整個檔轉成 base64 會超過發布上限時擋下，不寫出檔案。"""
        tool = basemap_tiles
        calls = []
        def fetch_set(src, zooms, budget=None):
            calls.append(budget)
            return {(min(zooms), 0, 0): b"v" * 30} if zooms else {}
        rail = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}}]}
        rail_len = len(json.dumps(rail, separators=(",", ":")).encode())
        with mock.patch.object(tool, "latest_build", return_value="20990101"), mock.patch.object(tool, "PMTiles"), \
                mock.patch.object(tool, "fetch_set", side_effect=fetch_set), \
                mock.patch.object(tool, "hill_tiles", return_value={(5, 0, 0): b"h" * 40}), \
                mock.patch.object(tool, "rail_from_tiles", return_value=rail), mock.patch.object(tool, "places", return_value=[]), \
                mock.patch.object(tool, "preview", return_value=None), mock.patch.object(tool, "LIMIT", 50), \
                mock.patch.object(tool, "order", side_effect=lambda tiles: sorted(tiles.items())), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(common.Problem, "超過發布工具一個檔 32 MiB"):
                tool.main([str(self.trip), str(self.root / "work")], output=self.root / "base")
        # 接成一個檔的大小：外圍、細緻內容相同只存一份，每段補到 3 的倍數
        self.assertEqual(calls[-1], tool.BUDGET - 30 - 42 - (rail_len + -rail_len % 3))
        self.assertFalse((self.root / "base/data.bin").exists())

    def test_vector_basemap_cache_is_checked(self):
        """向量底圖的索引要落在 data.bin 裡、從 3 的倍數開始（頁面讀 base64 的一部分）；格式不對的擋下。"""
        self.write_map_inputs()
        good = json.loads((self.trip / "cache/base/tiles.json").read_text(encoding="utf-8"))
        for change, ok in (({}, True), ({"index": {"f/8/224/101": [0, 999]}}, False), ({"index": {"f/8/224/101": [1, 2]}}, False),
                           ({"index": {"x/8/224/101": [0, 2]}}, False), ({"sets": {"f": [9, 8]}}, False), ({"sets": {"h": [5, 9]}}, False),
                           ({"fine": [1, 2, 3]}, False), ({"date": "20990101"}, False)):
            with self.subTest(change):
                self.write("cache/base/tiles.json", {**good, **change})
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0 if ok else 1, out.getvalue())
                if not ok:
                    self.assertIn("cache/base/tiles.json 的", out.getvalue())

    def test_linked_basemap_data_is_reported_by_check(self):
        """data.bin 是檔案連結：check 就報，不等到 render。"""
        self.write_map_inputs()
        data = self.trip / "cache/base/data.bin"
        data.rename(data.with_name("real.bin"))
        make_symlink(self, data, data.with_name("real.bin"))
        problems, _ = checks.run_check(self.root, self.today)
        self.assertIn("cache/base/data.bin 不能是檔案連結", "\n".join(problems))

    def test_start_box_includes_home_when_driving_from_it(self):
        """頁面的「全程」含開車路線的起點：從出發點就開車時算進去，先坐車再租車的不算。"""
        spot = lambda pid, lon, **extra: {"id": pid, "lat": 35.0, "lon": lon, **extra}
        data = {"spots": [spot("home", 130.0), spot("a", 135.0, rental="pickup"), spot("b", 136.0)],
                "trip": {"home": "home", "preset": {"d": {"ids": ["b"], "stay": "b"}}}}
        self.assertEqual(render.start_box(data, True), [130.0, 35.0, 136.0, 35.0])
        data["trip"]["preset"]["d"]["ids"] = ["a", "b"]
        self.assertEqual(render.start_box(data, True), [135.0, 35.0, 136.0, 35.0])
        self.assertEqual(render.start_box(data, False), [135.0, 35.0, 136.0, 35.0])

    def test_old_raster_basemap_asks_for_a_redraw(self):
        """以前的圖片底圖（tiles.json 有 ranges、have）：地圖頁照樣產生、沒有底圖，提醒重新準備成向量底圖。"""
        self.write("cache/base/tiles.json", {"date": "20990101", "fine_min": 8, "atlas": 4, "have": {}, "ranges": {"7": [0, 1, 0, 1]}})
        self.write("cache/base/places.json", [])
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0)
        self.assertIn(f"trips/{self.slug} 的底圖是舊的圖片格式", printed.getvalue())
        page = (self.root / "out" / self.slug / "map/index.html").read_text(encoding="utf-8")
        self.assertTrue(json.loads(re.search(r"const BASE = (\{.*?\});", page).group(1))["blank"])
        self.assertFalse((self.root / "out" / self.slug / "map/base").exists())

    def test_render_explains_missing_map_inputs(self):
        self.write("cache/base/tiles.json", {})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 1)
        self.assertIn("還缺 cache/base/places.json", out.getvalue())
        self.assertFalse((self.root / "out").exists())

    def test_render_with_basemap_does_not_need_region_borders(self):
        """有底圖、沒有行政區界（日本以外的地區不必準備 map/regions.json）：照樣產生地圖頁。"""
        self.write_map_inputs()
        (self.trip / "map/regions.json").unlink()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0)
        self.assertNotIn("的地圖頁沒有底圖", out.getvalue())
        page = (self.root / "out" / self.slug / "map/index.html").read_text(encoding="utf-8")
        self.assertNotIn("blank", json.loads(re.search(r"const BASE = (\{.*?\});", page).group(1)))
        self.assertIn('const GEO = {"type":"FeatureCollection","features":[]};', page)

    def test_basemap_settings_are_optional(self):
        """底圖範圍可以不寫（照地點算）；只寫 wide 或 fine 一個不行。"""
        for basemap, ok in (({}, True), ({"name_langs": ["zh-Hant", "en"]}, True), ({"wide": [7, 0, 1, 0, 1]}, False),
                            ({"fine": [8, 0, 1, 0, 1]}, False), ({"name_langs": ["zh Hant"]}, False)):
            with self.subTest(basemap):
                self.write("map/config.json", {**CONFIG, "basemap": basemap})
                problems, _ = checks.run_check(self.root, self.today)
                self.assertEqual(not any("map/config.json" in p for p in problems), ok, problems)

    def test_render_without_basemap_still_makes_the_map_page(self):
        """沒畫過底圖、也沒有行政區界：照樣產生地圖頁，不接線上圖磚（artifact 讀不到外部圖片）；
        render 提醒去畫底圖，畫不了就告訴使用者。"""
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0)
        self.assertIn(f"⚠️ trips/{self.slug} 的地圖頁沒有底圖：執行 `python3 sw.py fetch {self.slug} basemap`", printed.getvalue())
        self.assertIn("告訴使用者這頁沒有底圖", printed.getvalue())
        out = self.root / "out" / self.slug / "map"
        page = (out / "index.html").read_text(encoding="utf-8")
        base = json.loads(re.search(r"const BASE = (\{.*?\});", page).group(1))
        self.assertTrue(base["blank"])
        self.assertEqual(base["places"], [])
        self.assertLess(base["wide"]["south"], base["fine"]["south"])
        self.assertNotIn("tile.openstreetmap.org", page)
        self.assertFalse((out / "base").exists())
        self.assertFalse(base["roads"])
        self.assertIn("開車時數以直線距離粗估", page)  # 沒有路網：頁尾不寫沿道路
        self.assertIn('<span id="base-credit">這個地區還沒有底圖</span>', page)  # 出處寫在 HTML，關掉 JS 也對
        tile = self.trip / "cache/base/tiles/0.png"
        tile.parent.mkdir(parents=True)
        tile.write_bytes(b"")
        problems, _ = checks.run_check(self.root, self.today)  # 圖磚還在、兩個 JSON 不見：照缺檔報，不當成沒有底圖
        self.assertTrue(any("還缺 cache/base/tiles.json、cache/base/places.json" in p for p in problems), problems)
        shutil.rmtree(self.trip / "cache/base")
        self.assertNotIn("沿 OpenStreetMap 的主要道路粗估", page)
        skipped = self.check_blank_credit(out, "這個地區還沒有底圖", "出處")
        # 有路網時路網來自 OSM，出處要看得到
        roads.write_bin({1: (35.0, 135.0), 2: (35.0, 135.01)}, [(1, 2, 5, False, False, 1.0, [])], self.trip / "cache/roads.txt")
        self.write("cache/roads.json", {"asof": "2099-01-01", "snap": {}})
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0)
        page = (out / "index.html").read_text(encoding="utf-8")
        self.assertIn("沿 OpenStreetMap 的主要道路粗估", page)
        self.assertTrue(json.loads(re.search(r"const BASE = (\{.*?\});", page).group(1))["roads"])
        skipped = self.check_blank_credit(out, "這個地區還沒有底圖・路網 © OpenStreetMap 貢獻者（ODbL）", "© OpenStreetMap") or skipped
        if skipped:  # 沒有瀏覽器時其他斷言照跑，最後才標成略過
            self.skipTest(skipped)

    def test_render_lists_every_file_to_publish(self):
        """發布要上傳資料夾裡的全部檔：只傳 index.html 的頁面沒有底圖和照片。複製標記不算。"""
        folder = Path(self.tmp.name) / "page"
        (folder / "tiles/light/8").mkdir(parents=True)
        (folder / "index.html").write_text("")
        self.assertEqual(render_cmd.publish_files(folder), "上傳 index.html")
        (folder / "tiles/light/8/0-0.webp").write_bytes(b"")
        (folder / "photos.json").write_text("{}")
        self.assertEqual(render_cmd.publish_files(folder), "資料夾裡全部 3 個檔都要上傳，只傳 index.html 會沒有底圖和照片")
        (folder / render_cmd.COPY_MARK).write_text("")
        self.assertEqual(render_cmd.publish_files(folder),
                         "資料夾裡全部 3 個檔都要上傳（不含 .seasoningway-copy），只傳 index.html 會沒有底圖和照片")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0)
        self.assertIn(f"地圖頁在 out/{self.slug}/map/，發布時上傳 index.html", out.getvalue())
        # publish.target = "none"：不發布，不提要上傳哪些檔
        toml = self.root / "seasoningway.toml"
        text = toml.read_text(encoding="utf-8")
        self.assertIn('target = "artifact"', text)
        toml.write_text(text.replace('target = "artifact"', 'target = "none"'), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0)
        self.assertIn(f"地圖頁在 out/{self.slug}/map/\n", out.getvalue())
        self.assertNotIn("發布", out.getvalue())
        self.assertEqual(render_cmd.blank_basemap_notes({"x": mock.Mock(base={"blank": True})}, publish=False),
                         ["trips/x 的地圖頁沒有底圖：執行 `python3 sw.py fetch x basemap`（約半分鐘）後重新 render；做不了時告訴使用者這頁沒有底圖和原因"])

    def test_render_reminds_to_shrink_photos(self):
        """還沒縮的照片（不是 WebP）：render 照樣產生，提醒執行 photos；頁面資料帶照片內容的雜湊，瀏覽器靠它認出換過的照片。"""
        self.write_map_inputs()
        (self.trip / "map/photos").mkdir()
        (self.trip / "map/photos/temple.jpg").write_bytes(b"jpeg")
        self.write("map/photos.json", {"temple": {"file": "photos/temple.jpg"}})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0)
        self.assertIn(f"trips/{self.slug} 的地圖頁有 1 張照片還沒縮小：執行 `python3 sw.py photos {self.slug}`", out.getvalue())
        page = (self.root / "out" / self.slug / "map/index.html").read_text(encoding="utf-8")
        data = json.loads(re.search(r"^const DATA = (.*);$", page, re.MULTILINE).group(1))
        photo = next(s["photo"] for s in data["spots"] if s["id"] == "temple")
        self.assertEqual(photo, {"file": "photos/temple.jpg", "v": "41e5787e9f28"})
        (self.trip / "map/photos/temple.webp").write_bytes(b"webp")
        self.write("map/photos.json", {"temple": {"file": "photos/temple.webp"}})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0)
        self.assertNotIn("還沒縮小", out.getvalue())

    def test_render_copy_to_puts_the_map_where_the_publish_tool_reads(self):
        """--copy-to：地圖頁另存到工作資料夾；不能指向 project 資料夾或資料 repo 裡，不覆蓋別的檔案。"""
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base)
        work = base / "work"
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["render", self.slug, "--copy-to", str(work)], root=self.root, today=self.today), 0)
        copy = work / f"{self.slug}-map"
        self.assertEqual((copy / "index.html").read_bytes(),
                         (self.root / "out" / self.slug / "map/index.html").read_bytes())
        self.assertIn(f"{copy}/，發布時用這份：上傳 index.html", out.getvalue())
        (copy / "old.txt").write_text("舊的")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["render", self.slug, "--copy-to", str(work)], root=self.root, today=self.today), 0)
        self.assertFalse((copy / "old.txt").exists())  # 之前複製的整份換掉
        with mock.patch("shutil.copytree", side_effect=OSError("磁碟已滿")), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertNotEqual(cli.main(["render", self.slug, "--copy-to", str(work)], root=self.root, today=self.today), 0)
        self.assertTrue((copy / ".seasoningway-copy").is_file())
        self.assertFalse((copy / "index.html").exists())  # 失敗在複製這一步，不是更早的 copy_map_assets
        with contextlib.redirect_stdout(io.StringIO()):  # 中途失敗留下的半份照樣能取代
            self.assertEqual(cli.main(["render", self.slug, "--copy-to", str(work)], root=self.root, today=self.today), 0)
        self.assertTrue((copy / "index.html").is_file())
        folder = base / "project-files"
        with mock.patch.dict(os.environ, {"SEASONINGWAY_PROJECT_FILES": str(folder)}):
            for bad in (folder / "pages", self.root / "pages", base):  # 上層也不行
                with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(cli.main(["render", self.slug, "--copy-to", str(bad)], root=self.root, today=self.today), 1)
                self.assertIn("--copy-to 不能指向", err.getvalue() + out.getvalue())
                self.assertFalse((bad / f"{self.slug}-map").exists())
        other = base / "other"
        (other / f"{self.slug}-map").mkdir(parents=True)
        (other / f"{self.slug}-map/notes.txt").write_text("使用者的檔案")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["render", self.slug, "--copy-to", str(other)], root=self.root, today=self.today), 1)
        self.assertTrue((other / f"{self.slug}-map/notes.txt").exists())
        (other / f"{self.slug}-map/index.html").write_text("使用者自己的頁面")  # 有 index.html 也不算之前複製的
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["render", self.slug, "--copy-to", str(other)], root=self.root, today=self.today), 1)
        self.assertEqual((other / f"{self.slug}-map/index.html").read_text(), "使用者自己的頁面")
        empty = base / "empty"
        (empty / f"{self.slug}-map").mkdir(parents=True)  # 建了資料夾、寫標記前失敗留下的空資料夾可以取代
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["render", self.slug, "--copy-to", str(empty)], root=self.root, today=self.today), 0)
        self.assertEqual([p.name for p in empty.iterdir()], [f"{self.slug}-map"])  # 舊的那份改名後已刪掉
        config = self.root / "trips" / self.slug / "map/config.json"
        config.rename(config.with_name("off.json"))
        page = self.root / "out" / self.slug / "map/index.html"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["render", self.slug, "--copy-to", str(work)], root=self.root, today=self.today), 1)
        self.assertIn("沒有地圖頁可以複製", err.getvalue())
        self.assertTrue(page.is_file())  # 停在改寫 out/ 之前
        config.with_name("off.json").rename(config)

    def check_blank_credit(self, out: Path, credit: str, info: str) -> str | None:
        """在瀏覽器檢查沒有底圖時的出處與背景色；跑不起來時回傳原因，由呼叫的測試在最後略過。"""
        result = browse(out / "index.html")
        if "skip" in result:
            if os.environ.get("SEASONINGWAY_BROWSER_TEST") == "require":
                self.fail("瀏覽器測試跑不起來：" + result["skip"])
            return result["skip"]
        self.assertNotIn("error", result)
        for size, r in result.items():
            with self.subTest(size):
                self.assertEqual(r["errors"], [])
                self.assertEqual(" ".join(r["credit"].split()), credit)
                self.assertTrue(r["info"].startswith(info), r["info"])
                self.assertEqual(r["mapBg"], "rgb(251, 250, 247)")  # 陸地色（--land），不是海的顏色

    def test_check_reports_malformed_basemap_cache(self):
        self.write_map_inputs()
        self.write("cache/base/tiles.json", {"fine_min": 8, "ranges": {}})
        problems, _ = checks.run_check(self.root, self.today)
        self.assertIn("cache/base/tiles.json 的縮放範圍格式錯誤", "\n".join(problems))

    def test_trip_without_drive_shows_no_driving(self):
        """地圖設定沒有 drive 是不開車的旅程：頁面不顯示開車時數、超時警告和「沒租車」，fetch drive、roads 不跑。"""
        self.write("map/config.json", {k: v for k, v in CONFIG.items() if k != "drive"})
        problems, _ = checks.run_check(self.root, self.today)
        self.assertFalse(any("map/config.json" in p for p in problems), problems)
        data = page_data(MapTrip(self.trip))
        self.assertIsNone(data["max_h"])
        self.assertNotIn("開車", data["page"]["texts"]["drive_note"])
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["fetch", self.slug, "drive"], root=self.root, today=self.today), 1)
        self.assertIn("這趟旅程不開車", err.getvalue())
        with self.assertRaisesRegex(common.Problem, "這趟旅程不開車"):
            roads.main([str(self.trip), str(self.trip / "missing.pbf")])
        for kind in (["drive", "--plan", "missing.json"], ["roads", "--pbf", "missing.pbf"]):  # 先說不開車，不先要輸入檔
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(cli.main(["fetch", self.slug, *kind], root=self.root, today=self.today), 1)
            self.assertIn("這趟旅程不開車", err.getvalue())
        # check 提醒被略過的開車設定：自訂的頁尾說明、租車點
        trip = types.SimpleNamespace(dir=self.trip, config={"texts": {"drive_note": "開車…"}},
                                     places=[{"id": "car-a", "rental": "pickup"}, {"id": "temple"}])
        self.assertEqual(len(drive_warnings(trip)), 2)
        self.assertIn("car-a", drive_warnings(trip)[1])
        self.assertEqual(drive_warnings(types.SimpleNamespace(dir=self.trip, config={**trip.config, "drive": {}}, places=trip.places)), [])
        make_symlink(self, self.trip / "cache/roads.txt", self.trip / "missing.txt")  # 不開車時連結也不擋 render
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0)
        (self.trip / "cache/roads.txt").unlink()
        roads.write_bin({1: (35.0, 135.0), 2: (35.0, 135.01)}, [(1, 2, 5, False, False, 1.0, [])], self.trip / "cache/roads.txt")
        self.write("cache/roads.json", {"asof": "2099-01-01", "snap": {}})  # 以前開車時抓的路網：不內嵌、不列出處
        self.assertIsNone(page_data(MapTrip(self.trip))["roads"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0)
        page = (self.root / "out" / self.slug / "map/index.html").read_text(encoding="utf-8")
        self.assertIn("<p>" + data["page"]["texts"]["drive_note"] + "</p>", page)
        self.assertIsNone(json.loads(re.search(r"^const ROAD_DATA = (.*);$", page, re.MULTILINE).group(1)))
        self.assertFalse(json.loads(re.search(r"const BASE = (\{.*?\});", page).group(1))["roads"])
        self.assertNotIn("路網", page.split("<footer>")[1].split("</footer>")[0])
        result = browse(self.root / "out" / self.slug / "map/index.html")
        if "skip" in result:
            if os.environ.get("SEASONINGWAY_BROWSER_TEST") == "require":
                self.fail("瀏覽器測試跑不起來：" + result["skip"])
            self.skipTest(result["skip"])
        self.assertNotIn("error", result)
        for size, r in result.items():
            with self.subTest(size):
                self.assertEqual(r["errors"], [])
                shown = r["summary"] + r["views"]["view-days"] + r["planText"]
                self.assertIn("出發倒數", r["summary"])
                self.assertNotIn("住宿已定", r["summary"])
                self.assertIn("temple 名稱", r["views"]["view-days"])
                for word in ("開車", "沒租車", "⚠️"):
                    self.assertNotIn(word, shown)
                self.assertNotIn("這天路線", r["legend"])  # 不畫路線，圖例也不列
                self.assertIn("高速公路", r["legend"])

    def test_page_reads_cache_and_renders(self):
        self.write_map_inputs()
        old = self.trip / "cache/base/tiles/light/8"  # 以前的圖片底圖留下的檔：不發布
        old.mkdir(parents=True)
        (old / "0-0.webp").write_bytes(b"old tiles")
        self.write("cache/roads.json", {"asof": "2099-01-01", "snap": {}})
        road_data = "test road network </script>"
        (self.trip / "cache/roads.txt").write_text(road_data + "\n", encoding="utf-8")
        config = json.loads((self.trip / "map/config.json").read_text(encoding="utf-8"))
        self.write("map/config.json", {**config, "notes": {"2099-01-03": "備註麓"}})  # 每天的備註和地點簡稱也用標題字體
        self.write("places/garden.json", place("garden", short_name="簡稱囍"))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0)
        out = self.root / "out" / self.slug / "map"
        self.assertFalse((out / "roads.txt").exists())
        data = (self.trip / "cache/base/data.bin").read_bytes()
        self.assertEqual(base64.b64decode((out / "base/data.txt").read_bytes()), data)  # 發布成 base64（artifact 只收文字、圖片這類檔）
        self.assertEqual(sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()), ["base/data.txt", "index.html"])
        self.assertFalse((self.trip / "map/index.html").exists())
        page = (out / "index.html").read_text(encoding="utf-8")
        self.assertEqual(json.loads(re.search(r"^const ROAD_DATA = (.*);$", page, re.MULTILINE).group(1)), road_data)
        self.assertNotIn("<!--__", page)
        self.assertEqual(page.count("/*__"), 2)  # 佔位符都換掉了，只剩標題和地點摘要裡故意寫的
        self.assertIn("<title>測試地圖 /*__DATA__*/null</title>", page)  # 先填進去的文字不會再被換掉
        self.assertIn("2099 年 1 月 1 日至 2 月 2 日，共 33 天。", page)
        self.assertIn('<a href="https://example.com/rail">測試&lt;資料&gt;</a>', page)
        template = files("seasoningway.tripmap").joinpath("template.html").read_text(encoding="utf-8")
        self.assertEqual(page.count("</script>"), template.count("</script>"))  # 地點的文字沒有跳出 script
        # 標題字體只要頁面用得到的字，每組不超過 FONT_CHUNK 個字（太多時 Google Fonts 會給整套）；內文用裝置的字體，不下載
        chunks = json.loads(re.search(r"^const SW_FONT_TEXT = (.*);$", page, re.MULTILINE).group(1))
        text = "".join(chunks)
        self.assertTrue(all(len(c) <= render.FONT_CHUNK for c in chunks))
        for ch in "測試地圖名稱縣第天住麓囍AZ09":  # 標題、地點名稱與簡稱、每天的備註、地名、模板固定的字、ASCII
            self.assertIn(ch, text)
        self.assertNotIn("縦", text)  # 搜尋用的漢字表不算
        self.assertNotIn("★", text)  # 符號由下一個字體補上
        self.assertNotIn("Noto+Sans+TC", page)
        links = re.findall(r'<link href="(https://fonts\.googleapis\.com/css2\?family=Noto\+Serif[^"]*)"', page)
        self.assertEqual(len(links), len(chunks))
        self.assertIn("&amp;text=%", links[0])
        base = json.loads(re.search(r"const BASE = (\{.*?\});", page).group(1))
        self.assertEqual(base["v"], hashlib.sha256(data).hexdigest()[:12])  # 內容的雜湊：頁面存在瀏覽器的圖磚換了內容時認得出來
        self.assertEqual((base["store"], base["sets"], base["max"], base["date"]), ("test", {"f": [8, 8], "h": [8, 8]}, 8, "2099-01-01"))
        self.assertEqual(base["index"]["f/8/224/101"], [0, len(MVT)])
        self.assertEqual(base["pv"], {"src": "data:image/webp;base64," + base64.b64encode(PNG).decode(), "b": TILES["preview"]})
        self.assertEqual(base["start"], [135.0, 35.0, 135.0, 35.0])  # 行程排了的點（這裡都在同一處）
        self.assertEqual(base["fine"], {"west": 133.59375, "south": 33.72434, "east": 136.40625, "north": 36.031332})

    def test_page_runs_in_browser(self):
        """模板的 JS 只有這裡測：桌面、手機尺寸各開一次，切三個分頁、展開一張卡片、收合地圖（只有手機有），不能有 JS 錯誤；
        也檢查最大縮放、重疊的點挪開後的位置，其他項目見 test_page.js 各段開頭的註解。
        要 Node 的 playwright 和 maplibre-gl 套件。CI 設 SEASONINGWAY_BROWSER_TEST=require，缺了就算失敗。"""
        self.write_map_inputs()
        self.write("places/garden.json", place("garden", name="Shinsekai Observatory Residence", local_name="Shinsekai Observatory Residence"))
        temple = json.loads((self.trip / "places/temple.json").read_text(encoding="utf-8"))
        temple["season"]["notes"].append("https://example.com/" + "c" * 80)  # 卡片裡的長網址
        self.write("places/temple.json", temple)
        bookings = json.loads((self.trip / "bookings.json").read_text(encoding="utf-8"))
        bookings["items"][1]["item"] = "inn 兩晚（[條款](https://example.com/terms_(a)?d=2098-12-01&x=1)）"
        bookings["items"][-1]["cancel_by"] = "2098-12-29"  # 機票：已訂，沒有指向地點也列
        bookings["items"][4]["platform"] = "[售票網](https://example.com/pass)或[筆記](research/a.md)，<b>現場</b>"
        bookings["items"].append({"id": "apply", "item": "參觀申請（[申請頁](https://example.com/" + "a" * 60 + ")）",
                                  "status": "看需要"})  # 沒有空格的長網址要斷行，不能撐寬頁面
        self.write("bookings.json", bookings)
        config = json.loads((self.trip / "map/config.json").read_text(encoding="utf-8"))
        self.write("map/config.json", {**config, "notes": {"2099-01-02": "https://example.com/" + "b" * 80},  # 每天的備註也是
                                        "drive": {**config["drive"], "road_info": {"links": [{"name": "即時路況", "url": "https://example.com/live"}]}}})
        coordinates = {1: (35.0, 135.0), 2: (35.0, 135.01), 3: (35.0, 135.1), 4: (35.0, 135.12),
                       5: (35.0, 135.2), 6: (35.0, 135.21), 7: (35.0, 135.22), 8: (35.0, 135.3), 9: (35.0, 135.32),
                       10: (35.4, 135.0), 11: (35.4, 135.05), 12: (35.398, 135.0), 13: (35.398, 135.05),
                       14: (35.4, 135.1), 15: (35.4, 135.15), 16: (35.398, 135.1), 17: (35.398, 135.15),
                       18: (35.6, 135.0), 19: (35.601, 135.006), 20: (35.602, 135.0),
                       21: (35.8, 134.98891), 22: (35.8, 135.06209), 23: (35.8, 135.0887),
                       24: (35.80036, 134.98891), 25: (35.80036, 135.06209), 26: (35.80036, 135.0887),
                       27: (35.9, 134.99445), 28: (35.9, 135.04441), 29: (35.9, 134.9667), 30: (35.90072, 135.00555),
                       31: (36.0, 134.98888), 32: (36.0, 135.05558), 33: (36.0004, 134.98888), 34: (36.0004, 135.05558),
                       35: (35.7, 135.0), 36: (35.68201, 135.0), 37: (35.7, 134.97785), 38: (35.7, 135.02215),
                       39: (35.75, 135.0), 40: (35.73201, 135.0), 41: (35.75, 134.97784), 42: (35.75, 135.02216),
                       43: (35.65, 135.0), 44: (35.65, 134.97787), 45: (35.66799, 135.02213),
                       46: (36.2, 135.0), 47: (36.2, 135.02228), 48: (36.20049, 134.9998), 49: (36.20049, 135.0002)}
        edges = [(1, 2, 5, False, False, 1.0, []), (4, 3, 0, False, True, 2.0, [(35.001, 135.11)]),  # 高速公路是單行
                 (5, 6, 3, False, False, .91, []), (7, 6, 3, False, False, .91, []),
                 (8, 9, 3, False, False, 12.0, [(35.05, 135.31)]),  # 繞遠路的替代道路
                 (10, 11, 3, False, False, 4.6, [(35.403, 135.025)]), (12, 13, 3, False, False, 4.53, []),
                 (14, 15, 3, False, False, 5.1, [(35.41, 135.125)]), (14, 16, 3, False, False, .22, []),
                 (16, 17, 3, False, False, 4.53, []), (17, 15, 3, False, False, .22, []),
                 (18, 19, 3, False, False, .55, []), (19, 20, 3, False, False, .55, []),
                 # 高速公路兩個方向相距 40 公尺，封閉終點外 100 公尺有連接道
                 (21, 22, 0, False, True, 6.6, []), (22, 23, 0, False, True, 2.4, []), (26, 25, 0, False, True, 2.4, []),
                 (25, 24, 0, False, True, 6.6, []), (22, 25, 0, True, False, .04, []),
                 # 端點旁邊有岔路；兩個方向相距 45 公尺、附近不相通的一般道路
                 (29, 27, 1, False, False, 2.5, []), (27, 28, 1, False, False, 4.5, []), (27, 30, 3, False, False, 1.0, []),
                 (31, 32, 1, False, True, 6.0, []), (34, 33, 1, False, True, 6.0, []),
                 # 丁字路口（一般道路、高速公路）；離開路口後繞一圈折回來的路
                 (35, 36, 3, False, False, 2.0, []), (35, 37, 3, False, False, 2.0, []), (35, 38, 3, False, False, 2.0, []),
                 (39, 40, 0, False, False, 2.0, []), (39, 41, 0, False, False, 2.0, []), (39, 42, 0, False, False, 2.0, []),
                 (43, 44, 3, False, False, 2.0, []), (43, 45, 3, False, False, 4.5, [(35.64982, 135.00664), (35.6504, 135.00664), (35.6504, 135.0), (35.6518, 134.99668)]),
                 # 繞路剛好在上限內的路，起點旁邊有不相通的短路
                 (46, 47, 3, False, False, 3.98, [(36.2157, 135.01114)]), (48, 49, 3, False, False, .036, [])]
        roads.write_bin(coordinates, edges, self.trip / "cache/roads.txt")
        self.write("cache/roads.json", {"asof": "2099-01-01", "snap": {}})
        (self.trip / "map/photos").mkdir()
        (self.trip / "map/photos/temple.webp").write_bytes(PNG)  # 瀏覽器照內容判斷格式
        self.write("map/photos.json", {"temple": {"file": "photos/temple.webp", "title": "t", "artist": "a", "license": "CC0",
                                                   "page": "https://commons.wikimedia.org/wiki/File:t"}})
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["render", self.slug], root=self.root, today=self.today), 0)
        result = browse(self.root / "out" / self.slug / "map/index.html")
        if "skip" in result:
            if os.environ.get("SEASONINGWAY_BROWSER_TEST") == "require":
                self.fail("瀏覽器測試跑不起來：" + result["skip"])
            self.skipTest(result["skip"])
        self.assertNotIn("error", result)
        for size, r in result.items():
            with self.subTest(size):
                self.assertEqual(r["errors"], [])
                self.assertEqual(r["roadNodes"], 49)
                self.assertEqual(r["maxZoom"], 14)  # 測試底圖只到很粗的縮放，照樣能放大到看得清密集的點
                # 11.5 還是小點；再放大就挪開並畫細線
                self.assertEqual(r["spread"], {"out": [["dot", False, False, False], ["full", True, True, True], ["full", True, True, True]], "same": True})
                self.assertTrue(r["names"]["shown"], r["names"])  # 挪開的符號不擋掉行程的名稱
                self.assertGreater(r["names"]["moved"], 5)
                self.assertNotIn("INJECTED", r["title"])
                self.assertIn("住宿・旅館（起＝station 名稱）", r["legend"])  # config.home
                days, spots, hotels = r["views"]["view-days"], r["views"]["view-list"], r["views"]["view-hotels"]
                self.assertIn("・33 天", days)
                self.assertIn("第 2 天", days)
                self.assertIn("temple 名稱", days)
                self.assertIn("住：inn 名稱", days)
                self.assertEqual(r["plan"], {"stops": [["1", "temple"]], "stays": [["1", "inn"], ["2", "inn"]]})
                self.assertIn("第 2 天・1/2（五）", spots)
                self.assertIn("已定住宿 2 / 32 晚", hotels)
                self.assertEqual(r["maptoggle"], size == "phone")
                self.assertEqual(r["wider"], {"view-list": 0, "view-hotels": 0, "view-days": 0}, size)  # 長網址把頁面撐寬，手機上下滑時會左右飄
                card = " ".join(r["card"].split())
                order = ["已訂", "第 3 級", "（1 月，Claude 評估）", "理由", "1 月要注意", "注意一", "你的預訂", "日期 1/2（五）", "時段 18:30", "平台 現場",
                         "營業 9:00–17:00", "費用 條件", "大人 ¥500",
                         "小孩 ¥200 備註", "停留 1–1.5 小時 來源建議 依據", "其他 值", "Google 地圖", "官網", "B 3.5–3.6", "A 4.1", "來源：",
                         "時間 2099-01-12 查詢", "其餘查詢於 2099-01-10"]
                at = [card.find(text) for text in order]
                self.assertEqual(at, sorted(at), card)  # 固定項目照固定順序，其他項目接在後面
                self.assertNotIn(-1, at, card)
                self.assertNotIn("查證過程", card)
                self.assertNotIn("出處甲", card)  # 項目的出處不顯示
                self.assertEqual(r["pieces"], {
                    "redo": "來源：甲、甲 2099-01-12 查詢　其餘查詢於 2099-01-10",  # 同一個網址，查詢日期不同的另外列
                    "home": "來源：A：別名　查詢於 2099-01-10",  # 出發點不顯示評分，評分頁列在來源
                    "quoted": "第一句（附註。）第二句", "bare": "第一句。第二句",
                    "parens": "營業（官網）（夏季）9:00其他甲", "sameday": "日期1/2（五）入住"})
                self.assertGreater(r["layout"].pop("nameWidth"), 40, size)  # 選項名稱不被值擠成一字一行
                self.assertEqual(r["layout"], {"overlap": False, "wider": False, "page": 0}, size)  # 摘要結尾已經有句號（後面跟括號、引號也算）就不再補
                self.assertNotIn("評分頁", card)  # 評分那一列已經連出去、日期又和整筆相同的來源不重複列；官網按鈕連出去的那筆日期不同，照列
        cards = result["desktop"]["cards"]
        before = " ".join(cards["2098-11-01"]["text"].split())
        self.assertIn("出發倒數61天1/1（四）出發・33 天 32 晚", before)
        order = ["還有 3 件要訂", "盡早", "還沒訂的", "12/1（一）前", "周遊券", "開賣日 11/15・售票網 ↗", "12/5（五）渡輪開賣",
                 "看需要", "晚餐預約", "12/20 前，假日常客滿"]
        at = [before.find(t) for t in order]
        self.assertNotIn(-1, at, before)
        self.assertEqual(at, sorted(at), before)  # 沒寫 book_on 的最前面，看需要排最後；和左欄重複的日期拿掉
        for word in ("不用了", "機票", "2098"):
            self.assertNotIn(word, before)
        self.assertEqual(cards["2098-11-01"]["late"], [])
        # Markdown 連結轉成連結、不露出原始碼；相對路徑只留文字；其他文字照樣跳脫
        self.assertIn(["售票網\u00a0↗", "https://example.com/pass"], cards["2098-11-01"]["links"])
        self.assertIn(["申請頁\u00a0↗", "https://example.com/" + "a" * 60], cards["2098-11-01"]["links"])
        self.assertIn("售票網 ↗或筆記，<b>現場</b>", before)
        for day, r in cards.items():
            self.assertNotIn("](", r["text"], day)
        # 順序：過了 book_on 還沒訂 → 今天、明天到期的免費取消 → 沒寫 book_on 的、其餘依日期混排 → 看需要
        self.assertEqual(cards["2098-12-29"]["order"], ["已過 12/1（一）", "已過 12/5（五）", "12/29（一）", "12/30（二）", "盡早", "看需要", "看需要"])
        self.assertEqual(cards["2098-12-23"]["order"], ["已過 12/1（一）", "已過 12/5（五）", "盡早", "12/29（一）", "12/30（二）", "看需要", "看需要"])
        # 免費取消期限：7 天內才列；今天、明天到期用警示色，過了就不列
        self.assertNotIn("免費取消", cards["2098-12-22"]["text"].replace("12/29（一）機票免費取消到這天為止", ""))
        week = " ".join(cards["2098-12-23"]["text"].split())
        self.assertIn("盡早還沒訂的12/29（一）機票免費取消到這天為止12/30（二）inn 兩晚（條款 ↗）免費取消到這天為止・訂房網 ↗", week)
        self.assertIn(["條款\u00a0↗", "https://example.com/terms_(a)?d=2098-12-01&x=1"], cards["2098-12-23"]["links"])
        self.assertFalse([t for t in cards["2098-12-23"]["late"] if not t.startswith("已過")])
        self.assertEqual(cards["2098-12-29"]["late"][2:], ["12/29（一）", "12/30（二）"])
        self.assertIn("機票免費取消到今天為止", cards["2098-12-29"]["text"])
        self.assertIn("免費取消到明天為止", cards["2098-12-29"]["text"])
        self.assertNotIn("機票", cards["2098-12-30"]["text"])
        self.assertNotIn("免費取消", cards["2098-12-31"]["text"])
        road = result["phone"]["roads"]
        for name, r in road.items():
            self.assertEqual((r["errors"], r["injected"], r["wider"]), ([], False, 0), name)
        self.assertEqual((road["early"]["text"], road["after"]["text"], road["after"]["lines"]), ("", "", []))
        for name in ("soon", "bad"):  # 沒有資料、資料壞掉：只列連結
            self.assertEqual(road[name]["text"], "路況開車前看即時路況：即時路況\u00a0↗", name)
        fresh = road["fresh"]
        self.assertIn("路況・1/2（五）07:05 查封閉甲高速 東～西大雪・1/1 20:00 起・影響 1/2・公告\u00a0↗管制乙道 東～西", fresh["text"])
        self.assertIn("<img src=x>", fresh["text"])
        self.assertIn("乙縣的網站讀不到不是即時路況，沒標紅不代表能走。", fresh["text"])
        self.assertEqual((fresh["links"], fresh["late"]), (["https://example.com/notice", "https://example.com/live"], 0))
        self.assertEqual((fresh["lines"], fresh["legend"]), ([None, "8 6", None], True))
        # 沿高速公路畫，逆著單行方向也畫得出來；一般道路另外找；離路網太遠畫直線；座標壞掉只列在卡片
        self.assertEqual(fresh["drawn"], [[[35, 135.1], [35.001, 135.11], [35, 135.12]], [[35, 135], [35, 135.01]], [[35.5, 135.5], [35.6, 135.6]], None, None, None])
        # 接在路段中間就切在那裡，短的封路也畫得出來；只剩繞遠路的替代道路時畫直線，不把它標成封閉
        self.assertEqual((fresh["cut"], fresh["back"]), ([[35, 135.002], [35, 135.008]], [[35, 135.008], [35, 135.002]]))
        self.assertEqual(fresh["across"], [[35, 135.2025], [35, 135.21], [35, 135.2175]])
        self.assertEqual(fresh["detour"], [[35, 135.3], [35, 135.32]])
        self.assertEqual(fresh["beside"], [[35.4, 135], [35.403, 135.025], [35.4, 135.05]])
        self.assertEqual(fresh["via"], [[35.4, 135.1], [35.41, 135.125], [35.41, 135.125], [35.4, 135.15]])
        self.assertEqual(fresh["missing"], [[35.407, 135], [35.407, 135.02]])
        self.assertEqual(fresh["hairpin"], [[35.6, 135], [35.601, 135.006], [35.602, 135]])
        for name, km in (("carriageways", 5.5), ("fork", 3), ("dual", 3), ("junction", .4), ("pastJunction", 1.55),
                         ("crossing", .8), ("crossingFast", 1.8), ("loop", .8), ("sameJunction", .2), ("nearLimit", 3.976)):
            # 不開過頭再折回、不畫到岔路、分開的車道也沿路畫、端點剛過路口時不停在路口、
            # 端點偏向橫向的路或折回的彎道時不多畫那一段、兩端不接到同一個路口、接點離路的距離不算進繞路上限
            self.assertAlmostEqual(fresh[name]["km"], km, delta=.045, msg=name)
            self.assertTrue(fresh[name]["road"], name)
        self.assertIn("封閉路名不明 丙～丁", road["unnamed"]["text"])  # 漏寫路名：不能變成「沒有封路」
        self.assertNotIn("沒有封路", road["unnamed"]["text"])
        self.assertIn("封閉：甲高速 東～西", fresh["popup"])
        self.assertEqual((fresh["removed"]["lines"], fresh["removed"]["legend"]), ([], False))
        self.assertIn("路線上沒有封路", road["stale"]["text"])
        self.assertIn("已經 25 小時沒更新", road["stale"]["text"])
        self.assertEqual(result["phone"]["preload"], {"read": [3], "zoom": 3})  # 範圍極大的行程：預讀的縮放和地圖的最小縮放一致
        header = result["phone"]["header"]  # 窄畫面的頁首收成一行摘要
        self.assertEqual(header["before"]["closed"]["rows"], ["還有 22 天・2 件逾期未訂・共 5 件待辦"])
        self.assertEqual(header["due"]["closed"]["rows"], ["還有 3 天・2 件逾期未訂・共 7 件待辦", "封閉 1 處・管制 1 處・免費取消到期：今天 1 件、明天 1 件"])
        self.assertEqual((header["during"]["closed"]["day"], header["during"]["closed"]["rows"]),
                         ("第 2 天・第一站 temple 名稱・今晚住 inn 名稱", ["1 件逾期未訂・共 4 件待辦"]))
        self.assertEqual(header["during"]["jumped"], [1, "dayhead-1"])
        self.assertEqual(header["stale"]["closed"]["rows"][1], "路況 3 天沒更新・免費取消到期：今天 1 件、明天 1 件")
        self.assertEqual(header["after"]["closed"]["rows"], ["共 2 件待辦"])
        for name in ("before", "due", "during", "se"):
            r = header[name]
            with self.subTest(header=name):
                self.assertEqual([r[k]["expanded"] for k in ("closed", "open", "again")], ["false", "true", "false"])  # 鍵盤 Enter、空白鍵
                self.assertEqual([r[k]["cards"] for k in ("closed", "open", "again")], [False, True, False])
                self.assertEqual(r["kept"], "sum-more true")
                self.assertGreaterEqual(r["closed"]["height"], 44)
                self.assertTrue(all(r["closed"][k] for k in ("tabs", "map", "plan")), r["closed"])  # 不用滑就看得到分頁、整張地圖、行程開頭
        self.assertEqual((header["wide"]["closed"]["line"], header["wide"]["closed"]["cards"]), (False, True))
        search = result["phone"]["search"]
        self.assertEqual(search["errors"], [])
        both = ["garden", "temple"]
        self.assertEqual((search["all"]["rows"], search["all"]["pool"]), (both, both))
        self.assertEqual((search["folded"]["rows"], search["folded"]["saved"]), ([], '["測試縣"]'))
        for key, ids in (("name", ["garden"]), ("local", ["temple"]), ("region", both), ("cat", both), ("both", ["garden"]), ("none", []), ("hotel", [])):
            self.assertEqual((search[key]["rows"], search[key]["pool"]), (ids, ids), key)  # 全形、縣／県；收合的地區有結果就展開，地圖跟著篩
            self.assertEqual(search[key]["saved"], '["測試縣"]', key)
        self.assertIn("景點裡找不到「查無此地」", search["none"]["empty"])
        self.assertNotIn("住宿清單", search["none"]["empty"])
        self.assertIn("「住宿清單」裡有 1 個符合", search["hotel"]["empty"])
        self.assertEqual((search["searchFold"]["rows"], search["searchFold"]["saved"]), ([], '["測試縣"]'))
        self.assertEqual({k: search["cleared"][k] for k in ("rows", "pool", "clear", "focus")}, {"rows": [], "pool": both, "clear": False, "focus": "q"})  # 恢復收合
        self.assertIn("有 1 個景點符合「temple」，但被其他篩選條件", search["filtered"]["empty"])
        self.assertEqual(search["othersCleared"]["rows"], ["temple"])
        self.assertEqual((search["allCleared"]["rows"], search["allCleared"]["q"]), (both, ""))
        self.assertEqual(search["composing"], [[], ["temple"]])
        self.assertGreaterEqual(search["size"], 16)
        self.assertEqual(search["esc"], "")
        self.assertEqual(len(search["helpSize"]), 3)
        for width, height, title in search["helpSize"]:
            self.assertEqual(width, height)
            self.assertLessEqual(height, title * 1.5, "「？」的圓圈比標題字大太多")
        for view, got in search["help"].items():
            self.assertEqual(got, ["false,false", "true,true", "false,false", "false,false"], view)
        self.assertTrue(search["lodgingNote"])
        self.assertTrue(search["emptyPlan"])
        self.assertTrue(search["firstStop"])
        self.assertEqual(search["switched"], [True, True, ["temple"]])
        self.assertEqual(search["top"], [True, 0])
        self.assertTrue(search["same"])
        offline = result["phone"]["offline"]  # 外部網站都連不到：行程和圖釘照樣看得到
        self.assertEqual((offline["plan"], offline["errors"]), (result["phone"]["plan"], []))
        self.assertGreater(offline["pins"], 0)
        self.assertIn("明天出發", cards["2098-12-31"]["text"])
        self.assertNotIn("12/5（五）前", before)
        self.assertEqual(cards["2098-12-31"]["late"], ["已過 12/1（一）", "已過 12/5（五）"])  # 看需要的過了 book_on 也不警示
        self.assertIn("今天・第 2 天", cards["2098-12-31"]["nextDay"])  # 頁面開著過夜，回到頁面時重算
        during = " ".join(cards["2099-01-02"]["text"].split())
        self.assertIn("今天・第 2 天，1/2（五）", during)
        self.assertIn("第一站temple 名稱", during)
        self.assertIn("今晚住 inn 名稱", during)
        self.assertNotIn("周遊券", during)  # 使用日過了就不列
        self.assertIn("渡輪", during)  # 跨好幾天的，最後一天前都列
        self.assertEqual(cards["2099-01-02"]["focused"], "dayhead-1")  # 跳過去後焦點在那天的標題
        self.assertEqual(cards["2099-01-02"]["activeDay"], 1)
        self.assertNotIn("出發倒數", cards["2099-02-10"]["text"])
        self.assertNotIn("今天", cards["2099-02-10"]["text"])
        self.assertIn("還沒訂的", cards["2099-02-10"]["text"])  # 沒有使用日的還列著
        look = result["phone"]["appearance"]  # 系統是深色
        self.assertTrue(look["button"])  # 手機上「外觀」按鈕在畫面裡
        self.assertEqual({k: look["system"][k] for k in ("dark", "attr", "saved", "open")}, {"dark": True, "attr": None, "saved": None, "open": False})
        self.assertEqual({k: look["light"][k] for k in ("dark", "attr", "saved", "open")}, {"dark": False, "attr": "light", "saved": "light", "open": True})
        self.assertNotEqual(look["light"]["bg"], look["system"]["bg"])
        self.assertFalse(look["closed"]["open"])  # Esc 關掉選單
        self.assertEqual((look["reloaded"]["dark"], look["reloaded"]["bg"]), (False, look["light"]["bg"]))  # 重新整理照舊，檢視器的 data-theme 不蓋過
        self.assertEqual({k: look["auto"][k] for k in ("dark", "attr", "saved")}, {"dark": True, "attr": None, "saved": None})
        self.assertEqual(look["system"]["fonts"], [])  # 標準版型不載入版型字體
        keys = ("dark", "attr", "saved", "tpl", "savedTpl", "fonts", "modes", "loNote")
        town = {"dark": False, "attr": "light", "saved": None, "tpl": "town", "savedTpl": "town", "fonts": ["font-town-0"], "modes": False, "loNote": True}
        self.assertEqual({k: look["town"][k] for k in keys}, town)
        self.assertEqual({k: look["townReloaded"][k] for k in keys if k not in ("modes", "loNote")}, {k: town[k] for k in town if k not in ("modes", "loNote")})
        self.assertEqual({k: look["standard"][k] for k in keys}, {"dark": True, "attr": None, "saved": None, "tpl": None, "savedTpl": None,
                                                                 "fonts": ["font-town-0"], "modes": True, "loNote": False})
        self.assertEqual(look["popup"], "dialog")
        self.assertFalse(look["tabbedOut"]["open"])
        self.assertFalse(look["escOnButton"]["open"])
        self.assertEqual((look["synced"]["attr"], look["synced"]["dark"]), ("light", False))  # 其他分頁改了跟著換
        self.assertEqual((look["blocked"]["attr"], look["blocked"]["tpl"], look["blocked"]["dark"]), ("dark", None, True))
        looks = result["phone"]["savedLooks"]  # 外觀也存在 artifact 資料庫
        synced = "記在 claude.ai 上，用其他裝置打開這頁也一樣。"
        self.assertEqual(looks["fromDb"], {"attr": "light", "tpl": "index", "savedTpl": "index", "note": synced, "writes": [], "lastAt": None})
        self.assertEqual(looks["newerLocal"], {"attr": "light", "tpl": None, "savedTpl": None, "note": synced, "writes": [["light", ""]], "lastAt": "2099-01-03T00:00:00Z"})
        self.assertEqual(looks["oldLocal"]["writes"], [["light", ""]])  # 這版以前選的也寫進資料庫
        self.assertEqual((looks["picked"]["attr"], looks["picked"]["writes"]), ("dark", [["dark", ""]]))
        self.assertEqual((looks["bad"]["attr"], looks["bad"]["tpl"]), (None, None))  # 看不懂的值當成預設
        self.assertEqual(looks["ahead"]["writes"], [["dark", ""]])
        self.assertEqual((looks["migrated"]["attr"], looks["migrated"]["writes"]), ("light", []))
        self.assertEqual((looks["noTime"]["attr"], looks["noTime"]["writes"]), ("light", [["light", ""]]))
        self.assertEqual((looks["olderDb"]["attr"], looks["olderDb"]["writes"]), ("dark", [["dark", ""]]))  # 瀏覽器的晚 0.5 秒：寫回資料庫
        self.assertEqual(looks["ahead"]["lastAt"], "2099-01-02T00:00:00.001Z")  # 資料庫的再加 1 毫秒
        self.assertEqual((looks["failed"]["attr"], looks["failed"]["note"]), ("dark", "記在這台裝置的瀏覽器裡。"))  # 寫不進資料庫就不說記在 claude.ai
        self.assertEqual(looks["fresh"]["note"], "選了會記在 claude.ai 上，用其他裝置打開這頁也一樣。")  # 還沒寫入，不說已經記了
        self.assertEqual((looks["retried"]["writes"], looks["retried"]["notes"], looks["retried"]["note"]), ([["dark", ""]], ["正在存到 claude.ai…"], synced))
        self.assertEqual((looks["pickedWhileRetrying"]["writes"][-1], looks["pickedWhileRetrying"]["maxBusy"]), (["light", ""], 1))
        writing = looks["pickedWhileWriting"]  # 第一筆寫入途中又選：寫完第二筆才說已存
        self.assertEqual(writing["writes"], [["dark", ""], ["light", ""]])
        self.assertEqual([n for n, text in writing["trace"] if text == synced], [2])
        self.assertEqual((looks["hung"]["writes"], looks["hung"]["note"]), ([["light", ""]], synced))
        self.assertEqual((looks["late"]["writes"], looks["late"]["note"]), ([["light", ""], ["dark", ""], ["light", ""]], synced))
        self.assertEqual((looks["slowNetwork"]["writes"], looks["slowNetwork"]["note"]), ([["dark", ""], ["light", ""], ["light", ""]], synced))
        self.assertEqual((looks["lateAfterRemote"]["writes"], looks["lateAfterRemote"]["note"]), ([["dark", ""], ["auto", "index"]], synced))
        self.assertEqual((looks["lateOnly"]["writes"], looks["lateOnly"]["note"]), ([["dark", ""]], synced))
        self.assertEqual((looks["failedThenRemote"]["notes"][-1], looks["failedThenRemote"]["tpl"], looks["failedThenRemote"]["note"]),
                         ("記在這台裝置的瀏覽器裡。", "index", synced))
        self.assertEqual((looks["early"]["attr"], looks["early"]["writes"], looks["early"]["lastAt"]), ("dark", [["dark", ""]], "2199-01-02T00:00:00.001Z"))
        self.assertEqual((looks["otherTab"]["writes"], looks["otherTab"]["lastAt"]), ([["dark", ""], ["light", ""]], "2199-01-01T00:00:00.001Z"))
        self.assertEqual((looks["otherTabWhileWriting"]["writes"], looks["otherTabWhileWriting"]["note"]), ([["dark", ""]], "記在這台裝置的瀏覽器裡。"))
        self.assertEqual((looks["numeric"]["attr"], looks["numeric"]["writes"]), ("light", [["light", ""]]))
        hit = result["phone"]["hit"]  # 按鈕按得到的範圍（docs/tripmap-hig.md）
        self.assertEqual(hit["small"], [])
        for key in ("#tiersel", "#view-list", "chipbtn", "star", "addbtn", "morebtn", "mc-group all", "sb", "jump", "toast", "#plan-import-cancel", "chipbtn.clear", "#sum-more", "helpbtn", "#q", "#q-x"):
            self.assertIn(key, " ".join(hit["seen"]))  # 真的量到，不是全被略過
        self.assertEqual(hit["edges"], [[True, True]] * 10)
        self.assertLessEqual(hit["wide"], 0)
        self.assertEqual(len(hit["options"]), 5)
        for template, color, background in hit["options"]:  # 推薦度選單的選項不是白底白字
            with self.subTest(template=template):
                self.assertNotIn(background, ("rgba(0, 0, 0, 0)", color))
        narrow = result["phone"]["narrow"]
        self.assertGreater(narrow["seen"], 6)
        self.assertEqual((narrow["split"], narrow["wider"]), ([], 0))
        photos = result["phone"]["photos"]  # 看過的照片、底圖存在瀏覽器，第二次打開不再下載；整理時只刪這趟旅程用不到的
        self.assertEqual(photos["first"], ["blob:", {"gl": True, "drawn": True, "hit": 0, "fail": 0}])  # 向量底圖畫得出來
        self.assertEqual(photos["second"][0], "blob:")
        self.assertGreater(photos["second"][1]["hit"], 0)
        self.assertEqual(photos["firstDownloads"][0], 1)
        self.assertGreater(photos["firstDownloads"][1], 0)
        self.assertEqual(photos["secondDownloads"], [0, 0])
        self.assertEqual(photos["keys"], ["other-trip:photos/a.webp", "test:", "test:base/data.txt",  # test: 是記使用時間的那筆
                                          "test:photos/new.webp", "test:photos/temple.webp"])  # 太久沒用的 old.webp、舊版底圖刪掉，剛用過的留著
        self.assertEqual(photos["broken"], {"width": 1, "downloads": 1, "again": 1})  # 壞掉的重新下載並存好，再開不再下載
        self.assertEqual(photos["badPhoto"], 2)  # 檔案本身就壞了：重新下載一次就停
        self.assertTrue(photos["sea"])
        self.assertTrue(photos["gone"])
        self.assertEqual(photos["sync"], {"dz": 1, "dc": True, "scaled": False})
        # 主機不支援 Range、第一次讀失敗：等一下再讀，整個檔只下載一次，讀到的存起來，再開不再下載
        self.assertEqual((photos["whole"]["gl"], photos["whole"]["drawn"], photos["whole"]["times"], photos["whole"]["again"]), (True, True, 1, True))
        saved = result["desktop"]["saved"]
        self.assertEqual(saved["local"], {"stops": [], "stays": []})
        self.assertEqual(saved["remote"], {"stops": [], "stays": [["0", "inn"]]})
        self.assertEqual(saved["newerLocal"], {"stops": [], "stays": []})
        self.assertEqual(saved["halfSecond"], {"stops": [], "stays": []})
        self.assertEqual(saved["fallback"], result["desktop"]["plan"])
        self.assertEqual(saved["fallbackWrites"], 0)
        ahead, after = result["desktop"]["clocks"]["ahead"], "2199-01-01T00:00:00.00"  # 另一台裝置的時鐘較快：每次改動仍比它晚
        self.assertEqual((ahead["stars"], ahead["moved"], ahead["undone"]), (after + "1Z", after + "1Z", after + "2Z"))
        self.assertEqual(ahead["writes"], [["plan/itinerary", after + "2Z"], ["plan/stars", after + "1Z"]])
        self.assertEqual(result["desktop"]["clocks"]["noTime"], "已連上 claude.ai，Claude 讀得到")
        transfer = result["desktop"]["transfer"]
        self.assertTrue(transfer["oneLine"])
        self.assertIn("完整字串", transfer["malformed"])
        self.assertIn("目前地圖不符", transfer["otherTrip"])
        self.assertIn("缺少行程中的地點", transfer["missing"])
        for unchanged in ("rejected", "undone"):
            self.assertEqual(transfer[unchanged], transfer["before"])
        self.assertEqual(transfer["sourceCards"], {"stops": [["3", "temple"], ["3", "garden"]],
                                                    "stays": [["3", "inn"], ["4", "inn"]]})
        for restored in ("imported", "reloaded"):
            self.assertEqual(transfer[restored], transfer["sourceCards"])

    def test_han_variants(self):
        """搜尋用的漢字表：兩字一組、不重複，換過去的字不會又被換成別的。"""
        table = render.HAN_VARIANTS
        self.assertEqual(len(table) % 2, 0)
        old, new = table[::2], table[1::2]
        self.assertEqual(len(set(old)), len(old))
        self.assertFalse(set(old) & set(new))
        self.assertIn(("縣", "県"), set(zip(old, new)))

    def test_dates_text(self):
        self.assertEqual(render.dates_text("2099-01-03", "2099-01-08"), "2099 年 1 月 3 日至 8 日，共 6 天。")
        self.assertEqual(render.dates_text("2098-12-30", "2099-01-02"), "2098 年 12 月 30 日至 2099 年 1 月 2 日，共 4 天。")


class BasemapToolTest(unittest.TestCase):
    """底圖工具裡不必真的畫圖就能測的部分。"""

    def test_latest_build_stops_when_there_is_no_network(self):
        class Error(Exception):
            pass
        calls = []

        def get(url, **kwargs):
            calls.append(url)
            raise Error("沒有網路")
        fake = types.SimpleNamespace(get=get, RequestException=Error)
        with mock.patch.dict(sys.modules, {"requests": fake}), self.assertRaises(common.Problem) as caught:
            basemap_tiles.latest_build(date(2099, 1, 15))
        self.assertIn("連不上 build.protomaps.com", str(caught.exception))
        self.assertEqual(len(calls), 2)  # 不會試滿 15 天
        answers = iter([Error("暫時斷線"), types.SimpleNamespace(status_code=404), types.SimpleNamespace(status_code=206)])

        def flaky(url, **kwargs):
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer
        fake.get = flaky
        with mock.patch.dict(sys.modules, {"requests": fake}):
            self.assertEqual(basemap_tiles.latest_build(date(2099, 1, 15)), "20990113")

    @unittest.skipUnless(importlib.util.find_spec("mapbox_vector_tile") and importlib.util.find_spec("PIL"), "沒有底圖工具的套件")
    def test_preview_ignores_the_tiles_near_spots(self):
        """預覽圖只用外圍、細緻兩組：景點附近那組只有幾塊，拿它的縮放畫的話其他地方都是海。"""
        import mapbox_vector_tile
        from PIL import Image
        land = gzip.compress(mapbox_vector_tile.encode([{"name": "earth", "features": [
            {"geometry": "POLYGON ((0 0, 4096 0, 4096 4096, 0 4096, 0 0))", "properties": {}}]}]))
        box = [-1, -1, 1, 1]
        self.assertIsNone(basemap_tiles.preview({"d": {(12, 2048, 2048): land}}, box))
        image = Image.open(io.BytesIO(basemap_tiles.preview({"w": {(0, 0, 0): land}, "d": {(12, 2048, 2048): land}}, box))).convert("RGB")
        r, g, b = image.getpixel((image.width // 2, image.height // 2))
        self.assertGreater(r, 235)  # 陸地色（海的紅色只有 211）

    @unittest.skipUnless(importlib.util.find_spec("mapbox_vector_tile"), "沒有 mapbox-vector-tile（準備底圖時才裝）")
    def test_slim_keeps_only_what_the_page_draws(self):
        import mapbox_vector_tile
        raw = mapbox_vector_tile.encode([
            {"name": "roads", "features": [{"geometry": "LINESTRING (0 0, 10 10)", "properties": {"kind": "highway", "name": "某路", "kind_detail": "motorway"}},
                                           {"geometry": "POINT (5 5)", "properties": {"kind": "highway"}}]},
            {"name": "boundaries", "features": [{"geometry": "LINESTRING (0 0, 10 10)", "properties": {"kind": "region"}},
                                                {"geometry": "LINESTRING (0 0, 20 20)", "properties": {"kind": "county"}}]},
            {"name": "pois", "features": [{"geometry": "POINT (1 1)", "properties": {"kind": "cafe"}}]},
            {"name": "places", "features": [{"geometry": "POINT (1 1)", "properties": {"kind": "locality"}}]}])
        tile = mapbox_vector_tile.decode(gzip.decompress(basemap_tiles.slim(raw)))
        self.assertEqual(list(tile), ["roads", "boundaries"])  # 文字、POI 不畫：地名由頁面另外畫
        self.assertEqual([f["properties"] for f in tile["boundaries"]["features"]], [{"kind": "region"}])  # 給旅行手冊的地圖用
        self.assertEqual([f["properties"] for f in tile["roads"]["features"]], [{"kind": "highway", "kind_detail": "motorway"}])
        self.assertIsNone(basemap_tiles.slim(mapbox_vector_tile.encode([{"name": "pois", "features": [{"geometry": "POINT (1 1)", "properties": {}}]}])))
        self.assertIsNone(basemap_tiles.slim(b""))

    @unittest.skipUnless(importlib.util.find_spec("mapbox_vector_tile"), "沒有 mapbox-vector-tile（準備底圖時才裝）")
    def test_detail_stops_at_the_budget(self):
        """景點附近照縮放由低到高加，加上下一級就超過上限時，那級起不取（不會只取一級的一部分）。"""
        import mapbox_vector_tile
        # 每張內容不同（相同的只算一份）
        raw = lambda n: mapbox_vector_tile.encode([{"name": "earth", "features": [{"geometry": f"POLYGON ((0 0, {n} 0, {n} {n}, 0 0))", "properties": {}}]}])
        src = types.SimpleNamespace(tile=lambda z, x, y: raw(z * 100 + x * 10 + y))
        size = basemap_tiles.packed_size({(0, 0, 0): basemap_tiles.slim(raw(1200))})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            got = basemap_tiles.fetch_set(src, {12: [(0, 0)], 13: [(0, 0), (0, 1)], 14: [(0, 0), (1, 0)]}, budget=size * 4)
        self.assertEqual(sorted(got), [(12, 0, 0), (13, 0, 0), (13, 0, 1)])
        self.assertIn("地圖頁 z14", out.getvalue())
        self.assertIn("整個底圖檔會超過 16 MB", out.getvalue())  # 說整個檔的上限，不是剩下的空間

    @unittest.skipUnless(importlib.util.find_spec("pmtiles"), "沒有 pmtiles（準備底圖時才裝）")
    def test_order_keeps_neighbours_together(self):
        """先照縮放，同一級沿 Hilbert 曲線：相鄰的圖磚接在一起。"""
        tiles = {(z, x, y): b"" for z in (2, 1) for x in range(2) for y in range(2)}
        keys = [k for k, _ in basemap_tiles.order(tiles)]
        self.assertEqual([k[0] for k in keys], [1] * 4 + [2] * 4)
        for group in (keys[:4], keys[4:]):
            self.assertTrue(all(abs(a[1] - b[1]) + abs(a[2] - b[2]) == 1 for a, b in zip(group, group[1:])), group)

    @unittest.skipUnless(importlib.util.find_spec("shapely"), "沒有 shapely（畫底圖時才裝）")
    def test_merge_lines_keeps_a_single_segment(self):
        from shapely.geometry import LineString
        self.assertEqual(basemap_tiles.merge_lines([LineString([(0, 0), (1, 1)])]).geom_type, "LineString")
        merged = basemap_tiles.merge_lines([LineString([(0, 0), (1, 1)]), LineString([(1, 1), (2, 2)])])
        self.assertEqual(merged.geom_type, "LineString")


def browse(page: Path) -> dict:
    """用 test_page.js 在瀏覽器打開地圖頁，回傳它印的 JSON。沒有 node 時回傳 {"skip": 原因}。"""
    if not shutil.which("node"):
        return {"skip": "沒有 node"}
    with as_file(files("seasoningway.tripmap").joinpath("test_page.js")) as script:
        run = subprocess.run(["node", str(script), str(page)],
                             capture_output=True, encoding="utf-8", timeout=180)
    lines = run.stdout.strip().splitlines()
    if not lines:
        return {"error": run.stderr.strip()[-2000:] or f"node 結束碼 {run.returncode}"}
    return json.loads(lines[-1])


def load_tests(loader, tests, pattern):
    """加上駕車試算、路網和底圖範圍的 doctest。"""
    for module in (plan_drive, roads, basemap_tiles):
        tests.addTests(doctest.DocTestSuite(module))
    return tests
