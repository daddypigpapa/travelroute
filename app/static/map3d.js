// 3D 지도 모듈 (MapLibre GL JS 6.22.0). 상시 애니메이션·triggerRepaint 없음: 정지하면 그리지 않는다.
const BASE = '/static/vendor/maplibre/';
const BOUNDS = [124.5, 33.0, 131.0, 38.7];   // 서, 남, 동, 북 (dem.BOUNDS와 순서가 다르다)
const empty = () => ({type: 'FeatureCollection', features: []});

let ml = null;            // import()한 maplibre 모듈
let map = null, markers = [], popup = null, exag = 1.5;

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
      'm3d-dem': {type: 'raster-dem', tiles: [location.origin + '/dem/{z}/{x}/{y}.png'], tileSize: 256, maxzoom: 11,
        encoding: 'terrarium', bounds: BOUNDS},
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

export async function enter({container, center, zoom, plan = null, markers: ms = [], exaggeration = 1.5}) {
  if (map) exit();
  if (!document.getElementById('m3d-css')) {
    const l = document.createElement('link');
    l.id = 'm3d-css'; l.rel = 'stylesheet'; l.href = BASE + 'maplibre-gl.css';
    document.head.appendChild(l);   // 기다리지 않는다
  }
  ml ??= await import(BASE + 'maplibre-gl.mjs');
  exag = exaggeration; markers = ms;
  const m = map = new ml.Map({
    container, style: style(plan, ms),
    center: [center[1], center[0]], zoom: zoom - 1, pitch: 55,
    maxPitch: 60, maxBounds: [[108, 24], [149, 48]],
    renderWorldCopies: false, fadeDuration: 0, cancelPendingTileRequestsWhileZooming: true,
    // 다중 샘플링: canvasContextAttributes.antialias 기본 false (d.ts 12983) → 따로 끄지 않음
  });
  m.setSourceTileLodParams(3, 2);
  m.on('click', 'm3d-markers', e => {
    const i = e.features[0].properties.i;
    popup?.remove();
    popup = new ml.Popup().setLngLat(e.features[0].geometry.coordinates).setHTML(markers[i].html).addTo(m);
  });
  m.on('mouseenter', 'm3d-markers', () => { m.getCanvas().style.cursor = 'pointer'; });
  m.on('mouseleave', 'm3d-markers', () => { m.getCanvas().style.cursor = ''; });
  await m.once('load');
  if (map !== m) return;   // 로드 중에 exit됨
  if (plan && plan.path && plan.path.length > 1) {
    const b = plan.path.reduce((a, [x, y]) => [Math.min(a[0], x), Math.min(a[1], y), Math.max(a[2], x), Math.max(a[3], y)],
      [180, 90, -180, -90]);
    m.fitBounds([[b[0], b[1]], [b[2], b[3]]], {padding: 40, duration: 0});
  }
  performance.mark('m3d:first-frame');
}

export function exit() {
  if (!map) return null;
  const c = map.getCenter(), r = {center: [c.lat, c.lng], zoom: map.getZoom() + 1};
  popup?.remove(); popup = null;
  map.remove();   // 컨텍스트·워커·이벤트 해제 (d.ts 15859 주석)
  map = null; markers = [];
  return r;
}

export function setPlan(plan, ms) {
  if (!map) return;
  markers = ms;
  map.getSource('m3d-route').setData(routeData(plan));
  map.getSource('m3d-markers').setData(markerData(ms));
}

export function setExaggeration(n) {
  exag = n;
  map?.setTerrain({source: 'm3d-dem', exaggeration: n});
}

export function showCursor(lngLat) {
  map?.getSource('m3d-cursor').setData(lngLat
    ? {type: 'Feature', properties: {}, geometry: {type: 'Point', coordinates: lngLat}} : empty());
}

export const getMap = () => map;
