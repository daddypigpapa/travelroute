"""경로를 일정 간격으로 다시 나누고 고도 프로필을 만든다."""
import math

from . import dem
from .geo import haversine_km


def resample(path, step_m=60):
    """[[경도, 위도]...] -> [(경도, 위도, 누적거리m)...]. 원래 꼭짓점 유지, 점 간 거리 <= step_m.
    직전 점과 같은 좌표(거리 0)는 버린다."""
    out = []
    cum = 0.0
    for lng, lat in path:
        if not out:
            out.append((lng, lat, 0.0))
            continue
        plng, plat, _ = out[-1]
        if (lng, lat) == (plng, plat):
            continue
        seg = haversine_km((plng, plat), (lng, lat)) * 1000
        # 마지막 꼭짓점의 누적거리는 이전 꼭짓점 기준으로 계산해야 오차가 쌓이지 않는다
        n = max(1, math.ceil(seg / step_m))
        base = cum
        for k in range(1, n):
            t = k / n
            out.append((plng + (lng - plng) * t, plat + (lat - plat) * t, base + seg * t))
        cum = base + seg
        out.append((lng, lat, cum))
    return out


def profile(path, step_m=60):
    # 소수 6자리(약 0.1m)로 반올림: 17자리 부동소수가 응답을 수백 KB 키우는 것을 막는다
    pts = [(round(x, 6), round(y, 6), d) for x, y, d in resample(path, step_m)]
    return {
        "step_m": step_m,
        "dist_m": [int(round(d)) for _, _, d in pts],
        "elev_m": [round(float(dem.elevation_at(x, y)), 1) for x, y, _ in pts],
        "path": [[x, y] for x, y, _ in pts],
    }
