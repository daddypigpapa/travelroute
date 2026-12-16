"""경로 좌표 계산. 경로 = 좌표 목록 + 누적 거리(km) + 누적 시간(초)."""
import math
from bisect import bisect_left
from dataclasses import dataclass

from pyproj import Transformer

# 오피넷은 KATEC 좌표를 쓴다.
_KATEC = ("+proj=tmerc +lat_0=38 +lon_0=128 +k=0.9999 +x_0=400000 +y_0=600000 "
          "+ellps=bessel +units=m +towgs84=-115.80,474.99,674.11,1.16,-2.31,-1.63,6.43")
_to_katec = Transformer.from_crs("EPSG:4326", _KATEC, always_xy=True)
_from_katec = Transformer.from_crs(_KATEC, "EPSG:4326", always_xy=True)


def to_katec(lng, lat):
    return _to_katec.transform(lng, lat)


def from_katec(x, y):
    return _from_katec.transform(x, y)


def haversine_km(a, b):
    lng1, lat1, lng2, lat2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2)
    return 6371.0 * 2 * math.asin(math.sqrt(h))


@dataclass
class Route:
    points: list   # [(lng, lat)]
    cum_km: list
    cum_sec: list

    @property
    def total_km(self):
        return self.cum_km[-1]

    @property
    def total_sec(self):
        return self.cum_sec[-1]

    def _interp(self, cum, value):
        i = bisect_left(cum, value)
        if i <= 0:
            return 0, 0.0
        if i >= len(cum):
            return len(cum) - 1, 0.0
        span = cum[i] - cum[i - 1]
        return i, (value - cum[i - 1]) / span if span else 0.0

    def _at(self, cum, value):
        i, t = self._interp(cum, value)
        if t == 0.0:
            return self.points[i], self.cum_km[i], self.cum_sec[i]
        (x0, y0), (x1, y1) = self.points[i - 1], self.points[i]
        lerp = lambda a, b: a + (b - a) * t
        return ((lerp(x0, x1), lerp(y0, y1)),
                lerp(self.cum_km[i - 1], self.cum_km[i]),
                lerp(self.cum_sec[i - 1], self.cum_sec[i]))

    def at_km(self, km):
        """(좌표, km, 초)"""
        return self._at(self.cum_km, km)

    def at_sec(self, sec):
        return self._at(self.cum_sec, sec)


def route_from_kakao(data):
    """카카오모빌리티 길찾기 응답 → Route. 도로 구간의 시간을 구간 내 거리 비율로 나눈다."""
    r = data["routes"][0]
    if r.get("result_code", 0) != 0:
        raise ValueError(f"경로 탐색 실패: {r.get('result_msg')}")
    points, cum_km, cum_sec = [], [], []
    km = sec = 0.0
    for section in r["sections"]:
        for road in section["roads"]:
            v = road["vertexes"]
            pts = list(zip(v[0::2], v[1::2]))
            seg = [haversine_km(pts[j - 1], pts[j]) for j in range(1, len(pts))]
            seg_total = sum(seg) or 1.0
            if not points:
                points.append(pts[0]); cum_km.append(0.0); cum_sec.append(0.0)
            for p, d in zip(pts[1:], seg):
                km += d
                sec += road["duration"] * d / seg_total
                points.append(p); cum_km.append(km); cum_sec.append(sec)
    return Route(points, cum_km, cum_sec)
