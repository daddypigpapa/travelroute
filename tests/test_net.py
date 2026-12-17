import threading
import time

import httpx
import pytest

from app import net, providers

URL = "https://example.test/x"


def resp(code):
    return httpx.Response(code, request=httpx.Request("GET", URL))


@pytest.fixture
def sleeps(monkeypatch):
    s = []
    monkeypatch.setattr(net, "_sleep", s.append)
    return s


def fake(monkeypatch, seq):
    """seq의 항목을 차례로 돌려주거나(Response) 올린다(Exception). 호출 기록을 돌려준다."""
    calls = []

    def get(url, **kw):
        calls.append((url, kw))
        x = seq[min(len(calls) - 1, len(seq) - 1)]
        if isinstance(x, Exception):
            raise x
        return x

    monkeypatch.setattr(net.httpx, "get", get)
    return calls


def test_max_concurrency_100_threads(monkeypatch):
    lock = threading.Lock()
    cur = peak = 0

    def get(url, **kw):
        nonlocal cur, peak
        with lock:
            cur += 1
            peak = max(peak, cur)
        time.sleep(0.01)
        with lock:
            cur -= 1
        return resp(200)

    monkeypatch.setattr(net.httpx, "get", get)
    ts = [threading.Thread(target=net.limited_get, args=(URL,)) for _ in range(100)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    print(f"G3 측정 최대 동시 수 = {peak}")
    assert 1 <= peak <= 4, f"최대 동시 수 {peak}"


def test_retry_3_times_with_backoff(monkeypatch, sleeps):
    calls = fake(monkeypatch, [resp(503)])
    with pytest.raises(httpx.HTTPStatusError):
        net.limited_get(URL)
    assert len(calls) == 4
    assert sleeps == [0.5, 1.0, 2.0]


@pytest.mark.parametrize("bad", [resp(429), resp(500), httpx.ConnectError("x"), httpx.ReadTimeout("x")])
def test_retryable_then_success(monkeypatch, sleeps, bad):
    calls = fake(monkeypatch, [bad, resp(200)])
    assert net.limited_get(URL).status_code == 200
    assert len(calls) == 2 and sleeps == [0.5]


def test_other_4xx_not_retried(monkeypatch, sleeps):
    calls = fake(monkeypatch, [resp(404)])
    with pytest.raises(httpx.HTTPStatusError):
        net.limited_get(URL)
    assert len(calls) == 1 and sleeps == []


def test_final_failure_keeps_original_exception(monkeypatch, sleeps):
    err = httpx.ConnectError("boom", request=httpx.Request("GET", URL))
    fake(monkeypatch, [err])
    with pytest.raises(httpx.ConnectError) as ei:
        net.limited_get(URL)
    assert ei.value is err and ei.value.request is not None


def test_headers_and_verify(monkeypatch):
    calls = fake(monkeypatch, [resp(200)])
    net.limited_get(URL, headers={"X-A": "1"}, timeout=7)
    kw = calls[0][1]
    assert kw["verify"] is providers._VERIFY and kw["timeout"] == 7
    assert kw["headers"]["User-Agent"] == net.UA and kw["headers"]["X-A"] == "1"
    net.limited_get(URL, headers={"user-agent": "mine"})
    assert calls[1][1]["headers"] == {"user-agent": "mine"}


def test_semaphore_released_while_sleeping(monkeypatch):
    fake(monkeypatch, [resp(503), resp(200)])
    held = []

    def sleep(_):  # 대기 중에 세마포어 4개를 모두 잡을 수 있어야 한다
        got = [net._SEM.acquire(blocking=False) for _ in range(4)]
        held.append(all(got))
        for g in got:
            if g:
                net._SEM.release()

    monkeypatch.setattr(net, "_sleep", sleep)
    net.limited_get(URL)
    assert held == [True]
