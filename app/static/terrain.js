import {tileItem, loadAdmin, famousAt, clickable, D3, FONT} from './labelrules.js';
// B안 자체 지형 엔진 (WebGL2 직접 호출, 라이브러리 없음). map3d.js와 같은 함수를 내보낸다.
// B1 뼈대 + B2 쿼드트리: z6 뿌리에서 내려가며 프러스텀 컬링(평면 마스크)과 화소 오차 LOD로 타일을 고르고,
// 공유 격자(치마 포함) 하나로 인스턴싱 1회 그리기. 텍스처 배열 256층이 GPU 타일 캐시(LRU 교체)다.
// B3: 경로는 화면 폭이 일정한 띠로 두 번 그린다(보이는 곳은 불투명, 산 뒤는 30%). 후보와 그래프 커서는 점으로 그린다.
// B4: GPU 올리기는 프레임당 4ms 안에서만, 끌기 관성, 그리기 시간(CPU + GPU 타이머)이 16ms를 넘으면
// 해상도 배율 1 → 격자 33×33으로 자동 낮추기. 프레임 간격은 쓰지 않는다(창이 가려져 브라우저가 늦추면 오판한다).
// getMap()은 측정 도구(debug.js)가 MapLibre와 같은 방식으로 잴 수 있게 render·idle·moveend 이벤트와 easeTo를 흉내 낸다.
// 움직이거나 타일이 도착할 때만 그린다. 멈춰 있으면 프레임을 만들지 않는다.
const R = 6378137, HALF = Math.PI * R;            // 웹 메르카토르 반지름, 세계 절반 폭(m)
const N = 257, GRID = 65, LAYERS = 256, MIPS = 9; // 바탕 256→1 밉맵 9단계. LAYERS: 고도 층 수
// 바탕 층 수. 기울기 75°로 한 바퀴 돌면 수백 장이 필요해 256층이면 지나온 쪽을 비웠다 다시 받았다(돌 때마다 받기·대신 그리기)
let BASE_LAYERS = 512;
const ROOT_Z = 6, MAX_Z = 11, MAX_DRAW = 96, MAX_INFLIGHT = 8;   // MAX_Z: 고도 자료의 가장 세밀한 단계
const BASE_MAX_Z = 18;   // 바탕 지도는 더 세밀하게(가까이 확대해도 뭉개지지 않게). MapLibre 바탕은 z19까지
const MIN_DIST = 150;    // 카메라가 다가갈 수 있는 가장 가까운 거리(m)
// 바탕 화소 하나가 화면에서 차지해도 되는 크기(CSS 화소). MapLibre는 확대 단계를 반올림해 √2까지 허용한다. 같은 기준
const ERR_CSS = Math.SQRT2;
const UPLOAD_MS = 4, SLOW_MS = 16, SLOW_N = 30;   // 움직이는 30프레임의 그리기 시간(CPU+GPU) 중앙값이 16ms를 넘으면 한 단계 낮춘다
const FOV = 40 * Math.PI / 180, MAX_PITCH = 75 * Math.PI / 180;
const BOUNDS = [124.5, 33.0, 131.0, 38.7];        // 서, 남, 동, 북 (map3d.js와 같다)
// 하늘 = 먼 곳 안개(HAZE) 색: 지평선에서 땅과 하늘이 이어지게
const SKY = [0.84, 0.90, 0.93];
// 서버가 아는 모든 타일의 고도 범위(m). 모듈을 받을 때 한 번 요청한다. 있으면 받기 전부터 타일 상자가 정확해
// 첫 프레임에 필요한 타일을 한꺼번에 고른다. 실패하면 아래 어림(H_UNKNOWN, 부모 범위)으로 돌아간다
let RANGES = null;
const rangesReady = fetch('/dem16/ranges').then(r => r.ok ? r.json() : [])
  .then(a => { RANGES = new Map(a.map(([z, x, y, lo, hi]) => [`${z}/${x}/${y}`, [lo / 10, hi / 10]])); }, () => {});
const H_UNKNOWN = [0, 2000];
// 고도 타일은 브라우저가 1년 동안 캐시한다. 서버의 고도 값이 바뀌면 올려서 새로 받게 한다(2: 물가 첨탑 걸러냄)
const DEM_V = 2;
// 3D 바탕(서버가 벡터 타일로 그림)도 그리는 방식이 바뀌면 올린다
const BASE_V = 7;
const OSM_BASE = new URLSearchParams(location.search).get('base') === 'osm';   // 비교용: 글자 박힌 OSM 바탕
const ZERO_LAYER = 0;   // 고도 텍스처의 0번 층은 쓰지 않고 0으로 둔다(고도 자료 없는 바다·나라 밖)                       // 아직 모르는 뿌리의 고도 범위(m). 자식은 부모 범위를 물려받는다

const VS = `#version 300 es
precision highp float; precision highp int; precision highp sampler2DArray;
layout(location=0) in vec2 aGrid;   // -1..칸수+1. 가장자리 바깥 한 줄은 치마
layout(location=1) in vec4 aTile;   // 서쪽 x, 북쪽 y (카메라 중심 기준 m), 한 변(m), 바탕 층
layout(location=2) in vec4 aElev;   // 고도 층, 고도 타일 안에서 이 타일의 시작 u·v, 비율(1, 1/2, 1/4)
layout(location=3) in vec3 aBase;   // 바탕 층 안에서 쓸 부분: 시작 u·v, 비율. 제 타일은 (0,0,1), 조상으로 대신 그리는 조각은 그 일부
uniform mat4 uMVP; uniform float uZ, uCells; uniform sampler2DArray uElev; uniform vec3 uEye;
out vec3 vUV; out vec2 vT; out float vSize; out vec2 vP; out float vD; flat out vec4 vElev;
void main() {
  vec2 g = clamp(aGrid, 0.0, uCells);
  vec2 ue = aElev.yz + g / uCells * aElev.w;   // 고도 타일 안 위치(0~1)
  // 쌍선형: 고도 화소 한 칸에 정점이 여럿 들어가는 세밀한 바탕(z12~)에서 계단이 생기지 않게. 두 바이트를 따로 보간해도 합과 같다
  vec4 e = textureLod(uElev, vec3((ue * 256.0 + 0.5) / 257.0, aElev.x), 0.0);
  float h = (e.r * 255.0 + e.g * 65280.0) * 0.1 * uZ;
  if (g != aGrid) h -= aTile.z * 0.03;   // 치마: 세밀도가 다른 이웃과의 틈을 아래로 늘린 벽으로 가린다
  vec2 uv = g / uCells;
  vUV = vec3(aBase.xy + uv * aBase.z, aTile.w); vT = uv; vSize = aTile.z; vElev = aElev;
  vP = vec2(aTile.x + uv.x * aTile.z, aTile.y - uv.y * aTile.z);
  vD = distance(vec3(vP, h), uEye);   // 눈에서의 거리(안개)
  gl_Position = uMVP * vec4(vP, h, 1.0);
}`;
// 먼 곳 덜어내기(FAR): 화면 중심에서 산 표시 반경의 2배(uCut.x, 메르카토르 m, 0이면 안 함)보다 먼 곳은 도로색(따뜻한 색)을
// 바탕색으로 누르고 고속도로 띠도 지운다. 낮게 기울이면 지평선 쪽 수십 km의 도로가 겹쳐 화면이 온통 붉어지기 때문이다.
// 카메라 쪽 절반은 옆으로 떨어진 거리만 본다: 75°로 기울이면 화면 아래 가까운 땅이 중심에서 반경의 2배보다 멀다.
// uCut.yz: 앞쪽(화면 위쪽) 수평 단위 벡터, uCut.w: 기준 중심을 화면 중심에서 앞으로 민 거리(3D 포커스 영역의 중심)
const FAR = `
uniform vec4 uCut; uniform float uCutK;   // uCutK: 타원의 긴/짧은 반지름
float farK(vec2 p) {
  if (uCut.x <= 0.0) return 0.0;
  vec2 f = uCut.yz, s = vec2(f.y, -f.x);
  p -= f * uCut.w;
  p = f * dot(p, f) + s * dot(p, s) * uCutK;
  float d = length(vec2(dot(p, s), max(dot(p, f), 0.0)));
  return smoothstep(uCut.x * 0.9, uCut.x, d);
}`;

const FS = `#version 300 es
precision highp float; precision highp sampler2DArray;
uniform sampler2DArray uElev, uBase; uniform float uZ; uniform vec2 uFog;
uniform vec3 uFogC; uniform float uLit;   // 안개색(= 하늘 지평선 색), 지형 밝기(밤·흐림에 어둡게)
uniform vec2 uCont;   // 등고선: 간격(m, 0이면 끔), 계곡선은 몇 줄마다
in vec3 vUV; in vec2 vT; in float vSize; in vec2 vP; in float vD; flat in vec4 vElev; out vec4 o;
${FAR}
float H(vec2 ue) {   // 고도 타일 안 위치. RG8 두 바이트를 따로 선형 보간해도 합친 값의 보간과 같다
  vec4 e = texture(uElev, vec3((ue * 256.0 + 0.5) / 257.0, vElev.x));
  return (e.r * 255.0 + e.g * 65280.0) * 0.1;
}
void main() {
  vec2 ue = vElev.yz + vT * vElev.w;
  float d = 1.0 / 256.0, s = uZ * vElev.w / (2.0 * vSize * d);   // 고도 화소 한 칸 = 고도 타일 한 변 / 256
  float hx = H(ue + vec2(d, 0.0)) - H(ue - vec2(d, 0.0));
  float hy = H(ue + vec2(0.0, d)) - H(ue - vec2(0.0, d));
  vec3 n = normalize(vec3(-hx * s, hy * s, 1.0));                 // uv.y는 남쪽으로 커진다
  float l = max(dot(n, normalize(vec3(-1.0, 1.0, 1.4))), 0.0);   // 북서쪽 45° 빛
  vec3 c = texture(uBase, vUV).rgb;
  // 세밀한 타일이 오기 전 거친 조상 타일(z6~)을 크게 늘려 대신 그리면, 1~2화소 도로가 수 km 폭의 분홍·붉은 띠로 번진다.
  // 바탕 화소 하나가 화면 화소 몇 개로 늘었는지(mag) 보고, 3배를 넘으면 따뜻한 색(도로)만 바탕색 쪽으로 누른다
  float mag = 1.0 / max(max(fwidth(vUV.x), fwidth(vUV.y)) * float(textureSize(uBase, 0).x), 1e-6);
  float warm = clamp((c.r - max(c.g, c.b)) * 6.0, 0.0, 1.0);
  c = mix(c, vec3(0.949, 0.937, 0.914), max(smoothstep(3.0, 10.0, mag) * 0.85, farK(vP)) * warm);
  // 등고선: 실제 고도(과장 전, m)가 간격의 배수에 걸리는 곳. 화면에서 선까지 거리(화소)로 칠해 굵기가 늘 같고,
  // 선이 화면에서 약 4화소보다 촘촘해지면(멀리·가파른 곳) 옅어지며 사라진다. 바다(0m)는 긋지 않는다
  if (uCont.x > 0.0) {
    float h = H(ue);
    if (h > 0.5) {
      float v = h / uCont.x, w = max(fwidth(v), 1e-5), f = abs(fract(v + 0.5) - 0.5) / w;
      bool idx = mod(floor(v + 0.5), uCont.y) < 0.5;
      float line = 1.0 - smoothstep(idx ? 0.9 : 0.45, idx ? 1.7 : 1.2, f);
      c = mix(c, vec3(0.50, 0.32, 0.18), line * (1.0 - smoothstep(0.15, 0.3, w)) * (idx ? 0.7 : 0.45));
    }
  }
  // 대기 원근(안개): 눈에서 uFog.x부터 uFog.y까지 하늘색으로. 낮게 기울이면 지평선 쪽 땅이 하늘로 사라진다
  o = vec4(mix(c * (0.45 + 0.75 * l) * uLit, uFogC, smoothstep(uFog.x, uFog.y, vD)), 1.0);
}`;

// 경로 띠: 점마다 정점 2개(양옆). 앞뒤 점의 화면 방향으로 법선을 구해 화소 단위로 벌린다
const VS_ROUTE = `#version 300 es
precision highp float;
layout(location=0) in vec3 aP; layout(location=1) in vec3 aPrev; layout(location=2) in vec3 aNext;
layout(location=3) in float aSide;
uniform mat4 uMVP; uniform vec2 uOff, uRes; uniform float uZ, uLift, uHalf;
// uPull: 점을 눈 쪽으로 시선을 따라 그 비율만큼 당긴다. 화면 위치는 그대로이고 깊이만 앞선다.
// 멀리서 보면 지형이 거칠게 그려져 실제 높이의 선이 산등성이에 묻히므로(고속도로), 거리에 비례해 앞세운다. 경로는 0
uniform vec3 uEye; uniform float uPull;
out vec2 vP;
vec4 clip(vec3 p) {
  vec3 w = vec3(p.xy + uOff, p.z * uZ + uLift);
  return uMVP * vec4(uEye + (w - uEye) * (1.0 - uPull), 1.0);
}
void main() {
  vec4 c = clip(aP), a = clip(aPrev), b = clip(aNext);
  vP = aP.xy + uOff;
  vec2 s = c.xy / c.w * uRes, sa = a.xy / a.w * uRes, sb = b.xy / b.w * uRes;
  vec2 d = sb - sa;
  d = length(d) < 1e-4 ? vec2(1.0, 0.0) : normalize(d);
  c.xy += vec2(-d.y, d.x) * aSide * uHalf / uRes * c.w;
  gl_Position = c;
}`;
const FS_COLOR = `#version 300 es
precision highp float; uniform vec4 uColor; in vec2 vP; out vec4 o;
${FAR}
void main() { float k = farK(vP); if (k >= 1.0) discard; o = vec4(uColor.rgb, uColor.a * (1.0 - k)); }`;
// 후보·커서 점: 항상 화면을 향하는 원(테두리 포함)
const VS_PT = `#version 300 es
precision highp float;
layout(location=0) in vec3 aPos; layout(location=1) in vec4 aCol; layout(location=2) in vec4 aEdge;
uniform mat4 uMVP; out vec4 vCol, vEdge;
void main() { gl_Position = uMVP * vec4(aPos, 1.0); gl_PointSize = aEdge.a; vCol = aCol; vEdge = vec4(aEdge.rgb, 1.0); }`;
const FS_PT = `#version 300 es
precision mediump float; in vec4 vCol, vEdge; out vec4 o;
void main() { float r = length(gl_PointCoord - 0.5) * 2.0; if (r > 1.0) discard; o = r > 0.62 ? vEdge : vCol; }`;
// 바람 연기 띠: 정점은 카메라 기준 좌표(높이까지 GL 단위), aAS = (불투명도, 띠 옆 -1~1). 가장자리로 갈수록 옅게.
// 지형 그물이 실제 높이보다 거칠어 띠가 묻히지 않게 눈 쪽으로 조금 당긴다(고속도로와 같은 방식)
// 하늘: 화면 화소마다 시선 방향을 구해 높이(dir.z)로 지평선색 → 천정색, 해 둘레 빛, 노을(해 쪽 지평선), 구름(눈 위 3km 평면에
// 비친 잡음, 양 = 구름 덮임), 맑은 밤엔 별. 색·구름 양은 포커스 지역 날씨(setSky)와 해 높이로 JS가 정한다
const VS_SKY = `#version 300 es
layout(location=0) in vec2 aP; out vec2 vN;
void main() { vN = aP; gl_Position = vec4(aP, 0.0, 1.0); }`;
const FS_SKY = `#version 300 es
precision highp float;
uniform vec3 uF, uR, uU, uZen, uHor, uSun, uSunC, uCCol, uFogC; uniform vec2 uTan, uOff; uniform float uTw, uCloud, uNight, uZf;
in vec2 vN; out vec4 o;
float hash(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float noise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y); }
float fbm(vec2 p) { float v = 0.0, a = 0.5; for (int i = 0; i < 5; i++) { v += a * noise(p); p = p * 2.03 + 17.1; a *= 0.5; } return v; }
void main() {
  vec3 d = normalize(uF + uR * vN.x * uTan.x + uU * vN.y * uTan.y);
  float h = max(d.z, 0.0);
  vec3 c = mix(uHor, uZen, pow(h, 0.5));
  vec2 sh = normalize(uSun.xy + 1e-6), dh = normalize(d.xy + 1e-6);
  float toward = max(dot(sh, dh), 0.0);
  c = mix(c, vec3(0.98, 0.58, 0.36), uTw * pow(toward, 3.0) * exp(-h * 6.0) * (1.0 - 0.8 * uCloud));   // 노을: 해 쪽 지평선
  float sd = max(dot(d, uSun), 0.0);
  c += uSunC * (pow(sd, 900.0) * 3.0 + pow(sd, 18.0) * 0.22) * (1.0 - 0.9 * uCloud) * step(-0.02, uSun.z);
  if (uNight > 0.0 && d.z > 0.0) {   // 맑은 밤의 별: 낮 색 하늘 위에서도 보이게 흰 점 + 옅은 빛무리, 일부는 크게
    vec2 q = vec2(atan(d.y, d.x) * 260.0, asin(d.z) * 260.0), g = floor(q), f = fract(q) - 0.5;
    float r = hash(g), b = step(0.993, r), big = step(0.9985, r);
    float s = b * (smoothstep(0.5, 0.0, length(f)) * 0.7 + 0.3 * smoothstep(0.25, 0.0, length(f))) * (1.0 + big);
    c = mix(c, vec3(1.0, 0.98, 0.92), clamp(s * uNight * (1.0 - uCloud) * smoothstep(0.0, 0.03, d.z), 0.0, 1.0));
  }
  if (d.z > 0.002) {   // 구름 평면까지 거리는 지평선 쪽에서 120km로 끊어 무늬가 잘게 뭉개지지 않게
    vec2 p = uOff + d.xy / max(d.z, 0.025) * 3000.0 / 9000.0;
    float n = fbm(p) * 0.85 + fbm(p * 3.1) * 0.15;
    float cov = smoothstep(1.0 - uCloud - 0.05, 1.0 - uCloud + 0.25, n) * smoothstep(0.002, 0.03, d.z);
    vec3 cc = uCCol * (0.82 + 0.3 * n);
    c = mix(c, cc, cov * 0.95);
  }
  // 아래쪽은 땅의 안개색에서 시작해 위로 하늘색이 된다: 먼 땅(완전히 안개 낀 곳, 시선 높이 uZf)과 하늘 사이에 경계가 보이지 않게
  c = mix(uFogC, c, smoothstep(uZf, uZf + 0.045, d.z));
  o = vec4(c, 1.0);
}`;
const VS_SMOKE = `#version 300 es
precision highp float;
layout(location=0) in vec3 aP; layout(location=1) in vec2 aAS;
uniform mat4 uMVP; uniform vec3 uEye; uniform float uPull; out vec2 vAS;
void main() { vAS = aAS; gl_Position = uMVP * vec4(uEye + (aP - uEye) * (1.0 - uPull), 1.0); }`;
const FS_SMOKE = `#version 300 es
precision mediump float; in vec2 vAS; out vec4 o;
void main() { float e = 1.0 - vAS.y * vAS.y; o = vec4(0.98, 0.98, 0.99, vAS.x * e * e); }`;
const ROUTE_RGB = [0x25 / 255, 0x63 / 255, 0xeb / 255], ROUTE_PX = 4, LIFT_M = 8, PT_PX = 13, PICK_PX = 12;
const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255);

// --- 행렬 (열 우선) ---
function perspective(fov, asp, near, far) {
  const f = 1 / Math.tan(fov / 2), r = 1 / (near - far);
  return [f / asp, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * r, -1, 0, 0, 2 * far * near * r, 0];
}
function lookAt(e, c, up) {
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const nrm = a => { const l = Math.hypot(...a); return a.map(v => v / l); };
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const z = nrm(sub(e, c)), x = nrm(cross(up, z)), y = cross(z, x);
  return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, e), -dot(y, e), -dot(z, e), 1];
}
function mul(a, b) {
  const o = new Float32Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
    let s = 0;
    for (let k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k];
    o[c * 4 + r] = s;
  }
  return o;
}
function frustum(m) {   // 시야 평면 6개 (a, b, c, d): 안쪽이면 ax+by+cz+d >= 0
  const row = r => [m[r], m[4 + r], m[8 + r], m[12 + r]];
  const w = row(3), ps = [];
  for (let r = 0; r < 3; r++) {
    const v = row(r);
    ps.push(w.map((x, i) => x + v[i]), w.map((x, i) => x - v[i]));
  }
  return ps;
}
// 상자 b = [x0, y0, z0, x1, y1, z1]. 돌려주는 값: -1 = 밖, 그 밖은 아직 검사할 평면의 비트 마스크
function cull(planes, b, mask) {
  for (let i = 0; i < 6; i++) {
    if (!(mask & (1 << i))) continue;
    const [a, bb, c, d] = planes[i];
    const far = a * (a >= 0 ? b[3] : b[0]) + bb * (bb >= 0 ? b[4] : b[1]) + c * (c >= 0 ? b[5] : b[2]) + d;
    if (far < 0) return -1;   // 가장 안쪽 꼭짓점도 밖
    const near = a * (a >= 0 ? b[0] : b[3]) + bb * (bb >= 0 ? b[1] : b[4]) + c * (c >= 0 ? b[2] : b[5]) + d;
    if (near >= 0) mask &= ~(1 << i);   // 완전히 안쪽: 자식은 이 평면을 다시 보지 않는다
  }
  return mask;
}

// --- 좌표 ---
const toMerc = (lat, lng) => [lng * Math.PI / 180 * R, R * Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360))];
const toLatLng = (x, y) => [(2 * Math.atan(Math.exp(y / R)) - Math.PI / 2) * 180 / Math.PI, x / R * 180 / Math.PI];
const tileSize = z => 2 * HALF / 2 ** z;
const tileOf = (x, y, z) => [Math.floor((x + HALF) / tileSize(z)), Math.floor((HALF - y) / tileSize(z))];
const mpp = zoom => 2 * HALF / (256 * 2 ** zoom);   // 2D 지도 확대 단계의 화소당 m
// 줌은 2D처럼 늘 정수다. 줌 z일 때 화면 중앙 축척이 2D와 같아지는 카메라 거리, 그 반대, 갈 수 있는 정수 줌의 범위
const distOf = (z, h) => h * mpp(z) / 2 / Math.tan(FOV / 2);
const zoomOfDist = (d, h) => Math.log2(2 * HALF / 256 / (d * 2 * Math.tan(FOV / 2) / h));
const zoomRange = h => [Math.ceil(zoomOfDist(3e6, h) - 1e-6), Math.floor(zoomOfDist(MIN_DIST, h) + 1e-6)];
const clampZoom = (z, h) => { const [a, b] = zoomRange(h); return Math.min(b, Math.max(a, z)); };

let S = null;   // 현재 장면. exit에서 null

function compile(gl, VS, FS) {
  const sh = (type, src) => {
    const s = gl.createShader(type);
    gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  };
  const p = gl.createProgram();
  gl.attachShader(p, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, FS));
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  return p;
}

function setup(gl) {
  const prog = compile(gl, VS, FS);
  const inst = gl.createBuffer();
  const mesh = cells => {   // 공유 격자: 64칸(65×65 정점) 기본, 느리면 32칸. 치마 한 줄씩 더한다
    const vao = gl.createVertexArray(), G = cells + 3;
    gl.bindVertexArray(vao);
    const grid = new Float32Array(G * G * 2), idx = new Uint16Array((G - 1) ** 2 * 6);
    for (let j = 0, k = 0; j < G; j++) for (let i = 0; i < G; i++) { grid[k++] = i - 1; grid[k++] = j - 1; }
    for (let j = 0, k = 0; j < G - 1; j++) for (let i = 0; i < G - 1; i++) {
      const a = j * G + i, b = a + 1, c = a + G, d = c + 1;
      idx.set([a, c, b, b, c, d], k); k += 6;
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, grid, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, inst);
    gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 44, 0);
    gl.vertexAttribDivisor(1, 1);
    gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 4, gl.FLOAT, false, 44, 16);
    gl.vertexAttribDivisor(2, 1);
    gl.enableVertexAttribArray(3); gl.vertexAttribPointer(3, 3, gl.FLOAT, false, 44, 32);
    gl.vertexAttribDivisor(3, 1);
    return {vao, cells, count: idx.length};
  };
  const meshes = [mesh(GRID - 1), mesh((GRID - 1) / 2)];
  const vao = meshes[0].vao;

  const aniso = gl.getExtension('EXT_texture_filter_anisotropic');
  BASE_LAYERS = Math.min(512, gl.getParameter(gl.MAX_ARRAY_TEXTURE_LAYERS));
  const tex = (unit, w, ifmt, levels, layers = LAYERS) => {
    const t = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D_ARRAY, t);
    gl.texStorage3D(gl.TEXTURE_2D_ARRAY, levels, ifmt, w, w, layers);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MIN_FILTER, levels > 1 ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    if (levels > 1 && aniso) {   // 기울였을 때 도로 선·글자 반짝임 방지
      gl.texParameterf(gl.TEXTURE_2D_ARRAY, aniso.TEXTURE_MAX_ANISOTROPY_EXT,
        Math.min(8, gl.getParameter(aniso.MAX_TEXTURE_MAX_ANISOTROPY_EXT)));
    }
  };
  tex(0, N, gl.RG8, 1);         // 고도 257×257, R=하위 G=상위 바이트. 약 34MB
  tex(1, 256, gl.RGBA8, MIPS, BASE_LAYERS);  // 바탕 지도, 층별 밉맵. 512층 약 180MB
  // WebGL은 새 텍스처를 처음 쓸 때 통째로 0으로 지운다(256층이면 약 180ms). 타일을 받는 동안 GPU가 미리 지우게
  // 지금 한 화소씩 건드려 둔다. 그러지 않으면 첫 타일을 올리는 프레임이 그만큼 늦는다
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
  gl.activeTexture(gl.TEXTURE0);
  gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, 0, 1, 1, 1, gl.RG, gl.UNSIGNED_BYTE, new Uint8Array(2));
  gl.activeTexture(gl.TEXTURE1);
  for (let k = 0; k < MIPS; k++) gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, k, 0, 0, 0, 1, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
  gl.flush();
  gl.useProgram(prog);
  gl.uniform1i(gl.getUniformLocation(prog, 'uElev'), 0);
  gl.uniform1i(gl.getUniformLocation(prog, 'uBase'), 1);
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);   // 257×2바이트 행은 4의 배수가 아니다
  gl.enable(gl.DEPTH_TEST);   // 치마 벽은 보는 방향에 따라 뒷면이 되므로 면 컬링은 쓰지 않는다
  gl.clearColor(...SKY, 1);
  gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
  const U = (p, ...ns) => Object.fromEntries(ns.map(n => [n, gl.getUniformLocation(p, n)]));
  const attrs = (buf, sizes, stride) => {   // 붙어 있는 float 속성들
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    let off = 0;
    sizes.forEach((n, i) => { gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, n, gl.FLOAT, false, stride * 4, off * 4); off += n; });
  };
  const route = {prog: compile(gl, VS_ROUTE, FS_COLOR), vao: gl.createVertexArray(), buf: gl.createBuffer(), n: 0};
  gl.bindVertexArray(route.vao); attrs(route.buf, [3, 3, 3, 1], 10);
  Object.assign(route, U(route.prog, 'uMVP', 'uOff', 'uRes', 'uZ', 'uLift', 'uHalf', 'uColor', 'uEye', 'uPull', 'uCut', 'uCutK'));
  const hw = {vao: gl.createVertexArray(), buf: gl.createBuffer(), n: 0, nGround: 0};   // 고속도로: 경로 띠와 같은 셰이더
  gl.bindVertexArray(hw.vao); attrs(hw.buf, [3, 3, 3, 1], 10);
  const tr = {vao: gl.createVertexArray(), buf: gl.createBuffer(), n: 0, nGround: 0};   // 등산로: 같은 형식·셰이더
  gl.bindVertexArray(tr.vao); attrs(tr.buf, [3, 3, 3, 1], 10);
  const pts = {prog: compile(gl, VS_PT, FS_PT), vao: gl.createVertexArray(), buf: gl.createBuffer()};
  gl.bindVertexArray(pts.vao); attrs(pts.buf, [3, 4, 4], 11);
  Object.assign(pts, U(pts.prog, 'uMVP'));
  const sky = {prog: compile(gl, VS_SKY, FS_SKY), vao: gl.createVertexArray(), buf: gl.createBuffer()};
  gl.bindVertexArray(sky.vao); gl.bindBuffer(gl.ARRAY_BUFFER, sky.buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);   // 화면을 덮는 삼각형 하나
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  Object.assign(sky, U(sky.prog, 'uF', 'uR', 'uU', 'uTan', 'uZen', 'uHor', 'uSun', 'uSunC', 'uTw', 'uCloud', 'uCCol', 'uNight', 'uOff', 'uFogC', 'uZf'));
  const smoke = {prog: compile(gl, VS_SMOKE, FS_SMOKE), vao: gl.createVertexArray(), buf: gl.createBuffer()};
  gl.bindVertexArray(smoke.vao); attrs(smoke.buf, [3, 2], 5);
  Object.assign(smoke, U(smoke.prog, 'uMVP', 'uEye', 'uPull'));
  gl.bindVertexArray(null);
  return {prog, vao, meshes, inst, route, hw, tr, pts, sky, smoke, uMVP: gl.getUniformLocation(prog, 'uMVP'), uZ: gl.getUniformLocation(prog, 'uZ'),
    uCells: gl.getUniformLocation(prog, 'uCells'), uCut: gl.getUniformLocation(prog, 'uCut'), uCutK: gl.getUniformLocation(prog, 'uCutK'),
    uEye: gl.getUniformLocation(prog, 'uEye'), uFog: gl.getUniformLocation(prog, 'uFog'), uCont: gl.getUniformLocation(prog, 'uCont'),
    uFogC: gl.getUniformLocation(prog, 'uFogC'), uLit: gl.getUniformLocation(prog, 'uLit')};
}

// --- 경로·후보 ---
// 경로 고도는 /api/plan의 profile(60m 간격, z11 쌍선형)을 쓴다. 없으면 지금 GPU에 있는 타일에서 읽는다
// --- 고속도로(남한 본선, scripts/build_highways.py가 만든 highways.bin) ---
// 줌 10부터 경로 띠와 같은 방식(화면에서 늘 같은 두께)으로 바탕 그림 위에 따로 그린다. 한 번 받으면 남한 전체가
// 들어 있어(약 6만 점, 띠 삼각형 약 14만) 확대 중에도 흐려지지 않는다. 지표 높이를 따라 만들어(다리는 양 끝을 곧게)
// 늘 지표 위에 있고, 터널은 지표 위에 흐리게 그린다. 산 표시 반경의 2배 밖은 지운다(FAR). 줄과 줄 사이는 퇴화 삼각형으로 이어 그리기 한 번(지상·다리), 한 번(터널)
const HW_ZOOM = 10, HW_ORIGIN = [14.2e6, 4.3e6];   // 띠 좌표는 이 점 기준(f32 정밀도)
const HW_FILL = hex('#e892a2'), HW_CASE = hex('#c8385a');   // 바탕 지도의 고속도로 색(basemap.py)
const HW_PULL = 0.004;
let HIGHWAYS = null, HW_ON = true;
// 시설 점(주유소·편의점·하나로마트 토글): [{lat, lng, color, html}]. 후보 점과 같이 그리고 누르면 팝업
let POIS = [];
export function setPois(list) { POIS = list || []; if (S) render(); }
// 등고선(토글): 줌별 간격. 계곡선(굵게)은 5줄마다, 500m 간격이면 2줄마다(1000m)
let CONTOURS = false;
const contourStep = z => z <= 9 ? 500 : z <= 11 ? 200 : z === 12 ? 100 : z === 13 ? 50 : 20;
export function setContours(on) { CONTOURS = !!on; if (S) render(); }
export function setHighways(on) { HW_ON = !!on; if (S) render(); }
// 등산로(토글, 산림청 자료): index.html이 화면 중심에 온 산 하나의 줄만 골라 {lines, xyz}(highways.bin과 같은 꼴)로 넘긴다.
// 고속도로와 같은 띠로 줌 11부터 가는 갈색 선. 산이 바뀔 때마다 띠를 다시 만든다(산 하나 = 수백~수천 점)
const TR_ZOOM = 11, TR_ALL = 14, TR_FILL = hex('#9a3412'), TR_CASE = [1, 1, 1];
let TR_DATA = null;
let TR_NAME = null;   // {lat, lng, text}: 등산로 이름(줌 13부터, index.html이 정한다)
export function setTrailName(n) { TR_NAME = n || null; if (S) render(); }
export function setTrails(d) { TR_DATA = d || null; if (S) { buildTrails(); render(); } }
function buildTrails() {
  const h = S.g.tr; h.n = 0; h.nGround = 0;
  if (!TR_DATA?.lines.length) return;
  buildHighways(TR_DATA, h);
  if (!TR_DATA.lines[0].tunnel) return;
  h.nGround = 0;   // 주 등산로가 하나도 없으면 buildHighways가 전부를 앞쪽으로 셈한다
}
function loadHighways() { HIGHWAYS ??= loadLines('/static/highways.bin?v=4', '고속도로'); return HIGHWAYS; }
function loadLines(url, what) {
  return fetch(url).then(r => r.arrayBuffer()).then(buf => {
    const dv = new DataView(buf), L = dv.getUint32(0, true), P = dv.getUint32(4, true);
    const kinds = new Uint8Array(buf, 8, L), o = 8 + L + (-L & 3);
    const counts = new Uint32Array(buf.slice(o, o + L * 4)), xyz = new Int32Array(buf.slice(o + L * 4, o + L * 4 + P * 12));
    const lines = [];
    for (let i = 0, k = 0; i < L; k += counts[i] * 3, i++) lines.push({tunnel: kinds[i] === 2, a: k, n: counts[i]});
    lines.sort((a, b) => a.tunnel - b.tunnel);   // 지상·다리 먼저, 터널 뒤로
    return {lines, xyz};
  }).catch(e => { console.warn(what + ' 자료를 못 읽음', e); return null; });
}
function buildHighways(d, h = S.g.hw) {
  const {gl} = S;
  if (h.n || !d) return;   // 문맥이 살아 있는 동안 한 번만 만든다
  let total = 0;
  for (const l of d.lines) total += l.n * 2 + 2;
  const v = new Float32Array(total * 10), [ox, oy] = HW_ORIGIN, xyz = d.xyz;
  let k = 0;
  const put = (i, side, line) => {
    const p = j => { const q = line.a + Math.min(Math.max(j, 0), line.n - 1) * 3; return [xyz[q] - ox, xyz[q + 1] - oy, xyz[q + 2] / 10]; };
    v.set([...p(i), ...p(i - 1), ...p(i + 1), side], k); k += 10;
  };
  d.lines.forEach((line, li) => {
    if (li && line.tunnel && !d.lines[li - 1].tunnel) h.nGround = k / 10;   // 터널 시작: 앞쪽과 잇지 않는다
    else if (li) put(0, -1, line);   // 앞 줄 끝과 이 줄 처음을 퇴화 삼각형으로 잇는다(앞 줄 끝은 아래에서 한 번 더)
    for (let i = 0; i < line.n; i++) { put(i, -1, line); put(i, 1, line); }
    if (li < d.lines.length - 1 && !(d.lines[li + 1].tunnel && !line.tunnel)) put(line.n - 1, 1, line);
  });
  if (!h.nGround) h.nGround = k / 10;
  gl.bindBuffer(gl.ARRAY_BUFFER, h.buf);
  gl.bufferData(gl.ARRAY_BUFFER, v.subarray(0, k), gl.STATIC_DRAW);
  h.n = k / 10;
}
function cutNow() {   // FAR의 uCut: 가장 바깥 띠(BANDS-1)의 포커스 영역 긴 반지름(메르카토르 m), 앞쪽 수평 방향, 그 중심까지 민 거리.
  const R = radiusKm(zoomNow());   // S.cutK = 긴/짧은 반지름(옆 거리를 그만큼 늘려 잰다)
  S.cutK = 1;
  if (!R) return [0, 0, 1, 0];
  const f = focus3d(R * 2 ** (BANDS - 1));
  S.cutK = f.a / f.b;
  return [f.a, f.fx, f.fy, f.off];
}
function drawTrails() {   // 주 등산로(0..nGround)는 줌 11부터, 샛길(nGround..n)은 줌 14부터 가늘고 흐리게
  const {gl, g, cam} = S, h = g.tr, r = g.route, z = zoomNow();
  if (!h.n || z < TR_ZOOM - 0.5) return;
  const dpr = window.devicePixelRatio || 1, w = Math.min(1.5 + (z - TR_ZOOM) * 0.4, 3.2) * dpr;   // 줌 11 1.5px → 15 3.1px
  gl.useProgram(r.prog); gl.bindVertexArray(h.vao);
  gl.uniformMatrix4fv(r.uMVP, false, S.mvp);
  gl.uniform2f(r.uOff, HW_ORIGIN[0] - cam.x, HW_ORIGIN[1] - cam.y);
  gl.uniform2f(r.uRes, S.canvas.width / 2, S.canvas.height / 2);
  gl.uniform1f(r.uZ, S.zScale); gl.uniform1f(r.uLift, LIFT_M * S.zScale);
  gl.uniform3f(r.uEye, ...S.basis.e); gl.uniform1f(r.uPull, HW_PULL); gl.uniform4f(r.uCut, ...S.cut); gl.uniform1f(r.uCutK, S.cutK);
  gl.depthMask(false); gl.enable(gl.BLEND); gl.depthFunc(gl.LEQUAL);
  if (h.n > h.nGround && z >= TR_ALL - 0.5) {
    gl.uniform1f(r.uHalf, w * 0.3 + 0.6 * dpr); gl.uniform4f(r.uColor, ...TR_CASE, 0.4);
    gl.drawArrays(gl.TRIANGLE_STRIP, h.nGround, h.n - h.nGround);
    gl.uniform1f(r.uHalf, w * 0.3); gl.uniform4f(r.uColor, ...TR_FILL, 0.7);
    gl.drawArrays(gl.TRIANGLE_STRIP, h.nGround, h.n - h.nGround);
  }
  gl.uniform1f(r.uHalf, w / 2 + 0.8 * dpr); gl.uniform4f(r.uColor, ...TR_CASE, 0.55);
  gl.drawArrays(gl.TRIANGLE_STRIP, 0, h.nGround);
  gl.uniform1f(r.uHalf, w / 2); gl.uniform4f(r.uColor, ...TR_FILL, 0.95);
  gl.drawArrays(gl.TRIANGLE_STRIP, 0, h.nGround);
  gl.depthFunc(gl.LESS); gl.depthMask(true); gl.disable(gl.BLEND);
  gl.uniform1f(r.uPull, 0); gl.uniform3f(r.uEye, 0, 0, 0); gl.uniform4f(r.uCut, 0, 0, 1, 0); gl.uniform1f(r.uCutK, 1);
}
function drawHighways() {
  const {gl, g, cam} = S, h = g.hw, r = g.route, z = zoomNow();
  if (!HW_ON || !h.n || z < HW_ZOOM - 0.5) return;
  const dpr = window.devicePixelRatio || 1, w = Math.min(2 + (z - HW_ZOOM) * 0.6, 5) * dpr;   // 줌 10 2px → 15 5px
  gl.useProgram(r.prog); gl.bindVertexArray(h.vao);
  gl.uniformMatrix4fv(r.uMVP, false, S.mvp);
  gl.uniform2f(r.uOff, HW_ORIGIN[0] - cam.x, HW_ORIGIN[1] - cam.y);
  gl.uniform2f(r.uRes, S.canvas.width / 2, S.canvas.height / 2);
  gl.uniform1f(r.uZ, S.zScale); gl.uniform1f(r.uLift, LIFT_M * S.zScale);
  gl.uniform3f(r.uEye, ...S.basis.e); gl.uniform1f(r.uPull, HW_PULL); gl.uniform4f(r.uCut, ...S.cut); gl.uniform1f(r.uCutK, S.cutK);
  gl.depthMask(false); gl.enable(gl.BLEND);
  gl.depthFunc(gl.LEQUAL);   // 지상·다리: 테두리 → 속
  gl.uniform1f(r.uHalf, (w / 2 + dpr)); gl.uniform4f(r.uColor, ...HW_CASE, 1);
  gl.drawArrays(gl.TRIANGLE_STRIP, 0, h.nGround);
  gl.uniform1f(r.uHalf, w / 2); gl.uniform4f(r.uColor, ...HW_FILL, 1);
  gl.drawArrays(gl.TRIANGLE_STRIP, 0, h.nGround);
  if (h.n > h.nGround) {   // 터널: 지표를 따라 테두리 없이 흐리게
    gl.uniform1f(r.uHalf, w / 2); gl.uniform4f(r.uColor, ...HW_CASE, 0.4);
    gl.drawArrays(gl.TRIANGLE_STRIP, h.nGround, h.n - h.nGround);
  }
  gl.depthFunc(gl.LESS); gl.depthMask(true); gl.disable(gl.BLEND);
  gl.uniform1f(r.uPull, 0); gl.uniform3f(r.uEye, 0, 0, 0); gl.uniform4f(r.uCut, 0, 0, 1, 0); gl.uniform1f(r.uCutK, 1);   // 경로 띠는 당기지도 지우지도 않는다
}

// --- 하늘(포커스 지역 날씨 + 해 높이) ---
// setSky({sky: 'DB01'~'DB04'(맑음·구름조금·구름많음·흐림), prep: 0 없음·1 비·2 비/눈·3 눈·4 소나기, time?: Date(시험용)}).
// 해 높이로 낮(> 6°) · 어스름(-6~6°, 노을) · 밤(< -6°)을 섞는다. 안개색 = 지평선색이라 먼 땅이 하늘로 자연스럽게 사라진다
let WX_SKY = null;
const SKY_DAY = {   // [천정, 지평선, 구름 양, 구름색, 지형 밝기]
  DB01: [[0.30, 0.55, 0.88], [0.78, 0.88, 0.96], 0.12, [1, 1, 1], 1],
  DB02: [[0.33, 0.57, 0.87], [0.79, 0.88, 0.95], 0.35, [0.98, 0.98, 1], 1],
  DB03: [[0.45, 0.60, 0.80], [0.80, 0.86, 0.91], 0.62, [0.90, 0.91, 0.93], 0.95],
  DB04: [[0.60, 0.64, 0.69], [0.80, 0.82, 0.84], 0.92, [0.78, 0.80, 0.83], 0.88],
  rain: [[0.42, 0.46, 0.51], [0.64, 0.67, 0.70], 1.0, [0.55, 0.58, 0.62], 0.8],
  snow: [[0.70, 0.72, 0.76], [0.87, 0.88, 0.90], 1.0, [0.86, 0.87, 0.89], 0.92]};
export function setSky(w) { WX_SKY = w || null; if (S) render(); }
function sunPos(lat, lng, date) {   // 해 고도·방위(라디안, 방위는 북=0 시계방향). NOAA 간이식
  const d = (date.getTime() / 86400000) + 2440587.5 - 2451545.0, g = (357.529 + 0.98560028 * d) * Math.PI / 180;
  const q = 280.459 + 0.98564736 * d, L = (q + 1.915 * Math.sin(g) + 0.020 * Math.sin(2 * g)) * Math.PI / 180;
  const e = (23.439 - 0.00000036 * d) * Math.PI / 180, dec = Math.asin(Math.sin(e) * Math.sin(L));
  const ra = Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L));
  const gmst = (18.697374558 + 24.06570982441908 * d) % 24, ha = ((gmst * 15 + lng) * Math.PI / 180) - ra;
  const la = lat * Math.PI / 180, alt = Math.asin(Math.sin(la) * Math.sin(dec) + Math.cos(la) * Math.cos(dec) * Math.cos(ha));
  const az = Math.atan2(-Math.sin(ha), Math.tan(dec) * Math.cos(la) - Math.sin(la) * Math.cos(ha));
  return {alt, az};
}
const mixv = (a, b, t) => a.map((v, i) => v + (b[i] - v) * t);
function skyState() {   // → S.sky: 하늘 셰이더·안개·지형 밝기에 쓸 값
  const [lat, lng] = toLatLng(S.cam.x, S.cam.y), w = WX_SKY;
  const key = !w ? 'DB01' : [1, 4].includes(w.prep) ? 'rain' : [2, 3].includes(w.prep) ? 'snow' : SKY_DAY[w.sky] ? w.sky : 'DB01';
  let [zen, hor, cloud, ccol, lit] = SKY_DAY[key];
  if (!w) { hor = SKY; cloud = 0.25; }   // 날씨를 받기 전: 예전 하늘색
  const sun = sunPos(lat, lng, w?.time ?? new Date()), altD = sun.alt * 180 / Math.PI;
  const night = Math.min(1, Math.max(0, (-altD - 2) / 10)), tw = Math.max(0, 1 - Math.abs(altD - 1) / 8);   // 어스름: 해 높이 -7~9°
  // 밤: 하늘만 밤색(맑으면 별). 지도(지형 밝기·안개색)는 낮 그대로 밝게 둔다. 하늘 지평선은 약간 밝은 남색이라 밝은 땅과 이어져도 어색하지 않게
  hor = mixv(hor, [0.93, 0.80, 0.70], tw * 0.35 * (1 - cloud));
  const fog = hor;
  const nZen = mixv([0.02, 0.04, 0.11], [0.08, 0.08, 0.10], cloud), nHor = mixv([0.22, 0.29, 0.42], [0.26, 0.27, 0.30], cloud);
  zen = mixv(zen, nZen, night); hor = mixv(hor, nHor, night); ccol = mixv(ccol, [0.20, 0.21, 0.24], night);
  const sunV = [Math.sin(sun.az) * Math.cos(sun.alt), Math.cos(sun.az) * Math.cos(sun.alt), Math.sin(sun.alt)];   // 동=+x, 북=+y
  S.sky = {zen, hor, fog, cloud, ccol, lit, tw, night, stars: key === 'DB01' || key === 'DB02' ? night : 0, sun: sunV, key, altD};
}
function drawSky() {
  const {gl} = S, k = S.g.sky, b = S.basis, sk = S.sky, W = S.canvas.clientWidth, H = S.canvas.clientHeight, tn = Math.tan(FOV / 2);
  gl.disable(gl.DEPTH_TEST); gl.depthMask(false);
  gl.useProgram(k.prog); gl.bindVertexArray(k.vao);
  gl.uniform3f(k.uF, ...b.f); gl.uniform3f(k.uR, ...b.r); gl.uniform3f(k.uU, ...b.u); gl.uniform2f(k.uTan, tn * W / H, tn);
  gl.uniform3f(k.uZen, ...sk.zen); gl.uniform3f(k.uHor, ...sk.hor); gl.uniform3f(k.uSun, ...sk.sun);
  gl.uniform3f(k.uSunC, 1.0, 0.93, 0.78); gl.uniform1f(k.uTw, sk.tw); gl.uniform1f(k.uCloud, sk.cloud);
  gl.uniform3f(k.uCCol, ...sk.ccol); gl.uniform1f(k.uNight, sk.stars);
  // 안개가 다 낀 거리(FOG[1] × 카메라 거리)의 땅이 보이는 시선 높이(음수: 눈 아래). 하늘은 거기서 안개색으로 시작한다
  gl.uniform3f(k.uFogC, ...sk.fog); gl.uniform1f(k.uZf, -(b.e[2] - b.gz) / Math.hypot(FOG[1] * S.cam.dist, b.e[2] - b.gz));
  gl.uniform2f(k.uOff, ((S.cam.x + b.e[0]) / 9000) % 1000, ((S.cam.y + b.e[1]) / 9000) % 1000);   // 구름은 눈과 함께 옮겨 간다
  gl.drawArrays(gl.TRIANGLES, 0, 3);
  gl.enable(gl.DEPTH_TEST); gl.depthMask(true);
}

// --- 바람(A안: 지표 한 층) ---
// 영역: 파란 포커스 영역(focus3d, 기울기에 따라 원 → 세로 타원) 전체. 그 안에서만 연기가 지형을 타고 흐르고,
// 줄기는 화면 기준으로 고르게(할턴 수열) 골라 영역 안인 것만 뿌린다. 바람장은 영역 중심 둘레 정사각 격자(256칸, 북쪽 위,
// 한 변 = 영역 긴 반지름 × 2.3)에서 windworker.js가 계산하고(입력 바람 한 값 + 지형), 바람·반경이 바뀌거나
// 영역 중심이 0.3R 넘게 옮겨지거나 영역 크기가 25% 넘게 바뀌면 다시 계산한다.
// 연기 길이 = 그 자리 풍속: 꼬리는 WIND_T초 동안 지나온 자리이고, 화면 중심 깊이에서 1 m/s가 40px이 되게 빠르기를 맞춘다
let WIND = null, WIND_WORKER = null;
// 줄기 수는 풍속에 반비례(줄기가 길수록 적게)해서 화면을 덮는 양을 비슷하게 둔다: 2.5 m/s 이하 WIND_PARTS개(처음 600의 1/2)
const WIND_N = 256, WIND_PARTS = 300, WIND_K = 20, WIND_T = 1.6, WIND_PX = 40, WIND_LIFT = 25;
export function setWind(w) {   // {vec(불어오는 쪽, 도), wsd(m/s)} 또는 null
  WIND = w && w.vec != null && w.wsd != null ? w : null;
  if (!S) return;
  S.wind = WIND ? {field: null, want: null, busy: false, parts: null, last: 0, missing: 0} : null;
  render();
}
function windArea() {   // 지금 카메라의 파란 포커스 영역(메르카토르): 중심, 옆 반지름 a, 앞뒤 반지름 b, 앞 방향
  const R = radiusKm(zoomNow());
  if (!R) return null;
  const F = focus3d(R);
  return {R, m: F.m, a: F.b, b: F.a, x: F.x, y: F.y, fx: F.fx, fy: F.fy};
}
const windQ = (A, x, y) => {   // 타원 안 정도(1 = 가장자리)
  const dx = x - A.x, dy = y - A.y, f = dx * A.fx + dy * A.fy, s = dx * A.fy - dy * A.fx;
  return Math.sqrt((s / A.a) ** 2 + (f / A.b) ** 2);
};
function windIdle() {   // 고도 타일이 다 올라온 뒤: 비어 있던 칸이 있었거나 다시 계산할 때가 되면 계산
  const W = S.wind;
  if (!W || W.busy) return;
  const A = windArea();
  if (!A) return;
  const F = W.field, half = 1.15 * Math.max(A.a, A.b);
  const moved = !F || F.R !== A.R || Math.hypot(F.cx - A.x, F.cy - A.y) > 0.3 * A.R * A.m || Math.abs(F.half / half - 1) > 0.25 || F.wind !== WIND;
  // 고도 타일이 덜 올라와 빈 칸이 많았으면 몇 번 더(바다는 고도 타일이 없어 늘 비므로 3번까지만)
  if (!(moved || (F.missing > 0 && F.retry < 3)) || performance.now() - W.last < 1000) return;
  W.busy = true; W.last = performance.now();
  const n = WIND_N, dx = 2 * half / n, x0 = A.x - half + dx / 2, y0 = A.y - half + dx / 2;
  const tiles = [...S.elev.values()].filter(t => t.state === 2 && t.h && t.layer !== ZERO_LAYER).filter(t => {
    const sz = tileSize(t.z), w = -HALF + t.x * sz, nn = HALF - t.y * sz;
    return w < x0 + 2 * half && w + sz > x0 && nn > y0 && nn - sz < y0 + 2 * half;
  });
  const h = new Float32Array(n * n);
  let missing = 0;
  for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
    const v = heightIn(tiles, x0 + i * dx, y0 + j * dx, dx / 2);
    if (v == null) missing++;
    h[j * n + i] = v ?? 0;
  }
  const to = (WIND.vec + 180) * Math.PI / 180, id = performance.now();
  const job = {id, R: A.R, cx: A.x, cy: A.y, half, x0, y0, dx, n, h, wind: WIND, missing: missing > n * n * 0.02 ? missing : 0, retry: moved ? 0 : F.retry + 1};
  WIND_WORKER ??= new Worker('/static/windworker.js');
  const me = S;
  WIND_WORKER.onmessage = e => {
    if (S !== me || !S.wind) return;
    S.wind.busy = false;
    if (e.data.id !== id || job.wind !== WIND) return;
    S.wind.field = {...job, u: e.data.u, v: e.data.v, ms: e.data.ms};
    render();
  };
  WIND_WORKER.postMessage({id, n, dx, h, u0: Math.sin(to) * WIND.wsd, v0: Math.cos(to) * WIND.wsd});
}
function heightIn(tiles, x, y, minPix) {   // heightAt과 같되 미리 고른 타일만 보고, 없으면 null
  let best = null;
  for (const t of tiles) {
    const size = tileSize(t.z), u = (x - (-HALF + t.x * size)) / size, v = (HALF - t.y * size - y) / size;
    if (!(u >= 0 && u < 1 && v >= 0 && v < 1)) continue;
    const ok = size / 256 >= minPix;
    if (best && (best.ok ? !ok || t.z <= best.z : !ok && t.z >= best.z)) continue;
    best = {t, u, v, ok, z: t.z};
  }
  if (!best) return null;
  const {t, u, v} = best, fx = u * 256, fy = v * 256, i = Math.floor(fx), j = Math.floor(fy), a = fx - i, b = fy - j;
  const H = (p, q) => t.h[q * N + p];
  return ((H(i, j) * (1 - a) + H(i + 1, j) * a) * (1 - b) + (H(i, j + 1) * (1 - a) + H(i + 1, j + 1) * a) * b) * 0.1;
}
function windSample(F, x, y) {   // 격자 쌍선형: [u, v, 높이] 또는 격자 밖이면 null
  const fi = (x - F.x0) / F.dx, fj = (y - F.y0) / F.dx, i = Math.floor(fi), j = Math.floor(fj);
  if (i < 0 || j < 0 || i >= F.n - 1 || j >= F.n - 1) return null;
  const a = fi - i, b = fj - j, k = j * F.n + i, n = F.n;
  const L = A => (A[k] * (1 - a) + A[k + 1] * a) * (1 - b) + (A[k + n] * (1 - a) + A[k + n + 1] * a) * b;
  return [L(F.u), L(F.v), L(F.h)];
}
// 할턴 수열(겹치지 않게 고르게 퍼지는 0~1 수)
const halton = (i, b) => { let f = 1, r = 0; for (i += 1; i > 0; i = Math.floor(i / b)) { f /= b; r += f * (i % b); } return r; };
function windSpawn(p, A, F) {
  // 화면 기준으로 고르게: 줄기 i는 화면의 제 자리(할턴 수열 + 조금 흔들림)를 땅으로 내려, 파란 영역 안이면 거기서
  // 다시 태어난다. 땅 기준으로 뿌리면 기울였을 때 멀리 길게 늘어난 영역에 몰려 가까운 쪽이 빈다
  const Wd = S.canvas.clientWidth, Hd = S.canvas.clientHeight, ok = () => windQ(A, p.x, p.y) < 0.97 && windSample(F, p.x, p.y);
  for (let tries = 0; tries < 16; tries++) {
    const j = tries ? 0.5 : 0.04;   // 첫 번째는 제 자리 근처, 안 되면 아무 데나
    const u = (halton(p.i, 2) + (Math.random() - 0.5) * j + 1) % 1, v = (halton(p.i, 3) + (Math.random() - 0.5) * j + 1) % 1;
    const g = ground(S.basis, (tries ? Math.random() : u) * Wd, (tries ? Math.random() : v) * Hd);
    if (!g) continue;
    p.x = S.cam.x + g[0]; p.y = S.cam.y + g[1];
    if (ok()) break;
  }
  p.age = 0; p.life = 3 + Math.random() * 4; p.n = 0; p.acc = 0;
}
function drawWind() {
  const W = S.wind, F = W?.field;
  if (!F) return;
  const A = windArea();
  if (!A) return;
  const now = performance.now(), dt = Math.min(0.05, (now - (W.t || now)) / 1000); W.t = now;
  const K = WIND_K, mppC = S.cam.dist * 2 * Math.tan(FOV / 2) / S.canvas.clientHeight;   // 화면 중심의 메르카토르 m/화소
  const speed = WIND_PX * mppC / WIND_T;   // 1 m/s → 초당 메르카토르 m
  if (!W.parts) {
    const cnt = Math.round(WIND_PARTS * Math.min(1, 2.5 / Math.max(0.5, WIND.wsd)));
    W.parts = Array.from({length: cnt}, (_, i) => ({i, tr: new Float32Array(K * 3)}));
    for (const p of W.parts) { windSpawn(p, A, F); p.age = Math.random() * p.life; }
  }
  const dpr = window.devicePixelRatio || 1, zs = S.zScale, cx = S.cam.x, cy = S.cam.y, step = WIND_T / K;
  const eye = S.basis.e, pxAt = 2 * Math.tan(FOV / 2) / S.canvas.height;   // 눈에서 거리 1인 곳의 장치 화소 하나 크기
  const verts = W.verts ??= new Float32Array(WIND_PARTS * (2 * (K + 1) + 2) * 5);
  let nv = 0;
  const put = (x, y, z, al, side) => { const o = nv++ * 5; verts[o] = x; verts[o + 1] = y; verts[o + 2] = z; verts[o + 3] = al; verts[o + 4] = side; };
  for (const p of W.parts) {
    p.age += dt;
    const w = windSample(F, p.x, p.y);
    if (!w || p.age > p.life || windQ(A, p.x, p.y) > 1) { windSpawn(p, A, F); continue; }
    p.x += w[0] * speed * dt; p.y += w[1] * speed * dt;
    p.acc += dt;
    if (p.acc >= step || !p.n) {   // 꼬리 점: step초마다 하나(가장 오래된 것부터 밀려난다)
      p.acc = 0;
      p.tr.copyWithin(3, 0, (K - 1) * 3);
      p.tr[0] = p.x; p.tr[1] = p.y; p.tr[2] = p.z = heightAt(p.x, p.y);   // 높이는 올라온 가장 세밀한 고도 타일에서(격자 높이는 거칠어 능선에 묻힌다)
      p.n = Math.min(K, p.n + 1);
    }
    if (p.n < 2) continue;
    // 가장자리·나고 사라질 때 옅게
    const q = windQ(A, p.x, p.y), fade = Math.min(1, p.age / 0.6, (p.life - p.age) / 1, (1 - q) / 0.1);
    if (fade <= 0.01) continue;
    // 띠: 머리(지금 위치) → 꼬리. 띠는 늘 눈을 향하게(옆 = 진행 방향 × 시선) 세우고, 너비는 화면에서 머리 1.6px → 꼬리 5px
    const pts = [[p.x, p.y, p.z]];
    for (let k = 0; k < p.n; k++) pts.push([p.tr[k * 3], p.tr[k * 3 + 1], p.tr[k * 3 + 2]]);
    const m = pts.length;
    for (let k = 0; k < m; k++) {
      const a = pts[Math.max(0, k - 1)], b = pts[Math.min(m - 1, k + 1)];
      const X = pts[k][0] - cx, Y = pts[k][1] - cy, Z = (pts[k][2] + WIND_LIFT) * zs;
      const tx = a[0] - b[0], ty = a[1] - b[1], tz = (a[2] - b[2]) * zs;          // 진행 방향
      const vx = X - eye[0], vy = Y - eye[1], vz = Z - eye[2], dist = Math.hypot(vx, vy, vz);
      let sx = ty * vz - tz * vy, sy = tz * vx - tx * vz, sz = tx * vy - ty * vx;  // 옆 = 진행 × 시선
      const l = Math.hypot(sx, sy, sz) || 1;
      const f = 1 - k / (m - 1), half = (0.8 + 1.7 * (1 - f)) * dpr * dist * pxAt / l, al = fade * (0.05 + 0.45 * f);
      sx *= half; sy *= half; sz *= half;
      if (k === 0) put(X - sx, Y - sy, Z - sz, 0, -1);   // 앞 띠와 잇는 퇴화 삼각형
      put(X - sx, Y - sy, Z - sz, al, -1);
      put(X + sx, Y + sy, Z + sz, al, 1);
      if (k === m - 1) put(X + sx, Y + sy, Z + sz, 0, 1);
    }
  }
  W.nv = nv;
  if (!nv) return;
  const {gl, g} = S, sm = g.smoke;
  gl.useProgram(sm.prog); gl.bindVertexArray(sm.vao);
  gl.bindBuffer(gl.ARRAY_BUFFER, sm.buf); gl.bufferData(gl.ARRAY_BUFFER, verts.subarray(0, nv * 5), gl.STREAM_DRAW);
  gl.uniformMatrix4fv(sm.uMVP, false, S.mvp); gl.uniform3f(sm.uEye, ...S.basis.e); gl.uniform1f(sm.uPull, HW_PULL);
  gl.depthMask(false); gl.enable(gl.BLEND); gl.depthFunc(gl.LEQUAL);
  gl.drawArrays(gl.TRIANGLE_STRIP, 0, nv);
  gl.depthFunc(gl.LESS); gl.depthMask(true); gl.disable(gl.BLEND);
}

function buildRoute(plan) {
  const {gl} = S, r = S.g.route;
  r.n = 0; S.routeOrigin = null;
  const pf = plan?.profile, src = pf?.path?.length > 1 ? pf.path : plan?.path;
  if (!src || src.length < 2) return;
  const m = src.map(([lng, lat]) => toMerc(lat, lng));
  const h = pf?.path === src ? pf.elev_m : m.map(([x, y]) => heightAt(x, y));
  const [ox, oy] = S.routeOrigin = m[0], n = m.length;   // 띠 좌표는 첫 점 기준(f32), 카메라와의 차이는 uOff로
  const p = i => [m[i][0] - ox, m[i][1] - oy, h[i]];
  const v = new Float32Array(n * 2 * 10);
  for (let i = 0, k = 0; i < n; i++) {
    const a = p(i), pr = p(Math.max(i - 1, 0)), nx = p(Math.min(i + 1, n - 1));
    for (const side of [-1, 1]) { v.set([...a, ...pr, ...nx, side], k); k += 10; }
  }
  gl.bindBuffer(gl.ARRAY_BUFFER, r.buf);
  gl.bufferData(gl.ARRAY_BUFFER, v, gl.STATIC_DRAW);
  r.n = n * 2;
  S.routeBox = m.reduce((b, [x, y]) => [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x), Math.max(b[3], y)],
    [Infinity, Infinity, -Infinity, -Infinity]);
}

function pointsNow() {   // 후보와 커서를 카메라 기준 좌표로 (매 프레임, 수십 개)
  const list = S.markers.map(mk => ({mk, ll: [mk.lng, mk.lat], col: [...hex(mk.color), 1], edge: [1, 1, 1, PT_PX]}));
  for (const mk of POIS) list.push({mk, ll: [mk.lng, mk.lat], col: [...hex(mk.color), 1], edge: [1, 1, 1, PT_PX * 0.75]});
  if (S.cursor) list.push({ll: S.cursor, col: [1, 1, 1, 1], edge: [0.07, 0.07, 0.07, PT_PX]});
  const dpr = window.devicePixelRatio || 1;
  for (const q of list) {
    const [x, y] = toMerc(q.ll[1], q.ll[0]);
    q.pos = [x - S.cam.x, y - S.cam.y, (heightAt(x, y) + LIFT_M) * S.zScale];
    q.edge[3] *= dpr;
  }
  return list;
}

function project(p) {   // 카메라 기준 좌표 → 캔버스 CSS 화소. 카메라 뒤면 null
  const m = S.mvp, w = m[3] * p[0] + m[7] * p[1] + m[11] * p[2] + m[15];
  if (w <= 0) return null;
  const x = (m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12]) / w, y = (m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13]) / w;
  return [(x + 1) / 2 * S.canvas.clientWidth, (1 - y) / 2 * S.canvas.clientHeight];
}

function drawOverlays() {
  const {gl, g, cam} = S;
  drawTrails();
  drawHighways();   // 경로가 고속도로 위에 오게 먼저
  if (g.route.n && S.routeOrigin) {
    const r = g.route, dpr = window.devicePixelRatio || 1;
    gl.useProgram(r.prog); gl.bindVertexArray(r.vao);
    gl.uniformMatrix4fv(r.uMVP, false, S.mvp);
    gl.uniform2f(r.uOff, S.routeOrigin[0] - cam.x, S.routeOrigin[1] - cam.y);
    gl.uniform2f(r.uRes, S.canvas.width / 2, S.canvas.height / 2);
    gl.uniform1f(r.uZ, S.zScale); gl.uniform1f(r.uLift, LIFT_M * S.zScale); gl.uniform1f(r.uHalf, ROUTE_PX / 2 * dpr);
    gl.depthMask(false); gl.enable(gl.BLEND);
    gl.depthFunc(gl.GREATER); gl.uniform4f(r.uColor, ...ROUTE_RGB, 0.3);   // 산 뒤로 넘어간 부분
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, r.n);
    gl.depthFunc(gl.LEQUAL); gl.uniform4f(r.uColor, ...ROUTE_RGB, 1);      // 보이는 부분
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, r.n);
    gl.depthFunc(gl.LESS); gl.depthMask(true); gl.disable(gl.BLEND);
  }
  drawWind();
  const pts = S.pts = pointsNow();
  if (pts.length) {
    const p = g.pts, v = new Float32Array(pts.length * 11);
    pts.forEach((q, i) => v.set([...q.pos, ...q.col, ...q.edge], i * 11));
    gl.useProgram(p.prog); gl.bindVertexArray(p.vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, p.buf); gl.bufferData(gl.ARRAY_BUFFER, v, gl.DYNAMIC_DRAW);
    gl.uniformMatrix4fv(p.uMVP, false, S.mvp);
    gl.disable(gl.DEPTH_TEST);   // 후보는 산에 가려도 늘 보이게(클릭 대상)
    gl.drawArrays(gl.POINTS, 0, pts.length);
    gl.enable(gl.DEPTH_TEST);
  }
  gl.bindVertexArray(g.vao);
  if (S.popup) {   // 팝업은 후보를 따라간다
    const at = project(S.popup.pos());
    S.popup.el.style.display = at ? '' : 'none';
    if (at) S.popup.el.style.transform = `translate(${at[0]}px, ${at[1]}px) translate(-50%, calc(-100% - 10px))`;
  }
}

function pick(cx, cy) {   // 화면 좌표 거리로 가장 가까운 후보
  let best = null, bd = PICK_PX;
  for (const q of S.pts || []) {
    if (!q.mk) continue;
    const at = project(q.pos);
    const d = at && Math.hypot(at[0] - cx, at[1] - cy);
    if (at && d < bd) { bd = d; best = q.mk; }
  }
  closePopup();
  if (!best) return;
  const el = document.createElement('div');
  el.className = 'm3d-popup';
  el.style.cssText = 'position:absolute;left:0;top:0;z-index:2;background:#fff;border-radius:6px;padding:6px 22px 6px 8px;' +
    'font:13px sans-serif;box-shadow:0 1px 4px rgba(0,0,0,.35);white-space:nowrap;pointer-events:auto';
  el.innerHTML = best.html;   // 2D 팝업과 같은 내용(index.html이 이미 이스케이프함)
  const x = document.createElement('button');
  x.textContent = '×'; x.title = '닫기';
  x.style.cssText = 'position:absolute;right:2px;top:1px;border:0;background:none;font-size:15px;cursor:pointer';
  x.onclick = closePopup;
  el.appendChild(x);
  S.canvas.parentElement.appendChild(el);
  const mk = best;
  S.popup = {el, mk, pos: () => { const [mx, my] = toMerc(mk.lat, mk.lng);
    return [mx - S.cam.x, my - S.cam.y, (heightAt(mx, my) + LIFT_M) * S.zScale]; }};
  render();
}
function labelAt(x, y) {   // 그 화면 점에 그려진, 누를 수 있는 지명(행정구역·산)
  return S?.lab.hits?.find(h => h.b.some(q => x >= q[0] - 2 && x <= q[2] + 2 && y >= q[1] - 2 && y <= q[3] + 2));
}
function closePopup() { S?.popup?.el.remove(); if (S) S.popup = null; }

// --- 타일 ---
function tile(z, x, y, parent) {
  const key = `${z}/${x}/${y}`;
  let t = S.cache.get(key);
  if (!t) {
    const size = tileSize(z);
    const [lo, hi] = RANGES?.get(key) ?? (z > MAX_Z || hasDem({z, x, y}) ? null : [0, 0])   // 고도 자료가 없는 곳은 바다 0
      ?? (parent ? [parent.lo, parent.hi] : H_UNKNOWN);
    t = {key, z, x, y, size, west: -HALF + x * size, north: HALF - y * size, lo, hi,
      state: 0, layer: -1, h: null, ctrl: null, used: 0, kids: null};   // state 0 없음, 1 받는 중, 2 GPU에 있음
    S.cache.set(key, t);
  }
  return t;
}
// 고도는 바탕보다 두 단계 거친 타일에서 가져온다(MapLibre 지형과 같은 차이: 한반도 전체에서 바탕 z8·고도 z6).
// 고도 자료는 z11까지라 더 세밀한 바탕(z12~)은 z11 고도를 쓴다. 한 고도 타일을 여러 바탕 타일이 함께 쓴다
const demZ = z => Math.max(5, Math.min(MAX_Z, z - 2));
function elevOf(t) {
  if (t.e) return t.e;
  const z = demZ(t.z), dz = t.z - z, x = t.x >> dz, y = t.y >> dz, key = `${z}/${x}/${y}`;
  let e = S.elev.get(key);
  if (!e) {
    e = {key, z, x, y, elev: true, state: 0, layer: -1, h: null, ctrl: null, used: 0};
    if (!hasDem(e)) Object.assign(e, {state: 2, layer: ZERO_LAYER});   // 자료 없는 곳은 0으로 둔 층(바다)
    S.elev.set(key, e);
  }
  return t.e = e;
}
const ready = t => t.state === 2 && elevOf(t).state === 2;
const kids = t => t.kids ??= [0, 1, 2, 3].map(i => tile(t.z + 1, t.x * 2 + (i & 1), t.y * 2 + (i >> 1), t));

function box(t) {   // 카메라 중심 기준 상자. 치마만큼 아래로 넓힌다
  const x0 = t.west - S.cam.x, y1 = t.north - S.cam.y;
  return [x0, y1 - t.size, t.lo * S.zScale - t.size * 0.03, x0 + t.size, y1, t.hi * S.zScale];
}

function screenErr(t, b, eye) {   // 지상 오차(화소 크기) → 화면 화소
  const dx = Math.max(b[0] - eye[0], 0, eye[0] - b[3]);
  const dy = Math.max(b[1] - eye[1], 0, eye[1] - b[4]);
  const dz = Math.max(b[2] - eye[2], 0, eye[2] - b[5]);
  const d = Math.max(Math.hypot(dx, dy, dz), 1);
  return (t.size / 256) * S.canvas.height / (2 * d * Math.tan(FOV / 2));
}

// 그릴 타일 고르기. 받기와 그리기를 나눈다:
// - 받기: 아직 없는 타일이라도 (부모 고도 범위로 어림한 상자로) 끝까지 내려가, 필요한 세밀도의 타일(잎)을 한꺼번에 요청한다.
//   부모가 와야 자식을 요청하던 방식은 z6→z11 다섯 번 왕복이라 첫 장면이 늦었다.
// - 그리기: GPU에 있는 잎은 그대로, 아직 없는 잎은 그 자리만 GPU에 있는 가장 가까운 조상 타일의 해당 부분(조각)으로 그린다.
//   전에는 잎 하나만 비어도 그 영역 전체를 조상으로 그려, 중간 단계가 GPU에 없으면 화면 전체가 뿌리(z6) 한 장으로
//   바뀌었다(낮게 기울여 돌릴 때 화면이 번쩍임). 그리는 것은 늘 [잎, 바탕을 가져올 타일] 쌍이다. 구멍이 없다.
// 뿌리(z6)는 대신 그릴 바탕으로 늘 받아 두되, 잎보다 뒤에 받는다.
function select(planes, eye) {
  // 허용 오차 배율(thrMul): 그릴 잎이 MAX_DRAW를 넘으면 1.5배씩 올리고, 내리는 것은 한 단계 내려도 넉넉할 때만
  // (잎 수는 배율 1.5배에 약 1/2.25). 경계에서 매 프레임 올렸다 내렸다 하며 화면 절반이 한 단계씩 출렁이던 것을 막는다
  let mul = S.thrMul ?? 1, out, want, culled, leaves, need, patches;
  const base = ERR_CSS * S.canvas.height / (S.canvas.clientHeight || 1);   // 기기 화소로
  for (;;) {
    const thr = base * mul;
    out = []; want = new Map(); culled = 0; leaves = 0; need = 0; patches = 0;
    // 돌려주는 값: 이 영역을 덮는 [잎, 바탕 타일] 목록, 덮을 수 없으면(GPU에 있는 조상도 없으면) null
    const visit = (t, mask, anc) => {
      const b = box(t), m = cull(planes, b, mask);
      if (m < 0) { culled++; return []; }
      t.used = S.frame; elevOf(t).used = S.frame;   // 그린 잎의 조상도 이번 프레임에 쓴 것으로: GPU에서 비우지 않는다
      if (ready(t)) anc = t;
      if (t.z >= BASE_MAX_Z || screenErr(t, b, eye) <= thr) {   // 잎
        leaves++;
        if (ready(t)) return [[t, t]];
        need++; ask(t, 100 - t.z);
        // 바로 위 단계를 먼저: 개수가 1/4이라 금방 오고, 잎이 올 때까지 2배만 늘려 대신 그린다(뿌리 z6를 수십 배 늘리지 않게)
        const up = t.z > ROOT_Z + 1 && S.cache.get(`${t.z - 1}/${t.x >> 1}/${t.y >> 1}`);
        if (up && !ready(up)) ask(up, 200 - up.z);
        if (!anc) return null;
        patches++;
        return [[t, anc]];
      }
      const parts = kids(t).map(k => visit(k, m, anc));
      return parts.every(p => p) ? parts.flat() : null;   // 조상이 하나도 GPU에 없을 때만 null
    };
    const ask = (t, pri) => {   // 바탕과 그 고도 타일을 함께 요청. 같은 고도 타일은 가장 높은 우선순위로
      if (t.state !== 2) want.set(t, pri);
      const e = t.e;
      if (e.state !== 2 && !(want.get(e) >= pri)) want.set(e, pri);
    };
    for (const r of S.roots) {
      const p = visit(r, 63, null);
      if (r.used === S.frame && !ready(r)) ask(r, 0);
      if (p) out.push(...p);
    }
    if (leaves <= MAX_DRAW) break;
    mul *= 1.5;   // 상한을 넘으면 허용 오차를 올려 다시 고른다
  }
  S.thrMul = mul > 1 && leaves * 2.25 < MAX_DRAW * 0.8 ? mul / 1.5 : mul;
  S.last = {drawn: out.length, culled, thr: base * mul, want: want.size, need, patches};
  return {out, want, need};
}

function schedule(want) {
  for (const c of [S.cache, S.elev]) for (const t of c.values()) {   // 이번 프레임에 필요 없는 받기는 취소
    if (t.state === 1 && t.ctrl && !want.has(t)) { t.ctrl.abort(); t.ctrl = null; t.state = 0; S.inflight--; }
  }
  const queue = [...want].filter(([t]) => t.state === 0).sort((a, b) => b[1] - a[1]);
  for (const [t] of queue) {
    if (S.inflight >= MAX_INFLIGHT) break;
    t.elev ? loadElev(t) : load(t);
  }
}

function freeLayer(cache, free) {
  if (free.length) return free.pop();
  let old = null;   // 이번 프레임에 쓰지 않은 것 중 가장 오래 안 쓴 층 (0으로 둔 고도 층은 건드리지 않는다)
  for (const t of cache.values()) {
    if (t.state === 2 && t.layer !== ZERO_LAYER && t.used < S.frame && (!old || t.used < old.used)) old = t;
  }
  if (!old) return -1;
  const l = old.layer;
  old.state = 0; old.layer = -1; old.h = null;
  return l;
}

// 서버 /dem16이 가진 타일인지 (dem.py의 _range와 같은 계산: z5~z11, 한국 범위 모서리 타일 사이).
// 밖이면 요청하지 않고 바다 0으로 둔다. MapLibre의 raster-dem bounds와 같은 동작이다
function hasDem(t) {
  if (t.z < 5 || t.z > MAX_Z) return false;
  const [w, s, e, n] = BOUNDS, [x0, y0] = tileOf(...toMerc(n, w), t.z), [x1, y1] = tileOf(...toMerc(s, e), t.z);
  return t.x >= x0 && t.x <= x1 && t.y >= y0 && t.y <= y1;
}

function tlStart() {
  const tl = S.firstDone ? null : S.tl, tr = performance.now();
  if (tl) { tl.req++; tl.firstReq ??= tr - tl.t0; tl.lastReq = tr - tl.t0; }
  return [tl, tr];
}
function tlGot(tl, tr, tf) {
  if (!tl) return;
  const tg = performance.now(); tl.got++; tl.netMs += tf - tr; tl.decodeMs += tg - tf; tl.lastGot = tg - tl.t0;
}

async function load(t) {   // 바탕 지도 타일
  const me = S, ctrl = t.ctrl = new AbortController(), [tl, tr] = tlStart();
  t.state = 1; S.inflight++;
  try {
    const blob = await fetch(OSM_BASE ? `/tiles/${t.z}/${t.x}/${t.y}.png` : `/base/${t.z}/${t.x}/${t.y}.png?v=${BASE_V}`, {signal: ctrl.signal}).then(r => r.blob());
    const tf = performance.now();
    const full = await createImageBitmap(blob);   // PNG 해독은 한 번만. 축소본은 해독한 그림에서 만든다(메인 스레드 밖)
    const mips = [full, ...await Promise.all(Array.from({length: MIPS - 1}, (_, k) =>
      createImageBitmap(full, {resizeWidth: 256 >> (k + 1), resizeHeight: 256 >> (k + 1), resizeQuality: 'medium'})))];
    if (S !== me || t.ctrl !== ctrl) { mips.forEach(b => b.close()); return; }
    S.inflight--; t.ctrl = null;   // state는 1 그대로: 올리기 줄에서 기다린다
    tlGot(tl, tr, tf);
    S.uploads.push({t, mips});
    render();
  } catch (e) {
    if (S === me && t.ctrl === ctrl) { t.ctrl = null; t.state = 0; S.inflight--; render(); }
    if (e.name !== 'AbortError') console.warn('타일 실패', t.key, e);
  }
}

async function loadElev(e) {   // 고도 타일(/dem16). 자료가 없는 곳은 elevOf에서 이미 0 층으로 정했다
  const me = S, ctrl = e.ctrl = new AbortController(), [tl, tr] = tlStart();
  e.state = 1; S.inflight++;
  try {
    const r = await fetch(`/dem16/${e.z}/${e.x}/${e.y}?v=${DEM_V}`, {signal: ctrl.signal});
    const buf = r.ok ? await r.arrayBuffer() : null;
    if (S !== me || e.ctrl !== ctrl) return;
    S.inflight--; e.ctrl = null;
    tlGot(tl, tr, performance.now());
    S.uploads.push({e, buf});
    render();
  } catch (err) {
    if (S === me && e.ctrl === ctrl) { e.ctrl = null; e.state = 0; S.inflight--; render(); }
    if (err.name !== 'AbortError') console.warn('고도 타일 실패', e.key, err);
  }
}

function upload(u) {   // draw() 앞머리에서 예산 안에서만 부른다
  const {gl} = S;
  if (u.e) {
    const e = u.e, layer = freeLayer(S.elev, S.efree);
    if (layer < 0) { e.state = 0; return; }
    e.h = u.buf ? new Uint16Array(u.buf) : new Uint16Array(N * N);   // 404는 바다 0
    gl.activeTexture(gl.TEXTURE0);
    gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, layer, N, N, 1, gl.RG, gl.UNSIGNED_BYTE, new Uint8Array(e.h.buffer));
    e.layer = layer; e.state = 2; S.elevV++;
  } else {
    const {t, mips} = u, layer = freeLayer(S.cache, S.free);
    if (layer < 0) { t.state = 0; mips.forEach(b => b.close()); return; }
    gl.activeTexture(gl.TEXTURE1);
    mips.forEach((b, k) => {
      gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, k, 0, 0, layer, 256 >> k, 256 >> k, 1, gl.RGBA, gl.UNSIGNED_BYTE, b);
      b.close();
    });
    t.layer = layer; t.state = 2;
    S.loaded++;
    emit('sourcedata', {tile: t.key});
  }
}

// CPU에 둔 고도(m, 과장 전), 쌍선형. minPix(m): 화소가 이보다 작은(세밀한) 고도 타일은 피한다.
// 카메라 중심 높이는 넓게 본 고도를 써야 작은 언덕·골짜기마다 화면이 출렁이지 않는다
function heightAt(x, y, minPix = 0) {
  let best = null;
  for (const t of S.elev.values()) {
    if (t.state !== 2 || !t.h) continue;
    const size = tileSize(t.z), u = (x - (-HALF + t.x * size)) / size, v = (HALF - t.y * size - y) / size;
    if (!(u >= 0 && u < 1 && v >= 0 && v < 1)) continue;
    const ok = size / 256 >= minPix;   // 충분히 거친 타일 중 가장 세밀한 것, 없으면 가장 거친 것
    if (best && (best.ok ? !ok || t.z <= best.z : !ok && t.z >= best.z)) continue;
    best = {t, u, v, ok, z: t.z};
  }
  if (!best) return 0;
  const {t, u, v} = best, fx = u * 256, fy = v * 256, i = Math.floor(fx), j = Math.floor(fy), a = fx - i, b = fy - j;
  const H = (p, q) => t.h[q * N + p];
  return ((H(i, j) * (1 - a) + H(i + 1, j) * a) * (1 - b) + (H(i, j + 1) * (1 - a) + H(i + 1, j + 1) * a) * b) * 0.1;
}

// 카메라가 도는 중심의 높이(gz)와 기울기 상한(lim)은 목표값으로 천천히 다가간다(약 0.4초).
// 바로 따라가면 이동할 때마다 화면 전체가 지형 높이만큼 위아래로 튀고, 세밀한 고도 타일이 올라올 때도 튄다
const SETTLE_MS = 400;
function settle(now) {
  const c = S.cam, k = S.zScale, gzT = heightAt(c.x, c.y, c.dist / 60) * k;   // 화면 높이의 약 1/40 크기 화소: 산줄기 하나하나는 따라가지 않는다
  let lim = MAX_PITCH;   // 눈이 땅에서 50m(과장 반영) 안쪽이면 이 프레임의 기울기를 줄인다(사용자 기울기는 그대로 둔다)
  for (let p = Math.min(c.pitch, MAX_PITCH); p > 0; p -= 0.02) {
    const h = c.dist * Math.sin(p), ex = c.x - Math.sin(c.az) * h, ey = c.y - Math.cos(c.az) * h;
    if (gzT + c.dist * Math.cos(p) >= (heightAt(ex, ey, c.dist / 400) + 50) * k) break;
    lim = Math.max(0, p - 0.02);
  }
  const v = S.view;
  // 첫 장면 전에는 바로 맞춘다: 고도 타일이 들어오며 눈높이가 움직이면 고를 타일이 바뀌어 첫 장면이 늦어진다
  if (!v || !S.firstDone) { S.view = {gz: gzT, lim, t: now, busy: false}; return; }
  const f = 1 - Math.exp(-Math.min(now - v.t, 50) / SETTLE_MS);
  v.t = now; v.gz += (gzT - v.gz) * f; v.lim += (lim - v.lim) * f;
  v.busy = Math.abs(gzT - v.gz) > 0.5 || Math.abs(lim - v.lim) > 0.002;
}

const norm = a => { const l = Math.hypot(...a); return a.map(v => v / l); };
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
function basis() {   // 눈(카메라 중심 기준)과 방향 축
  const c = S.cam, v = S.view, p = Math.min(c.pitch, v.lim), h = c.dist * Math.sin(p);
  const e = [-Math.sin(c.az) * h, -Math.cos(c.az) * h, v.gz + c.dist * Math.cos(p)];
  const up = [Math.sin(c.az), Math.cos(c.az), 0], f = norm([-e[0], -e[1], v.gz - e[2]]), r = norm(cross(f, up));
  return {e, f, r, u: cross(r, f), up, gz: v.gz};
}
// 캔버스 CSS 화소 → 카메라 중심 기준 지면(높이 gz 평면) 좌표. 수평선 근처·위면 null
function ground(b, cx, cy) {
  const W = S.canvas.clientWidth, H = S.canvas.clientHeight, tn = Math.tan(FOV / 2);
  const nx = (cx / W * 2 - 1) * tn * W / H, ny = (1 - cy / H * 2) * tn;
  const d = [0, 1, 2].map(i => b.f[i] + b.r[i] * nx + b.u[i] * ny);
  if (d[2] > -0.03 * Math.hypot(...d)) return null;
  const t = (b.gz - b.e[2]) / d[2];
  return [b.e[0] + d[0] * t, b.e[1] + d[1] * t];
}
// 잡은 지점이 커서를 따라가게 카메라를 옮긴다(MapLibre와 같은 끌기). 수평선 근처면 화면 중심 축척으로 어림
function panBy(x0, y0, x1, y1) {
  const c = S.cam, b = basis(), g0 = ground(b, x0, y0), g1 = ground(b, x1, y1);
  let mx, my;
  if (g0 && g1) { mx = g0[0] - g1[0]; my = g0[1] - g1[1]; }
  else {
    const m = 2 * c.dist * Math.tan(FOV / 2) / S.canvas.clientHeight, s = Math.sin(c.az), co = Math.cos(c.az);
    const dx = x1 - x0, dy = y1 - y0; mx = (-dx * co + dy * s) * m; my = (dx * s + dy * co) * m;
  }
  const l = Math.hypot(mx, my), cap = c.dist * 2;   // 먼 곳을 잡았을 때 한 번에 너무 멀리 가지 않게
  if (l > cap) { mx *= cap / l; my *= cap / l; }
  c.x += mx; c.y += my;
  return [mx, my];
}

function camera() {
  const c = S.cam, b = S.basis = basis();
  skyState();
  const view = lookAt(b.e, [0, 0, b.gz], b.up);
  const asp = S.canvas.width / S.canvas.height;
  return {mvp: mul(perspective(FOV, asp, Math.max(c.dist * 0.02, 5), c.dist * 12), view), eye: b.e};
}

function draw(now) {
  S.raf = 0;
  const byWind = S.byWind; S.byWind = false;
  const t0 = performance.now();   // 올리기: 지난 프레임에 쓴 층은 건드리지 않게 frame을 올리기 전에
  for (let i = 0; S.uploads.length && (i === 0 || performance.now() - t0 < UPLOAD_MS); i++) upload(S.uploads.shift());
  const t1 = performance.now();
  if (!S.firstDone) { const tl = S.tl; tl.frames++; tl.upMs += t1 - t0; tl.firstFrame ??= t0 - tl.t0; }
  S.frame++;
  motion(now);
  const {gl, g, cam} = S;
  const {mvp, eye} = camera();
  const t2 = performance.now();
  const {out, want, need} = select(frustum(mvp), eye);
  schedule(want);
  const t3 = performance.now();
  const inst = new Float32Array(out.length * 11);
  out.forEach(([t, a], i) => {   // 상대 좌표: f32 떨림 방지. a: 바탕을 가져올 타일(제 타일 또는 GPU에 있는 조상)
    const e = elevOf(t).state === 2 ? t.e : a.e, dz = t.z - e.z, k = 1 / (1 << dz), m = (1 << dz) - 1;
    const db = t.z - a.z, kb = 1 / (1 << db), mb = (1 << db) - 1;
    inst.set([t.west - cam.x, t.north - cam.y, t.size, a.layer, e.layer, (t.x & m) * k, (t.y & m) * k, k,
      (t.x & mb) * kb, (t.y & mb) * kb, kb], i * 11);
  });
  gpuBegin();
  gl.viewport(0, 0, S.canvas.width, S.canvas.height);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  drawSky();
  S.mvp = mvp;
  const mesh = g.meshes[S.level >= 2 ? 1 : 0];
  gl.useProgram(g.prog);
  gl.bindVertexArray(mesh.vao);
  gl.uniformMatrix4fv(g.uMVP, false, mvp);
  gl.uniform1f(g.uZ, S.zScale);
  gl.uniform1f(g.uCells, mesh.cells);
  const cut = S.cut = cutNow();
  gl.uniform4f(g.uCut, ...cut); gl.uniform1f(g.uCutK, S.cutK);
  gl.uniform3f(g.uEye, ...S.basis.e);
  gl.uniform2f(g.uFog, FOG[0] * S.cam.dist, FOG[1] * S.cam.dist);
  gl.uniform3f(g.uFogC, ...S.sky.fog); gl.uniform1f(g.uLit, S.sky.lit);
  gl.uniform2f(g.uCont, CONTOURS ? contourStep(Math.round(zoomNow())) : 0, contourStep(Math.round(zoomNow())) >= 500 ? 2 : 5);
  gl.bindBuffer(gl.ARRAY_BUFFER, g.inst);
  gl.bufferData(gl.ARRAY_BUFFER, inst, gl.DYNAMIC_DRAW);
  if (out.length) gl.drawElementsInstanced(gl.TRIANGLES, mesh.count, gl.UNSIGNED_SHORT, 0, out.length);
  const t4 = performance.now();
  drawOverlays();
  gpuEnd();
  const t5 = performance.now();
  drawLabels(out.map(p => p[0]), eye);
  const t6 = performance.now();
  S.prof = {upload: t1 - t0, camera: t2 - t1, select: t3 - t2, terrain: t4 - t3, overlays: t5 - t4, labels: t6 - t5, cpu: t6 - t0, gpu: S.gpuMs};
  S.frames++;
  // 바람이 켜져 있으면 늘 연달아 그리므로 조작 중(움직임·관성·확대 또는 0.3초 안 입력)인 프레임만 센다
  const acting = S.anim || S.pan || S.inertia || S.zoom || now - (S.inputAt ?? -1e9) < 300;
  if (!byWind && (!S.wind?.parts || acting)) pace(now, t6 - t0 + (S.gpuMs ?? 0));
  if (S.uploads.length || S.anim || S.pan || S.inertia || S.zoom || S.view.busy) render();   // 남은 올리기·움직임은 다음 프레임에
  else if (S.wind?.parts && !S.raf) { S.byWind = true; S.raf = requestAnimationFrame(draw); }   // 바람 연기만
  emit('render');
  S.zs = out.reduce((a, [, t]) => (a[t.z] = (a[t.z] || 0) + 1, a), {});   // 바탕을 실제로 가져온 단계별 개수
  if (!S.firstDone && out.length && !need) {   // 필요한 세밀도의 타일(잎)이 모두 GPU에 올라간 첫 장면
    S.firstDone = true; S.tl.first = performance.now() - S.tl.t0; performance.mark('m3d:first-frame'); S.resolveFirst?.();
    render();   // 지명은 다음 프레임부터 받고 그린다
  }
  if (!want.size && !S.inflight && !S.uploads.length) windIdle();
  if ((!S.raf || S.byWind) && !want.size && !S.inflight && !S.uploads.length && !byWind) { emit('idle'); prefetchSoon(); }   // 바람 연기만 그리는 동안은 멈춘 것으로(한 번만)
}

// 미리 받기(서버): 화면이 멈추면 중심·반경·줌을 서버에 알려, 확대·이동할 둘레의 벡터 타일을 서버가 뒤에서 받아 두게 한다.
// 처음 가는 곳의 바탕 타일은 그 벡터 타일 받기(0.4~0.5초)가 대부분이라, 받아 두면 0.03초 안에 그려진다
function prefetchSoon() {
  clearTimeout(S.preT);
  const me = S;
  S.preT = setTimeout(() => {
    if (S !== me) return;
    const v = view(), r = Math.min(200, v.mpp * S.canvas.clientWidth / 2 / 1000);
    if (!(v.lat > 30 && v.lat < 45 && S.view && v.lng > 120 && v.lng < 135 && v.zoom >= 5 && r > 0)) return;
    // 깊은 단계는 커서 아래 땅 둘레로: 휠 확대는 커서 쪽으로 다가가고, 기울인 화면에서는 화면 가운데와 수 km 떨어진다
    const f = (S.mouse && groundAt(...S.mouse)) || [v.lat, v.lng];
    const key = `${v.lat.toFixed(3)},${v.lng.toFixed(3)},${v.zoom.toFixed(1)},${f[0].toFixed(2)},${f[1].toFixed(2)}`;   // 커서는 1km쯤 움직여야 새로
    if (key === S.preKey) return;
    S.preKey = key; S.prefetches = (S.prefetches || 0) + 1;
    fetch(`/prefetch?lat=${v.lat.toFixed(5)}&lng=${v.lng.toFixed(5)}&flat=${f[0].toFixed(5)}&flng=${f[1].toFixed(5)}` +
      `&r=${r.toFixed(2)}&zoom=${Math.min(20, v.zoom).toFixed(2)}`).catch(() => {});
  }, 250);
}

// --- 지명 ---
// 바탕 지도에 박힌 글자는 확대 단계마다 크기가 두 배까지 바뀌고 산비탈에 휘어 붙는다. 그래서 바탕은 글자 없는 지도를
// 쓰고, 지명은 서버 /labels(OpenFreeMap 벡터 타일의 점)에서 받아 2D 캔버스에 화면을 향해 같은 크기로 그린다.
// 지명 타일 단계는 그 자리 바탕 타일보다 한 단계 거칠게(벡터 타일은 512px 기준). 산에 가린 지명은 숨기고,
// 겹치면 중요한 것(도시 → 읍면 → 마을, 같은 종류는 rank가 작은 것)만 남긴다
const LAB_V = 3;   // 지명 자료 형식이 바뀌면 올린다(브라우저가 하루 보관)
const LAB_MAX_Z = 14, LAB_INFLIGHT = 4, LAB_MAX = 150, HIDE_PER_FRAME = 20, HIDE_EVERY = 4;
const LAB_STYLE = {peak: [11, 400, '#6b4423']};
const xyOf = d => { const [x, y] = toMerc(d.lat, d.lng); return {x, y}; };
// 지명 규칙(보이기 시작하는 줌, 줄임·정식 이름, 글자 모양, 자리 다툼 순서)은 labelrules.js에 2D 줌 기준으로 모여 있다.
// 3D는 그 자리의 줌(화면 중앙 줌에서 카메라와의 거리가 중앙의 2배면 1 낮게)에서 D3(1)을 빼 2D 줌으로 보고 적용한다
const ROAD_GAP = 250;   // 같은 도로명은 화면에서 이만큼(px) 떨어져야 다시 쓴다

// 산 표시: 지명 타일의 봉우리는 쓰지 않고, 줌에 따라
//   9 미만: 10대 명산만, 9~10: 100대 명산만(산림청 2002, /static/famous_peaks.json),
//   10 이상: 100대 명산 + 화면 중심 반경 안의 산 중 높은 순 10개(서버 /peaks/near, 가려진 산은 건너뛰고 다음 산).
//   반경은 줌 10 → 40km, 10.9 → 20km, 11.9 → 10km, 12.8 → 5km, 그 뒤로 한 단계마다 반(19 → 약 78m)
//   3D는 화면 특성상(기울이면 앞쪽이 멀리까지 보인다) 이 포커스 원이 아니라 바깥 큰 원(focus3d)에 규칙을 적용한다
export const radiusKm = z => z < 10 ? 0 : 40 / 2 ** [10.9, 11.9, 12.8, 13.8, 14.8, 15.8, 16.8, 17.8, 18.8].filter(t => z >= t).length;
// 3D 포커스 영역: 포커스 원(반경 R)의 아래(카메라 쪽) 끝에서 안으로 접하고 지름이 1.5배인 원(앞 끝 2R, 뒤 끝 -R).
// 기울기 45° 넘게는 앞뒤(화면 세로)로 긴 타원: 45°일 때 그 원의 앞·뒤 끝이 놓이던 화면 높이를 그대로 두고(그 화면 줄이
// 지금 기울기에서 땅에 닿는 곳이 타원의 앞·뒤 끝). 앞 끝은 TOP_MAX(65°)까지만 따라가고 그 뒤로는 65° 때 땅 거리에 둔다.
// 옆(짧은 반지름)은 45°~50° 이심률이 0에서 곧게 늘고(75°에서 ECC_MAX 비율), 50°(SIDE0)부터는 타원 중심 높이에서
// 화면 좌우 끝이 닿는 땅까지(긴 반지름을 넘지 않게). 그리고 50° 넘게는 화면에 보이는 부분이 50°일 때의 화면 좌우 여백 안에 들게 줄인다.
// 반환: R 긴 반지름 km, a·b 긴·짧은 반지름과 off 중심을 앞으로 민 거리(메르카토르 m), 중심 x·y와 위경도, 앞쪽 단위 벡터 fx·fy
const TILT0 = 45 * Math.PI / 180, TOP_MAX = 65 * Math.PI / 180, SIDE0 = 50 * Math.PI / 180, ECC_MAX = 0.8;
function focusShape(R, m, D, p) {   // 기울기 p에서 포커스 영역의 앞뒤 끝(sn, sf)과 반지름 a·b(메르카토르 m). 좌우 가두기 전
  let sn = -R * m, sf = 2 * R * m, e = 0;   // 원의 뒤 끝 -R, 앞 끝 2R(화면 중심에서 앞으로 잰 거리)
  if (p > TILT0) {
    // 땅 위 앞쪽 거리 s인 점의 화면 높이(시선 기준 tan) = s·cos p / (s·sin p + D). 거꾸로 화면 높이 t → s
    const ty = s => s * Math.cos(TILT0) / (s * Math.sin(TILT0) + D), smax = (FOG[0] + FOG[1]) / 2 * D;   // 앞 끝은 지명이 보이는 거리(안개 반)까지
    const back = (t, q = p) => { const d = Math.cos(q) - t * Math.sin(q); return d > 1e-6 ? Math.min(smax, t * D / d) : smax; };
    if (sn * Math.sin(TILT0) + D > 0.05 * D) sn = back(ty(sn));   // 45°에서 카메라 뒤인 뒤 끝(바깥 띠)은 그대로
    sf = back(ty(sf), Math.min(p, TOP_MAX));
    e = ECC_MAX * Math.min(1, (p - TILT0) / (MAX_PITCH - TILT0));
  }
  const a = (sf - sn) / 2, off = (sf + sn) / 2;
  let b = a * Math.sqrt(1 - e * e);
  if (p >= SIDE0) b = Math.min(a, tanH() * (off * Math.sin(p) + D));   // 타원 중심 깊이에서 화면 좌우 끝까지의 땅 거리
  return {a, b, off};
}
const tanH = () => Math.tan(FOV / 2) * S.canvas.clientWidth / S.canvas.clientHeight;
// 타원(짧은 반지름 1)의 화면에 보이는 부분이 화면 가로로 가장 멀리 나가는 곳(가로 반시야 tan 단위, 1이면 화면 끝)
function sideReach(a, off, D, p) {
  const th = Math.tan(FOV / 2), sp = Math.sin(p), cp = Math.cos(p);
  let best = 0;
  for (let i = 1; i < 48; i++) {
    const t = i / 48 * Math.PI, u = off + a * Math.cos(t), depth = u * sp + D;
    if (depth < 0.05 * D || Math.abs(u * cp / depth) > th) continue;   // 카메라 뒤·화면 위아래 밖은 안 본다
    best = Math.max(best, Math.sin(t) / (tanH() * depth));
  }
  return best;
}
function focus3d(R) {
  const lat0 = toLatLng(S.cam.x, S.cam.y)[0], m = 1000 / Math.cos(lat0 * Math.PI / 180);
  const D = S.cam.dist, p = S.cam.pitch, fx = Math.sin(S.cam.az), fy = Math.cos(S.cam.az);
  const sh = focusShape(R, m, D, p), {a, off} = sh;
  let b = sh.b;
  if (p > SIDE0) {   // 좌우 가두기: 50°일 때 타원이 화면 가로로 나가던 정도(여백)를 넘지 않게 짧은 반지름을 줄인다
    const f50 = focusShape(R, m, D, SIDE0), reach = sideReach(a, off, D, p);
    if (reach > 0) b = Math.min(b, f50.b * sideReach(f50.a, f50.off, D, SIDE0) / reach);
  }
  const x = S.cam.x + off * fx, y = S.cam.y + off * fy, [lat, lng] = toLatLng(x, y);
  return {R: a / m, a, b, x, y, lat, lng, off, m, fx, fy};
}
const inFocus = (q, F) => {   // 점(메르카토르)이 포커스 영역(타원) 안인가
  const dx = q.x - F.x, dy = q.y - F.y, u = dx * F.fx + dy * F.fy, v = dx * F.fy - dy * F.fx;
  return (u / F.a) ** 2 + (v / F.b) ** 2 <= 1;
};
const NEAR_MAX = 10, NEAR_ASK = 60;
// 포커스 밖 단계(C): 띠 k(0 = 포커스 영역)는 줌을 k만큼 낮춘 규칙. 띠 k의 포커스 영역은 반경이 2^k배인 원(같은 식으로 앞으로 민다)이고,
// 그 안에서 띠 k-1의 원 밖에 있는 산만 그 띠 몫(높은 순 NEAR_MAX)이 된다. 띠를 지나면 안개(D)가 받아 사라지게 한다.
// 도로는 바탕 그림이 거리에 따라 거친 단계로 그려져(그 단계의 국가도로망 규칙) 저절로 띠마다 줄고, 마지막 띠 밖은 도로색을 지운다(FAR)
const BANDS = 3;
// 안개(D): 눈에서 카메라 거리의 3배부터 9배까지 하늘색으로(기울기 0에서는 화면 안이 다 1.1배 안이라 없다). 지명은 6배까지
const FOG = [3, 9];
let FAMOUS = null, CIRCLE = false;
function peakItem(d, fam, band = 0) {
  const [x, y] = toMerc(d.lat, d.lng);
  return {n: d.n, k: 'peak', e: d.e, lat: d.lat, lng: d.lng, x, y, fam, top10: !!d.top10, near: !fam, band,
    id: `${fam ? '명산' : '산'}:${d.n}@${d.lat.toFixed(4)},${d.lng.toFixed(4)}`,
    st: fam ? [12, 700, '#6b4423'] : LAB_STYLE.peak, text: `${d.n} ${d.e}m`, zmin: 0,
    pri: fam ? (d.top10 ? 900 : 2500) - d.e / 10 : 3500 - d.e / 10};   // 10대 명산은 나라 이름 다음(도 이름보다 먼저), 100대는 도시 다음, 반경 안 산은 읍면 다음에 자리 차지
}
function loadFamous() {
  FAMOUS ??= fetch('/static/famous_peaks.json?v=2').then(r => r.json()).then(j => j.peaks.map(p => peakItem(p, true)))
    .catch(e => { console.warn('명산 목록 실패', e); FAMOUS = null; return []; });
  return FAMOUS;
}
function nearPeaks(k, need, lat, lng) {   // 띠 k의 포커스 영역(긴 반지름 need km)을 덮는 원 안 산 목록.
  // 받아 둔 원이 지금 영역을 덮고(중심 이동 포함) 너무 크지 않으면 그대로 쓴다. 기울기를 바꾸는 동안 매번 받지 않게 1.3배로 넉넉히
  need = Math.min(need, 60);   // 서버 한도 80km 안(1.3배)
  const v = S.near[k];
  if (S.nearBusy[k] || (v && v.R >= need + kmBetween(v.lat, v.lng, lat, lng) && v.R <= need * 2)) return;
  const R = Math.min(80, need * 1.3);
  const me = S;
  S.nearBusy[k] = true;
  fetch(`/peaks/near?lat=${lat.toFixed(4)}&lng=${lng.toFixed(4)}&r=${R}&n=${NEAR_ASK}`)
    .then(r => r.ok ? r.json() : [])
    .then(list => {
      if (S !== me) return;
      const fam = S.famous ?? [];   // 명산 정상과 300m 안이면 명산 이름으로 이미 나온다
      S.near[k] = {R, lat, lng, items: list.map(d => peakItem(d, false, k))
        .filter(p => !fam.some(f => kmBetween(f.lat, f.lng, p.lat, p.lng) < 0.3))};
    })
    .catch(e => console.warn('반경 안 산 실패', e))
    .finally(() => { if (S === me) { S.nearBusy[k] = false; render(); } });
}
function kmBetween(a, b, c, d) {
  const k = Math.PI / 180, h = Math.sin((c - a) * k / 2) ** 2 + Math.cos(a * k) * Math.cos(c * k) * Math.sin((d - b) * k / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(Math.min(1, h)));
}
// 시험용 반경 원: 화면 중심에서 지금 반경(radiusKm)만큼, 지면 높이를 따라 그린다
export function setRadiusCircle(on) { CIRCLE = !!on; if (S) render(); }
// 시험용: 빨강 = 포커스 원, 파랑 = 3D 포커스 영역(규칙은 여기에 적용, 45° 넘게는 타원)
function drawCircle(ctx, R, lat, color = 'rgba(220,38,38,0.9)') {   // 빨강: 화면 중심 원
  const rm = R * 1000 / Math.cos(lat * Math.PI / 180);
  drawRing(ctx, color, a => [S.cam.x + rm * Math.cos(a), S.cam.y + rm * Math.sin(a)]);
}
function drawFocus(ctx, F, color) {   // 파랑: 포커스 영역(타원)
  drawRing(ctx, color, t => { const u = F.a * Math.cos(t), v = F.b * Math.sin(t); return [F.x + u * F.fx + v * F.fy, F.y + u * F.fy - v * F.fx]; });
}
function drawRing(ctx, color, at) {
  ctx.save();
  ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.setLineDash([8, 5]);
  ctx.beginPath();
  let pen = false;
  for (let i = 0; i <= 160; i++) {
    const [x, y] = at(i / 160 * 2 * Math.PI);
    const s = project([x - S.cam.x, y - S.cam.y, (heightAt(x, y) + 30) * S.zScale]);
    if (!s) { pen = false; continue; }
    if (pen) ctx.lineTo(s[0], s[1]); else ctx.moveTo(s[0], s[1]);
    pen = true;
  }
  ctx.stroke();
  ctx.restore();
}

function labTile(z, x, y) {
  const key = `${z}/${x}/${y}`;
  let l = S.lab.get(key);
  if (!l) S.lab.set(key, l = {key, z, x, y, state: 0, items: null});
  return l;
}
async function loadLabels(l) {
  const me = S;
  l.state = 1; S.labInflight++;
  try {
    const r = await fetch(`/labels/${l.z}/${l.x}/${l.y}.json?v=${LAB_V}`);
    const items = r.ok ? await r.json() : [];
    if (S !== me) return;
    l.items = items.map(d => { const [x, y] = toMerc(d.lat, d.lng); return {...tileItem(d), x, y}; });
    l.state = 2;
  } catch (e) {
    if (S === me) l.state = 0;
    console.warn('지명 실패', l.key, e);
  } finally {
    if (S === me) { S.labInflight--; render(); }
  }
}
// 눈에서 지점까지 지형이 가리는지(CPU 고도로 12군데 확인)
function hidden(p, eye) {
  const k = S.zScale;
  for (let i = 1; i < 12; i++) {
    const f = i / 12, x = eye[0] + (p[0] - eye[0]) * f, y = eye[1] + (p[1] - eye[1]) * f, z = eye[2] + (p[2] - eye[2]) * f;
    if (heightAt(S.cam.x + x, S.cam.y + y, S.cam.dist / 300) * k > z + 20 * k) return true;
  }
  return false;
}
function sprite(d, dpr) {
  const [size, weight, color] = d.st, mark = d.k === 'peak' || d.k === 'volcano' ? 7 : 0;
  const g = document.createElement('canvas').getContext('2d'), font = `${weight} ${size}px ${FONT}`;
  g.font = font;
  const w = Math.ceil(g.measureText(d.text).width) + 6, h = size + 6 + mark;
  g.canvas.width = Math.ceil(w * dpr); g.canvas.height = Math.ceil(h * dpr);
  g.scale(dpr, dpr); g.font = font; g.textAlign = 'center'; g.textBaseline = 'bottom'; g.lineJoin = 'round';
  if (mark) { g.fillStyle = color; g.beginPath(); g.moveTo(w / 2, h - 7); g.lineTo(w / 2 - 4, h - 1); g.lineTo(w / 2 + 4, h - 1); g.fill(); }
  g.lineWidth = 3; g.strokeStyle = 'rgba(255,255,255,0.9)'; g.strokeText(d.text, w / 2, h - 1 - mark);
  g.fillStyle = color; g.fillText(d.text, w / 2, h - 1 - mark);
  return {c: g.canvas, w, h, dpr};   // 기준점(지면 지점)은 아래 가운데
}
function drawLabels(out, eye) {
  const c = S.lab.canvas, ctx = S.lab.ctx, W = S.canvas.clientWidth, H = S.canvas.clientHeight, dpr = window.devicePixelRatio || 1;
  if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);
  if (!S.firstDone) return;   // 첫 장면(지형·바탕)이 끝난 뒤에 받고 그린다: 첫 장면 시간을 빼앗지 않게
  const zc = zoomNow(), R = radiusKm(zc), [clat, clng] = toLatLng(S.cam.x, S.cam.y);
  if (CIRCLE && R) {
    drawCircle(ctx, R, clat);
    for (let k = BANDS - 1; k >= 0; k--) drawFocus(ctx, focus3d(R * 2 ** k), `rgba(37,99,235,${k ? 0.45 : 0.9})`);   // 옅은 파랑 = 바깥 띠
  }
  if (!S.famous) loadFamous().then(list => { if (S && !S.famous) { S.famous = list; render(); } });
  if (!S.admin) loadAdmin().then(list => { if (S && !S.admin) { S.admin = list.map(d => ({...d, ...xyOf(d)})); render(); } });
  // 반경 안 산: 띠마다 그 띠 줌의 반경으로 포커스 영역(바깥 큰 원)을 잡는다. 반경이 0(줌 10 미만)인 띠는 없다
  const FB = [];
  for (let k = 0; k < BANDS && R; k++) { const r = radiusKm(zc - k); if (!r) break; FB.push(focus3d(r)); nearPeaks(k, FB[k].R, FB[k].lat, FB[k].lng); }
  // 그린 바탕 타일마다 지명 타일 하나(한 단계 거칠게). 아직 없으면 받아 오고, 그동안은 받아 둔 조상 타일로 대신
  const use = new Set(), want = [];
  for (const t of out) {
    const z = Math.max(3, Math.min(LAB_MAX_Z, t.z - 1)), s = t.z - z;
    let l = labTile(z, t.x >> s, t.y >> s);
    if (l.state === 0) want.push(l);
    for (let a = l; a; a = a.z > 3 ? S.lab.get(`${a.z - 1}/${a.x >> 1}/${a.y >> 1}`) : null) if (a.state === 2) { use.add(a); break; }
  }
  for (const l of want.sort((a, b) => a.z - b.z)) { if (S.labInflight >= LAB_INFLIGHT) break; loadLabels(l); }
  const seen = new Set(), cand = [];
  for (const l of use) for (const d of l.items) if (d.k !== 'peak' && !seen.has(d.id)) { seen.add(d.id); cand.push(d); }
  const fam = S.famous ?? [];
  cand.push(...(S.admin ?? []), ...famousAt(fam, zc - D3));
  FB.forEach((F, k) => {   // 받은 목록(넉넉한 원) 가운데 지금 그 띠 안(안쪽 띠의 영역 밖)의 것만
    if (S.near[k]) cand.push(...S.near[k].items.filter(p => inFocus(p, F) && !(k && inFocus(p, FB[k - 1]))));
  });
  cand.sort((a, b) => a.pri - b.pri);
  const boxes = [], far = S.cam.dist * (FOG[0] + FOG[1]) / 2, roads = new Map();   // 안개가 반을 넘는 곳의 지명은 없다
  let n = 0, budget = HIDE_PER_FRAME;
  const hits = [];   // 누를 수 있는 글자(행정구역·산)의 화면 상자 → 누르면 그 자리가 가운데로
  const nearShown = Array(BANDS).fill(0);   // 띠마다 따로 센다
  for (const d of cand) {
    if (n >= LAB_MAX) break;
    if (d.near && nearShown[d.band] >= NEAR_MAX) continue;
    if (d.ghV !== S.elevV) { d.gh = heightAt(d.x, d.y); d.ghV = S.elevV; }   // 지면 높이는 고도 타일이 바뀔 때만 다시
    const p = [d.x - S.cam.x, d.y - S.cam.y, (d.gh + 2) * S.zScale];
    const de = Math.hypot(p[0] - eye[0], p[1] - eye[1], p[2] - eye[2]);
    if (de > far) { d.why = 'far'; continue; }
    const zl = zc - Math.log2(de / S.cam.dist) - D3;   // 그 자리의 줌(2D 기준)
    if (d.zmin && zl < d.zmin) continue;   // 그 자리 줌이 모자라면 아직 안 보인다
    if (d.textAt) { const t = d.textAt(zl); if (t !== d.text) { d.text = t; d.spr = d.sprT = null; } }   // 줄임 ↔ 정식
    const s = project(p);
    if (!s || s[0] < -50 || s[0] > W + 50 || s[1] < 0 || s[1] > H + 20) { d.why = 'off'; continue; }
    if (d.spr?.dpr !== dpr) d.spr = sprite(d, dpr);
    const sp = d.spr, top = [s[0] - sp.w / 2, s[1] - sp.h, s[0] + sp.w / 2, s[1]];
    const inside = q => q[0] >= 0 && q[2] <= W && q[1] >= 0 && q[3] <= H;   // 화면 가장자리에서 잘리는 글자는 그리지 않는다
    const free = q => !boxes.some(o => q[0] < o[2] && q[2] > o[0] && q[1] < o[3] && q[3] > o[1]);
    // 자리: 기본은 지점 위. 산은 위가 막히면 표시(▲)는 그 자리에 두고 글자를 오른쪽·왼쪽·아래로 옮겨 본다
    let place = inside(top) && free(top) ? {b: [top]} : null;
    if (!place && d.k === 'peak') {
      if (d.sprT?.dpr !== dpr) d.sprT = sprite({st: d.st, k: 'text', text: d.text}, dpr);
      const t = d.sprT, mk = [s[0] - 4, s[1] - 7, s[0] + 4, s[1]], cy = s[1] - 3;
      if (inside(mk) && free(mk)) for (const q of [[s[0] + 5, cy - t.h / 2, s[0] + 5 + t.w, cy + t.h / 2],
        [s[0] - 5 - t.w, cy - t.h / 2, s[0] - 5, cy + t.h / 2], [s[0] - t.w / 2, s[1] + 1, s[0] + t.w / 2, s[1] + 1 + t.h]]) {
        if (inside(q) && free(q)) { place = {b: [mk, q], side: q}; break; }
      }
    }
    if (!place) { d.why = inside(top) ? 'overlap' : 'edge'; continue; }
    if (d.w && roads.get(d.n)?.some(q => Math.hypot(q[0] - s[0], q[1] - s[1]) < ROAD_GAP)) continue;   // 같은 도로명이 가까이 또
    // 산에 가렸는지: 한 프레임에 HIDE_PER_FRAME개까지만 새로 재고, 나머지는 몇 프레임 전 결과를 쓴다
    if (d.hidF == null || (S.frame - d.hidF >= HIDE_EVERY && budget > 0)) { d.hid = hidden(p, eye); d.hidF = S.frame; budget--; }
    if (d.hid) { d.why = 'hidden'; continue; }
    d.why = 'shown';
    boxes.push(...place.b); n++;
    if (clickable(d)) hits.push({b: place.b, x: d.x, y: d.y});
    if (d.near) nearShown[d.band]++;
    if (d.w) { if (!roads.has(d.n)) roads.set(d.n, []); roads.get(d.n).push(s); }
    if (place.side) {
      const q = place.side;
      ctx.fillStyle = d.st[2]; ctx.beginPath(); ctx.moveTo(s[0], s[1] - 6); ctx.lineTo(s[0] - 4, s[1]); ctx.lineTo(s[0] + 4, s[1]); ctx.fill();
      ctx.drawImage(d.sprT.c, q[0], q[1], d.sprT.w, d.sprT.h);
    } else ctx.drawImage(sp.c, top[0], top[1], sp.w, sp.h);
  }
  if (TR_NAME) {   // 등산로 이름: 지형 위 그 자리, 지명보다 앞서(겹쳐도) 그린다
    const [mx, my] = toMerc(TR_NAME.lat, TR_NAME.lng), s = project([mx - S.cam.x, my - S.cam.y, (heightAt(mx, my) + LIFT_M) * S.zScale]);
    if (s && s[0] > 0 && s[1] > 0 && s[0] < W && s[1] < H) {
      ctx.font = '700 13px system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
      ctx.lineWidth = 4; ctx.strokeStyle = 'rgba(255,255,255,.95)'; ctx.strokeText(TR_NAME.text, s[0], s[1]);
      ctx.fillStyle = '#9a3412'; ctx.fillText(TR_NAME.text, s[0], s[1]);
      const w = ctx.measureText(TR_NAME.text).width; boxes.push([s[0] - w / 2, s[1] - 9, s[0] + w / 2, s[1] + 9]);
    }
  }
  // 시설 이름(index.html이 줌 규칙대로 label을 붙인 점만): 점 바로 위, 지명과 겹치면 건너뛴다
  ctx.font = '600 11px system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'bottom'; ctx.lineJoin = 'round';
  let np = 0;
  for (const q of S.pts || []) {
    const t = q.mk?.label;
    if (!t || np >= 300) continue;
    const s = project(q.pos);
    if (!s || s[0] < 0 || s[1] < 0 || s[0] > W || s[1] > H) continue;
    const w = ctx.measureText(t).width + 4, y = s[1] - 8, box = [s[0] - w / 2, y - 13, s[0] + w / 2, y];
    if (boxes.some(o => box[0] < o[2] && box[2] > o[0] && box[1] < o[3] && box[3] > o[1])) continue;
    boxes.push(box); np++;
    ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(255,255,255,.95)'; ctx.strokeText(t, s[0], y);
    ctx.fillStyle = q.mk.labelColor || q.mk.color; ctx.fillText(t, s[0], y);
  }
  S.lab.shown = n; S.lab.near = nearShown.join('/'); S.lab.hits = hits;
}

// 카메라 움직임: easeTo(측정용 회전)와 끌기 관성
function motion(now) {
  settle(now);
  const a = S.anim;
  if (a) {
    const k = Math.min(1, (now - a.t0) / a.dur);
    S.cam.az = a.from + (a.to - a.from) * a.ease(k);
    if (k >= 1) { S.anim = null; emit('moveend'); }   // 같은 프레임의 render·idle보다 먼저 (MapLibre 순서)
  }
  const pn = S.pan;   // 지명을 눌렀을 때: 그 자리로 중심을 부드럽게 옮긴다(기울기·방향·거리는 그대로)
  if (pn) {
    const k = Math.min(1, (now - pn.t0) / pn.dur), e = k < 0.5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2;
    S.cam.x = pn.x0 + (pn.x1 - pn.x0) * e; S.cam.y = pn.y0 + (pn.y1 - pn.y0) * e;
    if (k >= 1) { S.pan = null; emit('moveend'); }
  }
  const z = S.zoom;   // 휠 확대·축소: 목표 거리로 지수적으로 다가가며, 커서 아래 지점이 제자리에 있게 중심을 옮긴다
  if (z) {
    const c = S.cam, t = performance.now(), dt = Math.min(t - z.t, 50); z.t = t;
    const d = c.dist + (z.target - c.dist) * (1 - Math.exp(-dt / 70));
    const W = S.canvas.clientWidth, H = S.canvas.clientHeight, cx = z.px + W / 2, cy = z.py + H / 2;
    const g0 = ground(basis(), cx, cy);
    c.dist = d;
    const g1 = g0 && ground(basis(), cx, cy);
    if (g1) { c.x += g0[0] - g1[0]; c.y += g0[1] - g1[1]; }   // 커서 아래 지면 지점이 제자리에 있게
    if (Math.abs(z.target - d) / d < 0.002) { c.dist = z.target; S.zoom = null; }
  }
  const v = S.inertia;
  if (v) {
    const dt = Math.min(now - v.t, 50); v.t = now;
    S.cam.x += v.vx * dt; S.cam.y += v.vy * dt;
    const f = Math.exp(-dt / 250); v.vx *= f; v.vy *= f;
    if (Math.hypot(v.vx, v.vy) * S.canvas.clientHeight / (2 * S.cam.dist * Math.tan(FOV / 2)) < 0.02) S.inertia = null;   // 0.02 화소/ms 미만이면 멈춤
  }
}

// GPU 타이머(EXT_disjoint_timer_query_webgl2): 결과는 몇 프레임 뒤에 나오므로 가장 최근 값을 쓴다
function gpuBegin() {
  const {gl, tq} = S;
  if (!tq) return;
  for (const q of S.queries.splice(0)) {
    if (gl.getQueryParameter(q, gl.QUERY_RESULT_AVAILABLE)) {
      if (!gl.getParameter(tq.GPU_DISJOINT_EXT)) S.gpuMs = gl.getQueryParameter(q, gl.QUERY_RESULT) / 1e6;
      gl.deleteQuery(q);
    } else S.queries.push(q);
  }
  if (S.queries.length > 4) return;
  S.q = gl.createQuery();
  gl.beginQuery(tq.TIME_ELAPSED_EXT, S.q);
}
function gpuEnd() {
  if (!S.q) return;
  S.gl.endQuery(S.tq.TIME_ELAPSED_EXT);
  S.queries.push(S.q); S.q = null;
}

// 자동 낮추기: 움직이는 동안(연달아 그린 프레임) 그리기 시간 중앙값이 SLOW_MS를 넘으면 배율 1, 그다음 격자 33×33
function pace(now, cost) {
  const gap = now - (S.lastDraw ?? -1e9); S.lastDraw = now;
  if (gap > 250) { S.costs = []; return; }   // 멈췄다 다시 그린 첫 프레임은 세지 않는다
  S.costs.push(cost);
  if (S.costs.length < SLOW_N) return;
  const med = [...S.costs].sort((x, y) => x - y)[SLOW_N >> 1];
  S.costs = [];
  if (med <= SLOW_MS || S.level >= 2) return;
  S.level++;
  console.info(`terrain: 그리기 시간 중앙값 ${med.toFixed(1)}ms → 낮추기 단계 ${S.level}`);
  if (S.level === 1) S.fit();
}

function emit(type, e = {}) {
  for (const f of [...(S?.ev[type] || [])]) f({type, ...e});
}

// byWind: 다음 프레임을 바람 연기만 위해 그린다(다른 까닭으로 render()를 부르면 지워진다). 자동 낮추기(pace)는 그런 프레임을
// 세지 않는다: 바람이 켜져 있으면 늘 연달아 그리므로, 타일을 받는 무거운 첫 프레임들까지 '움직이는 중'으로 세어 화질을 낮췄다
const render = () => { if (S) { S.byWind = false; if (!S.raf) S.raf = requestAnimationFrame(draw); } };

function bindInput(canvas) {
  let drag = null;
  canvas.addEventListener('contextmenu', e => e.preventDefault());
  // 마지막 조작 시각(바람이 켜져 있을 때 자동 낮추기는 조작 중인 프레임만 센다)
  for (const ev of ['pointerdown', 'pointermove', 'wheel']) canvas.addEventListener(ev, e => { if (S && (ev !== 'pointermove' || e.buttons)) S.inputAt = performance.now(); }, {passive: true});
  canvas.addEventListener('pointerdown', e => {
    if (S) { S.inertia = null; S.pan = null; }   // 끌기 시작하면 미끄러짐·지명 이동을 멈춘다
    drag = {x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, rot: e.button === 2 || e.ctrlKey, vx: 0, vy: 0, t: performance.now()};
    canvas.setPointerCapture?.(e.pointerId);
  });
  canvas.addEventListener('pointermove', e => {
    if (S) {
      const r = canvas.getBoundingClientRect(); S.mouse = [e.clientX - r.left, e.clientY - r.top];
      if (!drag) { prefetchSoon(); canvas.style.cursor = labelAt(...S.mouse) ? 'pointer' : ''; }
    }   // 미리 받기: 휠 확대는 커서 쪽으로
    if (!drag || !S) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y, cam = S.cam;
    drag.x = e.clientX; drag.y = e.clientY;
    if (drag.rot) {
      cam.az += dx * 0.005;
      cam.pitch = Math.min(MAX_PITCH, Math.max(0, cam.pitch - dy * 0.005));
    } else if (S.view) {   // 잡은 지면 지점이 커서를 따라간다
      const r = canvas.getBoundingClientRect();
      const [mx, my] = panBy(e.clientX - dx - r.left, e.clientY - dy - r.top, e.clientX - r.left, e.clientY - r.top);
      const t = performance.now(), dt = Math.max(t - drag.t, 1);   // 관성용 속도(m/ms), 최근 움직임에 무게
      drag.vx = 0.7 * mx / dt + 0.3 * drag.vx; drag.vy = 0.7 * my / dt + 0.3 * drag.vy; drag.t = t;
    }
    render();
  });
  const up = e => {   // 거의 안 움직인 왼쪽 클릭은 후보 고르기
    if (drag && !drag.rot && e.type === 'pointerup' && Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) < 4) {
      const r = canvas.getBoundingClientRect(), h = labelAt(e.clientX - r.left, e.clientY - r.top);
      if (h) { S.inertia = null; S.pan = {x0: S.cam.x, y0: S.cam.y, x1: h.x, y1: h.y, t0: performance.now(), dur: 450}; render(); }
      else pick(e.clientX - r.left, e.clientY - r.top);
    } else if (drag && !drag.rot && S && performance.now() - drag.t < 80 && Math.hypot(drag.vx, drag.vy) > 0) {
      S.inertia = {vx: drag.vx, vy: drag.vy, t: performance.now()};   // 놓기 직전까지 움직였으면 미끄러진다
      render();
    }
    drag = null;
  };
  canvas.addEventListener('pointerup', up); canvas.addEventListener('pointercancel', up);
  const wheel = {acc: 0, t: 0};
  canvas.addEventListener('wheel', e => {
    e.preventDefault();
    if (!S) return;
    S.inertia = null;
    // 2D(Leaflet)처럼 정수 단계로: 마우스 휠 한 칸(약 100)이 1단계, 터치패드의 잔 움직임은 60씩 모아 1단계.
    // 잠시(0.3초) 쉬거나 방향이 바뀌면 모은 양을 버린다. 확대 도중 더 굴리면 가던 단계에서 이어 간다
    const now = performance.now(), dy = e.deltaY * (e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 800 : 1);
    if (now - wheel.t > 300 || Math.sign(dy) !== Math.sign(wheel.acc)) wheel.acc = 0;
    wheel.t = now; wheel.acc += dy;
    if (Math.abs(wheel.acc) < 60) return;
    const h = canvas.clientHeight, step = wheel.acc > 0 ? -1 : 1; wheel.acc = 0;
    const cur = Math.round(zoomOfDist(S.zoom?.target ?? S.cam.dist, h)), z = clampZoom(cur + step, h);
    if (z === cur) return;
    const r = canvas.getBoundingClientRect();
    S.zoom = {target: distOf(z, h), px: e.clientX - r.left - r.width / 2, py: e.clientY - r.top - r.height / 2, t: now};
    render();
  }, {passive: false});
}

// 캔버스·WebGL 문맥·셰이더·텍스처 배열은 3D를 나갔다 다시 들어와도 다시 쓴다.
// 새로 만들면 셰이더 번역과 텍스처 첫 지우기(약 180ms)를 진입마다 다시 치른다. 타일 기록은 진입마다 새로 시작한다
let POOL = null;
function pool() {
  if (POOL && !POOL.gl.isContextLost()) return POOL;
  const canvas = document.createElement('canvas');
  canvas.style.cssText = 'width:100%;height:100%;display:block;touch-action:none';
  const gl = canvas.getContext('webgl2', {antialias: false, powerPreference: 'high-performance'});
  if (!gl) throw new Error('WebGL2를 쓸 수 없다');
  const lab = document.createElement('canvas');   // 지명(2D). 끌기·클릭은 아래 WebGL 캔버스가 받는다
  lab.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;pointer-events:none';
  const attr = document.createElement('div');   // 출처 표시(바탕·지명 이용 조건)
  attr.style.cssText = 'position:absolute;left:4px;bottom:2px;font:11px sans-serif;color:#333;background:rgba(255,255,255,.7);padding:0 4px;pointer-events:none';
  attr.textContent = '© OpenStreetMap contributors, OpenFreeMap © OpenMapTiles';
  POOL = {canvas, gl, g: setup(gl), lab, attr};
  bindInput(canvas);
  return POOL;
}

export async function enter({container, center, zoom, plan = null, markers = [], exaggeration = 1.5}) {
  if (S) exit();
  const p = pool();   // 텍스처 지우기가 아래 범위표 기다림과 겹치게 먼저 만든다
  await rangesReady;   // 첫 진입에만 기다린다(작은 JSON 한 번)
  if (S) exit();
  const {canvas, gl} = p;
  container.appendChild(canvas);
  container.appendChild(p.lab); container.appendChild(p.attr);
  const [cx, cy] = toMerc(center[0], center[1]);
  // 화면 중앙의 축척(m/화소)이 2D의 같은 줌과 같게. 전에는 1.2배 멀리 두고 줌 숫자에서만 1.2를 빼, 같은 "줌 12"인데
  // 3D가 실제로는 0.26단계 멀었고 축척 막대와도 맞지 않았다
  // 들어올 때 가까이는 거리 2000m(그보다 가까우면 첫 장면이 늦다)까지만: 그 안쪽 가장 가까운 정수 줌으로
  const H = canvas.clientHeight, dist = distOf(Math.min(clampZoom(Math.round(zoom), H), Math.floor(zoomOfDist(2000, H))), H);
  S = {canvas, gl, g: p.g, cache: new Map(), roots: [], free: Array.from({length: BASE_LAYERS}, (_, i) => BASE_LAYERS - 1 - i),
    elev: new Map(), efree: Array.from({length: LAYERS - 1}, (_, i) => LAYERS - 1 - i),   // 고도 층 0은 늘 0(ZERO_LAYER)
    markers, cursor: null, popup: null, pts: null, mvp: null, routeOrigin: null, routeBox: null,
    tl: {t0: performance.now(), req: 0, got: 0, frames: 0, upMs: 0, netMs: 0, decodeMs: 0},   // 첫 장면 시간 구성(stats().tl)
    raf: 0, frame: 0, frames: 0, loaded: 0, inflight: 0, firstDone: false, last: null, zs: {},
    uploads: [], anim: null, inertia: null, level: 0, costs: [], lastDraw: null, ev: {}, api: null,
    tq: gl.getExtension('EXT_disjoint_timer_query_webgl2'), queries: [], q: null, gpuMs: null,
    exag: exaggeration, zScale: exaggeration / Math.cos(center[0] * Math.PI / 180),   // 메르카토르는 위도만큼 늘어난다
    cam: {x: cx, y: cy, az: 0, pitch: 55 * Math.PI / 180, dist}, zoom: null, h: H, view: null, basis: null,
    lab: Object.assign(new Map(), {canvas: p.lab, ctx: p.lab.getContext('2d'), shown: 0}), labInflight: 0, elevV: 0, famous: null, near: [], nearBusy: []};
  const [w, s, e, n] = BOUNDS, [x0, y0] = tileOf(...toMerc(n, w), ROOT_Z), [x1, y1] = tileOf(...toMerc(s, e), ROOT_Z);
  for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) S.roots.push(tile(ROOT_Z, x, y, null));
  buildRoute(plan);
  loadHighways().then(d => { if (S?.g === p.g) { buildHighways(d); render(); } });
  buildTrails();
  if (S.routeBox) {   // 경로가 있으면 경로 전체가 보이게 (map3d.js의 fitBounds와 같은 역할)
    const [x0, y0, x1, y1] = S.routeBox;
    Object.assign(S.cam, {x: (x0 + x1) / 2, y: (y0 + y1) / 2,
      // 경로 전체가 들어가는 거리(여백 1.2배)보다 멀거나 같은 정수 줌
      dist: distOf(clampZoom(Math.floor(zoomOfDist(Math.max(x1 - x0, y1 - y0) / 2 / Math.tan(FOV / 2) * 1.2, H)), H), H)});
  }
  const fit = S.fit = () => {
    const r = S?.level >= 1 ? 1 : window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.round(canvas.clientWidth * r));
    canvas.height = Math.max(1, Math.round(canvas.clientHeight * r));
    // 창 높이가 바뀌면 같은 거리라도 줌 숫자가 소수가 된다 → 거리를 같은 비율로 바꿔 줌을 지킨다
    const h = canvas.clientHeight;
    if (h && S.h && h !== S.h) { S.cam.dist *= h / S.h; if (S.zoom) S.zoom.target *= h / S.h; }
    if (h) S.h = h;
    render();
  };
  S.ro = new ResizeObserver(fit); S.ro.observe(canvas); fit();
  setWind(WIND);   // 바람이 켜져 있으면 이 장면의 바람장을 새로
  const me = S;
  await new Promise(r => { me.resolveFirst = r; me.settle = r; });   // 첫 장면 완성 또는 exit
}

export function exit() {
  if (!S) return null;
  const {cam, canvas, gl} = S;
  const r = {center: toLatLng(cam.x, cam.y),
    zoom: Math.round(zoomOfDist(S.zoom?.target ?? cam.dist, canvas.clientHeight))};   // 늘 정수(확대 도중이면 가던 단계)
  for (const c of [S.cache, S.elev]) for (const t of c.values()) t.ctrl?.abort();
  for (const u of S.uploads) u.mips?.forEach(b => b.close());
  closePopup();
  S.ro.disconnect();
  if (S.raf) cancelAnimationFrame(S.raf);
  for (const q of S.queries) gl.deleteQuery(q);   // 문맥은 다음 진입에 다시 쓴다(pool)
  canvas.remove(); POOL.lab.remove(); POOL.attr.remove();
  const f = S.settle; S = null; f?.();
  return r;
}

export function setExaggeration(n) {
  if (!S) return;
  S.zScale = S.zScale / S.exag * n; S.exag = n;
  render();
}

export function setPlan(plan, ms = []) {
  if (!S) return;
  closePopup();
  S.markers = ms; buildRoute(plan);
  render();
}

export function flyTo(lat, lng) {   // 그 자리로 중심을 부드럽게 옮긴다(기울기·방향·거리는 그대로)
  if (!S) return;
  const [x, y] = toMerc(lat, lng);
  S.inertia = null; S.pan = {x0: S.cam.x, y0: S.cam.y, x1: x, y1: y, t0: performance.now(), dur: 600}; render();
}
export function showCursor(lngLat) {   // 고도 그래프 위 마우스 위치 ([경도, 위도] 또는 null)
  if (!S) return;
  S.cursor = lngLat || null;
  render();
}
// 측정 도구(debug.js)가 MapLibre 지도처럼 다룰 수 있는 최소한의 겉면. zoom은 MapLibre 값(512px 타일 기준)
const zoomOf = () => Math.log2(2 * HALF / 256 / (S.cam.dist * 2 * Math.tan(FOV / 2) / S.canvas.clientHeight)) - 1;
export const getMap = () => S && (S.api ??= {
  on(t, f) { (S.ev[t] ??= new Set()).add(f); return this; },
  off(t, f) { S?.ev[t]?.delete(f); return this; },
  once(t, f) { const g = e => { this.off(t, g); f(e); }; return this.on(t, g); },
  getCanvas: () => S.canvas,
  getPixelRatio: () => S.canvas.width / S.canvas.clientWidth,
  getZoom: zoomOf,
  getPitch: () => S.cam.pitch * 180 / Math.PI,
  getBearing: () => S.cam.az * 180 / Math.PI,
  jumpTo(o) { if (o.pitch != null) S.cam.pitch = o.pitch * Math.PI / 180; render(); return this; },
  loaded: () => !S.raf && !S.inflight && !S.uploads.length && !S.anim && !S.last?.want,
  easeTo({bearing = this.getBearing(), duration = 500, easing = k => k}) {
    S.anim = {from: S.cam.az, to: bearing * Math.PI / 180, dur: duration, ease: easing, t0: performance.now()};
    render(); return this;
  },
});
const zoomNow = () => Math.log2(2 * HALF / 256 / (S.cam.dist * 2 * Math.tan(FOV / 2) / S.canvas.clientHeight));
// 화면 표시용: 줌(2D 지도와 같은 256px 기준, 2D↔3D 전환에 쓰는 값), 화면 중앙(카메라가 보는 지점)의 실제 m/화소, 기울기, 방위
export function view() {
  if (!S) return null;
  const {cam, canvas} = S, [lat, lng] = toLatLng(cam.x, cam.y);
  return {zoom: zoomNow(), lat, lng,
    mpp: cam.dist * 2 * Math.tan(FOV / 2) / canvas.clientHeight * Math.cos(lat * Math.PI / 180), pitch: cam.pitch * 180 / Math.PI,
    az: cam.az * 180 / Math.PI};   // az: 화면 위쪽이 가리키는 방위(북 0, 시계 방향)
}
// 디버그: 그린 타일 수, 건너뛴(컬링) 수, 확대 단계별 개수, 받는 중, 캐시
export const stats = () => S && {frames: S.frames, routeVerts: S.g.route.n, points: S.pts?.length ?? 0, popup: !!S.popup, level: S.level, prof: S.prof, tl: S.tl, uploads: S.uploads.length, ...S.last, zs: S.zs, inflight: S.inflight, loaded: S.loaded,
  gpuTiles: [...S.cache.values()].filter(t => t.state === 2).length, freeLayers: S.free.length,
  elevTiles: [...S.elev.values()].filter(e => e.state === 2 && e.layer !== ZERO_LAYER).length, cam: {...S.cam},
  gz: S.view?.gz, pitchLim: S.view?.lim, labels: S.lab.shown, labTiles: S.lab.size, prefetches: S.prefetches || 0, nearShown: S.lab.near, nearR: S.near[0]?.R, nearAll: S.near[0]?.items.length, nearBands: S.near.map(v => v?.items.length), wind: S.wind && {verts: S.wind.nv, field: S.wind.field && {ms: S.wind.field.ms, missing: S.wind.field.missing, dx: S.wind.field.dx}}};
// 디버그: 명산이 왜 안 보이는지(far 너무 멂, off 화면 밖, edge 가장자리, overlap 겹침, hidden 산에 가림)
export const famousWhy = () => (S?.famous ?? []).filter(p => p.why).map(p => `${p.n}${p.top10 ? '*' : ''}:${p.why}`);
// 디버그: 후보의 화면 좌표 (점검 스크립트가 클릭 위치로 쓴다)
export const markerScreen = () => S?.pts?.filter(q => q.mk).map(q => project(q.pos)) ?? [];
// 디버그: 카메라를 바로 놓는다 (측정·점검용)
export function setCamera(o) { if (S) { Object.assign(S.cam, o); render(); } }
// 디버그: 고도 타일별 층과 최고값(m). 같은 층을 두 타일이 쓰면 dup에 나온다
export function elevInfo() {
  if (!S) return null;
  const list = [...S.elev.values()].filter(e => e.state === 2 && e.layer !== ZERO_LAYER)
    .map(e => ({key: e.key, layer: e.layer, max: e.h ? Math.max(...e.h) / 10 : null}));
  const seen = new Map(), dup = [];
  for (const e of list) { if (seen.has(e.layer)) dup.push([seen.get(e.layer), e.key]); seen.set(e.layer, e.key); }
  return {n: list.length, dup, top: list.sort((a, b) => b.max - a.max).slice(0, 5)};
}
// 디버그: 화면 CSS 화소 아래 지면의 위도·경도 (끌기 점검용). 수평선 위면 null
export function groundAt(cx, cy) {
  if (!S?.view) return null;
  const g = ground(basis(), cx, cy);
  return g && toLatLng(S.cam.x + g[0], S.cam.y + g[1]);
}
// 디버그: 바람 연기 줄기 머리의 화면 위치와 가상 타원 안 정도(q), 지형 높이와 격자 높이
export const windDebug = () => {
  const W = S?.wind, F = W?.field, A = S && windArea();
  if (!F || !A) return null;
  return {A: {x: A.x - S.cam.x, y: A.y - S.cam.y, a: A.a, b: A.b, fx: A.fx, fy: A.fy}, center: project([A.x - S.cam.x, A.y - S.cam.y, 0]),
    parts: W.parts.slice(0, 40).map(p => { const w = windSample(F, p.x, p.y); return {q: +windQ(A, p.x, p.y).toFixed(2), n: p.n, scr: w && project([p.x - S.cam.x, p.y - S.cam.y, (w[2] + WIND_LIFT) * S.zScale]), hg: w && Math.round(w[2]), ht: Math.round(heightAt(p.x, p.y))}; })};
};
// 시험용: 지금 누를 수 있는 지명 상자(화면 px)와 그 자리(메르카토르), 카메라 중심
export const labelHits = () => S && {cam: [S.cam.x, S.cam.y], hits: (S.lab.hits || []).map(h => ({b: h.b[h.b.length - 1], x: h.x, y: h.y}))};
