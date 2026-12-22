"""외부(OSM·AWS 등)로 나가는 GET 호출을 프로세스 전체에서 동시 4개로 제한하고 재시도한다."""
import threading
import time

import httpx

from . import providers

UA = "travelroute-dashboard/0.1 (personal trip planner)"
_SEM = threading.BoundedSemaphore(6)   # 화면 요청 + 3D 미리 받기(main.py, 최대 3)
_sleep = time.sleep  # 테스트가 바꿔 끼운다


def _retryable(e: Exception) -> bool:
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        return code == 429 or code >= 500
    return isinstance(e, (httpx.ConnectError, httpx.TimeoutException))


def limited_get(url, *, headers=None, timeout=10, retries=3) -> httpx.Response:
    h = dict(headers or {})
    if not any(k.lower() == "user-agent" for k in h):
        h["User-Agent"] = UA
    for attempt in range(retries + 1):
        try:
            with _SEM:  # 시도 1회 동안만 쥔다. 대기 중에는 놓는다
                r = httpx.get(url, headers=h, timeout=timeout, verify=providers._VERIFY)
                r.raise_for_status()
                return r
        except (httpx.HTTPStatusError, httpx.ConnectError, httpx.TimeoutException) as e:
            if attempt == retries or not _retryable(e):
                raise
        _sleep(0.5 * 2 ** attempt)
