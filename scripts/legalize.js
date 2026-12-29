// legalize.js —— 碰撞检测 + 推开重叠（只移动未锁定件，锁定件当固定锚点）。
// 用法：本文件为「函数体」格式（invoke --code-file 会包进 async function run(){...}）。
// 调用前改下面 CONFIG；返回 { iterations, moved, conflicts, remaining, dryRun }。
// 说明：器件外形用「焊盘 bbox + gap」近似（footprint 接口无 bbox）。
//       两个锁定件重叠时只记录 conflicts，不移动（交人工处理）。

const CONFIG = {
  gap: 6,           // 器件 bbox 之间最小间隙（mil）
  edgeMargin: 40,   // 距板边最小距离（mil）
  maxIters: 80,     // 最大迭代轮数
  grid: 5,          // 网格吸附（mil）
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
    padNumber: p.padNumber, net: p.net, x: p.x, y: p.y, layer: p.layer, w: 0, h: 0,
  }));
}

// 2) 补全焊盘尺寸（同 place-near-pin.js：从 pcb_PrimitivePad 的形状数组按坐标匹配）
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

// 3) 板框矩形
let boardRect = null;
try {
  const polys = (await eda.pcb_PrimitivePolyline.getAll()) || [];
  for (const p of polys) {
    const poly = p.polygon && p.polygon.polygon;
    if (Array.isArray(poly) && poly[0] === 'R' && poly.length >= 5) {
      boardRect = { minX: poly[1], minY: poly[2] - poly[4], maxX: poly[1] + poly[3], maxY: poly[2] };
      break;
    }
  }
} catch (e) {}

// 4) 布局状态
const state = {};
for (const c of comps) state[c.designator] = { x: c.x, y: c.y, rotation: c.rotation, locked: !!c.primitiveLock };
const origin = {};
for (const c of comps) origin[c.designator] = { x: c.x, y: c.y };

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

function clampToBoard(des) {
  if (!boardRect) return;
  const b = bboxOf(des);
  const m = CONFIG.edgeMargin;
  let dx = 0, dy = 0;
  if (b.minX < boardRect.minX + m) dx = (boardRect.minX + m) - b.minX;
  else if (b.maxX > boardRect.maxX - m) dx = (boardRect.maxX - m) - b.maxX;
  if (b.minY < boardRect.minY + m) dy = (boardRect.minY + m) - b.minY;
  else if (b.maxY > boardRect.maxY - m) dy = (boardRect.maxY - m) - b.maxY;
  if (dx) state[des].x = snap(state[des].x + dx, CONFIG.grid);
  if (dy) state[des].y = snap(state[des].y + dy, CONFIG.grid);
}

// 5) 迭代推开
const conflictKeys = new Set();
const conflicts = [];
let iters = 0;
for (let it = 0; it < CONFIG.maxIters; it++) {
  iters++;
  let changed = false;
  const desList = Object.keys(state);
  for (let i = 0; i < desList.length; i++) {
    for (let j = i + 1; j < desList.length; j++) {
      const da = desList[i], db = desList[j];
      const a = bboxOf(da), b = bboxOf(db);
      const gapX = Math.max(a.minX - b.maxX, b.minX - a.maxX); // 负=重叠
      const gapY = Math.max(a.minY - b.maxY, b.minY - a.maxY);
      if (gapX >= CONFIG.gap || gapY >= CONFIG.gap) continue;
      const la = state[da].locked, lb = state[db].locked;
      if (la && lb) {
        const key = da < db ? da + '|' + db : db + '|' + da;
        if (!conflictKeys.has(key)) { conflictKeys.add(key); conflicts.push({ a: da, b: db }); }
        continue;
      }
      const pushX = CONFIG.gap - gapX, pushY = CONFIG.gap - gapY;
      const alongX = pushX <= pushY;
      const amount = (alongX ? pushX : pushY) + 1; // 1mil 缓冲防振荡
      const cax = (a.minX + a.maxX) / 2, cay = (a.minY + a.maxY) / 2;
      const cbx = (b.minX + b.maxX) / 2, cby = (b.minY + b.maxY) / 2;
      const dir = alongX ? (cbx >= cax ? 1 : -1) : (cby >= cay ? 1 : -1);
      const moveA = la ? 0 : (lb ? 1 : 0.5);
      const moveB = lb ? 0 : (la ? 1 : 0.5);
      const stepA = Math.max(CONFIG.grid, snap(amount * moveA, CONFIG.grid));
      const stepB = Math.max(CONFIG.grid, snap(amount * moveB, CONFIG.grid));
      if (alongX) {
        if (moveA) { state[da].x -= dir * stepA; clampToBoard(da); changed = true; }
        if (moveB) { state[db].x += dir * stepB; clampToBoard(db); changed = true; }
      } else {
        if (moveA) { state[da].y -= dir * stepA; clampToBoard(da); changed = true; }
        if (moveB) { state[db].y += dir * stepB; clampToBoard(db); changed = true; }
      }
    }
  }
  if (!changed) break;
}

// 6) 统计剩余冲突
const remaining = [];
{
  const desList = Object.keys(state);
  for (let i = 0; i < desList.length; i++) {
    for (let j = i + 1; j < desList.length; j++) {
      const a = bboxOf(desList[i]), b = bboxOf(desList[j]);
      const gapX = Math.max(a.minX - b.maxX, b.minX - a.maxX);
      const gapY = Math.max(a.minY - b.maxY, b.minY - a.maxY);
      if (gapX < CONFIG.gap && gapY < CONFIG.gap) remaining.push({ a: desList[i], b: desList[j] });
    }
  }
}

// 7) 应用移动
const moved = [];
for (const des of Object.keys(state)) {
  const dx = state[des].x - origin[des].x, dy = state[des].y - origin[des].y;
  if (Math.abs(dx) < 1e-6 && Math.abs(dy) < 1e-6) continue;
  moved.push({ designator: des, from: origin[des], to: { x: state[des].x, y: state[des].y } });
  if (!CONFIG.dryRun) {
    try {
      await eda.pcb_PrimitiveComponent.modify(compByDes[des].primitiveId, { x: state[des].x, y: state[des].y });
    } catch (e) { moved[moved.length - 1].err = e.message; }
  }
}
return { iterations: iters, moved, conflicts, remaining, dryRun: CONFIG.dryRun };
