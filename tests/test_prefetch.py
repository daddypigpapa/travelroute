import httpx
import pytest

from app import dem, net
from scripts import prefetch_dem

TILES = [(5, 1, 1), (5, 1, 2), (5, 2, 1), (5, 2, 2)]


class R:
    content = b"png"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(dem, "DEM_DB", tmp_path / "d.sqlite")
    monkeypatch.setattr(dem, "korea_tiles", lambda *a, **k: TILES)
    calls = []
    fail = set()

    def fake(url, **kw):
        calls.append(url)
        if any(f"/{z}/{x}/{y}.png" in url for z, x, y in fail):
            raise httpx.ConnectError("x")
        return R()

    monkeypatch.setattr(net, "limited_get", fake)
    return calls, fail


def test_fetch_all_then_skip(env, capsys):
    calls, _ = env
    assert prefetch_dem.main([]) == 0
    assert len(calls) == 4
    assert prefetch_dem.main(["--verify"]) == 0
    assert "4/4 (100.0%)" in capsys.readouterr().out
    prefetch_dem.main([])
    assert len(calls) == 4  # 이미 있는 타일은 건너뜀


def test_resume_after_failure(env):
    calls, fail = env
    fail.add(TILES[1])
    assert prefetch_dem.main([]) == 1
    assert prefetch_dem.main(["--verify"]) == 1
    fail.clear()
    calls.clear()
    assert prefetch_dem.main([]) == 0
    assert len(calls) == 1  # 실패했던 1장만
    assert prefetch_dem.main(["--verify"]) == 0


def test_verify_empty_is_1(env):
    assert prefetch_dem.main(["--verify"]) == 1
