"""화면 자동 점검 (G5·G9·G10). 사용: python tools/check_ui.py [--headed]

- 127.0.0.1:8711에 uvicorn을 띄우고(끝나면 종료) 설치된 Edge(channel="msedge")로 점검한다.
- /tiles, /dem, POST /api/plan, PUT /api/presets/_현재 는 tools/fixtures 의 고정 자료로 응답한다.
- 127.0.0.1:8711 이 아닌 요청은 기록 후 abort. 판정은 표준출력 + tools/out/check_ui.json, 캡처는 tools/out/*.png.
- 미달이 하나라도 있으면 종료 코드 1.
"""
import json
import math
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tools" / "fixtures"
OUT = ROOT / "tools" / "out"
PORT = 8711
HOST = f"127.0.0.1:{PORT}"
BASE_COMMIT = "921d29b"
TIMEOUT = 90_000


def make_fixtures():
    """고정 자료를 한 번 만들어 저장한다(있으면 건너뜀). 지우고 다시 돌리면 같은 결과가 나온다."""
    FIX.mkdir(parents=True, exist_ok=True)
    import numpy as np
    from PIL import Image
    if not (FIX / "tile.png").exists():  # 바탕 타일: 연한 갈색 + 테두리선
        a = np.full((256, 256, 3), (242, 239, 233), np.uint8)
        a[0, :] = a[:, 0] = (200, 190, 170)
        Image.fromarray(a).save(FIX / "tile.png")
    if not (FIX / "dem.png").exists():  # terrarium 합성 지형: 타일마다 같은 봉우리 하나(가장자리 50m, 중앙 1550m)
        u = np.linspace(0, 1, 256)
        h = 50 + 1500 * (np.sin(np.pi * u)[:, None] * np.sin(np.pi * u)[None, :]) ** 2
        v = h + 32768                                    # 고도 = R*256 + G + B/256 - 32768
        r = np.floor(v / 256); g = np.floor(v % 256); b = np.floor((v - np.floor(v)) * 256)
        Image.fromarray(np.dstack([r, g, b]).astype(np.uint8)).save(FIX / "dem.png")
    if not (FIX / "plan.json").exists():
        (FIX / "plan.json").write_text(json.dumps(_plan(), ensure_ascii=False), encoding="utf-8")


def _plan():
    a, b = (128.60, 35.87), (128.75, 37.69)   # 대구 -> 대관령
    path = [[round(a[0] + (b[0] - a[0]) * t + 0.03 * math.sin(t * 25), 5), round(a[1] + (b[1] - a[1]) * t, 5)]
            for t in [i / 40 for i in range(41)]]

    def hav(p, q):
        r = 6371000; f1, f2 = math.radians(p[1]), math.radians(q[1]); dl = math.radians(q[0] - p[0])
        h = math.sin((f2 - f1) / 2) ** 2 + math.cos(f1) * math.cos(f2) * math.sin(dl / 2) ** 2
        return 2 * r * math.asin(math.sqrt(h))
    seg = [hav(path[i], path[i + 1]) for i in range(40)]
    total = sum(seg)
    dist, elev, pts, k = [], [], [], 0
    for d in range(0, int(total) + 1, 60):   # 60m 간격
        while k < 39 and sum(seg[:k + 1]) < d:
            k += 1
        s0 = sum(seg[:k]); f = (d - s0) / seg[k]
        pts.append([round(path[k][0] + (path[k + 1][0] - path[k][0]) * f, 5), round(path[k][1] + (path[k + 1][1] - path[k][1]) * f, 5)])
        fr = d / total
        dist.append(d); elev.append(round(150 + 900 * fr + 120 * math.sin(fr * 40), 1))

    def at(i, dx=0.01, dy=0.01):
        return path[i][1] + dy, path[i][0] + dx
    cs = lambda name, i, **kw: {"name": name, "lat": at(i)[0], "lng": at(i)[1], "dist_m": 300 + i * 10, **kw}
    return {
        "summary": {"km": round(total / 1000, 1), "drive_min": 230, "days": 2},
        "origin": [a[0], a[1], "대구"], "destination": [b[0], b[1], "대관령"],
        "fuel": [{"limit_km": 90.0, "needed": True, "candidates": [
            {**cs("가짜주유소A", 12, price=1650, route_km=88.0, id="g1", brand="SKE")},
            {**cs("가짜주유소B", 14, price=1670, route_km=90.5, id="g2", brand="GSC")}]}],
        "meals": [{"day": 1, "time": "12:00", "clock": "2026-01-01T12:00", "drive_sec": 7200, "point": [128.65, 36.3],
                   "route_km": 100.0, "candidates": [cs("가짜식당A", 20, url="https://example.com/a"), cs("가짜식당B", 22)]}],
        "lodging": [{"night": 1, "point": [128.7, 36.9], "route_km": 160.0,
                     "candidates": [cs("가짜숙소A", 30, url="https://example.com/l"), cs("가짜숙소B", 32)]}],
        "path": path,
        "profile": {"step_m": 60, "dist_m": dist, "elev_m": elev, "path": pts},
    }


def wait_server():
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://{HOST}/", timeout=1).read(1)
            return
        except Exception:
            time.sleep(0.2)
    raise RuntimeError("서버가 뜨지 않음")


class Report:
    def __init__(self): self.items = []

    def add(self, id_, name, ok, evidence):
        self.items.append({"id": id_, "name": name, "result": "통과" if ok else "미달", "evidence": evidence})
        print(f"[{'통과' if ok else '미달'}] {id_} {name} — {evidence}", flush=True)


def run(headed):
    from playwright.sync_api import sync_playwright
    make_fixtures()
    OUT.mkdir(parents=True, exist_ok=True)
    tile, dem, plan = [(FIX / n).read_bytes() for n in ("tile.png", "dem.png", "plan.json")]
    rep = Report(); reqs = []; external = []

    def handler(route):
        u = route.request.url
        from urllib.parse import urlparse
        p = urlparse(u)
        if p.netloc != HOST:
            external.append(u); return route.abort()
        if p.path.startswith("/tiles/"):
            return route.fulfill(status=200, content_type="image/png", body=tile)
        if p.path.startswith("/dem/"):
            return route.fulfill(status=200, content_type="image/png", body=dem)
        if p.path == "/api/plan" and route.request.method == "POST":
            return route.fulfill(status=200, content_type="application/json", body=plan)
        if p.path.startswith("/api/presets/") and route.request.method == "PUT":  # 저장소 오염 방지
            return route.fulfill(status=200, content_type="application/json", body='{"saved":"_현재"}')
        route.continue_()

    with sync_playwright() as pw:
        br = pw.chromium.launch(channel="msedge", headless=not headed,
                                args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        ctx = br.new_context(viewport={"width": 1280, "height": 800})
        ctx.route("**/*", handler)
        page = ctx.new_page()
        page.set_default_timeout(TIMEOUT)
        errs = []
        page.on("request", lambda r: reqs.append(r.url))
        page.on("pageerror", lambda e: errs.append(str(e)))
        ev = page.evaluate

        # ---------- G5 ----------
        try:
            page.goto(f"http://{HOST}/", wait_until="load")
            page.wait_for_selector("#go"); page.wait_for_timeout(1500)
            snap = list(reqs)
            mp = [u for u in snap if "/static/vendor/maplibre/" in u]
            rep.add("G5a", "첫 화면 MapLibre 요청 0건", not mp, f"{len(mp)}건")
            rep.add("G5b", "첫 화면 외부 요청 0건", not external, f"{len(external)}건 {external[:3]}")
            js = [u for u in snap if u.split("?")[0].rsplit("/", 1)[-1] in ("map3d.js", "profile.js", "debug.js")]
            rep.add("G5c", "첫 화면 map3d/profile/debug.js 요청 0건", not js, f"{len(js)}건 {js}")
            old = subprocess.run(["git", "show", f"{BASE_COMMIT}:app/static/index.html"], cwd=ROOT, capture_output=True).stdout
            new = (ROOT / "app/static/index.html").read_bytes()
            lf = lambda b: b.replace(b"\r\n", b"\n")
            diff = len(lf(new)) - len(lf(old))
            rep.add("G5d", "index.html 증가량 <= 6000B(LF)", diff <= 6000, f"기준 {len(lf(old))}B, 현재 {len(lf(new))}B, 증가 {diff}B")
        except Exception as e:
            rep.add("G5", "첫 화면 점검 실행", False, f"예외 {type(e).__name__}: {str(e)[:200]}")

        # ---------- G9 ----------
        n = 0
        try:
            page.click("#go")
            page.wait_for_function("window.lastPlan && window.markers2d && window.markers2d.length > 0")
            n = ev("planMarkers(lastPlan).length"); n2 = ev("markers2d.length")
            rep.add("G9a", "2D 후보 수 = planMarkers 수", n > 0 and n == n2, f"planMarkers {n}, markers2d {n2}")
            page.wait_for_timeout(800)
            page.screenshot(path=str(OUT / "01_2d_result.png"))
            # 2D 팝업 클릭
            box = page.locator("#map").bounding_box()
            pt = ev("(()=>{const p=map2d.latLngToContainerPoint([markers2d[0].getLatLng().lat,markers2d[0].getLatLng().lng]);return [p.x,p.y]})()")
            page.mouse.click(box["x"] + pt[0], box["y"] + pt[1])
            page.wait_for_selector(".leaflet-popup-content")
            html2d = ev("document.querySelector('.leaflet-popup-content').innerHTML")
            exp0 = ev("planMarkers(lastPlan)[0].html")
        except Exception as e:
            html2d = exp0 = None
            rep.add("G9", "검색·2D 점검 실행", False, f"예외 {type(e).__name__}: {str(e)[:200]}")
        try:
            page.click("#to3d")
            page.wait_for_function("performance.getEntriesByName('m3d:first-frame').length > 0")
            page.wait_for_function("app3d.m3d && app3d.m3d.getMap() && app3d.m3d.getMap().loaded()")
            page.wait_for_timeout(1000)
            page.screenshot(path=str(OUT / "02_3d_enter.png"))
            has = lambda e: ev(f"(()=>{{const m=app3d.m3d.getMap();return {e}}})()")
            rep.add("G9b", "3D m3d-route 레이어 존재", has("!!m.getLayer('m3d-route')"), "")
            # 경로가 보이게 맞춘 뒤(진입 시 fitBounds) 렌더 피처 수
            nr = has("m.queryRenderedFeatures({layers:['m3d-route']}).length")
            rep.add("G9c", "3D 경로 피처가 화면에 렌더됨", nr > 0, f"렌더 피처 {nr}")
            # 후보: pitch 0으로 전체가 보이게 맞춘 뒤 측정
            ev("""new Promise(r=>{const m=app3d.m3d.getMap();const ps=planMarkers(lastPlan);
              const b=ps.reduce((a,p)=>[Math.min(a[0],p.lng),Math.min(a[1],p.lat),Math.max(a[2],p.lng),Math.max(a[3],p.lat)],[180,90,-180,-90]);
              m.once('idle',r);m.fitBounds([[b[0],b[1]],[b[2],b[3]]],{padding:70,pitch:0,duration:0});})""")
            ids = has("[...new Set(m.queryRenderedFeatures({layers:['m3d-markers']}).map(f=>f.properties.i))].length")
            rep.add("G9d", "3D 후보 고유 수 = planMarkers 수", ids == n and n > 0, f"3D {ids}, planMarkers {n}"
                    + ("" if ids == n else " (화면 밖/겹침 가능성: fitBounds padding 70, pitch 0 후 측정)"))
            # 3D 팝업 클릭
            p3 = has("(()=>{const ps=planMarkers(lastPlan);const q=m.project([ps[0].lng,ps[0].lat]);const r=m.getContainer().getBoundingClientRect();"
                     "return [r.left+q.x,r.top+q.y,document.elementFromPoint(r.left+q.x,r.top+q.y)?.tagName]})()")
            page.mouse.click(p3[0], p3[1])
            page.wait_for_selector(".maplibregl-popup-content")
            # MapLibre는 내용 안에 닫기 버튼을 넣으므로 그것만 뺀다
            html3d = ev("(()=>{const c=document.querySelector('.maplibregl-popup-content').cloneNode(true);"
                        "c.querySelector('.maplibregl-popup-close-button')?.remove();return c.innerHTML})()")
            same = html2d is not None and html2d == html3d
            rep.add("G9e", "같은 후보의 2D·3D 팝업 내용 동일", same,
                    f"2D==3D {same}, 2D==planMarkers[0].html {html2d == exp0}, 클릭 위치 요소 {p3[2]}, 2D {str(html2d)[:60]!r}, 3D {html3d[:60]!r}")
        except Exception as e:
            rep.add("G9", "3D 진입·점검 실행", False, f"예외 {type(e).__name__}: {str(e)[:200]}")

        # ---------- G10 ----------
        try:
            has = lambda e: ev(f"(()=>{{const m=app3d.m3d.getMap();return {e}}})()")
            ok = has("!!m.getLayer('m3d-hillshade') && m.getLayoutProperty('m3d-hillshade','visibility')!=='none'")
            rep.add("G10a", "m3d-hillshade 존재·보임", ok, "")
            e0 = has("m.getTerrain() && m.getTerrain().exaggeration")
            rep.add("G10b", "고도 과장 기본 1.5", e0 == 1.5, f"terrain {e0}, #exag {ev('document.getElementById(\"exag\").value')}")
            vals = {}
            for v in ("1.0", "2.0", "1.5"):
                page.select_option("#exag", v)
                try:
                    page.wait_for_function(f"app3d.m3d.getMap().getTerrain().exaggeration === {v}", timeout=5000)
                except Exception:
                    pass
                vals[v] = has("m.getTerrain().exaggeration")
                if v == "2.0":
                    page.wait_for_timeout(1000)
                    page.screenshot(path=str(OUT / "03_3d_exag2.png"))
            rep.add("G10c", "#exag 1.0·2.0·1.5 전환이 terrain에 반영", all(vals[k] == float(k) for k in vals), f"{vals}")
            pr = ev("(()=>{const e=document.getElementById('profile');const r=e.getBoundingClientRect();"
                    "return [getComputedStyle(e).height,Math.round(r.height),!!e.querySelector('canvas')]})()")
            rep.add("G10d", "#profile 높이 120px(CSS height)·캔버스 존재", pr[0] == "120px" and pr[2],
                    f"CSS height {pr[0]}, 테두리 포함 {pr[1]}px, 캔버스 {pr[2]}")
            # 그래프 hover: 경로 전체가 보이게 한 뒤
            ev("""new Promise(r=>{const m=app3d.m3d.getMap();const p=lastPlan.path;
              const b=p.reduce((a,[x,y])=>[Math.min(a[0],x),Math.min(a[1],y),Math.max(a[2],x),Math.max(a[3],y)],[180,90,-180,-90]);
              m.once('idle',r);m.fitBounds([[b[0],b[1]],[b[2],b[3]]],{padding:70,pitch:0,duration:0});})""")
            cb = page.locator("#profile canvas").bounding_box()
            page.mouse.move(cb["x"] + cb["width"] * 0.5, cb["y"] + cb["height"] * 0.5, steps=4)
            page.wait_for_timeout(1500)
            c3 = lambda: has("[m.queryRenderedFeatures({layers:['m3d-cursor']}).length, m.querySourceFeatures('m3d-cursor').length]")
            on3 = c3()
            on2 = ev("!!window.cursor2d && map2d.hasLayer(cursor2d)")
            page.screenshot(path=str(OUT / "04_profile_hover.png"))
            rep.add("G10e", "그래프 hover -> 3D m3d-cursor 점", on3[0] > 0 or on3[1] > 0, f"렌더 {on3[0]}, 소스 {on3[1]}")
            rep.add("G10f", "그래프 hover -> 2D cursor2d가 지도에 붙음", bool(on2), f"{on2}")
            page.mouse.move(cb["x"] + cb["width"] * 0.5, 300, steps=4)
            page.wait_for_timeout(1500)
            off3 = c3(); off2 = ev("!!window.cursor2d && map2d.hasLayer(cursor2d)")
            rep.add("G10g", "마우스가 나가면 3D·2D 표시가 사라짐", off3 == [0, 0] and not off2, f"3D 렌더/소스 {off3}, 2D 붙음 {off2}")
        except Exception as e:
            rep.add("G10", "G10 점검 실행", False, f"예외 {type(e).__name__}: {str(e)[:200]}")

        if errs:
            print("페이지 오류:", errs[:5])
        br.close()
    return rep, errs, external


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_server()
        rep, errs, external = run("--headed" in sys.argv)
    finally:
        srv.terminate()
        try:
            srv.wait(5)
        except subprocess.TimeoutExpired:
            srv.kill()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "check_ui.json").write_text(json.dumps({"items": rep.items, "page_errors": errs, "external_requests": external},
                                                  ensure_ascii=False, indent=2), encoding="utf-8")
    bad = [i for i in rep.items if i["result"] == "미달"]
    print(f"\n요약: 통과 {len(rep.items) - len(bad)}, 미달 {len(bad)}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
