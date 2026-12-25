"""更新一趟旅程需要連網或另外取得的快取。"""
import argparse
import importlib.util
import json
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
    base = kinds.add_parser("basemap", help="準備向量底圖並抓地名")
    base.add_argument("--rail", type=Path, help="國土數值情報 N02 鐵路 GeoJSON（日本）；沒給就取 OpenStreetMap 的鐵路")
    base.add_argument("--work", type=Path, default=BASEMAP_WORK,
                      help=f"放下載快取的工作目錄，再執行時下載過的不重抓（預設 {BASEMAP_WORK}）")
    base.add_argument("--date", help="Protomaps 建置日期（YYYYMMDD）；沒給就用最近的")
    place = kinds.add_parser("place-ids", help=f"查 Google 地圖的 Place ID（一次最多 {place_ids.MAX_LOOKUPS} 個點）")
    selection = place.add_mutually_exclusive_group()
    selection.add_argument("--ids", nargs="+", help="只查指定的地點")
    selection.add_argument("--all", action="store_true", help="重查全部")
    selection.add_argument("--missing", action="store_true", help="查還沒有 Place ID 的地點（預設）")
    place.add_argument("--accept", action="append", default=[], metavar="ID", help="接受距離 2–10 公里的候選，可重複指定")


BASEMAP_WORK = Path("~/.cache/seasoningway/basemap")
# 準備底圖才用到的套件：引擎本身不依賴，缺了由 prepare_basemap_tools 自動安裝
BASEMAP_PYTHON = {"pmtiles": "pmtiles", "shapely": "shapely", "mapbox_vector_tile": "mapbox-vector-tile",
                  "requests": "requests", "PIL": "pillow", "numpy": "numpy"}


def prepare_basemap_tools() -> None:
    """裝好準備底圖的 Python 套件（裝進執行引擎的環境），已經有的不重裝。安裝的輸出導到 stderr，不混進引擎的 stdout。"""
    missing = [package for module, package in BASEMAP_PYTHON.items() if importlib.util.find_spec(module) is None]
    if missing:
        print(f"安裝準備底圖用的 Python 套件：{' '.join(missing)}", file=sys.stderr, flush=True)
        install([sys.executable, "-m", "pip", "install", "--quiet", *missing], "Python 套件")
        importlib.invalidate_caches()


def install(command: list[str], what: str, purpose: str = "準備底圖",
            fallback: str = "畫不了就告訴使用者這頁沒有底圖和原因") -> None:
    try:
        output = sys.stderr.fileno()
    except (AttributeError, OSError, ValueError):  # stderr 被換成沒有檔案描述子的物件（例如測試）
        output = None
    try:
        subprocess.run(command, check=True, stdout=output)
    except subprocess.CalledProcessError as error:
        raise Problem(f"安裝{purpose}用的{what}失敗（結束碼 {error.returncode}）：可能沒有網路或環境不允許安裝；{fallback}") from None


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
                work = args.work.expanduser().resolve()
                from .tripmap import basemap_tiles

                basemap_tiles.check_hosts()
                prepare_basemap_tools()

                output = stage / "base"
                argv = [str(trip.path), str(work)] + (["--rail", str(rail)] if rail else []) + (["--date", build] if build else [])
                code = basemap_tiles.main(argv, output=output)
                if code:
                    raise Problem(f"底圖工具結束碼 {code}")
                if not all((output / name).is_file() for name in ("tiles.json", "places.json", "data.bin")):
                    raise Problem("底圖工具缺少 tiles.json、places.json 或 data.bin")
                outputs = ["base"]
            else:
                # 邊查邊寫進快取，不經過 stage：中途出錯時，查到的不必重查
                changed = place_ids.refresh(trip.path, cache / "place_ids.json", today,
                                            ids=args.ids, all_places=args.all, accept=set(args.accept))
                print(f"已更新 trips/{trip.slug}/cache/ 的 place_ids.json" if changed else "快取已包含要查詢的地點")
                return 0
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
