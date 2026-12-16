# 여행 루트 대시보드 (MVP)

집에서 목적지까지 경로를 잡고, 규칙 프리셋에 따라 주유소·식당·숙소 후보를 고른다.

## 설치 (서버 PC, PowerShell)
```powershell
cd travelroute
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --host (tailscale ip -4) --port 8000
```
접속: `http://<서버 Tailscale IP>:8000`
테스트: `python -m pytest -q`

화면에 로그인이 없으므로 `--host 0.0.0.0`은 쓰지 않는다. 공인 IP에 직결된 PC에서는 인터넷에 공개된다.

## 키 준비
- 공유 파일 `~/claude/key.env`에 값 입력 (이 폴더의 `key.env`에 값을 넣으면 그 값이 우선): `kakao_rest_api`(사용), `kakao_javascript`·`kakao_native`(현재 미사용, 보관), `opinet_api`(사용)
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
