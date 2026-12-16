"""실행: uvicorn app.main:app --host <Tailscale IP> --port 8000"""
import json
from datetime import datetime
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from . import providers
from .planner import check_rules, plan

ROOT = Path(__file__).resolve().parent.parent
PRESETS = ROOT / "presets"
app = FastAPI(title="여행 루트 대시보드")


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
