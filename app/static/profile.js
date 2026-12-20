// 고도 그래프 (캔버스 2D, 라이브러리 없음). 가로=dist_m, 세로=elev_m.
const PAD = {l: 40, r: 8, t: 8, b: 18};
let wrap, cv, ctx, base, hoverCb = () => {}, prof = null, hoverI = null, geo = null;

export function mount(el) {
  wrap = el;
  cv = document.createElement('canvas');
  cv.style.cssText = 'display:block;width:100%;height:100%';
  el.replaceChildren(cv);
  ctx = cv.getContext('2d');
  base = document.createElement('canvas');
  new ResizeObserver(() => render(prof)).observe(el);
  cv.addEventListener('mousemove', e => hover(e.offsetX));
  cv.addEventListener('mouseleave', () => hover(null));
}

export function onHover(cb) { hoverCb = cb; }

function nice(v) { // 눈금 간격(1·2·5 × 10^n)
  const p = 10 ** Math.floor(Math.log10(v)), f = v / p;
  return (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * p;
}

export function render(profile) {
  if (!cv) return;
  prof = profile;
  if (hoverI != null) { hoverI = null; hoverCb(null); } // 다시 그리면 호버가 사라지므로 지도 연동 표시도 지운다
  const dpr = window.devicePixelRatio || 1, W = wrap.clientWidth, H = wrap.clientHeight;
  if (!W || !H) return;
  for (const c of [cv, base]) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
  const g = base.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.font = '11px system-ui, sans-serif';
  g.fillStyle = '#8d7b93'; g.strokeStyle = '#ddd';
  geo = null;
  if (!profile || !profile.dist_m?.length) {
    g.textAlign = 'center'; g.textBaseline = 'middle';
    g.fillText('경로를 검색하면 고도 그래프가 표시됩니다', W / 2, H / 2);
    return blit(W, H, dpr);
  }
  const d = profile.dist_m, e = profile.elev_m, n = d.length;
  const pw = W - PAD.l - PAD.r, ph = H - PAD.t - PAD.b;
  const dmax = d[n - 1] || 1;
  let lo = Infinity, hi = -Infinity, hiI = 0;
  for (let i = 0; i < n; i++) { if (e[i] < lo) lo = e[i]; if (e[i] > hi) { hi = e[i]; hiI = i; } }
  lo = Math.min(lo, 0); if (hi - lo < 10) hi = lo + 10;
  const x = m => PAD.l + m / dmax * pw, y = v => PAD.t + (1 - (v - lo) / (hi - lo)) * ph;
  geo = {x, pw, dmax, y};
  // 눈금
  g.textAlign = 'right'; g.textBaseline = 'middle';
  const ys = nice((hi - lo) / 3);
  for (let v = Math.ceil(lo / ys) * ys; v <= hi; v += ys) {
    g.beginPath(); g.moveTo(PAD.l, y(v)); g.lineTo(W - PAD.r, y(v)); g.stroke();
    g.fillText(v + 'm', PAD.l - 4, y(v));
  }
  g.textAlign = 'center'; g.textBaseline = 'top';
  const xs = nice(dmax / 1000 / 5) * 1000;
  for (let m = 0; m <= dmax; m += xs) g.fillText(m / 1000 + 'km', Math.min(x(m), W - 14), H - PAD.b + 4);
  // 면: 화소 열보다 점이 많으면 열마다 최댓값으로 줄인다(ponytail: 최소는 생략, 윤곽만)
  g.beginPath(); g.moveTo(x(0), y(lo));
  if (n > pw * 2) {
    const col = new Float32Array(Math.ceil(pw) + 1).fill(-Infinity);
    for (let i = 0; i < n; i++) { const c = Math.round(d[i] / dmax * pw); if (e[i] > col[c]) col[c] = e[i]; }
    for (let c = 0; c < col.length; c++) if (col[c] > -Infinity) g.lineTo(PAD.l + c, y(col[c]));
  } else for (let i = 0; i < n; i++) g.lineTo(x(d[i]), y(e[i]));
  g.lineTo(x(dmax), y(lo)); g.closePath();
  g.fillStyle = 'rgba(37,99,235,.18)'; g.fill();
  g.strokeStyle = '#2563eb'; g.lineWidth = 1.5; g.stroke();
  // 최고점
  g.fillStyle = '#2563eb'; g.textAlign = 'center'; g.textBaseline = 'bottom';
  g.fillText(Math.round(hi) + 'm', Math.min(Math.max(x(d[hiI]), PAD.l + 14), W - 20), y(hi) - 2);
  blit(W, H, dpr);
}

function blit(W, H, dpr) {
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, cv.width, cv.height);   // 바탕(base)이 투명이라, 지우지 않으면 지난 마우스 선이 비쳐 남는다
  ctx.drawImage(base, 0, 0);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  if (hoverI == null || !prof) return;
  const px = geo.x(prof.dist_m[hoverI]), v = prof.elev_m[hoverI];
  ctx.strokeStyle = '#333'; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(px, PAD.t); ctx.lineTo(px, H - PAD.b); ctx.stroke();
  const t = `${(prof.dist_m[hoverI] / 1000).toFixed(1)}km · ${v}m`;
  ctx.font = '11px system-ui, sans-serif'; ctx.fillStyle = '#333';
  ctx.textAlign = px > W / 2 ? 'right' : 'left'; ctx.textBaseline = 'top';
  ctx.fillText(t, px + (px > W / 2 ? -4 : 4), PAD.t + 2);
}

function hover(ox) {
  if (!geo || !prof) return;
  let i = null;
  if (ox != null && ox >= PAD.l && ox <= PAD.l + geo.pw) {
    const m = (ox - PAD.l) / geo.pw * geo.dmax, d = prof.dist_m;
    let a = 0, b = d.length - 1; // 이분 탐색: m에 가장 가까운 점
    while (a < b) { const c = (a + b) >> 1; if (d[c] < m) a = c + 1; else b = c; }
    i = a > 0 && m - d[a - 1] < d[a] - m ? a - 1 : a;
  }
  if (i === hoverI) return;
  hoverI = i;
  blit(wrap.clientWidth, wrap.clientHeight, window.devicePixelRatio || 1);
  hoverCb(i);
}
