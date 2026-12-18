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


def test_admin_and_road_kinds_by_name():
    assert labels.admin_of("town", "현풍읍") == "em" and labels.admin_of("town", "개진면") == "em"
    assert labels.admin_of("village", "향호리") == "ri" and labels.admin_of("village", "신암동") == "dong"
    assert labels.admin_of("borough", "중구") == "gu" and labels.admin_of("suburb", "수성구") == "gu"
    assert labels.admin_of("quarter", "동인동1가") == "dong" and labels.admin_of("city", "강릉시") is None
    assert [labels.road_of(n) for n in ("중앙대로", "동성로", "대봉로47길", "금호분기점")] == ["daero", "ro", "gil", None]


def test_metro_flags_ask_only_inside_metro_boxes_and_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(labels, "REGION_DB", tmp_path / "region.sqlite")
    asked = []
    def fake(lat, lng):
        asked.append((lat, lng))
        return "대구광역시" if lng < 128.47 else "경상북도"
    monkeypatch.setattr(labels, "region_lookup", fake)
    pts = [(35.6900, 128.4500), (35.7000, 128.4800), (37.8000, 128.9000)]   # 달성, 경북(범위 안), 강릉(범위 밖)
    assert labels.metro_flags(pts) == [True, False, False]
    assert len(asked) == 2                       # 범위 밖(강릉)은 묻지 않는다
    assert labels.metro_flags(pts) == [True, False, False]
    assert len(asked) == 2                       # 두 번째는 디스크 캐시
    def fail(lat, lng):
        raise labels.providers.MissingKey("kakao_rest_api")
    monkeypatch.setattr(labels, "region_lookup", fail)
    assert labels.metro_flags([(35.80, 128.55)]) == [False]   # 키가 없으면 도로 본다


def test_road_names_one_point_per_name(monkeypatch, tmp_path):
    monkeypatch.setattr(labels, "REGION_DB", tmp_path / "region.sqlite")
    keys = ["name:ko", "class"]
    roads = _layer("transportation_name", keys, ["중앙대로", "minor", "금호분기점"],
                   [([0, 0, 1, 1], 2, 0, 0), ([0, 0, 1, 1], 2, 0, 0), ([0, 2, 1, 1], 2, 0, 0)])
    out = labels.labels_of(roads, 14, 13954, 6467)
    assert [(d["n"], d["k"], d["w"]) for d in out] == [("중앙대로", "road", "daero")]


def test_mountain_names_and_saddle_summits(monkeypatch):
    assert labels.is_mountain("peak", "선자령") and labels.is_mountain("saddle", "선자령")
    assert not labels.is_mountain("peak", "삼각점") and not labels.is_mountain("peak", "1429봉")
    assert not labels.is_mountain("saddle", "하뱃재") and not labels.is_mountain("peak", "백두대간선자령비석")
    from app import dem
    # 꼭대기: 둘레가 모두 낮다 / 고개: 둘레 한쪽이 더 높다
    monkeypatch.setattr(dem, "elevation_at", lambda lng, lat: 1000 - 1e5 * ((lng - 128.0) ** 2 + (lat - 37.0) ** 2))
    assert labels.is_summit(37.0, 128.0)
    monkeypatch.setattr(dem, "elevation_at", lambda lng, lat: 1000 + 1e5 * (lat - 37.0) ** 2 - 1e5 * (lng - 128.0) ** 2)
    assert not labels.is_summit(37.0, 128.0)


def test_peaks_near_radius_height_order_and_route(monkeypatch):
    # 타일 하나에 봉우리 셋: 가운데 높은 산, 가운데 낮은 산(같은 자리의 비석은 빠진다), 멀리 있는 더 높은 산
    keys = ["name:ko", "class", "ele"]
    def tile(z, x, y):
        return _layer("mountain_peak", keys, ["높은산", "peak", 1200, "낮은산", 800, "먼산", 1900, "높은산비석"],
                      [([0, 0, 1, 1, 2, 2], 1, 2048, 2048), ([0, 3, 1, 1, 2, 4], 1, 2348, 2048),
                       ([0, 5, 1, 1, 2, 6], 1, 4090, 10), ([0, 7, 1, 1, 2, 2], 1, 2049, 2048)])
    lat, lng = labels._lnglat(12, 3511, 1579, 0.5, 0.5)
    got = labels.peaks_near(lat, lng, 5, 10, tile)
    assert [d["n"] for d in got] == ["높은산", "낮은산"] and got[0]["e"] == 1200 and got[0]["d"] < 0.01
    monkeypatch.setattr(main, "ofm_pbf", tile)
    main._peaks_near.cache_clear()
    c = TestClient(main.app)
    assert [d["n"] for d in c.get("/peaks/near", params={"lat": lat, "lng": lng, "r": 5, "n": 1}).json()] == ["높은산"]
    assert c.get("/peaks/near", params={"lat": lat, "lng": lng, "r": 80}).status_code == 400


def test_famous_peaks_file():
    peaks = json.loads((main.ROOT / "app" / "static" / "famous_peaks.json").read_text(encoding="utf-8"))["peaks"]
    names = [p["n"] for p in peaks]
    assert len(peaks) == 98 and len(set(names)) == 98            # 같은 이름이 남지 않는다
    assert sorted(p["n"] for p in peaks if p["top10"]) == sorted(
        ["지리산", "설악산", "북한산", "한라산", "소백산", "덕유산", "속리산", "태백산", "주왕산", "계룡산"])
    assert "백운산(광양)" in names and "백운산(포천)" in names and "백운산" not in names
    assert next(p for p in peaks if p["n"] == "지리산")["e"] == 1915   # 통영 지리산은 빠졌다
