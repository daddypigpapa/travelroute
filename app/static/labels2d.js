// 2D 지도(Leaflet)의 지명. 바탕은 글자 없는 자체 지도(/base)이고, 지명은 labelrules.js 규칙대로 골라 캔버스 한 장에 그린다.
// 행정구역(시도·시군구·이웃 나라 고정 지명)은 /static/admin.json, 읍·면·리·동·도로·물 이름은 서버 /labels 타일(지금 줌과 같은
// 단계, 최대 z14), 산은 명산 목록(/static/famous_peaks.json). 겹치면 순서(pri)가 앞선 것만 남긴다.
import {tileItem, loadAdmin, famousAt, clickable, FONT, PEAK_ST, FAMOUS_ST} from './labelrules.js';

const LAB_V = 3, MAX_Z = 14, INFLIGHT = 4, MAX_SHOWN = 220, ROAD_GAP = 250;

export function initLabels2d(map) {
  const canvas = document.createElement('canvas');
  canvas.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:450';
  map.getContainer().appendChild(canvas);
  const ctx = canvas.getContext('2d');
  const tiles = new Map();
  let admin = [], famous = [], inflight = 0, raf = 0, zooming = false, hits = [];

  loadAdmin().then(l => { admin = l; draw(); });
  fetch('/static/famous_peaks.json?v=2').then(r => r.json()).then(j => {
    famous = j.peaks.map(p => ({n: p.n, k: 'peak', lat: p.lat, lng: p.lng, top10: !!p.top10, zmin: 0, text: `${p.n} ${p.e}m`,
      st: FAMOUS_ST, pri: (p.top10 ? 900 : 2500) - p.e / 10, id: `명산:${p.n}@${p.lat}`}));
    draw();
  }).catch(e => console.warn('명산 목록 실패', e));

  const tileKey = (z, x, y) => `${z}/${x}/${y}`;
  async function load(t) {
    t.state = 1; inflight++;
    try {
      const r = await fetch(`/labels/${t.z}/${t.x}/${t.y}.json?v=${LAB_V}`);
      t.items = (r.ok ? await r.json() : []).map(tileItem).filter(d => d.kind !== 'peak');
      t.state = 2;
    } catch (e) { t.state = 0; console.warn('지명 실패', t.key, e); }
    finally { inflight--; draw(); }
  }
  function tileItems(zoom) {   // 화면을 덮는 지명 타일들(없으면 받고, 그동안은 받아 둔 위 단계)
    const z = Math.max(3, Math.min(MAX_Z, Math.round(zoom))), n = 2 ** z, b = map.getBounds().pad(0.1);
    const tx = lng => Math.floor((lng + 180) / 360 * n);
    const ty = lat => Math.floor((1 - Math.asinh(Math.tan(lat * Math.PI / 180)) / Math.PI) / 2 * n);
    const [x0, x1, y0, y1] = [tx(b.getWest()), tx(b.getEast()), ty(b.getNorth()), ty(b.getSouth())];
    const use = new Set(), want = [];
    for (let x = Math.max(0, x0); x <= Math.min(n - 1, x1); x++) for (let y = Math.max(0, y0); y <= Math.min(n - 1, y1); y++) {
      const key = tileKey(z, x, y);
      if (!tiles.has(key)) tiles.set(key, {key, z, x, y, state: 0, items: null});
      const t = tiles.get(key);
      if (t.state === 0) want.push(t);
      for (let a = t, k = 0; a && k < 4; k++, a = tiles.get(tileKey(a.z - 1, a.x >> 1, a.y >> 1))) if (a.state === 2) { use.add(a); break; }
    }
    for (const t of want) { if (inflight >= INFLIGHT) break; load(t); }
    if (tiles.size > 600) for (const [k, t] of tiles) if (t.state === 2 && t.z !== z) tiles.delete(k);   // 오래된 단계 버리기
    return [...use].flatMap(t => t.items);
  }

  function draw() {
    if (raf) return;
    raf = requestAnimationFrame(() => { raf = 0; paint(); });
  }
  function paint() {
    const size = map.getSize(), dpr = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(size.x * dpr) || canvas.height !== Math.round(size.y * dpr)) {
      canvas.width = Math.round(size.x * dpr); canvas.height = Math.round(size.y * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, size.x, size.y);
    if (zooming) return;
    const z = map.getZoom(), seen = new Set(), cand = [];
    for (const d of [...admin, ...tileItems(z), ...famousAt(famous, z)]) {
      if ((d.zmin ?? 0) > z || seen.has(d.id)) continue;
      seen.add(d.id); cand.push(d);
    }
    cand.sort((a, b) => a.pri - b.pri);
    const boxes = [], roads = new Map();
    let shown = 0;
    hits = [];
    for (const d of cand) {
      if (shown >= MAX_SHOWN) break;
      const p = map.latLngToContainerPoint([d.lat, d.lng]);
      if (p.x < -50 || p.y < -20 || p.x > size.x + 50 || p.y > size.y + 50) continue;
      if (d.kind === 'road' && roads.get(d.n)?.some(q => Math.hypot(q.x - p.x, q.y - p.y) < ROAD_GAP)) continue;
      const text = d.textAt ? d.textAt(z) : d.text, [fs, weight, color] = d.st, mark = d.k === 'peak' ? 7 : 0;
      ctx.font = `${weight} ${fs}px ${FONT}`;
      const w = ctx.measureText(text).width + 6, h = fs + 6;
      const box = [p.x - w / 2, p.y - h - mark, p.x + w / 2, p.y];
      if (box[0] < 0 || box[1] < 0 || box[2] > size.x || box[3] > size.y) continue;   // 가장자리에서 잘리는 글자는 안 그린다
      if (boxes.some(o => box[0] < o[2] && box[2] > o[0] && box[1] < o[3] && box[3] > o[1])) continue;
      boxes.push(box); shown++;
      if (clickable(d)) hits.push({box, lat: d.lat, lng: d.lng});
      if (d.kind === 'road') { if (!roads.has(d.n)) roads.set(d.n, []); roads.get(d.n).push(p); }
      if (mark) { ctx.fillStyle = color; ctx.beginPath(); ctx.moveTo(p.x, p.y - 7); ctx.lineTo(p.x - 4, p.y - 1); ctx.lineTo(p.x + 4, p.y - 1); ctx.fill(); }
      ctx.textAlign = 'center'; ctx.textBaseline = 'bottom'; ctx.lineJoin = 'round';
      ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(255,255,255,0.9)'; ctx.strokeText(text, p.x, p.y - 1 - mark);
      ctx.fillStyle = color; ctx.fillText(text, p.x, p.y - 1 - mark);
    }
    canvas.dataset.shown = shown;
  }

  // 행정구역·산 이름을 누르면 그 자리가 화면 가운데로(캔버스는 마우스를 받지 않으므로 지도의 클릭에서 글자 상자를 찾는다)
  const hitAt = pt => hits.find(h => pt.x >= h.box[0] - 2 && pt.x <= h.box[2] + 2 && pt.y >= h.box[1] - 2 && pt.y <= h.box[3] + 2);
  map.on('click', e => { const h = canvas.style.display !== 'none' && hitAt(e.containerPoint); if (h) map.panTo([h.lat, h.lng]); });
  map.on('mousemove', e => { map.getContainer().style.cursor = canvas.style.display !== 'none' && hitAt(e.containerPoint) ? 'pointer' : ''; });
  map.on('zoomstart', () => { zooming = true; draw(); });
  map.on('zoomend', () => { zooming = false; draw(); });
  map.on('move resize', draw);
  draw();
  return {redraw: draw, show: on => { canvas.style.display = on ? '' : 'none'; }};
}
