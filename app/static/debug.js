// 디버그 패널 + runMeasure. index.html이 ?debug=1일 때만 import('/static/debug.js')한다.
// 3D 제어는 window.app3d만 쓴다. 상시 rAF·triggerRepaint 없음(G8 보호).
const SCENES = {
  '대구 시내': { center: [35.87, 128.60], zoom: 11 },
  '대관령': { center: [37.69, 128.75], zoom: 11 },
  '한반도 전체': { center: [36.30, 128.00], zoom: 6.5 }, // zoom = MapLibre 값
};
const sleep = ms => new Promise(r => setTimeout(r, ms));
const median = a => pct(a, 50);
function pct(a, p) { // 가장 가까운 순위법
  const s = [...a].sort((x, y) => x - y);
  return s.length ? s[Math.min(s.length - 1, Math.max(0, Math.ceil(p / 100 * s.length) - 1))] : null;
}
const r1 = v => Math.round(v * 10) / 10;

// ---- 패널: 지도 render 이벤트에서만 갱신 ----
const panel = document.createElement('div');
panel.style.cssText = 'position:fixed;right:6px;bottom:6px;z-index:99999;background:#000c;color:#0f0;font:11px monospace;padding:4px 6px;white-space:pre;pointer-events:none';
panel.textContent = 'debug: 3D 대기';
document.body.appendChild(panel);

let cur = null, last = 0, shown = 0, dts = [], tiles = 0, state = '-';
function show() {
  const m = dts.length ? r1(median(dts)) : '-';
  panel.textContent = `frame ${dts.length ? r1(dts[dts.length - 1]) : '-'}ms (p50 ${m})\ntiles ${tiles} (sourcedata 이벤트 누적)\n${state}`;
}
function attach(map) {
  cur = map; last = 0; dts = []; tiles = 0; state = '그리는 중';
  map.on('render', () => {
    const t = performance.now();
    if (last && t - last < 200) { dts.push(t - last); if (dts.length > 60) dts.shift(); }
    last = t; state = '그리는 중';
    if (t - shown > 500) { shown = t; show(); }
  });
  // ponytail: 'sourcedata'의 e.tile은 공개 이벤트 필드. 내부 sourceCache는 쓰지 않는다.
  map.on('sourcedata', e => { if (e.tile) tiles++; });
  map.on('idle', () => { state = '정지'; last = 0; show(); });
}
// 지도 교체 확인용 1초 타이머: getMap()만 읽고 그리기를 일으키지 않는다.
setInterval(() => {
  const m = window.app3d?.m3d?.getMap?.() || null;
  if (m && m !== cur) attach(m);
  else if (!m && cur) { cur = null; panel.textContent = 'debug: 3D 대기'; }
}, 1000);

// ---- 측정 ----
async function refreshMs() { // 지도 없는 상태에서 rAF 120회 간격 중앙값
  const ts = [];
  await new Promise(res => { const f = t => { ts.push(t); ts.length > 120 ? res() : requestAnimationFrame(f); }; requestAnimationFrame(f); });
  return r1(median(ts.slice(1).map((t, i) => t - ts[i])));
}
function rendererName(map) {
  const c = map.getCanvas();
  const gl = c.getContext('webgl2') || c.getContext('webgl') || document.createElement('canvas').getContext('webgl');
  const e = gl?.getExtension('WEBGL_debug_renderer_info');
  return e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : 'unknown';
}
const once = (map, ev, ms) => new Promise(res => { const t = setTimeout(() => { map.off(ev, h); res(false); }, ms); const h = () => { clearTimeout(t); res(true); }; map.once(ev, h); });

async function measureScene(name) {
  const sc = SCENES[name];
  if (!sc) throw new Error('알 수 없는 장면: ' + name);
  const app = window.app3d;
  try { app.exit(); } catch (e) { /* 3D가 꺼져 있으면 무시 */ }
  const refresh = await refreshMs();
  const includesLoad = !app.m3d; // 본체를 아직 안 받았으면 첫 회에 내려받기 포함
  const firstFrameMs = [];
  for (let i = 0; i < 5; i++) {
    if (i) app.exit();
    performance.clearMarks('m3d:click'); performance.clearMarks('m3d:first-frame');
    await app.enter({ center: sc.center, zoom: sc.zoom + 1 });
    const c = performance.getEntriesByName('m3d:click').pop(), f = performance.getEntriesByName('m3d:first-frame').pop();
    firstFrameMs.push(Math.round(f.startTime - c.startTime));
  }
  const map = app.m3d.getMap();
  if (cur !== map) attach(map); // 1초 타이머를 기다리지 않고 바로 붙임
  if (Math.abs(map.getPitch() - 55) > 0.5) map.jumpTo({ pitch: 55 });
  app.m3d.setExaggeration(1.5);
  const mapZoom = r1(map.getZoom());
  if (!map.loaded()) await once(map, 'idle', 5000); // 이미 idle이면 기다리지 않음(이벤트 놓침 방지)

  // 정지 기준선(보완 15): idle 상태에서 rAF 5초 간격. 이 동안 render가 없어야 기준선이 유효.
  const bs = [];
  let baseRenders = 0;
  const onB = () => baseRenders++;
  map.on('render', onB);
  await new Promise(res => { const f = t => { bs.push(t); t - bs[0] >= 5000 ? res() : requestAnimationFrame(f); }; requestAnimationFrame(f); });
  map.off('render', onB);
  const bd = bs.slice(1).map((t, i) => t - bs[i]);

  // 이동 5초: rAF 간격
  const stamps = [];
  let raf = true;
  const loop = t => { stamps.push(t); if (raf) requestAnimationFrame(loop); };
  requestAnimationFrame(loop);
  // 리스너는 moveend 핸들러 안에서 동기로 건다: _render가 moveend→idle을 한 호출에서 낼 수 있다.
  // 마지막 idle = idle 뒤 200ms 동안 render가 없는 idle(최대 10회). 그 뒤 5초의 render 수가 idleRenders.
  let tEnd = null, idleAt = null, idleRenders = null, trailingRenders = null;
  const idleDone = new Promise(res => {
    const to = setTimeout(res, 40000);
    map.once('moveend', () => {
      tEnd = performance.now(); raf = false; // 이동 구간 rAF 수집 종료
      let n = 0, seen = false, first = false, fin = false;
      const onR = () => { if (fin) idleRenders++; else if (first) { trailingRenders++; seen = true; } };
      const onI = () => {
        n++; seen = false;
        if (!first) { first = true; trailingRenders = 0; }
        setTimeout(() => {
          if (fin || (seen && n < 10)) return;
          fin = true; idleAt = performance.now() - 200; idleRenders = 0; map.off('idle', onI); clearTimeout(to); res();
        }, 200);
      };
      map.on('render', onR); map.on('idle', onI);
      idleDone.then(() => setTimeout(() => map.off('render', onR), 5000));
    });
  });
  map.easeTo({ bearing: map.getBearing() + 90, duration: 5000, easing: t => t, essential: true });
  await idleDone;
  if (idleAt !== null) await sleep(5000); // 마지막 idle부터 5초
  const ds = stamps.slice(1).map((t, i) => t - stamps[i]);
  const gl = rendererName(map);
  return {
    scene: name, firstFrameMs, firstFrameMedian: median(firstFrameMs),
    frameP50: r1(pct(ds, 50)), frameP95: r1(pct(ds, 95)), frames: ds.length,
    idleRenders, trailingRenders, idleBaseP50: r1(pct(bd, 50)), idleBaseP95: r1(pct(bd, 95)), idleBaseRenders: baseRenders,
    droppedFrames: ds.filter(d => d > 1.5 * refresh).length,
    definition: 'G7=frameP95<=idleBaseP95, G8=last-idle',
    idleWaitMs: idleAt === null ? null : Math.round(idleAt - tEnd),
    refreshMs: refresh, pixelRatio: map.getPixelRatio(), renderer: gl,
    mapZoom, firstEntryIncludesLoad: includesLoad,
  };
}

window.runMeasure = async function (name) {
  const out = [];
  for (const n of name ? [name] : Object.keys(SCENES)) {
    const r = await measureScene(n);
    console.log(JSON.stringify(r));
    out.push(r);
  }
  return name ? out[0] : out;
};
