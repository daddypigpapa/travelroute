"""고도 타일(terrarium) 저장·제공·고도 조회."""
import io
import json
import math
import sqlite3
import threading
import time
from pathlib import Path
from functools import lru_cache

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from PIL import Image

from . import net


ROOT = Path(__file__).resolve().parent.parent
MAX_Z = 11
BOUNDS = (33.0, 124.5, 38.7, 131.0)   # 남, 서, 북, 동
DEM_DB = ROOT / "dem.sqlite"
URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
router = APIRouter()


def _xy(lng, lat, z):
    n = 2 ** z
    x = (lng + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


@lru_cache(maxsize=None)
def _range(z):
    s, w, n, e = BOUNDS
    x0, y1 = _xy(w, s, z)
    x1, y0 = _xy(e, n, z)
    return range(int(x0), int(x1) + 1), range(int(y0), int(y1) + 1)


def korea_tiles(zmin=5, zmax=11):
    return [(z, x, y) for z in range(zmin, zmax + 1)
            for x in _range(z)[0] for y in _range(z)[1]]


def _connect():
    c = sqlite3.connect(DEM_DB, timeout=30)   # 호출마다 연다: 스레드풀에서 안전
    c.execute("CREATE TABLE IF NOT EXISTS tiles (z INTEGER, x INTEGER, y INTEGER, "
              "png BLOB NOT NULL, fetched_at INTEGER NOT NULL, PRIMARY KEY (z, x, y)) WITHOUT ROWID")
    return c


def get_png(z, x, y):
    c = _connect()
    try:
        row = c.execute("SELECT png FROM tiles WHERE z=? AND x=? AND y=?", (z, x, y)).fetchone()
        if row:
            return bytes(row[0])
        data = net.limited_get(URL.format(z=z, x=x, y=y)).content
        c.execute("INSERT OR IGNORE INTO tiles VALUES (?,?,?,?,?)", (z, x, y, data, int(time.time())))
        c.commit()
        return data
    finally:
        c.close()


@router.get("/dem/{z}/{x}/{y}.png")
def dem_tile(z: int, x: int, y: int):
    if z > MAX_Z or z < 0 or (z, x, y) not in _tileset(z):
        raise HTTPException(404, "타일 범위 밖")
    return Response(clean_png(z, x, y), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


def clean_png(z, x, y):
    """A안(MapLibre raster-dem)용: 물가 첨탑을 걸러낸 값을 다시 terrarium PNG로."""
    return _clean_png(str(DEM_DB), z, x, y)


@lru_cache(maxsize=256)
def _clean_png(db, z, x, y):
    v = np.clip(_meters(z, x, y), -32768, 32767) + 32768
    r = np.floor(v / 256); g = np.floor(v - r * 256); b = np.floor((v - r * 256 - g) * 256)
    buf = io.BytesIO()
    Image.fromarray(np.stack([r, g, b], -1).astype(np.uint8), "RGB").save(buf, "PNG")
    return buf.getvalue()


@lru_cache(maxsize=None)
def _tileset(z):
    return frozenset(korea_tiles(z, z))


# --- B안: 16비트 원시 고도 타일 ---------------------------------------------
# 257×257 uint16 리틀엔디언, 0.1m 단위, 바다(음수)는 0. 오른쪽 열·아래 행은 동·남·남동 이웃의
# 첫 열·행이라 타일 경계에서 높이가 이어진다. 이웃이 한국 범위 밖이면 가장자리를 복제한다.
# 브라우저는 RG8 텍스처(R=하위, G=상위 바이트)로 그대로 올린다.
N16 = 257


def _terrarium(png):
    a = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"), dtype=np.float64)
    return despike(a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768)


# terrarium 원본은 호수·하구처럼 땅 사이의 물가에서 값이 출렁인다(예: 강릉 향호 옆 +854m·-610m,
# 화천 저수지 옆 +7935m). 3D에서는 첨탑으로 보인다. 물(-20m 아래)이 7×7 안에 있고 그 창의 물이 절반
# 미만(깊은 바다 한가운데 섬은 건드리지 않는다)인 화소가 주변 땅값의 30번째 백분위보다 50m 넘게 높으면 그 값으로
# 낮춘다. 두 번 되풀이한다. 물가 화소만 계산하므로 빠르다
SPIKE_R, SPIKE_Q, SPIKE_M, WATER_M = 3, 30, 50, -20


def despike(m):
    out = m.copy()
    k = 2 * SPIKE_R + 1
    for _ in range(2):
        p = np.pad(out, SPIKE_R, mode="edge")
        win = sliding_window_view(p, (k, k))
        near = (win.min(axis=(-1, -2)) < WATER_M) & (out > SPIKE_M)
        rr, cc = np.nonzero(near)
        if not len(rr):
            break
        w = win[rr, cc].reshape(len(rr), -1)
        land = w > 0
        ok = (land.sum(-1) >= 3) & ((w < WATER_M).mean(-1) < 0.5)
        ref = np.array([np.percentile(v[l], SPIKE_Q) if o else np.inf for v, l, o in zip(w, land, ok)])
        bad = out[rr, cc] - ref > SPIKE_M
        if not bad.any():
            break
        out[rr[bad], cc[bad]] = ref[bad]
    return out


def _meters(z, x, y):
    return _terrarium(get_png(z, x, y))


def build16(z, x, y):
    """(본문 bytes, 최저, 최고). 최저·최고는 0.1m 단위 정수."""
    have = _tileset(z)
    m = np.empty((N16, N16))
    m[:256, :256] = _meters(z, x, y)
    m[:256, 256] = _meters(z, x + 1, y)[:, 0] if (z, x + 1, y) in have else m[:256, 255]
    m[256, :256] = _meters(z, x, y + 1)[0, :] if (z, x, y + 1) in have else m[255, :256]
    m[256, 256] = _meters(z, x + 1, y + 1)[0, 0] if (z, x + 1, y + 1) in have else m[255, 255]
    v = np.clip(np.rint(m * 10), 0, 65535).astype("<u2")
    return v.tobytes(), int(v.min()), int(v.max())


def get16(z, x, y):
    c = _connect()
    try:
        c.execute("CREATE TABLE IF NOT EXISTS raw16v2 (z INTEGER, x INTEGER, y INTEGER, data BLOB NOT NULL, "
                  "lo INTEGER NOT NULL, hi INTEGER NOT NULL, PRIMARY KEY (z, x, y)) WITHOUT ROWID")
        row = c.execute("SELECT data, lo, hi FROM raw16v2 WHERE z=? AND x=? AND y=?", (z, x, y)).fetchone()
        if row:
            return bytes(row[0]), row[1], row[2]
    finally:
        c.close()
    data, lo, hi = build16(z, x, y)   # 원본 PNG 받기는 연결을 닫은 뒤에(get_png가 따로 연다)
    c = _connect()
    try:
        c.execute("INSERT OR IGNORE INTO raw16v2 VALUES (?,?,?,?,?,?)", (z, x, y, data, lo, hi))
        c.commit()
    finally:
        c.close()
    return data, lo, hi


# 모든 타일의 고도 범위. 브라우저가 받기 전에 타일 상자를 정확히 알아야, 첫 프레임에 필요한 타일을
# 한꺼번에 고를 수 있다(모르면 넓게 어림해 더 세밀한 타일을 골랐다가 범위가 좁혀지면 다시 고른다).
# 저장된 원본 PNG만 쓴다(외부 요청 없음). 한 번 계산해 ranges 표에 두고, 새로 저장된 타일만 더 계산한다.
_ranges_lock = threading.Lock()


def ranges():
    """[(z, x, y, 최저, 최고)], 0.1m 단위, 바다 0. 이웃 이음 화소는 빼고 타일 자신의 256×256으로 잰다."""
    with _ranges_lock:
        c = _connect()
        try:
            c.execute("DROP TABLE IF EXISTS raw16")    # 물가 출렁임을 걸러내기 전 값(v2로 바꿈)
            c.execute("DROP TABLE IF EXISTS ranges")
            c.execute("CREATE TABLE IF NOT EXISTS ranges2 (z INTEGER, x INTEGER, y INTEGER, lo INTEGER NOT NULL, "
                      "hi INTEGER NOT NULL, PRIMARY KEY (z, x, y)) WITHOUT ROWID")
            todo = c.execute("SELECT t.z, t.x, t.y FROM tiles t LEFT JOIN ranges2 r "
                             "ON r.z = t.z AND r.x = t.x AND r.y = t.y WHERE r.z IS NULL").fetchall()
            for z, x, y in todo:
                if not 5 <= z <= MAX_Z or (z, x, y) not in _tileset(z):
                    continue
                v = np.clip(np.rint(_meters(z, x, y) * 10), 0, 65535)
                c.execute("INSERT OR IGNORE INTO ranges2 VALUES (?,?,?,?,?)", (z, x, y, int(v.min()), int(v.max())))
            c.commit()
            return c.execute("SELECT z, x, y, lo, hi FROM ranges2 ORDER BY z, x, y").fetchall()
        finally:
            c.close()


@router.get("/dem16/ranges")
def dem16_ranges():
    return Response(json.dumps(ranges(), separators=(",", ":")), media_type="application/json",
                    headers={"Cache-Control": "no-cache"})


@router.get("/dem16/{z}/{x}/{y}")
def dem16_tile(z: int, x: int, y: int):
    if not 5 <= z <= MAX_Z or (z, x, y) not in _tileset(z):
        raise HTTPException(404, "타일 범위 밖")
    data, lo, hi = get16(z, x, y)
    return Response(data, media_type="application/octet-stream",
                    headers={"Cache-Control": "public, max-age=31536000, immutable",
                             "X-Elev-Min": str(lo), "X-Elev-Max": str(hi),
                             "Access-Control-Expose-Headers": "X-Elev-Min, X-Elev-Max"})


@lru_cache(maxsize=64)
def _decode(db, x, y):
    return _terrarium(get_png(MAX_Z, x, y))


def elevation_at(lng, lat):
    """z11 쌍선형 보간. 화소 중심 기준이며 타일 경계에서는 옆 타일 화소를 가져온다."""
    fx, fy = (v * 256 - 0.5 for v in _xy(lng, lat, MAX_Z))
    ix, iy = math.floor(fx), math.floor(fy)
    tx, ty = fx - ix, fy - iy

    def px(i, j):
        return float(_decode(str(DEM_DB), i // 256, j // 256)[j % 256, i % 256])

    v = (px(ix, iy) * (1 - tx) * (1 - ty) + px(ix + 1, iy) * tx * (1 - ty)
         + px(ix, iy + 1) * (1 - tx) * ty + px(ix + 1, iy + 1) * tx * ty)
    return max(v, 0.0)
