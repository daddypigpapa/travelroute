"""3D 지도의 지명. 바탕 지도에 박힌 글자는 확대 단계마다 크기가 바뀌고 3D에서 산비탈에 휘어 붙으므로,
3D 바탕은 글자 없는 지도(CARTO voyager_nolabels)를 쓰고 지명은 OpenFreeMap 벡터 타일(OpenMapTiles 형식)의
점 자료만 골라 브라우저가 화면에 세운 글자로 그린다.

벡터 타일은 protobuf(Mapbox Vector Tile 2.1)다. 점 지명만 필요해서 작은 해독기를 직접 둔다(의존성 없음).
"""
import json
import math
import struct
import threading
import time

from . import net

TILEJSON = "https://tiles.openfreemap.org/planet"
LABEL_MAX_Z = 14                     # OpenFreeMap 벡터 타일의 가장 세밀한 단계
LAYERS = ("place", "mountain_peak", "water_name")

# 우선순위(작을수록 먼저 그린다). 같은 종류 안에서는 rank가 작은 것이 먼저
KIND = {
    "country": 0, "state": 1, "province": 1, "city": 2, "town": 3, "island": 4,
    "village": 5, "suburb": 5, "peak": 6, "lake": 6, "bay": 6, "sea": 1, "ocean": 0,
    "hamlet": 8, "quarter": 8, "neighbourhood": 9, "isolated_dwelling": 9, "volcano": 6, "saddle": 7,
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


def decode(pbf, want=LAYERS):
    """{층 이름: [(속성 dict, (x, y) 타일 안 0~1)]}. 점(형 1)의 첫 점만."""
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
            if gtype != 1 or len(geom) < 3:
                continue
            zz = lambda n: (n >> 1) ^ -(n & 1)
            x, y = zz(geom[1]), zz(geom[2])
            props = {keys[tags[k]]: vals[tags[k + 1]] for k in range(0, len(tags) - 1, 2)}
            rows.append((props, (x / extent, y / extent)))
    return out


# --- 타일 → 지명 목록 -----------------------------------------------------------------------------
def _lnglat(z, x, y, u, v):
    n = 2 ** z
    lng = (x + u) / n * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + v) / n))))
    return round(lat, 6), round(lng, 6)


def labels_of(pbf, z, x, y):
    """[{n: 이름, k: 종류, r: 순위, lat, lng, e: 고도(봉우리)}] 우선순위 순서. 한글 이름이 있으면 그것을 쓴다."""
    out = []
    for layer, rows in decode(pbf).items():
        for p, (u, v) in rows:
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
            out.append(d)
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
