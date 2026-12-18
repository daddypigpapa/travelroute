"""3D용 글자 없는 바탕 지도를 서버에서 그린다.

바탕 지도에 박힌 글자는 확대 단계마다 크기가 바뀌고 3D에서 산비탈에 휘어 붙는다. 글자 없는 바탕을 주는
무료 서비스(CARTO nolabels)는 이제 키를 요구하므로, 지명과 같은 OpenFreeMap 벡터 타일(OpenMapTiles 형식)에서
물·숲·논밭·도로·철도·건물만 PIL로 그린다(256px, 두 배로 그려 줄여 계단 없앰). 지명은 labels.py가 따로 낸다.

벡터 타일은 512px 기준이라 바탕 z는 벡터 z-1을 쓰고(지명과 같다), z15 이상은 z14 타일을 확대해 그린다.
"""
import io
from collections import OrderedDict
from threading import Lock

from PIL import Image, ImageDraw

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

# 도로: (채움, 테두리, 기준 너비 px@z12, 보이기 시작 z). 아래쪽부터 그린다
ROADS = [
    ("path", "#f8f4ee", None, 0.5, 14), ("track", "#c9b18a", None, 0.6, 13), ("service", "#ffffff", "#c8c8c8", 0.7, 14),
    ("minor", "#ffffff", "#bdbdbd", 1.0, 12), ("tertiary", "#ffffff", "#9f9f9f", 1.3, 11),
    ("secondary", "#f7fabf", "#8a9530", 1.6, 9), ("primary", "#fcd6a4", "#b07a17", 1.9, 8),
    ("trunk", "#f9b29c", "#c8573a", 2.1, 6), ("motorway", "#e892a2", "#d1385f", 2.3, 5),
]
ROAD = {r[0]: r for r in ROADS}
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

    def line(rings, color, width):
        wpx = max(1, round(width * SS))
        for r in rings:
            if len(r) >= 2:
                d.line(pts(r), fill=color, width=wpx, joint="curve" if wpx > 2 else None)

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

    roads = [(p, rings) for p, t, rings in layers.get("transportation", []) if t == 2]
    rail = [r for p, r in roads if p.get("class") in ("rail", "transit") and z >= RAIL[2]]
    roads = [(ROAD[p["class"]], p, r) for p, r in roads if p.get("class") in ROAD and z >= ROAD[p["class"]][4]]
    order = {name: i for i, (name, *_) in enumerate(ROADS)}
    roads.sort(key=lambda a: (a[1].get("brunnel") == "bridge", order[a[0][0]]))
    for (name, col, case, base, _), p, rings in roads:   # 테두리 먼저, 그 위에 채움
        if case and z >= 10:
            line(rings, case, _w(base, z) + 1.0)
    for (name, col, case, base, _), p, rings in roads:
        line(rings, "#d8d2c8" if p.get("brunnel") == "tunnel" else col, _w(base, z))
    for rings in rail:
        line(rings, RAIL[0], _w(RAIL[1], z))

    buf = io.BytesIO()
    img.resize((256, 256), Image.LANCZOS).save(buf, "PNG", optimize=False)
    return buf.getvalue()
