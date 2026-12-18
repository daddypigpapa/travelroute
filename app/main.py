"""실행: uvicorn app.main:app --host 127.0.0.1 --port 8000"""
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import basemap, dem, elevation, labels, net, providers
from .planner import check_rules, plan

ROOT = Path(__file__).resolve().parent.parent
PRESETS = ROOT / "presets"
TILE_DIR = ROOT / "tile_cache"   # 받은 지도 타일을 디스크에 보관(다시 열 때 인터넷 없이 바로 뜸)
TILE_MAX_AGE = 30 * 86400        # 30일 지나면 새로 받는다(받기 실패하면 옛 타일을 그대로 씀)
@asynccontextmanager
async def _lifespan(app):
    # B안 3D가 첫 장면에 쓰는 고도 범위표를 미리 만들어 둔다(처음 한 번 약 8초, 뒤로는 새 타일만)
    threading.Thread(target=dem.ranges, daemon=True).start()
    yield


app = FastAPI(title="여행 루트 대시보드", lifespan=_lifespan)


class CachedStatic(StaticFiles):
    """Leaflet·국경선 파일은 바뀔 일이 거의 없으니 브라우저가 하루 동안 다시 묻지 않게 한다.
    우리가 고치는 static 바로 아래 .js(3D 엔진·그래프·디버그)는 매번 바뀌었는지 묻는다(no-cache, 안 바뀌면 304).
    3D 엔진은 버튼을 누를 때 import()로 받아서, 하루 캐시면 강력 새로고침으로도 새 파일이 오지 않았다."""
    def file_response(self, full_path, *a, **kw):
        r = super().file_response(full_path, *a, **kw)
        p = Path(full_path)
        own = p.suffix == ".js" and p.parent == ROOT / "app" / "static"
        r.headers["Cache-Control"] = "no-cache" if own else "public, max-age=86400"
        return r


app.mount("/static", CachedStatic(directory=ROOT / "app" / "static"), name="static")
app.include_router(dem.router)


def fetch_tile(z, x, y):
    # OSM 타일 정책: net이 앱 이름 User-Agent를 붙이고, 받은 타일은 캐시해 다시 받지 않는다.
    return net.limited_get(f"https://tile.openstreetmap.org/{z}/{x}/{y}.png").content


def ofm_pbf(z, x, y):
    """OpenFreeMap 벡터 타일(디스크 캐시). 3D 바탕과 지명이 함께 쓴다."""
    return _disk_cached(TILE_DIR / "ofm" / str(z) / str(x) / f"{y}.pbf", lambda: labels.fetch_pbf(z, x, y)).read_bytes()


def fetch_base(z, x, y):
    # 3D 바탕: 글자 없는 지도를 벡터 타일에서 직접 그린다(basemap.py). 지명은 /labels로 따로 그린다
    return basemap.render(z, x, y, ofm_pbf)


def fetch_labels(z, x, y):
    labels.REGION_DB = TILE_DIR / "region.sqlite"   # 지명이 광역·특별시·세종인지(카카오에 물은 결과, 영구 보관)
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
    p = _disk_cached(TILE_DIR / "base2" / str(z) / str(x) / f"{y}.png", lambda: fetch_base(z, x, y))
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})


@app.get("/labels/{z}/{x}/{y}.json")
def label_tile(z: int, x: int, y: int):
    if not (0 <= z <= labels.LABEL_MAX_Z and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(404, "타일 범위 밖")
    p = _disk_cached(TILE_DIR / "labels" / str(z) / str(x) / f"{y}.json", lambda: fetch_labels(z, x, y))
    return FileResponse(p, media_type="application/json", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/peaks/near")
def peaks_near(lat: float, lng: float, r: float = 40, n: int = 30):
    """3D 산 표시: 중심 반경 r km 안의 이름 있는 봉우리를 높은 순으로 n개. 중심은 약 500m 격자로 맞춰 캐시한다."""
    if not (30 <= lat <= 45 and 120 <= lng <= 135 and 0 < r <= 50 and 0 < n <= 100):
        raise HTTPException(400, "범위 밖")
    return _peaks_near(round(lat / 0.005) * 0.005, round(lng / 0.005) * 0.005, r, n)


@lru_cache(maxsize=256)
def _peaks_near(lat, lng, r, n):
    return labels.peaks_near(lat, lng, r, n, ofm_pbf)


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
        o = providers.geocode(req.origin)
        d = providers.geocode(req.destination)
        route = providers.directions(o[:2], d[:2], rules["route"]["priority"],
                                     rules["route"]["avoid_toll"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    result = plan(route, rules, req.depart, req.start_fuel_pct,
                  providers.gas_stations, providers.places)
    result["origin"], result["destination"] = o, d
    try:
        result["profile"] = elevation.profile(result["path"])
    except Exception as e:   # 고도를 못 구해도 경로 검색은 성공으로 돌려준다(키·URL은 넣지 않는다)
        code = getattr(getattr(e, "response", None), "status_code", "")
        result["profile"], result["profile_error"] = None, f"고도 조회 실패: {type(e).__name__} {code}".strip()
    return result
