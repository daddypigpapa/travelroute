"""B안 16비트 고도 타일(/dem16): 크기, 단위, 바다 자르기, 경계 이음, 범위 밖 처리."""
import httpx
import numpy as np
import pytest

from app import dem
from tests.test_dem import env, png  # noqa: F401  (env는 픽스처)

N = dem.N16


def arr(body):
    return np.frombuffer(body, dtype="<u2").reshape(N, N)


def by_tile(monkeypatch, fn_for):
    """fn_for(z, x, y) -> fn(i, j) 로 타일마다 다른 PNG를 준다."""
    calls = []

    def get(url, **kw):
        z, x, y = (int(v) for v in url.rsplit(".", 1)[0].rsplit("/", 3)[-3:])
        calls.append((z, x, y))
        return httpx.Response(200, content=png(fn_for(z, x, y)), request=httpx.Request("GET", url))
    monkeypatch.setattr(dem.net, "limited_get", get)
    return calls


def inner_tile():
    """동·남·남동 이웃이 모두 한국 범위 안인 z11 타일."""
    have = dem._tileset(11)
    return next(t for t in sorted(have)
                if {(11, t[1] + 1, t[2]), (11, t[1], t[2] + 1), (11, t[1] + 1, t[2] + 1)} <= have)


def test_size_units_and_headers(env):
    c, _, fake = env
    fake.body = png(lambda i, j: 1234)
    z, x, y = inner_tile()
    r = c.get(f"/dem16/{z}/{x}/{y}")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/octet-stream"
    assert len(r.content) == N * N * 2
    a = arr(r.content)
    assert (a == 12340).all()   # 0.1m 단위
    assert r.headers["x-elev-min"] == r.headers["x-elev-max"] == "12340"


def test_sea_clipped_to_zero(env):
    c, _, fake = env
    fake.body = png(lambda i, j: -50 if i < 128 else 10)
    z, x, y = inner_tile()
    a = arr(c.get(f"/dem16/{z}/{x}/{y}").content)
    assert a[:, :128].max() == 0 and a[:, 128:256].min() == 100


def test_seam_uses_neighbor_first_row_col(env, monkeypatch):
    c, _, _ = env
    z, x, y = inner_tile()
    by_tile(monkeypatch, lambda tz, tx, ty: lambda i, j: (tx - x) * 1000 + (ty - y) * 100 + i + j)
    a = arr(c.get(f"/dem16/{z}/{x}/{y}").content)
    assert a[0, 255] == 2550 and a[0, 256] == 10000          # 동쪽 이웃 첫 열(i=0, j=0)
    assert a[255, 0] == 2550 and a[256, 0] == 1000           # 남쪽 이웃 첫 행
    assert a[256, 256] == 11000                              # 남동 이웃 (0,0)
    assert a[10, 256] == 10000 + 100                         # 동쪽 이웃 첫 열의 j=10: 1010m


def test_edge_replicated_outside_korea(env, monkeypatch):
    c, _, _ = env
    have = dem._tileset(11)
    z, x, y = next(t for t in sorted(have) if (11, t[1] + 1, t[2]) not in have)
    calls = by_tile(monkeypatch, lambda *t: lambda i, j: i)
    a = arr(c.get(f"/dem16/{z}/{x}/{y}").content)
    assert (a[:256, 256] == a[:256, 255]).all()
    assert (11, x + 1, y) not in calls   # 범위 밖 타일은 받지 않는다


def test_cached_in_db(env, monkeypatch):
    c, _, _ = env
    z, x, y = inner_tile()
    calls = by_tile(monkeypatch, lambda *t: lambda i, j: 5)
    r1 = c.get(f"/dem16/{z}/{x}/{y}").content
    n = len(calls)
    assert c.get(f"/dem16/{z}/{x}/{y}").content == r1
    assert len(calls) == n   # 두 번째는 raw16 표에서


def test_404_outside(env):
    c, calls, _ = env
    for path in ("/dem16/12/0/0", "/dem16/4/13/6", "/dem16/11/0/0"):
        assert c.get(path).status_code == 404
    assert calls == []


@pytest.mark.parametrize("z", [5, 8, 11])
def test_all_zoom_levels_ok(env, z):
    c, _, _ = env
    t = sorted(dem._tileset(z))[0]
    assert c.get(f"/dem16/{t[0]}/{t[1]}/{t[2]}").status_code == 200


def test_ranges_from_stored_tiles_only(env):
    c, calls, fake = env
    z, x, y = dem.korea_tiles(9, 9)[3]
    fake.body = png(lambda i, j: -5 if i < 10 else 300 + j)   # 바다는 0으로
    c.get(f"/dem/{z}/{x}/{y}.png")                            # 한 장만 저장
    n = len(calls)
    r = c.get("/dem16/ranges")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    assert r.json() == [[z, x, y, 0, 5550]]
    assert len(calls) == n                                    # 범위 계산은 외부에 묻지 않는다
    assert c.get("/dem16/ranges").json() == [[z, x, y, 0, 5550]]   # 두 번째는 표에서


def test_despike_removes_lakeside_ringing_keeps_islands_and_peaks():
    import numpy as np
    from app import dem
    m = np.full((40, 40), 10.0)
    m[10:14, 10:14] = -300          # 땅 사이 작은 호수 (원본이 물가에서 출렁인다)
    m[12, 14], m[11, 15] = 854, 600   # 물가 첨탑
    m[30, 30] = 1500                # 물 없는 곳의 높은 봉우리는 그대로
    out = dem.despike(m)
    assert out[12, 14] < 60 and out[11, 15] < 60 and out[30, 30] == 1500
    sea = np.full((40, 40), -1500.0)
    sea[18:21, 18:21] = 300; sea[19, 19] = 900   # 깊은 바다 한가운데 작은 섬(울릉도의 z5)
    assert dem.despike(sea)[19, 19] == 900
