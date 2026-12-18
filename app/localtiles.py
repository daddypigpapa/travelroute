"""내장 원자료: Planetiler로 만든 남한 벡터 타일(OpenMapTiles 형식, OpenFreeMap과 같은 층·속성).

처음 가는 곳의 3D 바탕·지명은 OpenFreeMap 벡터 타일 받기(0.4~0.5초)가 대부분이라, 남한은 미리 만들어 둔
파일(tile_cache/osm/korea.mbtiles)에서 읽는다. 만들기는 scripts/build_korea_tiles.py.

남한 자료(Geofabrik south-korea)에는 북한·일본 쪽 지물이 없다. 그래서 타일이 Geofabrik 경계(.poly) 안에
통째로 들어갈 때만 이 파일을 쓰고, 경계에 걸치거나 밖인 타일은 지금처럼 OpenFreeMap에서 받는다.
"""
import gzip
import sqlite3
import threading
from math import atan, degrees, pi, sinh
from pathlib import Path

MBTILES: Path | None = None   # main.py가 정한다
POLY: Path | None = None

_lock = threading.Lock()
_local = threading.local()
_rings = None                  # 경계: 바깥 고리 [(경도, 위도)…] 목록과 구멍 목록


def _poly():
    """Geofabrik .poly → (바깥 고리들, 구멍들). 파일이 없으면 None."""
    global _rings
    with _lock:
        if _rings is None:
            if not (POLY and POLY.exists()):
                return None
            outer, holes, cur, hole = [], [], None, False
            for line in POLY.read_text(encoding="utf-8").splitlines()[1:]:
                s = line.strip()
                if not s:
                    continue
                if s == "END":
                    if cur is None:
                        break                      # 파일 끝
                    (holes if hole else outer).append(cur)
                    cur = None
                elif cur is None:
                    cur, hole = [], s.startswith("!")
                else:
                    a, b = s.split()[:2]
                    cur.append((float(a), float(b)))
            _rings = (outer, holes)
        return _rings


def _inside_ring(lng, lat, ring):
    c = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > lat) != (y2 > lat) and lng < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            c = not c
    return c


def inside(lng, lat):
    p = _poly()
    if not p:
        return False
    outer, holes = p
    return any(_inside_ring(lng, lat, r) for r in outer) and not any(_inside_ring(lng, lat, r) for r in holes)


def _bounds(z, x, y):
    n = 2 ** z
    lng = lambda i: i / n * 360 - 180
    lat = lambda j: degrees(atan(sinh(pi * (1 - 2 * j / n))))
    return lng(x), lat(y + 1), lng(x + 1), lat(y)   # 서, 남, 동, 북


def covers(z, x, y):
    """이 타일이 내장 자료로 온전한가: 네 모서리·가운데가 경계 안이고, 경계선의 꼭짓점이 타일 안에 없다."""
    if not (MBTILES and MBTILES.exists()):
        return False
    w, s, e, n = _bounds(z, x, y)
    if not all(inside(a, b) for a, b in ((w, s), (w, n), (e, s), (e, n), ((w + e) / 2, (s + n) / 2))):
        return False
    outer, holes = _poly()
    return not any(w <= a <= e and s <= b <= n for r in outer + holes for a, b in r)


def _db():
    c = getattr(_local, "db", None)
    if c is None:
        c = _local.db = sqlite3.connect(f"file:{MBTILES}?mode=ro", uri=True, check_same_thread=False)
    return c


def get(z, x, y):
    """내장 벡터 타일 bytes(압축 푼 것). 이 타일을 내장 자료로 쓸 수 없으면 None. 경계 안인데 비어 있으면 b""."""
    if not covers(z, x, y):
        return None
    row = _db().execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                        (z, x, 2 ** z - 1 - y)).fetchone()   # MBTiles는 y를 아래에서 센다(TMS)
    if not row:
        return b""
    data = bytes(row[0])
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def info():
    """내장 자료의 만든 날·범위(없으면 None)."""
    if not (MBTILES and MBTILES.exists()):
        return None
    return dict(_db().execute("SELECT name, value FROM metadata WHERE name IN ('name','version','bounds','maxzoom','planetiler:osm:osmosisreplicationtime')"))
