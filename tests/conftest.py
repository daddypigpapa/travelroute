"""모든 테스트에서 실제 외부 호출을 막는다. 대역이 필요한 테스트는 자기 안에서 다시 바꾼다."""
import httpx
import pytest

from app import net


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def blocked(url, *a, **kw):
        raise httpx.ConnectError("테스트 중 외부 호출 차단", request=httpx.Request("GET", url))
    monkeypatch.setattr(httpx, "get", blocked)
    monkeypatch.setattr(net, "_sleep", lambda s: None)


@pytest.fixture(autouse=True)
def _no_local_tiles(monkeypatch):
    """내장 남한 원자료(tile_cache/osm/korea.mbtiles)가 있어도 테스트는 대역 타일만 보게 한다. 필요한 테스트는 다시 바꾼다."""
    from app import localtiles
    monkeypatch.setattr(localtiles, "MBTILES", None)
