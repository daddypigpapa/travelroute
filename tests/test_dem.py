import io

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app import dem, net


def png(fn):
    """fn(i, j) -> 고도(m, 정수 이상) 로 256x256 terrarium PNG를 만든다."""
    im = Image.new("RGB", (256, 256))
    for j in range(256):
        for i in range(256):
            v = int((fn(i, j) + 32768) * 256)
            im.putpixel((i, j), (v >> 16, (v >> 8) & 255, v & 255))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(dem, "DEM_DB", tmp_path / "d.sqlite")
    dem._decode.cache_clear()
    calls = []

    def fake(url, **kw):
        calls.append(url)
        return httpx.Response(200, content=fake.body, request=httpx.Request("GET", url))
    fake.body = png(lambda i, j: 100)
    monkeypatch.setattr(net, "limited_get", fake)
    app = FastAPI()
    app.include_router(dem.router)
    return TestClient(app), calls, fake


def test_korea_tiles_count():
    assert len(dem.korea_tiles(11, 11)) == 1558
    assert len(dem.korea_tiles()) > 1558


def test_stored_tile_no_external_and_headers(env):
    c, calls, _ = env
    z, x, y = dem.korea_tiles(11, 11)[0]
    r1 = c.get(f"/dem/{z}/{x}/{y}.png")
    r2 = c.get(f"/dem/{z}/{x}/{y}.png")
    assert r1.status_code == r2.status_code == 200 and r1.content == r2.content
    assert len(calls) == 1   # 두 번째는 DB에서
    assert r1.headers["content-type"] == "image/png"
    assert r1.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_404_without_external(env):
    c, calls, _ = env
    assert c.get("/dem/12/0/0.png").status_code == 404
    assert c.get("/dem/11/0/0.png").status_code == 404
    assert c.get("/dem/5/0/0.png").status_code == 404
    assert calls == []


def test_fetch_failure_raises(env, monkeypatch):
    _, _, fake = env
    z, x, y = dem.korea_tiles(11, 11)[0]

    def boom(url, **kw):
        raise httpx.ConnectError("x", request=httpx.Request("GET", url))
    monkeypatch.setattr(net, "limited_get", boom)
    with pytest.raises(httpx.ConnectError):
        dem.get_png(z, x, y)


def test_elevation_decode_and_clip(env, monkeypatch):
    _, _, fake = env
    fake.body = png(lambda i, j: 1234)
    assert dem.elevation_at(128.6, 35.87) == pytest.approx(1234, abs=0.01)
    dem._decode.cache_clear()
    fake.body = png(lambda i, j: -50)
    monkeypatch.setattr(dem, "DEM_DB", dem.DEM_DB.with_name("e.sqlite"))
    assert dem.elevation_at(128.6, 35.87) == 0


def test_bilinear_across_tile_edge(env, monkeypatch):
    k = int(dem._xy(128.6, 35.87, 11)[0])
    bodies = {k: png(lambda i, j: 100), k + 1: png(lambda i, j: 200)}

    def get(url, **kw):
        x = int(url.rsplit("/", 2)[-2])
        return httpx.Response(200, content=bodies.get(x, bodies[k + 1]), request=httpx.Request("GET", url))
    monkeypatch.setattr(net, "limited_get", get)
    lng = (k + 1) / 2 ** 11 * 360 - 180   # 두 타일의 경계선: 양쪽 화소 중심의 한가운데
    assert dem.elevation_at(lng, 35.87) == pytest.approx(150, abs=0.01)
