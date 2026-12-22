// 지표 한 층 바람장(A안). 3D 엔진(terrain.js)이 일꾼 스레드로 돌린다.
// 지면과 위쪽 덮개(Ztop) 사이의 공기층 두께 H = Ztop - 지형높이 를 두고, 들어온 바람(u0, v0, 한 값)에
// 퍼텐셜 보정 ∇φ를 더해 공기 흐름(H·u)이 어디서도 모이거나 새지 않게 한다: ∇·(H(u0 + ∇φ)) = 0.
// 그러면 층이 얇은 능선 위에서는 빨라지고, 높은 봉우리는 돌아가며, 넓은 골짜기에서는 느려지고 골을 따라 흐른다.
// 입력: {n, dx(격자 한 칸, m), h(Float32Array n*n, m, 행 = 남→북), u0, v0(m/s, 동·북)}
// 출력: {u, v(Float32Array n*n, m/s), ms, iters}
self.onmessage = e => {
  const t0 = performance.now(), {id, n, dx, h, u0, v0} = e.data;
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < h.length; i++) { if (h[i] < lo) lo = h[i]; if (h[i] > hi) hi = h[i]; }
  const top = hi + Math.max(300, 0.5 * (hi - lo)), H = new Float32Array(n * n);
  for (let i = 0; i < H.length; i++) H[i] = Math.max(50, top - h[i]);
  const phi = new Float32Array(n * n), iters = 220, w = 1.85;   // SOR. 가장자리는 φ = 0(들어온 바람 그대로)
  for (let it = 0; it < iters; it++) {
    for (let j = 1; j < n - 1; j++) for (let i = 1; i < n - 1; i++) {
      const k = j * n + i, c = H[k];
      const cE = (c + H[k + 1]) / 2, cW = (c + H[k - 1]) / 2, cN = (c + H[k + n]) / 2, cS = (c + H[k - n]) / 2;
      const g = (cE * phi[k + 1] + cW * phi[k - 1] + cN * phi[k + n] + cS * phi[k - n]
        + dx * ((cE - cW) * u0 + (cN - cS) * v0)) / (cE + cW + cN + cS);
      phi[k] += w * (g - phi[k]);
    }
  }
  const u = new Float32Array(n * n), v = new Float32Array(n * n), s0 = Math.hypot(u0, v0) || 1;
  for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
    const k = j * n + i;
    let a = u0, b = v0;
    if (i > 0 && i < n - 1 && j > 0 && j < n - 1) {
      a += (phi[k + 1] - phi[k - 1]) / (2 * dx); b += (phi[k + n] - phi[k - n]) / (2 * dx);
    }
    const s = Math.hypot(a, b), r = Math.min(3, Math.max(0.15, s / s0)) * s0 / (s || 1);   // 빨라짐·느려짐은 0.15~3배로
    u[k] = a * r; v[k] = b * r;
  }
  self.postMessage({id, u, v, ms: performance.now() - t0, iters}, [u.buffer, v.buffer]);
};
