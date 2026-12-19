"""남한 고속도로 본선을 3D에 따로 그릴 가벼운 선 모델로 만든다 → app/static/highways.bin

내장 원자료(tile_cache/osm/korea.mbtiles, OpenMapTiles)의 z14 transportation 층에서 class=motorway이고
램프가 아닌 선만 모은다. 타일 경계·속성 변화로 잘린 조각(약 2.3만)을 같은 종류(보통·다리·터널)끼리 끝점으로
이어 붙이고(보통·다리는 한 줄로, 터널은 따로 그리므로 따로. 약 6천 줄), 구간(보통·다리·터널)마다 점을 줄인다.
3D에서 늘 지표 위에 있게: 지상·터널 구간은 50m(고도 화소 약 60m에 한 번 이상)마다 점을 넣어 고도 타일(z11, 3D 지형과 같은 자료·같은 보간)에서
높이를 붙인 뒤, 옆으로 10m(메르카토르, 실제 약 8m)나 높이로 4m 넘게 벗어나는 점만 남긴다(긴 직선이 능선을 뚫고
지나가지 않게). 터널도 지표를 따른다(3D에서 흐리게). 다리는 양 끝 높이를 곧게 잇는다(계곡 위로).
남한 경계(south-korea.poly) 밖 선은 뺀다.

파일(리틀 엔디언): u32 줄 수 L, u32 점 수 P, u8 종류[L](0 지상·다리, 2 터널, 4바이트로 채움),
u32 점 개수[L], i32 [x, y, z] × P (x·y: 웹 메르카토르 m, z: 0.1m)

    .venv/Scripts/python scripts/build_highways.py
"""
import collections
import gzip
import math
import sqlite3
import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import basemap, dem, localtiles  # noqa: E402

OSM = ROOT / "tile_cache" / "osm"
OUT = ROOT / "app" / "static" / "highways.bin"
Z, TOL, TOL_V, STEP, DEM_Z = 14, 10.0, 4.0, 50.0, 11   # 높이 오차 4m < 띠를 띄우는 8m(LIFT_M)
R = 6378137.0
HALF = math.pi * R
KIND = {None: 0, "bridge": 1, "tunnel": 2}   # ford 등 나머지는 보통


def segments():
    db = sqlite3.connect(OSM / "korea.mbtiles")
    W = 2 * HALF
    out = []
    for x, row, data in db.execute("SELECT tile_column, tile_row, tile_data FROM tiles WHERE zoom_level=?", (Z,)):
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        layers, ext = basemap.decode_all(data)
        y = (1 << Z) - 1 - row
        s = W / (1 << Z) / ext
        for p, g, rings in layers.get("transportation", []):
            if p.get("class") != "motorway" or g != 2 or p.get("ramp"):
                continue
            k = KIND.get(p.get("brunnel"), 0)
            for r in rings:
                # 타일 경계에서 정확히 자른다(완충 구역은 이웃 타일과 겹친다). 이웃 타일 조각과 끝점이 경계 위에서
                # 만나 아래 이어 붙이기가 잇는다. 전에는 완충 구역의 점을 버려, 마지막 안쪽 점부터 경계까지가
                # 양쪽 타일에서 모두 빠져 수십~수백 m씩 끊겼다
                for piece in clip(r, ext):
                    out.append((k, [((x * ext + px) * s - HALF, HALF - (y * ext + py) * s) for px, py in piece]))
    return out


def clip(r, ext):
    """선을 타일 정사각형 [0, ext]²로 자른 조각들(Liang-Barsky)"""
    pieces, cur = [], []
    for (x0, y0), (x1, y1) in zip(r, r[1:]):
        t0, t1, dx, dy = 0.0, 1.0, x1 - x0, y1 - y0
        ok = True
        for p, q in ((-dx, x0), (dx, ext - x0), (-dy, y0), (dy, ext - y0)):
            if p == 0:
                if q < 0:
                    ok = False
                    break
                continue
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                ok = False
                break
        if not ok:
            if len(cur) > 1:
                pieces.append(cur)
            cur = []
            continue
        a, b = (x0 + dx * t0, y0 + dy * t0), (x0 + dx * t1, y0 + dy * t1)
        if not cur or cur[-1] != a:
            if len(cur) > 1:
                pieces.append(cur)
            cur = [a]
        cur.append(b)
        if t1 < 1:   # 밖으로 나갔다
            pieces.append(cur)
            cur = []
    if len(cur) > 1:
        pieces.append(cur)
    return [[q for i, q in enumerate(pc) if i == 0 or q != pc[i - 1]] for pc in pieces if len(pc) > 1]


def chain(segs):
    """[(무리, [(x, y, 종류)])]. 무리 0 = 보통·다리(한 줄로), 2 = 터널"""
    key = lambda p: (round(p[0] / 3), round(p[1] / 3))   # 3m 격자로 끝점을 맞춘다
    grp = lambda k: 2 if k == 2 else 0
    ends = collections.defaultdict(list)
    for i, (k, sg) in enumerate(segs):
        ends[(grp(k), key(sg[0]))].append(i)
        ends[(grp(k), key(sg[-1]))].append(i)
    used = [False] * len(segs)

    def grow(g, line):
        while True:
            e = ends[(g, key(line[-1]))]
            nxt = [j for j in e if not used[j]]
            if len(e) != 2 or not nxt:   # 갈림목(3갈래 이상)이나 끝에서 멈춘다
                return line
            j = nxt[0]
            used[j] = True
            k, sg = segs[j]
            sg = sg if key(sg[0]) == key(line[-1]) else sg[::-1]
            line += [(x, y, k) for x, y in sg[1:]]

    lines = []
    for i, (k, sg) in enumerate(segs):
        if used[i]:
            continue
        used[i] = True
        g = grp(k)
        line = grow(g, [(x, y, k) for x, y in sg])
        lines.append((g, grow(g, line[::-1])))
    return lines


def runs(line):
    """같은 종류가 이어지는 구간들 [(종류, 점들)]. 이웃 구간은 경계 점을 함께 갖는다(점은 다음 구간의 종류를 따른다)"""
    out, start = [], 0
    for i in range(1, len(line) + 1):
        if i == len(line) or line[i][2] != line[start + 1 if start + 1 < len(line) else start][2]:
            k = line[min(start + 1, len(line) - 1)][2]
            out.append((k, [(x, y) for x, y, _ in line[start:i]]))
            start = i - 1
            if i == len(line):
                break
    return [r for r in out if len(r[1]) > 1]


def simplify(pts, tol, hs=None, tol_v=TOL_V):
    """더글러스-포이커. hs가 있으면 높이도 본다: 옆 벗어남/tol, 높이 벗어남/tol_v 중 큰 것이 1을 넘으면 남긴다"""
    if len(pts) < 3:
        return list(range(len(pts))) if hs is not None else list(pts)
    P = np.asarray(pts, dtype=float)
    Hh = None if hs is None else np.asarray(hs, dtype=float)
    keep = {0, len(pts) - 1}
    st = [(0, len(pts) - 1)]
    while st:
        a, b = st.pop()
        if b - a < 2:
            continue
        q = P[a + 1:b]
        d = P[b] - P[a]
        L = math.hypot(*d) or 1e-9
        e = np.abs(d[1] * (q[:, 0] - P[a, 0]) - d[0] * (q[:, 1] - P[a, 1])) / L / tol
        if Hh is not None:
            t = np.clip(((q - P[a]) @ d) / (L * L), 0, 1)
            e = np.maximum(e, np.abs(Hh[a + 1:b] - (Hh[a] + (Hh[b] - Hh[a]) * t)) / tol_v)
        i = int(np.argmax(e))
        if e[i] > 1:
            keep.add(a + 1 + i)
            st += [(a, a + 1 + i), (a + 1 + i, b)]
    idx = sorted(keep)
    return idx if hs is not None else [pts[i] for i in idx]


def densify(pts, step=STEP):
    out = [pts[0]]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        n = max(1, math.ceil(math.hypot(x1 - x0, y1 - y0) / step))
        out += [(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n) for k in range(1, n + 1)]
    return out


_dem = {}


def height(x, y):
    n = 1 << DEM_Z
    # 3D 지형(VS)과 같게: 화소 i의 값은 타일 안 위치 i/256에 있다(화소 가운데가 아니라 모서리)
    gx = (x + HALF) / (2 * HALF) * n * 256
    gy = (HALF - y) / (2 * HALF) * n * 256
    x0, y0 = math.floor(gx), math.floor(gy)
    fx, fy = gx - x0, gy - y0

    def px(ix, iy):
        t = (ix // 256, iy // 256)
        if t not in _dem:
            try:
                _dem[t] = dem._meters(DEM_Z, *t)
            except Exception:   # 고도 자료가 없는 타일(바다 등)
                _dem[t] = np.zeros((256, 256))
        return max(0.0, float(_dem[t][iy % 256, ix % 256]))

    return ((px(x0, y0) * (1 - fx) + px(x0 + 1, y0) * fx) * (1 - fy)
            + (px(x0, y0 + 1) * (1 - fx) + px(x0 + 1, y0 + 1) * fx) * fy)


def shape(k, run):
    """구간 하나 → (점들, 높이들). 지상·터널: 잘게 나눠 지표 높이로, 다리: 줄인 뒤 양 끝을 곧게"""
    if k == 1:
        pts = simplify(run, TOL)
        return pts, heights(pts)
    pts = densify(run)
    hs = [height(x, y) for x, y in pts]
    idx = simplify(pts, TOL, hs)
    return [pts[i] for i in idx], [hs[i] for i in idx]


def heights(pts):
    a, b = height(*pts[0]), height(*pts[-1])   # 다리: 양 끝(지면)을 길이 비율로 곧게
    d = [0.0]
    for i in range(1, len(pts)):
        d.append(d[-1] + math.dist(pts[i - 1], pts[i]))
    return [a + (b - a) * (t / (d[-1] or 1)) for t in d]


def to_lnglat(x, y):
    return x / R * 180 / math.pi, (2 * math.atan(math.exp(y / R)) - math.pi / 2) * 180 / math.pi


def main():
    localtiles.POLY = OSM / "south-korea.poly"
    segs = segments()
    lines = chain(segs)
    out = []
    for g, line in lines:
        if not localtiles.inside(*to_lnglat(*line[len(line) // 2][:2])):
            continue
        pts, hs = [], []
        for k, run in runs(line):   # 구간마다 높이를 붙이고 줄인다. 경계 점은 한 번만
            run, h = shape(k, run)
            if pts:
                run, h = run[1:], h[1:]
            pts += run
            hs += h
        if len(pts) > 1:   # 아주 짧은 조각만 있던 줄은 남는 점이 없을 수 있다
            out.append((g, pts, hs))
    n = sum(len(p) for _, p, _ in out)
    buf = bytearray(struct.pack("<II", len(out), n))
    buf += bytes(k for k, _, _ in out)
    buf += bytes(-len(out) % 4)
    buf += struct.pack(f"<{len(out)}I", *(len(p) for _, p, _ in out))
    xyz = [v for _, p, h in out for (x, y), z in zip(p, h) for v in (round(x), round(y), round(z * 10))]
    buf += struct.pack(f"<{len(xyz)}i", *xyz)
    OUT.write_bytes(buf)
    kinds = collections.Counter(k for k, _, _ in out)
    print(f"조각 {len(segs)} → 줄 {len(out)} (지상·다리 {kinds[0]}, 터널 {kinds[2]}), 점 {n}, "
          f"{len(buf) / 1024:.0f}KB (gzip {len(gzip.compress(bytes(buf))) / 1024:.0f}KB) → {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
