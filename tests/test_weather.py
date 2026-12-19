from datetime import datetime

from app import weather


def test_grid_matches_kma_reference_points():
    assert weather.grid(37.5665, 126.978) == (60, 127)   # 서울
    assert weather.grid(33.5, 126.53) == (53, 38)        # 제주


def test_region_of_point_codes():
    assert weather.region_of("11D20401") == "11D20000"
    assert weather.region_of("11B10101") == "11B00000"
    assert weather.region_of("21F20801") == "11F20000"   # 서해안 지점은 전남광주 광역에


def test_nearest_point_and_region():
    p = weather.nearest(37.75, 128.9)
    assert weather.region_of(p["code"]) == "11D20000"


def test_parse_land_picks_current_12h_slot_of_latest_issue():
    rows = "\n".join([
        "11D20501,202612190500,202612190000,A02,0,105,2,x,y,W,1,NW,-99,20,DB03,0,구름많음,=",
        "11D20501,202612191100,202612191200,A02,0,105,2,x,y,W,1,NW,6,30,DB04,0,흐림,=",
        "11D20501,202612191100,202612200000,A02,1,105,2,x,y,NE,1,E,-1,80,DB04,2,흐리고 비/눈,=",
    ])
    f = weather.parse_land(rows, datetime(2026, 12, 20, 3, 0))
    assert (f["prep"], f["prep_name"], f["tm_fc"]) == (2, "비/눈", "202612191100")
    f = weather.parse_land(rows, datetime(2026, 12, 19, 13, 0))
    assert f["prep"] == 0 and f["wf"] == "흐림"
