"""驗證資料並輸出頁面。"""
import argparse
import base64
import re
import shutil
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .checks import LINK_RE, inspect_data, print_issues
from .common import OUT, Problem
from .config import load_config
from .photos import needs_shrinking
from .tripmap import render as map_render
from .files import replace_paths
from .storage import shared_folder
from .trips import load_trip, load_trips
from .views import render_index


def view_links(text: str, slug: str) -> str:
    def rebase(match: re.Match) -> str:
        group = "angle" if match["angle"] else "bare"
        target = match[group]
        if re.match(r"[a-z][a-z0-9+.-]*:|[#/]", target, re.I):
            return match[0]
        start, end = match.start(group) - match.start(), match.end(group) - match.start()
        return f"{match[0][:start]}../../trips/{slug}/{target}{match[0][end:]}"

    return LINK_RE.sub(rebase, text)


def copy_map_assets(trip: Path, out: Path, vector: bool = False) -> None:
    # 向量底圖：所有圖磚接成的一個檔，轉成 base64 才能發布（預覽圖、索引內嵌在頁面裡）
    data = trip / "cache/base/data.bin"
    if vector:
        if data.is_symlink() or not data.resolve().is_relative_to(trip):
            raise Problem(f"{data}：地圖資源不能是檔案連結")
        (out / "base").mkdir(exist_ok=True)
        (out / "base/data.txt").write_bytes(base64.b64encode(data.read_bytes()))
    for source, relative in (
        (trip / "map/photos", "photos"),
    ):
        if not source.resolve().is_relative_to(trip):
            raise Problem(f"{source}：地圖資源必須在旅程目錄內")
        target = out / relative
        if source.is_dir():
            if source.is_symlink() or source.is_junction() or any(path.is_symlink() or path.is_junction() for path in source.rglob("*")):
                raise Problem(f"{source}：地圖資源目錄不能含檔案或目錄連結")
            shutil.copytree(source, target)
        elif source.is_file():
            if source.is_symlink():
                raise Problem(f"{source}：地圖資源不能是檔案連結")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)


def copy_target(folder: Path, root: Path) -> Path:
    """--copy-to 的資料夾：發布工具讀得到的工作資料夾。project 資料夾給所有對話共用，頁面不放那裡；資料 repo 裡的會被保存。
    它們的上層（例如 /mnt）也不行：發布那個資料夾會連同裡面的資料一起發布。"""
    folder = folder.expanduser().resolve()
    for inside, what in ((shared_folder(), "project 資料夾"), (root.resolve(), "資料 repo")):
        inside = inside.resolve()
        if folder.is_relative_to(inside) or inside.is_relative_to(folder):
            raise Problem(f"--copy-to 不能指向{what}或它的上層（{folder}）：改用對話的工作資料夾")
    if folder.exists() and not folder.is_dir():
        raise Problem(f"--copy-to {folder} 不是資料夾")
    return folder


COPY_MARK = ".seasoningway-copy"  # --copy-to 複製的地圖頁才有：只取代有這個檔的資料夾，使用者自己的不動


def copy_out(maps: list[str], out: Path, folder: Path) -> None:
    """把 out/<旅程>/map/ 複製成 <資料夾>/<旅程>-map/；已有的只在是之前用 --copy-to 複製的（有 COPY_MARK）時取代。"""
    folder.mkdir(parents=True, exist_ok=True)
    for slug in maps:
        dest = folder / f"{slug}-map"
        # 空資料夾也可以取代：建好資料夾、寫標記之前失敗留下的
        if dest.is_symlink() or dest.is_junction() or (dest.exists() and not (dest / COPY_MARK).is_file()
                                                       and not (dest.is_dir() and not any(dest.iterdir()))):
            raise Problem(f"{dest} 已有其他檔案，不是之前複製的地圖頁：請使用者確認後移走，再執行一次")
        if dest.exists():
            # 先改名再刪：刪到一半失敗（例如 Windows 鎖住檔案）時，標記不會先被刪掉而讓下次拒絕取代
            old = folder / f".{slug}-map-old-{uuid4().hex}"
            dest.rename(old)
            try:
                shutil.rmtree(old)
            except OSError as error:
                print(f"提醒：舊的那份改名成 {old} 後刪不掉（{error}），之後可以手動刪除", file=sys.stderr)
        # 先放標記再複製：中途失敗留下的半份也有標記，下次照樣取代
        dest.mkdir()
        (dest / COPY_MARK).write_text("render --copy-to 複製的地圖頁，下次 --copy-to 會整份取代；發布時不用這個檔\n", encoding="utf-8")
        shutil.copytree(out / slug / "map", dest, dirs_exist_ok=True)
        print(f"地圖頁另存一份在 {dest}/，發布時用這份：{publish_files(dest)}")


def publish_files(folder: Path) -> str:
    """發布時要上傳的檔：資料夾裡全部，複製標記除外。只傳 index.html 的頁面沒有底圖和照片。"""
    count = sum(1 for path in folder.rglob("*") if path.is_file() and path.name != COPY_MARK)
    if count == 1:
        return "上傳 index.html"
    skip = f"（不含 {COPY_MARK}）" if (folder / COPY_MARK).exists() else ""
    return f"資料夾裡全部 {count} 個檔都要上傳{skip}，只傳 index.html 會沒有底圖和照片"


def blank_basemap_notes(pages: dict, publish: bool = True) -> list[str]:
    """還沒準備底圖（或只有以前的圖片底圖）的地圖頁：render 照樣產生，但要讓 agent 知道去準備，或告訴使用者這頁沒有底圖。"""
    again = "重新 render 再發布" if publish else "重新 render"
    why = lambda page: "的底圖是舊的圖片格式，這版改成向量地圖，現在沒有底圖" if page.base.get("old") else "的地圖頁沒有底圖"
    return [f"trips/{slug} {why(page)}：執行 `python3 sw.py fetch {slug} basemap`（約半分鐘）後{again}；"
            "做不了時告訴使用者這頁沒有底圖和原因" for slug, page in pages.items() if page.base.get("blank")]


def photo_notes(pages: dict) -> list[str]:
    """照片還沒縮成 WebP 的地圖頁：使用者展開卡片時每張多下載一倍左右，漫遊時很耗流量。"""
    return [f"trips/{slug} 的地圖頁有 {count} 張照片還沒縮小：執行 `python3 sw.py photos {slug}` 後重新 render"
            for slug, page in pages.items()
            if (count := sum(needs_shrinking(s["photo"]["file"]) for s in page.data["spots"] if "photo" in s))]


def cmd_render(args: argparse.Namespace, root: Path, today: date) -> int:
    copy_to = getattr(args, "copy_to", None)
    copy_dir = copy_target(copy_to, root) if copy_to else None
    if args.slug:
        load_trip(root, args.slug)
    report = inspect_data(root, today)
    print_issues(report.problems, report.warnings)
    if report.problems:
        return 1
    maps = [slug for slug in report.maps if not args.slug or slug == args.slug]
    if copy_dir and not maps:  # 改寫 out/ 之前就停下
        raise Problem("沒有地圖頁可以複製（旅程沒有 map/config.json）")

    out = root / OUT
    if out.is_symlink() or out.is_junction():
        raise Problem(f"{OUT}/ 必須是資料 repo 裡的實際目錄")
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix=".render-", dir=out) as directory:
        stage = Path(directory)
        updates = {}
        for slug, pages in report.pages.items():
            if args.slug and slug != args.slug:
                continue
            folder = stage / slug
            for name, text in pages.items():
                dest = folder / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                if dest.suffix == ".md":
                    text = view_links(text, slug)
                dest.write_text(text, encoding="utf-8", newline="\n")
            if slug in report.maps:
                dest = folder / "map/index.html"
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(map_render.render(report.maps[slug]), encoding="utf-8", newline="\n")
                copy_map_assets(report.maps[slug].trip.dir, dest.parent, bool(report.maps[slug].base.get("vector")))
            updates[folder] = out / slug
        if not args.slug:
            index = stage / "index.md"
            index.write_text(render_index(load_trips(root)), encoding="utf-8", newline="\n")
            updates[index] = out / index.name
        replace_paths(stage, updates)
    print(f"已產生 {OUT}/{args.slug or ''}")
    publish = load_config(root, validate=False).publish != "none"
    for slug in maps:
        print(f"地圖頁在 {OUT}/{slug}/map/" + (f"，發布時{publish_files(out / slug / 'map')}" if publish else ""))
    if copy_dir:
        copy_out(maps, out, copy_dir)
    pages = {slug: report.maps[slug] for slug in maps}
    print_issues([], blank_basemap_notes(pages, publish) + photo_notes(pages))
    return 0
