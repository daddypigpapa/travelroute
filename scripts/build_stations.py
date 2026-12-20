"""오피넷 전국 주유소 위치 수집 → app/static/stations.json  (docs/data-collection-plan.md 2-1절)

반경 5km 원이 빈틈없이 덮이는 육각 격자(간격 8.7km) 중, 둘레에 이미 내장한 시설(편의점·약국·숙박·경찰·소방·하나로)이
있는 점만(약 2,000점) 오피넷 aroundAll.do로 묻는다. 유종을 정해 묻는 API라 휘발유(B027)로 한 번, LPG 충전소(K015)로 한 번.
진행은 data/opinet/progress.json에 적어 두고, 오류·한도에 걸리면 멈춘다(다시 돌리면 이어 받는다). 키는 출력하지 않는다.

    .venv/Scripts/python scripts/build_stations.py          # 표준데이터가 없는 시·군·구만(약 1,000점) 휘발유 → 파일
    .venv/Scripts/python scripts/build_stations.py --all    # 전국 격자(약 2,000점)
    .venv/Scripts/python scripts/build_stations.py --lpg    # LPG 충전소도(유종 K015로 한 번 더)
    .venv/Scripts/python scripts/build_stations.py --write  # 받은 것만으로 파일 만들기

파일: {"source", "date", "fields": ["name", "brand", "id", "lpg", "address", "tel"], "items": [[x, y(웹 메르카토르 m 정수), 이름, 상표, UNI_ID(표준데이터만 있는 곳은 ""), LPG면 1, 주소, 전화]]}
표준데이터(data/gas/*.csv, 지자체 제출분, 전국의 약 절반)와 합친다(write)
"""
import json
import math
import sys
import time
from datetime import date
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import providers  # noqa: E402
from app.geo import from_katec, to_katec  # noqa: E402

PROG = ROOT / "data" / "opinet" / "progress.json"
OUT = ROOT / "app" / "static" / "stations.json"
R_KM, RM = 5.0, 6378137.0
FUELS = ("B027", "K015")


def grid():
    """반경 5km 육각 격자 중 사람 사는 곳(내장 시설 둘레) 점: [(lat, lng)]"""
    cells = set()
    for f in ("cvs", "pharm", "stay", "police", "fire", "hanaro"):
        for it in json.loads((ROOT / "app" / "static" / f"{f}.json").read_text(encoding="utf-8"))["items"]:
            lat = (2 * math.atan(math.exp(it[1] / RM)) - math.pi / 2) * 180 / math.pi
            cells.add((round(lat / 0.04), round(it[0] / RM * 180 / math.pi / 0.05)))
    out, lat, row = [], 33.0, 0
    while lat < 38.7:
        dx = R_KM * math.sqrt(3) / (111.0 * math.cos(math.radians(lat)))
        lng = 124.5 + (dx / 2 if row % 2 else 0)
        while lng < 131.0:
            ci, cj = round(lat / 0.04), round(lng / 0.05)
            if any((ci + a, cj + b) in cells for a in (-1, 0, 1) for b in (-1, 0, 1)):
                out.append((round(lat, 5), round(lng, 5)))
            lng += dx
        lat += 1.5 * R_KM / 111.0
        row += 1
    return out


def gaps(pts):
    """표준데이터(data/gas/*.csv)를 내지 않은 시·군·구에 속한 격자 점만(가장 가까운 시·군·구 이름 점으로 가늠).
    표준데이터가 있는 시·군·구는 그 자료로 채워지므로 오피넷 호출을 아낀다(약 2,000점 → 1,000점)"""
    import csv
    import io
    have = set()
    for f in (ROOT / "data" / "gas").glob("*.csv"):
        raw = f.read_bytes()
        text = raw.decode("utf-8-sig") if raw[:3] == b"\xef\xbb\xbf" else raw.decode("cp949")
        have |= {(r.get("시군구명") or "").split()[0] for r in csv.DictReader(io.StringIO(text)) if r.get("시군구명")}
    if not have:
        return pts
    adm = [a for a in json.loads((ROOT / "app" / "static" / "admin.json").read_text(encoding="utf-8"))["items"] if a["t"] in ("si", "gun", "gu")]
    near = lambda la, ln: min(adm, key=lambda a: (a["lat"] - la) ** 2 + ((a["lng"] - ln) * 0.8) ** 2)["n"]
    return [q for q in pts if near(*q) not in have]


def load():
    if PROG.exists():
        p = json.loads(PROG.read_text(encoding="utf-8"))
        if p.get("v") != 2:   # 예전 기록(전체 격자의 점 번호) → 좌표 "lat,lng"
            full = grid()
            p["done"] = {f: [f"{full[i][0]},{full[i][1]}" for i in p["done"].get(f, []) if i < len(full)] for f in FUELS}
            p["v"] = 2
        return p
    return {"done": {f: [] for f in FUELS}, "stations": {}, "v": 2}


def save(p):
    PROG.parent.mkdir(parents=True, exist_ok=True)
    tmp = PROG.with_suffix(".tmp")
    tmp.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PROG)


def probe(c, fuel):
    """서울 도심 반경 5km(주유소가 늘 수십 곳)에 결과가 있나: 없으면 한도"""
    x, y = to_katec(126.978, 37.5665)
    try:
        r = c.get("http://www.opinet.co.kr/api/aroundAll.do",
                  params={"code": providers.OPINET_KEY, "x": x, "y": y, "radius": 5000, "sort": 1, "prodcd": fuel, "out": "json"})
        return bool(r.json()["RESULT"]["OIL"])
    except Exception:
        return False


def collect(p, pts, fuel):
    key = lambda q: f"{q[0]},{q[1]}"
    done = set(p["done"][fuel])
    todo = [i for i in range(len(pts)) if key(pts[i]) not in done]
    print(f"{fuel}: {len(pts) - len(todo)}/{len(pts)} 끝, {len(todo)} 남음", flush=True)
    fails, empties = 0, []
    with httpx.Client(timeout=20) as c:
        for n, i in enumerate(todo):
            lat, lng = pts[i]
            x, y = to_katec(lng, lat)
            t0 = time.time()
            try:
                r = c.get("http://www.opinet.co.kr/api/aroundAll.do",
                          params={"code": providers.OPINET_KEY, "x": x, "y": y, "radius": 5000, "sort": 1, "prodcd": fuel, "out": "json"})
                oil = r.json()["RESULT"]["OIL"]
            except Exception as e:   # 한도·오류: 받은 데까지 적고 멈춘다
                fails += 1
                print(f"  {i} 실패 {type(e).__name__} (HTTP {getattr(locals().get('r'), 'status_code', '-')})", flush=True)
                if fails >= 3:
                    save(p)
                    raise SystemExit("연속 실패로 멈춤. 한도일 수 있다. 다시 돌리면 이어 받는다")
                time.sleep(3)
                continue
            fails = 0
            if not oil:   # 빈 결과: 정말 주유소가 없는 곳인지, 한도에 걸려 빈 것이 오는지(오피넷은 한도면 조용히 빈 목록을 준다)
                empties.append(i)
                if len(empties) >= 3 and not probe(c, fuel):
                    for j in empties:   # 한도: 방금 빈 점들은 받은 것으로 치지 않는다
                        if key(pts[j]) in p["done"][fuel]:
                            p["done"][fuel].remove(key(pts[j]))
                    save(p)
                    raise SystemExit(f"오피넷 하루 한도로 보임(서울 도심도 빈 결과). {fuel} {sum(key(q) in set(p['done'][fuel]) for q in pts)}/{len(pts)}까지 받음. 내일 다시 돌리면 이어 받는다")
                if len(empties) >= 3:
                    empties.clear()
            else:
                empties.clear()
            for o in oil:
                s = p["stations"].setdefault(o["UNI_ID"], {"name": o["OS_NM"], "brand": o["POLL_DIV_CD"],
                                                           "x": float(o["GIS_X_COOR"]), "y": float(o["GIS_Y_COOR"]), "lpg": 0})
                if fuel == "K015":
                    s["lpg"] = 1
            p["done"][fuel].append(key(pts[i]))
            if n % 50 == 0:
                save(p)
                print(f"  {fuel} {len(pts) - len(todo) + n + 1}/{len(pts)}, 주유소 {len(p['stations'])}", flush=True)
            time.sleep(max(0, 0.5 - (time.time() - t0)))   # 초당 2번 이하
    save(p)


STD_BRAND = {"SK": "SKE", "현대": "HDO", "GS": "GSC", "S-Oil": "SOL", "S-OIL": "SOL", "알뜰": "RTO", "기타": "ETC"}


def standard():
    """공공데이터포털 전국주유소표준데이터(data/gas/*.csv, 지자체 제출분, 좌표 있음) → [(lng, lat, 이름, 상표, 주소, 전화)]"""
    import csv
    import io
    out = []
    for f in sorted((ROOT / "data" / "gas").glob("*.csv")):
        raw = f.read_bytes()
        text = raw.decode("utf-8-sig") if raw[:3] == b"\xef\xbb\xbf" else raw.decode("cp949")
        for r in csv.DictReader(io.StringIO(text)):
            try:
                lat, lng = float(r["위도"]), float(r["경도"])
            except (TypeError, ValueError, KeyError):
                continue
            if 33 < lat < 39 and 124 < lng < 132:
                out.append((lng, lat, r["주유소명"].strip(), STD_BRAND.get(r.get("상표구분명", "").strip(), "ETC"),
                            (r.get("소재지도로명주소") or r.get("소재지지번주소") or "").strip(), (r.get("전화번호") or "").strip()))
    return out


def write(p):
    """오피넷 수집분(UNI_ID 있음)과 표준데이터를 합친다. 같은 곳(100m 안)은 오피넷 쪽을 남기고 주소·전화를 붙인다"""
    merc = lambda lng, lat: (round(lng * math.pi / 180 * RM), round(math.log(math.tan(math.pi / 4 + lat * math.pi / 360)) * RM))
    items, grid = [], {}
    for uid, s in p["stations"].items():
        lng, lat = from_katec(s["x"], s["y"])
        x, y = merc(lng, lat)
        it = [x, y, s["name"], s["brand"], uid, s["lpg"], "", ""]
        items.append(it)
        grid.setdefault((x // 200, y // 200), []).append(it)
    std = standard()
    added = 0
    for lng, lat, name, brand, addr, tel in std:
        x, y = merc(lng, lat)
        near = [it for a in (-1, 0, 1) for b in (-1, 0, 1) for it in grid.get((x // 200 + a, y // 200 + b), [])
                if math.hypot(it[0] - x, it[1] - y) < 120]   # 메르카토르 m(위도 37°에서 실제 약 95m)
        if near:
            near[0][6], near[0][7] = near[0][6] or addr, near[0][7] or tel
            continue
        it = [x, y, name, brand, "", 0, addr, tel]
        items.append(it)
        grid.setdefault((x // 200, y // 200), []).append(it)
        added += 1
    OUT.write_text(json.dumps({"source": "오피넷(한국석유공사) 반경 검색 격자 수집 + 공공데이터포털 전국주유소표준데이터(지자체)",
                               "date": date.today().isoformat(), "fields": ["name", "brand", "id", "lpg", "address", "tel"],
                               "items": items}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"오피넷 {len(p['stations'])} + 표준데이터 {len(std)}(새로 {added}) = {len(items)}곳 → {OUT.name} ({OUT.stat().st_size / 1e6:.2f} MB)")


def main():
    p = load()
    if "--write" not in sys.argv:
        pts = grid() if "--all" in sys.argv else gaps(grid())
        print("격자", len(pts), flush=True)
        try:
            for fuel in FUELS if "--lpg" in sys.argv else FUELS[:1]:
                collect(p, pts, fuel)
        except SystemExit as e:   # 하루 한도: 오늘 받은 것까지는 파일에 반영한다
            print(e, flush=True)
    write(p)


if __name__ == "__main__":
    main()
