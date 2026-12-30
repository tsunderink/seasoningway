"""查每個點在 Google 地圖上的 Place ID，寫進 place_ids.json；「在 Google 地圖看這天路線」的連結帶上它，Google 才一定開到那個地點。

用 Places API (New) 的 Text Search：搜尋文字是原文名稱＋地區（data.py 的 map_query，地點的 map_query 可以指定），
語言和國家是地圖設定的 search.language、search.region_code；以我們的座標為中心偏向搜尋：
Google 排第一的結果在 2 km 內就用它，否則取離我們座標最近的。map_query 是 false 的點（泛指一類的店、列車）不查。

金鑰：環境變數 GOOG_MAPS_DEMO_KEY；沒有的話不帶金鑰，靠環境的網路密鑰（places.googleapis.com 的 X-Goog-Api-Key）由代理補上。
金鑰不寫進任何檔案。Google 的名稱、座標、地址只印出來對照，不存（Google Maps Platform 只允許長期保存 Place ID）。

python3 -m seasoningway.tripmap.place_ids trips/<旅程> id1 id2    # 只查（或重查）這幾個點：新排進「我的行程」的點用這個
python3 -m seasoningway.tripmap.place_ids trips/<旅程> --missing  # 查所有還沒有 Place ID 的點（點多時 demo key 的額度不夠，超過單次上限會直接拒絕）
python3 -m seasoningway.tripmap.place_ids trips/<旅程> --all      # 全部重查（同上）

一次最多查 MAX_LOOKUPS 個點，超過就一個都不查。
每查到一個就寫進 cache/place_ids.json，中途出錯時查到的都還在，錯誤訊息列出還沒查的點。離我們的座標 2 km 以內的直接採用；2–10 km 印出來，加 --accept id1,id2 才採用；
10 km 以上不採用（改地點的 map_query）。寫完執行 python3 sw.py render。
"""
import datetime
import http.client
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from ..common import Problem
from ..files import write_text
from .data import MapTrip, map_query

URL = "https://places.googleapis.com/v1/places:searchText"
FIELDS = "places.id,places.displayName,places.location,places.formattedAddress"
NEAR_KM, FAR_KM = 2, 10
MAX_LOOKUPS = 50  # 單次上限：demo key 額度有限，一次誤查全部地點就可能用完


def km(a: tuple, b: tuple) -> float:
    t = math.pi / 180
    x = math.sin((b[0] - a[0]) * t / 2) ** 2 + math.cos(a[0] * t) * math.cos(b[0] * t) * math.sin((b[1] - a[1]) * t / 2) ** 2
    return 12742 * math.asin(math.sqrt(x))


def search(q: str, lat: float, lon: float, opts: dict) -> list[dict]:
    body = {"textQuery": q, "pageSize": 5, **({"languageCode": opts["language"]} if "language" in opts else {}),
            **({"regionCode": opts["region_code"]} if "region_code" in opts else {}),
            "locationBias": {"circle": {"center": {"latitude": lat, "longitude": lon}, "radius": 5000.0}}}
    headers = {"Content-Type": "application/json", "X-Goog-FieldMask": FIELDS}
    key = os.environ.get("GOOG_MAPS_DEMO_KEY")
    if key:
        headers["X-Goog-Api-Key"] = key
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r).get("places", [])


def refresh(trip_dir: Path, cache: Path, today: datetime.date, *,
            ids: list[str] | None, all_places: bool, accept: set[str]) -> bool:
    t = MapTrip(trip_dir)
    unknown = sorted((set(ids or []) | accept) - t.by_id.keys())
    if unknown:
        raise Problem("找不到地點：" + "、".join(unknown))
    opts = t.config.get("search", {})
    spots = [{"id": p["id"], "lat": p["location"]["lat"], "lon": p["location"]["lon"], "gq": map_query(p, t.config)} for p in t.places]
    saved = json.loads(cache.read_text(encoding="utf-8")) if cache.is_file() else {"ids": {}}
    old_ids = saved["ids"]
    if not isinstance(old_ids, dict):
        raise Problem(f"{cache}：ids 要是 JSON 物件")
    todo = [s for s in spots if s.get("gq") and (s["id"] in ids if ids else (all_places or s["id"] not in old_ids))]
    if not todo:
        return False
    if len(todo) > MAX_LOOKUPS:
        raise Problem(f"要查 {len(todo)} 個點，超過單次上限 {MAX_LOOKUPS} 個，一個都還沒查。Google 的額度有限，用 --ids 只查排進行程的點")
    ids = old_ids.copy()

    def store() -> None:
        write_text(cache, json.dumps({
            "asof": today.isoformat(),
            "note": "Google 地圖的 Place ID（place_ids.py 用 Places API Text Search 查，和我們的座標對照過）；地圖頁的 Google 地圖路線連結用它指定地點。",
            "ids": dict(sorted(ids.items()))}, ensure_ascii=False, indent=1) + "\n")

    print(f"要查 {len(todo)} 個點")
    review, miss = [], []
    for n, s in enumerate(todo):
        try:
            # 缺 ID、缺座標或座標不是數字（例如 null）的結果不能用，略過
            found = [p for p in search(s["gq"], s["lat"], s["lon"], opts)
                     if p.get("id") and all(isinstance((p.get("location") or {}).get(k), (int, float)) for k in ("latitude", "longitude"))]
        except (OSError, ValueError, http.client.HTTPException, AttributeError, TypeError) as error:
            # HTTPError、連線中斷（讀到一半是 HTTPException）、逾時，或回應不是 JSON、格式不對
            if isinstance(error, urllib.error.HTTPError):
                error.close()
                why = f"Places API 回應 {error.code}，請確認金鑰、額度與 API 設定"
            else:
                why = f"Places API 查詢失敗（{error}）"
            rest = [x["id"] for x in todo[n:]]
            raise Problem(f"{why}。已查完 {n} 個點，查到的都已存檔；排除問題後只查剩下的，不要重查全部："
                          f"--ids {' '.join(rest)}{''.join(f' --accept {i}' for i in rest if i in accept)}") from None
        time.sleep(0.15)
        dist = lambda p: km((s["lat"], s["lon"]), (p["location"]["latitude"], p["location"]["longitude"]))
        # Google 排第一的在 2 km 內就用它（最近的常是旁邊的旅館、館內設施）；否則取最近的
        best = found[0] if found and dist(found[0]) <= NEAR_KM else min(found, key=dist, default=None)
        if not best:
            miss.append(s["id"]); print(f"✗ {s['id']}：「{s['gq']}」找不到"); continue
        d = km((s["lat"], s["lon"]), (best["location"]["latitude"], best["location"]["longitude"]))
        line = f"{s['id']}：「{s['gq']}」→ {(best.get('displayName') or {}).get('text', '沒有名稱')}（{best.get('formattedAddress', '')}），差 {d:.1f} km"
        if d <= NEAR_KM or (d <= FAR_KM and s["id"] in accept):
            ids[s["id"]] = best["id"]; store(); print("✓ " + line)
        elif d <= FAR_KM:
            review.append(s["id"]); print("？ " + line)
        else:
            miss.append(s["id"]); ids.pop(s["id"], None); store(); print("✗ " + line)
    store()
    print(f"有 Place ID 的點 {len(ids)} 個；待確認 {len(review)} 個：{','.join(review)}；沒採用 {len(miss)} 個：{','.join(miss)}")
    return True


def main(argv: list[str]) -> int:
    args = [arg for arg in argv if not arg.startswith("--")]
    if not args:
        print(__doc__)
        return 1
    trip = Path(args[0])
    cache = trip / "cache/place_ids.json"
    accept = {id_ for arg in argv if arg.startswith("--accept=") for id_ in arg[9:].split(",")}
    refresh(trip, cache, datetime.date.today(), ids=args[1:], all_places="--all" in argv, accept=accept)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
