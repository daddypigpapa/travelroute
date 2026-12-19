"""내장 남한 원자료 만들기: Geofabrik 남한 OSM 자료 → Planetiler(OpenMapTiles 형식) → tile_cache/osm/korea.mbtiles.

OpenFreeMap도 Planetiler로 같은 OpenMapTiles 형식을 만들므로, 바탕(basemap.py)·지명(labels.py)은 그대로 읽는다.
서버는 Geofabrik 경계(south-korea.poly) 안에 통째로 드는 타일만 이 파일에서 읽는다(app/localtiles.py).

준비물(tile_cache/osm/ 아래, 처음 한 번):
  jdk.zip                     Eclipse Temurin JDK 21 (압축만 풀어 쓴다. 시스템에 설치하지 않는다)
  planetiler.jar              https://github.com/onthegomap/planetiler/releases
  south-korea.poly            https://download.geofabrik.de/asia/south-korea.poly
  data/sources/south-korea.osm.pbf               https://download.geofabrik.de/asia/south-korea-latest.osm.pbf
  data/sources/water-polygons-split-3857.zip     https://osmdata.openstreetmap.de/download/
  data/sources/natural_earth_vector.sqlite.zip   https://naciscdn.org/naturalearth/packages/
  data/sources/lake_centerline.shp.zip           https://github.com/acalcutt/osm-lakelines/releases

새 자료로 다시 만들 때는 south-korea.osm.pbf만 새로 받고 이 스크립트를 다시 돌린다(서버를 다시 켜야 새 파일을 읽는다).
    .venv/Scripts/python -m scripts.build_korea_tiles
"""
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "tile_cache" / "osm"
OUT = D / "korea.mbtiles"


def java():
    jdk = D / "jdk"
    found = list(jdk.glob("*/bin/java.exe")) + list(jdk.glob("*/bin/java"))
    if not found:
        with zipfile.ZipFile(D / "jdk.zip") as z:
            z.extractall(jdk)
        found = list(jdk.glob("*/bin/java.exe")) + list(jdk.glob("*/bin/java"))
    return str(found[0])


def main():
    need = ["planetiler.jar", "south-korea.poly", "data/sources/south-korea.osm.pbf", "data/sources/water-polygons-split-3857.zip",
            "data/sources/natural_earth_vector.sqlite.zip", "data/sources/lake_centerline.shp.zip"]
    missing = [n for n in need if not (D / n).exists()]
    if missing:
        sys.exit(f"tile_cache/osm/에 없는 파일: {', '.join(missing)} (이 파일 맨 위 설명 참고)")
    tmp = OUT.with_suffix(".building.mbtiles")
    t = time.time()
    subprocess.run([java(), "-Xmx3g", "-jar", "planetiler.jar", "--osm-path=data/sources/south-korea.osm.pbf",
                    f"--output={tmp.name}", "--force", "--maxzoom=14"], cwd=D, check=True)
    tmp.replace(OUT)   # 서버가 읽던 파일은 다 만든 뒤에 한 번에 바꾼다
    print(f"{OUT} {OUT.stat().st_size / 1e6:.0f}MB, {time.time() - t:.0f}초")


if __name__ == "__main__":
    main()
