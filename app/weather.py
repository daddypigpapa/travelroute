"""날씨(기상청 API허브).

- 강수형태: 단기 육상예보(fct_afs_dl). 육상광역 구역(예: 강원영동)의 예보는 그 안의 예보 지점마다 12시간 단위로 나온다.
  화면 중심에서 가장 가까운 지점을 찾고, 그 지점이 속한 육상광역 구역 이름과 함께 지금 시각이 든 칸의 강수유무(PREP)를 준다.
  PREP: 0 없음, 1 비, 2 비/눈, 3 눈, 4 소나기
- 바람: 초단기실황(getUltraSrtNcst) 5km 격자의 풍향(VEC, 불어오는 쪽, 도)과 풍속(WSD, m/s). 육상예보에는 풍속이 없다.

키는 key.env의 KMA_AUTH_KEY만 읽는다.
"""
import json
import math
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from . import providers

KMA_KEY = providers.merged_keys(Path.home() / "claude" / "key.env", providers._PROJECT.parent / "key.env",
                                providers._PROJECT / "key.env", only={"KMA_AUTH_KEY"}).get("KMA_AUTH_KEY", "")
HUB = "https://apihub.kma.go.kr/api"
KST = timezone(timedelta(hours=9))
PREP = {0: "강수없음", 1: "비", 2: "비/눈", 3: "눈", 4: "소나기"}
REGION = {"11A00000": "서해5도", "11B00000": "서울·인천·경기", "11C10000": "충청북도", "11C20000": "충청남도",
          "11D10000": "강원영서", "11D20000": "강원영동", "11E00000": "울릉도·독도", "11F10000": "전북자치도",
          "11F20000": "전남광주통합시", "11G00000": "제주도", "11H10000": "경상북도", "11H20000": "경상남도"}
_POINTS = None
_cache, _lock = {}, threading.Lock()


def region_of(code):
    """예보 지점 코드 → 육상광역 구역 코드(11D20401 → 11D20000, 11B10101 → 11B00000, 서해안 21F20801 → 11F20000)."""
    if code.startswith("21F"):
        code = "11F" + code[3:]
    return code[:3] + "00000" if code[:3] in ("11A", "11B", "11E", "11G") else code[:4] + "0000"


def points():
    global _POINTS
    if _POINTS is None:
        _POINTS = json.loads((Path(__file__).parent / "kma_points.json").read_text(encoding="utf-8"))
    return _POINTS


def nearest(lat, lng):
    k = math.cos(math.radians(lat))
    return min(points(), key=lambda p: (p["lat"] - lat) ** 2 + ((p["lng"] - lng) * k) ** 2)


def grid(lat, lng):
    """위경도 → 동네예보 격자(nx, ny). 기상청 람베르트 정각원추(5km)."""
    RE, G, s1, s2, olon, olat, xo, yo = 6371.00877, 5.0, 30.0, 60.0, 126.0, 38.0, 43, 136
    d = math.pi / 180
    re = RE / G
    sn = math.log(math.cos(s1 * d) / math.cos(s2 * d)) / math.log(math.tan(math.pi / 4 + s2 * d / 2) / math.tan(math.pi / 4 + s1 * d / 2))
    sf = math.tan(math.pi / 4 + s1 * d / 2) ** sn * math.cos(s1 * d) / sn
    ro = re * sf / math.tan(math.pi / 4 + olat * d / 2) ** sn
    ra = re * sf / math.tan(math.pi / 4 + lat * d / 2) ** sn
    th = (lng - olon) * d
    th = (th + math.pi) % (2 * math.pi) - math.pi
    th *= sn
    return int(ra * math.sin(th) + xo + 0.5), int(ro - ra * math.cos(th) + yo + 0.5)


def _cached(key, ttl, fetch):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    v = fetch()
    with _lock:
        _cache[key] = (now, v)
    return v


def _get(url, params):
    providers._need("KMA_AUTH_KEY", KMA_KEY)
    r = httpx.get(f"{HUB}/{url}", params={**params, "authKey": KMA_KEY}, timeout=20, verify=providers._VERIFY)
    r.raise_for_status()
    return r


def parse_land(text, now):
    """fct_afs_dl 행들 → 가장 최근 발표에서 now가 든 12시간 칸(없으면 가장 이른 칸)."""
    rows = [l.split(",") for l in text.splitlines() if l and not l.startswith("#")]
    rows = [r for r in rows if len(r) >= 17]
    if not rows:
        return None
    latest = max(r[1] for r in rows)
    rows = sorted((r for r in rows if r[1] == latest), key=lambda r: r[2])
    t = now.strftime("%Y%m%d%H%M")
    row = ([r for r in rows if r[2] <= t] or rows[:1])[-1]
    prep = int(row[15]) if row[15].lstrip("-").isdigit() else 0
    return {"tm_fc": row[1], "tm_ef": row[2], "prep": prep, "prep_name": PREP.get(prep, "강수없음"),
            "sky": row[14], "wf": row[16], "pop": int(row[13]) if row[13].lstrip("-").isdigit() else None,
            "wind_dir": [row[9], row[11]]}


def land(lat, lng, now=None):
    now = now or datetime.now(KST)
    p = nearest(lat, lng)

    def fetch():
        r = _get("typ01/url/fct_afs_dl.php", {"reg": p["code"], "tmfc1": (now - timedelta(hours=24)).strftime("%Y%m%d%H"),
                                              "tmfc2": now.strftime("%Y%m%d%H"), "disp": 1, "help": 0})
        return r.content.decode("euc-kr", errors="replace")

    f = parse_land(_cached(("land", p["code"], now.strftime("%Y%m%d%H")), 1800, fetch), now)
    reg = region_of(p["code"])
    return {"region": reg, "region_name": REGION.get(reg, reg), "point": p["name"], **(f or {"prep": 0, "prep_name": "강수없음", "wf": None})}


def wind(lat, lng, now=None):
    now = now or datetime.now(KST)
    nx, ny = grid(lat, lng)
    base = (now - timedelta(minutes=45)).replace(minute=0)   # 정시 실황은 40분쯤 뒤에 나온다

    def fetch():
        r = _get("typ02/openApi/VilageFcstInfoService_2.0/getUltraSrtNcst",
                 {"pageNo": 1, "numOfRows": 20, "dataType": "JSON", "base_date": base.strftime("%Y%m%d"),
                  "base_time": base.strftime("%H%M"), "nx": nx, "ny": ny})
        items = r.json()["response"].get("body", {}).get("items", {}).get("item", [])
        return {i["category"]: float(i["obsrValue"]) for i in items}

    v = _cached(("wind", nx, ny, base.strftime("%Y%m%d%H")), 600, fetch)
    return {"vec": v.get("VEC"), "wsd": v.get("WSD"), "base": base.strftime("%Y%m%d%H%M"), "nx": nx, "ny": ny}
