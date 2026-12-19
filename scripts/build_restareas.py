"""한국도로공사 휴게소 현황 CSV(휴게소명·노선·유형, 좌표 없음)에 카카오 장소 ID·URL을 붙여 app/static/restareas.json을 만든다.

카카오 로컬 API 결과는 장소 ID·URL만 저장할 수 있다(좌표·주소·이름은 저장 불가, 카카오 데브톡 답변 2026-10).
그래서 좌표는 넣지 않는다. 화면에서는 보이는 범위의 휴게소를 카카오에서 실시간으로 받아 ID로 이 목록과 맞춘다.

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


def main(path):
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8-sig") if raw[:3] == b"\xef\xbb\xbf" else raw.decode("cp949")
    rows = list(csv.DictReader(io.StringIO(text)))
    out, miss = [], []
    for r in rows:
        d = find(r["휴게소명"].strip(), r["노선명"].strip())
        if not d:
            miss.append(r["휴게소명"])
            continue
        out.append({"name": r["휴게소명"].strip(), "route": r["노선명"].strip(), "type": r["유형"].strip(),
                    "id": d["id"], "url": d["place_url"]})
    OUT.write_text(json.dumps({"source": "한국도로공사_휴게소 현황(공공데이터포털 15164198) + 카카오 장소 ID·URL(저장 허용 항목). 좌표는 저장하지 않는다",
                               "items": out}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(out)}/{len(rows)}곳 좌표, 못 찾음 {len(miss)}: {miss}")


if __name__ == "__main__":
    main(sys.argv[1])
