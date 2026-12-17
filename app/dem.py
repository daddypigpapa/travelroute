"""고도 타일(terrarium) 저장·제공·고도 조회."""
import io
import math
import sqlite3
import time
from pathlib import Path
from functools import lru_cache

import numpy as np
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
    if z > MAX_Z or z < 0 or (z, x, y) not in set(korea_tiles(z, z)):  # ponytail: 요청마다 집합 생성(최대 1,558개), 느리면 캐시
        raise HTTPException(404, "타일 범위 밖")
    return Response(get_png(z, x, y), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


@lru_cache(maxsize=64)
def _decode(db, x, y):
    a = np.asarray(Image.open(io.BytesIO(get_png(MAX_Z, x, y))).convert("RGB"), dtype=np.float64)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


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
