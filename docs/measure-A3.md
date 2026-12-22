# A3 측정 보고서 (기준 장면 3개)

측정 날짜: 2026-12-17. 근거 원문: `C:\Users\--\AppData\Local\Temp\claude\s\245257981382\scratchpad\measure-round1.json`, `measure-round1-diag.json`.

## 1. 측정 조건

| 항목 | 내용 |
| --- | --- |
| 측정 날짜 | 2026-12-17 |
| PC | pc-월급도둑, Windows 11 |
| GPU (renderer 원문) | `ANGLE (Intel, Intel(R) UHD Graphics (0x000046D1) Direct3D11 vs_5_0 ps_5_0, D3D11)` |
| 화면 배율 (pixelRatio) | 1.5 |
| 모니터 주사 간격 (refreshMs) | 16.7 ms (60Hz) |
| 브라우저 | Claude 데스크톱 앱 내장 Chromium. 창을 화면에 띄운 상태 |
| 주소 | `http://localhost:8000/?debug=1` |
| 측정 순서 | 페이지를 새로 연 뒤 세 장면을 연속 측정. 측정 전에 같은 세 장면을 한 번 돌려 바탕 타일을 디스크(tile_cache)에 받아 둠 |
| 타일 조건 | 고도 `dem.sqlite` 2117/2117 (100%). 바탕 타일은 예열로 디스크에 보관 |
| 측정 중 포커스 | `document.hasFocus()` = false. 측정 도구가 대화창에서 스크립트를 보냈기 때문 |

**측정 정의** (계약 보완 7·13)

| 값 | 정의 |
| --- | --- |
| firstFrameMs | 같은 페이지에서 `exit()` 후 `enter()`를 5회 반복. `m3d:click`부터 `m3d:first-frame`까지 간격. first-frame은 지도 `load` 이벤트 시점 |
| firstFrameMedian | firstFrameMs 5개의 중앙값 (G6 판정 값) |
| frameP95 | 진입 뒤 `easeTo`(bearing +90°, 5초 동안) 중 `requestAnimationFrame` 간격의 95백분위 |
| idleRenders | `moveend` 뒤 첫 `idle` 이벤트부터 5초 동안 지도 `render` 이벤트 수 (G8 판정 값) |
| firstEntryIncludesLoad | 대구 첫 회는 MapLibre 본체 내려받기·해석을 포함 (`true`) |

대구 시내의 첫 회 값은 2910 ms다. 이 값은 MapLibre 본체 내려받기와 해석을 포함한다. 명세대로 5회 중앙값에 넣으면 350 ms다. 첫 회를 뺀 4회 중앙값은 334 ms로 계산된다(참고).

## 2. 목표 대비 표

| 장면 | 첫 장면 중앙값(ms) / G6 ≤500 | frameP95(ms) / G7 ≤16.7 | idleRenders / G8 =0 | 판정 |
| --- | --- | --- | --- | --- |
| 대구 시내 | 350 / 통과 | 16.8 / 미달 | 0 / 통과 | G6 통과, G7 미달, G8 통과 |
| 대관령 | 346 / 통과 | 16.8 / 미달 | 1 / 미달 | G6 통과, G7 미달, G8 미달 |
| 한반도 전체 | 327 / 통과 | 16.8 / 미달 | 1 / 미달 | G6 통과, G7 미달, G8 미달 |

목표별 판정:

- G6: 통과 (세 장면 모두 500 ms 이하).
- G7: 미달 (세 장면 모두 16.8 ms, 기준 16.7 ms 이하가 아님).
- G8: 미달 (대구 0 통과, 대관령 1과 한반도 1은 기준 0 미달).

판정은 측정 숫자 그대로 적었다. 해석으로 통과 처리하지 않았다.

## 3. 측정 객체 원문

`runMeasure()`가 돌려준 객체를 그대로 옮겼다.

```json
{
  "대구 시내": {"scene":"대구 시내","firstFrameMs":[2910,295,318,358,350],"firstFrameMedian":350,"frameP50":16.7,"frameP95":16.8,"frames":301,"idleRenders":0,"idleWaitMs":229,"refreshMs":16.7,"pixelRatio":1.5,"renderer":"ANGLE (Intel, Intel(R) UHD Graphics (0x000046D1) Direct3D11 vs_5_0 ps_5_0, D3D11)","mapZoom":11,"firstEntryIncludesLoad":true},
  "대관령": {"scene":"대관령","firstFrameMs":[286,350,346,367,328],"firstFrameMedian":346,"frameP50":16.7,"frameP95":16.8,"frames":301,"idleRenders":1,"idleWaitMs":2,"refreshMs":16.7,"pixelRatio":1.5,"renderer":"ANGLE (Intel, Intel(R) UHD Graphics (0x000046D1) Direct3D11 vs_5_0 ps_5_0, D3D11)","mapZoom":11,"firstEntryIncludesLoad":false},
  "한반도 전체": {"scene":"한반도 전체","firstFrameMs":[270,328,334,327,300],"firstFrameMedian":327,"frameP50":16.7,"frameP95":16.8,"frames":301,"idleRenders":1,"idleWaitMs":4,"refreshMs":16.7,"pixelRatio":1.5,"renderer":"ANGLE (Intel, Intel(R) UHD Graphics (0x000046D1) Direct3D11 vs_5_0 ps_5_0, D3D11)","mapZoom":6.5,"firstEntryIncludesLoad":false}
}
```

## 4. 미달 진단

### 4.1 G7 (이동 중 프레임 p95 16.8 ms)

빈 페이지의 rAF 간격 분포(3D 끈 상태, 5초, n=300): p50 16.7, p95 16.9, max 17.1.

지도 정지 상태(그리지 않음)에서도 p95는 16.8이다. 대관령 기준으로 조치 1~3을 한 번에 하나씩 콘솔에서 적용했다(코드는 바꾸지 않음).

| 단계 | 정지 p95 (3회) | 회전 p95 (3회) | 놓친 프레임 |
| --- | --- | --- | --- |
| 조치 전 (pixelRatio 1.5, 기울기 55°) | 16.8 / 16.8 / 16.8 | 16.8 / 16.8 / 16.8 | 0 |
| 조치 1: pixelRatio 1 | 16.8 / 16.8 / 16.8 | 16.8 / 16.8 / 16.8 (max 17.0) | 0 |
| 조치 2: 조치 1 + setSourceTileLodParams(2, 1.5) | 16.8 / 16.8 / 16.8 | 16.8 / 16.8 / 16.8 (max 17.1) | 0 |
| 조치 3: 조치 2 + maxPitch 50 | 16.8 / 16.8 / 16.8 | 16.8 / 16.8 / 16.8 (max 17.1) | 0 |

결론:

- 조치 1~3 적용 전후 p95는 모두 16.8 ms로 같다.
- 지도를 멈춘 상태에서도 같은 값이라, 이 값은 그리기 부하 조정으로 움직이지 않았다.
- 3D 비용이 아니다(총괄 판정, 자문의 확정 조건 3가지 충족): ① 지도가 그리지 않는 정지 상태 p95가 모든 회차 16.8로 기준 초과 ② 회전 p95가 정지 p95와 같고 놓친 프레임 0 ③ 조치 1~3 뒤에도 변화 없음. rAF 간격이 60Hz 주사 간격(16.67ms)의 흔들림을 그대로 담는 환경 한계다.
- 패널 숨김 비교(대관령, p95): 숨김 17.3 / 16.8, 표시 32.9 / 17.9. 변동이 크다.
- 기준 해석은 사용자 결정 대기다.

### 4.2 G8 (정지 후 그린 프레임 1)

시험 1: 대관령, bearing +2°를 1초 이동 후 정지. 시각은 `moveend`를 0 ms로 잡았다.

| 시각 (ms) | 이벤트 |
| --- | --- |
| 0 | moveend |
| 2 | render, idle |
| 17.3 | render |
| 17.4 | idle |

- 첫 `idle`과 두 번째 `render` 사이의 `triggerRepaint` 호출은 0회다.
- 우리 코드(`map3d.js`, `debug.js`, `index.html`)의 호출은 0회다.
- 모든 `triggerRepaint` 호출 위치는 `maplibre-gl.mjs` 안이다.

시험 2: 지형과 음영을 켜고 끄며 대관령에서 측정.

| 상태 | idleRenders |
| --- | --- |
| 지형 + 음영 켬 | 1 |
| 지형 + 음영 끔 | 1 |
| 복원 | 1 |

결론:

- 정지 뒤 추가 `render` 1회는 MapLibre가 `moveend` 처리에서 예약한 마무리 프레임이다.
- 우리 코드는 이 프레임을 요청하지 않는다. 지형과 음영과도 무관하다.
- 대구에서는 0회였다. 그 이유는 확인하지 않았다.
- 현재 정의(`idle` 이후 5초)는 `idle` 직후 14~17 ms 안의 `render` 1회를 센다. 이 1회를 빼는 것은 정의 변경이므로 사용자 결정 사항이다.
- 기준 해석은 사용자 결정 대기다.

## 5. B안 착수 판단 자료

A안 실측과 기획서의 B안 목표를 나란히 적었다. A안 수치는 측정 기준을 정한 뒤의 2회차 값(7절)이다.

| 항목 | A안 (MapLibre, 실측) | B안 (자체 엔진, 기획서 목표·추정) |
| --- | --- | --- |
| 첫 장면 시간 | 중앙값 282~336 ms (세 장면, 목표 500 ms 이내 통과) | 200 ms 이내 |
| 3D 코드 전송량 (압축) | 약 465 KB (실측) | 약 15 KB (추정) |
| 기간 | 완료 | 10~15일 (추정, 엔진 버그에 따라 더 늘 수 있음) |
| 이동 중 놓친 프레임 | 0 (세 장면) | 기획서에 목표 없음 |
| 정지 시 그린 프레임 | 마지막 idle 뒤 0 (세 장면), 그 전 마무리 프레임 0~1 | 기획서에 목표 없음 |
| 이동 중 p95 | 16.8 ms = 정지 기준선 16.8 ms (해석 가 통과, 글자 기준 16.7 ms와의 0.1 ms 차이는 환경 한계) | 기획서에 목표 없음 |

**결정 (2026-12-17, 사용자):** B안에 착수한다. A안은 그대로 두고 B1부터 진행한다. B안의 합격선은 위 표의 A안 2회차 수치다(기획서 B4: 기준 장면 3개 모두에서 A3 수치보다 빠를 것). B안이 이기면 MapLibre 파일을 지우고, 지면 A안을 유지한다(기획서 "정리" 단계).

## 6. 확인하지 못한 것

- 이 보고서의 측정은 PC(pc-월급도둑)에서 한 번 돌린 값이다. 반복 측정 분산은 기록하지 않았다.
- 측정 중 `document.hasFocus()`가 false였다. 포커스가 있는 상태의 값은 모른다.
- G7 원인(측정 잡음인지 3D 비용인지)과 G8에서 대구가 0회인 이유는 확인하지 않았다.

## 7. 2회차 측정 (사용자 결정 반영, 2026-12-17)

사용자가 G7·G8을 해석 (가)로 정했다(계약 보완 15). 목표 수치는 그대로이고 해석만 정했다.
- G7: 이동 중 `frameP95` ≤ 같은 화면·같은 지도의 정지 기준선 `idleBaseP95`(지도가 그리지 않는 5초의 rAF 95백분위, `idleBaseRenders`=0일 때 유효).
- G8: moveend 뒤 "마지막 idle"(그 뒤 200ms 동안 render 없음)부터 5초 동안 render 수. 그 전의 MapLibre 마무리 프레임은 `trailingRenders`로 따로 기록한다.

측정 조건은 1절과 같다(창 표시, Intel UHD, pixelRatio 1.5, refreshMs 16.7). `debug.js`는 F5(`62fe6cf`) 판이다. 브라우저 캐시를 지운 뒤 잰 값이다.

| 장면 | 첫 장면 중앙값 / G6 ≤500 | frameP95 ≤ idleBaseP95 / G7 | 놓친 프레임 | idleRenders(마지막 idle 뒤) / G8 =0 | trailingRenders | 판정 |
| --- | --- | --- | --- | --- | --- | --- |
| 대구 시내 | 334 / 통과 | 16.8 ≤ 16.8 / 통과 | 0 | 0 / 통과 | 0 | 통과 |
| 대관령 | 336 / 통과 | 16.8 ≤ 16.8 / 통과 | 0 | 0 / 통과 | 1 | 통과 |
| 한반도 전체 | 282 / 통과 | 16.8 ≤ 16.8 / 통과 | 0 | 0 / 통과 | 1 | 통과 |

원래 글자 그대로의 기준(16.7)과 비교하면 frameP95 16.8은 여전히 0.1ms 넘는다. 이 차이는 4절의 환경 한계(정지 상태도 16.8)다.

```json
[{"scene":"대구 시내","firstFrameMs":[373,295,334,350,273],"firstFrameMedian":334,"frameP50":16.7,"frameP95":16.8,"frames":300,"idleRenders":0,"trailingRenders":0,"idleBaseP50":16.7,"idleBaseP95":16.8,"idleBaseRenders":0,"droppedFrames":0,"definition":"G7=frameP95<=idleBaseP95, G8=last-idle","idleWaitMs":25,"refreshMs":16.7,"pixelRatio":1.5,"renderer":"ANGLE (Intel, Intel(R) UHD Graphics (0x000046D1) Direct3D11 vs_5_0 ps_5_0, D3D11)","mapZoom":11,"firstEntryIncludesLoad":true},
{"scene":"대관령","firstFrameMs":[319,385,397,330,336],"firstFrameMedian":336,"frameP50":16.7,"frameP95":16.8,"frames":300,"idleRenders":0,"trailingRenders":1,"idleBaseP50":16.7,"idleBaseP95":16.8,"idleBaseRenders":0,"droppedFrames":0,"definition":"G7=frameP95<=idleBaseP95, G8=last-idle","idleWaitMs":10,"refreshMs":16.7,"pixelRatio":1.5,"renderer":"ANGLE (Intel, Intel(R) UHD Graphics (0x000046D1) Direct3D11 vs_5_0 ps_5_0, D3D11)","mapZoom":11,"firstEntryIncludesLoad":false},
{"scene":"한반도 전체","firstFrameMs":[271,295,277,301,282],"firstFrameMedian":282,"frameP50":16.7,"frameP95":16.8,"frames":300,"idleRenders":0,"trailingRenders":1,"idleBaseP50":16.7,"idleBaseP95":16.8,"idleBaseRenders":0,"droppedFrames":0,"definition":"G7=frameP95<=idleBaseP95, G8=last-idle","idleWaitMs":11,"refreshMs":16.7,"pixelRatio":1.5,"renderer":"ANGLE (Intel, Intel(R) UHD Graphics (0x000046D1) Direct3D11 vs_5_0 ps_5_0, D3D11)","mapZoom":6.5,"firstEntryIncludesLoad":false}]
```

## 8. B4 비교 측정: A안 대 B안 (2026-12-17)

같은 PC, 같은 브라우저 창에서 `runMeasure()` 세 장면을 A안(`?debug=1`)과 B안(`?engine=b&debug=1`)으로 한 번씩 쟀다. 사용자가 직접 실행하고 콘솔 화면을 보냈다. 측정 정의는 7절과 같다.

| 항목 | 내용 |
| --- | --- |
| GPU (renderer 원문) | `ANGLE (Intel, Intel(R) Iris(R) Xe Graphics (0x0000A7A0) Direct3D11 vs_5_0 ps_5_0, D3D11)` |
| 화면 배율 / 주사 간격 | 2 / 8.3 ms (120Hz) |
| 정지 기준선 | 두 안 모두 idleBaseP50 8.3 ms (창이 늦춰지지 않은 유효한 측정) |
| B안 코드 | `dee3d74`. 콘솔에 `/dem16` 404가 남아 있어 범위 밖 요청을 거르는 `360d467` 이전 파일로 잰 것이다 |

| 장면 | 첫 장면 중앙값 A / B (ms) | frameP95 A / B (ms) | 놓친 프레임 A / B | idleRenders A / B |
| --- | --- | --- | --- | --- |
| 대구 시내 | 208 / 512 | 8.6 / 8.6 | 0 / 1 | 0 / 0 |
| 대관령 | 220 / 440 | 8.9 / 8.6 | 1 / 0 | 0 / 0 |
| 한반도 전체 | 233 / 561 | 8.6 / 8.6 | 2 / 0 | 0 / 0 |

- A안 한반도 전체 첫 회 23,555 ms는 바탕 타일을 처음 받은 값이다. 5회 중앙값에는 영향이 없다.
- 움직일 때는 두 안 모두 120Hz 주사 간격에 붙어 차이가 없다.
- 첫 장면은 B안이 2.1~2.5배 느리다. 기획서 B4 통과 기준(기준 장면 3개 모두에서 A3 수치보다 빠를 것)을 넘지 못했다.

**B안 첫 장면이 느린 원인(코드로 확인, 측정은 아직)**
- 쿼드트리가 부모 타일이 도착해야 자식을 요청한다. z6에서 z11까지 다섯 단계를 차례로 왕복하므로 첫 장면이 왕복 여러 번만큼 늦다.
- 타일마다 바탕 지도 축소본 9장을 `createImageBitmap`으로 만든다.

원문:

```json
{"A": [
{"scene":"대구 시내","firstFrameMs":[410,553,206,208,200],"firstFrameMedian":208,"frameP50":8.3,"frameP95":8.6,"frames":601,"idleRenders":0,"trailingRenders":1,"idleBaseP50":8.3,"idleBaseP95":8.6,"idleBaseRenders":0,"droppedFrames":0,"idleWaitMs":15,"refreshMs":8.3,"pixelRatio":2,"mapZoom":11,"firstEntryIncludesLoad":true},
{"scene":"대관령","firstFrameMs":[380,298,199,194,220],"firstFrameMedian":220,"frameP50":8.3,"frameP95":8.9,"frames":600,"idleRenders":0,"trailingRenders":1,"idleBaseP50":8.3,"idleBaseP95":8.9,"idleBaseRenders":0,"droppedFrames":1,"idleWaitMs":16,"refreshMs":8.3,"pixelRatio":2,"mapZoom":11,"firstEntryIncludesLoad":false},
{"scene":"한반도 전체","firstFrameMs":[23555,277,182,233,174],"firstFrameMedian":233,"frameP50":8.3,"frameP95":8.6,"frames":203,"idleRenders":0,"trailingRenders":0,"idleBaseP50":8.3,"idleBaseP95":8.8,"idleBaseRenders":0,"droppedFrames":2,"idleWaitMs":69,"refreshMs":8.3,"pixelRatio":2,"mapZoom":6.5,"firstEntryIncludesLoad":false}],
"B": [
{"scene":"대구 시내","firstFrameMs":[692,739,512,392,426],"firstFrameMedian":512,"frameP50":8.3,"frameP95":8.6,"frames":600,"idleRenders":0,"trailingRenders":0,"idleBaseP50":8.3,"idleBaseP95":8.7,"idleBaseRenders":0,"droppedFrames":1,"idleWaitMs":5,"refreshMs":8.3,"pixelRatio":2,"mapZoom":11,"firstEntryIncludesLoad":true},
{"scene":"대관령","firstFrameMs":[617,639,440,408,378],"firstFrameMedian":440,"frameP50":8.3,"frameP95":8.6,"frames":601,"idleRenders":0,"trailingRenders":0,"idleBaseP50":8.3,"idleBaseP95":8.8,"idleBaseRenders":0,"droppedFrames":0,"idleWaitMs":7,"refreshMs":8.3,"pixelRatio":2,"mapZoom":11,"firstEntryIncludesLoad":false},
{"scene":"한반도 전체","firstFrameMs":[649,572,518,561,539],"firstFrameMedian":561,"frameP50":8.3,"frameP95":8.6,"frames":601,"idleRenders":0,"trailingRenders":0,"idleBaseP50":8.3,"idleBaseP95":8.9,"idleBaseRenders":0,"droppedFrames":0,"idleWaitMs":9,"refreshMs":8.3,"pixelRatio":2,"mapZoom":6.5,"firstEntryIncludesLoad":false}]}
```
(`definition`과 `renderer`는 모든 항목이 위 표와 같아 원문에서 뺐다.)

## 9. B4 재측정: 첫 장면 개선 뒤 (2026-12-17)

8절 이후 B안 첫 장면을 고쳤다(`7a0bb79`: 필요한 세밀도 타일 한꺼번에 요청, PNG 해독 한 번). 8절 측정과 그 뒤 한 번의 B안 측정은 브라우저에 남은 이전 `terrain.js`로 돌았다. 그래서 우리 JS를 `no-cache`로 바꾸고(`114070e`) 다시 쟀다.

| 항목 | 내용 |
| --- | --- |
| 브라우저 / GPU | 8절과 같은 Chrome, `Intel(R) Iris(R) Xe Graphics (0x0000A7A0)` |
| 캐시 | 개발자 도구 Disable cache 켬. A안·B안 같은 조건 |
| 주사 간격 / 정지 기준선 | 8.3 ms / idleBaseP50 8.3 ms (유효) |
| 새 코드 확인 | B안 콘솔에 `/dem16` 404 없음 |

같은 Chrome에서 Intel 그래픽으로 잰 측정 중, Edge에서 소프트웨어 렌더러(`Microsoft Basic Render Driver`)로 잰 A안 1회는 프레임이 33~50 ms로 무효라 뺐다.

| 장면 | A안 1회 / 2회 첫 장면 (ms) | B안 첫 장면 (ms) | 8절 B안 (ms) | frameP95 A / B (ms) | 놓친 프레임 A / B |
| --- | --- | --- | --- | --- | --- |
| 대구 시내 | 221 / 330 | 385 | 512 | 8.6·8.8 / 8.8 | 2·2 / 0 |
| 대관령 | 198 / 358 | 303 | 440 | 8.7·8.8 / 8.6 | 0·0 / 0 |
| 한반도 전체 | 178 / 237 | 456 | 561 | 8.5·8.8 / 8.7 | 0·2 / 0 |

- 개선으로 B안 첫 장면이 19~31% 빨라졌다(8절 대비. 8절은 캐시가 있던 조건이라 정확한 비교는 아니다).
- 대관령은 A안 두 측정 사이(198~358)에 들어 비긴 셈이다. 대구 시내와 한반도 전체는 A안 두 측정보다 모두 느리다. 한반도 전체는 약 2배 느리다.
- 움직임은 두 안 모두 120Hz 주사 간격에 붙어 같다. 놓친 프레임은 B안이 0으로 조금 낫다.
- **판정: B4 통과 기준(기준 장면 3개 모두 A안보다 빠를 것)에 미달.** 기획서 규칙에 따르면 A안을 남긴다.

원문(`definition`·`renderer` 생략, 모두 위 표와 같음):

```json
{"A_run2": [
{"scene":"대구 시내","firstFrameMs":[577,360,330,324,266],"firstFrameMedian":330,"frameP50":8.3,"frameP95":8.8,"frames":599,"idleRenders":0,"trailingRenders":1,"idleBaseP50":8.3,"idleBaseP95":8.7,"idleBaseRenders":0,"droppedFrames":2,"idleWaitMs":6,"refreshMs":8.3,"pixelRatio":2,"mapZoom":11,"firstEntryIncludesLoad":true},
{"scene":"대관령","firstFrameMs":[396,465,293,358,272],"firstFrameMedian":358,"frameP50":8.3,"frameP95":8.8,"frames":601,"idleRenders":0,"trailingRenders":1,"idleBaseP50":8.3,"idleBaseP95":8.8,"idleBaseRenders":0,"droppedFrames":0,"idleWaitMs":6,"refreshMs":8.3,"pixelRatio":2,"mapZoom":11,"firstEntryIncludesLoad":false},
{"scene":"한반도 전체","firstFrameMs":[235,210,245,237,270],"firstFrameMedian":237,"frameP50":8.3,"frameP95":8.8,"frames":599,"idleRenders":0,"trailingRenders":1,"idleBaseP50":8.3,"idleBaseP95":8.5,"idleBaseRenders":0,"droppedFrames":2,"idleWaitMs":7,"refreshMs":8.3,"pixelRatio":2,"mapZoom":6.5,"firstEntryIncludesLoad":false}],
"A_run1": [
{"scene":"대구 시내","firstFrameMs":[566,330,221,191,193],"firstFrameMedian":221,"frameP95":8.6,"droppedFrames":2},
{"scene":"대관령","firstFrameMs":[259,309,184,183,198],"firstFrameMedian":198,"frameP95":8.7,"droppedFrames":0},
{"scene":"한반도 전체","firstFrameMs":[229,214,165,167,178],"firstFrameMedian":178,"frameP95":8.5,"droppedFrames":0}],
"B": [
{"scene":"대구 시내","firstFrameMs":[520,385,432,355,290],"firstFrameMedian":385,"frameP50":8.3,"frameP95":8.8,"frames":601,"idleRenders":0,"trailingRenders":0,"idleBaseP50":8.3,"idleBaseP95":8.5,"idleBaseRenders":0,"droppedFrames":0,"idleWaitMs":12,"refreshMs":8.3,"pixelRatio":2,"mapZoom":11,"firstEntryIncludesLoad":true},
{"scene":"대관령","firstFrameMs":[376,399,260,298,303],"firstFrameMedian":303,"frameP50":8.3,"frameP95":8.6,"frames":601,"idleRenders":0,"trailingRenders":0,"idleBaseP50":8.3,"idleBaseP95":8.6,"idleBaseRenders":0,"droppedFrames":0,"idleWaitMs":15,"refreshMs":8.3,"pixelRatio":2,"mapZoom":11,"firstEntryIncludesLoad":false},
{"scene":"한반도 전체","firstFrameMs":[567,559,456,409,405],"firstFrameMedian":456,"frameP50":8.3,"frameP95":8.7,"frames":601,"idleRenders":0,"trailingRenders":0,"idleBaseP50":8.3,"idleBaseP95":8.8,"idleBaseRenders":0,"droppedFrames":0,"idleWaitMs":5,"refreshMs":8.3,"pixelRatio":2,"mapZoom":6.5,"firstEntryIncludesLoad":false}]}
```
(A_run1은 화면에 보인 값만 옮겼다.)

## 10. B4 재측정 2: 텍스처 지우기 개선 뒤 (2026-12-18)

9절 이후 B안을 한 번 더 고쳤다(`bb105ff`). 첫 장면 시간을 나눠 재니(`stats().tl`), 받기·해독·올리기보다 256층 텍스처 배열을 처음 쓸 때 WebGL이 통째로 0으로 지우는 비용(약 180ms)이 컸다. B안은 진입마다 새 문맥을 만들어 이 비용을 매번 치렀다. 이제 문맥과 텍스처 배열을 재진입 때 다시 쓰고, 처음 만들 때는 지우기가 타일 받기와 겹치게 했다. 고도 범위표(`/dem16/ranges`)도 더했다.

이번에는 Claude가 ego-browser(Chromium)로 직접 쟀다. A안과 B안을 같은 창에서 B → A → B 순서로 연달아 쟀다.

| 항목 | 내용 |
| --- | --- |
| GPU | `ANGLE (Intel, Intel(R) Iris(R) Xe Graphics (0x0000A7A0) Direct3D11 vs_5_0 ps_5_0, D3D11)` (사용자 Chrome과 같음) |
| 창 / 배율 | 1037×716 CSS 화소, 배율 2 (사용자 측정보다 작은 창) |
| 주사 간격 / 정지 기준선 | 8.3 ms / idleBaseP50 8.3 ms (유효) |
| B안 `/dem16` 404 | 0 |

| 장면 | A안 첫 장면 중앙값 (ms) | B안 1회 / 2회 (ms) | frameP95 A / B (ms) | 놓친 프레임 A / B |
| --- | --- | --- | --- | --- |
| 대구 시내 | 286 | **117 / 133** | 8.5 / 8.5·8.8 | 11 / 13·8 |
| 대관령 | 292 | **141 / 171** | 8.5 / 8.5·8.9 | 12 / 10·7 |
| 한반도 전체 | 304 | **204 / 265** | 8.5 / 8.6·9.3 | 10 / 3·14 |

- 첫 장면은 B안이 두 측정 모두 세 장면에서 A안보다 빠르다(대구 2.2~2.4배, 대관령 1.7~2.1배, 한반도 전체 1.15~1.5배).
- 첫 진입(본체 받기 포함) 첫 회: A안 1,267 ms(MapLibre 본체 포함), B안 389·690 ms.
- 움직임은 두 안 모두 120Hz 주사 간격에 붙어 같다. 놓친 프레임이 두 안 모두 8~14로 9절(0~2)보다 많은데, 측정 브라우저 환경 탓으로 보이며 두 안의 차이는 없다.
- **판정: B4 통과 기준(기준 장면 3개 모두 A안보다 빠를 것) 충족.**

**판정에 함께 적어 둘 점**
- B안 이득의 상당 부분은 "3D를 다시 들어올 때 WebGL 문맥을 다시 만들지 않기"에서 나왔다. A안은 진입마다 `new maplibregl.Map`을 만들고 나갈 때 `map.remove()`로 지운다. A안도 지도를 지우지 않고 숨겨 두면 비슷하게 빨라질 수 있으며, 이번 비교는 그렇게 바꾼 A안과 겨룬 것이 아니다.
- 한반도 전체는 차이가 가장 작다(2회차 265 vs 304).
- 창이 사용자 측정보다 작아 타일 수가 적다. 큰 창에서는 수치가 달라질 수 있다.

원문(요약 필드):

```json
{"A":[{"scene":"대구 시내","ff":[1267,318,256,276,286],"med":286,"p50":8.3,"p95":8.5,"drop":11,"idle":0,"base":8.3,"refresh":8.3,"zoom":11},{"scene":"대관령","ff":[364,314,283,292,269],"med":292,"p50":8.3,"p95":8.5,"drop":12,"idle":0,"base":8.3,"refresh":8.3,"zoom":11},{"scene":"한반도 전체","ff":[457,301,304,295,313],"med":304,"p50":8.3,"p95":8.5,"drop":10,"idle":0,"base":8.3,"refresh":8.3,"zoom":6.5}],
"B1":[{"scene":"대구 시내","ff":[389,156,117,107,110],"med":117,"p50":8.3,"p95":8.5,"drop":13,"idle":0,"base":8.3,"refresh":8.3,"zoom":11},{"scene":"대관령","ff":[193,165,138,138,141],"med":141,"p50":8.3,"p95":8.5,"drop":10,"idle":0,"base":8.3,"refresh":8.3,"zoom":11},{"scene":"한반도 전체","ff":[314,231,204,184,152],"med":204,"p50":8.3,"p95":8.6,"drop":3,"idle":0,"base":8.3,"refresh":8.3,"zoom":6.5}],
"B2":[{"scene":"대구 시내","ff":[690,546,133,119,117],"med":133,"p95":8.8,"drop":8,"idle":0,"base":8.3},{"scene":"대관령","ff":[201,185,171,161,147],"med":171,"p95":8.9,"drop":7,"idle":0,"base":8.3},{"scene":"한반도 전체","ff":[265,272,269,253,248],"med":265,"p95":9.3,"drop":14,"idle":0,"base":8.3}]}
```

## 11. 공정 비교: 두 안 모두 지도를 다시 쓰는 조건 (2026-12-18)

10절의 B안 이득은 상당 부분 "재진입 때 WebGL 문맥을 다시 만들지 않기"에서 나왔다. 그래서 A안도 같은 조건으로 바꿨다(`5c77b2b`). 나갈 때 지도를 지우지 않고, 다시 들어오면 바탕·고도 타일 캐시를 비운 뒤 새 시점으로 옮긴다. 첫 장면은 그 뒤 첫 `idle`이다. 두 안 모두 문맥·셰이더는 다시 쓰고, 타일은 진입마다 새로 받아 올린다.

ego-browser(Chromium)로 같은 창에서 A → B → A → B 순서로 쟀다.

| 항목 | 내용 |
| --- | --- |
| GPU | `ANGLE (Intel, Intel(R) Iris(R) Xe Graphics (0x0000A7A0) Direct3D11 vs_5_0 ps_5_0, D3D11)` |
| 창 / 배율 | 1037×716 CSS 화소, 배율 2 |
| 주사 간격 / 정지 기준선 | 8.3 ms / idleBaseP50 8.3 ms (유효) |

| 장면 | A안 1회 / 2회 (ms) | B안 1회 / 2회 (ms) | 빠른 쪽 |
| --- | --- | --- | --- |
| 대구 시내 | 202 / 222 | **135 / 147** | B (약 1.5배) |
| 대관령 | 215 / 229 | **156 / 157** | B (약 1.4배) |
| 한반도 전체 | **138 / 117** | 212 / 241 | A (약 1.5~2배) |

- 움직임(frameP95 8.5~8.9 ms), 정지 후 그리기 0, 놓친 프레임 0~4는 두 안이 같다.
- A안도 지도를 다시 쓰자 10절보다 빨라졌다(대구 286 → 202~222, 한반도 전체 304 → 117~138).
- **판정: 같은 조건에서는 B안이 한반도 전체 장면에서 진다. B4 통과 기준(기준 장면 3개 모두 A안보다 빠를 것)에 미달.**
- 한반도 전체에서 B안이 느린 까닭은 아직 재지 않았다. 낮은 확대에서 B안은 화소 오차 2px 기준으로 z7~z9 타일 23장을 고르는데, A안은 더 거친 타일을 쓰는 것으로 보인다(추정).

원문(요약 필드):

```json
{"A1":[{"s":"대구 시내","ff":[631,272,202,197,190],"med":202,"p95":8.5,"drop":3},{"s":"대관령","ff":[385,245,203,215,199],"med":215,"p95":8.5,"drop":4},{"s":"한반도 전체","ff":[246,154,138,105,99],"med":138,"p95":8.5,"drop":1}],
"B1":[{"s":"대구 시내","ff":[550,154,135,125,120],"med":135,"p95":8.9,"drop":2},{"s":"대관령","ff":[226,178,149,117,156],"med":156,"p95":8.6,"drop":1},{"s":"한반도 전체","ff":[225,256,212,211,200],"med":212,"p95":8.8,"drop":0}],
"A2":[{"s":"대구 시내","ff":[565,240,190,222,185],"med":222,"p95":8.5,"drop":1},{"s":"대관령","ff":[272,265,204,228,229],"med":229,"p95":8.5,"drop":2},{"s":"한반도 전체","ff":[215,156,117,116,115],"med":117,"p95":8.5,"drop":1}],
"B2":[{"s":"대구 시내","ff":[569,154,137,121,147],"med":147,"p95":8.5,"drop":2},{"s":"대관령","ff":[221,188,157,151,142],"med":157,"p95":8.8,"drop":0},{"s":"한반도 전체","ff":[257,257,223,241,206],"med":241,"p95":8.6,"drop":1}]}
```
(모든 항목 idleRenders 0, idleBaseP50 8.3.)

## 12. 한반도 장면 개선 뒤 공정 비교 (2026-12-18)

11절에서 B안이 진 한반도 전체 장면을 진단했다. 같은 장면에서 A안(MapLibre)은 바탕 z7~8 15장에 고도 z6 4장을 받았다. 고도 요청은 작업자 스레드에서 나가 페이지 측정에는 안 잡히고 서버 기록으로 확인했다. B안은 바탕 z6~z9 35장에 고도 z8 약 30장으로, 요청이 4배였다. 두 가지를 MapLibre와 같은 기준으로 맞췄다.

- `768c3de` 고도를 바탕보다 두 단계 거친 타일에서 가져온다(MapLibre 지형과 같은 차이). 바탕이 z11에서 멈추므로 z11은 고도도 z11이다. 한반도 전체 고도 요청: 약 30 → 3~5장.
- `84cb960` 세밀도 기준: 바탕 화소 하나가 화면 √2 CSS 화소까지(MapLibre의 확대 단계 반올림과 같음). 이전 기준은 배율 2 화면에서 1 CSS 화소였다. 한반도 전체 바탕: z6~z9 25장 → z7~z8 18장.
- 동시 받기 8 → 16(MapLibre 기본값)도 시험했지만 차이가 뚜렷하지 않아 되돌렸다.

측정은 ego-browser(같은 GPU·창 1037×716·배율 2), A → B 교대, 두 안 모두 지도·문맥 재사용에 타일은 새로 받는 조건(11절과 같음)이다.

| 장면 | 11절 A / B (ms) | 고도 분리 뒤 A / B | 세밀도 기준 뒤 A / B | 동시 받기 16(되돌림) A / B |
| --- | --- | --- | --- | --- |
| 대구 시내 | 202·222 / 135·147 | 197·199 / 127·133 | 202·192 / **140·139** | 202·207 / 139·134 |
| 대관령 | 215·229 / 156·157 | 241·232 / 154·161 | 226·240 / **149·154** | 228·245 / 151·142 |
| 한반도 전체 | 138·117 / 212·241 | 139·126 / 162·190 | **124·131** / 134·141 | 121·118 / 146·128 |

- 한반도 전체에서 B안이 1.5~2배 느리던 차이가 약 8%(10 ms 안팎)로 줄었다. 그래도 네 번 모두 A안이 빠르다.
- 대구·대관령은 계속 B안이 약 1.4~1.6배 빠르다. 움직임(frameP95 8.5~9.7 ms), 정지 후 그리기 0은 두 안이 같다.
- **판정: B4 통과 기준(기준 장면 3개 모두 A안보다 빠를 것)에 여전히 미달(한반도 전체).**
- 남은 차이: B안은 한반도 전체에서 바탕 23장과 고도·뿌리까지 약 30건을 요청하고, A안은 약 19건이다. 마지막 요청이 첫 장면 직전에 나가 받기가 여러 차례로 나뉜다(서버 응답은 10 ms 안쪽).

원문(첫 장면 ms, 5회):

```json
{"고도 분리 뒤":{"A1":{"대구 시내":[512,250,197,174,184],"대관령":[317,291,230,241,232],"한반도 전체":[224,164,139,115,124]},"B1":{"대구 시내":[574,146,124,127,104],"대관령":[161,177,154,142,150],"한반도 전체":[214,176,162,151,155]},"A2":{"대구 시내":[448,271,199,182,192],"대관령":[280,280,232,217,214],"한반도 전체":[150,149,126,115,116]},"B2":{"대구 시내":[486,171,126,132,133],"대관령":[168,174,161,140,134],"한반도 전체":[212,190,206,165,165]}},
"세밀도 기준 뒤":{"A1":{"대구 시내":[448,271,202,199,191],"대관령":[305,260,207,225,226],"한반도 전체":[242,140,124,113,117]},"B1":{"대구 시내":[528,173,140,133,138],"대관령":[175,168,149,146,128],"한반도 전체":[163,164,134,132,124]},"A2":{"대구 시내":[418,191,190,195,192],"대관령":[313,268,234,240,210],"한반도 전체":[256,131,132,108,109]},"B2":{"대구 시내":[518,138,139,149,123],"대관령":[178,174,154,129,141],"한반도 전체":[151,169,141,130,130]}},
"동시 받기 16":{"A1":{"대구 시내":[401,271,192,185,202],"대관령":[319,276,228,223,221],"한반도 전체":[226,177,119,116,121]},"B1":{"대구 시내":[659,143,139,127,102],"대관령":[201,204,139,146,151],"한반도 전체":[161,163,146,134,130]},"A2":{"대구 시내":[435,272,201,192,207],"대관령":[362,261,223,245,201],"한반도 전체":[266,194,112,112,118]},"B2":{"대구 시내":[602,138,132,134,126],"대관령":[186,207,139,129,142],"한반도 전체":[160,177,128,126,121]}}}
```
(모든 측정 idleRenders 0, idleBaseP50 8.3.)

## 13. 사용자 평가 반영 뒤 재측정 (2026-12-18)

사용자 평가(직접 써 봄):
- A안은 확대·축소가 더 자연스럽고 빠르지만, 지도의 다른 곳으로 옮기면 일부 로딩이 보인다.
- B안은 옮길 때 로딩 없이 자연스럽지만, 확대하면 텍스처가 뭉개진다.

원인과 수정(`c4c7038`):
- 뭉개짐: B안 바탕이 z11에서 멈췄다(MapLibre 바탕은 z19까지). 바탕을 z18까지 받고 고도는 z11까지(바탕 - 2) 쓴다. 고도 화소 한 칸에 정점이 여럿 들어가므로 정점 셰이더가 고도를 쌍선형으로 읽는다. 카메라 최소 거리 500 → 150m.
- 휠: 한 번에 거리를 바꾸던 것을, 약 0.4초에 걸쳐 목표 거리로 다가가며 커서 아래 지점을 제자리에 두게 했다(MapLibre 방식).
- ego-browser에서 휠 한 번에 거리가 18262 → 11618m로 매 프레임 부드럽게 줄었다. 대관령을 가까이 확대했을 때 z12~z14 바탕이 선명하고 지형에 계단이 없음을 화면으로 확인했다.
- A안이 옮길 때 로딩이 보이는 까닭: B안은 거친 뿌리 타일(z6)을 늘 받아 두고, 새 타일이 오기 전에 가장 가까운 조상 타일로 대신 그린다. MapLibre는 새로 보이는 곳에 대신 그릴 타일이 없을 때가 있다(코드에서 확인, 측정하지 않음).

측정은 12절과 같은 조건(ego-browser, A → B 교대 두 번, 두 안 모두 지도 재사용·타일 새로 받기)이다.

| 장면 | A안 1회 / 2회 (ms) | B안 1회 / 2회 (ms) |
| --- | --- | --- |
| 대구 시내 | 206 / 231 | **158 / 199** |
| 대관령 | 190 / 203 | **177 / 176** |
| 한반도 전체 | **134 / 110** | 344 / 136 |

- 대구·대관령은 여전히 B안이 빠르지만 차이가 줄었다(약 1.4~1.5배 → 1.1~1.3배). B안이 이제 z12 이상 바탕도 받기 때문이다.
- B안 한반도 전체 1회차(344)는 5회 중 앞 3회가 344~509로 튀었다. 2회차는 136이다. 처음 받는 바탕 타일을 서버가 OSM에서 가져오는 시간이 섞인 것으로 보이나 확인하지 않았다.
- B안 대구 첫 회 916, 대관령 첫 회 459도 처음 받는 z12+ 타일 때문으로 보인다.
- A안 2회차 대구 frameP95 15.1·놓친 프레임 29는 그 회차에만 나온 튐이다.
- **판정: 한반도 전체에서 A안이 빨라 B4 통과 기준에는 여전히 미달.** 다만 첫 장면 차이는 모든 장면에서 수십 ms 안쪽이고, 남은 차이는 사용 감각(확대 품질, 이동 시 로딩)에서 갈린다.

원문(첫 장면 ms, 5회):

```json
{"A1":{"대구 시내":[546,224,206,203,200],"대관령":[221,260,190,190,175],"한반도 전체":[180,158,134,106,108]},
"B1":{"대구 시내":[916,193,144,139,158],"대관령":[459,221,177,168,177],"한반도 전체":[344,485,509,138,135]},
"A2":{"대구 시내":[401,253,191,231,202],"대관령":[271,203,177,203,171],"한반도 전체":[224,164,107,110,107]},
"B2":{"대구 시내":[552,208,199,159,148],"대관령":[216,214,172,176,172],"한반도 전체":[219,216,136,131,135]}}
```
(frameP95는 A2 대구 15.1을 빼면 모두 8.5~8.6, idleRenders 0, idleBaseP50 8.3.)

## 14. 결정: B안을 기본으로, A안은 보존 (2026-12-18)

- 기준 장면 첫 장면은 두 안이 수십 ms 안쪽으로 비슷하다(13절). B4의 "세 장면 모두 A안보다 빠를 것"에는 한반도 전체에서 미달이다.
- 사용자가 두 안을 직접 써 봤다. A안은 확대·축소가 자연스러웠지만 다른 곳으로 옮길 때 로딩이 보였다. B안은 옮길 때 로딩이 없었다. B안의 약점(확대 시 뭉개짐, 휠 확대)은 `c4c7038`에서 고쳤다.
- 사용자 결정: **B안을 기본 3D 엔진으로 쓰고, A안은 지우지 않고 보존한다.** 기본 주소의 3D 버튼은 B안을 쓴다. `?engine=a`를 붙이면 A안을 쓴다. 측정 도구(`runMeasure`)는 두 안 모두에서 그대로 쓸 수 있다.

## 15. 3D 바탕·지명 교체 뒤 (2026-12-18, ego-browser, Iris Xe, 120Hz)

- 바탕을 서버가 그린 글자 없는 지도로, 지명을 화면에 세운 글자로 바꿨다(README 3D 지도 절).
- 회전(frameP95): 지명을 매 프레임 글자로 그리던 첫 판은 대관령·한반도에서 17ms(120Hz에서 프레임 놓침)였다. 지명을 미리 그린 그림으로 붙이고 산 가림 검사를 프레임당 20개로 나눈 뒤 세 장면 모두 8.5~8.7ms, 지명 그리기는 프레임당 약 2.4ms.
- 첫 장면: 같은 새 엔진에서 새 바탕과 OSM 바탕(`&base=osm`)을 번갈아 세 번 잰 대관령 중앙값은 114/102, 320/319, 105/155ms. 바탕 종류보다 회차(PC 상태) 차이가 훨씬 크다. main 엔진과 번갈아 잰 대관령은 main 220/233/125, 새 엔진 290/274/254로 새 엔진이 늦게 나왔지만, 위처럼 회차마다 100~320ms를 오가서 차이를 확정하지 못했다. 지명은 첫 장면이 끝난 뒤에 받으므로 첫 장면 시간에 들어가지 않는다.
- 처음 보는 지역은 서버가 바탕을 그리느라 첫 장면이 수 초 걸린다(타일 하나 20~300ms). 한 번 그린 타일은 디스크에서 바로 나온다.
