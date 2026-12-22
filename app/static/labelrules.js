// 지명 표시 규칙. 줌은 모두 2D 지도 기준이고, 3D는 한 단계 높여 적용한다(2D 줌 6 = 3D 줌 7).
// 넓은 곳을 볼 때 정보가 지나치지 않게, 행정 단위마다 보이기 시작하는 줌을 정한다.
//   6  북한(나라 이름, 평양시·개성시), 서울·부산·대구·제주(줄임), 독도. 중국 쪽은 아무것도 없다
//   7  광역단체 16곳 줄임 이름(서울·경기·전남광주…), 해주시, 대마도·후쿠오카
//   8  광역단체 정식 이름, 도에 속한 시의 줄임 이름(강릉·포항…). 경기도는 성남·수원·파주·안산·화성·이천·의정부만
//   9  도에 속한 시·군 정식 이름(강릉시·양양군)
//   11 읍·면, 광역시의 군(기장군·달성군…)과 구(해운대구), 섬 이름(10에는 새로 나오는 것이 없다)
//   12 시의 행정구(장안구, 특례시 포함)
//   13 리
//   14 동(광역시·시 모두)
// 시도·시군구 목록은 /static/admin.json(scripts/build_admin.py), 읍·면·리·동·도로·물 이름은 서버 /labels 타일에서 온다
export const FONT = '"Malgun Gothic", "Apple SD Gothic Neo", sans-serif';
export const D3 = 1;   // 3D는 이만큼 높은 줌에서

const ST = {   // [글자 크기 px, 굵기, 색]
  nk: [16, 700, '#6d6070'], sido: [16, 700, '#333'], dokdo: [13, 700, '#333'], nkc: [13, 600, '#6d6070'], jp: [13, 600, '#6d6070'],
  si: [14, 700, '#222'], gun: [13, 700, '#333'], gu: [13, 600, '#333'], hgu: [12, 600, '#333'],
  em: [13, 600, '#333'], ri: [12, 400, '#333'], dong: [12, 400, '#444'], hamlet: [11, 400, '#555'],
  island: [12, 600, '#333'], sea: [14, 400, '#2b6a99'], water: [12, 400, '#2b6a99'], road: [11, 400, '#5a5a5a'], other: [11, 400, '#555'],
  peak: [11, 400, '#6b4423'], famous: [12, 700, '#6b4423'],
};
// 자리 다툼 순서(작을수록 먼저). 산은 terrain.js의 peakItem과 같은 눈금(10대 명산 900, 100대 2500, 반경 안 3500)
const PRI = {nk: 500, sido: 1000, sea: 1050, dokdo: 1100, nkc: 1500, jp: 1500, si: 2000, gun: 2200, gu: 2300, hgu: 2400,
  em: 3000, island: 4000, ri: 5000, dong: 6000, road: 7000, water: 7500, hamlet: 8000, other: 8500};

// 누르면 그 자리가 화면 가운데로 오는 지명: 행정구역(시도·시군구·읍면동리, 이웃 나라 지명 포함)과 산. 도로·물·섬·마을 이름은 아니다
const ADMIN_K = new Set(['sido', 'si', 'gun', 'gu', 'hgu', 'nk', 'nkc', 'jp', 'dokdo']), ADMIN_KIND = new Set(['em', 'ri', 'dong']);
export const clickable = d => d.k === 'peak' || ADMIN_K.has(d.k) || ADMIN_KIND.has(d.kind);

// admin.json 한 줄 → 지명. textAt(z): 그 줌에서 쓸 글자(줌에 따라 줄임 ↔ 정식)
export function adminItem(d) {
  const t = d.t;
  const zmin = t === 'sido' ? (d.z6 ? 6 : 7) : t === 'si' ? (d.z8 ? 8 : 9) : t === 'gun' ? (d.m ? 11 : 9)
    : t === 'gu' ? 11 : t === 'hgu' ? 12 : d.z;
  const textAt = t === 'sido' ? z => z < 8 ? d.s : d.n : t === 'si' ? z => z < 9 ? d.s : d.n : () => d.n;
  return {n: d.n, k: t, lat: d.lat, lng: d.lng, zmin, textAt, text: textAt(zmin), st: ST[t], pri: PRI[t],
    id: `행정:${d.n}@${d.lat.toFixed(3)},${d.lng.toFixed(3)}`};
}

// 서버 /labels 한 줄 → 지명(도·시·구와 남한 밖은 서버가 이미 뺐다)
export function tileItem(d) {
  let kind, zmin;
  if (d.w) { kind = 'road'; zmin = {daero: 12, ro: 13, gil: 16}[d.w]; }
  else if (d.a === 'em') { kind = 'em'; zmin = 11; }
  else if (d.a === 'ri') { kind = 'ri'; zmin = 13; }
  else if (d.a === 'dong') { kind = 'dong'; zmin = 14; }
  else if (d.a === 'hamlet') { kind = 'hamlet'; zmin = 15; }
  else if (d.k === 'sea' || d.k === 'ocean') { kind = 'sea'; zmin = 0; }
  else if (d.k === 'lake' || d.k === 'bay') { kind = 'water'; zmin = 11; }
  else if (d.k === 'island') { kind = 'island'; zmin = 11; }
  else if (d.k === 'peak' || d.k === 'volcano' || d.k === 'saddle') { kind = 'peak'; zmin = 99; }   // 산은 따로(명산·반경 안)
  else { kind = 'other'; zmin = 15; }   // 이름이 행정 단위가 아닌 마을·신도시 등
  const text = d.n;
  return {...d, kind, zmin, text, textAt: () => text, st: ST[kind], pri: PRI[kind] + (d.r || 0),
    id: `${d.n}@${d.lat.toFixed(3)},${d.lng.toFixed(3)}`};
}

let ADMIN = null;
export function loadAdmin() {
  ADMIN ??= fetch('/static/admin.json?v=1').then(r => r.json()).then(j => j.items.map(adminItem))
    .catch(e => { console.warn('행정구역 목록 실패', e); ADMIN = null; return []; });
  return ADMIN;
}

// 명산(2D 기준): 7부터 10대 명산, 8부터 100대 명산(6에는 산 없음)
export const famousAt = (list, z) => z < 7 ? [] : z < 8 ? list.filter(p => p.top10) : list;
export const PEAK_ST = ST.peak, FAMOUS_ST = ST.famous;
