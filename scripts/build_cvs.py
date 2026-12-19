"""생활안전지도(safemap.go.kr) 편의점 위치 API IF_0039 → app/static/cvs.json (전국 편의점, 앱에 내장)

키는 key.env의 safemap_servicekey. 한 번에 1,000곳씩, 전국 약 5.5만 곳(약 55번 호출). 키·주소는 출력하지 않는다.
좌표 x·y는 웹 메르카토르(m) 그대로 정수로 둔다(화면에서 위경도로 바꾼다).

파일: {"source", "date", "items": [[x, y, 이름, 도로명주소(없으면 지번)], ...]}

    .venv/Scripts/python scripts/build_cvs.py
"""
import json
import sys
from datetime import date
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import providers  # noqa: E402

OUT = ROOT / "app" / "static" / "cvs.json"
URL = "https://www.safemap.go.kr/openapi2/IF_0039"


def main():
    k = providers.merged_keys(Path.home() / "claude" / "key.env", ROOT.parent / "key.env", ROOT / "key.env",
                              only={"safemap_servicekey"}).get("safemap_servicekey")
    if not k:
        raise SystemExit("key.env에 safemap_servicekey가 없습니다")
    items, page, total = [], 1, None
    with httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, timeout=60) as c:
        while total is None or len(items) < total:
            r = c.get(URL, params={"serviceKey": k, "pageNo": page, "numOfRows": 1000, "returnType": "json"})
            r.raise_for_status()
            b = r.json()["body"]
            total = int(b["totalCount"])
            rows = (b.get("items") or {}).get("item") or []
            if not rows:
                break
            for d in rows:
                try:
                    x, y = round(float(d["x"])), round(float(d["y"]))
                except (TypeError, ValueError):
                    continue
                items.append([x, y, (d.get("fclty_nm") or "").strip(), (d.get("rn_adres") or d.get("adres") or "").strip()])
            print(f"{page}쪽, {len(items)}/{total}", flush=True)
            page += 1
    OUT.write_text(json.dumps({"source": "행정안전부 생활안전지도(safemap.go.kr) 편의점 IF_0039", "date": date.today().isoformat(),
                               "items": items}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(items)}곳 → {OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
