// place-block.js —— 功能模块模板布局：按锚点 IC 的引脚网络自动绑定角色器件，再按引脚几何摆放。
// 用法：本文件为「函数体」格式（invoke --code-file 会包进 async function run(){...}）。
// 调用前改下面 CONFIG；返回 { block, anchor, matched, results }。
// 模板：
//   buck  —— CIN 贴 VIN、L 贴 SW、COUT 贴 VOUT、RFB 贴 FB
//   ldo   —— CIN 贴 VIN、COUT 贴 VOUT
//   usbc  —— CC1/CC2 电阻贴 CC 脚
//   xtal  —— 两个负载电容贴 XTAL 脚
// 说明：几何算法与 place-near-pin.js 一致（本文件内联一份，改算法时两处同步）。

const CONFIG = {
  block: 'buck',   // 模板名：buck | ldo | usbc | xtal
  anchor: 'U1',    // 主器件位号
  map: {},         // 角色→位号覆盖，如 { CIN: 'C2' }
  grid: 5,
  clearance: 8,
  edgeMargin: 40,
  lock: true,
  dryRun: false,
};

const TEMPLATES = {
  buck: {
    desc: 'Buck：CIN 贴 VIN，L 贴 SW，COUT 贴 VOUT，RFB 贴 FB',
    roles: [
      { role: 'CIN', nets: ['VIN', 'VBUS', 'VCC'] },
      { role: 'COUT', nets: ['VOUT', 'VCC'] },
      { role: 'L', nets: ['SW', 'LX', 'PH'] },
      { role: 'RFB', nets: ['FB', 'VFB'] },
    ],
  },
  ldo: {
    desc: 'LDO：CIN 贴 VIN，COUT 贴 VOUT',
    roles: [
      { role: 'CIN', nets: ['VIN', 'VBUS', 'VCC'] },
      { role: 'COUT', nets: ['VOUT', 'VCC'] },
    ],
  },
  usbc: {
    desc: 'USB-C：CC1/CC2 电阻贴 CC 脚',
    roles: [
      { role: 'CC1', nets: ['CC1', 'CC'] },
      { role: 'CC2', nets: ['CC2', 'CC'] },
    ],
  },
  xtal: {
    desc: '晶振：两个负载电容贴 XTAL 脚',
    roles: [
      { role: 'C1', nets: ['XTAL1', 'XI', 'XIN'] },
      { role: 'C2', nets: ['XTAL2', 'XO', 'XOUT'] },
    ],
  },
};

// ---------- 工具函数（与 place-near-pin.js 同步） ----------
const RAD = Math.PI / 180;
function rotVec(dx, dy, deg) {
  const c = Math.cos(deg * RAD), s = Math.sin(deg * RAD);
  return { x: dx * c - dy * s, y: dx * s + dy * c };
}
const snap = (v, g) => Math.round(v / g) * g;
function padWH(p, dDeg) {
  const swap = Math.abs(Math.round(dDeg) % 180) === 90;
  return swap ? { w: p.h, h: p.w } : { w: p.w, h: p.h };
}

const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const compByDes = {};
const padsByDes = {};
for (const c of comps) {
  compByDes[c.designator] = c;
  let ps = [];
  try { ps = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.primitiveId)) || []; } catch (e) {}
  padsByDes[c.designator] = ps.map(p => ({
    padNumber: p.padNumber, net: p.net, x: p.x, y: p.y, layer: p.layer, w: 0, h: 0,
  }));
}

try {
  const sizeMap = {};
  const allPads = (await eda.pcb_PrimitivePad.getAll()) || [];
  for (const p of allPads) {
    let w = 0, h = 0;
    try {
      if (typeof p.getState_Pad === 'function') {
        const sh = p.getState_Pad();
        if (Array.isArray(sh) && typeof sh[1] === 'number') { w = sh[1]; h = sh[2]; }
      }
    } catch (e) {}
    if (!w && typeof p.width === 'number' && p.width > 0) { w = p.width; h = p.height || p.width; }
    if (w > 0) sizeMap[Math.round(p.x * 10) + ',' + Math.round(p.y * 10)] = { w, h };
  }
  for (const des of Object.keys(padsByDes)) {
    for (const p of padsByDes[des]) {
      const s = sizeMap[Math.round(p.x * 10) + ',' + Math.round(p.y * 10)];
      if (s) { p.w = s.w; p.h = s.h; }
    }
  }
} catch (e) {}
for (const des of Object.keys(padsByDes)) {
  for (const p of padsByDes[des]) { if (!p.w) { p.w = 10; p.h = p.h || 10; } }
}

let boardRect = null;
try {
  const polys = (await eda.pcb_PrimitivePolyline.getAll()) || [];
  for (const p of polys) {
    const poly = p.polygon && p.polygon.polygon;
    if (Array.isArray(poly) && poly[0] === 'R' && poly.length >= 5) {
      boardRect = { minX: poly[1], minY: poly[2], maxX: poly[1] + poly[3], maxY: poly[2] + poly[4] };
      break;
    }
  }
} catch (e) {}

const state = {};
for (const c of comps) state[c.designator] = { x: c.x, y: c.y, rotation: c.rotation, locked: !!c.primitiveLock };

function bboxOf(des) {
  const c = compByDes[des], st = state[des];
  const ps = padsByDes[des] || [];
  if (!ps.length) return { minX: st.x, minY: st.y, maxX: st.x, maxY: st.y };
  const d = st.rotation - c.rotation;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const p of ps) {
    const r = rotVec(p.x - c.x, p.y - c.y, d);
    const wh = padWH(p, d);
    const x = st.x + r.x, y = st.y + r.y;
    minX = Math.min(minX, x - wh.w / 2); maxX = Math.max(maxX, x + wh.w / 2);
    minY = Math.min(minY, y - wh.h / 2); maxY = Math.max(maxY, y + wh.h / 2);
  }
  return { minX, minY, maxX, maxY };
}
function overlaps(a, b, margin) {
  return a.minX < b.maxX + margin && a.maxX > b.minX - margin &&
         a.minY < b.maxY + margin && a.maxY > b.minY - margin;
}
function collides(des, margin) {
  const a = bboxOf(des);
  for (const d2 of Object.keys(state)) {
    if (d2 === des) continue;
    if (overlaps(a, bboxOf(d2), margin)) return true;
  }
  return false;
}
function inBoard(des) {
  if (!boardRect) return true;
  const b = bboxOf(des);
  return b.minX >= boardRect.minX + CONFIG.edgeMargin &&
         b.maxX <= boardRect.maxX - CONFIG.edgeMargin &&
         b.minY >= boardRect.minY + CONFIG.edgeMargin &&
         b.maxY <= boardRect.maxY - CONFIG.edgeMargin;
}

// ---------- 角色匹配：按锚点引脚的网络名找未锁定的小器件 ----------
const tpl = TEMPLATES[CONFIG.block];
if (!tpl) return { error: '未知模板: ' + CONFIG.block + '（可选: ' + Object.keys(TEMPLATES).join('/') + '）' };
const anchorDes = CONFIG.anchor;
if (!compByDes[anchorDes]) return { error: '找不到锚点器件: ' + anchorDes };

function matchRole(role, used) {
  if (CONFIG.map[role] && compByDes[CONFIG.map[role]]) {
    return { designator: CONFIG.map[role], net: null }; // net 留给摆放时按同网络推导
  }
  const aps = padsByDes[anchorDes] || [];
  const cands = [];
  for (const ap of aps) {
    if (!ap.net) continue;
    const nu = ap.net.toUpperCase();
    if (!role.nets.some(pat => nu === pat.toUpperCase() || nu.includes(pat.toUpperCase()))) continue;
    for (const d of Object.keys(padsByDes)) {
      if (d === anchorDes || used.has(d)) continue;
      if (state[d].locked) continue;
      if (padsByDes[d].length > 3) continue; // 只配小器件（电阻/电容/LED 等）
      const tp = padsByDes[d].find(q => q.net === ap.net);
      if (!tp) continue;
      cands.push({ designator: d, net: ap.net, dist: Math.hypot(tp.x - ap.x, tp.y - ap.y) });
    }
  }
  cands.sort((a, b) => a.dist - b.dist);
  return cands[0] || null;
}

const matched = [];
const used = new Set();
for (const role of tpl.roles) {
  const m = matchRole(role, used);
  if (m) {
    const net = m.net || (() => {
      // 显式 map 时：取该器件与锚点同网络的焊盘
      const aNets = new Set((padsByDes[anchorDes] || []).map(p => p.net));
      const tp = (padsByDes[m.designator] || []).find(p => p.net && aNets.has(p.net));
      return tp ? tp.net : null;
    })();
    matched.push({ role: role.role, designator: m.designator, net });
    used.add(m.designator);
  } else {
    matched.push({ role: role.role, designator: null, net: null, status: 'unmatched' });
  }
}

// ---------- 摆放（与 place-near-pin 的 planOne 相同算法） ----------
function planOne(t) {
  const des = t.designator;
  const comp = compByDes[des];
  if (!comp) return { designator: des, status: 'not-found' };
  if (comp.primitiveLock) return { designator: des, status: 'locked' };
  const pads = padsByDes[des] || [];
  if (!pads.length) return { designator: des, status: 'no-pads' };
  let anchorPad = null;
  if (t.net) anchorPad = (padsByDes[anchorDes] || []).find(p => p.net === t.net) || null;
  if (!anchorPad) {
    // 自动：找同网络
    const aps = padsByDes[anchorDes] || [];
    const aNets = new Set(aps.map(p => p.net).filter(Boolean));
    for (const p of pads) {
      if (p.net && aNets.has(p.net)) { anchorPad = aps.find(q => q.net === p.net); break; }
    }
  }
  if (!anchorPad) return { designator: des, status: 'no-anchor' };
  const targetPad = pads.find(p => p.net === anchorPad.net);
  if (!targetPad) return { designator: des, status: 'no-net-pad' };
  const otherPad = pads.find(p => p !== targetPad) || null;
  const ic = compByDes[anchorDes];
  let ux = anchorPad.x - ic.x, uy = anchorPad.y - ic.y;
  const ul = Math.hypot(ux, uy);
  if (ul < 1e-6) { ux = 1; uy = 0; } else { ux /= ul; uy /= ul; }

  const rotRank = [0, 90, 180, 270];
  if (otherPad) {
    const base = { x: otherPad.x - targetPad.x, y: otherPad.y - targetPad.y };
    rotRank.sort((r1, r2) => {
      const w1 = rotVec(base.x, base.y, r1 - comp.rotation);
      const w2 = rotVec(base.x, base.y, r2 - comp.rotation);
      const s1 = (w1.x * ux + w1.y * uy) / (Math.hypot(w1.x, w1.y) || 1);
      const s2 = (w2.x * ux + w2.y * uy) / (Math.hypot(w2.x, w2.y) || 1);
      return s2 - s1;
    });
  }
  for (const r of rotRank) {
    const dTheta = r - comp.rotation;
    const wh = padWH(targetPad, dTheta);
    const rA = Math.abs(anchorPad.w * ux) / 2 + Math.abs(anchorPad.h * uy) / 2;
    const rP = Math.abs(wh.w * ux) / 2 + Math.abs(wh.h * uy) / 2;
    for (let k = 0; k < 6; k++) {
      const gap = rA + rP + CONFIG.clearance + k * CONFIG.clearance;
      const px = anchorPad.x + ux * gap, py = anchorPad.y + uy * gap;
      const rel = rotVec(targetPad.x - comp.x, targetPad.y - comp.y, dTheta);
      const nx = snap(px - rel.x, CONFIG.grid);
      const ny = snap(py - rel.y, CONFIG.grid);
      const old = { x: state[des].x, y: state[des].y, rotation: state[des].rotation };
      state[des] = { x: nx, y: ny, rotation: r, locked: state[des].locked };
      if (!collides(des, Math.max(2, CONFIG.clearance / 2)) && inBoard(des)) {
        return {
          designator: des, status: 'ok',
          anchor: { designator: anchorDes, padNumber: anchorPad.padNumber, net: anchorPad.net },
          from: old, to: { x: nx, y: ny, rotation: r },
        };
      }
      state[des] = { ...old, locked: state[des].locked };
    }
  }
  return { designator: des, status: 'no-fit', anchor: { designator: anchorDes, net: anchorPad.net } };
}

const results = [];
let moved = 0;
for (const m of matched) {
  if (!m.designator) { results.push({ role: m.role, designator: null, status: 'unmatched' }); continue; }
  const res = planOne({ designator: m.designator, net: m.net });
  res.role = m.role;
  results.push(res);
  if (res.status === 'ok') {
    moved++;
    if (!CONFIG.dryRun) {
      try {
        const prop = { x: res.to.x, y: res.to.y, rotation: res.to.rotation };
        if (CONFIG.lock) prop.primitiveLock = true;
        await eda.pcb_PrimitiveComponent.modify(compByDes[res.designator].primitiveId, prop);
        res.applied = true;
      } catch (e) { res.applied = false; res.err = e.message; }
    }
  }
}
return { block: CONFIG.block, desc: tpl.desc, anchor: anchorDes, matched, moved, dryRun: CONFIG.dryRun, results };
