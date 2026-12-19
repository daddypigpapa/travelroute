"""한국도로공사 휴게소 현황 CSV(휴게소명·노선·유형)에 도로공사 위치(좌표)와 카카오 장소 ID·URL을 붙여 app/static/restareas.json을 만든다.

좌표는 한국도로공사 공공데이터(data.ex.co.kr 휴게소 위치정보, 키 koreaex_open_key)에서 받는다.
카카오 로컬 API 결과는 장소 ID·URL만 저장할 수 있으므로(좌표·주소·이름은 저장 불가, 카카오 데브톡 답변 2026-10) 링크용 ID·URL만 남긴다.

사용: python scripts/build_restareas.py data/restarea/restarea.csv
휴게소명 '강릉(인천)' → 카카오 '강릉휴게소' 결과 중 분류에 '휴게소'가 있고 이름에 '인천'(방향)이 든 곳.
찾지 못한 곳은 목록만 출력한다(요청 URL·키는 출력하지 않는다).
"""
import csv, io, json, re, sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import providers  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "app" / "static" / "restareas.json"


def search(q):
    r = httpx.get("https://dapi.kakao.com/v2/local/search/keyword.json", params={"query": q, "size": 15},
                  headers=providers._kakao_headers(), timeout=10, verify=providers._VERIFY)
    r.raise_for_status()
    return [d for d in r.json()["documents"] if "휴게소" in d["category_name"] or "휴게소" in d["place_name"]]


def find(name, route):
    m = re.match(r"(.+?)\((.+)\)$", name)
    base, way = (m.group(1), m.group(2)) if m else (name, "")
    for q in ([f"{base}휴게소 {way}방향", f"{base}휴게소"] if way else [f"{base}휴게소"]):
        docs = search(q)
        if way:
            hit = [d for d in docs if base in d["place_name"] and way in d["place_name"]]
        else:
            hit = [d for d in docs if base in d["place_name"]]
        hit = [d for d in hit if not re.search(r"주유소|충전|약국|카페|스타벅스|편의점|CU|GS25|버거|정류장", d["place_name"])]
        if hit:
            return hit[0]
    # 방향 이름이 카카오에 없으면(서부산(순천)·외동(영덕) 등) 같은 이름의 고속도로휴게소 중 첫 곳
    hit = [d for d in search(f"{base}휴게소") if base in d["place_name"] and d["category_name"].endswith("고속도로휴게소")]
    return hit[0] if hit else None


def ex_locations():
    """한국도로공사 공공데이터(data.ex.co.kr) 휴게소 위치: [{unitName, routeName, xValue(경도), yValue(위도), ...}].
    키는 key.env의 koreaex_open_key. 브라우저 같은 User-Agent가 없으면 'Request Blocked'(400)로 막힌다. 키·주소는 출력하지 않는다"""
    k = providers.merged_keys(Path.home() / "claude" / "key.env", Path(__file__).resolve().parents[2] / "key.env",
                              Path(__file__).resolve().parents[1] / "key.env", only={"koreaex_open_key"}).get("koreaex_open_key")
    if not k:
        raise SystemExit("key.env에 koreaex_open_key가 없습니다")
    out, page = [], 1
    while True:
        r = httpx.get("https://data.ex.co.kr/openapi/locationinfo/locationinfoRest",
                      params={"key": k, "type": "json", "numOfRows": 99, "pageNo": page},
                      headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        r.raise_for_status()
        j = r.json()
        out += j.get("list") or []
        if page >= int(j.get("pageSize") or 1) or not j.get("list"):
            return out
        page += 1


def main(path):
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8-sig") if raw[:3] == b"\xef\xbb\xbf" else raw.decode("cp949")
    rows = list(csv.DictReader(io.StringIO(text)))
    ex = {re.sub(r"휴게소$", "", d["unitName"].strip()): d for d in ex_locations()}
    out, miss, nokakao = [], [], []
    for r in rows:
        name = r["휴게소명"].strip()
        loc = ex.get(name)
        if not loc:
            miss.append(name)
            continue
        d = find(name, r["노선명"].strip())   # 카카오 장소 ID·URL(저장 허용 항목)만 쓴다. 좌표·이름은 버린다
        if not d:
            nokakao.append(name)
        out.append({"name": name, "route": r["노선명"].strip(), "type": r["유형"].strip(),
                    "lat": round(float(loc["yValue"]), 6), "lng": round(float(loc["xValue"]), 6),
                    "id": d["id"] if d else "", "url": d["place_url"] if d else ""})
    OUT.write_text(json.dumps({"source": "한국도로공사_휴게소 현황(공공데이터포털 15164198) + 위치: 한국도로공사 공공데이터포털(data.ex.co.kr) 휴게소 위치정보"
                               " + 카카오 장소 ID·URL(링크용, 저장 허용 항목)", "items": out},
                              ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(out)}/{len(rows)}곳 좌표(도로공사), 도로공사 위치에 없음 {len(miss)}: {miss}, 카카오 링크 없음 {len(nokakao)}: {nokakao}")


if __name__ == "__main__":
    main(sys.argv[1])
