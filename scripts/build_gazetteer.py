"""전국 지명 색인 → app/static/gazetteer.json  (목적지 검색의 자동완성·초성 검색용, 외부 호출 없음)

내장 원자료(tile_cache/osm/korea.mbtiles, OpenMapTiles)의 z14 타일 전부에서 지명 층(place·mountain_peak·water_name)의
남한 안 점 이름과 도로명(대로·로·길, 타일마다 가장 긴 조각의 가운데)을 모은다(app/labels.py의 labels_of).
같은 이름·종류가 2km 안에 또 있으면 하나만(긴 도로는 약 2km마다 한 점). 행정구역(admin.json: 시도·시군구)과 명산(famous_peaks.json)도 넣는다.

    .venv/Scripts/python scripts/build_gazetteer.py

파일: {"source", "fields": ["name", "kind", "ele"], "items": [[x, y(웹 메르카토르 m 정수), 이름, 종류, 고도(산만)]]}
"""
import json
import math
import sqlite3
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MB = ROOT / "tile_cache" / "osm" / "korea.mbtiles"
RM = 6378137.0


def _init():
    from app import localtiles
    localtiles.MBTILES = MB
    localtiles.POLY = ROOT / "tile_cache" / "osm" / "south-korea.poly"


def work(rows):
    import gzip
    from app import labels
    out = []
    for x, yt, data in rows:
        y = (1 << 14) - 1 - yt
        b = bytes(data)
        if b[:2] == b"\x1f\x8b":
            b = gzip.decompress(b)
        for d in labels.labels_of(b, 14, x, y):   # 도로명(대로·로·길)도 넣는다: 초성 검색(ㅅㅎㄹ7ㄱ → 송현로7길)
            out.append((d["n"], "road" if d["k"] == "road" else (d.get("a") or d["k"]), d["lat"], d["lng"], d.get("e")))
    return out


def merc(lng, lat):
    return round(lng * math.pi / 180 * RM), round(math.log(math.tan(math.pi / 4 + lat * math.pi / 360)) * RM)


def main():
    db = sqlite3.connect(f"file:{MB}?mode=ro", uri=True)
    rows = db.execute("SELECT tile_column, tile_row, tile_data FROM tiles WHERE zoom_level=14").fetchall()
    chunks = [rows[i:i + 2000] for i in range(0, len(rows), 2000)]
    print("타일", len(rows), flush=True)
    found = []
    with ProcessPoolExecutor(initializer=_init) as ex:
        for n, part in enumerate(ex.map(work, chunks)):
            found += part
            if n % 10 == 0:
                print(f"  {n + 1}/{len(chunks)} 묶음, 지명 {len(found)}", flush=True)
    admin = json.loads((ROOT / "app" / "static" / "admin.json").read_text(encoding="utf-8"))["items"]
    found += [(a["n"], a["t"], a["lat"], a["lng"], None) for a in admin]
    for p in json.loads((ROOT / "app" / "static" / "famous_peaks.json").read_text(encoding="utf-8"))["peaks"]:
        found.append((p["n"], "peak", p["lat"], p["lng"], p.get("e")))
    seen, items = {}, []
    for name, kind, lat, lng, ele in found:
        key = (name, kind)
        if any(abs(lat - a) < 0.02 and abs(lng - b) < 0.025 for a, b in seen.get(key, ())):
            continue
        seen.setdefault(key, []).append((lat, lng))
        items.append([*merc(lng, lat), name, kind, ele or 0])
    out = ROOT / "app" / "static" / "gazetteer.json"
    out.write_text(json.dumps({"source": "OpenStreetMap(OpenMapTiles z14 지명) + 행정구역 + 명산", "fields": ["name", "kind", "ele"],
                               "items": items}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(items)}개 → {out.name} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
