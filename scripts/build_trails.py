"""산림청 등산로(mountain.zip: 산마다 <산코드>.zip 안 PMNTN_<산이름>_<산코드>.shp, 중부원점 TM 등)를
3D·2D에 그릴 선 모델로 만든다 → app/static/trails.bin (highways.bin과 같은 형식, 종류 1 = 주 등산로, 0 = 그 밖)
+ app/static/trails.json(산마다 이름·코드·줄 범위 a..a+n·메르카토르 경계상자). 줄은 산 순서로 놓인다

산마다 .prj로 좌표계를 읽어 웹 메르카토르로 바꾸고, 고속도로와 같게 50m마다 고도(z11)를 붙여 옆 10m·높이 4m 넘게
벗어나는 점만 남긴다(등산로는 옆 15m·높이 6m). 끝점이 맞닿는 조각은 이어 붙인다. 산림청 자료라 국립공원 관리 산은 빠져 있을 수 있다.

    .venv/Scripts/python scripts/build_trails.py data/mountain.zip
"""
import collections
import heapq
import io
import json
import math
import struct
import sys
import zipfile
from pathlib import Path

from pyproj import CRS, Transformer

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_highways as hw  # noqa: E402

OUT = hw.ROOT / "app" / "static" / "trails.bin"
# 고속도로(옆 10m·높이 4m)보다 느슨하게: 등산로는 가늘고 많다(54만 → 약 절반). 높이 6m < 띠를 띄우는 8m
hw.TOL = 15.0
hw.simplify.__defaults__ = (None, 6.0)   # tol_v 기본값
_tr = {}


def name(i):
    return i.filename if i.flag_bits & 0x800 else i.filename.encode("cp437").decode("cp949", "replace")


def polylines(shp):
    o = 100
    while o < len(shp):
        ln = struct.unpack(">i", shp[o + 4:o + 8])[0] * 2
        typ = struct.unpack("<i", shp[o + 8:o + 12])[0]
        if typ in (3, 13, 23):
            np_, nn = struct.unpack("<2i", shp[o + 44:o + 52])
            parts = list(struct.unpack(f"<{np_}i", shp[o + 52:o + 52 + 4 * np_])) + [nn]
            p0 = o + 52 + 4 * np_
            pts = struct.unpack(f"<{2 * nn}d", shp[p0:p0 + 16 * nn])
            for a, b in zip(parts, parts[1:]):
                yield [(pts[2 * k], pts[2 * k + 1]) for k in range(a, b)]
        o += 8 + ln


def dbf(b):
    n, hl, rl = struct.unpack("<IHH", b[4:12])
    fields = [(b[i:i + 11].split(b"\0")[0].decode(), b[i + 16]) for i in range(32, hl - 1, 32)]
    for r in range(n):
        rec, o, row = b[hl + r * rl + 1: hl + (r + 1) * rl], 0, {}
        for k, ln in fields:
            row[k] = rec[o:o + ln].decode("cp949", "replace").strip()
            o += ln
        yield row


def points(shp):
    o = 100
    while o < len(shp):
        ln = struct.unpack(">i", shp[o + 4:o + 8])[0] * 2
        if struct.unpack("<i", shp[o + 8:o + 12])[0] in (1, 11, 21):
            yield struct.unpack("<2d", shp[o + 12:o + 28])
        else:
            yield None
        o += 8 + ln


def mountain(raw):
    """→ (선 [[(x, y)]], 안전지점 [(종류, x, y)]) 웹 메르카토르"""
    z = zipfile.ZipFile(io.BytesIO(raw))
    files = {name(i): i for i in z.infolist()}
    lines, spots = [], []
    for s in [n for n in files if n.startswith("PMNTN_") and n.endswith(".shp")]:
        prj = s[:-4] + ".prj"
        wkt = z.read(files[prj]).decode("ascii", "replace") if prj in files else None
        if not wkt:
            continue
        if wkt not in _tr:
            _tr[wkt] = Transformer.from_crs(CRS.from_wkt(wkt), "EPSG:3857", always_xy=True)
        t = _tr[wkt]
        if "SPOT" in s:   # PMNTN_SPOT_…, 일부 산은 PMNTN_SAFE_SPOT_…
            dbf_name = s[:-4] + ".dbf"
            rows = list(dbf(z.read(files[dbf_name]))) if dbf_name in files else []
            for row, pt in zip(rows, points(z.read(files[s]))):
                if pt:
                    x, y = t.transform(*pt)
                    spots.append((row.get("MANAGE_SP2", ""), x, y))
            continue
        for line in polylines(z.read(files[s])):
            if len(line) < 2:
                continue
            xs, ys = t.transform([p[0] for p in line], [p[1] for p in line])
            lines.append(list(zip(xs, ys)))
    return lines, spots


def main_flags(lines, hs, spots):
    """주 등산로 추정. 이은 줄(갈림목~갈림목)을 연결망의 변으로 보고, 안전지점 '시종점'(들머리)에서 '정상'까지
    가장 짧은 길들을 모두 주 등산로로 삼는다. 시종점이 없으면 낮은 쪽 막다른 끝, 정상이 없으면 가장 높은 마디."""
    key = lambda p: (round(p[0] / 10), round(p[1] / 10))   # 10m 격자로 끝점을 맞춘다
    node, adj, hgt = {}, collections.defaultdict(list), {}

    def nid(p, h):
        k = key(p)
        if k not in node:
            node[k] = len(node)
            hgt[node[k]] = h
        return node[k]
    ends = []
    for i, (ln, h) in enumerate(zip(lines, hs)):
        a, b = nid(ln[0], h[0]), nid(ln[-1], h[-1])
        L = sum(math.dist(p, q) for p, q in zip(ln, ln[1:]))
        adj[a].append((b, L, i))
        adj[b].append((a, L, i))
        ends.append((a, b))
    if not node:
        return []
    xy = {v: (k[0] * 10, k[1] * 10) for k, v in node.items()}

    def nearest(x, y, lim):
        best, bd = None, lim
        for v, (vx, vy) in xy.items():
            d = math.hypot(vx - x, vy - y)
            if d < bd:
                best, bd = v, d
        return best
    heads = {v for t, x, y in spots if t == "시종점" for v in [nearest(x, y, 80)] if v is not None}
    tops = {v for t, x, y in spots if t in ("정상", "정상부") for v in [nearest(x, y, 150)] if v is not None}
    if not tops:
        tops = {max(hgt, key=hgt.get)}
    if not heads:
        lo, hi = min(hgt.values()), max(hgt.values())
        heads = {v for v in adj if len(adj[v]) == 1 and hgt[v] <= lo + 0.4 * (hi - lo)}
    # 길가 시설(이정표·안내판·벤치·화장실 등): 사람이 많이 다니는 길일수록 많다. 줄마다 30m 안 시설 수
    FAC = {"이정표", "안내판또는지도", "안내판", "벤치", "화장실", "정자", "조망점", "가로등", "시설물(운동기구 등)", "음수대", "대피소", "주차장"}
    fac = [0] * len(lines)
    for t, x, y in spots:
        if t not in FAC:
            continue
        for i, ln in enumerate(lines):
            if any(abs(px - x) < 30 and abs(py - y) < 30 for px, py in ln[::2]):
                fac[i] += 1
                break
    lens = [sum(math.dist(p, q) for p, q in zip(ln, ln[1:])) for ln in lines]
    routes = []   # (정상, 들머리, [줄 번호])
    for t in tops:   # 정상에서 거꾸로 다익스트라 → 각 들머리까지 되짚는다
        dist, prev, pq = {t: 0.0}, {}, [(0.0, t)]
        while pq:
            d, v = heapq.heappop(pq)
            if d > dist.get(v, 1e18):
                continue
            for w, L, i in adj[v]:
                if d + L < dist.get(w, 1e18):
                    dist[w], prev[w] = d + L, (v, i)
                    heapq.heappush(pq, (d + L, w))
        for h in heads:
            v, path = h, []
            while v in prev:
                v, i = prev[v]
                path.append(i)
            if path:
                routes.append((t, h, path))
    use = collections.Counter(i for _, _, p in routes for i in p)   # 여러 길이 함께 지나는 줄일수록 주 등산로답다
    main = [False] * len(lines)
    by_top = collections.defaultdict(list)
    for t, h, path in routes:
        L = sum(lens[i] for i in path) or 1
        shared = sum(use[i] * lens[i] for i in path) / L        # 길이로 잰 평균 겹침
        dens = sum(fac[i] for i in path) / (L / 1000)            # km당 길가 시설
        sector = int((math.atan2(xy[h][1] - xy[t][1], xy[h][0] - xy[t][0]) + math.pi) / (math.pi / 2)) % 4   # 정상에서 본 들머리 방향(4구역)
        by_top[t].append((shared + 2 * dens, path, sector))
    for t, rs in by_top.items():
        # 정상마다 1) 방향 4구역에서 점수가 가장 높은 길 하나씩(들머리가 시내 쪽에 몰려도 여러 방향 길이 나오게),
        # 2) 남은 자리(모두 합쳐 들머리 길의 30%, 1~6개)를 점수 순으로. 이미 고른 길과 거의 겹치는 길(새 구간 40% 미만)은 건너뛴다
        rs.sort(key=lambda r: -r[0])
        want, got, done = min(6, max(1, math.ceil(len(rs) * 0.3))), 0, set()

        def take(path):
            L = sum(lens[i] for i in path) or 1
            if got and sum(lens[i] for i in path if not main[i]) / L < 0.4:
                return False
            for i in path:
                main[i] = True
            return True
        for _, path, sec in rs:
            if sec not in done and take(path):
                done.add(sec)
                got += 1
        for _, path, sec in rs:
            if got >= max(want, len(done)):
                break
            if take(path):
                got += 1
    return main


def mountain_name(raw):
    """PMNTN_<산이름>_<산코드>.shp 파일 이름에서 산 이름"""
    z = zipfile.ZipFile(io.BytesIO(raw))
    for i in z.infolist():
        n = name(i)
        if n.startswith("PMNTN_") and "SPOT" not in n and n.endswith(".shp"):
            return n[6:-4].rsplit("_", 1)[0]
    return ""


def main(path):
    outer = zipfile.ZipFile(path)
    out, index, n = [], [], 0
    mlen = tlen = 0.0
    for i in outer.infolist():
        f = i.filename
        if not f.endswith(".zip") or f.endswith(("_geojson.zip", "_gpx.zip")):
            continue
        raw = outer.read(i)
        segs, spots = mountain(raw)
        segs = [s for s in segs if 30 < s[0][0] / 1e5 < 300]   # 엉뚱한 좌표 거르기(대략 동경 124~132°)
        if not segs:
            continue
        # 산마다 따로 잇는다(다른 산 길과 섞이지 않게). 산 하나 = trails.bin의 이어진 줄 묶음
        lines = [[(x, y) for x, y, _ in ln] for _, ln in hw.chain([(0, sg) for sg in segs])]
        lines = [ln for ln in lines if len(ln) >= 2]
        shaped = [hw.shape(0, ln) for ln in lines]
        flags = main_flags([p for p, _ in shaped], [h for _, h in shaped], spots)
        a0, xs, ys = len(out), [], []
        for (pts, hs), m in zip(shaped, flags):
            out.append((1 if m else 0, pts, hs))
            n += len(pts)
            xs += [p[0] for p in pts]
            ys += [p[1] for p in pts]
            L = sum(math.dist(p, q) for p, q in zip(pts, pts[1:]))
            tlen += L
            mlen += L if m else 0
        index.append({"name": mountain_name(raw), "code": Path(f).stem, "a": a0, "n": len(out) - a0,
                      "box": [round(min(xs)), round(min(ys)), round(max(xs)), round(max(ys))]})
    buf = bytearray(struct.pack("<II", len(out), n))
    buf += bytes(k for k, _, _ in out) + bytes(-len(out) & 3)
    buf += struct.pack(f"<{len(out)}I", *(len(p) for _, p, _ in out))
    xyz = []
    for _, pts, hs in out:
        for (x, y), h in zip(pts, hs):
            xyz += [round(x), round(y), round(h * 10)]
    buf += struct.pack(f"<{len(xyz)}i", *xyz)
    OUT.write_bytes(buf)
    OUT.with_suffix(".json").write_text(json.dumps({"mountains": index}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"산 {len(index)}, 줄 {len(out)}, 점 {n}, 주 등산로 길이 {mlen / max(tlen, 1):.0%}, {len(buf) / 1e6:.1f} MB → {OUT}")


if __name__ == "__main__":
    main(sys.argv[1])
