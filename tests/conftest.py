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
