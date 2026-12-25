"""手冊的小地圖：從地圖頁的底圖快取（cache/base/data.bin）取行程範圍的圖磚，畫成淡色的一張圖。不連網。"""
import gzip
import io
import json
import math
from pathlib import Path

PAPER, WOOD, WATER = (246, 245, 240), (226, 232, 220), (150, 188, 204)
SCALE = 3  # 每個 CSS px 畫幾個像素：手機上會放大看


def mercator(lon: float, lat: float) -> tuple[float, float]:
    lon, lat = float(lon), min(max(float(lat), -85), 85)  # 紀錄裡的數字讀進來是 Decimal
    return (lon + 180) / 360, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2


def frame(points: list[tuple[float, float]], width: float, height: float, margin: float) -> tuple[float, float, float]:
    """讓所有點（墨卡托座標）落在留白 margin 之內的畫面：回傳 (左, 上, 每單位幾個 px)。點都在一起時不放大超過約 8 公里寬。"""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    k = min((width - 2 * margin) / max(max(xs) - min(xs), 1e-9), (height - 2 * margin) / max(max(ys) - min(ys), 1e-9),
            width / (8 / 40075))
    return (max(xs) + min(xs)) / 2 - width / 2 / k, (max(ys) + min(ys)) / 2 - height / 2 / k, k


def draw(base: Path, view: tuple[float, float, float], width: int, height: int) -> bytes | None:
    """回傳 JPEG；沒有向量底圖、或底圖沒涵蓋這個範圍時回傳 None（手冊只畫點和路線）。"""
    try:
        meta = json.loads((base / "tiles.json").read_text(encoding="utf-8"))
        if meta.get("format") != "vector":
            return None
        index, sets = meta["index"], meta["sets"]
        body = (base / "data.bin").read_bytes()
    except (OSError, ValueError, KeyError, AttributeError):
        return None
    import mapbox_vector_tile
    from PIL import Image, ImageDraw

    left, top, k = view
    k *= SCALE
    W, H = width * SCALE, height * SCALE
    right, bottom = left + W / k, top + H / k

    def tiles(name: str, z: int):
        n = 2 ** z
        for x in range(math.floor(left * n), math.floor(right * n) + 1):
            for y in range(max(0, math.floor(top * n)), min(n - 1, math.floor(bottom * n)) + 1):
                at = index.get(f"{name}/{z}/{x}/{y}")
                if at is None:
                    continue
                # 圖磚左上角在圖上的位置，和落在圖上的範圍：放大很多倍的圖磚只畫看得到的部分
                size, ox, oy = k / n, (x / n - left) * k, (y / n - top) * k
                box = max(0, math.floor(ox)), max(0, math.floor(oy)), min(W, math.ceil(ox + size)), min(H, math.ceil(oy + size))
                if box[0] < box[2] and box[1] < box[3]:
                    yield body[at[0]:at[0] + at[1]], size, ox, oy, box

    image, drawn = Image.new("RGB", (W, H), PAPER), False
    for name in ("w", "f"):  # 細緻的蓋過外圍的
        if name not in sets:
            continue
        want = round(math.log2(k / 512))
        z = min(max(want, sets[name][0]), sets[name][1])
        for data, size, ox, oy, box in tiles(name, z):
            layers = mapbox_vector_tile.decode(gzip.decompress(data), default_options={"y_coord_down": True})
            drawn = True
            tile = Image.new("RGB", (box[2] - box[0], box[3] - box[1]), WATER)  # 沒有陸地的地方是海
            dx, dy = ox - box[0], oy - box[1]
            tile_pen = ImageDraw.Draw(tile)
            for layer, color in (("earth", PAPER), ("landcover", WOOD), ("water", WATER)):
                found = layers.get(layer)
                if not found:
                    continue
                unit = size / found["extent"]
                for feature in found["features"]:
                    if layer == "landcover" and feature["properties"].get("kind") not in ("forest", "wood", "scrub"):
                        continue
                    shape = feature["geometry"]
                    parts = shape["coordinates"] if shape["type"].startswith("Multi") else [shape["coordinates"]]
                    for part in parts:
                        if "Line" in shape["type"]:
                            if len(part) > 1 and feature["properties"].get("kind") == "river":
                                tile_pen.line([(a * unit + dx, b * unit + dy) for a, b in part], fill=color, width=SCALE)
                        elif "Polygon" in shape["type"]:
                            fill_rings(tile, [[(a * unit + dx, b * unit + dy) for a, b in ring] for ring in part], color)
            image.paste(tile, box[:2])
    if not drawn:
        return None
    if "h" in sets:
        z = min(max(round(math.log2(k / 256)), sets["h"][0]), sets["h"][1])
        for data, size, ox, oy, box in tiles("h", z):
            with Image.open(io.BytesIO(data)) as hill:
                per = hill.width / size
                seen = [min(max(v, 0), hill.width) for v in ((box[0] - ox) * per, (box[1] - oy) * per, (box[2] - ox) * per, (box[3] - oy) * per)]
                hill = hill.convert("RGBA").resize((box[2] - box[0], box[3] - box[1]), Image.BICUBIC, box=seen)
            image.paste(hill.convert("RGB"), box[:2], hill.getchannel("A").point(lambda v: v * .55))

    out = io.BytesIO()
    image.save(out, "JPEG", quality=85)
    return out.getvalue()


def fill_rings(image, rings: list, color: tuple[int, int, int]) -> None:
    """填多邊形；有洞（例如河中的島）時先畫在遮罩上，洞裡保留原本的顏色。"""
    from PIL import Image, ImageDraw

    rings = [ring for ring in rings if len(ring) > 2]
    if not rings:
        return
    if len(rings) == 1:
        ImageDraw.Draw(image).polygon(rings[0], fill=color)
        return
    mask = Image.new("L", image.size, 0)
    pen = ImageDraw.Draw(mask)
    pen.polygon(rings[0], fill=255)
    for hole in rings[1:]:
        pen.polygon(hole, fill=0)
    image.paste(color, (0, 0, *image.size), mask)
