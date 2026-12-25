"""把地圖頁的照片縮成 WebP：照片在展開地點卡片時下載，原圖每張上百 KB，漫遊時很耗流量。"""
import argparse
import importlib.util
import io
import json
import shutil
import sys
from datetime import date
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from .common import Problem
from .files import replace_paths
from .trips import load_trip

# 卡片照片在 iPhone SE 上 294 點寬（2 倍螢幕，最多顯示 588 px），iPad Pro 11 吋橫放約 460 點（要約 920 px）。
# 寬度與品質由使用者看過 720 px 品質 10～90 的對比圖後選定（使用者知道 iPad 橫放時會放大顯示、略糊，仍選 720 px 省流量）：品質 30 每張平均約 35 KB，放大才看得到天空的斑塊；
# 品質 50～60 以上畫質幾乎不再進步，檔案卻一直變大。
# 不用 srcset 另外存小圖：手機的螢幕倍率高，照樣挑最大的那張，多一份檔案還會占掉 artifact 的 512 檔額度
WIDTH = 720
QUALITY = 30


def needs_shrinking(file: str) -> bool:
    """render 用來提醒：不是 WebP 的照片還沒縮過（寬度要讀圖才知道，不為了提醒裝 Pillow）。"""
    return PurePosixPath(file).suffix.lower() != ".webp"


def prepare_pillow() -> None:
    if importlib.util.find_spec("PIL") is None:
        from .fetch import install
        print("安裝縮照片用的 Python 套件：pillow", file=sys.stderr, flush=True)
        install([sys.executable, "-m", "pip", "install", "--quiet", "pillow"], "Python 套件",
                purpose="縮照片", fallback="縮不了就照原檔發布，頁面照常顯示，只是較耗流量")
        importlib.invalidate_caches()


def shrink(data: bytes) -> tuple[bytes, bool]:
    """回傳 WebP 與是否改動過：已經是不超過 WIDTH 寬的 WebP 就原樣保留，不重複壓縮。
    讀不了的圖（壞檔、像素多到 Pillow 當成解壓縮炸彈）丟 ValueError。"""
    from PIL import Image, ImageOps

    try:
        image = Image.open(io.BytesIO(data))
    except Image.DecompressionBombError as error:
        raise ValueError(str(error)) from None
    with image:
        if image.format == "WEBP" and image.width <= WIDTH:
            return data, False
        image = ImageOps.exif_transpose(image)
        image = image.convert("RGBA" if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info else "RGB")
        if image.width > WIDTH:
            image = image.resize((WIDTH, max(1, round(image.height * WIDTH / image.width))), Image.LANCZOS)
        out = io.BytesIO()
        image.save(out, "WEBP", quality=QUALITY, method=6)
        return out.getvalue(), True


def size_text(n: int) -> str:
    return f"{n / 1024 / 1024:.1f} MB" if n >= 1024 * 1024 else f"{round(n / 1024)} KB"


def cmd_photos(args: argparse.Namespace, root: Path, today: date) -> int:
    trip = load_trip(root, args.slug)
    folder = trip.path / "map"
    where = f"trips/{trip.slug}/map/photos.json"
    if not (folder / "photos.json").is_file():
        raise Problem(f"{where} 不存在：這趟旅程的地圖頁沒有照片")
    try:
        photos = json.loads((folder / "photos.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Problem(f"{where} 讀不到（{error}）") from None
    if not isinstance(photos, dict) or not all(isinstance(p, dict) and isinstance(p.get("file"), str) for p in photos.values()):
        raise Problem(f"{where}：每個地點要有 file（指向 photos/ 的檔案）")
    source = folder / "photos"
    if not source.is_dir() or source.is_symlink() or not source.resolve().is_relative_to(trip.path.resolve()):
        raise Problem(f"trips/{trip.slug}/map/photos/ 要是旅程裡的資料夾")
    prepare_pillow()

    with TemporaryDirectory(prefix=".photos-", dir=trip.path) as directory:
        stage = Path(directory)
        out = stage / "photos"
        shutil.copytree(source, out)
        before = after = changed = 0
        listed = {PurePosixPath(p["file"]).as_posix().casefold() for p in photos.values()}
        names = {}  # 轉成的 WebP（不分大小寫，Windows、macOS 的檔案系統不分）→ 原檔
        done = {}  # 已處理的原檔（以檔案系統的編號認，不分大小寫的檔案系統上 A.jpg、a.jpg 是同一個；部分網路磁碟的編號都是 0，改用路徑認）→ 新的路徑：幾個地點共用同一張照片時只縮一次
        for pid, photo in photos.items():
            relative = PurePosixPath(photo["file"])
            if relative.parts[:1] != ("photos",) or len(relative.parts) < 2 or ".." in relative.parts or "\\" in photo["file"]:
                raise Problem(f"{where}：{pid} 的照片要指向 photos/ 裡的檔案")
            inside = relative.relative_to("photos")  # 可以放在 photos/ 的子資料夾，和 render 一樣
            path = out.joinpath(*inside.parts)
            if not (source.joinpath(*inside.parts)).is_file():
                raise Problem(f"{where}：找不到 {pid} 的照片 {relative}")
            original = source.joinpath(*inside.parts)
            st = original.stat()
            identity = (st.st_dev, st.st_ino) if st.st_ino else original.resolve()
            if identity in done:
                photo["file"] = done[identity]
                continue
            target = relative.with_suffix(".webp")
            if names.setdefault(target.as_posix().casefold(), relative) != relative:
                raise Problem(f"{where}：{names[target.as_posix().casefold()]} 和 {relative} 轉成 WebP 後同名，先改其中一個的檔名")
            if target != relative and target.as_posix().casefold() not in listed and out.joinpath(*target.relative_to("photos").parts).exists():
                raise Problem(f"{where}：photos/ 裡已有沒列在 photos.json 的 {target}，轉換 {relative} 時會蓋掉它：先把它改名或刪掉")
            data = path.read_bytes()
            try:
                webp, did = shrink(data)
            except (OSError, ValueError) as error:
                raise Problem(f"{where}：{pid} 的照片 {relative} 讀不到（{error}）") from None
            before += len(data)
            after += len(webp)
            done[identity] = str(target)
            if did or target != relative:
                changed += 1
                path.unlink()
                out.joinpath(*target.relative_to("photos").parts).write_bytes(webp)
                photo["file"] = str(target)
        if not changed:
            print("照片都已縮成 WebP，不用再縮")
            return 0
        (stage / "photos.json").write_text(json.dumps(photos, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        replace_paths(stage, {out: source, stage / "photos.json": folder / "photos.json"})
    print(f"已把 {changed} 張照片縮成 {WIDTH} px 寬的 WebP：{size_text(before)} → {size_text(after)}。重新 render 並發布，"
          "發布時移除舊的照片檔")
    return 0
