"""API 연결 점검: 외부 호출을 가짜로 바꿔 /api/plan과 프리셋 저장을 확인."""
import os
import shutil

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main, providers
from tests.test_planner import fake_gas, fake_places, fake_route


def test_plan_endpoint(monkeypatch, tmp_path):
    shutil.copy(main.PRESETS / "기본.json", tmp_path / "기본.json")
    monkeypatch.setattr(main, "PRESETS", tmp_path)
    monkeypatch.setattr(providers, "geocode", lambda q: (128.6, 35.87, q))
    monkeypatch.setattr(providers, "directions", lambda *a: fake_route())
    monkeypatch.setattr(providers, "gas_stations", fake_gas)
    monkeypatch.setattr(providers, "places", fake_places)
    c = TestClient(main.app)

    rules = c.get("/api/presets").json()["기본"]
    rules["lodging"]["daily_drive_h"] = 2
    assert c.put("/api/presets/장거리", json=rules).status_code == 200
    assert c.put("/api/presets/..%2Fx", json=rules).status_code in (400, 404)

    r = c.post("/api/plan", json={"origin": "집", "destination": "강릉역",
                                  "depart": "2026-12-20T08:00", "start_fuel_pct": 40,
                                  "preset": "장거리"})
    assert r.status_code == 200
    d = r.json()
    assert d["summary"]["days"] == 2 and len(d["lodging"]) == 1 and len(d["fuel"]) == 1
    assert c.get("/").status_code == 200


def test_load_keys(tmp_path):
    p = tmp_path / "key.env"
    p.write_text("# 주석\nkakao_rest_api=abc=1\nkakao_javascript=\n\nopinet_api = xyz \n", encoding="utf-8")
    k = providers.load_keys(p)
    assert k == {"kakao_rest_api": "abc=1", "kakao_javascript": "", "opinet_api": "xyz"}
    assert providers.load_keys(tmp_path / "없음.env") == {}


def test_local_key_overrides_shared_unless_empty(tmp_path):
    shared, local = tmp_path / "a.env", tmp_path / "b.env"
    shared.write_text("kakao_rest_api=s1\nopinet_api=s2\n", encoding="utf-8")
    local.write_text("kakao_rest_api=\nopinet_api=l2\n", encoding="utf-8")
    assert providers.merged_keys(shared, local) == {"kakao_rest_api": "s1", "opinet_api": "l2"}


def test_parent_folder_keys_between_shared_and_local(tmp_path):
    # 공유 < 위 폴더 < 프로젝트. 이 앱이 쓰지 않는 키는 남기지 않는다
    shared, parent, local = tmp_path / "a.env", tmp_path / "p.env", tmp_path / "b.env"
    shared.write_text("kakao_rest_api=s1\nopinet_api=s2\n", encoding="utf-8")
    parent.write_text("kakao_rest_api=p1\nhome_address=p3\nOTHER_SECRET=x\n", encoding="utf-8")
    local.write_text("home_address=\n", encoding="utf-8")
    k = providers.merged_keys(shared, tmp_path / "없음.env", parent, local,
                              only={"kakao_rest_api", "opinet_api", "home_address"})
    assert k == {"kakao_rest_api": "p1", "opinet_api": "s2", "home_address": "p3"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    shutil.copy(main.PRESETS / "기본.json", tmp_path / "기본.json")
    monkeypatch.setattr(main, "PRESETS", tmp_path)
    return TestClient(main.app)


BODY = {"origin": "집", "destination": "강릉역", "depart": "2026-12-20T08:00"}


def test_external_error_is_readable_and_hides_key(client, monkeypatch):
    def fail(_):
        req = httpx.Request("GET", "http://www.opinet.co.kr/api?code=SECRET")
        httpx.Response(403, text="disabled", request=req).raise_for_status()
    monkeypatch.setattr(providers, "geocode", fail)
    r = client.post("/api/plan", json=BODY)
    assert r.status_code == 502
    assert "disabled" in r.json()["detail"] and "SECRET" not in r.text


@pytest.mark.parametrize("group,key,value", [
    ("lodging", "daily_drive_h", 0), ("vehicle", "km_per_l", 0),
    ("vehicle", "tank_l", 0), ("fuel", "threshold_pct", 100)])
def test_endless_rules_rejected(client, group, key, value):
    rules = client.get("/api/presets").json()["기본"]
    rules[group][key] = value
    client.put("/api/presets/_현재", json=rules)
    assert client.post("/api/plan", json=BODY | {"preset": "_현재"}).status_code == 400


@pytest.mark.parametrize("name", ["C:x", "a\\b", ".x", "a*"])
def test_bad_preset_name(client, name):
    assert client.put(f"/api/presets/{name}", json={}).status_code == 400
    assert client.post("/api/plan", json=BODY | {"preset": name}).status_code == 400


def test_geocode_falls_back_to_address(monkeypatch):
    monkeypatch.setattr(providers, "KAKAO_KEY", "test-key")   # 가짜 응답이라 값은 쓰이지 않는다
    def get(url, **kw):
        docs = ([{"x": "128.5", "y": "36.5", "address_name": "하회리 800"}]
                if "address" in url and kw["params"]["query"] == "하회리 800" else [])
        return httpx.Response(200, json={"documents": docs}, request=httpx.Request("GET", url))
    monkeypatch.setattr(httpx, "get", get)
    assert providers.geocode("하회리 800") == (128.5, 36.5, "하회리 800")
    with pytest.raises(ValueError):
        providers.geocode("없는곳")


def test_tile_is_cached_on_disk(client, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(main, "TILE_DIR", tmp_path / "tiles")
    monkeypatch.setattr(main, "fetch_tile", lambda z, x, y: calls.append((z, x, y)) or b"\x89PNG-fake")
    for _ in range(2):
        r = client.get("/tiles/7/109/49.png")
        assert r.status_code == 200 and r.content == b"\x89PNG-fake"
    assert calls == [(7, 109, 49)]          # 두 번째는 디스크에서
    assert "max-age" in r.headers["cache-control"]


def test_tile_out_of_range(client):
    assert client.get("/tiles/7/200/49.png").status_code == 404
    assert client.get("/tiles/25/0/0.png").status_code == 404


def test_stale_tile_served_when_fetch_fails(client, monkeypatch, tmp_path):
    p = tmp_path / "tiles" / "7" / "109" / "49.png"
    p.parent.mkdir(parents=True); p.write_bytes(b"old")
    os.utime(p, (0, 0))                     # 아주 오래된 타일
    monkeypatch.setattr(main, "TILE_DIR", tmp_path / "tiles")
    def boom(*a):
        raise httpx.ConnectError("down", request=httpx.Request("GET", "https://tile.openstreetmap.org"))
    monkeypatch.setattr(main, "fetch_tile", boom)
    assert client.get("/tiles/7/109/49.png").content == b"old"


def test_static_vendor_served(client):
    r = client.get("/static/vendor/leaflet.js")
    assert r.status_code == 200 and "max-age" in r.headers["cache-control"]
    assert client.get("/static/neighbors.geojson").json()["type"] == "FeatureCollection"


# --- 3D 통합(I1): /dem 연결, /tiles의 limited_get 전환, /api/plan의 profile ---
from app import dem, elevation, net


def _plan_client(monkeypatch, tmp_path):
    shutil.copy(main.PRESETS / "기본.json", tmp_path / "기본.json")
    monkeypatch.setattr(main, "PRESETS", tmp_path)
    monkeypatch.setattr(providers, "geocode", lambda q: (128.6, 35.87, q))
    monkeypatch.setattr(providers, "directions", lambda *a: fake_route())
    monkeypatch.setattr(providers, "gas_stations", fake_gas)
    monkeypatch.setattr(providers, "places", fake_places)
    return TestClient(main.app)


def test_plan_includes_profile(monkeypatch, tmp_path):
    monkeypatch.setattr(dem, "elevation_at", lambda lng, lat: 123.456)
    d = _plan_client(monkeypatch, tmp_path).post("/api/plan", json=BODY).json()
    p = d["profile"]
    assert p["step_m"] == 60 and "profile_error" not in d
    assert len(p["dist_m"]) == len(p["elev_m"]) == len(p["path"]) > 2
    assert max(b - a for a, b in zip(p["dist_m"], p["dist_m"][1:])) <= 60
    assert p["elev_m"][0] == 123.5 and p["path"][0] == d["path"][0]


def test_plan_succeeds_without_elevation(monkeypatch, tmp_path):
    monkeypatch.setattr(dem, "DEM_DB", tmp_path / "dem.sqlite")   # 저장된 타일 없음 + 외부 차단
    r = _plan_client(monkeypatch, tmp_path).post("/api/plan", json=BODY)
    assert r.status_code == 200
    d = r.json()
    assert d["profile"] is None and "ConnectError" in d["profile_error"]
    assert "http" not in d["profile_error"]


def test_dem_route_mounted(monkeypatch, tmp_path):
    monkeypatch.setattr(dem, "DEM_DB", tmp_path / "dem.sqlite")
    import io
    import numpy as np
    from PIL import Image
    buf = io.BytesIO()   # terrarium 100m 평지: R=128, G=100
    Image.fromarray(np.full((256, 256, 3), (128, 100, 0), np.uint8), "RGB").save(buf, "PNG")
    monkeypatch.setattr(net, "limited_get", lambda url, **kw: httpx.Response(200, content=buf.getvalue()))
    c = TestClient(main.app)
    r = c.get("/dem/11/1752/811.png")   # 물가 첨탑을 걸러낸 값을 다시 PNG로 보낸다
    a = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB")).astype(int)
    assert r.status_code == 200 and (a[..., 0] * 256 + a[..., 1] - 32768 == 100).all()
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert c.get("/dem/12/0/0.png").status_code == 404
    assert c.get("/dem/11/0/0.png").status_code == 404     # 한국 범위 밖


def test_dem_fetch_failure_is_502(monkeypatch, tmp_path):
    monkeypatch.setattr(dem, "DEM_DB", tmp_path / "dem.sqlite")
    assert TestClient(main.app).get("/dem/11/1752/811.png").status_code == 502


def test_tiles_go_through_limited_get(client, monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(main, "TILE_DIR", tmp_path / "tiles")
    monkeypatch.setattr(net, "limited_get", lambda url, **kw: seen.append(url) or httpx.Response(200, content=b"t"))
    assert client.get("/tiles/7/109/49.png").content == b"t"
    assert seen == ["https://tile.openstreetmap.org/7/109/49.png"]


def test_maplibre_module_served_as_js(client):
    r = client.get("/static/vendor/maplibre/maplibre-gl.mjs")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]


def test_own_js_revalidated_vendor_cached(client):
    # 우리 코드(import()로 받는 3D 엔진 등)는 매번 확인, 라이브러리는 하루 캐시
    for name in ("terrain.js", "map3d.js", "profile.js", "debug.js"):
        assert client.get(f"/static/{name}").headers["cache-control"] == "no-cache", name
    assert client.get("/static/vendor/leaflet.js").headers["cache-control"] == "public, max-age=86400"


def test_missing_kakao_key_clear_message(client, monkeypatch):
    # 키가 없으면 외부에 요청하지 않고 어떤 키를 어디에 넣을지 알려 준다(전에는 LocalProtocolError)
    from app import providers
    monkeypatch.setattr(providers, "KAKAO_KEY", "")
    sent = []
    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: sent.append(a) or 1 / 0)
    r = client.post("/api/plan", json={"origin": "서울역", "destination": "강릉역", "depart": "2026-12-18T09:00"})
    assert r.status_code == 503 and "kakao_rest_api" in r.json()["detail"] and not sent


def test_plan_uses_picked_coords_and_falls_back_to_name(monkeypatch, tmp_path):
    """검색에서 고른 좌표로 경로를 찾고, 그 자리에 차도가 없으면(산 정상 등) 둘레 주차장으로 한 번 더."""
    shutil.copy(main.PRESETS / "기본.json", tmp_path / "기본.json")
    monkeypatch.setattr(main, "PRESETS", tmp_path)
    acc = []
    monkeypatch.setattr(providers, "access_point", lambda x, y, n: acc.append(n) or (128.6, 37.7, n))
    calls = []

    def directions(o, d, *a):
        calls.append((o, d))
        if len(calls) == 1:
            raise ValueError("경로 탐색 실패: 도착 지점 주변의 도로를 탐색할 수 없음")
        return fake_route()
    monkeypatch.setattr(providers, "directions", directions)
    monkeypatch.setattr(providers, "gas_stations", fake_gas)
    monkeypatch.setattr(providers, "places", fake_places)
    c = TestClient(main.app)
    r = c.post("/api/plan", json={"origin": "강릉역", "destination": "오대산", "origin_ll": [128.9, 37.76],
                                  "destination_ll": [128.54, 37.79], "depart": "2026-12-20T08:00"})
    assert r.status_code == 200
    assert calls[0] == ((128.9, 37.76), (128.54, 37.79))   # 처음엔 고른 좌표 그대로
    assert acc == ["오대산"] and calls[1] == ((128.9, 37.76), (128.6, 37.7))   # '도착' 쪽만 둘레 주차장으로 다시


def test_rest_areas_along_route_pick_driving_side():
    """우측통행: 동쪽으로 가는 길이면 길 남쪽(오른쪽) 휴게소만, 400m 안만, 출발부터 거리 순."""
    from app import restareas
    path = [[127.0, 37.0], [127.5, 37.0]]
    items = [{"name": "가(동쪽)", "lat": 36.999, "lng": 127.3}, {"name": "가(서쪽)", "lat": 37.001, "lng": 127.3},
             {"name": "멀리", "lat": 36.98, "lng": 127.2}, {"name": "나(동쪽)", "lat": 36.9985, "lng": 127.1}]
    got = restareas.along_route(path, items)
    assert [g["name"] for g in got] == ["나(동쪽)", "가(동쪽)"]
    assert 8 < got[0]["km"] < 10
