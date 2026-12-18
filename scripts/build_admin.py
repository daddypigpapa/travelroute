"""행정구역 지명 목록 → app/static/admin.json (2D·3D 지명 규칙이 쓰는 시도·시·군·구와 고정 지명)

내장 원자료(korea.mbtiles, OpenMapTiles)에는 군 이름 점이 없고(place 분류에 county가 없다), 구도 광역시 자치구와
시의 행정구가 섞여 있다. 그래서 원자료의 읍·면·동·시·구 점(z14)마다 카카오 좌표→행정구역 API로 소속
(시도, 시군구)을 묻고(tile_cache/region.sqlite에 영구 보관), 시군구마다 표시 위치를 정한다:
  시: 같은 이름의 원자료 시 점(시청 부근), 없으면 소속 점들의 가운데
  군: 소속 읍·면 점들의 가운데
  구: 같은 이름·같은 소속의 원자료 구 점, 없으면 소속 동 점들의 가운데
시도와 이웃 나라·독도는 아래 표에 직접 둔다(시도의 정식 이름은 카카오 답으로 확인한다).

    .venv/Scripts/python scripts/build_admin.py   (카카오 키 필요, 처음 약 5천 번 묻는다)
"""
import collections
import gzip
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import labels, providers  # noqa: E402

OSM = ROOT / "tile_cache" / "osm"
DB = ROOT / "tile_cache" / "region.sqlite"
OUT = ROOT / "app" / "static" / "admin.json"

# 시도: 줄임, 정식(카카오 1depth와 같아야 한다), 광역시급(구·군 규칙이 다르다), 글자 자리
SIDO = [
    ("서울", "서울특별시", True, 37.5665, 126.9780), ("부산", "부산광역시", True, 35.1796, 129.0756),
    ("대구", "대구광역시", True, 35.8714, 128.6014), ("인천", "인천광역시", True, 37.4563, 126.7052),
    ("대전", "대전광역시", True, 36.3504, 127.3845), ("울산", "울산광역시", True, 35.5384, 129.3114),
    ("세종", "세종특별자치시", True, 36.5800, 127.2600), ("경기", "경기도", False, 37.3000, 127.3000),
    ("강원", "강원특별자치도", False, 37.7500, 128.2500), ("충북", "충청북도", False, 36.7800, 127.7800),
    ("충남", "충청남도", False, 36.5300, 126.8500), ("전북", "전북특별자치도", False, 35.7200, 127.1500),
    ("전남광주", "전남광주통합특별시", False, 34.8800, 126.9500), ("경북", "경상북도", False, 36.3500, 128.7500),
    ("경남", "경상남도", False, 35.3500, 128.2500), ("제주", "제주특별자치도", False, 33.3800, 126.5500),
]
Z6 = {"서울", "부산", "대구", "제주"}        # 줌 6에도 보이는 시도(줄임 이름)
GG8 = {"성남시", "수원시", "파주시", "안산시", "화성시", "이천시", "의정부시"}   # 경기도에서 줌 8에 보이는 시
FIXED = [   # 남한 밖·독도. t: 종류, z: 보이기 시작하는 2D 줌
    {"n": "북한", "t": "nk", "z": 6, "lat": 39.75, "lng": 126.9},
    {"n": "평양시", "t": "nkc", "z": 6, "lat": 39.0392, "lng": 125.7625},
    {"n": "개성시", "t": "nkc", "z": 6, "lat": 37.9706, "lng": 126.5544},
    {"n": "해주시", "t": "nkc", "z": 7, "lat": 38.0406, "lng": 125.7147},
    {"n": "대마도", "t": "jp", "z": 7, "lat": 34.42, "lng": 129.33},
    {"n": "후쿠오카", "t": "jp", "z": 7, "lat": 33.5904, "lng": 130.4017},
    {"n": "독도", "t": "dokdo", "z": 6, "lat": 37.2421, "lng": 131.8689},
]


def points():
    """원자료 z14의 읍·면·동·시·구 점 [(종류, 이름, lat, lng)]"""
    db = sqlite3.connect(OSM / "korea.mbtiles")
    out = []
    for x, row, data in db.execute("SELECT tile_column, tile_row, tile_data FROM tiles WHERE zoom_level=14"):
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        y = (1 << 14) - 1 - row
        for p, pt in labels.decode(data, want=("place",)).get("place", []):
            if not isinstance(pt, tuple) or not (0 <= pt[0] < 1 and 0 <= pt[1] < 1):
                continue
            n, c = p.get("name:ko") or p.get("name") or "", p.get("class")
            kind = ("em" if c == "town" and n[-1:] in "읍면" else "dong" if n[-1:] in "동가" and c in ("quarter", "neighbourhood", "suburb")
                    else "city" if c == "city" else "gu" if c in ("borough", "suburb") and n.endswith("구") else None)
            if kind:
                out.append((kind, n, *labels._lnglat(14, x, y, *pt)))
    return out


def ask(pts):
    """{(lat, lng): (시도, 시군구)} 카카오 법정동 기준. 디스크에 보관"""
    c = sqlite3.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS sgg (k TEXT PRIMARY KEY, sido TEXT, sgg TEXT)")
    have = {k: (a, b) for k, a, b in c.execute("SELECT k, sido, sgg FROM sgg")}
    key = lambda la, lo: f"{la:.5f},{lo:.5f}"
    miss = sorted({key(la, lo) for _, _, la, lo in pts} - have.keys())

    def one(k):
        la, lo = map(float, k.split(","))
        try:
            r = httpx.get("https://dapi.kakao.com/v2/local/geo/coord2regioncode.json", params={"x": lo, "y": la},
                          headers=providers._kakao_headers(), timeout=10, verify=providers._VERIFY)
            r.raise_for_status()
            d = [x for x in r.json().get("documents", []) if x["region_type"] == "B"]
            return k, (d[0]["region_1depth_name"], d[0]["region_2depth_name"]) if d else ("", "")
        except (httpx.HTTPError, KeyError, IndexError):
            return k, None
    print(f"카카오에 묻기 {len(miss)}곳 (보관 {len(have)})")
    with ThreadPoolExecutor(8) as ex:
        got = [(k, v) for k, v in ex.map(one, miss) if v is not None]
    c.executemany("INSERT OR REPLACE INTO sgg VALUES (?,?,?)", [(k, a, b) for k, (a, b) in got])
    c.commit()
    have.update(dict(got))
    return {(la, lo): have.get(key(la, lo)) for _, _, la, lo in pts}


def mid(ps):
    return round(sum(p[0] for p in ps) / len(ps), 5), round(sum(p[1] for p in ps) / len(ps), 5)


def main():
    pts = points()
    reg = ask(pts)
    sido_kind = {full: metro for _, full, metro, *_ in SIDO}
    unknown = collections.Counter(r[0] for r in reg.values() if r and r[0] and r[0] not in sido_kind)
    if unknown:
        print("표에 없는 시도:", dict(unknown))
    groups = collections.defaultdict(list)   # (시도, 시군구) → [(종류, 이름, lat, lng)]
    for kind, n, la, lo in pts:
        r = reg.get((la, lo))
        if r and r[0] in sido_kind and r[1]:
            groups[r].append((kind, n, la, lo))
    out = []
    for (sido, sgg), ps in sorted(groups.items()):
        metro = sido_kind[sido]
        if " " in sgg:   # 수원시 장안구: 시의 행정구
            si, gu = sgg.split(" ", 1)
            t, n = "hgu", gu
        else:
            n = sgg
            t = "si" if n.endswith("시") else "gun" if n.endswith("군") else "gu" if n.endswith("구") else None
            if not t:
                continue
        own = [p for p in ps if p[0] == ("city" if t == "si" else "gu" if t in ("gu", "hgu") else "-") and p[1] == n]
        if own:
            lat, lng = own[0][2], own[0][3]
        else:
            body = [p for p in ps if p[0] == ("em" if t == "gun" else "dong" if t in ("gu", "hgu") else p[0])] or ps
            lat, lng = mid([(p[2], p[3]) for p in body])
        d = {"n": n, "t": t, "lat": lat, "lng": lng, "sido": sido}
        if metro:
            d["m"] = 1
        if t == "si":
            d["s"] = n[:-1]
            if sido != "경기도" or n in GG8:
                d["z8"] = 1
        if t == "hgu":
            d["si"] = si
        out.append(d)
    # 행정구가 있는 시는 시 점이 행정구로 나뉘어 따로 안 나온다 → 행정구 위치들의 가운데에 시를 하나 만든다
    have_si = {(d["sido"], d["n"]) for d in out if d["t"] == "si"}
    by_si = collections.defaultdict(list)
    for d in out:
        if d["t"] == "hgu":
            by_si[(d["sido"], d["si"])].append((d["lat"], d["lng"]))
    city_pt = {p[1]: (p[2], p[3]) for p in pts if p[0] == "city"}
    for (sido, si), ps in by_si.items():
        if (sido, si) not in have_si:
            lat, lng = city_pt.get(si) or mid(ps)
            d = {"n": si, "t": "si", "s": si[:-1], "lat": lat, "lng": lng, "sido": sido}
            if sido != "경기도" or si in GG8:
                d["z8"] = 1
            out.append(d)
    sido_items = [{"n": full, "s": s, "t": "sido", "lat": la, "lng": lo, **({"m": 1} if m else {}), **({"z6": 1} if s in Z6 else {})}
                  for s, full, m, la, lo in SIDO]
    items = sido_items + FIXED + sorted(out, key=lambda d: (d["sido"], d["t"], d["n"]))
    OUT.write_text(json.dumps({"v": 1, "items": items}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    cnt = collections.Counter(d["t"] for d in items)
    print(f"{dict(cnt)} → {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024}KB)")


if __name__ == "__main__":
    main()
