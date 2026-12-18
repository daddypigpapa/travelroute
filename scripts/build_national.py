"""국가도로망 단계 자료(app/national_roads.bin) 만들기.

바탕 그림의 선 층(transportation)에는 노선 번호가 없고, 번호가 있는 이름 층(transportation_name)은 낮은 줌에서
노선이 통째로 빠진다. 그래서 거의 빠짐없는 벡터 z12 이름 층에서 단계가 있는 노선(basemap.road_level)만 뽑아
단순화해 둔다. 바탕 그리기는 이 선을 굵게 그린 가면으로 선 층의 고속도로·국도를 골라 칠한다(작은 끊김은 가면 폭이 메운다).
파일: u32 L, u8 level[L](4바이트 맞춤), u32 count[L], i32 xy(웹 메르카토르 m)
"""
import gzip
import sqlite3
import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from app import basemap  # noqa: E402
from build_highways import simplify, HALF  # noqa: E402

Z = 12
OUT = ROOT / "app" / "national_roads.bin"
TOL = 15.0   # m. 이 자료는 줌 11(1px≈76m)까지만 쓴다


def main():
    db = sqlite3.connect(ROOT / "tile_cache" / "osm" / "korea.mbtiles")
    W = 2 * HALF
    lines = []
    for x, row, data in db.execute("SELECT tile_column, tile_row, tile_data FROM tiles WHERE zoom_level=?", (Z,)):
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        layers, ext = basemap.decode_all(data)
        y = (1 << Z) - 1 - row
        s = W / (1 << Z) / ext
        for p, g, rings in layers.get("transportation_name", []):
            lv = basemap.road_level(p) if g == 2 else None
            if lv is None:
                continue
            for r in rings:
                pts = simplify([((x * ext + px) * s - HALF, HALF - (y * ext + py) * s) for px, py in r], TOL)
                if len(pts) > 1:
                    lines.append((lv, pts))
    L = len(lines)
    buf = struct.pack("<II", L, sum(len(p) for _, p in lines)) + bytes(lv for lv, _ in lines) + b"\0" * (-L % 4)
    buf += np.array([len(p) for _, p in lines], "<u4").tobytes()
    buf += np.round(np.array([q for _, p in lines for q in p])).astype("<i4").tobytes()
    OUT.write_bytes(buf)
    from collections import Counter
    print(L, "줄", Counter(lv for lv, _ in lines), len(buf) // 1024, "KB")


if __name__ == "__main__":
    main()
