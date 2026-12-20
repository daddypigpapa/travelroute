"""소상공인시장진흥공단 상가(상권)정보(공공데이터포털 15083033, 분기, 이용 제한 없음)에서
하나로마트와 숙박업소를 뽑아 앱에 내장한다 → app/static/hanaro.json, app/static/stay.json

    .venv/Scripts/python scripts/build_stores.py data/store/store.zip

zip 안 시·도별 CSV(UTF-8)를 차례로 읽는다(압축을 풀지 않음).
- 하나로: 상호명에 '하나로마트' 또는 '하나로클럽'
- 숙박: 대분류 '숙박'에서 '기숙사/고시원'을 뺀 것(펜션·여관/모텔·캠핑/글램핑·호텔/리조트·그 외)
파일 꼴은 생활안전지도 자료와 같다: {"source", "date", "fields", "items": [[x, y(웹 메르카토르 m 정수), ...]]}
"""
import csv
import io
import json
import math
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R = 6378137.0


def merc(lng, lat):
    return round(lng * math.pi / 180 * R), round(math.log(math.tan(math.pi / 4 + lat * math.pi / 360)) * R)


def name_of(i):
    return i.filename if i.flag_bits & 0x800 else i.filename.encode("cp437").decode("cp949", "replace")


def main(path):
    z = zipfile.ZipFile(path)
    hanaro, stay, date = [], [], ""
    for i in z.infolist():
        n = name_of(i)
        if not n.endswith(".csv"):
            continue
        date = date or n.rsplit("_", 1)[-1].removesuffix(".csv")
        with z.open(i) as fh:
            for d in csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8-sig")):
                try:
                    x, y = merc(float(d["경도"]), float(d["위도"]))
                except (TypeError, ValueError):
                    continue
                nm = (d["상호명"] + (" " + d["지점명"] if d.get("지점명") else "")).strip()
                addr = d.get("도로명주소") or d.get("지번주소") or ""
                if "하나로마트" in d["상호명"] or "하나로클럽" in d["상호명"]:
                    hanaro.append([x, y, nm, addr])
                if d.get("상권업종대분류명") == "숙박" and d.get("상권업종소분류명") != "기숙사/고시원":
                    stay.append([x, y, nm, d.get("상권업종소분류명", ""), addr])
        print(n, len(hanaro), len(stay), flush=True)
    src = f"소상공인시장진흥공단 상가(상권)정보 {date}(공공데이터포털 15083033)"
    for name, items, fields in (("hanaro", hanaro, ["name", "address"]), ("stay", stay, ["name", "kind", "address"])):
        out = ROOT / "app" / "static" / f"{name}.json"
        out.write_text(json.dumps({"source": src, "date": date, "fields": fields, "items": items}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"{name}: {len(items)}곳 → {out.name} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main(sys.argv[1])
