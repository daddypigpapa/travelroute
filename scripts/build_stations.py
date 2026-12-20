"""오피넷 전국 주유소 위치 수집 → app/static/stations.json  (docs/data-collection-plan.md 2-1절)

반경 5km 원이 빈틈없이 덮이는 육각 격자(간격 8.7km) 중, 둘레에 이미 내장한 시설(편의점·약국·숙박·경찰·소방·하나로)이
있는 점만(약 2,000점) 오피넷 aroundAll.do로 묻는다. 유종을 정해 묻는 API라 휘발유(B027)로 한 번, LPG 충전소(K015)로 한 번.
진행은 data/opinet/progress.json에 적어 두고, 오류·한도에 걸리면 멈춘다(다시 돌리면 이어 받는다). 키는 출력하지 않는다.

    .venv/Scripts/python scripts/build_stations.py          # 휘발유 → LPG → 파일 만들기
    .venv/Scripts/python scripts/build_stations.py --write  # 받은 것만으로 파일 만들기

파일: {"source", "date", "fields": ["name", "brand", "id", "lpg"], "items": [[x, y(웹 메르카토르 m 정수), 이름, 상표, UNI_ID, LPG면 1]]}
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


def load():
    if PROG.exists():
        return json.loads(PROG.read_text(encoding="utf-8"))
    return {"done": {f: [] for f in FUELS}, "stations": {}}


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
    done = set(p["done"][fuel])
    todo = [i for i in range(len(pts)) if i not in done]
    print(f"{fuel}: {len(done)}/{len(pts)} 끝, {len(todo)} 남음", flush=True)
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
                        if j in p["done"][fuel]:
                            p["done"][fuel].remove(j)
                    save(p)
                    raise SystemExit(f"오피넷 하루 한도로 보임(서울 도심도 빈 결과). {fuel} {len(p['done'][fuel])}/{len(pts)}까지 받음. 내일 다시 돌리면 이어 받는다")
                if len(empties) >= 3:
                    empties.clear()
            else:
                empties.clear()
            for o in oil:
                s = p["stations"].setdefault(o["UNI_ID"], {"name": o["OS_NM"], "brand": o["POLL_DIV_CD"],
                                                           "x": float(o["GIS_X_COOR"]), "y": float(o["GIS_Y_COOR"]), "lpg": 0})
                if fuel == "K015":
                    s["lpg"] = 1
            p["done"][fuel].append(i)
            if n % 50 == 0:
                save(p)
                print(f"  {fuel} {len(p['done'][fuel])}/{len(pts)}, 주유소 {len(p['stations'])}", flush=True)
            time.sleep(max(0, 0.5 - (time.time() - t0)))   # 초당 2번 이하
    save(p)


def write(p):
    items = []
    for uid, s in p["stations"].items():
        lng, lat = from_katec(s["x"], s["y"])
        items.append([round(lng * math.pi / 180 * RM), round(math.log(math.tan(math.pi / 4 + lat * math.pi / 360)) * RM),
                      s["name"], s["brand"], uid, s["lpg"]])
    OUT.write_text(json.dumps({"source": "오피넷(한국석유공사) 반경 검색 격자 수집", "date": date.today().isoformat(),
                               "fields": ["name", "brand", "id", "lpg"], "items": items}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(items)}곳 → {OUT.name} ({OUT.stat().st_size / 1e6:.2f} MB)")


def main():
    p = load()
    if "--write" not in sys.argv:
        pts = grid()
        print("격자", len(pts), flush=True)
        for fuel in FUELS:
            collect(p, pts, fuel)
    write(p)


if __name__ == "__main__":
    main()
