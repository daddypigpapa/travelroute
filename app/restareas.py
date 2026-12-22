"""경로가 지나는 고속도로 휴게소(내장 restareas.json: 한국도로공사 위치 172곳).

휴게소는 방향마다 따로 있다(예: 강릉(인천)·강릉(강릉)). 우측통행이라 내가 가는 방향의 휴게소는 진행 방향 오른쪽에 있다:
경로선에서 가장 가까운 구간까지 NEAR_M 안이고, 그 구간 진행 방향의 오른쪽에 있는 휴게소만 고른다. 출발부터의 거리 순.
"""
import json
import math
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).resolve().parent / "static" / "restareas.json"
NEAR_M = 400   # 휴게소 건물·주차장은 본선에서 수십~수백 m 떨어져 있다


@lru_cache(maxsize=1)
def _items():
    return json.loads(FILE.read_text(encoding="utf-8"))["items"]


def along_route(path, items=None):
    """path: [[경도, 위도], ...] → [{name, route, type, url, lat, lng, km(출발부터), off_m}]"""
    items = _items() if items is None else items
    if len(path) < 2:
        return []
    lat0 = sum(p[1] for p in path) / len(path)
    kx, ky = 111320 * math.cos(math.radians(lat0)), 110540   # 도 → m(평면 어림)
    pts = [(p[0] * kx, p[1] * ky) for p in path]
    cum = [0.0]
    for a, b in zip(pts, pts[1:]):
        cum.append(cum[-1] + math.dist(a, b))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    box = (min(xs) - NEAR_M, min(ys) - NEAR_M, max(xs) + NEAR_M, max(ys) + NEAR_M)
    out = []
    for it in items:
        if "lat" not in it:
            continue
        q = (it["lng"] * kx, it["lat"] * ky)
        if not (box[0] <= q[0] <= box[2] and box[1] <= q[1] <= box[3]):
            continue
        best = None
        for i, (a, b) in enumerate(zip(pts, pts[1:])):
            dx, dy = b[0] - a[0], b[1] - a[1]
            L2 = dx * dx + dy * dy
            if not L2:
                continue
            t = max(0.0, min(1.0, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / L2))
            d = math.hypot(a[0] + dx * t - q[0], a[1] + dy * t - q[1])
            if best is None or d < best[0]:
                cross = dx * (q[1] - a[1]) - dy * (q[0] - a[0])   # >0 왼쪽, <0 오른쪽
                best = (d, cum[i] + math.sqrt(L2) * t, cross)
        if best and best[0] <= NEAR_M and best[2] < 0:
            out.append({"name": it["name"], "route": it.get("route", ""), "type": it.get("type", ""), "url": it.get("url", ""),
                        "lat": it["lat"], "lng": it["lng"], "km": round(best[1] / 1000, 1), "off_m": round(best[0])})
    return sorted(out, key=lambda r: r["km"])
