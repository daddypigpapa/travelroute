"""생활안전지도(safemap.go.kr, 행정안전부) 점 자료를 전국 받아 앱에 내장한다 → app/static/<이름>.json

키는 key.env의 safemap_servicekey(이 키로 승인된 API만 받는다. 승인 안 된 번호는 '등록되지 않은 서비스키').
한 번에 1,000건씩. 좌표 x·y는 웹 메르카토르(m) 정수로 둔다(화면에서 위경도로 바꾼다). 키는 출력하지 않는다.

    .venv/Scripts/python scripts/build_safemap.py            # 전부
    .venv/Scripts/python scripts/build_safemap.py cvs police  # 일부

파일: {"source", "date", "fields": [...], "items": [[x, y, ...fields], ...]}
"""
import json
import sys
from datetime import date
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import providers  # noqa: E402

S = lambda d, *ks: next(((d.get(k) or "").strip() for k in ks if (d.get(k) or "").strip() not in ("", "-")), "")
DAY = lambda d: "|".join(f"{d.get(f'dutytime{i}s') or ''}-{d.get(f'dutytime{i}c') or ''}".strip("-") for i in range(1, 9))   # 월~일, 공휴일


LAYERS = {   # 이름: (API, 설명, 필드, 한 줄 → 필드 값)
    "cvs": ("IF_0039", "편의점", ["name", "address"], lambda d: [S(d, "fclty_nm"), S(d, "rn_adres", "adres")]),
    "police": ("IF_0036", "경찰시설(경찰서·지구대·파출소·치안센터)", ["name", "kind", "address", "tel"],
               lambda d: [S(d, "fclty_nm"), S(d, "fclty_ty"), S(d, "rn_adres", "adres"), S(d, "telno")]),
    "fire": ("IF_0038", "소방시설(소방서·119안전센터 등)", ["name", "kind", "address", "tel"],
             lambda d: [S(d, "fclty_nm"), S(d, "fclty_ty"), S(d, "rn_adres", "adres"), S(d, "telno")]),
    "pharm": ("IF_0048", "약국(요일별 영업시간)", ["name", "address", "tel", "hours", "note"],
              lambda d: [S(d, "dutyname"), S(d, "dutyaddr"), S(d, "dutytel1"), DAY(d), S(d, "dutyetc")]),
    "npcourse": ("IF_0017", "국립공원 탐방코스", ["name", "park", "detail", "length", "time", "difficulty", "schedule", "tel"],
                 lambda d: [S(d, "cos_kor_nm"), S(d, "park_name"), S(d, "detail_cos"), S(d, "leng"), S(d, "forward_tm"),
                            S(d, "difficulty"), S(d, "cos_schdul"), S(d, "mng_tel")]),
}


def fetch(c, key, api):
    out, page, total = [], 1, None
    while total is None or len(out) < total:
        r = c.get(f"https://www.safemap.go.kr/openapi2/{api}", params={"serviceKey": key, "pageNo": page, "numOfRows": 1000, "returnType": "json"})
        j = r.json()
        if (j.get("header") or {}).get("resultCode") not in ("00", None):
            raise SystemExit(f"{api}: {(j.get('header') or {}).get('resultMsg')}")
        b = j["body"]
        total = int(b.get("totalCount") or 0)
        rows = (b.get("items") or {}).get("item") or []
        if isinstance(rows, dict):
            rows = [rows]
        if not rows:
            break
        out += rows
        page += 1
    return out


def main(names):
    key = providers.merged_keys(Path.home() / "claude" / "key.env", ROOT.parent / "key.env", ROOT / "key.env",
                                only={"safemap_servicekey"}).get("safemap_servicekey")
    if not key:
        raise SystemExit("key.env에 safemap_servicekey가 없습니다")
    with httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, timeout=60) as c:
        for name in names:
            api, desc, fields, row = LAYERS[name]
            items = []
            for d in fetch(c, key, api):
                try:
                    x, y = round(float(d["x"])), round(float(d["y"]))
                except (TypeError, ValueError, KeyError):
                    continue
                items.append([x, y, *row(d)])
            out = ROOT / "app" / "static" / f"{name}.json"
            out.write_text(json.dumps({"source": f"행정안전부 생활안전지도(safemap.go.kr) {desc} {api}", "date": date.today().isoformat(),
                                       "fields": fields, "items": items}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            print(f"{name}: {len(items)}곳 → {out.name} ({out.stat().st_size / 1e6:.2f} MB)", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:] or list(LAYERS))
