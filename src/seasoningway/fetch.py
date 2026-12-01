"""更新一趟旅程需要連網或另外取得的快取。"""
import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from .common import Problem
from .files import replace_paths
from .tripmap import place_ids, plan_drive, roads
from .tripmap.data import drives
from .trips import load_trip

def configure_fetch(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("slug", help="旅程代號")
    kinds = parser.add_subparsers(dest="kind", required=True, metavar="<種類>")
    drive = kinds.add_parser("drive", help="用 OSRM 試算逐日駕車")
    drive.add_argument("--plan", type=Path, help="地圖頁匯出的行程 JSON，預設用 itinerary.json")
    road = kinds.add_parser("roads", help="用 OSM PBF 產生路網")
    road.add_argument("--pbf", type=Path, required=True, help="道路範圍的 OSM PBF 檔")
    road.add_argument("--date", help="PBF 資料日期（YYYY-MM-DD）")
    base = kinds.add_parser("basemap", help="畫底圖並抓地名")
    base.add_argument("--rail", type=Path, help="國土數值情報 N02 鐵路 GeoJSON（日本）；沒給就取 OpenStreetMap 的鐵路")
    base.add_argument("--work", type=Path, default=BASEMAP_WORK,
                      help=f"放底圖工具與下載快取的工作目錄，缺的工具會自動裝進去（預設 {BASEMAP_WORK}）")
    base.add_argument("--date", help="Protomaps 建置日期（YYYYMMDD）；沒給就接著用畫到一半的那個，或最近的")
    base.add_argument("--detail", action="store_true", help="在景點附近補到街道層級（先不加這個畫初版、發布，再加這個補）")
    base.add_argument("--minutes", type=float, default=30,
                      help="最多畫幾分鐘（預設 30），時間到先輸出畫好的部分；再執行一次接著畫")
    place = kinds.add_parser("place-ids", help="查 Google 地圖的 Place ID")
    selection = place.add_mutually_exclusive_group()
    selection.add_argument("--ids", nargs="+", help="只查指定的地點")
    selection.add_argument("--all", action="store_true", help="重查全部")
    selection.add_argument("--missing", action="store_true", help="查還沒有 Place ID 的地點（預設）")
    place.add_argument("--accept", action="append", default=[], metavar="ID", help="接受距離 2–10 公里的候選，可重複指定")


BASEMAP_WORK = Path("~/.cache/seasoningway/basemap")
# 畫底圖才用到的套件：引擎本身不依賴，缺了由 prepare_basemap_tools 自動安裝
BASEMAP_PYTHON = {"pmtiles": "pmtiles", "shapely": "shapely", "mapbox_vector_tile": "mapbox-vector-tile",
                  "requests": "requests", "PIL": "pillow", "numpy": "numpy"}
BASEMAP_NODE = {"maplibre-gl": "maplibre-gl@5", "@protomaps/basemaps": "@protomaps/basemaps@5"}


def prepare_basemap_tools(work: Path) -> None:
    """裝好畫底圖的工具：Python 套件裝進執行引擎的環境，Node 套件裝進工作目錄。
    已經有的不重裝；Playwright 有全域可用、開得了瀏覽器的（例如雲端環境預先裝好的）就用那份，不另外下載瀏覽器。
    安裝的輸出導到 stderr，不混進引擎的 stdout。"""
    missing = [package for module, package in BASEMAP_PYTHON.items() if importlib.util.find_spec(module) is None]
    if missing:
        print(f"安裝畫底圖用的 Python 套件：{' '.join(missing)}", file=sys.stderr, flush=True)
        install([sys.executable, "-m", "pip", "install", "--quiet", *missing], "Python 套件")
        importlib.invalidate_caches()
    npm = shutil.which("npm")
    node_modules = work / "node_modules"
    packages = [spec for name, spec in BASEMAP_NODE.items() if not (node_modules / name).is_dir()]
    status, error = check_browser(work)
    # 開不了瀏覽器、用的又是全域的 Playwright 時，也在工作目錄裝一份：之後的下載和畫圖都用這份（NODE_PATH 先找工作目錄）
    if status not in (0, 2) or (status == 2 and not (node_modules / "playwright").is_dir()):
        # 中斷留下的半套 npm 會當成已裝而不重裝：先刪掉再裝
        for name in ("playwright", "playwright-core"):
            shutil.rmtree(node_modules / name, ignore_errors=True)
        packages.append("playwright")
    if packages:
        if npm is None:
            raise Problem("畫底圖需要 npm（隨 Node.js 安裝）：請使用者安裝後再執行一次；畫不了就告訴使用者這頁沒有底圖")
        work.mkdir(parents=True, exist_ok=True)
        print(f"安裝畫底圖用的 Node 套件到 {work}：{' '.join(packages)}", file=sys.stderr, flush=True)
        install([npm, "install", "--no-audit", "--no-fund", "--prefix", str(work), *packages], "Node 套件")
        if status not in (0, 2):
            status, error = check_browser(work)
    if status == 2:
        print("下載畫底圖用的無頭 Chromium", file=sys.stderr, flush=True)
        install(["node", str(node_modules / "playwright/cli.js"), "install", "chromium"], "無頭 Chromium")
        status, error = check_browser(work)
    if status != 0:
        detail = error.strip().splitlines()[-1:] or ["沒有錯誤輸出"]
        raise Problem(f"裝好畫底圖的工具後仍開不了無頭 Chromium（{detail[0]}）：可能缺系統函式庫；"
                      "畫不了就告訴使用者這頁沒有底圖和原因")


def install(command: list[str], what: str, purpose: str = "畫底圖",
            fallback: str = "畫不了就告訴使用者這頁沒有底圖和原因") -> None:
    try:
        output = sys.stderr.fileno()
    except (AttributeError, OSError, ValueError):  # stderr 被換成沒有檔案描述子的物件（例如測試）
        output = None
    try:
        subprocess.run(command, check=True, stdout=output)
    except subprocess.CalledProcessError as error:
        raise Problem(f"安裝{purpose}用的{what}失敗（結束碼 {error.returncode}）：可能沒有網路或環境不允許安裝；{fallback}") from None


def check_browser(work: Path) -> tuple[int, str]:
    """實際開關一次瀏覽器，找套件的方式、啟動參數都和畫圖時相同（basemap_tiles_render.mjs --check）。
    回傳結束碼與錯誤輸出：0 可用；1 找不到 Playwright（或套件壞了），要（重）裝套件；2 開不了瀏覽器，要下載 Chromium。
    只看資料夾或瀏覽器檔案在不在不夠：npm 中斷留下的半套、只下載了一半的瀏覽器都會被當成已裝好。"""
    from .tripmap.basemap_tiles import node_env, render_script

    try:
        with render_script() as script:
            done = subprocess.run(["node", str(script), "--check"], capture_output=True, text=True,
                                  env=node_env(work), timeout=120)
    except FileNotFoundError:
        raise Problem("畫底圖需要 Node.js：請使用者安裝 Node.js 後再執行一次；畫不了就告訴使用者這頁沒有底圖") from None
    except subprocess.TimeoutExpired:
        return 2, "開瀏覽器超過 120 秒"
    return done.returncode, done.stderr


def source_file(path: Path) -> Path:
    path = path.resolve()
    if not path.is_file():
        raise Problem(f"找不到輸入檔 {path}")
    return path


def check_date(value: str | None, *, compact: bool = False) -> str | None:
    if value is None:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        parsed = None
    if parsed is None or value != (parsed.isoformat().replace("-", "") if compact else parsed.isoformat()):
        raise Problem("--date 格式應為 " + ("YYYYMMDD" if compact else "YYYY-MM-DD"))
    return value


def cmd_fetch(args: argparse.Namespace, root: Path, today: date) -> int:
    trip = load_trip(root, args.slug)
    cache = trip.path / "cache"
    if not trip.path.resolve().is_relative_to(root.resolve()) or not cache.resolve().is_relative_to(trip.path.resolve()):
        raise Problem("旅程及快取目錄必須在資料 repo 內")
    if not (trip.path / "map/config.json").is_file():
        raise Problem(f"trips/{trip.slug}/map/config.json：抓取快取前需要地圖設定")

    if args.kind in ("drive", "roads"):  # 不開車的旅程先說不開車，不先要使用者準備行程或 PBF 檔
        try:
            config = json.loads((trip.path / "map/config.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise Problem(f"trips/{trip.slug}/map/config.json 讀不到（{error}）") from None
        if isinstance(config, dict) and not drives(config):
            raise Problem(plan_drive.NO_DRIVE if args.kind == "drive" else roads.NO_ROADS)

    with TemporaryDirectory(prefix=".fetch-", dir=trip.path) as directory:
        stage = Path(directory)
        try:
            if args.kind == "drive":
                source = source_file(args.plan or trip.path / "itinerary.json")
                name = "drive.txt"
                report = plan_drive.drive_report(trip.path, source, today)
                (stage / name).write_text(report, encoding="utf-8", newline="\n")
                print(report, end="")
                outputs = [name]
            elif args.kind == "roads":
                pbf = source_file(args.pbf)
                osm_date = check_date(args.date)
                code = roads.main([str(trip.path), str(pbf), *([osm_date] if osm_date else [])], output=stage)
                if code:
                    raise Problem(f"路網工具結束碼 {code}")
                outputs = ["roads.txt", "roads.json"]
            elif args.kind == "basemap":
                rail = source_file(args.rail) if args.rail else None
                build = check_date(args.date, compact=True)
                if args.minutes <= 0:
                    raise Problem("--minutes 要大於 0")
                work = args.work.expanduser().resolve()
                from .tripmap import basemap_tiles

                basemap_tiles.check_hosts()
                prepare_basemap_tools(work)

                output = stage / "base"
                argv = [str(trip.path), str(work)] + (["--rail", str(rail)] if rail else []) + (["--date", build] if build else []) \
                    + (["--detail"] if args.detail else []) + ["--minutes", f"{args.minutes:g}"]
                code = basemap_tiles.main(argv, output=output)
                if code:
                    raise Problem(f"底圖工具結束碼 {code}")
                if not all((output / name).is_file() for name in ("tiles.json", "places.json")):
                    raise Problem("底圖工具缺少 tiles.json 或 places.json")
                outputs = ["base"]
            else:
                name = "place_ids.json"
                changed = place_ids.refresh(trip.path, cache / name, stage / name, today,
                                            ids=args.ids, all_places=args.all, accept=set(args.accept))
                if not changed:
                    print("快取已包含要查詢的地點")
                    return 0
                outputs = [name]
            missing = [name for name in outputs if not (stage / name).exists()]
            if missing:
                raise Problem(f"快取工具沒有產生 {'、'.join(missing)}")
            replace_paths(stage, {stage / name: cache / name for name in outputs})
        except ModuleNotFoundError as error:
            raise Problem(f"抓取 {args.kind} 需要 {error.name}，安裝方式見 docs/tripmap.md") from None
        except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as error:
            raise Problem(f"抓取 {args.kind} 失敗（{error}）") from None
    print(f"已更新 trips/{trip.slug}/cache/ 的 {'、'.join(outputs)}")
    return 0
