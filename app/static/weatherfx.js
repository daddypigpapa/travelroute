// 화면 위 날씨 오버레이. 지도 엔진(2D Leaflet, 3D WebGL)과 따로 도는 2D 캔버스 한 장에 그려 엔진 부담이 없다.
// - 강수(setPrecip): 'rain' 비, 'shower' 소나기(굵고 빠르게, 세졌다 약해졌다), 'sleet' 비/눈, 'snow' 눈, null 없음
// - 바람(setWind {vec, wsd}): 바람 부는 쪽으로 길게 이어지는 연기 줄기. 줄기 길이 = 풍속(1 m/s당 PX_PER_MS)
// 켜진 것이 없거나 탭이 숨으면 프레임을 돌리지 않는다. 화면 방위(heading)는 바깥에서 준다(2D 0, 3D 카메라 방위)
const PX_PER_MS = 40, MAX_LEN = 640;
let cv = null, g = null, raf = 0, last = 0, W = 0, H = 0;
let precip = null, wind = null, getView = () => ({az: 0, pitch: 0});
let drops = [], puffs = [];
const rnd = (a, b) => a + Math.random() * (b - a);

export function mount(parent, viewFn) {
  getView = viewFn;
  cv = document.createElement('canvas');
  cv.id = 'wxfx';
  cv.setAttribute('aria-hidden', 'true');
  cv.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:1000';
  parent.appendChild(cv);
  g = cv.getContext('2d');
  new ResizeObserver(resize).observe(parent);
  resize();
  document.addEventListener('visibilitychange', kick);
}
function resize() {
  W = cv.clientWidth; H = cv.clientHeight;
  cv.width = W; cv.height = H;   // 화소 비율 1: 빗줄기·연기는 흐릿해도 되고 칠할 화소가 적다
  seed();
}
export function setPrecip(k) { precip = k || null; seed(); kick(); }
export function setWind(w) { wind = w && w.wsd != null && w.vec != null ? w : null; puffs = []; kick(); }
export const state = () => ({precip, wind, drops: drops.length, puffs: puffs.length, running: !!raf});

// 바람이 화면에서 가는 방향(단위 벡터). VEC는 불어오는 쪽이라 180°를 더한다. 기울이면 앞뒤가 줄어 보인다
function windDir() {
  const v = getView() || {}, a = ((wind.vec + 180) - (v.az || 0)) * Math.PI / 180;
  const k = Math.max(0.4, Math.cos((v.pitch || 0) * Math.PI / 180));
  const x = Math.sin(a), y = -Math.cos(a) * k, n = Math.hypot(x, y) || 1;
  return [x / n, y / n];
}

function seed() {
  if (!cv) return;
  const area = W * H / 1e6;   // 1440×620 화면이 약 0.9
  const n = {rain: 170, shower: 330, sleet: 200, snow: 190}[precip] || 0;
  drops = Array.from({length: Math.round(n * area)}, (_, i) => newDrop(true, i));
}
function newDrop(anywhere, i = 0) {
  const snowy = precip === 'snow' || (precip === 'sleet' && i % 2);
  const d = {x: rnd(-40, W + 40), y: anywhere ? rnd(-20, H) : rnd(-60, -5), snow: snowy, ph: rnd(0, 6.28)};
  if (snowy) Object.assign(d, {v: precip === 'sleet' ? rnd(140, 220) : rnd(45, 105), r: precip === 'sleet' ? rnd(1, 1.8) : rnd(1.2, 3)});
  else Object.assign(d, precip === 'shower' ? {v: rnd(1300, 1700), len: rnd(22, 34)}
    : {v: rnd(800, 1100), len: precip === 'sleet' ? rnd(9, 14) : rnd(13, 22)});
  return d;
}

function kick() {
  const on = (precip || wind) && !document.hidden;
  if (on && !raf) { last = performance.now(); raf = requestAnimationFrame(frame); }
  if (!on && raf) { cancelAnimationFrame(raf); raf = 0; g?.clearRect(0, 0, W, H); }
}
function frame(t) {
  const dt = Math.min(0.05, (t - last) / 1000); last = t;
  g.clearRect(0, 0, W, H);
  if (precip) drawPrecip(t / 1000, dt);
  if (wind) drawWind(t / 1000, dt);
  raf = requestAnimationFrame(frame);
}

function drawPrecip(ts, dt) {
  // 바람이 있으면 화면 가로 성분만큼 기운다
  const wx = wind ? windDir()[0] * Math.min(wind.wsd, 15) : 0;
  // 소나기는 7초 주기로 세졌다 약해졌다
  const share = precip === 'shower' ? 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(ts * 0.9)) ** 2 : 1;
  const nOn = Math.round(drops.length * share);
  if (precip !== 'snow') { g.fillStyle = precip === 'shower' ? 'rgba(30,40,55,.12)' : 'rgba(40,50,65,.06)'; g.fillRect(0, 0, W, H); }
  g.lineCap = 'round';
  g.strokeStyle = precip === 'shower' ? 'rgba(200,214,230,.75)' : 'rgba(110,135,170,.55)';   // 비는 밝은 2D 바탕에서도 보이게 조금 진하게
  g.lineWidth = precip === 'shower' ? 1.4 : 1.2;
  g.beginPath();
  for (let i = 0; i < drops.length; i++) {
    const d = drops[i];
    if (d.snow) {
      d.y += d.v * dt; d.x += (wx * 8 + Math.sin(ts * 1.3 + d.ph) * 18) * dt;
    } else {
      const sx = wx * 30 / d.v;   // 빗줄기 기울기(가로/세로)
      d.y += d.v * dt; d.x += d.v * sx * dt;
      if (i < nOn) { g.moveTo(d.x, d.y); g.lineTo(d.x - sx * d.len, d.y - d.len); }
    }
    if (d.y > H + 30 || d.x < -60 || d.x > W + 60) drops[i] = Object.assign(newDrop(false, i), wx > 2 ? {x: rnd(-W * 0.3, W)} : wx < -2 ? {x: rnd(0, W * 1.3)} : {});
  }
  g.stroke();
  g.fillStyle = precip === 'sleet' ? 'rgba(235,242,250,.85)' : 'rgba(255,255,255,.9)';
  g.beginPath();
  for (const d of drops) if (d.snow) { g.moveTo(d.x + d.r, d.y); g.arc(d.x, d.y, d.r, 0, 6.283); }
  g.fill();
}

// 연기 줄기: 머리가 바람 방향으로 가며 지나온 자리(꼬리)를 남긴다. 꼬리는 길이 L까지만, 뒤로 갈수록 넓고 옅게
function drawWind(ts, dt) {
  const [ux, uy] = windDir(), L = Math.min(MAX_LEN, Math.max(10, wind.wsd * PX_PER_MS));
  const speed = 70 + wind.wsd * 14, want = Math.round(34 * W * H / 1e6);
  while (puffs.length < want) puffs.push(newPuff(puffs.length < want / 2));
  for (let i = 0; i < puffs.length; i++) {
    const p = puffs[i];
    p.age += dt;
    // 옆으로 천천히 흔들리며 간다
    const wob = Math.sin(ts * p.f + p.ph) * 0.35;
    const dx = ux - uy * wob, dy = uy + ux * wob, n = Math.hypot(dx, dy);
    p.x += dx / n * speed * dt; p.y += dy / n * speed * dt;
    p.tr.push(p.x, p.y);
    // 꼬리를 길이 L로 자른다(앞쪽 점부터 뒤로 길이를 재서 넘는 점은 버린다)
    let len = 0, k = p.tr.length - 2;
    for (; k >= 2; k -= 2) { len += Math.hypot(p.tr[k] - p.tr[k - 2], p.tr[k + 1] - p.tr[k - 1]); if (len > L) break; }
    if (k > 2) p.tr.splice(0, k - 2);
    const out = p.x < -L || p.x > W + L || p.y < -L || p.y > H + L;
    if (p.age > p.life || out) puffs[i] = newPuff(false);
  }
  g.lineCap = 'round'; g.lineJoin = 'round';
  const C = 5;   // 꼬리를 C토막으로 나눠 머리 쪽 진하고 가늘게, 꼬리 쪽 옅고 넓게
  for (const p of puffs) {
    const m = p.tr.length / 2;
    if (m < 2) continue;
    const life = Math.min(1, p.age / 0.8, (p.life - p.age) / 1.2);
    for (let c = 0; c < C; c++) {
      const a = Math.floor(c * (m - 1) / C), b = Math.floor((c + 1) * (m - 1) / C);
      if (b <= a) continue;
      const f = (c + 1) / C;   // 0 꼬리 끝 … 1 머리
      g.strokeStyle = `rgba(250,250,252,${(0.06 + 0.4 * f) * life})`;
      g.lineWidth = p.w * (2.6 - 1.6 * f);
      g.beginPath(); g.moveTo(p.tr[a * 2], p.tr[a * 2 + 1]);
      for (let j = a + 1; j <= b; j++) g.lineTo(p.tr[j * 2], p.tr[j * 2 + 1]);
      g.stroke();
    }
  }
}
function newPuff(anywhere) {
  // 처음에는 화면 아무 데서, 그 뒤로는 바람이 들어오는 쪽 가장자리 근처에서도 생긴다
  let x = rnd(0, W), y = rnd(0, H);
  if (!anywhere && wind && Math.random() < 0.5) {
    const [ux, uy] = windDir();
    if (Math.abs(ux) > Math.abs(uy)) x = ux > 0 ? rnd(-20, W * 0.15) : rnd(W * 0.85, W + 20);
    else y = uy > 0 ? rnd(-20, H * 0.15) : rnd(H * 0.85, H + 20);
  }
  return {x, y, tr: [x, y], age: 0, life: rnd(4, 8), ph: rnd(0, 6.28), f: rnd(0.4, 1.1), w: rnd(2.2, 3.6)};
}
