"""驗證輸出、升級與四種快取指令。"""
import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock
from http.client import IncompleteRead
from urllib.error import HTTPError

from seasoningway import cli, config, fetch, records
from seasoningway.common import Problem
from seasoningway.tripmap import basemap_tiles, place_ids, plan_drive, roads

CHECK_HOSTS = basemap_tiles.check_hosts  # setUp 把它換成不連網的假函式，測它本身時用原本的

TODAY = date(2098, 11, 17)
SLUG = "2099-01-example-city"
DEMO = Path(__file__).with_name("fixtures") / "demo"


class StageTwoTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = tmp / "repo"
        shutil.copytree(DEMO, self.root, ignore=shutil.ignore_patterns("out"))
        self.trip = self.root / "trips" / SLUG
        self.cache = self.trip / "cache"
        self.hosts = self.enterContext(mock.patch.object(basemap_tiles, "check_hosts"))  # 不連網

    def run_cli(self, *args, expect=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args), root=self.root, today=TODAY)
        output = out.getvalue() + err.getvalue()
        self.assertEqual(code, expect, output)
        return output

    def write(self, relative, text):
        target = self.trip / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        return target

    def json(self, relative, data):
        return self.write(relative, json.dumps(data, ensure_ascii=False))

    def map_settings(self):
        self.json("map/config.json", {"$schema": records.schema_url("map"),
                  "title": "測試", "short_title": "測試", "storage_prefix": "test", "home": "old-town",
                  "categories": [{"id": "sight", "glyph": "景", "name": "景點"}, {"id": "car", "glyph": "車", "name": "租車"}],
                  "season": {"label": "冬", "tiers": {str(i): "範例" for i in range(1, 6)}},
                  "drive": {"max_hours": 4},
                  "basemap": {"wide": [7, 0, 1, 0, 1], "fine": [8, 0, 1, 0, 1]}})

    def to_v3(self):
        path = self.root / "seasoningway.toml"
        path.write_text(path.read_text(encoding="utf-8").replace(f"format = {config.FORMAT}", "format = 3"), encoding="utf-8")
        for source in records.record_paths(self.trip):
            data = json.loads(source.read_text(encoding="utf-8"))
            data.pop("$schema")
            source.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def test_render_validates_before_writing_and_preserves_previous_output(self):
        self.run_cli("render")
        path = self.root / "out" / SLUG / "itinerary.md"
        rendered = path.read_bytes()
        self.assertIn(f"../../trips/{SLUG}/research/lodging.md", rendered.decode("utf-8"))
        self.assertIn("../profile/preferences.md", (self.root / "out/index.md").read_text(encoding="utf-8"))
        self.write("budget.json", "{")
        self.assertIn("JSON 格式錯誤", self.run_cli("render", SLUG, expect=1))
        self.assertEqual(path.read_bytes(), rendered)
        self.assertFalse((self.trip / "itinerary.md").exists())

    def test_migrate_v3_adds_schema_and_moves_caches(self):
        self.to_v3()
        budget = self.write("budget.json", '{"rates":[],"items":[],"test_number": 0.1234567890123456789}')
        self.write("map/roads.txt", "roads")
        self.json("map/roads.json", {"snap": {}})
        self.json("map/base/tiles.json", {"ranges": {}})
        self.json("map/place_ids.json", {"ids": {}})
        self.json("map/published.json", {"slug": "example", "version": "old", "include": ["index.html"], "files": {}})
        self.write("map/index.html", '<html>const BASE = {}; const DATA = {}; <div id="view-days"></div></html>')
        self.write("bookings.md", "<!-- 由 seasoningway 產生，請勿手動編輯。 -->\n")
        custom = self.write("budget.md", "# 手寫筆記\n")
        self.write("extra.md", "[預訂](bookings.md)、[bookings.md](bookings.md)\n")
        self.run_cli("migrate")
        self.assertEqual(config.load_config(self.root).format, config.FORMAT)
        for path in records.record_paths(self.trip):
            kind = records.record_kind(path.relative_to(self.root).as_posix())
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["$schema"], records.schema_url(kind))
        self.assertIn("0.1234567890123456789", budget.read_text(encoding="utf-8"))
        for name in ("roads.txt", "roads.json", "base/tiles.json", "place_ids.json"):
            self.assertTrue((self.cache / name).is_file(), name)
            self.assertFalse((self.trip / "map" / name).exists(), name)
        state = json.loads((self.trip / "map/published.json").read_text(encoding="utf-8"))
        self.assertEqual(state, {"$schema": records.schema_url("published"), "slug": "example", "version": "old", "inputs": {}})
        self.assertFalse((self.trip / "map/index.html").exists())
        self.assertFalse((self.trip / "bookings.md").exists())
        self.assertTrue(custom.is_file())
        self.assertEqual((self.trip / "extra.md").read_text(encoding="utf-8"), "[預訂](bookings.json)、[bookings.json](bookings.json)\n")
        self.assertFalse((self.root / "out").exists())
        self.run_cli("migrate")

    def test_migrate_conflicting_cache_leaves_format_and_records_intact(self):
        self.to_v3()
        old = self.write("map/roads.txt", "v3")
        existing = self.write("cache/roads.txt", "v4")
        self.assertIn("整合兩份快取", self.run_cli("migrate", expect=1))
        self.assertEqual(old.read_text(encoding="utf-8"), "v3")
        self.assertEqual(existing.read_text(encoding="utf-8"), "v4")
        self.assertEqual(config.load_config(self.root).format, 3)
        self.assertNotIn("$schema", (self.trip / "budget.json").read_text(encoding="utf-8"))

    def test_fetch_drive_reports_and_keeps_previous_on_failure(self):
        self.map_settings()
        pickup = json.loads((self.trip / "places/old-town.json").read_text(encoding="utf-8"))
        pickup.update({"rental": "pickup", "categories": ["car"]})
        self.json("places/old-town.json", pickup)
        self.json("itinerary.json", {"$schema": records.schema_url("itinerary"), "days": [
            {"date": "2099-01-15", "places": ["old-town", "riverside-path"]}]})
        with mock.patch.object(plan_drive, "route", return_value={"distance": 32000, "duration": 3600, "legs": []}) as route, \
                mock.patch.object(plan_drive.time, "sleep"):
            output = self.run_cli("fetch", SLUG, "drive")
        route.assert_called_once()
        path = self.cache / "drive.txt"
        original = path.read_bytes()
        self.assertIn("合計 32 km", output)
        self.assertIn(TODAY.isoformat(), original.decode("utf-8"))
        with mock.patch.object(plan_drive, "route", side_effect=OSError("offline")):
            self.assertIn("offline", self.run_cli("fetch", SLUG, "drive", expect=1))
        self.assertEqual(path.read_bytes(), original)

    def test_fetch_place_ids_saves_each_result_and_limits_lookups(self):
        self.map_settings()
        cached = self.json("cache/place_ids.json", {"ids": {"old-town": "example-existing"}})
        initial = cached.read_bytes()
        found = [{"id": "example-candidate", "location": {"latitude": 30.02, "longitude": 140.04},
                  "displayName": {"text": "範例景點"}, "formattedAddress": "範例地點"}]
        error = HTTPError("https://example.invalid", 429, "quota", None, None)
        with mock.patch.object(place_ids, "search", side_effect=[found, error]), mock.patch.object(place_ids.time, "sleep"):
            output = self.run_cli("fetch", SLUG, "place-ids", "--all", expect=1)
        self.assertIn("429", output)
        self.assertIn("--ids old-town riverside-path", output)  # 只列還沒查的
        self.assertEqual(json.loads(cached.read_bytes())["ids"], {"old-town": "example-existing", "example-temple": "example-candidate"})
        cached.write_bytes(initial)
        with mock.patch.object(place_ids, "search", side_effect=TimeoutError("逾時")):
            self.assertIn("已查完 0 個", self.run_cli("fetch", SLUG, "place-ids", "--ids", "example-temple", expect=1))
        self.assertEqual(cached.read_bytes(), initial)
        with mock.patch.object(place_ids, "search", side_effect=[found, IncompleteRead(b"")]), mock.patch.object(place_ids.time, "sleep"):
            output = self.run_cli("fetch", SLUG, "place-ids", "--ids", "example-temple", "old-town", "--accept", "old-town",
                                  "--accept", "example-temple", expect=1)
        self.assertIn("已查完 1 個", output)
        self.assertEqual(output.count("--accept"), 1)  # 只帶還沒查的
        cached.write_bytes(initial)
        broken = [{"id": "no-location"}, {"id": "null-location", "location": {"latitude": None, "longitude": None}}, {"location": found[0]["location"]}, {"id": "no-name", "location": found[0]["location"]}]
        with mock.patch.object(place_ids, "search", return_value=broken), mock.patch.object(place_ids.time, "sleep"):
            self.assertIn("沒有名稱", self.run_cli("fetch", SLUG, "place-ids", "--ids", "example-temple"))  # 缺欄位的略過
        self.assertEqual(json.loads(cached.read_bytes())["ids"]["example-temple"], "no-name")
        with mock.patch.object(place_ids, "search", side_effect=AttributeError("list")):
            self.assertIn("--ids example-temple", self.run_cli("fetch", SLUG, "place-ids", "--ids", "example-temple", expect=1))
        cached.write_bytes(initial)
        with mock.patch.object(place_ids, "search") as search, mock.patch.object(place_ids, "MAX_LOOKUPS", 2):
            self.assertIn("超過單次上限 2 個", self.run_cli("fetch", SLUG, "place-ids", "--all", expect=1))
        search.assert_not_called()  # 超過上限：一個都不查，不耗額度
        with mock.patch.object(place_ids, "search", return_value=found), mock.patch.object(place_ids.time, "sleep"):
            self.run_cli("fetch", SLUG, "place-ids", "--ids", "example-temple")
        state = json.loads(cached.read_bytes())
        self.assertEqual(state["ids"], {"old-town": "example-existing", "example-temple": "example-candidate"})
        self.assertNotIn("formattedAddress", state)
        self.assertIn("找不到地點", self.run_cli("fetch", SLUG, "place-ids", "--ids", "unknown", expect=1))

    def test_fetch_roads_installs_both_files_and_rejects_partial_results(self):
        self.map_settings()
        pbf = self.write("test.osm.pbf", "fixture placeholder")

        def partial(argv, *, output):
            (output / "roads.txt").write_text("test roads", encoding="utf-8")
            return 0

        with mock.patch.object(roads, "main", side_effect=partial):
            self.assertIn("沒有產生 roads.json", self.run_cli("fetch", SLUG, "roads", "--pbf", str(pbf), expect=1))
        self.assertFalse((self.cache / "roads.txt").exists())

        def produce(argv, *, output):
            partial(argv, output=output)
            (output / "roads.json").write_text('{"snap":{}}', encoding="utf-8")
            self.assertEqual(argv[-1], "2098-11-16")
            return 0

        with mock.patch.object(roads, "main", side_effect=produce):
            self.run_cli("fetch", SLUG, "roads", "--pbf", str(pbf), "--date", "2098-11-16")
        self.assertTrue((self.cache / "roads.txt").is_file())
        self.assertTrue((self.cache / "roads.json").is_file())
        with mock.patch.object(roads, "main", side_effect=ModuleNotFoundError(name="osmium")):
            self.assertIn("需要 osmium", self.run_cli("fetch", SLUG, "roads", "--pbf", str(pbf), expect=1))

    def test_fetch_basemap_replaces_cache_only_after_complete_refresh(self):
        self.map_settings()
        rail = self.json("rail.json", {"features": []})
        work = self.root.parent / "work"
        before = self.write("cache/base/tiles.json", "old tiles")

        def produce(argv, *, output):
            self.assertEqual(argv[1:], [str(work.resolve()), "--rail", str(rail), "--date", "20981116"])
            output.mkdir()
            (output / "tiles.json").write_text("new tiles", encoding="utf-8")
            return 0

        args = ("fetch", SLUG, "basemap", "--rail", str(rail), "--work", str(work), "--date", "20981116")
        self.enterContext(mock.patch.object(fetch, "prepare_basemap_tools"))
        with mock.patch.object(basemap_tiles, "main", produce):
            self.assertIn("缺少 tiles.json、places.json 或 data.bin", self.run_cli(*args, expect=1))
            self.assertEqual(before.read_text(encoding="utf-8"), "old tiles")

        def complete(argv, *, output):
            produce(argv, output=output)
            (output / "places.json").write_text("[]", encoding="utf-8")
            (output / "data.bin").write_bytes(b"")
            return 0

        with mock.patch.object(basemap_tiles, "main", complete):
            self.run_cli(*args)
        self.assertEqual(before.read_text(encoding="utf-8"), "new tiles")
        self.assertTrue((self.cache / "base/places.json").is_file())

    def test_fetch_basemap_needs_no_rail_file_or_date(self):
        """日本以外沒有 N02：不給 --rail、--date 也能畫，底圖工具自己取 OSM 的鐵路和最近的建置。"""
        self.map_settings()
        work = self.root.parent / "work"
        seen = []

        def produce(argv, *, output):
            seen.append(argv[1:])
            output.mkdir()
            (output / "tiles.json").write_text("{}", encoding="utf-8")
            (output / "places.json").write_text("[]", encoding="utf-8")
            (output / "data.bin").write_bytes(b"")
            return 0

        with mock.patch.object(basemap_tiles, "main", produce), mock.patch.object(fetch, "prepare_basemap_tools") as prepare:
            self.run_cli("fetch", SLUG, "basemap", "--work", str(work))
            self.run_cli("fetch", SLUG, "basemap")  # 不給 --work：用使用者家目錄下的快取，不放進資料 repo
            self.hosts.side_effect = Problem("連不上 build.protomaps.com")  # 先檢查網域，連不上就不裝套件、不抓
            self.assertIn("連不上 build.protomaps.com", self.run_cli("fetch", SLUG, "basemap", expect=1))
        self.assertTrue((self.cache / "base/tiles.json").is_file())
        self.assertEqual(seen, [[str(work.resolve())], [str(fetch.BASEMAP_WORK.expanduser().resolve())]])
        self.assertEqual(prepare.call_count, 2)

    def test_check_hosts_lists_every_blocked_host_at_once(self):
        """被網路設定擋下（連不上伺服器）的網域一次列出；伺服器回錯誤狀態碼也算連得到。"""
        import ssl
        import urllib.error

        def urlopen(request, timeout):
            if "a.example" in request.full_url:
                raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)
            if "d.example" in request.full_url:  # 系統 CA 不認得憑證：連到了，下載用 requests 的 CA 設定不一定失敗
                raise urllib.error.URLError(ssl.SSLCertVerificationError("certificate verify failed"))
            if "e.example" in request.full_url:  # TLS 交握被切斷（SNI 被擋）：還是被擋
                raise urllib.error.URLError(ssl.SSLEOFError("EOF occurred in violation of protocol"))
            if "f.example" in request.full_url:  # 攔截 TLS 的代理用自己的憑證回封鎖頁：requests 也不認得，算被擋
                raise urllib.error.URLError(ssl.SSLCertVerificationError("certificate verify failed"))
            if "g.example" in request.full_url:  # reason 只是字串的憑證錯誤也認得出來
                raise urllib.error.URLError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed")
            raise urllib.error.URLError("Tunnel connection failed: 403 Forbidden")
        hosts = {h: f"https://{h}/" for h in ("a.example", "b.example", "c.example", "d.example", "e.example", "f.example", "g.example")}
        with mock.patch("urllib.request.urlopen", urlopen), self.assertRaises(Problem) as caught, \
                mock.patch.object(basemap_tiles, "requests_reach", lambda url: "f.example" not in url):
            CHECK_HOSTS(hosts)
        self.assertIn("連不上 b.example、c.example、e.example、f.example", str(caught.exception))
        for host in ("a.example", "d.example", "g.example"):
            self.assertNotIn(host, str(caught.exception))

    def test_fetch_basemap_installs_missing_tools(self):
        """缺的 Python 套件自動裝進執行引擎的環境；都有了不裝。裝不了時請 agent 告訴使用者沒有底圖。"""
        calls = []
        with mock.patch("importlib.util.find_spec", side_effect=lambda name: None if name in ("pmtiles", "numpy") else object()), \
                mock.patch("subprocess.run", side_effect=lambda cmd, **kw: calls.append(cmd)), contextlib.redirect_stderr(io.StringIO()):
            fetch.prepare_basemap_tools()
        self.assertEqual([c[1:] for c in calls], [["-m", "pip", "install", "--quiet", "pmtiles", "numpy"]])
        calls.clear()
        with mock.patch("importlib.util.find_spec", return_value=object()), mock.patch("subprocess.run", side_effect=lambda cmd, **kw: calls.append(cmd)):
            fetch.prepare_basemap_tools()
        self.assertEqual(calls, [])

        def fail(cmd, **kwargs):
            raise subprocess.CalledProcessError(1, cmd)
        with mock.patch("importlib.util.find_spec", return_value=None), mock.patch("subprocess.run", side_effect=fail), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(Problem, "Python 套件失敗.*沒有底圖"):
                fetch.prepare_basemap_tools()


if __name__ == "__main__":
    unittest.main()
