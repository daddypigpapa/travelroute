// B안 자체 지형 엔진 (WebGL2 직접 호출, 라이브러리 없음). map3d.js와 같은 함수를 내보낸다.
// B1 뼈대: 중심 주변 5×5 타일(한 확대 단계), 공유 65×65 격자, 고도·바탕 텍스처 배열, 인스턴싱 1회 그리기,
// 궤도 카메라, 조각 셰이더 산 음영. 쿼드트리·LOD·치마(B2), 경로·후보(B3), 예산·관성(B4)은 아직 없다.
// 움직이거나 타일이 도착할 때만 그린다. 멈춰 있으면 프레임을 만들지 않는다.
const R = 6378137, HALF = Math.PI * R;            // 웹 메르카토르 반지름, 세계 절반 폭(m)
const N = 257, GRID = 65, LAYERS = 64, SPAN = 2;  // SPAN: 중심 타일에서 사방 2장 → 5×5
const FOV = 40 * Math.PI / 180, MAX_PITCH = 75 * Math.PI / 180;
const BOUNDS = [124.5, 33.0, 131.0, 38.7];        // 서, 남, 동, 북 (map3d.js와 같다)
const SKY = [0xaa / 255, 0xd3 / 255, 0xdf / 255];

const VS = `#version 300 es
precision highp float; precision highp int; precision highp sampler2DArray;
layout(location=0) in vec2 aGrid;   // 0..64
layout(location=1) in vec4 aTile;   // 서쪽 x, 북쪽 y (카메라 중심 기준 m), 한 변(m), 층
uniform mat4 uMVP; uniform float uZ; uniform sampler2DArray uElev;
out vec3 vUV; out float vSize;
void main() {
  vec4 e = texelFetch(uElev, ivec3(ivec2(aGrid) * 4, int(aTile.w)), 0);
  float h = (floor(e.r * 255.0 + 0.5) + floor(e.g * 255.0 + 0.5) * 256.0) * 0.1;
  vec2 uv = aGrid / 64.0;
  vUV = vec3(uv, aTile.w); vSize = aTile.z;
  gl_Position = uMVP * vec4(aTile.x + uv.x * aTile.z, aTile.y - uv.y * aTile.z, h * uZ, 1.0);
}`;

const FS = `#version 300 es
precision highp float; precision highp sampler2DArray;
uniform sampler2DArray uElev, uBase; uniform float uZ;
in vec3 vUV; in float vSize; out vec4 o;
float H(vec2 uv) {   // RG8 두 바이트를 따로 선형 보간해도 합친 값의 보간과 같다
  vec4 e = texture(uElev, vec3((uv * 256.0 + 0.5) / 257.0, vUV.z));
  return (e.r * 255.0 + e.g * 65280.0) * 0.1;
}
void main() {
  float d = 1.0 / 256.0, s = uZ / (2.0 * vSize * d);
  float hx = H(vUV.xy + vec2(d, 0.0)) - H(vUV.xy - vec2(d, 0.0));
  float hy = H(vUV.xy + vec2(0.0, d)) - H(vUV.xy - vec2(0.0, d));
  vec3 n = normalize(vec3(-hx * s, hy * s, 1.0));                 // uv.y는 남쪽으로 커진다
  float l = max(dot(n, normalize(vec3(-1.0, 1.0, 1.4))), 0.0);   // 북서쪽 45° 빛
  o = vec4(texture(uBase, vUV).rgb * (0.45 + 0.75 * l), 1.0);
}`;

// --- 행렬 (열 우선, Float32Array 16) ---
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

// --- 좌표 ---
const toMerc = (lat, lng) => [lng * Math.PI / 180 * R, R * Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360))];
const toLatLng = (x, y) => [(2 * Math.atan(Math.exp(y / R)) - Math.PI / 2) * 180 / Math.PI, x / R * 180 / Math.PI];
const tileSize = z => 2 * HALF / 2 ** z;
const tileOf = (x, y, z) => [Math.floor((x + HALF) / tileSize(z)), Math.floor((HALF - y) / tileSize(z))];
const mpp = zoom => 2 * HALF / (256 * 2 ** zoom);   // 2D 지도 확대 단계의 화소당 m

let S = null;   // 현재 장면. exit에서 null

function compile(gl) {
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
  const prog = compile(gl);
  const vao = gl.createVertexArray();
  gl.bindVertexArray(vao);
  const grid = new Float32Array(GRID * GRID * 2), idx = new Uint16Array((GRID - 1) ** 2 * 6);
  for (let j = 0, k = 0; j < GRID; j++) for (let i = 0; i < GRID; i++) { grid[k++] = i; grid[k++] = j; }
  for (let j = 0, k = 0; j < GRID - 1; j++) for (let i = 0; i < GRID - 1; i++) {
    const a = j * GRID + i, b = a + 1, c = a + GRID, d = c + 1;
    idx.set([a, c, b, b, c, d], k); k += 6;
  }
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, grid, gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.STATIC_DRAW);
  const inst = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, inst);
  gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 0, 0);
  gl.vertexAttribDivisor(1, 1);

  const tex = (unit, w, fmt, ifmt) => {
    const t = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D_ARRAY, t);
    gl.texStorage3D(gl.TEXTURE_2D_ARRAY, 1, ifmt, w, w, LAYERS);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return t;
  };
  tex(0, N, gl.RG, gl.RG8);        // 고도: 257×257, R=하위 G=상위 바이트
  tex(1, 256, gl.RGBA, gl.RGBA8);  // 바탕 지도 (밉맵은 B2)
  gl.useProgram(prog);
  gl.uniform1i(gl.getUniformLocation(prog, 'uElev'), 0);
  gl.uniform1i(gl.getUniformLocation(prog, 'uBase'), 1);
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);   // 257×2바이트 행은 4의 배수가 아니다
  gl.enable(gl.DEPTH_TEST); gl.enable(gl.CULL_FACE);
  gl.clearColor(...SKY, 1);
  return {prog, inst, uMVP: gl.getUniformLocation(prog, 'uMVP'), uZ: gl.getUniformLocation(prog, 'uZ')};
}

function heightAt(x, y) {   // CPU에 둔 고도(m, 과장 전). 카메라가 땅 밑으로 가지 않게 쓴다
  for (const t of S.tiles) {
    if (!t.h) continue;
    const u = (x - t.west) / t.size, v = (t.north - y) / t.size;
    if (u >= 0 && u < 1 && v >= 0 && v < 1) return t.h[Math.round(v * 256) * N + Math.round(u * 256)] * 0.1;
  }
  return 0;
}

function camera() {
  const c = S.cam, k = S.zScale;
  const gz = heightAt(c.x, c.y) * k;
  for (let i = 0; i < 20; i++) {   // 눈이 땅에서 50m(과장 반영) 안쪽이면 기울기를 줄인다
    const h = c.dist * Math.sin(c.pitch);
    const ex = c.x - Math.sin(c.az) * h, ey = c.y - Math.cos(c.az) * h;
    if (gz + c.dist * Math.cos(c.pitch) >= heightAt(ex, ey) * k + 50 * k || c.pitch <= 0) break;
    c.pitch = Math.max(0, c.pitch - 0.02);
  }
  const h = c.dist * Math.sin(c.pitch);
  const eye = [-Math.sin(c.az) * h, -Math.cos(c.az) * h, gz + c.dist * Math.cos(c.pitch)];
  const view = lookAt(eye, [0, 0, gz], [Math.sin(c.az), Math.cos(c.az), 0]);
  const asp = S.canvas.width / S.canvas.height;
  return mul(perspective(FOV, asp, Math.max(c.dist * 0.02, 5), c.dist * 12), view);
}

function draw() {
  S.raf = 0;
  const {gl, g, cam} = S;
  const live = S.tiles.filter(t => t.ready);
  const inst = new Float32Array(live.length * 4);
  live.forEach((t, i) => inst.set([t.west - cam.x, t.north - cam.y, t.size, t.layer], i * 4));   // 상대 좌표: f32 떨림 방지
  gl.viewport(0, 0, S.canvas.width, S.canvas.height);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.useProgram(g.prog);
  gl.uniformMatrix4fv(g.uMVP, false, camera());
  gl.uniform1f(g.uZ, S.zScale);
  gl.bindBuffer(gl.ARRAY_BUFFER, g.inst);
  gl.bufferData(gl.ARRAY_BUFFER, inst, gl.DYNAMIC_DRAW);
  if (live.length) gl.drawElementsInstanced(gl.TRIANGLES, (GRID - 1) ** 2 * 6, gl.UNSIGNED_SHORT, 0, live.length);
  S.frames++;
  if (live.length === S.tiles.length && !S.firstDone) { S.firstDone = true; performance.mark('m3d:first-frame'); S.resolveFirst?.(); }
}

const render = () => { if (S && !S.raf) S.raf = requestAnimationFrame(draw); };

async function loadTile(t, signal) {
  const {gl} = S;
  const [elev, base] = await Promise.all([
    fetch(`/dem16/${t.z}/${t.x}/${t.y}`, {signal}).then(r => r.ok ? r.arrayBuffer() : null),
    fetch(`/tiles/${t.z}/${t.x}/${t.y}.png`, {signal}).then(r => r.blob()).then(b => createImageBitmap(b)),
  ]);
  if (!S || S.gl !== gl) return;
  t.h = elev ? new Uint16Array(elev) : new Uint16Array(N * N);   // 범위 밖(404)은 바다 0
  gl.activeTexture(gl.TEXTURE0);
  gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, t.layer, N, N, 1, gl.RG, gl.UNSIGNED_BYTE, new Uint8Array(t.h.buffer));
  gl.activeTexture(gl.TEXTURE1);
  gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, t.layer, 256, 256, 1, gl.RGBA, gl.UNSIGNED_BYTE, base);
  base.close();
  t.ready = true;
  render();
}

function bindInput(canvas) {
  let drag = null;
  const c = () => S.cam;
  canvas.addEventListener('contextmenu', e => e.preventDefault());
  canvas.addEventListener('pointerdown', e => {
    drag = {x: e.clientX, y: e.clientY, rot: e.button === 2 || e.ctrlKey};
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener('pointermove', e => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y, cam = c();
    drag.x = e.clientX; drag.y = e.clientY;
    if (drag.rot) {
      cam.az += dx * 0.005;
      cam.pitch = Math.min(MAX_PITCH, Math.max(0, cam.pitch - dy * 0.005));
    } else {   // 화면 화소 → 지면 m (중심 기준 근사). 화면 오른쪽=(cos, -sin), 앞=(sin, cos)
      const m = 2 * cam.dist * Math.tan(FOV / 2) / canvas.clientHeight;
      const s = Math.sin(cam.az), co = Math.cos(cam.az);
      cam.x += (-dx * co + dy * s) * m;
      cam.y += (dx * s + dy * co) * m;
    }
    render();
  });
  const up = () => { drag = null; };
  canvas.addEventListener('pointerup', up); canvas.addEventListener('pointercancel', up);
  canvas.addEventListener('wheel', e => {
    e.preventDefault();
    const cam = c();
    cam.dist = Math.min(3e6, Math.max(500, cam.dist * Math.exp(e.deltaY * 0.001)));
    render();
  }, {passive: false});
}

export async function enter({container, center, zoom, exaggeration = 1.5}) {
  if (S) exit();
  const canvas = document.createElement('canvas');
  canvas.style.cssText = 'width:100%;height:100%;display:block;touch-action:none';
  container.appendChild(canvas);
  const gl = canvas.getContext('webgl2', {antialias: false, powerPreference: 'high-performance'});
  if (!gl) { canvas.remove(); throw new Error('WebGL2를 쓸 수 없다'); }
  const [cx, cy] = toMerc(center[0], center[1]);
  const z = Math.min(11, Math.max(5, Math.floor(zoom)));
  const [tx, ty] = tileOf(cx, cy, z), size = tileSize(z);
  const tiles = [];
  for (let j = -SPAN; j <= SPAN; j++) for (let i = -SPAN; i <= SPAN; i++) {
    const x = tx + i, y = ty + j;
    if (x < 0 || y < 0 || x >= 2 ** z || y >= 2 ** z) continue;
    tiles.push({z, x, y, layer: tiles.length, west: -HALF + x * size, north: HALF - y * size, size, h: null, ready: false});
  }
  const pitch = 55 * Math.PI / 180;
  const dist = canvas.clientHeight * mpp(zoom) / 2 / Math.tan(FOV / 2) * 1.2;
  S = {canvas, gl, g: setup(gl), tiles, raf: 0, frames: 0, firstDone: false, abort: new AbortController(),
    exag: exaggeration, zScale: exaggeration / Math.cos(center[0] * Math.PI / 180),   // 메르카토르는 위도만큼 늘어난다
    cam: {x: cx, y: cy, az: 0, pitch, dist: Math.max(dist, 2000)}};
  const fit = () => {
    const r = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.round(canvas.clientWidth * r));
    canvas.height = Math.max(1, Math.round(canvas.clientHeight * r));
    render();
  };
  S.ro = new ResizeObserver(fit); S.ro.observe(canvas); fit();
  bindInput(canvas);
  const first = new Promise(r => { S.resolveFirst = r; });
  const me = S;
  for (const t of tiles) loadTile(t, S.abort.signal).catch(e => { if (e.name !== 'AbortError') console.warn('타일 실패', t, e); });
  await Promise.race([first, new Promise(r => { me.settle = r; })]);
}

export function exit() {
  if (!S) return null;
  const {cam, canvas, gl} = S;
  const r = {center: toLatLng(cam.x, cam.y),
    zoom: Math.log2(2 * HALF / 256 / (cam.dist / 1.2 * 2 * Math.tan(FOV / 2) / canvas.clientHeight))};
  S.abort.abort(); S.ro.disconnect();
  if (S.raf) cancelAnimationFrame(S.raf);
  gl.getExtension('WEBGL_lose_context')?.loseContext();
  canvas.remove();
  const f = S.settle; S = null; f?.();
  return r;
}

export function setExaggeration(n) {
  if (!S) return;
  S.zScale = S.zScale / S.exag * n; S.exag = n;
  render();
}

export function setPlan() {}       // B3에서 경로·후보
export function showCursor() {}    // B3에서 고도 그래프 연동
export const getMap = () => null;
export const stats = () => S && {tiles: S.tiles.length, ready: S.tiles.filter(t => t.ready).length, frames: S.frames,
  cam: {...S.cam}, bounds: BOUNDS};
