"""규칙 엔진. 외부 API는 providers로 주입받아 테스트에서 가짜로 바꿀 수 있다.

가정(MVP):
- 주유·식사·숙박에 쓰는 정차 시간은 일정 계산에 넣지 않는다.
- 주유하면 가득 채운다.
- 점수: 주유소는 가격 → 거리, 식당·숙소는 거리순(카카오 결과 순서).
"""
from datetime import datetime, timedelta


def _hm(s):
    h, m = map(int, s.split(":"))
    return h * 3600 + m * 60


def check_rules(rules):
    """화면에서 빈 숫자 칸은 0으로 온다. 0이면 아래 반복 계산이 끝나지 않는다."""
    v = rules["vehicle"]
    if v["tank_l"] <= 0 or v["km_per_l"] <= 0:
        raise ValueError("탱크와 연비는 0보다 커야 합니다")
    if not 0 <= rules["fuel"]["threshold_pct"] <= 90:
        raise ValueError("주유 기준 잔량은 0~90% 사이여야 합니다")
    if rules["lodging"]["daily_drive_h"] < 1:
        raise ValueError("하루 운전 상한은 1시간 이상이어야 합니다")


# ---------- 하루 단위 나누기 (숙소) ----------

def split_days(total_sec, daily_drive_h):
    """운전 시간을 하루 상한으로 자른다. [(시작초, 끝초), ...]"""
    limit = daily_drive_h * 3600
    days, start = [], 0.0
    while total_sec - start > limit:
        days.append((start, start + limit))
        start += limit
    days.append((start, total_sec))
    return days


# ---------- 주유 ----------

def fuel_stop_kms(total_km, tank_l, km_per_l, start_pct, threshold_pct):
    """잔량이 기준에 닿는 지점(km) 목록. 주유 후 가득 찬다고 가정."""
    stops, pos, fuel_l = [], 0.0, tank_l * start_pct / 100
    reserve = tank_l * threshold_pct / 100
    while True:
        reach = pos + (fuel_l - reserve) * km_per_l
        if reach >= total_km:
            return stops
        reach = max(reach, pos)
        stops.append(reach)
        pos, fuel_l = reach, tank_l


def pick_gas_station(route, limit_km, rules, gas_provider):
    """limit_km 전 search_window_km 구간에서 경로 근처 주유소 중 최저가."""
    f = rules["fuel"]
    start = max(0.0, limit_km - f["search_window_km"])
    radius_m = int(f["max_detour_km"] * 1000)
    step = max(f["max_detour_km"] * 1.5, 1.0)
    seen, cands = set(), []
    km = limit_km
    while km >= start:
        pt, at_km, _ = route.at_km(km)
        for s in gas_provider(pt, radius_m, rules["vehicle"]["fuel"]):
            if s["id"] in seen or s["dist_m"] > radius_m:
                continue
            if f.get("brands") and s["brand"] not in f["brands"]:
                continue
            seen.add(s["id"])
            cands.append({**s, "route_km": round(at_km, 1)})
        km -= step
    cands.sort(key=lambda s: (s["price"], s["dist_m"]))
    return cands


# ---------- 식사 ----------

def meal_points(days, depart, rules):
    """각 날의 운전 구간 안에 식사 시각이 들어가면 그 운전 누적초를 돌려준다."""
    out = []
    for i, (s, e) in enumerate(days):
        if i == 0:
            day_start = depart
        else:
            nd = depart.date() + timedelta(days=i)
            day_start = datetime.combine(nd, datetime.min.time()) + timedelta(
                seconds=_hm(rules["lodging"]["next_day_depart"]))
        for t in rules["meal"]["times"]:
            meal_at = datetime.combine(day_start.date(), datetime.min.time()) + timedelta(seconds=_hm(t))
            offset = (meal_at - day_start).total_seconds()
            if 0 <= offset <= e - s:
                out.append({"day": i + 1, "time": t, "drive_sec": s + offset,
                            "clock": meal_at.isoformat(timespec="minutes")})
    return out


# ---------- 전체 ----------

def plan(route, rules, depart, start_fuel_pct, gas_provider, place_provider):
    v, f, m, l = rules["vehicle"], rules["fuel"], rules["meal"], rules["lodging"]
    top = rules.get("top_n", 5)
    days = split_days(route.total_sec, l["daily_drive_h"])

    fuel = []
    stops = fuel_stop_kms(route.total_km, v["tank_l"], v["km_per_l"],
                          start_fuel_pct, f["threshold_pct"])
    # 주유가 필요 없으면 도착 전 구간의 후보를 참고용으로 보여준다
    for lim in stops or [route.total_km]:
        cands = pick_gas_station(route, lim, rules, gas_provider)
        fuel.append({"limit_km": round(lim, 1), "needed": bool(stops), "candidates": cands[:top]})

    meals = []
    for mp in meal_points(days, depart, rules):
        pt, km, _ = route.at_sec(mp["drive_sec"])
        cands = place_provider(pt, int(m["radius_km"] * 1000), "FD6", m.get("query", ""))
        meals.append({**mp, "point": pt, "route_km": round(km, 1), "candidates": cands[:top]})

    lodging = []
    for i, (_, end) in enumerate(days[:-1]):
        pt, km, _ = route.at_sec(end)
        cands = place_provider(pt, int(l["radius_km"] * 1000), "AD5", l.get("query", ""))
        lodging.append({"night": i + 1, "point": pt, "route_km": round(km, 1),
                        "candidates": cands[:top]})

    return {
        "summary": {"km": round(route.total_km, 1), "drive_min": round(route.total_sec / 60),
                    "days": len(days)},
        "fuel": fuel, "meals": meals, "lodging": lodging,
        "path": route.points,
    }
