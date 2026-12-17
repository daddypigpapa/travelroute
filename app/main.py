"""실행: uvicorn app.main:app --host <Tailscale IP> --port 8000"""
import json
import os
import time
from datetime import datetime
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import providers
from .planner import check_rules, plan

ROOT = Path(__file__).resolve().parent.parent
PRESETS = ROOT / "presets"
TILE_DIR = ROOT / "tile_cache"   # 받은 지도 타일을 디스크에 보관(다시 열 때 인터넷 없이 바로 뜸)
TILE_MAX_AGE = 30 * 86400        # 30일 지나면 새로 받는다(받기 실패하면 옛 타일을 그대로 씀)
app = FastAPI(title="여행 루트 대시보드")


class CachedStatic(StaticFiles):
    """Leaflet·국경선 파일은 바뀔 일이 거의 없으니 브라우저가 하루 동안 다시 묻지 않게 한다."""
    def file_response(self, *a, **kw):
        r = super().file_response(*a, **kw)
        r.headers["Cache-Control"] = "public, max-age=86400"
        return r


app.mount("/static", CachedStatic(directory=ROOT / "app" / "static"), name="static")
# OSM 타일 정책: 앱을 알 수 있는 User-Agent를 보내고, 받은 타일은 캐시해 다시 받지 않는다.
_tiles = httpx.Client(headers={"User-Agent": "travelroute-dashboard/0.1 (personal trip planner)"},
                      timeout=10, verify=providers._VERIFY)


def fetch_tile(z, x, y):
    r = _tiles.get(f"https://tile.openstreetmap.org/{z}/{x}/{y}.png")
    r.raise_for_status()
    return r.content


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
    p = TILE_DIR / str(z) / str(x) / f"{y}.png"
    fresh = p.exists() and time.time() - p.stat().st_mtime < TILE_MAX_AGE
    if not fresh:
        try:
            data = fetch_tile(z, x, y)
        except httpx.HTTPError:
            if not p.exists():
                raise
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(f"{y}.{os.getpid()}.{time.monotonic_ns()}.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, p)   # 동시에 같은 타일을 받아도 반쯤 쓴 파일이 보이지 않게
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})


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
    return result
