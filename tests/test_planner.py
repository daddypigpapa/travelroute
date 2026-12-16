"""검증 목표: 대구→강릉 직선 가짜 경로(시속 70km)로 규칙 동작 확인."""
import copy
import json
from datetime import datetime
from pathlib import Path

import pytest

from app.geo import Route, from_katec, haversine_km, route_from_kakao, to_katec
from app.planner import fuel_stop_kms, plan

RULES = json.loads((Path(__file__).parent.parent / "presets" / "기본.json").read_text(encoding="utf-8"))
RULES["vehicle"].update(tank_l=50, km_per_l=12)  # 기본 프리셋의 차량이 바뀌어도 기대값 고정
DAEGU, GANGNEUNG = (128.60, 35.87), (128.90, 37.75)
SPEED_KMH = 70


def fake_route(n=400):
    pts = [(DAEGU[0] + (GANGNEUNG[0] - DAEGU[0]) * i / n,
            DAEGU[1] + (GANGNEUNG[1] - DAEGU[1]) * i / n) for i in range(n + 1)]
    km = [0.0]
    for a, b in zip(pts, pts[1:]):
        km.append(km[-1] + haversine_km(a, b))
    return Route(pts, km, [k / SPEED_KMH * 3600 for k in km])


def fake_gas(pt, radius_m, fuel):
    # 지점마다 주유소 1곳, 위도가 높을수록 싸다 → 구간 끝쪽이 최저가
    return [{"id": f"{pt[1]:.4f}", "name": "가짜", "brand": "SKE",
             "price": int(2000 - pt[1] * 10), "dist_m": 500, "lng": pt[0], "lat": pt[1]}]


calls = []


def fake_places(pt, radius_m, category, query):
    calls.append((pt, category))
    return [{"name": f"{category}-1", "dist_m": 100, "lng": pt[0], "lat": pt[1]}]


@pytest.fixture
def route():
    calls.clear()
    return fake_route()


def test_route_length(route):
    assert 205 < route.total_km < 215


# 목표 1: 주유 지점이 잔량 기준 이전에 잡힌다
def test_fuel_before_threshold(route):
    # 50L 중 40% = 20L, 기준 25% = 12.5L → 7.5L × 12km = 90km
    res = plan(route, RULES, datetime(2026, 12, 20, 8), 40, fake_gas, fake_places)
    assert len(res["fuel"]) == 1
    f = res["fuel"][0]
    assert f["needed"] is True
    assert f["limit_km"] == pytest.approx(90, abs=0.1)
    kms = [c["route_km"] for c in f["candidates"]]
    assert all(90 - RULES["fuel"]["search_window_km"] - 0.1 <= k <= 90.1 for k in kms)
    prices = [c["price"] for c in f["candidates"]]
    assert prices == sorted(prices)


def test_optional_fuel_near_destination_when_enough(route):
    res = plan(route, RULES, datetime(2026, 12, 20, 8), 100, fake_gas, fake_places)
    assert len(res["fuel"]) == 1 and res["fuel"][0]["needed"] is False
    start = route.total_km - RULES["fuel"]["search_window_km"]
    cands = res["fuel"][0]["candidates"]
    assert cands and all(c["route_km"] >= start - 0.1 for c in cands)


def test_fuel_multiple_stops():
    # 기준 25%, 가득 = 37.5L × 12 = 450km 주기
    assert fuel_stop_kms(1000, 50, 12, 100, 25) == pytest.approx([450, 900])


# 목표 2: 식당이 식사 시각 지점 근처에서 나온다
def test_meal_at_meal_time(route):
    # 10:30 출발 → 12:00까지 1.5h × 70 = 105km
    res = plan(route, RULES, datetime(2026, 12, 20, 10, 30), 100, fake_gas, fake_places)
    assert [m["time"] for m in res["meals"]] == ["12:00"]   # 18:00 전에 도착
    m = res["meals"][0]
    assert m["route_km"] == pytest.approx(105, abs=0.5)
    pt, cat = calls[0]
    assert cat == "FD6" and pt == pytest.approx(m["point"])


def test_no_meal_outside_drive(route):
    res = plan(route, RULES, datetime(2026, 12, 20, 13), 100, fake_gas, fake_places)
    assert res["meals"] == []   # 13:00 출발 16:00경 도착


# 목표 3: 숙소는 운전 상한을 넘을 때만 나온다
def test_no_lodging_within_limit(route):
    res = plan(route, RULES, datetime(2026, 12, 20, 8), 100, fake_gas, fake_places)
    assert res["lodging"] == [] and res["summary"]["days"] == 1


def test_lodging_when_over_limit(route):
    rules = copy.deepcopy(RULES)
    rules["lodging"]["daily_drive_h"] = 2
    res = plan(route, rules, datetime(2026, 12, 20, 8), 100, fake_gas, fake_places)
    assert len(res["lodging"]) == 1
    assert res["lodging"][0]["route_km"] == pytest.approx(140, abs=0.5)
    # 2일차는 09:00 출발, 남은 ~1h → 12:00 식사 없음
    assert res["summary"]["days"] == 2


def test_meal_on_day2():
    # 3h 경로, 하루 2h, 11:00 재출발 → 2일차 12:00에 식사(1일차 운전 2h + 1h)
    rules = copy.deepcopy(RULES)
    rules["lodging"].update(daily_drive_h=2, next_day_depart="11:00")
    res = plan(fake_route(), rules, datetime(2026, 12, 20, 14), 100, fake_gas, fake_places)
    day2 = [m for m in res["meals"] if m["day"] == 2]
    assert len(day2) == 1 and day2[0]["route_km"] == pytest.approx(140 + 70, abs=0.5)


# 좌표·응답 파싱
def test_katec_roundtrip():
    x, y = to_katec(*DAEGU)
    assert from_katec(x, y) == pytest.approx(DAEGU, abs=1e-6)


def test_route_from_kakao():
    data = {"routes": [{"result_code": 0, "sections": [{"roads": [
        {"vertexes": [128.0, 36.0, 128.0, 36.1, 128.0, 36.2], "duration": 600, "distance": 22000},
        {"vertexes": [128.0, 36.2, 128.1, 36.2], "duration": 300, "distance": 9000},
    ]}]}]}
    r = route_from_kakao(data)
    assert r.total_sec == pytest.approx(900)
    assert r.at_sec(300)[0] == pytest.approx((128.0, 36.1), abs=1e-6)
