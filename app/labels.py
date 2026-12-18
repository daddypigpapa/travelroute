"""3D 지도의 지명. 바탕 지도에 박힌 글자는 확대 단계마다 크기가 바뀌고 3D에서 산비탈에 휘어 붙으므로,
3D 바탕은 글자 없는 지도(CARTO voyager_nolabels)를 쓰고 지명은 OpenFreeMap 벡터 타일(OpenMapTiles 형식)의
점 자료만 골라 브라우저가 화면에 세운 글자로 그린다.

벡터 타일은 protobuf(Mapbox Vector Tile 2.1)다. 점 지명만 필요해서 작은 해독기를 직접 둔다(의존성 없음).
"""
import json
import math
import sqlite3
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from . import net, providers

TILEJSON = "https://tiles.openfreemap.org/planet"
LABEL_MAX_Z = 14                     # OpenFreeMap 벡터 타일의 가장 세밀한 단계
LAYERS = ("place", "mountain_peak", "water_name", "transportation_name")

# 우선순위(작을수록 먼저 그린다). 같은 종류 안에서는 rank가 작은 것이 먼저
KIND = {
    "country": 0, "state": 1, "province": 1, "city": 2, "town": 3, "island": 4,
    "village": 5, "suburb": 5, "peak": 6, "lake": 6, "bay": 6, "sea": 1, "ocean": 0,
    "hamlet": 8, "quarter": 8, "neighbourhood": 9, "isolated_dwelling": 9, "volcano": 6, "saddle": 7,
    "borough": 4, "road": 7,
}


# --- protobuf ---------------------------------------------------------------------------------
def _varint(b, i):
    v = s = 0
    while True:
        c = b[i]; i += 1
        v |= (c & 0x7F) << s
        if c < 0x80:
            return v, i
        s += 7


def _fields(b):
    """(번호, 형, 값) 차례로. 형 0=varint, 2=길이 있는 bytes, 1·5=고정 64·32비트(bytes)."""
    i, n = 0, len(b)
    while i < n:
        key, i = _varint(b, i)
        f, t = key >> 3, key & 7
        if t == 0:
            v, i = _varint(b, i)
        elif t == 2:
            ln, i = _varint(b, i)
            v = b[i:i + ln]; i += ln
        elif t == 1:
            v = b[i:i + 8]; i += 8
        elif t == 5:
            v = b[i:i + 4]; i += 4
        else:
            raise ValueError(f"protobuf 형 {t}")
        yield f, t, v


def _packed(b):
    i, out = 0, []
    while i < len(b):
        v, i = _varint(b, i)
        out.append(v)
    return out


def _value(b):
    for f, t, v in _fields(b):
        if f == 1:
            return v.decode("utf-8")
        if f == 2:
            return struct.unpack("<f", v)[0]
        if f == 3:
            return struct.unpack("<d", v)[0]
        if f in (4, 5):
            return v
        if f == 6:
            return (v >> 1) ^ -(v & 1)
        if f == 7:
            return bool(v)
    return None


def _zz(n):
    return (n >> 1) ^ -(n & 1)


def _lines(geom):
    """선 명령(MoveTo 1, LineTo 2)을 조각별 점 목록으로."""
    parts, x, y, i = [], 0, 0, 0
    while i < len(geom):
        cmd, cnt = geom[i] & 7, geom[i] >> 3
        i += 1
        for _ in range(cnt):
            x += _zz(geom[i]); y += _zz(geom[i + 1]); i += 2
            if cmd == 1:
                parts.append([(x, y)])
            elif parts:
                parts[-1].append((x, y))
    return [p for p in parts if len(p) > 1]


def decode(pbf, want=LAYERS):
    """{층 이름: [(속성 dict, 점 (x, y) 또는 선 [[(x, y)…]…])]}, 좌표는 타일 안 0~1. 점은 첫 점만."""
    out = {}
    for f, t, layer in _fields(pbf):
        if f != 3:
            continue
        name, keys, vals, feats, extent = None, [], [], [], 4096
        for g, _, v in _fields(layer):
            if g == 1:
                name = v.decode("utf-8")
            elif g == 2:
                feats.append(v)
            elif g == 3:
                keys.append(v.decode("utf-8"))
            elif g == 4:
                vals.append(_value(v))
            elif g == 5:
                extent = v
        if name not in want:
            continue
        rows = out.setdefault(name, [])
        for fb in feats:
            tags, gtype, geom = [], 0, []
            for g, _, v in _fields(fb):
                if g == 2:
                    tags = _packed(v)
                elif g == 3:
                    gtype = v
                elif g == 4:
                    geom = _packed(v)
            if len(geom) < 3 or gtype not in (1, 2):
                continue
            props = {keys[tags[k]]: vals[tags[k + 1]] for k in range(0, len(tags) - 1, 2)}
            if gtype == 1:
                x, y = _zz(geom[1]), _zz(geom[2])
                rows.append((props, (x / extent, y / extent)))
            else:   # 선(도로): 조각마다 점 목록, 타일 안 0~1
                rows.append((props, [[(u / extent, v / extent) for u, v in part] for part in _lines(geom)]))
    return out


# --- 타일 → 지명 목록 -----------------------------------------------------------------------------
def _lnglat(z, x, y, u, v):
    n = 2 ** z
    lng = (x + u) / n * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + v) / n))))
    return round(lat, 6), round(lng, 6)


# --- 행정 단위: 이름 끝 글자로 나눈다(OSM 분류는 구가 suburb·borough로 갈리고 동이 village에도 있다) ----------
def admin_of(cls, name):
    """구 gu, 읍·면 em, 리 ri, 동(·가) dong, 자연마을 hamlet. 해당 없으면 None."""
    last = name[-1:]
    if cls in ("suburb", "borough", "quarter", "neighbourhood", "village", "town", "hamlet"):
        if last == "구":
            return "gu"
        if last in ("읍", "면") and cls in ("town", "village"):
            return "em"
        if last == "리" and cls in ("village", "hamlet"):
            return "ri"
        if last in ("동", "가"):
            return "dong"
        if cls == "hamlet":
            return "hamlet"
    return None


def road_of(name):
    """도로명 끝: 대로 daero, 로 ro, 길 gil. 그 밖(나들목·분기점·교량 이름 등)은 None."""
    if name.endswith("대로"):
        return "daero"
    if name.endswith("로"):
        return "ro"
    if name.endswith("길"):
        return "gil"
    return None


# --- 도(道)인가 광역·특별시·세종인가: 읍면·리를 표시하는 줌이 다르다 ----------------------------------
# 광역·특별시·세종의 넉넉한 범위(남, 서, 북, 동). 이 밖은 모두 도라서 묻지 않는다.
# 안쪽 점만 카카오 좌표→행정구역 API로 시도를 묻고 디스크(REGION_DB)에 영구 보관한다
METRO_BOXES = [
    (37.38, 126.70, 37.75, 127.25),   # 서울
    (34.85, 128.70, 35.45, 129.35),   # 부산
    (35.55, 128.30, 36.40, 128.90),   # 대구(군위 포함)
    (36.90, 124.50, 38.05, 126.85),   # 인천(강화·옹진 섬 포함)
    (35.00, 126.60, 35.30, 127.05),   # 광주
    (36.15, 127.20, 36.55, 127.60),   # 대전
    (35.30, 128.90, 35.75, 129.50),   # 울산
    (36.38, 127.10, 36.76, 127.45),   # 세종
]
REGION_DB = None   # main이 정한다(tile_cache/region.sqlite)
_region_lock = threading.Lock()


def _in_metro_box(lat, lng):
    return any(s <= lat <= n and w <= lng <= e for s, w, n, e in METRO_BOXES)


def kakao_sido(lat, lng):
    r = httpx.get("https://dapi.kakao.com/v2/local/geo/coord2regioncode.json", params={"x": lng, "y": lat},
                  headers=providers._kakao_headers(), timeout=10, verify=providers._VERIFY)
    r.raise_for_status()
    docs = r.json().get("documents") or []
    return docs[0]["region_1depth_name"] if docs else ""


region_lookup = kakao_sido   # 시험에서 바꿔 끼운다


def _db():
    REGION_DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(REGION_DB, timeout=30)
    c.execute("CREATE TABLE IF NOT EXISTS sido (k TEXT PRIMARY KEY, name TEXT)")
    return c


def metro_flags(points):
    """[(lat, lng)] → [True(광역·특별시·세종) | False(도)]. 범위 밖은 바로 False, 안쪽은 캐시 또는 카카오.
    키가 없거나 묻기에 실패한 점은 도로 본다(저장하지 않아 다음에 다시 묻는다)."""
    keys = [f"{lat:.4f},{lng:.4f}" if _in_metro_box(lat, lng) else None for lat, lng in points]
    ask = sorted({k for k in keys if k})
    names = {}
    if ask and REGION_DB:
        with _region_lock:
            c = _db()
            try:
                for i in range(0, len(ask), 500):
                    chunk = ask[i:i + 500]
                    names.update(c.execute(f"SELECT k, name FROM sido WHERE k IN ({','.join('?' * len(chunk))})", chunk))
            finally:
                c.close()
        miss = [k for k in ask if k not in names]
        if miss:
            def one(k):
                try:
                    return k, region_lookup(*map(float, k.split(",")))
                except (providers.MissingKey, httpx.HTTPError, KeyError, ValueError):
                    return k, None
            with ThreadPoolExecutor(8) as ex:
                got = [(k, n) for k, n in ex.map(one, miss) if n is not None]
            names.update(got)
            if got:
                with _region_lock:
                    c = _db()
                    try:
                        c.executemany("INSERT OR REPLACE INTO sido VALUES (?, ?)", got)
                        c.commit()
                    finally:
                        c.close()
    metro = lambda n: bool(n) and n.endswith(("광역시", "특별시", "특별자치시"))
    return [bool(k) and metro(names.get(k, "")) for k in keys]


def _road_point(parts):
    """가장 긴 조각의 길이 중간 지점과 그 조각 길이(타일 단위)."""
    best, blen = None, -1.0
    for pts in parts:
        segs = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
        if sum(segs) > blen:
            best, blen = (pts, segs), sum(segs)
    pts, segs = best
    half, acc = blen / 2, 0.0
    for (a, b), d in zip(zip(pts, pts[1:]), segs):
        if acc + d >= half and d > 0:
            t = (half - acc) / d
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), blen
        acc += d
    return pts[0], blen


def is_mountain(cls, name):
    """산 이름만: 고개 이름(~재·~치·~고개), 삼각점·비석·바위, 숫자로 시작하는 무명봉(1429봉)은 뺀다.
    saddle(고개)로 올라간 것은 여기서 거르지 않고 peaks_of가 고도로 가린다."""
    if cls not in ("peak", "volcano", "saddle"):
        return False
    if name.endswith(("재", "치", "고개")) or name[0].isdigit():
        return False
    return not any(w in name for w in ("삼각점", "비석", "바위", "표지석", "정상석"))


def is_summit(lat, lng, r_m=400):
    """고도 자료로 그 자리가 꼭대기인지: 둘레 8곳(r_m)이 모두 더 낮으면 꼭대기. 선자령처럼 OSM에 고개(saddle)로
    올라간 산을 살리고, 피덕령 같은 진짜 고개(옆이 더 높다)는 뺀다. 고도 자료가 없으면 꼭대기로 본다."""
    from . import dem
    try:
        c = dem.elevation_at(lng, lat)
        k = math.cos(math.radians(lat))
        ring = [dem.elevation_at(lng + r_m * math.sin(a) / (111000 * k), lat + r_m * math.cos(a) / 111000)
                for a in (i * math.pi / 4 for i in range(8))]
    except Exception:
        return True
    return c >= max(ring)


def peaks_of(pbf, z, x, y):
    """타일 안 봉우리 [{n, lat, lng, e}] (이름 없는 것 빼고, 높이 없는 것은 e 없음)."""
    out = []
    for p, pt in decode(pbf, want=("mountain_peak",)).get("mountain_peak", []):
        name = p.get("name:ko") or p.get("name")
        if not name or not isinstance(pt, tuple) or not (0 <= pt[0] < 1 and 0 <= pt[1] < 1):
            continue
        if not is_mountain(p.get("class", "peak"), name):
            continue
        lat, lng = _lnglat(z, x, y, *pt)
        if p.get("class") == "saddle" and (p.get("ele") is None or not is_summit(lat, lng)):
            continue
        d = {"n": name, "lat": lat, "lng": lng}
        if p.get("ele") is not None:
            d["e"] = int(p["ele"])
        out.append(d)
    return out


def km_between(a, b):
    p = math.radians
    h = math.sin(p(b[0] - a[0]) / 2) ** 2 + math.cos(p(a[0])) * math.cos(p(b[0])) * math.sin(p(b[1] - a[1]) / 2) ** 2
    return 12742 * math.asin(math.sqrt(min(1.0, h)))


def peaks_near(lat, lng, r_km, n, get_pbf):
    """중심에서 r_km 안의 봉우리를 높은 순으로 n개 [{n, lat, lng, e, d: 거리 km}].
    반경 40km 이상은 z11, 그 아래는 z12 타일을 덮어 모은다(z12에는 이름 있는 봉우리가 거의 다 있다: 강릉 부근 36개 중 35개)."""
    z = 11 if r_km >= 30 else 12
    nn = 2 ** z
    def tile(la, lo):
        return (int((lo + 180) / 360 * nn), int((1 - math.asinh(math.tan(math.radians(la))) / math.pi) / 2 * nn))
    dlat = r_km / 111.0
    dlng = r_km / (111.0 * math.cos(math.radians(lat)))
    x0, y0 = tile(lat + dlat, lng - dlng)
    x1, y1 = tile(lat - dlat, lng + dlng)
    keys = [(z, x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    with ThreadPoolExecutor(8) as ex:
        found = [d for ps in ex.map(lambda k: peaks_of(get_pbf(*k), *k), keys) for d in ps]
    out = []
    for d in found:
        if d.get("e") is None:
            continue
        dist = km_between((lat, lng), (d["lat"], d["lng"]))
        if dist <= r_km:
            out.append({**d, "d": round(dist, 2)})
    out.sort(key=lambda d: -d["e"])
    kept = []   # 같은 봉우리에 이름이 둘(선자령·선자령 비석 등): 200m 안이면 높은 쪽 하나만
    for d in out:
        if all(km_between((d["lat"], d["lng"]), (k["lat"], k["lng"])) > 0.2 for k in kept):
            kept.append(d)
    return kept[:n]


def labels_of(pbf, z, x, y):
    """[{n: 이름, k: 종류, r: 순위, lat, lng, e: 고도(봉우리), a: 행정 단위, m: 광역시 여부, w: 도로명 종류}]
    우선순위 순서. 한글 이름이 있으면 그것을 쓴다. 도로명은 이름마다 타일 안에서 가장 긴 조각의 가운데 한 곳."""
    out, roads = [], {}
    for layer, rows in decode(pbf).items():
        if layer == "transportation_name":
            for p, parts in rows:
                name = p.get("name:ko") or p.get("name")
                kind = road_of(name or "")
                if not kind or not isinstance(parts, list) or not parts:
                    continue
                (u, v), ln = _road_point(parts)
                if 0 <= u < 1 and 0 <= v < 1 and ln > roads.get(name, (0, None))[0]:
                    roads[name] = (ln, (kind, u, v))
            continue
        for p, pt in rows:
            if not isinstance(pt, tuple):
                continue   # 지명 층의 선·면은 쓰지 않는다
            u, v = pt
            if not (0 <= u < 1 and 0 <= v < 1):
                continue   # 타일 바깥 여백(buffer)의 점은 이웃 타일이 낸다
            name = p.get("name:ko") or p.get("name")
            if not name:
                continue
            kind = "peak" if layer == "mountain_peak" else p.get("class", "")
            if kind not in KIND:
                continue
            lat, lng = _lnglat(z, x, y, u, v)
            d = {"n": name, "k": kind, "r": int(p.get("rank") or 0), "lat": lat, "lng": lng}
            if layer == "mountain_peak" and p.get("ele") is not None:
                d["e"] = int(p["ele"])
            a = admin_of(kind, name)
            if a:
                d["a"] = a
            out.append(d)
    for name, (_, (kind, u, v)) in roads.items():
        lat, lng = _lnglat(z, x, y, u, v)
        out.append({"n": name, "k": "road", "r": 0, "lat": lat, "lng": lng, "w": kind})
    need = [d for d in out if d.get("a") in ("em", "ri")]   # 줌 규칙이 도와 광역시에서 다른 것만 묻는다
    for d, m in zip(need, metro_flags([(d["lat"], d["lng"]) for d in need])):
        if m:
            d["m"] = 1
    out.sort(key=lambda d: (KIND[d["k"]], d["r"], -d.get("e", 0)))
    return out


# --- 타일 주소: TileJSON의 tiles 주소는 OpenFreeMap이 자료를 새로 만들 때 바뀐다(하루 동안 기억) ---
_tj = {"url": None, "t": 0.0}
_tj_lock = threading.Lock()


def tile_url():
    with _tj_lock:
        if not _tj["url"] or time.time() - _tj["t"] > 86400:
            _tj["url"] = net.limited_get(TILEJSON).json()["tiles"][0]
            _tj["t"] = time.time()
        return _tj["url"]


def fetch_pbf(z, x, y):
    return net.limited_get(tile_url().format(z=z, x=x, y=y)).content


def to_json(items):
    return json.dumps(items, ensure_ascii=False, separators=(",", ":"))
