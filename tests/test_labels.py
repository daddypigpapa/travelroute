"""3D 지명: 벡터 타일 해독과 /labels·/base 경로. 외부 요청은 가짜로 바꾼다."""
import io
import json
from pathlib import Path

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
    # 도·시·구 이름(강릉시)은 admin.json이 따로 맡아 빠진다. 마을 → 봉우리 순
    assert [d["n"] for d in out] == ["향호리", "천마봉"]
    assert out[1]["e"] == 120 and out[1]["k"] == "peak"
    n = 2 ** 12   # 천마봉은 타일 왼쪽 1/4, 위에서 3/4
    assert abs(out[1]["lng"] - ((3511 + 0.25) / n * 360 - 180)) < 1e-5


def test_labels_outside_south_korea_are_dropped(monkeypatch):
    # 경계 자료가 있으면 남한 밖 점은 빠진다(이웃 나라는 admin.json 고정 지명만)
    from app import localtiles
    monkeypatch.setattr(localtiles, "POLY", main.localtiles.POLY)
    if not (localtiles.POLY and localtiles.POLY.exists()):
        import pytest
        pytest.skip("남한 경계 파일 없음")
    monkeypatch.setattr(localtiles, "inside", lambda lng, lat: False)
    monkeypatch.setattr(localtiles, "covers", lambda z, x, y: False)
    assert labels.labels_of(sample_tile(), 12, 3511, 1579) == []


def test_label_and_base_routes_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "TILE_DIR", tmp_path)
    calls = []
    monkeypatch.setattr(labels, "fetch_pbf", lambda z, x, y: calls.append((z, x, y)) or sample_tile())
    c = TestClient(main.app)
    r = c.get("/labels/12/3511/1579.json")
    assert r.status_code == 200 and json.loads(r.content)[0]["n"] == "향호리"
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


def test_road_names_one_point_per_name(monkeypatch, tmp_path):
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
    assert c.get("/peaks/near", params={"lat": lat, "lng": lng, "r": 81}).status_code == 400


def test_famous_peaks_file():
    peaks = json.loads((main.ROOT / "app" / "static" / "famous_peaks.json").read_text(encoding="utf-8"))["peaks"]
    names = [p["n"] for p in peaks]
    assert len(peaks) == 98 and len(set(names)) == 98            # 같은 이름이 남지 않는다
    assert sorted(p["n"] for p in peaks if p["top10"]) == sorted(
        ["지리산", "설악산", "북한산", "한라산", "소백산", "덕유산", "속리산", "태백산", "주왕산", "계룡산"])
    assert "백운산(광양)" in names and "백운산(포천)" in names and "백운산" not in names
    assert next(p for p in peaks if p["n"] == "지리산")["e"] == 1915   # 통영 지리산은 빠졌다


def test_admin_list_matches_rules():
    # 행정구역 목록(scripts/build_admin.py): 시도 16(전남광주 통합), 경기도에서 줌 8에 보이는 시는 7곳뿐, 이웃 나라 고정 지명
    items = json.loads((Path(main.__file__).parent / "static" / "admin.json").read_text(encoding="utf-8"))["items"]
    by = lambda t: [d for d in items if d["t"] == t]
    assert len(by("sido")) == 16 and {"서울", "부산", "대구", "제주"} == {d["s"] for d in by("sido") if d.get("z6")}
    gg8 = {d["n"] for d in by("si") if d["sido"] == "경기도" and d.get("z8")}
    assert gg8 == {"성남시", "수원시", "파주시", "안산시", "화성시", "이천시", "의정부시"}
    assert {d["n"] for d in items if d["t"] in ("nk", "nkc", "jp", "dokdo")} == {"북한", "평양시", "개성시", "해주시", "대마도", "후쿠오카", "독도"}
    assert any(d["n"] == "기장군" and d.get("m") for d in by("gun"))          # 광역시의 군
    assert any(d["n"] == "장안구" and d["si"] == "수원시" for d in by("hgu"))  # 시의 행정구
    assert len({(d["t"], d["sido"], d["n"], d.get("si")) for d in items if "sido" in d}) == len([d for d in items if "sido" in d])


def test_basemap_draws_national_border_but_not_admin_boundaries():
    # 바탕에는 국경·휴전선(admin_level 2)만 긋고, 시도 경계(4)는 긋지 않는다(행정구역 경계는 나중에 따로 켜는 층)
    from app import basemap
    line = [9, _zz(0), _zz(1024), 10, _zz(2048), 0]   # 벡터 (0,1024)~(2048,1024) = 바탕 화소 y 128 가로줄
    def tile(level):
        feat = _f(2, 2, _f(2, 2, _packed([0, 0])) + _f(3, 0, 2) + _f(4, 2, _packed(line)))
        return _f(3, 2, _f(15, 0, 2) + _f(1, 2, b"boundary") + feat + _f(3, 2, b"admin_level")
                  + _f(4, 2, _f(5, 0, level)) + _f(5, 0, 4096))
    def px(lv):
        basemap._cache.clear()   # 해독 결과 캐시(같은 타일 주소)
        return Image.open(io.BytesIO(basemap.render(12, 0, 0, lambda z, x, y: tile(lv)))).convert("RGB").getpixel((128, 128))
    assert px(2) != (0xf2, 0xef, 0xe9)   # 국경: 선이 있다
    assert px(4) == (0xf2, 0xef, 0xe9)   # 시도 경계: 바탕색 그대로


def test_road_levels_follow_national_network_steps():
    # 국가도로망 단계(2D 줌): 6 핵심 고속국도, 8 고속국도(지선 제외·순환선 포함), 10 일반국도 1~7호선
    from app import basemap
    ex = lambda ref, **k: {"class": "motorway", "route_1_network": "KR:expressway", "route_1_ref": ref, **k}
    assert basemap.road_level(ex("1")) == 6 and basemap.road_level(ex("55")) == 6
    assert basemap.road_level(ex("45")) == 7 and basemap.road_level(ex("12")) == 7
    assert basemap.road_level(ex("35")) == 8 and basemap.road_level(ex("100")) == 8
    assert basemap.road_level(ex("16")) is None and basemap.road_level(ex("151")) is None   # 울산선·서천공주선은 10부터 선 층에서
    assert basemap.road_level({"class": "motorway", "ref": "25", "name": "호남고속도로"}) == 6   # 노선 관계 없는 고속도로
    assert basemap.road_level({"class": "motorway", "ref": "25", "name": "서대전IC"}) is None     # 나들목 출구 번호
    nat = lambda ref: {"class": "trunk", "route_1_network": "KR:national", "route_1_ref": ref}
    assert basemap.road_level(nat("4")) == 10 and basemap.road_level(nat("31")) is None
    assert basemap.road_level({"class": "trunk", "route_1_network": "KR:local", "route_1_ref": "7"}) is None   # 국지도 7
    levels = {lv for lv, _, _ in basemap._national()}
    assert levels == {6, 7, 8, 10}
