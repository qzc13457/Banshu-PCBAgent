// place-near-pin.js —— 按引脚几何把小器件（去耦电容/分压电阻/LED）自动摆到锚点引脚旁。
// 用法：本文件为「函数体」格式（invoke --code-file 会包进 async function run(){...}）。
// 调用前改下面 CONFIG；返回 { moved, dryRun, results }。
// 说明：
//   - 器件外形用「焊盘 bbox + clearance」近似（footprint 接口无 bbox）。
//   - 焊盘尺寸来自 pcb_PrimitivePad.getAll() 的 getState_Pad() 形状数组
//     （['RECT', w, h, r] 或 ['ELLIPSE'|'OBLONG'|'NGON', w, h]），按坐标匹配。
//   - 只摆未锁定件；锁定件、找不到锚点、放不下都会在 results 里给出 status。

const CONFIG = {
  // 显式：{ designator: 'C1', anchorDesignator: 'U1', net: 'VBUS' }
  // 自动：{ designator: 'C1' } —— 自动找它连接的网络里、引脚数 ≥ 4 的 IC 作为锚点
  targets: [
    // { designator: 'C1' },
  ],
  grid: 5,          // 网格吸附（mil）
  clearance: 8,     // 目标焊盘与锚点焊盘边缘的最小间隙（mil）
  edgeMargin: 40,   // 距板边最小距离（mil）
  lock: true,       // 摆放后是否锁定（false 不锁）
  dryRun: false,    // true 只计算不修改
};

// ---------- 工具函数 ----------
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

// 1) 读器件与焊盘
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const compByDes = {};
const padsByDes = {};
for (const c of comps) {
  compByDes[c.designator] = c;
  let ps = [];
  try { ps = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.primitiveId)) || []; } catch (e) {}
  padsByDes[c.designator] = ps.map(p => ({
    padNumber: p.padNumber, net: p.net, x: p.x, y: p.y, layer: p.layer,
    w: 0, h: 0,
  }));
}

// 2) 补全焊盘尺寸（器件焊盘对象没有宽高，需从 pcb_PrimitivePad 的形状数组按坐标匹配）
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
// 兜底：仍为 0 的焊盘用 10mil 近似，避免 bbox 退化成点
for (const des of Object.keys(padsByDes)) {
  for (const p of padsByDes[des]) { if (!p.w) { p.w = 10; p.h = p.h || 10; } }
}

// 3) 板框矩形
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

// 4) 布局状态（计划位置；初始为实际位置）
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

// 网络分类（锚点选择用：GND 不作为首选锚点，电源网络优先）
function isGndNet(n) {
  const u = (n || '').toUpperCase();
  return u === 'GND' || u === 'VSS' || u === 'VEE' || u === 'AGND' || u === 'DGND' || u === 'PGND';
}
function isPowerNet(n) {
  const u = (n || '').toUpperCase();
  if (!u || isGndNet(u)) return false;
  return /(VBUS|VCC|VDD|VIN|VOUT|BAT|PWR|3V3|5V|VREF)/.test(u) || u.charAt(0) === '+';
}

// 自动找锚点：target 连接的网络里，引脚数 ≥ 4 的 IC 在同网络上的焊盘。
// 优先级：U 开头 IC（+10000）> 电源网络（+500）> 引脚数（×100）> 距离近；GND 只作兜底。
function findAnchor(des) {
  const pads = padsByDes[des] || [];
  let best = null, fallback = null;
  for (const p of pads) {
    if (!p.net) continue;
    const gnd = isGndNet(p.net);
    for (const d2 of Object.keys(padsByDes)) {
      if (d2 === des) continue;
      const ps2 = padsByDes[d2];
      if (ps2.length < 4) continue;
      const ap = ps2.find(q => q.net === p.net);
      if (!ap) continue;
      const dist = Math.hypot(ap.x - p.x, ap.y - p.y);
      const isIC = /^U/i.test(d2);
      const score = (isIC ? 10000 : 0) + ps2.length * 100 - dist + (isPowerNet(p.net) ? 500 : 0);
      const cand = { anchorDes: d2, anchorPad: ap, score };
      if (gnd) { if (!fallback || score > fallback.score) fallback = cand; }
      else if (!best || score > best.score) best = cand;
    }
  }
  return best || fallback;
}

// 摆一个 target（修改 state 并返回计划）
function planOne(t) {
  const des = t.designator;
  const comp = compByDes[des];
  if (!comp) return { designator: des, status: 'not-found' };
  if (comp.primitiveLock) return { designator: des, status: 'locked' };
  const pads = padsByDes[des] || [];
  if (!pads.length) return { designator: des, status: 'no-pads' };

  let anchorDes = t.anchorDesignator || null, anchorPad = null;
  if (anchorDes && t.net) {
    anchorPad = (padsByDes[anchorDes] || []).find(p => p.net === t.net) || null;
  } else {
    const auto = findAnchor(des);
    if (auto) { anchorDes = auto.anchorDes; anchorPad = auto.anchorPad; }
  }
  if (!anchorPad) return { designator: des, status: 'no-anchor' };

  const targetPad = pads.find(p => p.net === anchorPad.net);
  if (!targetPad) return { designator: des, status: 'no-net-pad' };
  const otherPad = pads.find(p => p !== targetPad) || null;

  // 方向 u：从锚点 IC 中心指向锚点焊盘（向外）
  const ic = compByDes[anchorDes];
  let ux = anchorPad.x - ic.x, uy = anchorPad.y - ic.y;
  const ul = Math.hypot(ux, uy);
  if (ul < 1e-6) { ux = 1; uy = 0; } else { ux /= ul; uy /= ul; }

  // 候选旋转排序：让另一个焊盘朝外（与 u 同向）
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

// 5) 逐个执行
const results = [];
let moved = 0;
for (const t of CONFIG.targets) {
  const res = planOne(t);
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
return { moved, dryRun: CONFIG.dryRun, results };
