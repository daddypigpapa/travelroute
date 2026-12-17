import json

import pytest

from app import dem, elevation

PATH = [[128.60, 35.87], [128.61, 35.87], [128.61, 35.88], [128.61, 35.88], [128.65, 35.90]]


def test_resample_spacing_and_vertices():
    pts = elevation.resample(PATH)
    d = [p[2] for p in pts]
    assert all(b - a <= 60 + 1e-6 for a, b in zip(d, d[1:]))
    coords = {(p[0], p[1]) for p in pts}
    assert all(tuple(v) in coords for v in PATH)
    assert d[0] == 0 and d == sorted(d)


def test_resample_drops_duplicates_and_handles_single():
    assert len(elevation.resample(PATH)) == len({(p[0], p[1]) for p in elevation.resample(PATH)})
    assert elevation.resample([[128.0, 36.0]]) == [(128.0, 36.0, 0.0)]


def test_resample_long_route_fast():
    pts = elevation.resample([[128.6, 35.87], [128.8, 37.75]])  # ~210km
    assert len(pts) > 3000


def test_profile_format(monkeypatch):
    monkeypatch.setattr(dem, "elevation_at", lambda lng, lat: 100.123456)
    p = elevation.profile(PATH)
    n = len(p["path"])
    assert len(p["dist_m"]) == len(p["elev_m"]) == n
    assert p["step_m"] == 60
    assert all(isinstance(v, int) for v in p["dist_m"])
    assert all(isinstance(v, float) and v == 100.1 for v in p["elev_m"])
    assert all(b - a <= 60 for a, b in zip(p["dist_m"], p["dist_m"][1:]))
    json.dumps(p)


def test_profile_raises_on_dem_failure(monkeypatch):
    def boom(lng, lat):
        raise RuntimeError("no tile")
    monkeypatch.setattr(dem, "elevation_at", boom)
    with pytest.raises(RuntimeError):
        elevation.profile(PATH)


def test_profile_path_rounded_and_small(monkeypatch):
    monkeypatch.setattr(dem, "elevation_at", lambda lng, lat: 100.0)
    p = elevation.profile([[128.6, 35.87], [128.8, 37.75]])  # ~210km
    for pt in p["path"]:
        for v in pt:
            assert len(repr(v).split(".")[1]) <= 6
    assert len(json.dumps(p["path"])) < 100_000
