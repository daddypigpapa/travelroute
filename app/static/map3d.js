// 3D 지도 모듈 (MapLibre GL JS 6.22.0). 상시 애니메이션·triggerRepaint 없음: 정지하면 그리지 않는다.
const BASE = '/static/vendor/maplibre/';
const BOUNDS = [124.5, 33.0, 131.0, 38.7];   // 서, 남, 동, 북 (dem.BOUNDS와 순서가 다르다)
const empty = () => ({type: 'FeatureCollection', features: []});

let ml = null;            // import()한 maplibre 모듈
let map = null, markers = [], popup = null, exag = 1.5;
let curPlan = null, curCursor = null, ready = false, settle = null;   // ready: style.load 이후
let on = false, gen = 0;   // on: 3D가 켜져 있는가(지도는 나가도 지우지 않고 다시 쓴다). gen: 진입 번호

const markerData = ms => ({type: 'FeatureCollection', features: ms.map((m, i) => ({
  type: 'Feature', properties: {i, color: m.color}, geometry: {type: 'Point', coordinates: [m.lng, m.lat]}}))});
const routeData = plan => plan && plan.path && plan.path.length > 1
  ? {type: 'Feature', properties: {}, geometry: {type: 'LineString', coordinates: plan.path}} : empty();

function style(plan, ms) {
  return {
    version: 8,
    sources: {
      'm3d-neighbors': {type: 'geojson', data: '/static/neighbors.geojson'},
      'm3d-base': {type: 'raster', tiles: [location.origin + '/tiles/{z}/{x}/{y}.png'], tileSize: 256, maxzoom: 19,
        bounds: BOUNDS, attribution: '© OpenStreetMap'},
      'm3d-dem': {type: 'raster-dem', tiles: [location.origin + '/dem/{z}/{x}/{y}.png?v=2'], tileSize: 256, maxzoom: 11,
        encoding: 'terrarium', bounds: BOUNDS, minzoom: 5},   // 수집 범위 z5~z11 밖 요청 방지
      'm3d-route': {type: 'geojson', data: routeData(plan)},
      'm3d-markers': {type: 'geojson', data: markerData(ms)},
      'm3d-cursor': {type: 'geojson', data: empty()},
    },
    layers: [
      {id: 'm3d-bg', type: 'background', paint: {'background-color': '#aad3df'}},
      // ponytail: 이웃 나라는 전부 바탕 타일 아래. 2D처럼 일본만 위로 올리는 가림막은 생략 (범위 안 규슈 지명이 보일 수 있음)
      {id: 'm3d-neighbors', type: 'fill', source: 'm3d-neighbors', paint: {'fill-color': '#f2efe9'}},
      {id: 'm3d-neighbors-line', type: 'line', source: 'm3d-neighbors', paint: {'line-color': '#b9a9bd', 'line-width': 1}},
      {id: 'm3d-base', type: 'raster', source: 'm3d-base'},
      {id: 'm3d-hillshade', type: 'hillshade', source: 'm3d-dem'},
      {id: 'm3d-route', type: 'line', source: 'm3d-route', paint: {'line-color': '#2563eb', 'line-width': 4}},
      {id: 'm3d-markers', type: 'circle', source: 'm3d-markers', paint: {'circle-radius': 6, 'circle-color': ['get', 'color']}},
      {id: 'm3d-cursor', type: 'circle', source: 'm3d-cursor',
        paint: {'circle-radius': 6, 'circle-color': '#fff', 'circle-stroke-color': '#111', 'circle-stroke-width': 2}},
    ],
    terrain: {source: 'm3d-dem', exaggeration: exag},
  };
}

const planBounds = plan => plan && plan.path && plan.path.length > 1
  ? (b => [[b[0], b[1]], [b[2], b[3]]])(plan.path.reduce((a, [x, y]) =>
    [Math.min(a[0], x), Math.min(a[1], y), Math.max(a[2], x), Math.max(a[3], y)], [180, 90, -180, -90]))
  : null;

// 다시 들어올 때: 문맥·작업자·스타일은 그대로 쓰고, 타일은 새로 받는다(B안 terrain.js와 같은 조건).
// 첫 장면 = 타일을 비우고 새 시점으로 옮긴 뒤 첫 idle (처음 만들 때의 load와 같은 뜻: 보이는 타일이 다 그려짐)
async function reenter({center, zoom, plan}) {
  const m = map, me = ++gen;
  on = true;
  m.resize();   // 숨겨져 있던 동안의 크기 변화
  if (ready) {
    m.getSource('m3d-route').setData(routeData(plan));
    m.getSource('m3d-markers').setData(markerData(markers));
    m.getSource('m3d-cursor').setData(empty());
    m.setTerrain({source: 'm3d-dem', exaggeration: exag});
  }
  // 바탕·고도 타일 캐시를 비운다. style._clearSource는 MapLibre 내부 함수(6.22.0, setStyle 때 쓰는 것)
  for (const id of ['m3d-base', 'm3d-dem']) m.style._clearSource(id);
  const b = planBounds(plan);
  m.jumpTo(b ? {...m.cameraForBounds(b, {padding: 40}), pitch: 55, bearing: 0}
    : {center: [center[1], center[0]], zoom: zoom - 1, pitch: 55, bearing: 0});
  await new Promise(r => { settle = r; m.once('idle', r); });
  if (me !== gen || !on) return;   // 기다리는 중에 exit·재진입됨
  settle = null;
  performance.mark('m3d:first-frame');
}

export async function enter({container, center, zoom, plan = null, markers: ms = [], exaggeration = 1.5}) {
  if (on) exit();
  if (!document.getElementById('m3d-css')) {
    const l = document.createElement('link');
    l.id = 'm3d-css'; l.rel = 'stylesheet'; l.href = BASE + 'maplibre-gl.css';
    document.head.appendChild(l);   // 기다리지 않는다
  }
  ml ??= await import(BASE + 'maplibre-gl.mjs');
  if (on) exit();   // import 중에 다른 enter가 먼저 들어왔다
  exag = exaggeration; markers = ms; curPlan = plan; curCursor = null;
  if (map) return reenter({center, zoom, plan});
  on = true; ready = false;
  const me = ++gen;
  const opts = {
    container, style: style(plan, ms),
    center: [center[1], center[0]], zoom: zoom - 1, pitch: 55,
    maxPitch: 60, maxBounds: [[108, 24], [149, 48]],
    renderWorldCopies: false, fadeDuration: 0, cancelPendingTileRequestsWhileZooming: true,
    // 다중 샘플링: canvasContextAttributes.antialias 기본 false (d.ts 12983) → 따로 끄지 않음
  };
  const b = planBounds(plan);
  if (b) {   // 생성자 bounds: 새 시점만 그리고 타일을 한 번만 받는다
    opts.bounds = b;
    opts.fitBoundsOptions = {padding: 40, pitch: 55};
  }
  const m = map = new ml.Map(opts);
  // 스타일 소스가 생긴 뒤에야 LOD가 적용된다(생성 직후엔 소스 0개)
  m.once('style.load', () => {
    m.setSourceTileLodParams(3, 2);
    ready = true;
    m.getSource('m3d-route').setData(routeData(curPlan));
    m.getSource('m3d-markers').setData(markerData(markers));
    if (curCursor) showCursor(curCursor);
    if (exag !== exaggeration) m.setTerrain({source: 'm3d-dem', exaggeration: exag});
  });
  m.on('click', 'm3d-markers', e => {
    const i = e.features[0].properties.i;
    popup?.remove();
    popup = new ml.Popup().setLngLat(e.features[0].geometry.coordinates).setHTML(markers[i].html).addTo(m);
  });
  m.on('mouseenter', 'm3d-markers', () => { m.getCanvas().style.cursor = 'pointer'; });
  m.on('mouseleave', 'm3d-markers', () => { m.getCanvas().style.cursor = ''; });
  await new Promise(r => { settle = r; m.once('load', r); });   // exit이 먼저 오면 settle로 끝낸다
  if (me !== gen || !on) return;   // 로드 중에 exit됨
  settle = null;
  performance.mark('m3d:first-frame');
}

export function exit() {
  if (!on) return null;
  const c = map.getCenter(), r = {center: [c.lat, c.lng], zoom: map.getZoom() + 1};
  popup?.remove(); popup = null;
  const f = settle; settle = null;
  map.stop();   // 지도는 지우지 않는다(다음 진입에 다시 씀). 진행 중인 움직임만 멈춘다
  on = false; markers = [];
  f?.();
  return r;
}

export function setPlan(plan, ms) {
  curPlan = plan; markers = ms;
  if (!ready) return;   // 로드 전이면 style.load에서 curPlan·markers로 채운다
  map.getSource('m3d-route').setData(routeData(plan));
  map.getSource('m3d-markers').setData(markerData(ms));
}

export function setExaggeration(n) {
  exag = n;
  if (ready) map.setTerrain({source: 'm3d-dem', exaggeration: n});   // 로드 전이면 style.load에서 적용
}

export function showCursor(lngLat) {
  curCursor = lngLat;
  map?.getSource('m3d-cursor')?.setData(lngLat
    ? {type: 'Feature', properties: {}, geometry: {type: 'Point', coordinates: lngLat}} : empty());
}

export const getMap = () => on ? map : null;
