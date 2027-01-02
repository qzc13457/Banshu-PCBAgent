// pour-stitch.js —— 布线策略库②：GND 铺铜 + 板边缝合过孔（含重建覆铜）。
// 用法：本文件为「函数体」格式（invoke --code-file 会包进 async function run(){...}）。
// 调用前改下面 CONFIG；返回 { pours, rebuild, stitch, dryRun, notes }。
// 关键 API：PCB_PrimitivePour.create / rebuildAllCopperRegions / PCB_PrimitiveVia.create(viaType=SUTURE)

const CONFIG = {
  pour: {
    nets: ['GND'],          // 铺铜网络（必须已存在于 PCB 网络表）
    layers: [1, 2],         // 1=顶层，2=底层
    fillMethod: 'solid',    // 'solid' | 'GRID45' | 'GRID'
    preserveSilos: false,   // 是否保留孤岛（一般 false）
    priority: 5,
    lineWidth: 10,
    inset: 8,               // 铺铜边框相对板框内缩（mil），避免贴边
    clearExisting: false,   // true 先删除同层同网络的旧铺铜边框（重跑时不叠加）
  },
  rebuild: true,            // 创建后重建全部覆铜区域
  stitch: {
    enable: true,
    net: 'GND',
    inset: 45,              // 缝合孔距板边（mil）
    pitch: 150,             // 孔间距（mil）
    hole: 12, dia: 24,      // 孔径 / 外径（mil）
    max: 40,                // 最多打多少颗
    clearance: 20,          // 与任意焊盘/过孔的最小间距（mil）
  },
  dryRun: false,
  notes: [],
};

function pickBoardRect(poly, pts) {
  // 实测 V4.1.140：矩形板框 ['R',x,y,w,h] 的 y 是顶边，向下延伸 [y-h, y]；
  // 兼容历史快照/左下角约定 [y, y+h]。用焊盘/器件落点数量判定哪种包含更多点。
  if (!(Array.isArray(poly) && poly[0] === 'R' && poly.length >= 5)) return null;
  const x = poly[1], y = poly[2], w = poly[3], h = poly[4];
  const cands = [
    { minX: x, maxX: x + w, minY: y - h, maxY: y },
    { minX: x, maxX: x + w, minY: y, maxY: y + h },
  ];
  if (!pts || !pts.length) return cands[0];
  let best = cands[0], bestN = -1;
  for (const r of cands) {
    let n = 0;
    for (const p of pts) {
      const px = p.x, py = p.y;
      if (typeof px === 'number' && typeof py === 'number' && px >= r.minX && px <= r.maxX && py >= r.minY && py <= r.maxY) n++;
    }
    if (n > bestN) { bestN = n; best = r; }
  }
  return best;
}

// ---------- 读板框 / 焊盘 / 过孔 ----------
let boardRect = null;
try {
  const _compsForRect = (await eda.pcb_PrimitiveComponent.getAll()) || [];
  for (const pl of ((await eda.pcb_PrimitivePolyline.getAll()) || [])) {
    const poly = pl.polygon && pl.polygon.polygon;
    if (Array.isArray(poly) && poly[0] === 'R' && poly.length >= 5) {
      boardRect = pickBoardRect(poly, _compsForRect);
      if (boardRect) break;
    }
  }
} catch (e) { CONFIG.notes.push('读取板框失败: ' + e.message); }
if (!boardRect) {
  return { error: '未找到矩形板框（Board Outline 层），无法铺铜/缝合；请先画板框' };
}

const pads = [];
try {
  const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
  for (const c of comps) {
    let ps = [];
    try { ps = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.primitiveId)) || []; } catch (e) {}
    for (const p of ps) pads.push({ x: p.x, y: p.y, net: p.net || '', designator: c.designator });
  }
} catch (e) { CONFIG.notes.push('读取焊盘失败: ' + e.message); }

const existingVias = [];
try {
  for (const v of ((await eda.pcb_PrimitiveVia.getAll()) || [])) {
    if (typeof v.x === 'number') existingVias.push({ x: v.x, y: v.y, d: v.d || v.diameter || 20, net: v.net || '' });
  }
} catch (e) {}

// ---------- 1) 铺铜 ----------
const pours = [];
const w = boardRect.maxX - boardRect.minX, h = boardRect.maxY - boardRect.minY;
const inset = CONFIG.pour.inset;
const px = boardRect.minX + inset, py = boardRect.minY + inset;
const pw = Math.max(10, w - 2 * inset), ph = Math.max(10, h - 2 * inset);

// 可选：先删旧铺铜（同层同网络）
let deletedPours = [];
if (CONFIG.pour.clearExisting && !CONFIG.dryRun) {
  try {
    const old = (await eda.pcb_PrimitivePour.getAll()) || [];
    const ids = [];
    for (const o of old) {
      const net = typeof o.getState_Net === 'function' ? o.getState_Net() : o.net;
      const layer = typeof o.getState_Layer === 'function' ? o.getState_Layer() : o.layer;
      if (CONFIG.pour.nets.includes(net) && CONFIG.pour.layers.includes(layer)) {
        const pid = typeof o.getState_PrimitiveId === 'function' ? o.getState_PrimitiveId() : o.primitiveId;
        if (pid) ids.push(pid);
      }
    }
    if (ids.length) {
      await eda.pcb_PrimitivePour.delete(ids);
      deletedPours = ids;
    }
  } catch (e) { CONFIG.notes.push('删除旧铺铜失败: ' + e.message); }
}

for (const net of CONFIG.pour.nets) {
  for (const layer of CONFIG.pour.layers) {
    const item = { net, layer, polygon: ['R', px, py, pw, ph], status: 'planned' };
    if (!CONFIG.dryRun) {
      try {
        const polygon = eda.pcb_MathPolygon.createPolygon(['R', px, py, pw, ph, 0, 0]);
        const pour = await eda.pcb_PrimitivePour.create(
          net, layer, polygon, CONFIG.pour.fillMethod, CONFIG.pour.preserveSilos,
          `${net}-L${layer}`, CONFIG.pour.priority, CONFIG.pour.lineWidth, false
        );
        item.status = 'created';
        item.primitiveId = pour && (pour.getState_PrimitiveId ? pour.getState_PrimitiveId() : pour.primitiveId);
      } catch (e) {
        item.status = 'failed';
        item.err = e.message;
      }
    }
    pours.push(item);
  }
}

// ---------- 2) 重建覆铜 ----------
let rebuild = null;
if (CONFIG.rebuild && !CONFIG.dryRun && pours.some(p => p.status === 'created')) {
  try {
    await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
    rebuild = { ok: true };
  } catch (e) {
    rebuild = { ok: false, err: e.message };
    CONFIG.notes.push('重建覆铜失败: ' + e.message);
  }
}

// ---------- 3) 板边缝合过孔 ----------
const stitch = { planned: [], created: [], skipped: 0 };
if (CONFIG.stitch.enable) {
  const st = CONFIG.stitch;
  const x0 = boardRect.minX + st.inset, x1 = boardRect.maxX - st.inset;
  const y0 = boardRect.minY + st.inset, y1 = boardRect.maxY - st.inset;
  const pts = [];
  // 上下边
  for (let x = x0; x <= x1 + 0.01; x += st.pitch) { pts.push({ x, y: y0 }); pts.push({ x, y: y1 }); }
  // 左右边（避开角点重复）
  for (let y = y0 + st.pitch; y <= y1 - st.pitch + 0.01; y += st.pitch) { pts.push({ x: x0, y }); pts.push({ x: x1, y }); }

  const minGap = st.clearance + st.dia / 2;
  for (const pt of pts) {
    if (stitch.planned.length >= st.max) break;
    // 与焊盘太近 → 跳过
    let clash = false;
    for (const p of pads) {
      if (Math.hypot(p.x - pt.x, p.y - pt.y) < minGap) { clash = true; break; }
    }
    if (!clash) {
      for (const v of existingVias) {
        if (Math.hypot(v.x - pt.x, v.y - pt.y) < minGap + v.d / 2) { clash = true; break; }
      }
    }
    if (clash) { stitch.skipped++; continue; }
    // 与已规划缝合孔太近 → 跳过
    if (stitch.planned.some(q => Math.hypot(q.x - pt.x, q.y - pt.y) < st.pitch * 0.6)) { stitch.skipped++; continue; }
    const item = { x: Math.round(pt.x), y: Math.round(pt.y), net: st.net, status: 'planned' };
    if (!CONFIG.dryRun) {
      try {
        const viaType = (typeof EPCB_PrimitiveViaType !== 'undefined') ? EPCB_PrimitiveViaType.SUTURE : 2;
        const via = await eda.pcb_PrimitiveVia.create(st.net, item.x, item.y, st.hole, st.dia, viaType, null, null, false);
        item.status = 'created';
        item.primitiveId = via && (via.getState_PrimitiveId ? via.getState_PrimitiveId() : via.primitiveId);
        stitch.created.push(item);
      } catch (e) {
        item.status = 'failed';
        item.err = e.message;
      }
    }
    stitch.planned.push(item);
  }
}

return {
  dryRun: CONFIG.dryRun,
  boardRect,
  pours,
  deletedPours,
  rebuild,
  stitch: { planned: stitch.planned.length, created: stitch.created.length, skipped: stitch.skipped, items: stitch.planned },
  notes: CONFIG.notes,
  next: '跑 board-snapshot.js + score-board.py 看 DRC 与走线变化；铺铜后检查孤岛/热焊盘连接',
};
