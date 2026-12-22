"""기상청 단기 육상예보 지점(특성 C) 목록과 좌표 → app/kma_points.json.

예보 지점 이름만 있고 좌표가 없어서, 지점이 속한 육상광역 구역의 시·도 이름을 붙여 카카오 장소 검색으로 찾는다.
지점 코드 앞자리가 육상광역 구역(예: 11D20401 → 11D20000 강원영동).  python scripts/build_kma_points.py
"""
import json, sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import providers  # noqa: E402
from app.weather import region_of, KMA_KEY  # noqa: E402

# 이름이 겹치는 곳(경기 광주·전남 광주)은 직접 준다
FIX = {"11B20702": "경기도 광주시청"}
HINT = {"11A00000": "인천", "11B00000": "", "11C10000": "충북", "11C20000": "충남", "11D10000": "강원", "11D20000": "강원",
        "11E00000": "울릉", "11F10000": "전북", "11F20000": "전남", "11G00000": "제주", "11H10000": "경북", "11H20000": "경남"}

# 인자로 저장해 둔 구역 목록 파일(UTF-8)을 줄 수 있다(API허브가 자주 504를 낸다)
if len(sys.argv) > 1:
    text = Path(sys.argv[1]).read_text(encoding="utf-8")
else:
    r = httpx.get("https://apihub.kma.go.kr/api/typ01/url/fct_shrt_reg.php", params={"tmfc": 0, "authKey": KMA_KEY}, timeout=60)
    if r.status_code != 200:
        sys.exit(f"구역 목록 받기 실패: {r.status_code}")   # 오류 URL에 키가 들어 있어 찍지 않는다
    text = r.content.decode("euc-kr", errors="replace")
out = Path(__file__).resolve().parent.parent / "app" / "kma_points.json"
pts = json.loads(out.read_text(encoding="utf-8")) if out.exists() else []   # 이미 찾은 지점은 다시 찾지 않는다
have = {p["code"] for p in pts}
for line in text.splitlines():
    f = line.split()
    if len(f) < 5 or line.startswith("#") or f[3] != "C":
        continue
    code, name = f[0], " ".join(f[4:])
    reg = region_of(code)
    if reg not in HINT or code in have:
        continue   # 북한 등
    try:
        lng, lat, found = providers.geocode(FIX.get(code) or f"{HINT[reg]} {name}".strip())
    except ValueError:
        print("못 찾음", code, name); continue
    pts.append({"code": code, "name": name, "reg": reg, "lat": round(lat, 4), "lng": round(lng, 4)})
    print(code, name, found)
pts.sort(key=lambda p: p["code"])
out.write_text(json.dumps(pts, ensure_ascii=False, indent=0), encoding="utf-8")
print(len(pts), "→", out)
