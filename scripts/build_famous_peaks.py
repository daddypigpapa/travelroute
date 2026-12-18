"""명산 목록(app/static/famous_peaks.json)을 만든다. 한 번 돌려 결과 파일을 저장소에 둔다.

100대 명산: 산림청 2002년 10월 선정. 이름·높이·소재지는 위키백과 '대한민국 100대 명산 목록'
(https://ko.wikipedia.org/wiki/대한민국_100대_명산_목록, CC BY-SA)에서 옮겼다.
10대 명산: 월간산(http://san.chosun.com)이 꼽은 10곳(TOP10).
같은 이름: 백운산은 광양·포천만 남기고 "백운산(광양)"처럼 지역을 붙인다(정선 백운산은 뺀다). 통영 지리산(사량도)은 뺀다.

정상 좌표 잡는 법: 카카오 키워드 검색("소재지 이름")에서 분류가 산인 곳을 찾고, 그 근처 6km 안의 OSM 봉우리
(OpenFreeMap 벡터 타일 z12) 중 높이가 목록 높이와 ±30m 안인 가장 가까운 것에 붙인다. 없으면 같은 이름의
봉우리, 그것도 없으면 카카오 위치를 그대로 쓰고 how='kakao'로 표시한다.

    .venv/Scripts/python -m scripts.build_famous_peaks
"""
import json
import math
import sys
from pathlib import Path

import httpx

from app import labels, main, providers

# 카카오 검색이 정상에서 6km 넘게 떨어진 곳(건물 주소 등)을 준 산: OSM 정상 봉우리 좌표를 직접 둔다
OVERRIDE = {"금정산": (35.2802, 129.0506, "osm:금정산(고당봉)")}

TOP10 = ["지리산", "설악산", "북한산", "한라산", "소백산", "덕유산", "속리산", "태백산", "주왕산", "계룡산"]   # 월간산
# 번호 → 표시 이름(같은 이름 구분). EXCLUDE: 목록에서 뺄 번호(44 정선 백운산, 78 통영 지리산)
RENAME = {43: "백운산(광양)", 45: "백운산(포천)"}
EXCLUDE = {44, 78}

# 번호|이름|높이m|소재지 앞머리(같은 이름 구분·검색용)
LIST = """1|가리산|1050.9|홍천
2|가리왕산|1561.9|정선
3|가야산|1432.6|합천
4|가지산|1240.9|울주
5|감악산|674.9|파주
6|강천산|583.7|순창
7|계룡산|846.5|공주
8|계방산|1579.1|홍천
9|공작산|887.4|홍천
10|관악산|632.2|서울
11|구병산|876.3|보은
12|금산|704.9|남해
13|금수산|1015.8|제천
14|금오산|976.5|구미
15|금정산|800.8|부산
16|깃대봉|360.7|신안 홍도
17|남산|495.1|경주
18|내연산|711.3|포항
19|내장산|763.5|정읍
20|대둔산|878.9|완주
21|대암산|1312.6|양구
22|대야산|931|문경
23|덕숭산|495.2|예산
24|덕유산|1614.2|무주
25|덕항산|1072.9|삼척
26|도락산|965.3|단양
27|도봉산|740.2|서울
28|두륜산|700|해남
29|두타산|1357|동해
30|마니산|472.1|강화
31|마이산|687.4|진안
32|명성산|922|철원
33|명지산|1252.3|가평
34|모악산|795.2|김제
35|무등산|1186.8|광주
36|무학산|761.4|창원
37|미륵산|458.4|통영
38|민주지산|1241.7|영동
39|방장산|733.6|장성
40|방태산|1445.7|인제
41|백덕산|1350.1|평창
42|백암산|741.2|장성
43|백운산|1222.2|광양
44|백운산|883.5|정선
45|백운산|903|포천
46|변산|459|부안
47|북한산|835.6|서울
48|비슬산|1083.4|달성
49|삼악산|655.8|춘천
50|서대산|904.1|금산
51|선운산|334.7|고창
52|설악산|1708.1|속초
53|성인봉|986.5|울릉
54|소백산|1439.7|영주
55|소요산|587.5|동두천
56|속리산|1058.4|보은
57|신불산|1159.3|울주
58|연화산|524|고성
59|오대산|1565.4|평창
60|오봉산|777.9|춘천
61|용문산|1157.1|양평
62|용화산|877.8|화천
63|운문산|1195.1|청도
64|운악산|934.7|가평
65|운장산|1125.8|진안
66|월악산|1095.3|제천
67|월출산|810.7|영암
68|유명산|864|가평
69|응봉산|999.7|울진
70|장안산|1237.4|장수
71|재약산|1119.1|밀양
72|적상산|1030.6|무주
73|점봉산|1426|양양
74|조계산|887.3|순천
75|주왕산|722.1|청송
76|주흘산|1108.4|문경
77|지리산|1915.4|산청
78|지리산|399.3|통영 사량도
79|천관산|724.3|장흥
80|천마산|810.3|남양주
81|천성산|920.2|양산
82|천태산|715.2|영동
83|청량산|869.7|봉화
84|추월산|731.2|담양
85|축령산|887.1|남양주
86|치악산|1282|원주
87|칠갑산|559.7|청양
88|태백산|1566.7|태백
89|태화산|1027.5|영월
90|팔공산|1192.3|대구
91|팔봉산|328.2|홍천
92|팔영산|606.9|고흥
93|한라산|1947.3|제주
94|화악산|1468.3|가평
95|화왕산|757.7|창녕
96|황매산|1113.1|합천
97|황석산|1192.5|함양
98|황악산|1111.4|김천
99|황장산|1078.9|문경
100|희양산|996.4|문경"""


def kakao_mountain(name, where):
    r = httpx.get("https://dapi.kakao.com/v2/local/search/keyword.json", params={"query": f"{where} {name}", "size": 15},
                  headers=providers._kakao_headers(), timeout=10, verify=providers._VERIFY)
    r.raise_for_status()
    docs = r.json()["documents"]
    hit = [d for d in docs if d["place_name"] == name and "산" in d["category_name"]]
    hit = hit or [d for d in docs if d["place_name"].startswith(name) and "산" in d["category_name"]]
    hit = hit or [d for d in docs if d["place_name"].startswith(name)]
    return (float(hit[0]["y"]), float(hit[0]["x"]), hit[0]["address_name"]) if hit else None


def peaks_near(lat, lng, z=12):
    n = 2 ** z
    x0 = int((lng + 180) / 360 * n)
    y0 = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    out = []
    for x in range(x0 - 1, x0 + 2):
        for y in range(y0 - 1, y0 + 2):
            for d in labels.peaks_of(main.ofm_pbf(z, x, y), z, x, y):
                out.append(d)
    return out


def km(a, b):
    p = math.radians
    h = math.sin(p(b[0] - a[0]) / 2) ** 2 + math.cos(p(a[0])) * math.cos(p(b[0])) * math.sin(p(b[1] - a[1]) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def main_():
    rows, report = [], []
    for line in LIST.splitlines():
        no, name, h, where = line.split("|")
        h = float(h)
        if int(no) in EXCLUDE:
            continue
        if name in OVERRIDE:
            lat, lng, how = OVERRIDE[name]
            rows.append({"no": int(no), "n": name, "e": round(h), "lat": lat, "lng": lng, "top10": name in TOP10, "how": how})
            report.append(f"{no} {name} {h}: {how} (직접 지정)")
            continue
        k = kakao_mountain(name, where)
        if not k:
            report.append(f"{no} {name}: 카카오에서 못 찾음")
            continue
        lat, lng, addr = k
        near = [d for d in peaks_near(lat, lng) if km((lat, lng), (d["lat"], d["lng"])) < 6]
        ok = [d for d in near if d.get("e") is not None and abs(d["e"] - h) <= 30]
        same = [d for d in near if d["n"] == name]
        if ok:
            d = min(ok, key=lambda d: (abs(d["e"] - h) // 10, km((lat, lng), (d["lat"], d["lng"]))))
            how = f"osm:{d['n']}"
        elif same:
            d = same[0]
            how = f"osm-name:{d['n']}"
        else:
            d = {"lat": lat, "lng": lng}
            how = "kakao"
        rows.append({"no": int(no), "n": RENAME.get(int(no), name), "e": round(h), "lat": round(d["lat"], 5),
                     "lng": round(d["lng"], 5), "top10": name in TOP10, "how": how})
        report.append(f"{no} {name} {h}: {how} ({addr}, 카카오에서 {km((lat, lng), (d['lat'], d['lng'])):.1f}km)")
    out = Path(main.ROOT) / "app" / "static" / "famous_peaks.json"
    out.write_text(json.dumps({"source": "산림청 100대 명산(2002), 위키백과 '대한민국 100대 명산 목록'. "
                                         "10대 명산은 월간산(http://san.chosun.com)", "peaks": rows},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n".join(report))
    print(len(rows), "개 저장:", out, file=sys.stderr)


if __name__ == "__main__":
    main_()
