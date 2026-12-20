"""외부 API 호출. 키는 ~/claude/key.env(공유), 프로젝트 위 폴더의 key.env, 프로젝트 key.env 순서로 읽고
뒤 파일에 값이 있으면 그것이 이긴다."""
from pathlib import Path

import ssl
import threading

import httpx

try:  # 윈도우 인증서 저장소를 쓴다(회사망 SSL 검사 장비의 루트 인증서는 여기만 등록되어 있음)
    import truststore
    _VERIFY = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
except ImportError:
    _VERIFY = True

from .geo import from_katec, route_from_kakao, to_katec


def load_keys(path):
    """key=value 형식. 빈 줄과 # 주석은 무시."""
    keys = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                keys[k.strip()] = v.strip()
    return keys


def merged_keys(*paths, only=None):
    """앞 파일부터 읽고 뒤 파일의 값이 이긴다. 빈 값은 앞의 값을 덮지 않는다.
    only가 있으면 그 이름만 남긴다(위 폴더 key.env에는 다른 서비스 키도 들어 있다)."""
    keys = {}
    for i, p in enumerate(paths):
        keys |= {k: v for k, v in load_keys(p).items() if v or i == 0}
    return {k: v for k, v in keys.items() if only is None or k in only}


_PROJECT = Path(__file__).resolve().parent.parent
_KEYS = merged_keys(Path.home() / "claude" / "key.env",   # 공유
                    _PROJECT.parent / "key.env",            # 프로젝트 위 폴더(예: ~/workspace/key.env)
                    _PROJECT / "key.env",                   # 이 프로젝트만
                    only={"kakao_rest_api", "opinet_api", "home_address"})
KAKAO_KEY = _KEYS.get("kakao_rest_api", "")
OPINET_KEY = _KEYS.get("opinet_api", "")
HOME_ADDRESS = _KEYS.get("home_address", "")  # 공개 저장소에 올라가지 않게 key.env에 둔다


class MissingKey(Exception):
    """key.env에 필요한 키가 없다. 빈 키로 요청하면 httpx가 'KakaoAK '(끝 공백) 머리글을 거부해
    원인을 알 수 없는 LocalProtocolError가 났다."""


def _need(name, value):
    if not value:
        raise MissingKey(f"{name} 키가 없습니다. ~/claude/key.env 또는 프로젝트 key.env에 {name}=값 을 넣고 서버를 다시 켜 주세요.")
    return value


def _kakao_headers():
    return {"Authorization": f"KakaoAK {_need('kakao_rest_api', KAKAO_KEY)}"}


def geocode(query):
    """장소명·주소 → (lng, lat). 키워드 검색에 없으면(상호 없는 주소) 주소 검색."""
    for kind, name in (("keyword", "place_name"), ("address", "address_name")):
        r = httpx.get(f"https://dapi.kakao.com/v2/local/search/{kind}.json",
                      params={"query": query, "size": 1}, headers=_kakao_headers(), timeout=10, verify=_VERIFY)
        r.raise_for_status()
        docs = r.json()["documents"]
        if docs:
            return float(docs[0]["x"]), float(docs[0]["y"]), docs[0][name]
    raise ValueError(f"장소를 찾지 못함: {query}")


def search(q, near=None):
    """자동완성: 카카오 주소 검색(도로명·지번, 최대 5) + 키워드 검색(장소, 최대 10). [{name, sub, kind, lat, lng}]"""
    c = _kakao_client()
    out = []
    r = c.get("https://dapi.kakao.com/v2/local/search/address.json", params={"query": q, "size": 5}, headers=_kakao_headers(), timeout=10)
    if r.status_code == 200:
        for d in r.json()["documents"]:
            road = d.get("road_address") or {}
            name = road.get("address_name") or d["address_name"]
            sub = d["address_name"] if road and road.get("address_name") != d["address_name"] else (road.get("building_name") or "")
            out.append({"name": name, "sub": sub, "kind": "주소", "lat": float(d["y"]), "lng": float(d["x"])})
    params = {"query": q, "size": 10}
    if near:
        params |= {"x": near[0], "y": near[1], "sort": "accuracy"}
    r = c.get("https://dapi.kakao.com/v2/local/search/keyword.json", params=params, headers=_kakao_headers(), timeout=10)
    if r.status_code == 200:
        for d in r.json()["documents"]:
            out.append({"name": d["place_name"], "sub": d["road_address_name"] or d["address_name"],
                        "kind": (d["category_name"] or "").split(" > ")[-1] or "장소", "lat": float(d["y"]), "lng": float(d["x"]),
                        "url": d["place_url"]})
    return out


def access_point(lng, lat, name):
    """차도가 없는 자리(산 정상 등) 대신 갈 곳: 둘레 10km 안 '<이름> 주차장', 없으면 5km 안 가장 가까운 주차장(카카오 실시간)."""
    c = _kakao_client()
    for params in ({"query": f"{name} 주차장", "x": lng, "y": lat, "radius": 10000, "sort": "distance", "size": 5},
                   {"category_group_code": "PK6", "x": lng, "y": lat, "radius": 5000, "sort": "distance", "size": 5}):
        kind = "keyword" if "query" in params else "category"
        r = c.get(f"https://dapi.kakao.com/v2/local/search/{kind}.json", params=params, headers=_kakao_headers(), timeout=10)
        docs = [d for d in (r.json().get("documents") or []) if "주차장" in d["category_name"] + d["place_name"]] if r.status_code == 200 else None
        if docs:
            return float(docs[0]["x"]), float(docs[0]["y"]), f"{name}({docs[0]['place_name']})"
    raise ValueError(f"{name} 가까이에 차로 갈 수 있는 곳을 찾지 못함")


def rest_areas_near(path, step_km=20, half_km=12):
    """경로를 따라 step_km마다 둘레 사각형(±half_km)에서 카카오 '고속도로휴게소'(실시간, 보관 안 함).
    도로공사 목록에 없는 민자 고속도로 휴게소를 채우는 데 쓴다. [{id, name, url, lat, lng}]"""
    import math as _m
    pts, acc, last = [], 0.0, None
    for lng, lat in path:
        if last is not None:
            acc += _m.hypot((lng - last[0]) * 88.0, (lat - last[1]) * 111.0)
        if last is None or acc >= step_km:
            pts.append((lng, lat))
            acc = 0.0
        last = (lng, lat)
    pts.append(tuple(path[-1]))
    dy = half_km / 111.0
    rects = [(x - half_km / 88.0, y - dy, x + half_km / 88.0, y + dy) for x, y in pts]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(8, len(rects))) as ex:
        parts = list(ex.map(lambda rc: places_rect(rc, query="고속도로휴게소"), rects))
    seen, out = set(), []
    for p in (p for part in parts for p in part):
        if p["category"].endswith("고속도로휴게소") and p["id"] not in seen:
            seen.add(p["id"])
            out.append({"id": p["id"], "name": p["name"], "url": p["url"], "lat": p["lat"], "lng": p["lng"]})
    return out


def directions(origin, dest, priority="RECOMMEND", avoid_toll=False):
    params = {"origin": f"{origin[0]},{origin[1]}", "destination": f"{dest[0]},{dest[1]}",
              "priority": priority}
    if avoid_toll:
        params["avoid"] = "toll"
    r = httpx.get("https://apis-navi.kakaomobility.com/v1/directions",
                  params=params, headers=_kakao_headers(), timeout=15, verify=_VERIFY)
    r.raise_for_status()
    return route_from_kakao(r.json())


def places(pt, radius_m, category, query=""):
    """카카오 로컬: query가 있으면 키워드+분류, 없으면 분류 검색. 거리순."""
    params = {"x": pt[0], "y": pt[1], "radius": min(radius_m, 20000),
              "sort": "distance", "category_group_code": category, "size": 15}
    if query:
        params["query"] = query
        url = "https://dapi.kakao.com/v2/local/search/keyword.json"
    else:
        url = "https://dapi.kakao.com/v2/local/search/category.json"
    r = httpx.get(url, params=params, headers=_kakao_headers(), timeout=10, verify=_VERIFY)
    r.raise_for_status()
    return [{"name": d["place_name"], "category": d["category_name"],
             "address": d["road_address_name"] or d["address_name"],
             "lng": float(d["x"]), "lat": float(d["y"]),
             "dist_m": int(d["distance"] or 0), "url": d["place_url"]}
            for d in r.json()["documents"]]


_KC, _KC_LOCK = None, threading.Lock()


def _kakao_client():
    """연결을 다시 쓰는 카카오 클라이언트(호출마다 TLS 연결을 새로 맺지 않게). 여러 스레드가 함께 써도 된다"""
    global _KC
    with _KC_LOCK:
        if _KC is None:
            c = httpx.Client(verify=_VERIFY, limits=httpx.Limits(max_connections=20, max_keepalive_connections=20))
            try:   # 첫 연결을 혼자 먼저 맺는다: 처음부터 여러 스레드가 동시에 맺으면 인증서 확인이 서로 막혀 20초 넘게 걸린다(API 호출 아님)
                c.head("https://dapi.kakao.com/", timeout=5)
            except httpx.HTTPError:
                pass
            _KC = c
    return _KC


def places_rect(rect, category="", query="", pages=3):
    """카카오 로컬: 사각형(rect = 서경, 남위, 동경, 북위) 안 장소. 한 쪽 15개씩 최대 pages쪽(카카오 상한 45개)."""
    url = "https://dapi.kakao.com/v2/local/search/" + ("keyword.json" if query else "category.json")
    out, seen = [], set()
    for page in range(1, pages + 1):
        params = {"rect": ",".join(f"{v:.6f}" for v in rect), "size": 15, "page": page}
        if query:
            params["query"] = query
        if category:
            params["category_group_code"] = category
        r = _kakao_client().get(url, params=params, headers=_kakao_headers(), timeout=10)
        r.raise_for_status()
        j = r.json()
        for d in j["documents"]:
            if d["id"] in seen:
                continue
            seen.add(d["id"])
            out.append({"id": d["id"], "name": d["place_name"], "category": d["category_name"],
                        "address": d["road_address_name"] or d["address_name"], "phone": d.get("phone", ""),
                        "lng": float(d["x"]), "lat": float(d["y"]), "url": d["place_url"]})
        if j["meta"]["is_end"]:
            break
    return out


def gas_detail(uni_id):
    """오피넷 주유소 상세: 유종별 현재 가격 [{prodcd, price, date}]"""
    r = httpx.get("http://www.opinet.co.kr/api/detailById.do",
                  params={"code": _need("opinet_api", OPINET_KEY), "id": uni_id, "out": "json"}, timeout=10, verify=_VERIFY)
    r.raise_for_status()
    oil = (r.json().get("RESULT") or {}).get("OIL") or []
    return [{"prodcd": p.get("PRODCD"), "price": int(float(p.get("PRICE") or 0)), "date": p.get("TRADE_DT")}
            for p in (oil[0].get("OIL_PRICE") or [] if oil else [])]


def gas_stations(pt, radius_m, fuel_code):
    """오피넷 반경 내 주유소(최대 5km). fuel_code: B027 휘발유, D047 경유, K015 LPG."""
    x, y = to_katec(*pt)
    r = httpx.get("http://www.opinet.co.kr/api/aroundAll.do",
                  params={"code": _need("opinet_api", OPINET_KEY), "x": x, "y": y, "radius": min(radius_m, 5000),
                          "sort": 1, "prodcd": fuel_code, "out": "json"}, timeout=10, verify=_VERIFY)
    r.raise_for_status()
    out = []
    for o in r.json()["RESULT"]["OIL"]:
        lng, lat = from_katec(float(o["GIS_X_COOR"]), float(o["GIS_Y_COOR"]))
        out.append({"id": o["UNI_ID"], "name": o["OS_NM"], "brand": o["POLL_DIV_CD"],
                    "price": int(float(o["PRICE"])), "dist_m": int(float(o["DISTANCE"])),
                    "lng": lng, "lat": lat})
    return out
