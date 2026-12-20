import pytest
from fastapi import HTTPException

from app import main, providers


def test_poi_hanaro_filters_and_never_caches(monkeypatch):
    calls = []

    def fake_rect(rect, category="", query="", pages=3):
        calls.append((rect, category, query))
        return [{"id": "1", "name": "강릉농협하나로마트", "lat": 37.75, "lng": 128.9},
                {"id": "2", "name": "하나로약국", "lat": 37.75, "lng": 128.9},
                {"id": "3", "name": "어떤 마트", "lat": 37.75, "lng": 128.9}]
    monkeypatch.setattr(providers, "places_rect", fake_rect)
    main._poi_cache.clear()
    d = main.api_poi("hanaro", 37.7547, 128.896, 10)
    assert [i["id"] for i in d["items"]] == ["1", "2"]
    assert calls[0][2] == "하나로마트"
    w, s, e, n = calls[0][0]
    assert w < 128.896 < e and s < 37.7547 < n
    main.api_poi("hanaro", 37.7548, 128.8961, 10)   # 카카오 결과는 보관하지 않는다(실시간 호출만): 다시 묻는다
    assert len(calls) == 2


def test_poi_gas_radius_capped(monkeypatch):
    seen = {}

    def fake_gas(pt, radius_m, fuel):
        seen.update(r=radius_m, fuel=fuel)
        return []
    monkeypatch.setattr(providers, "gas_stations", fake_gas)
    main._poi_cache.clear()
    main.api_poi("gas", 37.0, 127.0, 12, "D047")
    assert seen == {"r": 5000, "fuel": "D047"}


def test_poi_unknown_kind():
    with pytest.raises(HTTPException):
        main.api_poi("bank", 37.0, 127.0)


def test_poi_gas_cached(monkeypatch):
    n = []
    monkeypatch.setattr(providers, "gas_stations", lambda pt, r, f: n.append(1) or [])
    main._poi_cache.clear()
    main.api_poi("gas", 37.0, 127.0, 3)
    main.api_poi("gas", 37.0001, 127.0001, 3)   # 오피넷(공공 자료)은 같은 칸이면 5분 보관
    assert len(n) == 1


def test_gas_detail_cached_and_validated(monkeypatch):
    n = []
    monkeypatch.setattr(providers, "gas_detail", lambda uid: n.append(uid) or [{"prodcd": "B027", "price": 1700, "date": "20261220"}])
    main._poi_cache.clear()
    assert main.api_gas_detail("A0001234")["prices"][0]["price"] == 1700
    main.api_gas_detail("A0001234")   # 5분 보관
    assert n == ["A0001234"]
    with pytest.raises(HTTPException):
        main.api_gas_detail("../x")
