"""실행: uvicorn app.main:app --host 127.0.0.1 --port 8000"""
import json
import math
import os
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import restareas, basemap, dem, elevation, labels, localtiles, net, providers, weather
from .planner import check_rules, plan

ROOT = Path(__file__).resolve().parent.parent
PRESETS = ROOT / "presets"
TILE_DIR = ROOT / "tile_cache"   # 받은 지도 타일을 디스크에 보관(다시 열 때 인터넷 없이 바로 뜸)
localtiles.MBTILES = TILE_DIR / "osm" / "korea.mbtiles"   # 내장 남한 원자료(scripts/build_korea_tiles.py)
localtiles.POLY = TILE_DIR / "osm" / "south-korea.poly"
TILE_MAX_AGE = 30 * 86400        # 30일 지나면 새로 받는다(받기 실패하면 옛 타일을 그대로 씀)
@asynccontextmanager
async def _lifespan(app):
    # B안 3D가 첫 장면에 쓰는 고도 범위표를 미리 만들어 둔다(처음 한 번 약 8초, 뒤로는 새 타일만)
    threading.Thread(target=dem.ranges, daemon=True).start()
    threading.Thread(target=precompress_static, daemon=True).start()   # 큰 정적 자료를 미리 gzip으로
    threading.Thread(target=providers._kakao_client, daemon=True).start()   # 카카오 첫 연결(인증서 확인)을 미리: 첫 시설 조회가 느리지 않게. API 호출 아님
    # 3D 바탕 그리기는 타일당 0.03~0.3초 CPU라, 한 프로세스(GIL)에서는 확대 한 번에 필요한 수십 장이 줄을 서고
    # 고도·지명 요청까지 뒤로 밀린다(원자료를 내장해 받기 시간이 없어지자 드러났다). 그래서 여러 프로세스에서 그린다
    global _render_pool
    _render_pool = ProcessPoolExecutor(max(2, min(8, (os.cpu_count() or 4) - 2)))
    yield
    _render_pool.shutdown(cancel_futures=True)
    _render_pool = None


app = FastAPI(title="여행 루트 대시보드", lifespan=_lifespan)


class CachedStatic(StaticFiles):
    """정적 파일 캐시·압축.
    - 주소에 ?v=가 붙은 자료(시설·등산로·고속도로 등)는 판을 올릴 때 v를 바꾸므로 1년 동안 다시 묻지 않는다(immutable)
    - static 바로 아래 .js(3D 엔진 등)는 매번 바뀌었는지 묻는다(no-cache, 안 바뀌면 304). 나머지는 하루
    - 같은 자리에 미리 압축한 <파일>.gz가 있고 브라우저가 gzip을 받으면 그것을 보낸다(편의점 5.2MB → 1.0MB 등).
      .gz는 서버가 켜질 때 만든다(precompress_static)"""
    def file_response(self, full_path, stat_result, scope, *a, **kw):
        p = Path(full_path)
        hdrs = dict(scope.get("headers") or [])
        gz = p.with_name(p.name + ".gz")
        if b"gzip" in hdrs.get(b"accept-encoding", b"") and gz.exists() and gz.stat().st_mtime >= stat_result.st_mtime:
            import mimetypes
            r = FileResponse(gz, media_type=mimetypes.guess_type(p.name)[0] or "application/octet-stream")
            r.headers["Content-Encoding"] = "gzip"
            r.headers["Vary"] = "Accept-Encoding"
        else:
            r = super().file_response(full_path, stat_result, scope, *a, **kw)
        own = p.suffix == ".js" and p.parent == ROOT / "app" / "static"
        versioned = b"v=" in (scope.get("query_string") or b"")
        r.headers["Cache-Control"] = ("public, max-age=31536000, immutable" if versioned and not own
                                      else "no-cache" if own else "public, max-age=86400")
        return r


def precompress_static(min_bytes=50_000):
    """static의 큰 자료(.json·.bin·.geojson)를 gzip으로 미리 압축해 둔다(원본보다 오래된 .gz만 다시)."""
    import gzip
    for p in (ROOT / "app" / "static").iterdir():
        if p.suffix in (".json", ".bin", ".geojson") and p.stat().st_size >= min_bytes:
            gz = p.with_name(p.name + ".gz")
            if not gz.exists() or gz.stat().st_mtime < p.stat().st_mtime:
                gz.write_bytes(gzip.compress(p.read_bytes(), 6))


app.mount("/static", CachedStatic(directory=ROOT / "app" / "static"), name="static")
app.include_router(dem.router)


def fetch_tile(z, x, y):
    # OSM 타일 정책: net이 앱 이름 User-Agent를 붙이고, 받은 타일은 캐시해 다시 받지 않는다.
    return net.limited_get(f"https://tile.openstreetmap.org/{z}/{x}/{y}.png").content


def ofm_pbf(z, x, y):
    """벡터 타일. 남한 안은 내장 원자료, 그 밖은 OpenFreeMap(디스크 캐시). 3D 바탕과 지명이 함께 쓴다."""
    local = localtiles.get(z, x, y)
    if local is not None:
        return local
    return _disk_cached(TILE_DIR / "ofm" / str(z) / str(x) / f"{y}.pbf", lambda: labels.fetch_pbf(z, x, y)).read_bytes()


_render_pool = None   # 서버가 켜질 때 만든다(_lifespan). 시험(TestClient)에서는 없어서 이 스레드에서 그린다


def fetch_base(z, x, y):
    # 3D 바탕: 글자 없는 지도를 벡터 타일에서 직접 그린다(basemap.py). 지명은 /labels로 따로 그린다
    if _render_pool:
        return _render_pool.submit(basemap.render_tile, z, x, y).result()
    return basemap.render(z, x, y, ofm_pbf)


def fetch_labels(z, x, y):
    return labels.to_json(labels.labels_of(ofm_pbf(z, x, y), z, x, y)).encode("utf-8")


def _disk_cached(p, fetch):
    """디스크 캐시: TILE_MAX_AGE 안이면 그대로, 지나면 새로 받고, 받기 실패하면 옛 파일을 쓴다."""
    fresh = p.exists() and time.time() - p.stat().st_mtime < TILE_MAX_AGE
    if not fresh:
        try:
            data = fetch()
        except httpx.HTTPError:
            if not p.exists():
                raise
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(f"{p.stem}.{os.getpid()}.{time.monotonic_ns()}.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, p)   # 동시에 같은 타일을 받아도 반쯤 쓴 파일이 보이지 않게
    return p


@app.exception_handler(providers.MissingKey)
def missing_key(_, e):
    return JSONResponse({"detail": str(e)}, 503)


@app.exception_handler(httpx.HTTPError)
def external_api_error(_, e):
    # str(e)에는 오피넷 키가 든 URL이 들어가므로 호스트와 응답 본문만 보낸다.
    why = (f"{e.response.status_code} {e.response.text[:200]}"
           if isinstance(e, httpx.HTTPStatusError) else type(e).__name__)
    return JSONResponse({"detail": f"외부 API 오류 ({e.request.url.host}): {why}"}, 502)


class PlanRequest(BaseModel):
    origin: str
    destination: str
    origin_ll: list[float] | None = None        # [경도, 위도]: 검색에서 고른 자리(있으면 이름으로 다시 찾지 않는다)
    destination_ll: list[float] | None = None
    depart: datetime
    start_fuel_pct: float = 100
    preset: str = "기본"


def _path(name):
    if name.startswith(".") or any(c in '/\\:*?"<>|' or c < " " for c in name):
        raise HTTPException(400, "잘못된 이름")
    return PRESETS / f"{name}.json"


def _load(name):
    p = _path(name)
    if not p.exists():
        raise HTTPException(404, f"프리셋 없음: {name}")
    return json.loads(p.read_text(encoding="utf-8"))


@app.get("/")
def index():
    return FileResponse(ROOT / "app" / "static" / "index.html")


@app.get("/tiles/{z}/{x}/{y}.png")
def tile(z: int, x: int, y: int):
    if not (0 <= z <= 19 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(404, "타일 범위 밖")
    p = _disk_cached(TILE_DIR / str(z) / str(x) / f"{y}.png", lambda: fetch_tile(z, x, y))
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})


@app.get("/base/{z}/{x}/{y}.png")
def base_tile(z: int, x: int, y: int):
    if not (0 <= z <= 19 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(404, "타일 범위 밖")
    p = _disk_cached(TILE_DIR / "base8" / str(z) / str(x) / f"{y}.png", lambda: fetch_base(z, x, y))
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})


@app.get("/labels/{z}/{x}/{y}.json")
def label_tile(z: int, x: int, y: int):
    if not (0 <= z <= labels.LABEL_MAX_Z and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(404, "타일 범위 밖")
    p = _disk_cached(TILE_DIR / "labels2" / str(z) / str(x) / f"{y}.json", lambda: fetch_labels(z, x, y))
    return FileResponse(p, media_type="application/json", headers={"Cache-Control": "public, max-age=86400"})


# --- 미리 받기 ---
# 처음 가는 곳에서 확대하면 바탕 타일마다 OpenFreeMap 벡터 타일을 받느라 0.4~0.5초씩 걸린다(그리기는 0.03초).
# 3D 화면이 멈추면 브라우저가 화면 중심·반경·줌을 알려 주고, 서버가 그 둘레의 벡터 타일을 뒤에서 받아 둔다.
# 확대할수록 볼 곳이 좁아지므로 단계가 하나 깊어질 때마다 반경을 반으로 줄인다(단계마다 타일 수가 비슷하다).
PREFETCH_MAX = 120           # 한 번에 받을 벡터 타일 상한
_prefetch_pool = ThreadPoolExecutor(3, thread_name_prefix="prefetch")   # net의 동시 요청 6개 중 3개까지만
_prefetch_lock = threading.Lock()
_prefetch_busy = set()
_prefetch_gen = [0]


def _tile_xy(lat, lng, z):
    n = 2 ** z
    return (lng + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n


def prefetch_tiles(lat, lng, r_km, zoom, focus=None):
    """미리 받을 벡터 타일 (z, x, y): 지금 바탕이 쓰는 단계(넓게, 화면 중심 둘레)부터 네 단계 깊이까지.
    지금보다 깊은 단계는 focus(커서 아래 땅) 둘레로: 휠 확대는 커서 쪽으로 다가간다.
    순서는 단계를 섞어 가까운 순(그 단계 반경에 대한 비율): 어느 단계로 확대해도 가운데부터 준비된다."""
    z0, out = math.floor(zoom), []
    for vz in range(max(5, z0 - 1), min(labels.LABEL_MAX_Z, z0 + 4) + 1):
        r = r_km * (1.5 if vz < z0 else 0.5 ** (vz - z0))
        if vz > z0 and focus:
            lat, lng = focus
        km = 40075 * math.cos(math.radians(lat)) / 2 ** vz       # 타일 한 변(km)
        fx, fy = _tile_xy(lat, lng, vz)
        k = math.ceil(r / km) + 1
        for x in range(int(fx) - k, int(fx) + k + 1):
            for y in range(int(fy) - k, int(fy) + k + 1):
                d = math.hypot(x + 0.5 - fx, y + 0.5 - fy) * km
                if 0 <= x < 2 ** vz and 0 <= y < 2 ** vz and d <= r + km * 0.71:
                    out.append((d / r, vz, (vz, x, y)))
    return list(dict.fromkeys(t for *_, t in sorted(out)))[:PREFETCH_MAX]


def _prefetch_one(t, gen):
    try:
        if gen == _prefetch_gen[0]:   # 그 사이 화면이 옮겨 갔으면 버린다
            ofm_pbf(*t)
    except Exception:
        pass
    finally:
        with _prefetch_lock:
            _prefetch_busy.discard(t)


@app.get("/prefetch")
def prefetch(lat: float, lng: float, r: float, zoom: float, flat: float | None = None, flng: float | None = None):
    """3D 화면 중심(과 커서 아래 땅 flat·flng) 둘레의 벡터 타일을 뒤에서 받아 둔다. 바로 돌아오고, 이미 있는 타일은 건너뛴다."""
    focus = (flat, flng) if flat is not None and flng is not None else None
    if not (30 <= lat <= 45 and 120 <= lng <= 135 and 0 < r <= 200 and 5 <= zoom <= 20) or \
            (focus and not (30 <= flat <= 45 and 120 <= flng <= 135)):
        raise HTTPException(400, "범위 밖")
    tiles = prefetch_tiles(lat, lng, r, zoom, focus)
    with _prefetch_lock:
        _prefetch_gen[0] += 1
        gen = _prefetch_gen[0]
        todo = [t for t in tiles if t not in _prefetch_busy and not localtiles.covers(*t)
                and not (TILE_DIR / "ofm" / str(t[0]) / str(t[1]) / f"{t[2]}.pbf").exists()]
        _prefetch_busy.update(todo)
    for t in todo:
        _prefetch_pool.submit(_prefetch_one, t, gen)
    return {"tiles": len(tiles), "queued": len(todo)}


@app.get("/peaks/near")
def peaks_near(lat: float, lng: float, r: float = 40, n: int = 30):
    """3D 산 표시: 중심 반경 r km 안의 이름 있는 봉우리를 높은 순으로 n개. 중심은 약 500m 격자로 맞춰 캐시한다."""
    if not (30 <= lat <= 45 and 120 <= lng <= 135 and 0 < r <= 80 and 0 < n <= 100):
        raise HTTPException(400, "범위 밖")
    g = 0.005 if r >= 5 else 0.0005 if r >= 0.5 else 0.0001   # 캐시용 중심 격자(약 500m/50m/10m): 반경보다 충분히 작게
    return _peaks_near(round(lat / g) * g, round(lng / g) * g, r, n)


@lru_cache(maxsize=256)
def _peaks_near(lat, lng, r, n):
    return labels.peaks_near(lat, lng, r, n, ofm_pbf)


# 시설 토글(주유소·편의점·하나로마트·숙박): 화면 중심과 반경(km) 안.
# 카카오 로컬 API 결과는 실시간 호출로만 쓸 수 있고 임시 저장도 허용되지 않는다(카카오 데브톡 답변, 2026-08·10) → 보관하지 않는다.
# 주유소(오피넷, 공공 자료)만 같은 칸·반경을 5분 동안 서버가 보관한다
POI_KINDS = {"gas": "주유소", "cvs": "편의점", "hanaro": "하나로마트", "stay": "숙박", "rest": "휴게소"}
_poi_cache, _poi_lock = {}, threading.Lock()


@app.get("/api/poi")
def api_poi(kind: str, lat: float, lng: float, r: float = 3, fuel: str = "B027"):
    if kind not in POI_KINDS:
        raise HTTPException(400, "알 수 없는 시설")
    r = max(0.2, min(r, 150.0 if kind == "rest" else 60.0))
    if kind == "gas":   # 오피넷은 반경 5km까지. 묻는 중심을 격자에 맞춰 보관한 결과가 맞게
        g = 0.01 if r >= 2 else 0.002
        lat, lng = round(lat / g) * g, round(lng / g) * g
        key = (kind, round(lat, 4), round(lng, 4), round(r, 1), fuel)
        with _poi_lock:
            hit = _poi_cache.get(key)
            if hit and time.time() - hit[0] < 300:
                return hit[1]
        items = providers.gas_stations((lng, lat), int(min(r, 5) * 1000), fuel)
        out = {"kind": kind, "lat": lat, "lng": lng, "r": r, "items": items}
        with _poi_lock:
            if len(_poi_cache) > 500:
                _poi_cache.clear()
            _poi_cache[key] = (time.time(), out)
        return out
    dy, dx = r / 111.0, r / (111.0 * math.cos(math.radians(lat)))
    rect = (lng - dx, lat - dy, lng + dx, lat + dy)
    def split(query="", category="", keep=lambda p: True):
        """넓으면 칸(최대 3×3)으로 나눠 동시에 묻는다(카카오는 한 번에 45곳까지). 같은 장소 ID는 한 번만"""
        k = min(3, max(1, math.ceil(r / 20)))
        subs = [(rect[0] + (rect[2] - rect[0]) * i / k, rect[1] + (rect[3] - rect[1]) * j / k,
                 rect[0] + (rect[2] - rect[0]) * (i + 1) / k, rect[1] + (rect[3] - rect[1]) * (j + 1) / k)
                for i in range(k) for j in range(k)]
        with ThreadPoolExecutor(max_workers=len(subs)) as ex:
            parts = list(ex.map(lambda sub: providers.places_rect(sub, category=category, query=query), subs))
        seen, items = set(), []
        for p in (p for part in parts for p in part):
            if keep(p) and p["id"] not in seen:
                seen.add(p["id"])
                items.append(p)
        return items
    if kind == "rest":   # 고속도로 휴게소
        items = split(query="고속도로휴게소", keep=lambda p: p["category"].endswith("고속도로휴게소"))
        return {"kind": kind, "lat": lat, "lng": lng, "r": r, "items": items}
    if kind == "stay":   # 카카오 숙박(AD5): 호텔·콘도·펜션·모텔 등
        return {"kind": kind, "lat": lat, "lng": lng, "r": r, "items": split(category="AD5")}
    if kind == "hanaro":
        return {"kind": kind, "lat": lat, "lng": lng, "r": r, "items": split(query="하나로마트", keep=lambda p: "하나로" in p["name"])}
    if kind == "cvs":
        items = providers.places_rect(rect, category="CS2")
    elif kind == "stay":   # 카카오 숙박(AD5): 호텔·콘도·펜션·모텔 등
        items = providers.places_rect(rect, category="AD5")
    else:
        items = [p for p in providers.places_rect(rect, query="하나로마트") if "하나로" in p["name"]]
    return {"kind": kind, "lat": lat, "lng": lng, "r": r, "items": items}


@app.get("/api/gas/{uni_id}")
def api_gas_detail(uni_id: str):
    """주유소 하나의 유종별 현재 가격(오피넷 상세). 같은 주유소는 5분 보관"""
    if not uni_id.isalnum() or len(uni_id) > 20:
        raise HTTPException(400, "잘못된 주유소 번호")
    key = ("detail", uni_id)
    with _poi_lock:
        hit = _poi_cache.get(key)
        if hit and time.time() - hit[0] < 300:
            return hit[1]
    out = {"id": uni_id, "prices": providers.gas_detail(uni_id)}
    with _poi_lock:
        _poi_cache[key] = (time.time(), out)
    return out


@app.get("/api/search")
def api_search(q: str, lat: float | None = None, lng: float | None = None):
    """목적지 검색 자동완성의 서버 쪽: 카카오 키워드(장소)와 주소(도로명·지번) 검색을 실시간으로(보관하지 않는다).
    화면 중심(lat, lng)이 있으면 가까운 곳을 앞에. 지명·초성 검색은 화면이 내장 색인(gazetteer.json)으로 한다"""
    q = q.strip()
    if not q or len(q) > 60:
        return {"items": []}
    try:
        return {"items": providers.search(q, (lng, lat) if lat is not None and lng is not None else None)}
    except httpx.HTTPError:
        return {"items": [], "error": "검색 서버에 닿지 못함"}


@app.get("/api/weather")
def api_weather(lat: float, lng: float):
    """화면 중심의 강수형태(가까운 예보 지점이 속한 육상광역 구역의 단기 육상예보)."""
    return weather.land(lat, lng)


@app.get("/api/wind")
def api_wind(lat: float, lng: float):
    """화면 중심의 풍향(불어오는 쪽, 도)·풍속(m/s). 초단기실황 5km 격자."""
    return weather.wind(lat, lng)


@app.get("/api/home")
def home():
    return {"address": providers.HOME_ADDRESS}


@app.get("/api/presets")
def list_presets():
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in PRESETS.glob("*.json")}


@app.put("/api/presets/{name}")
def save_preset(name: str, rules: dict):
    _path(name).write_text(json.dumps(rules, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"saved": name}


@app.post("/api/plan")
def make_plan(req: PlanRequest):
    rules = _load(req.preset)
    try:
        check_rules(rules)
        o = (*req.origin_ll[:2], req.origin) if req.origin_ll else providers.geocode(req.origin)
        d = (*req.destination_ll[:2], req.destination) if req.destination_ll else providers.geocode(req.destination)
        try:
            route = providers.directions(o[:2], d[:2], rules["route"]["priority"], rules["route"]["avoid_toll"])
        except ValueError as e:
            # 차도가 없는 자리(산 정상·호수 가운데 등)면 둘레의 가장 가까운 주차장으로 한 번 더.
            # 카카오 오류 문구에 '출발'·'도착' 중 어느 쪽인지 나오면 그쪽만, 없으면 고른 좌표 둘 다
            msg = str(e)
            which = {"출발"} if "출발" in msg and "도착" not in msg else {"도착"} if "도착" in msg and "출발" not in msg else {"출발", "도착"}
            o = providers.access_point(o[0], o[1], req.origin) if req.origin_ll and "출발" in which else o
            d = providers.access_point(d[0], d[1], req.destination) if req.destination_ll and "도착" in which else d
            route = providers.directions(o[:2], d[:2], rules["route"]["priority"], rules["route"]["avoid_toll"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    result = plan(route, rules, req.depart, req.start_fuel_pct,
                  providers.gas_stations, providers.places)
    result["origin"], result["destination"] = o, d
    # 경로가 지나는 고속도로 휴게소(가는 방향): 내장(도로공사 172곳) + 경로를 따라 카카오 실시간(민자 고속도로 등, 같은 장소 ID는 뺀다)
    items = list(restareas._items())
    try:
        have = {i.get("id") for i in items}
        items += [{"name": r["name"], "route": "", "type": "", "url": r["url"], "lat": r["lat"], "lng": r["lng"]}
                  for r in providers.rest_areas_near(result["path"]) if r["id"] not in have]
    except Exception:   # 카카오가 안 되면 내장만
        pass
    result["rest_areas"] = restareas.along_route(result["path"], items)
    try:
        result["profile"] = elevation.profile(result["path"])
    except Exception as e:   # 고도를 못 구해도 경로 검색은 성공으로 돌려준다(키·URL은 넣지 않는다)
        code = getattr(getattr(e, "response", None), "status_code", "")
        result["profile"], result["profile_error"] = None, f"고도 조회 실패: {type(e).__name__} {code}".strip()
    return result
