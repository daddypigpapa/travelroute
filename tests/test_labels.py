"""3D 지명: 벡터 타일 해독과 /labels·/base 경로. 외부 요청은 가짜로 바꾼다."""
import io
import json

import httpx
from PIL import Image
from fastapi.testclient import TestClient

from app import labels, main, net


# --- 아주 작은 protobuf 인코더(테스트용 벡터 타일을 만든다) ---
def _v(n):
    out = bytearray()
    while True:
        b = n & 0x7F; n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b); return bytes(out)


def _f(num, typ, payload):
    if typ == 0:
        return _v(num << 3) + _v(payload)
    return _v(num << 3 | 2) + _v(len(payload)) + payload


def _packed(nums):
    return b"".join(_v(n) for n in nums)


def _zz(n):
    return (n << 1) ^ (n >> 31)


def _layer(name, keys, vals, feats, extent=4096):
    b = _f(15, 0, 2) + _f(1, 2, name.encode())
    for tags, gtype, x, y in feats:
        geom = [9, _zz(x), _zz(y)] if gtype == 1 else [9, 0, 0, 10, 2, 2, 2]   # 점 / 선
        b += _f(2, 2, _f(2, 2, _packed(tags)) + _f(3, 0, gtype) + _f(4, 2, _packed(geom)))
    for k in keys:
        b += _f(3, 2, k.encode())
    for v in vals:
        b += _f(4, 2, _f(1, 2, v.encode()) if isinstance(v, str) else _f(5, 0, v))
    return _f(3, 2, b + _f(5, 0, extent))


def sample_tile():
    keys = ["name", "name:ko", "class", "rank", "ele"]
    place = _layer("place", keys, ["Gangneung", "강릉시", "city", 7, "village", "향호리", 13],
                   [([0, 0, 1, 1, 2, 2, 3, 3], 1, 2048, 1024),      # 강릉시 (한글 이름 우선)
                    ([1, 5, 2, 4, 3, 6], 1, 100, 100),               # 향호리
                    ([1, 5, 2, 4, 3, 6], 1, 5000, 100),              # 타일 밖 여백: 버린다
                    ([1, 1, 2, 2], 2, 0, 0)])                        # 선: 버린다
    peak = _layer("mountain_peak", ["name", "ele"], ["천마봉", 120], [([0, 0, 1, 1], 1, 1024, 3072)])
    other = _layer("building", [], [], [([], 1, 1, 1)])
    return place + peak + other


def test_decode_points_korean_names_priority():
    out = labels.labels_of(sample_tile(), 12, 3511, 1579)
    assert [d["n"] for d in out] == ["강릉시", "향호리", "천마봉"]   # 도시 → 마을 → 봉우리 순
    assert out[0]["k"] == "city" and out[0]["r"] == 7
    assert out[2]["e"] == 120 and out[2]["k"] == "peak"
    n = 2 ** 12   # 강릉시는 타일 가운데 x, 위에서 1/4
    assert abs(out[0]["lng"] - ((3511 + 0.5) / n * 360 - 180)) < 1e-5


def test_label_and_base_routes_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "TILE_DIR", tmp_path)
    calls = []
    monkeypatch.setattr(labels, "fetch_pbf", lambda z, x, y: calls.append((z, x, y)) or sample_tile())
    c = TestClient(main.app)
    r = c.get("/labels/12/3511/1579.json")
    assert r.status_code == 200 and json.loads(r.content)[0]["n"] == "강릉시"
    c.get("/labels/12/3511/1579.json")
    assert calls == [(12, 3511, 1579)]                    # 두 번째는 디스크에서
    assert c.get("/labels/15/0/0.json").status_code == 404  # 벡터 타일은 z14까지

    r = c.get("/base/12/3511/1579.png")   # 바탕은 한 단계 거친 벡터 타일(z11)에서 서버가 그린다
    assert r.status_code == 200 and Image.open(io.BytesIO(r.content)).size == (256, 256)
    assert calls[-1] == (11, 3511 >> 1, 1579 >> 1)


def test_basemap_water_with_island_hole():
    # 물 면(바깥 고리) 안의 섬(구멍)은 땅 색으로 남는다. 바탕 z12 = 벡터 z11의 왼쪽 위 1/4
    sq = lambda a, b, cw: [9, _zz(a), _zz(a), 26] + ([_zz(b - a), 0, 0, _zz(b - a), _zz(a - b), 0] if cw else
                                                      [0, _zz(b - a), _zz(b - a), 0, 0, _zz(a - b)]) + [15]
    # 바깥 정사각형은 (0, 2048)에서 끝난다. 섬은 (800, 800)~(1248, 1248) = 바탕 화소 100~156
    geom = sq(0, 2048, True) + [9, _zz(800), _zz(800 - 2048), 26, 0, _zz(448), _zz(448), 0, 0, _zz(-448), 15]
    feat = _f(2, 2, _f(3, 0, 3) + _f(4, 2, _packed(geom)))
    pbf = _f(3, 2, _f(15, 0, 2) + _f(1, 2, b"water") + feat + _f(5, 0, 4096))
    from app import basemap
    img = Image.open(io.BytesIO(basemap.render(12, 0, 0, lambda z, x, y: pbf))).convert("RGB")
    assert img.getpixel((40, 40)) == (0xaa, 0xd3, 0xdf)          # 물
    assert img.getpixel((128, 128)) == (0xf2, 0xef, 0xe9)   # 섬(구멍): 바탕색
