# 여행 루트 대시보드 (MVP)

집에서 목적지까지 경로를 잡고, 규칙 프리셋에 따라 주유소·식당·숙소 후보를 고른다.

## 설치 (PowerShell)
```powershell
cd travelroute
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

## 실행
```powershell
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
접속: `http://127.0.0.1:8000`

서버는 `127.0.0.1`로만 연다. `--host 0.0.0.0`은 쓰지 않는다. 화면에 로그인이 없으므로 외부에 노출하면 누구나 접근한다. 원격 접속은 이번 범위에서 다루지 않는다.

테스트: `.\.venv\Scripts\python -m pytest -q`

## 3D 지도
- 지도 위 `3D` 버튼(`#to3d`)을 누르면 3D로 들어간다. 다시 누르면 2D로 돌아온다.
- 고도 과장은 `#exag`에서 1.0·1.5·2.0 중 고른다. 기본값은 1.5이다.
- 산 음영(hillshade)은 켜진 상태로 나온다.
- 화면 아래 고도 그래프(`#profile`)에 마우스를 올리면 지도에 같은 위치가 표시된다.
- 3D 엔진은 B안 자체 엔진(`app/static/terrain.js`)이 기본이다(2026-12-18 결정, 근거는 `docs/measure-A3.md` 8~14절). 3D 버튼을 누를 때만 받는다.
- A안(MapLibre GL JS 6.22.0, `app/static/map3d.js`, `app/static/vendor/maplibre`)은 지우지 않고 보존한다. 주소에 `?engine=a`를 붙이면 3D 버튼이 A안을 쓴다(비교·되돌리기용). `?engine=b`도 그대로 B안이다.
- B안은 B1·B2(쿼드트리, 프러스텀 컬링, 화소 오차 LOD, 치마, 텍스처 배열 256층 LRU 캐시, 바탕 밉맵·이방성 필터, 궤도 카메라, 산 음영)까지 있다. B3(경로 띠: 보이는 곳 불투명·산 뒤 30%, 후보 점과 클릭 팝업, 고도 그래프 커서), B4(올리기 프레임당 4ms, 끌기 관성, 그리기 시간 16ms 초과 시 해상도·격자 자동 낮추기)도 들어 있다. 왼쪽 끌기=이동, 오른쪽 끌기=회전·기울기, 휠=커서 쪽으로 부드럽게 확대·축소. 바탕 지도는 z18까지, 고도는 바탕보다 두 단계 거친 타일(최대 z11)을 쓴다. 고도는 `/dem16/{z}/{x}/{y}`(257×257, 16비트, 0.1m)에서 받고, 첫 장면에 고를 타일을 정하려고 모든 타일의 고도 범위를 `/dem16/ranges`에서 한 번 받는다(서버가 시작할 때 저장된 고도 타일로 미리 계산, 처음 한 번 약 8초). WebGL 문맥과 텍스처 배열은 3D를 나갔다 들어와도 다시 쓴다.
- 고도 원본(terrarium)은 호수·하구 같은 땅 사이 물가에서 값이 출렁인다(강릉 향호 옆 +854m, 화천 저수지 옆 +7935m). 서버가 `/dem16`·`/dem`·고도 그래프에 쓰기 전에 걸러낸다(`dem.despike`: 물가 화소가 주변 땅값보다 50m 넘게 높으면 낮춤, 깊은 바다 한가운데 섬은 그대로). 걸러내는 방식을 바꾸면 `terrain.js`의 `DEM_V`와 `map3d.js`의 `?v=`를 올려 브라우저 캐시를 비운다.
- 3D 바탕은 글자 없는 지도다. 바탕에 박힌 글자는 확대 단계마다 크기가 두 배까지 바뀌고 산비탈에 휘어 붙기 때문이다. 서버가 OpenFreeMap 벡터 타일(OpenMapTiles 형식, 키 없음)에서 물·숲·논밭·공원·도로·철도·건물만 그려 `/base/{z}/{x}/{y}.png`로 준다(`app/basemap.py`, 바탕 z는 벡터 z-1, z15 이상은 z14 확대). 처음 보는 곳은 타일 하나에 수십~수백 ms 걸리고 이후 `tile_cache/base2`에서 바로 나온다. 글자 없는 바탕을 주던 CARTO nolabels는 이제 키를 요구해 쓰지 않는다. 2D 지도와 A안은 그대로 OSM이다. 비교용으로 주소에 `&base=osm`을 붙이면 3D도 OSM 바탕을 쓴다.
- 3D 지명은 같은 벡터 타일의 점(시·군·읍·면·리, 봉우리와 높이, 호수·바다 이름)을 `/labels/{z}/{x}/{y}.json`으로 받아(`app/labels.py`, 한글 이름 우선) 지도 위 2D 캔버스에 화면을 향해 같은 크기로 그린다. 산에 가린 지명은 숨기고, 겹치면 중요한 것(도시 → 읍면 → 마을, 같은 종류는 rank 순)만 남긴다. 첫 장면이 끝난 뒤에 받기 시작한다. 지명마다 보이기 시작하는 줌이 있다. 줌은 그 지명 자리의 줌으로, 화면 중앙 줌(우하단 표시)에서 카메라와의 거리가 중앙의 2배면 1 낮게 본다. 도: 읍·면 11, 리 13. 광역시·특별시·세종: 구 12, 읍·면 14, 리 15. 동 15, 자연마을 16. 도로명은 이름 끝으로만 나눠 ~대로 13, ~로 14, ~길 17. 읍·면·리가 광역시·특별시·세종인지는 그 범위 안의 점만 카카오 좌표→행정구역 API로 물어 `tile_cache/region.sqlite`에 영구 보관한다(키가 없으면 도로 본다). 벡터 타일은 `tile_cache/ofm`에 30일 보관한다.
- 3D 끌기는 잡은 지면 지점이 커서를 따라간다(휠 확대도 커서 아래 지점 고정). 카메라가 도는 중심 높이는 거친 고도로 잡아 약 0.4초에 걸쳐 따라가므로, 산줄기를 지나도 화면이 위아래로 튀지 않는다.

## 고도 타일 사전 수집
한국 범위 z5~z11 고도 타일 2,117장을 `dem.sqlite`에 받는다. 파일은 깃에 올라가지 않는다.
```powershell
.\.venv\Scripts\python -m scripts.prefetch_dem
.\.venv\Scripts\python -m scripts.prefetch_dem --verify
```
- 첫 명령은 받는다. 이미 있는 타일은 건너뛰므로 중간에 끊겨도 다시 실행하면 이어서 받는다.
- `--verify`는 보유 장수와 기대 장수를 찍는다. 100%일 때만 종료 코드 0을 준다.
- OSM 바탕 지도는 정책상 미리 받지 않는다. 본 지역만 캐시한다.

## 성능 측정
1. 서버를 켠 뒤 브라우저에서 `http://127.0.0.1:8000/?debug=1`(B안)을 연다.
2. 개발자 도구 콘솔에서 장면 하나를 측정한다: `await runMeasure('대구 시내')`, `await runMeasure('대관령')`, `await runMeasure('한반도 전체')`.
3. 인자 없이 `await runMeasure()`를 실행하면 세 장면을 차례로 잰다.
4. A안은 `http://127.0.0.1:8000/?engine=a&debug=1`에서 같은 명령으로 잰다. B안 엔진이 측정 도구에 MapLibre와 같은 이벤트(render·idle·moveend)와 회전(easeTo)을 준다.
5. A안과 B안은 같은 PC, 같은 창 크기에서 잰다. 창을 화면에 띄우고 다른 창으로 가리지 않는다. 결과의 `idleBaseP50`이 `refreshMs`와 비슷하지 않으면(예: 1000ms) 브라우저가 창을 늦추고 있는 것이니 그 측정은 버린다.
6. B안 엔진 내부 시간은 `app3d.m3d.stats().prof`에 있다(`cpu`, `gpu`: 마지막 프레임의 그리기 시간 ms). `level`이 1 이상이면 그리기 시간이 16ms를 넘어 해상도를 자동으로 낮춘 것이다.

결과 객체의 주요 필드:
| 필드 | 뜻 |
|---|---|
| `firstFrameMs` / `firstFrameMedian` | 3D 버튼부터 첫 프레임까지 밀리초(5회)와 중앙값 (G6) |
| `frameP50` / `frameP95` | 5초 이동 중 프레임 간격 중앙값과 95백분위 (G7) |
| `frames` | 이동 중 잰 프레임 수 |
| `idleRenders` | 정지 후 5초 동안 그린 프레임 수 (G8) |
| `idleWaitMs` | 이동 끝부터 정지(idle)까지 걸린 밀리초 |
| `refreshMs` | 지도 없는 상태의 화면 갱신 간격 |
| `pixelRatio`, `renderer`, `mapZoom` | 측정 조건 |
| `firstEntryIncludesLoad` | 첫 진입이 라이브러리 내려받기를 포함했는지 |

측정 결과는 `docs/measure-A3.md`에 정리한다.

## 화면 자동 점검
```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python tools/check_ui.py
```
설치된 Edge 브라우저를 쓴다. 점검 도구 Playwright는 `requirements-dev.txt`에만 있다.

## 키 준비

- 공유 파일 `~/claude/key.env`, 이 프로젝트 위 폴더의 `key.env`(예: `~/workspace/key.env`), 이 폴더의 `key.env` 중 한 곳에 값 입력 (뒤에 적은 파일의 값이 우선, 앱은 아래 키 이름만 읽음): `kakao_rest_api`(사용), `kakao_javascript`·`kakao_native`(현재 미사용, 보관), `opinet_api`(사용)
- 카카오 디벨로퍼스에서 앱 생성 → [카카오맵] 사용 설정, REST API 키 사용
- 같은 키로 카카오모빌리티 자동차 길찾기 호출 (무료 쿼터 내)

- 출발지 기본값: 이 폴더의 `key.env`에 `home_address=주소` 입력 (깃에 올라가지 않음)

## 규칙 처리 방식
| 항목 | 방식 |
|---|---|
| 주유 | 잔량이 기준%에 닿는 지점 이전 `search_window_km` 구간에서 경로 반경 `max_detour_km` 안 주유소를 최저가 순으로 |
| 식사 | 식사 시각에 지나는 경로 지점 반경 내 식당, 거리순 |
| 숙소 | 하루 운전 상한을 넘을 때만, 상한 도달 지점 근처, 거리순 |

## MVP 가정
- 정차(주유·식사·숙박) 시간은 일정에 넣지 않음
- 주유하면 가득 채움, 주유 지점은 기준 도달 지점으로 계산
- 평점·숙박 가격은 없음 → 카카오맵 링크로 직접 확인
- 지도는 OpenStreetMap(키 불필요)
