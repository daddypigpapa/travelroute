import time

from fastapi.testclient import TestClient

from app import main


def test_prefetch_tiles_levels_shrink_and_cap():
    tiles = main.prefetch_tiles(36.4, 128.9, 20, 11.3)
    levels = sorted({t[0] for t in tiles})
    assert levels == [10, 11, 12, 13, 14] and len(tiles) <= main.PREFETCH_MAX
    fx, fy = main._tile_xy(36.4, 128.9, 14)
    deep = [t for t in tiles if t[0] == 14]
    assert deep and all(abs(x + 0.5 - fx) < 4 and abs(y + 0.5 - fy) < 4 for _, x, y in deep)   # 깊은 단계는 중심 가까이만
    assert len(tiles) == len(set(tiles))
    assert max(t[0] for t in main.prefetch_tiles(36.4, 128.9, 5, 13.5)) == 14   # 벡터 타일은 z14가 끝


def test_prefetch_route_fetches_missing_once(tmp_path, monkeypatch):
    got = []
    monkeypatch.setattr(main, "TILE_DIR", tmp_path)
    monkeypatch.setattr(main.labels, "fetch_pbf", lambda z, x, y: got.append((z, x, y)) or b"pbf")
    c = TestClient(main.app)
    r = c.get("/prefetch", params={"lat": 36.4, "lng": 128.9, "r": 10, "zoom": 12}).json()
    assert r["queued"] == r["tiles"] > 0
    for _ in range(100):
        if len(got) == r["tiles"]:
            break
        time.sleep(0.05)
    assert sorted(got) == sorted(main.prefetch_tiles(36.4, 128.9, 10, 12))
    time.sleep(0.1)
    assert c.get("/prefetch", params={"lat": 36.4, "lng": 128.9, "r": 10, "zoom": 12}).json()["queued"] == 0   # 이미 받음
    assert c.get("/prefetch", params={"lat": 50, "lng": 128.9, "r": 10, "zoom": 12}).status_code == 400


def test_prefetch_deep_levels_follow_focus():
    focus = (36.10, 128.10)
    tiles = main.prefetch_tiles(36.2, 128.1, 56, 10.5, focus)
    assert max(t[0] for t in tiles) == 14 and len(tiles) <= main.PREFETCH_MAX
    fx, fy = main._tile_xy(*focus, 14)
    deep = [t for t in tiles if t[0] == 14]
    assert deep and all(abs(x + 0.5 - fx) < 6 and abs(y + 0.5 - fy) < 6 for _, x, y in deep)   # 커서 아래 둘레
    cx, cy = main._tile_xy(36.2, 128.1, 9)
    assert any(abs(x - cx) < 2 and abs(y - cy) < 2 for z, x, y in tiles if z == 9)                  # 얕은 단계는 화면 중심
