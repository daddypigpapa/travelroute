# 검증 기록 (verify-log)

## 1회차 (2026-12-17)

검증 담당 V1. 코드를 고치지 않고 확인 방법만 실행했다. 대상은 브랜치 `feat/3d-map-prep`의 `936d89b`. 작업 폴더 `C:\Users\--\Claude\travelroute`, 파이썬 `.venv\Scripts\python`. 환경: Windows 11, GPU Intel UHD Graphics, OSM·AWS 접속 가능, 카카오·오피넷 키 없음(`key.env` 없음).

| 목표 | 판정 | 증거 | 미달 원인 | 다음 조치 |
| --- | --- | --- | --- | --- |
| G1 | 통과 | `pytest -q` → 59 passed. 기존 기준 커밋 `9ac0322`을 `git archive`로 풀어 돌린 결과 28 passed. 신규 = 59 − 28 = 31개(15개 이상). 기존 `test_api.py`·`test_planner.py`에서 삭제된 줄 0 | - | - |
| G2 | 통과 | `python -m scripts.prefetch_dem --verify` → `2117/2117 (100.0%)`, 종료 코드 0. `net.limited_get`을 예외로 막고 실제 `dem.sqlite` TestClient로 `/dem` 요청: 지정 5장 모두 200 `image/png` `public, max-age=31536000, immutable`, `korea_tiles()` 무작위 200장 non-200 0건. z12·범위 밖은 404 | - | - |
| G3 | 통과 | `pytest tests/test_net.py -s` → `G3 측정 최대 동시 수 = 4`, 10 passed (스레드 100개) | - | - |
| G4 | 측정 대기 (일부 통과) | 기준점 3곳(실제 `dem.sqlite`, 외부 호출 차단): 한라산 1903.5m(1800~1960), 대관령 861.3m(700~1000), 동해 0.0m(0). 대구→강릉 모양 경로 5꼭짓점으로 `elevation.profile`: 3,536점, 총 212,008m, `dist_m` 간격 최대 60 최소 59, 세 배열 길이 동일, 원래 꼭짓점 유지. **"실제 검색 1회"는 카카오 키가 없어 못 했다** | 미달 아님. 실제 `/api/plan` 응답의 `profile`을 보지 못했다 | 아래 "사용자가 PC에서 돌릴 명령" 1번 |
| G5 | 통과 | `python tools/check_ui.py` → G5a MapLibre 요청 0건, G5b 외부 요청 0건, G5c map3d/profile/debug.js 요청 0건, G5d index.html 증가 3,099B(기준 10,912 → 14,011, LF, 한도 6,000) | - | - |
| G6 | 통과 | 총괄 실측 `measure-round1.json`(내장 브라우저, Intel UHD, pixelRatio 1.5). `firstFrameMedian`: 대구 350, 대관령 346, 한반도 327 (각 5회 중앙값, 기준 500 이하) | - | - |
| G7 | 미달 | 같은 실측. `frameP95`: 세 장면 모두 16.8ms (기준 16.7 이하). `frameP50` 16.7, `refreshMs` 16.7(60Hz) | 기준을 0.1ms 넘는다. 3D를 끈 빈 페이지 rAF도 p95 16.9, max 17.1(진단). 총괄 진단의 패널 숨김 비교에서 p95 16.8~17.3(숨김) vs 17.9~32.9(표시)로 변동이 큼. 원인은 미확인(측정 잡음인지 3D 비용인지 가를 근거 없음) | 총괄 판단. 기준을 해석으로 완화하지 않았다. 조치 목록(해상도 배율 1 등)은 미적용 상태로 확인했다 |
| G8 | 미달 | 같은 실측. `idleRenders`: 대구 0, 대관령 1, 한반도 1 (기준 0). 진단: moveend 뒤 `render@3ms idle@3ms render@14ms idle@14ms`, 그 뒤 5초간 이벤트 없음, sourcedata/data 이벤트 0 | `idle` 이후 5초가 아니라 `idle` 직후 14ms 안에 render 1회가 더 찍힌다(진단 자료). `idleWaitMs`는 2~4ms. 왜 한 번 더 그려지는지는 미확인 | 총괄·자문 진단. 정의(idle 이후 5초)를 바꾸려면 사용자에게 물어야 한다 |
| G9 | 통과 | `check_ui.py` → G9a 2D 후보 6 = planMarkers 6, G9b `m3d-route` 존재, G9c 경로 피처 렌더 2, G9d 3D 후보 6 = 6, G9e 2D·3D 팝업 내용 동일(`가짜주유소A 1650원`). 고정 자료·소프트웨어 렌더 기반 | - | - |
| G10 | 통과 | `check_ui.py` → G10a 음영 존재·보임, G10b 기본 1.5, G10c 1.0·2.0·1.5 전환이 terrain에 반영, G10d `#profile` CSS 높이 120px·캔버스, G10e hover → 3D `m3d-cursor`, G10f → 2D `cursor2d`, G10g 마우스 이탈 시 둘 다 사라짐. 캡처 `tools/out/01~04_*.png` | - | - |
| G11 | 통과 (의견 1건) | 아래 "G11 상세" 규칙 1~7 모두 위반 0건 | - | 의견: OSM 캐시 904장은 측정 예열 결과로 보이며 대량 수집 코드는 없다 |
| G12 | 미달 (미작성) | `docs/measure-A3.md` 없음(`ls docs` → plan-3d.md, spec-3d.md만) | 파일이 아직 없다. H3 단계 전 | H3가 `measure-round1.json` 원문으로 작성. 단 G7·G8이 미달이면 보고서에도 미달로 적어야 한다 |

판정 요약: 통과 G1, G2, G3, G5, G6, G9, G10, G11 (8개) / 미달 G7, G8, G12 (3개) / 측정 대기 G4 (1개, 일부 통과).

## 목표별 상세

### G1
```
.venv\Scripts\python -m pytest -q
59 passed, 1 warning in 3.09s
```
파일별 수집: test_api 23, test_planner 11, test_net 10, test_dem 6, test_elevation 6, test_prefetch 3 = 59.
기존 근거: `git archive 9ac0322`를 scratchpad에 풀어(작업 트리 무변경) 같은 명령 → `28 passed`. `git ls-tree 9ac0322 tests` → `__init__.py`, `test_api.py`, `test_planner.py`.
`git diff 9ac0322..HEAD --stat -- tests`: 추가만 있고(`test_api.py` +62), 삭제 줄 0. `skip`/`xfail` 표시 없음.

### G2
```
.venv\Scripts\python -m scripts.prefetch_dem --verify
2117/2117 (100.0%)          (종료 코드 0)   dem.sqlite 88,629,248B
```
`korea_tiles()` 전체 2,117장, z11은 1,558장.
외부 호출 차단 시험(`scratchpad\v1\g2.py`): `app.net.limited_get`을 `RuntimeError`로 교체한 뒤 실제 `dem.sqlite`를 쓰는 TestClient.
```
/dem/11/1752/811.png 200 image/png public, max-age=31536000, immutable 59428B
/dem/11/1760/800.png 200 ... 24732B
/dem/10/876/405.png  200 ... 76127B
/dem/8/219/101.png   200 ... 105483B
/dem/5/27/12.png     200 ... 83443B
랜덤 200장 중 non-200: 0 / 전체 기대 2117
/dem/12/3504/1622.png 404, /dem/11/0/0.png 404
```
한계: 무작위 200장 표본이다. 전체 2,117장 존재는 `--verify`가 증명한다.

### G3
```
.venv\Scripts\python -m pytest tests/test_net.py -s -q
G3 측정 최대 동시 수 = 4
10 passed in 0.33s
```
`test_max_concurrency_100_threads`: `httpx.get`을 대역으로 바꾸고 스레드 100개가 `limited_get`을 부르며 동시 수의 최댓값을 기록한다. 한계: 실제 외부 호출이 아니라 대역으로 쟀다.

### G4
`scratchpad\v1\g4.py` (외부 호출 차단, 실제 `dem.sqlite`):
```
한라산 1903.5 기대 1800~1960 OK
대관령 861.3 기대 700~1000 OK
동해 0.0 기대 0~0 OK
경로 [128.60,35.87]→[128.70,36.30]→[128.80,36.90]→[128.85,37.40]→[128.90,37.76]
점수 3536 총거리m 212008 최대간격 60 최소간격 59
세 배열 길이 3536 3536 3536 / 고도 min 11.4 max 1409.8 / 원 꼭짓점 유지 True
```
확인하지 못한 것: 카카오 경로로 얻은 실제 경로 모양과 `/api/plan` 응답 전체.

**사용자가 PC에서 돌릴 명령 (카카오·오피넷 키가 있는 PC, PowerShell 5.1)**
```
# 터미널 1
cd C:\Users\--\Claude\travelroute
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 터미널 2
$body = [Text.Encoding]::UTF8.GetBytes('{"origin":"대구","destination":"강릉역","depart":"2026-12-20T09:00:00","preset":"기본"}')
$r = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/plan -ContentType 'application/json; charset=utf-8' -Body $body
$r.profile_error
$d = $r.profile.dist_m
"점수 $($d.Count) 최대 간격 $((1..($d.Count-1) | ForEach-Object { $d[$_]-$d[$_-1] } | Measure-Object -Maximum).Maximum)"
```
통과 조건: `profile_error`가 비어 있고 최대 간격이 60 이하.

### G5 · G9 · G10
```
.venv\Scripts\python tools/check_ui.py      (종료 코드 0, 요약: 통과 16, 미달 0, 페이지 오류 [])
```
항목별 결과는 위 판정표. 결과 파일: `tools\out\check_ui.json`, 캡처 `tools\out\01_2d_result.png`, `02_3d_enter.png`, `03_3d_exag2.png`, `04_profile_hover.png`. (재실행이 이 파일들을 덮어써서 git 상태에 `M`으로 나타난다. 커밋하지 않았다.)

`index.html` 크기는 `wc -c`로 독립 확인: 기준 `921d29b` 10,912B, 현재(CR 제거) 14,011B, 증가 3,099B.

**`tools/check_ui.py` 판정 느슨함 검토 (의견)**
- 팝업 비교에서 `.maplibregl-popup-close-button`만 제외하는 것은 정당하다. MapLibre는 닫기 버튼을 `popup-content` 안쪽에 넣고 Leaflet은 바깥에 둔다. 제외 대상이 닫기 버튼 한 요소뿐이고 나머지 `innerHTML`은 문자열 전체 일치라 내용 비교는 엄격하다.
- 느슨한 곳 1: 팝업 비교는 후보 6개 중 첫 번째(`markers[0]`) 하나만 한다. 나머지 5개의 팝업은 점검하지 않는다.
- 느슨한 곳 2: G9d(3D 후보 수)는 3D를 `pitch:0`으로 `fitBounds` 한 뒤 센다. 실제 진입 기울기 55°에서의 가시 수가 아니다. 겹치는 점은 고유 `properties.i`로 센다.
- 느슨한 곳 3: G10e는 `queryRenderedFeatures > 0` 또는 `querySourceFeatures > 0`이면 통과한다. 소스에 점이 있기만 해도 통과할 수 있다(이번 실행은 렌더 1, 소스 2로 둘 다 충족).
- 한계: 타일·고도·경로는 고정 자료(합성 지형, 가짜 주유소)이고 렌더는 소프트웨어(swiftshader)다. 기능 동등 확인이지 성능 확인이 아니다. 이 점검은 G6~G8에 쓰지 않았다.
- 전체 평가: 기준 자체를 낮추는 곳은 찾지 못했다. 위 1~3은 점검 범위가 좁은 것이지 기준 완화는 아니다.

### G6 · G7 · G8
출처: `C:\Users\--\AppData\Local\Temp\claude\s\245257981382\scratchpad\measure-round1.json` (총괄 실측 원문, 재측정하지 않음). 조건: Windows 11, 내장 브라우저 창을 화면에 띄운 상태, `?debug=1`, 새로 연 뒤 세 장면 연속, 바탕 타일은 같은 장면 예열로 tile_cache에 있음, 고도 타일 2117/2117, pixelRatio 1.5, 렌더러 ANGLE Intel UHD Graphics (0x46D1) D3D11, refreshMs 16.7.

| 장면 | firstFrameMs | median | frameP50 | frameP95 | frames | idleRenders | idleWaitMs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 대구 시내 | 2910, 295, 318, 358, 350 | 350 | 16.7 | 16.8 | 301 | 0 | 229 |
| 대관령 | 286, 350, 346, 367, 328 | 346 | 16.7 | 16.8 | 301 | 1 | 2 |
| 한반도 전체 | 270, 328, 334, 327, 300 | 327 | 16.7 | 16.8 | 301 | 1 | 4 |

- G6: 중앙값 세 개 모두 500 이하라 통과. 대구의 첫 값 2,910ms는 `firstEntryIncludesLoad: true`(MapLibre 본체 받기·해석 포함)라서 중앙값에 영향이 없다. 단, 사용자가 처음 3D를 누를 때는 이 2.9초를 겪는다(명세 판정 대상 아님, 참고).
- G7: 16.8 > 16.7이므로 미달. 진단: 3D를 끈 빈 페이지에서 rAF 5초 분포 p50 16.7, p95 16.9, max 17.1. 즉 이 환경의 화면 주사 자체가 16.7ms 기준과 겹친다. 이것이 환경 한계인지는 측정으로 확정되지 않았다. 명세 반복 규칙상 기준은 바꾸지 않고 사용자에게 묻는다.
- G8: 두 장면에서 1 → 미달. 진단 이벤트 순서와 `sourcedata/data` 이벤트 0이 확인돼 있다. 패널 숨김 비교(대관령 4회): idleRenders는 숨김·표시 모두 1이라 디버그 패널이 원인이 아니다. 비교 마지막 시점 `document.hasFocus()=false`가 변수일 수 있다고 원문이 밝혔다.
- 헤드리스 소프트웨어 렌더 값은 쓰지 않았다.

### G11 (지켜야 할 규칙 1~7)
1. key.env 값 노출: `key.env` 파일이 이 PC에 없다(`ls key.env` → 없음). `.gitignore`에 `*.env`. `git log -p 9ac0322..HEAD`(vendor 제외)에서 `api_key|apikey|secret|key.env` 추가 줄 0건. `profile_error`는 `"고도 조회 실패: <예외종류> <상태코드>"` 형식이라 URL·키가 들어가지 않는다(`app/main.py:129`). 통과.
2. `0.0.0.0`: 코드·스크립트에 0건. 문서 3곳(README 금지 문구, spec, 구축명세 원본의 예시 명령)에만 있다. 통과(의견: 원본 `여행 루트 대시보드 구축명세.md:190`에 `--host 0.0.0.0` 예시가 남아 있으나 이번 작업물이 아니다).
3. 외부 URL 직접 요청: `app/static/map3d.js`, `profile.js`, `debug.js`, `index.html`에서 `http(s)://` 문자열 0건. `check_ui.py` G5b 외부 요청 0건. 통과.
4. OSM·UA: OSM 호출은 `app/main.py:38`의 `net.limited_get` 한 곳이고 `net.py:9`가 `travelroute-dashboard/0.1 (personal trip planner)`를 붙인다. OSM 일괄 수집 코드 없음(`scripts/`에는 `prefetch_dem.py`만, AWS 고도 전용). 통과. 의견: `tile_cache`에 OSM 타일 904장(z6~z19)이 있다. 총괄이 측정 전에 장면 3개를 돌려 예열한 결과로 보이며, 수집 코드가 따로 없다. 추측이 아니라 확인한 것은 수집 코드의 부재까지다.
5. 목표 낮춤·테스트 수정: `git diff 9ac0322..HEAD -- tests/test_api.py tests/test_planner.py` 삭제 줄 0(`test_api.py` +62 추가만). `skip`/`xfail` 없음. 이 검증에서 G7·G8을 완화하지 않고 미달로 적었다. 통과.
6. 기존 2D 기능: 기존 28개 테스트(루트 검색·프리셋·후보) 통과, `check_ui.py` G9a에서 2D 후보 6개 표시·팝업. 통과.
7. 새 의존성: `requirements.txt`에 `pillow`, `numpy`만 추가, `requirements-dev.txt`(신규)에 `playwright`. 화면 쪽 새 라이브러리는 `app/static/vendor/maplibre/` 하나. 통과. 크기: `maplibre-gl.mjs` 1,130,566B, worker 524,620B, css 71,387B, shared 0B(계약 보완 12가 0바이트 가능성을 인정).

### G12
```
ls docs
plan-3d.md  spec-3d.md
```
`docs/measure-A3.md` 없음.

## 확인하지 못한 것
- G4 실제 검색 1회(카카오 키 없음).
- G7·G8의 원인(환경 한계인지 코드 문제인지)과 개선 조치 후의 값.
- 이 검증은 GPU 측정을 다시 하지 않았다. G6~G8은 총괄이 준 원문에 의존한다.
- `tools/out/*.png`의 실제 화면 내용은 열어 보지 않았다(JSON 판정만 확인).

## 1회차 진단·조치와 총괄 판정 (2026-12-17, 총괄)

V1 판정 뒤 자문(Fable)이 G7·G8을 진단했고, 총괄이 지정된 측정을 이 PC의 내장 브라우저(창 표시, Intel UHD)에서 실행했다. 원문: scratchpad `measure-round1-diag.json`, 정리본 `docs/measure-A3.md`.

| 목표 | 판정 | 증거 | 미달 원인 | 다음 조치 |
| --- | --- | --- | --- | --- |
| G7 | 미달 (환경 한계 확정, 사용자 결정 대기) | 대관령에서 정지 5초·회전 5초를 3회 교차: 지도가 그리지 않는 정지 상태 p95 16.8 ×3, 회전 p95 16.8 ×3, 놓친 프레임(>25ms) 0, 5초 300프레임. 조치 1(pixelRatio 1)·2(LOD 2,1.5)·3(maxPitch 50) 각 적용 뒤 같은 측정 → 전부 16.8, 변화 없음 | rAF 간격 자체가 60Hz 주사 간격(16.67ms)의 흔들림을 담는다. 아무것도 그리지 않아도 p95가 16.8이라 지도 부하와 무관하다 | 조치 목록 1~3 소진(4·5는 G6 전용, G6 통과). 명세 중단 조건 둘째에 해당. 기준 해석은 사용자 결정 |
| G8 | 미달 (원인 확정, 사용자 결정 대기) | 시험 1: `triggerRepaint` 추적 → moveend 처리 중 MapLibre 본체가 예약(호출 위치 전부 maplibre-gl.mjs), render@2 idle@2 render@17.3 idle@17.4, 그 뒤 없음, 우리 코드 호출 0. 시험 2: 지형·음영 켬 1 / 끔 1 / 복원 1. 대구 0은 idleWaitMs 229로 예약 프레임이 첫 idle 전에 소진된 것 | MapLibre의 이동 종료 마무리 프레임 1개(첫 idle 뒤 약 15ms). 계약 보완 7의 "첫 idle부터 5초" 정의가 이 정상 프레임을 센다 | 공개 API로 없앨 방법 없음. 비공개 필드(`_frameRequest`) 우회는 판올림 때 깨질 수 있어 적용하지 않음. 정의 해석은 사용자 결정 |
| G12 | 통과 | `docs/measure-A3.md` 작성(H3). 장면 3개 측정 객체 원문(원본 JSON과 일치 — H3 대조), 목표 대비 표, 조건(GPU·배율·주사 간격·타일 조건·측정 정의), G7·G8 진단, B안 판단 자료 표. G7 결론 한 줄은 총괄이 증거에 맞게 정정 | - | - |

**채택하지 않은 자문 의견과 이유**
- P0 6번 뒷부분(`/tiles`가 낡은 타일이 있으면 `retries=0`): 기존 테스트의 `fetch_tile` 대역이 인자 3개만 받아, 시그니처를 바꾸면 기존 테스트를 고쳐야 한다(규칙 5).
- P0 3번(첫 프레임 = load 뒤 첫 render): `load`가 이미 "처음 화면이 다 그려진 시점"이라 load에서 찍는다(보완 3).
- 묶음 1 검토 5번(경로 고도 조회의 짧은 시간 제한): 계약상 `get_png`는 없으면 받아 저장한다. 사전 수집(2117/2117)으로 해소.
- 묶음 1 검토 6번(ReadError 재시도), 11번(범위 검사 집합): 수집 스크립트가 이어받기로 보완되고, 성능 영향이 무시할 수준이다.
- 1회차 진단 G8 (다) 비공개 필드 우회: 위 이유.

**사용자 결정이 필요한 사항**
1. G7 해석: (가) p95 ≤ 같은 화면 정지 상태 p95, (나) 놓친 프레임(간격 > 1.5×refreshMs) 0건, (다) 기준 유지하고 "미달, 환경 한계"로 보고.
2. G8 해석: (가) 세는 시작점을 "moveend 뒤 마지막 idle"(마무리 프레임 뒤)로, (나) 정의 유지하고 미달로 보고, (다) 비공개 필드 우회 적용.

### 1회차 재검증 (총괄, 반복 절차 5)
- 1회차 판정(`936d89b`) 뒤 `app/`·`tests/`·`scripts/` 변경 0줄(문서만 추가).
- G1: `.venv\Scripts\python -m pytest -q` → 59 passed.
- G5·G9·G10: `.venv\Scripts\python tools/check_ui.py` → 통과 16, 미달 0, 종료 코드 0.
- G12: `docs/measure-A3.md` 존재, 측정 객체 원문·목표 대비 표·조건·B안 자료 확인.

### 1회차 최종 판정표
| 목표 | 판정 |
| --- | --- |
| G1 G2 G3 G5 G6 G9 G10 G11 G12 | 통과 |
| G4 | 측정 대기 (기준점 3곳·간격 60m는 실측 통과, "실제 검색 1회"는 카카오 키 필요) |
| G7 | 미달 — 환경 한계 확정, 조치 1~3 소진, 기준 해석 사용자 결정 대기 |
| G8 | 미달 — MapLibre 마무리 프레임으로 원인 확정, 정의 해석 사용자 결정 대기 |

반복 중단: 명세 "반복을 지키는 규칙"의 둘째(환경 한계 측정 확인·조치 목록 소진, G7)와, 목표 기준을 바꿔야 하는 경우 사용자에게 묻는다는 규칙(G7·G8)에 따라 여기서 멈추고 사용자에게 보고한다.

## 2회차 (2026-12-17, 총괄)

사용자 결정: G7·G8 모두 해석 (가) (계약 보완 15). 조치: F5 `debug.js` 측정 정의 변경(`62fe6cf`). 다른 코드 변경 없음.
재측정: 내장 브라우저 창 표시, Intel UHD, pixelRatio 1.5. 원문은 `docs/measure-A3.md` 7절.
- 첫 시도 결과는 버렸다. 브라우저가 예전 `debug.js`를 캐시해 새 필드가 없었다. 캐시를 지우고 다시 쟀다.

| 목표 | 판정 | 증거 |
| --- | --- | --- |
| G6 | 통과 | 첫 장면 중앙값 334 / 336 / 282ms |
| G7 | 통과 (해석 가) | 세 장면 frameP95 16.8 ≤ idleBaseP95 16.8, idleBaseRenders 0, droppedFrames 0 |
| G8 | 통과 (해석 가) | 세 장면 idleRenders 0 (마지막 idle 뒤 5초). trailingRenders 0 / 1 / 1 |
| G1 | 통과 | `pytest -q` 59 passed |
| G5·G9·G10 | 통과 | `tools/check_ui.py` 통과 16, 미달 0 |
| G12 | 통과 | `measure-A3.md`에 2회차 원문·목표 대비 표 추가 |

### 2회차 최종 판정표
| 목표 | 판정 |
| --- | --- |
| G1 G2 G3 G5 G6 G7 G8 G9 G10 G11 G12 | 통과 (G7·G8은 사용자가 정한 해석 가 기준) |
| G4 | 측정 대기 (실제 `/api/plan` 검색 1회는 카카오 키 필요) |

## 3회차 — G4 실제 검색 (2026-12-17, 총괄)

사용자가 이 PC의 `~/claude/key.env`에 카카오·오피넷 키를 넣었다(값은 출력하지 않고 길이만 확인). 코드 변경 없음(`c308d00`).
- 서버: `.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
- 요청: `POST /api/plan` `{"origin":"대구역","destination":"강릉역","depart":"2026-12-20T08:00"}`
- 응답: 200, 6,060ms, `profile_error` 없음. 첫 요청도 200(5,839ms)이었으나 점검 스크립트의 필드 이름 오류로 저장하지 못해 1회 더 보냈다.
- `profile`: `dist_m`·`elev_m`·`path` 길이 모두 6,566, 총 290,819m, 간격 최대 60 최소 1(꼭짓점 유지로 생기는 짧은 구간), 고도 2.7~937.4m(출발 40.5, 도착 13.5).
- 기준점(`dem.elevation_at(lng, lat)`, 실제 `dem.sqlite`): 한라산 1,903.5m(1,800~1,960), 대관령 861.3m(700~1,000), 동해 0.0m(0).

| 목표 | 판정 |
| --- | --- |
| G4 | 통과 |

### 최종 판정표
| 목표 | 판정 |
| --- | --- |
| G1~G12 | 모두 통과 (G7·G8은 사용자가 정한 해석 가 기준) |
