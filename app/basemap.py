"""3D용 글자 없는 바탕 지도를 서버에서 그린다.

바탕 지도에 박힌 글자는 확대 단계마다 크기가 바뀌고 3D에서 산비탈에 휘어 붙는다. 글자 없는 바탕을 주는
무료 서비스(CARTO nolabels)는 이제 키를 요구하므로, 지명과 같은 OpenFreeMap 벡터 타일(OpenMapTiles 형식)에서
물·숲·논밭·도로·철도·건물만 PIL로 그린다(256px, 두 배로 그려 줄여 계단 없앰). 지명은 labels.py가 따로 낸다.

벡터 타일은 512px 기준이라 바탕 z는 벡터 z-1을 쓰고(지명과 같다), z15 이상은 z14 타일을 확대해 그린다.
"""
import io
import math
import struct
from collections import OrderedDict
from pathlib import Path
from threading import Lock

from PIL import Image, ImageChops, ImageDraw

from . import labels

SS = 2            # 두 배로 그려 줄인다
SIZE = 256 * SS
BG = "#f2efe9"

LANDCOVER = {"wood": "#c2dcae", "forest": "#c2dcae", "grass": "#d4ebbd", "farmland": "#eef0d5", "wetland": "#d6e8d5",
             "sand": "#f2e6c4", "rock": "#e2ddd6", "ice": "#e2eeee"}
LANDUSE = {"residential": "#e6e1dc", "suburb": "#e6e1dc", "neighbourhood": "#e6e1dc", "commercial": "#f0dcdb",
           "retail": "#f0dcdb", "industrial": "#e9dce6", "railway": "#e6dfe6", "cemetery": "#b9d3bb",
           "military": "#f0e2de", "school": "#f0efd8", "university": "#f0efd8", "college": "#f0efd8",
           "hospital": "#f0efd8", "stadium": "#c9e6cf", "pitch": "#c9e6cf", "playground": "#d6f0dd", "quarry": "#d9d4cf"}
PARK = "#d4ecc4"
WATER = "#aad3df"
BUILDING, BUILDING_LINE = "#d9d0c9", "#c6b8ad"

# 도로: (채움, 테두리, 기준 너비 px@z12, 선 층에서 보이기 시작 z). 아래쪽부터 그린다.
# 국가도로망 단계(2D 줌, 넓게 볼 때 과밀 방지):
#   6~7   핵심 고속국도만(CORE, 7부터 CORE7도)               ← 이름 층(노선 번호가 있는 층)에서 골라 그린다
#   8~9   고속국도(지선 제외, 순환선 포함)        ← 이름 층
#   10~11 모든 고속국도(지선 포함) + 일반국도 1~7호선(이름 층). 나들목 연결로(램프)는 아직
#   12~   모든 도로(일반국도·국지도·지방도·시군도·램프). 동네 길(service·path)은 14부터
ROADS = [
    ("path", "#f8f4ee", None, 0.5, 14), ("track", "#c9b18a", None, 0.6, 13), ("service", "#ffffff", "#c8c8c8", 0.7, 14),
    ("minor", "#ffffff", "#bdbdbd", 1.0, 12), ("tertiary", "#ffffff", "#9f9f9f", 1.3, 12),
    ("secondary", "#f7fabf", "#8a9530", 1.6, 12), ("primary", "#fcd6a4", "#b07a17", 1.9, 12),
    ("trunk", "#f9b29c", "#c8573a", 2.1, 12), ("motorway", "#f3c3cc", "#e08a9f", 2.3, 10),
]
ROAD = {r[0]: r for r in ROADS}
CORE = {"1", "10", "15", "25", "50", "55"}   # 경부·남해·서해안·호남·영동·중앙
CORE7 = {"12", "45"}                          # 줌 7부터: 광주대구·중부내륙
SHORT = {"16", "37"}                          # 두 자리지만 짧은 지선(울산선·제2중부선)


def _refs(p, net):
    """이름 층 도로의 노선 번호(net: KR:expressway 고속국도, KR:national 일반국도). 노선 관계가 없는 고속도로는 ref로"""
    out = set()
    for i in range(1, 6):
        if p.get(f"route_{i}_network") == net and p.get(f"route_{i}_ref"):
            out |= set(str(p[f"route_{i}_ref"]).split(";"))
    if not out and net == "KR:expressway" and p.get("ref") and str(p.get("name:ko") or p.get("name") or "").endswith("고속도로"):
        out = set(str(p["ref"]).split(";"))   # 나들목 연결로의 ref(출구 번호)는 이름이 '~IC'·'~분기점'이라 걸러진다
    return out


def road_level(p):
    """이름 층 도로가 단계 규칙에서 보이기 시작하는 줌: 6 핵심 고속국도, 7 광주대구·중부내륙, 8 고속국도(지선 제외, 순환선 포함),
    10 일반국도 1~7호선. 나머지 고속국도(지선)는 10부터 선 층에서 모두 그리므로 None"""
    c = p.get("class")
    if c == "motorway":
        r = _refs(p, "KR:expressway")
        if r & CORE:
            return 6
        if r & CORE7:
            return 7
        if any((len(s) <= 2 and s not in SHORT) or (len(s) == 3 and s.endswith("00")) for s in r):   # x00 = 순환선
            return 8
    elif c in ("trunk", "primary"):
        if any(s.isdigit() and 1 <= int(s) <= 7 for s in _refs(p, "KR:national")):
            return 10
    return None


_nat = None


def _national():
    """national_roads.bin(scripts/build_national.py) → [(level, bbox, xy 배열)]. 그리기 프로세스마다 한 번 읽는다"""
    global _nat
    if _nat is None:
        import numpy as np
        b = (Path(__file__).parent / "national_roads.bin").read_bytes()
        L, P = struct.unpack_from("<II", b)
        o = 8 + L + (-L % 4)
        lv = b[8:8 + L]
        cnt = np.frombuffer(b, "<u4", L, o)
        xy = np.frombuffer(b, "<i4", 2 * P, o + 4 * L).reshape(-1, 2).astype(float)
        out, k = [], 0
        for i in range(L):
            q = xy[k:k + cnt[i]]; k += cnt[i]
            out.append((lv[i], (*q.min(0), *q.max(0)), q))
        _nat = out
    return _nat
RAIL = ("#8f8f8f", 0.8, 9)


def _zz(n):
    return (n >> 1) ^ -(n & 1)


def geometry(cmds):
    """명령 목록 → 고리(점 목록)들. ClosePath는 첫 점을 다시 붙인다."""
    rings, cur, x, y, i = [], None, 0, 0, 0
    while i < len(cmds):
        c = cmds[i]; i += 1
        cmd, n = c & 7, c >> 3
        if cmd == 7:
            if cur:
                cur.append(cur[0])
            continue
        for _ in range(n):
            x += _zz(cmds[i]); y += _zz(cmds[i + 1]); i += 2
            if cmd == 1:
                cur = [(x, y)]; rings.append(cur)
            else:
                cur.append((x, y))
    return rings


def decode_all(pbf):
    """{층: [(속성, 형, 고리들)]}, extent. 형 1 점, 2 선, 3 면."""
    out, extent = {}, 4096
    for f, _, layer in labels._fields(pbf):
        if f != 3:
            continue
        name, keys, vals, feats = None, [], [], []
        for g, _, v in labels._fields(layer):
            if g == 1:
                name = v.decode("utf-8")
            elif g == 2:
                feats.append(v)
            elif g == 3:
                keys.append(v.decode("utf-8"))
            elif g == 4:
                vals.append(labels._value(v))
            elif g == 5:
                extent = v
        rows = out.setdefault(name, [])
        for fb in feats:
            tags, gtype, geom = [], 0, []
            for g, _, v in labels._fields(fb):
                if g == 2:
                    tags = labels._packed(v)
                elif g == 3:
                    gtype = v
                elif g == 4:
                    geom = labels._packed(v)
            props = {keys[tags[k]]: vals[tags[k + 1]] for k in range(0, len(tags) - 1, 2)}
            rows.append((props, gtype, geometry(geom)))
    return out, extent


_cache, _lock = OrderedDict(), Lock()


def _decoded(key, get_pbf):
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    v = decode_all(get_pbf(*key))
    with _lock:
        _cache[key] = v
        while len(_cache) > 48:
            _cache.popitem(last=False)
    return v


def _w(base, z):
    """기준 너비(px@z12)를 이 단계 256px 화소로."""
    return base * min(8.0, max(0.35, 2 ** ((z - 12) * 0.6)))


def _national_roads(z, x, y, img, lines, pts):
    """줌 6~11 국가도로망 단계: 선 층(빠짐없는 모양)의 고속도로(6~9)·국도(10~11) 가운데 단계에 든 노선 근처만 칠한다.
    노선 번호는 national_roads.bin에 있고, 그 선을 굵게 그린 가면으로 고른다(번호 자료의 작은 끊김은 가면 폭이 메운다)"""
    cand = ("motorway",) if z <= 9 else ("trunk", "primary")
    sel = [(ROAD[p["class"]], p, r) for p, r in lines if p.get("class") in cand and not p.get("ramp")]
    if not sel:
        return
    n = 1 << z
    W = 2 * math.pi * 6378137.0
    x0, y1 = x * W / n - W / 2, W / 2 - y * W / n            # 타일 왼쪽, 위(메르카토르 m)
    k = SIZE * n / W
    pad = 8 / k * SS
    mask = Image.new("L", (SIZE, SIZE), 0)
    md = ImageDraw.Draw(mask)
    mw = (3 if z <= 9 else 6) * SS   # 넓게 볼 때 가면이 굵으면 곁의 다른 고속도로까지 칠해진다
    hit = False
    for lv, (ax, ay, bx, by), q in _national():
        if (lv <= z if z <= 9 else lv == 10) and ax < x0 + W / n + pad and bx > x0 - pad and ay < y1 + pad and by > y1 - W / n - pad:
            p = [((u - x0) * k, (y1 - v) * k) for u, v in q]
            md.line(p, fill=255, width=mw, joint="curve")
            for e in (p[0], p[-1]):
                md.ellipse((e[0] - mw / 2, e[1] - mw / 2, e[0] + mw / 2, e[1] + mw / 2), fill=255)
            hit = True
    if not hit:
        return
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    for pas in (0, 1):   # 테두리 먼저, 그 위에 채움
        for (name, col, case, base, _), p, rings in sel:
            if pas == 0 and not (case and z >= 10):
                continue
            c, w = (case, _w(base, z) + 1.0) if pas == 0 else ("#d8d2c8" if p.get("brunnel") == "tunnel" else col, _w(base, z))
            if z <= 9:   # 넓게 볼 때 고속도로만 남으니 테두리 색으로 조금 굵게(옅은 분홍은 숲 위에서 안 보인다)
                c, w = case, max(w, 1.1)
            wpx = max(1, round(w * SS))
            for r in rings:
                if len(r) >= 2:
                    ld.line(pts(r), fill=c, width=wpx, joint="curve" if wpx > 2 else None)
    a = layer.getchannel("A")
    img.paste(layer, (0, 0), ImageChops.multiply(a, mask))


def render_tile(z, x, y):
    """그리기 프로세스(main._render_pool)에서 부른다: 벡터 타일은 그 프로세스에서 main.ofm_pbf로(내장 원자료 또는 OpenFreeMap)."""
    from . import main
    return render(z, x, y, main.ofm_pbf)


def render(z, x, y, get_pbf):
    """바탕 z/x/y → PNG bytes. get_pbf(vz, vx, vy)는 벡터 타일 bytes."""
    vz = max(0, min(labels.LABEL_MAX_Z, z - 1))
    s = z - vz
    vx, vy = x >> s, y >> s
    layers, extent = _decoded((vz, vx, vy), get_pbf)
    scale = SIZE * (2 ** s) / extent
    ox, oy = (x - (vx << s)) * SIZE, (y - (vy << s)) * SIZE

    def pts(ring):
        return [(px * scale - ox, py * scale - oy) for px, py in ring]

    img = Image.new("RGB", (SIZE, SIZE), BG)
    d = ImageDraw.Draw(img)

    def fill(rings, color, outline=None):
        rings = [pts(r) for r in rings if len(r) >= 3]
        if not rings:
            return
        if len(rings) == 1:
            d.polygon(rings[0], fill=color, outline=outline)
            return
        # 벡터 타일은 바깥 고리를 시계 방향(화면 좌표에서 넓이 > 0), 구멍을 반대로, 바깥 고리 다음에 그 구멍 순으로 둔다.
        # 구멍이 없으면(숲·물을 합친 여러 조각) 그냥 하나씩 칠하고, 있으면 가면에 순서대로 바깥=1, 구멍=0으로 칠한다.
        # (구멍 속 섬은 그 뒤에 오는 바깥 고리라 다시 1). 고리마다 가면을 XOR하던 방식은 칠하기 시간의 40%를 썼다
        sign = [sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:] + r[:1])) for r in rings]
        if all(v >= 0 for v in sign):
            for r in rings:
                d.polygon(r, fill=color)   # 여러 조각 도형은 전처럼 테두리 없이
            return
        xs = [q[0] for r in rings for q in r]; ys = [q[1] for r in rings for q in r]
        x0, y0 = max(0, int(min(xs))), max(0, int(min(ys)))
        x1, y1 = min(SIZE, int(max(xs)) + 2), min(SIZE, int(max(ys)) + 2)
        if x1 <= x0 or y1 <= y0:
            return
        mask = Image.new("1", (x1 - x0, y1 - y0), 0)
        md = ImageDraw.Draw(mask)
        for r, v in zip(rings, sign):
            md.polygon([(px - x0, py - y0) for px, py in r], fill=1 if v >= 0 else 0)
        img.paste(color, (x0, y0, x1, y1), mask=mask)

    def line(rings, color, width, tf=None):
        wpx = max(1, round(width * SS))
        for r in rings:
            if len(r) >= 2:
                d.line((tf or pts)(r), fill=color, width=wpx, joint="curve" if wpx > 2 else None)

    for p, t, rings in layers.get("landcover", []):
        c = LANDCOVER.get(p.get("class")) or LANDCOVER.get(p.get("subclass"))
        if c and t == 3:
            fill(rings, c)
    for p, t, rings in layers.get("landuse", []):
        c = LANDUSE.get(p.get("class"))
        if c and t == 3:
            fill(rings, c)
    for p, t, rings in layers.get("park", []):
        if t == 3:
            fill(rings, PARK)
    for p, t, rings in layers.get("water", []):
        if t == 3:
            fill(rings, WATER)
    for p, t, rings in layers.get("waterway", []):
        if t == 2 and p.get("brunnel") != "tunnel":
            base = {"river": 1.4, "canal": 1.0}.get(p.get("class"), 0.5)
            if p.get("class") in ("river", "canal") or z >= 13:
                line(rings, WATER, _w(base, z))
    for p, t, rings in layers.get("aeroway", []):
        if t == 3:
            fill(rings, "#e0dfe6")
        elif t == 2 and p.get("class") in ("runway", "taxiway"):
            line(rings, "#bbbbcc", _w(3.0 if p.get("class") == "runway" else 1.0, z))
    if z >= 14:
        for p, t, rings in layers.get("building", []):
            if t == 3:
                fill(rings, BUILDING, BUILDING_LINE)
    # 경계선은 국경·휴전선(admin_level 2)만. 행정구역(시도 4 등) 경계는 나중에 따로 켜고 끄는 층으로 그린다
    for p, t, rings in layers.get("boundary", []):
        if t == 2 and p.get("admin_level") == 2 and not p.get("maritime"):
            line(rings, "#a8a0b8", 1.0)

    lines = [(p, rings) for p, t, rings in layers.get("transportation", []) if t == 2]
    rail = [r for p, r in lines if p.get("class") in ("rail", "transit") and z >= RAIL[2]]
    shown = lambda p: z >= (12 if p.get("ramp") else ROAD[p["class"]][4])
    roads = [(ROAD[p["class"]], p, r, pts) for p, r in lines if p.get("class") in ROAD and shown(p)]
    if 6 <= z <= 11:
        _national_roads(z, x, y, img, lines, pts)
    order = {name: i for i, (name, *_) in enumerate(ROADS)}
    roads.sort(key=lambda a: (a[1].get("brunnel") == "bridge", order[a[0][0]]))
    for (name, col, case, base, _), p, rings, tf in roads:   # 테두리 먼저, 그 위에 채움
        if case and z >= 10:
            line(rings, case, _w(base, z) + 1.0, tf)
    for (name, col, case, base, _), p, rings, tf in roads:
        line(rings, "#d8d2c8" if p.get("brunnel") == "tunnel" else col, _w(base, z), tf)
    for rings in rail:
        line(rings, RAIL[0], _w(RAIL[1], z))

    buf = io.BytesIO()
    img.resize((256, 256), Image.LANCZOS).save(buf, "PNG", optimize=False)
    return buf.getvalue()
