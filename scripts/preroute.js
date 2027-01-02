// preroute.js —— 布线策略库①：关键网络先预布（电源主干/差分对/晶振），再让自动布线用 KEEP 模式布其余网络。
// 用法：本文件为「函数体」格式（invoke --code-file 会包进 async function run(){...}）。
// 调用前改下面 CONFIG；返回 { prerouted, skipped, negotiation, autoRoute, ... }。
// 路径算法：10mil 栅格 + A*（8 方向、45°），避开其它网络焊盘/走线/过孔 **以及已规划的预布段**；拐点化简后写成走线。
// 多网顺序与协商避让（解决 A* 顺序敏感）：
//   - ordering: 'difficulty'（默认，按 焊盘数×跨度 从难到易先布）/ 'listed'（按 criticalNets 顺序）
//   - negotiation: 某网络被已布预布段挡住时，拆掉「优先级不高于自己且挡路」的已布网络 → 重布当前网 → 再重试被拆网络；
//     仍失败则恢复原状并记入 skipped（不会越改越乱）。轮次由 negotiationRounds / maxRipUps 控制。
// 关键 API：PCB_PrimitiveLine.create / startAutoRouting({existingPrimitiveMode: KEEP, engineConfig:{skipNets, keepExisting}})

const CONFIG = {
  mode: 'preroute+route',  // 'preroute-only' | 'preroute+route' | 'route-keep'
  criticalNets: 'auto',    // 'auto' = 电源主干(不含GND) + 差分对 + 晶振；或显式 ['VBUS','BAT+']
  maxPreNets: 6,           // 最多预布几个网络，避免预布太多反而挡住自动布线
  widths: { power: 20, gnd: 24, diff: 8, xtal: 10 },
  diffGap: 8,              // 差分对边缘间距（mil）
  clearance: 8,            // 预布线与其它网络焊盘/走线的最小间隙（mil）
  edgeMargin: 15,          // 预布线距板边（mil）
  grid: 10,                // 寻路栅格（mil），越小越精细也越慢
  maxGridCells: 200000,    // 栅格上限，超出自动加大 pitch
  ordering: 'difficulty',  // 'difficulty' = 焊盘数×跨度 从难到易；'listed' = 按 criticalNets 顺序
  negotiation: true,       // 预布网被挡时拆线让路再重试（协商式避让）
  negotiationRounds: 3,    // 每轮协商最多重试的失败网络数
  maxRipUps: 2,            // 单个网络每轮最多拆几条挡路的已布预布线
  preferLayer: 1,          // 预布层：1=顶层，2=底层
  lockPreRouted: false,    // 预布后是否锁定（true 则自动布线不能改动这些线）
  allowRouteRemainder: true, // 预布后是否继续自动布线其余网络（KEEP 模式）
  skipPreNetsInRouter: true, // 引擎 skipNets 排除已预布网络
  optimization: 'ULTRA_FAST',
  dryRun: false,
  pollMs: 2000,
  timeoutMs: 180000,
};

// ---------- 几何工具 ----------
function snapV(v, g) { return Math.round(v / g) * g; }
function pointInRect(x, y, r) { return x >= r.minX && x <= r.maxX && y >= r.minY && y <= r.maxY; }
function segHitsRect(x1, y1, x2, y2, r) {
  const len = Math.hypot(x2 - x1, y2 - y1);
  const n = Math.max(1, Math.ceil(len / 2));
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    if (pointInRect(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, r)) return true;
  }
  return false;
}
function ptSegDist(px, py, x1, y1, x2, y2) {
  const dx = x2 - x1, dy = y2 - y1;
  const l2 = dx * dx + dy * dy;
  if (l2 < 1e-9) return Math.hypot(px - x1, py - y1);
  let t = ((px - x1) * dx + (py - y1) * dy) / l2;
  t = Math.max(0, Math.min(1, t));
  return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
}
function segSegDist(a, b) {
  const len = Math.hypot(a.x2 - a.x1, a.y2 - a.y1);
  const n = Math.max(1, Math.ceil(len / 2));
  let best = Infinity;
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    const d = ptSegDist(a.x1 + (a.x2 - a.x1) * t, a.y1 + (a.y2 - a.y1) * t, b.x1, b.y1, b.x2, b.y2);
    if (d < best) best = d;
  }
  return best;
}
function pathLen(pts) {
  let L = 0;
  for (let i = 0; i < pts.length - 1; i++) L += Math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y);
  return L;
}

// ---------- 读板子状态 ----------
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const pads = [];
for (const c of comps) {
  let ps = [];
  try { ps = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.primitiveId)) || []; } catch (e) {}
  for (const p of ps) pads.push({
    designator: c.designator, padNumber: p.padNumber, net: p.net || '',
    x: p.x, y: p.y, w: 0, h: 0, layer: p.layer,
  });
}
// 焊盘尺寸补全（器件焊盘无宽高，从 pcb_PrimitivePad 形状数组按坐标匹配）
try {
  const sizeMap = {};
  for (const p of ((await eda.pcb_PrimitivePad.getAll()) || [])) {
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
  for (const p of pads) {
    const s = sizeMap[Math.round(p.x * 10) + ',' + Math.round(p.y * 10)];
    if (s) { p.w = s.w; p.h = s.h; }
  }
} catch (e) {}
for (const p of pads) { if (!p.w) { p.w = 10; p.h = p.h || 10; } }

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

// 板框
let boardRect = null;
try {
  for (const pl of ((await eda.pcb_PrimitivePolyline.getAll()) || [])) {
    const poly = pl.polygon && pl.polygon.polygon;
    if (Array.isArray(poly) && poly[0] === 'R' && poly.length >= 5) {
      boardRect = pickBoardRect(poly, pads);
      if (boardRect) break;
    }
  }
} catch (e) {}

// 现有走线 / 过孔（作为障碍物）
const tracks = [];
try {
  for (const l of ((await eda.pcb_PrimitiveLine.getAll()) || [])) {
    const x1 = l.x1 !== undefined ? l.x1 : l.startX, y1 = l.y1 !== undefined ? l.y1 : l.startY;
    const x2 = l.x2 !== undefined ? l.x2 : l.endX, y2 = l.y2 !== undefined ? l.y2 : l.endY;
    if ([x1, y1, x2, y2].every(v => typeof v === 'number')) {
      tracks.push({ x1, y1, x2, y2, width: l.width || 10, net: l.net || '', layer: l.layer || 1 });
    }
  }
} catch (e) {}
const vias = [];
try {
  for (const v of ((await eda.pcb_PrimitiveVia.getAll()) || [])) {
    if (typeof v.x === 'number') vias.push({ x: v.x, y: v.y, d: v.d || v.diameter || 20, net: v.net || '' });
  }
} catch (e) {}

// ---------- 网络分类 ----------
const nets = Array.from(new Set(pads.map(p => p.net).filter(Boolean)));
const isGnd = n => /^(GND|VSS|VEE|AGND|DGND|PGND)$/i.test(n || '');
const isPower = n => {
  const u = (n || '').toUpperCase();
  if (!u || isGnd(u)) return false;
  return /(VBUS|VCC|VDD|VIN|VOUT|BAT|PWR|3V3|5V|VREF)/.test(u) || u.charAt(0) === '+';
};
const isXtal = n => /(XTAL|OSC|XIN|XOUT|CLK)/i.test(n || '');
function findDiffPairs() {
  const pairs = [], used = new Set();
  for (const n of nets) {
    if (used.has(n)) continue;
    const base = n.replace(/[_\-]?[PN]$/i, '').replace(/[_\-]?[+\-]$/, '');
    for (const m of nets) {
      if (m === n || used.has(m)) continue;
      const mBase = m.replace(/[_\-]?[PN]$/i, '').replace(/[_\-]?[+\-]$/, '');
      if (mBase === base && base !== n && base !== m) { pairs.push([n, m]); used.add(n); used.add(m); break; }
    }
  }
  return pairs;
}
const diffPairs = findDiffPairs();

let critical = [];
const skipped = [];
if (Array.isArray(CONFIG.criticalNets)) {
  critical = CONFIG.criticalNets.filter(n => nets.includes(n));
} else if (CONFIG.criticalNets === 'auto') {
  critical = [...nets.filter(n => isPower(n)).sort(), ...nets.filter(n => isXtal(n))];
}

// ---------- 障碍物与栅格 ----------
function obstaclesFor(net, width, extraIgnoreNets) {
  const ignore = new Set([net, ...(extraIgnoreNets || [])]);
  const clear = CONFIG.clearance + width / 2;
  const rects = [], segs = [], circles = [];
  for (const p of pads) {
    if (ignore.has(p.net)) continue;
    rects.push({
      minX: p.x - p.w / 2 - clear, maxX: p.x + p.w / 2 + clear,
      minY: p.y - p.h / 2 - clear, maxY: p.y + p.h / 2 + clear,
    });
  }
  for (const t of tracks) {
    if (ignore.has(t.net)) continue;
    segs.push({ x1: t.x1, y1: t.y1, x2: t.x2, y2: t.y2, minDist: CONFIG.clearance + width / 2 + (t.width || 10) / 2 });
  }
  for (const v of vias) {
    if (ignore.has(v.net)) continue;
    circles.push({ x: v.x, y: v.y, r: CONFIG.clearance + width / 2 + v.d / 2 });
  }
  // 已规划的预布段也是障碍（其它网络）：后布网络必须绕开先布网络
  if (typeof plannedSegments !== 'undefined') {
    for (const t of plannedSegments) {
      if (ignore.has(t.net)) continue;
      segs.push({ x1: t.x1, y1: t.y1, x2: t.x2, y2: t.y2, minDist: CONFIG.clearance + width / 2 + (t.width || 10) / 2 });
    }
  }
  return { rects, segs, circles };
}
function segClear(x1, y1, x2, y2, obs) {
  if (boardRect) {
    const m = CONFIG.edgeMargin;
    const lim = { minX: boardRect.minX + m, maxX: boardRect.maxX - m, minY: boardRect.minY + m, maxY: boardRect.maxY - m };
    if (!pointInRect(x1, y1, lim) || !pointInRect(x2, y2, lim)) return false;
  }
  for (const r of obs.rects) if (segHitsRect(x1, y1, x2, y2, r)) return false;
  for (const s of obs.segs) if (segSegDist({ x1, y1, x2, y2 }, s) < s.minDist) return false;
  for (const c of obs.circles) if (ptSegDist(c.x, c.y, x1, y1, x2, y2) < c.r) return false;
  return true;
}
function pathClear(pts, obs) {
  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i], b = pts[i + 1];
    if (Math.hypot(b.x - a.x, b.y - a.y) < 0.01) continue;
    if (!segClear(a.x, a.y, b.x, b.y, obs)) return false;
  }
  return true;
}

// 构建寻路栅格：cell 标记为 1 = 被障碍占据
function buildGrid(obs) {
  let minX, minY, maxX, maxY;
  if (boardRect) {
    const m = CONFIG.edgeMargin;
    minX = boardRect.minX + m; minY = boardRect.minY + m;
    maxX = boardRect.maxX - m; maxY = boardRect.maxY - m;
  } else {
    minX = Math.min(...pads.map(p => p.x)) - 100; maxX = Math.max(...pads.map(p => p.x)) + 100;
    minY = Math.min(...pads.map(p => p.y)) - 100; maxY = Math.max(...pads.map(p => p.y)) + 100;
  }
  let pitch = CONFIG.grid;
  while (((maxX - minX) / pitch + 1) * ((maxY - minY) / pitch + 1) > CONFIG.maxGridCells) pitch *= 2;
  const nx = Math.floor((maxX - minX) / pitch) + 1;
  const ny = Math.floor((maxY - minY) / pitch) + 1;
  const blocked = new Uint8Array(nx * ny);
  const cellOf = (x, y) => ({
    ix: Math.max(0, Math.min(nx - 1, Math.round((x - minX) / pitch))),
    iy: Math.max(0, Math.min(ny - 1, Math.round((y - minY) / pitch))),
  });
  const wx = ix => minX + ix * pitch, wy = iy => minY + iy * pitch;

  for (const r of obs.rects) {
    const ix0 = Math.max(0, Math.ceil((r.minX - minX) / pitch)), ix1 = Math.min(nx - 1, Math.floor((r.maxX - minX) / pitch));
    const iy0 = Math.max(0, Math.ceil((r.minY - minY) / pitch)), iy1 = Math.min(ny - 1, Math.floor((r.maxY - minY) / pitch));
    for (let iy = iy0; iy <= iy1; iy++) for (let ix = ix0; ix <= ix1; ix++) blocked[iy * nx + ix] = 1;
  }
  for (const s of obs.segs) {
    const ix0 = Math.max(0, Math.floor((Math.min(s.x1, s.x2) - s.minDist - minX) / pitch));
    const ix1 = Math.min(nx - 1, Math.ceil((Math.max(s.x1, s.x2) + s.minDist - minX) / pitch));
    const iy0 = Math.max(0, Math.floor((Math.min(s.y1, s.y2) - s.minDist - minY) / pitch));
    const iy1 = Math.min(ny - 1, Math.ceil((Math.max(s.y1, s.y2) + s.minDist - minY) / pitch));
    for (let iy = iy0; iy <= iy1; iy++) for (let ix = ix0; ix <= ix1; ix++) {
      if (ptSegDist(wx(ix), wy(iy), s.x1, s.y1, s.x2, s.y2) < s.minDist) blocked[iy * nx + ix] = 1;
    }
  }
  for (const c of obs.circles) {
    const ix0 = Math.max(0, Math.floor((c.x - c.r - minX) / pitch)), ix1 = Math.min(nx - 1, Math.ceil((c.x + c.r - minX) / pitch));
    const iy0 = Math.max(0, Math.floor((c.y - c.r - minY) / pitch)), iy1 = Math.min(ny - 1, Math.ceil((c.y + c.r - minY) / pitch));
    for (let iy = iy0; iy <= iy1; iy++) for (let ix = ix0; ix <= ix1; ix++) {
      if (Math.hypot(wx(ix) - c.x, wy(iy) - c.y) < c.r) blocked[iy * nx + ix] = 1;
    }
  }
  return { nx, ny, pitch, blocked, minX, minY, cellOf, wx, wy };
}

// 最小堆（A* 开放表）
function MinHeap() {
  const a = [];
  return {
    push(item, pri) {
      a.push({ item, pri });
      let i = a.length - 1;
      while (i > 0) {
        const p = (i - 1) >> 1;
        if (a[p].pri <= a[i].pri) break;
        [a[p], a[i]] = [a[i], a[p]]; i = p;
      }
    },
    pop() {
      if (!a.length) return null;
      const top = a[0], last = a.pop();
      if (a.length) {
        a[0] = last;
        let i = 0;
        for (;;) {
          let l = 2 * i + 1, r = l + 1, m = i;
          if (l < a.length && a[l].pri < a[m].pri) m = l;
          if (r < a.length && a[r].pri < a[m].pri) m = r;
          if (m === i) break;
          [a[m], a[i]] = [a[i], a[m]]; i = m;
        }
      }
      return top;
    },
    get size() { return a.length; },
  };
}

// 在 start 附近找最近的可通行栅格（细间距连接器焊盘周围可能全被邻脚挡）
function nearestFree(g, ix, iy) {
  for (let r = 0; r <= 6; r++) {
    let best = null;
    for (let dy = -r; dy <= r; dy++) for (let dx = -r; dx <= r; dx++) {
      if (Math.max(Math.abs(dx), Math.abs(dy)) !== r) continue;
      const x = ix + dx, y = iy + dy;
      if (x < 0 || y < 0 || x >= g.nx || y >= g.ny) continue;
      if (g.blocked[y * g.nx + x]) continue;
      const d = dx * dx + dy * dy;
      if (!best || d < best.d) best = { ix: x, iy: y, d };
    }
    if (best) return best;
  }
  return null;
}

// A*（8 方向；对角移动要求两侧正交格都空闲，避免穿角）
function aStar(g, sx, sy, gx, gy) {
  const { nx, ny, blocked } = g;
  if (blocked[sy * nx + sx] || blocked[gy * nx + gx]) return null;
  const N = nx * ny;
  const gScore = new Float64Array(N).fill(Infinity);
  const came = new Int32Array(N).fill(-1);
  const heap = MinHeap();
  const h = (x, y) => {
    const dx = Math.abs(x - gx), dy = Math.abs(y - gy);
    return (dx + dy) + (1.414 - 2) * Math.min(dx, dy);
  };
  const start = sy * nx + sx, goal = gy * nx + gx;
  gScore[start] = 0;
  heap.push(start, h(sx, sy));
  const dirs = [[1, 0, 1], [-1, 0, 1], [0, 1, 1], [0, -1, 1], [1, 1, 1.414], [1, -1, 1.414], [-1, 1, 1.414], [-1, -1, 1.414]];
  while (heap.size) {
    const cur = heap.pop().item;
    if (cur === goal) break;
    const cx = cur % nx, cy = (cur / nx) | 0;
    for (const [dx, dy, cost] of dirs) {
      const x = cx + dx, y = cy + dy;
      if (x < 0 || y < 0 || x >= nx || y >= ny) continue;
      const ni = y * nx + x;
      if (blocked[ni]) continue;
      if (dx && dy && (blocked[cy * nx + x] || blocked[y * nx + cx])) continue; // 不穿角
      const ng = gScore[cur] + cost;
      if (ng < gScore[ni]) {
        gScore[ni] = ng;
        came[ni] = cur;
        heap.push(ni, ng + h(x, y));
      }
    }
  }
  if (came[goal] === -1 && goal !== start) return null;
  const cells = [];
  let cur = goal;
  let guard = 0;
  while (cur !== -1 && guard++ < N) {
    cells.push({ ix: cur % nx, iy: (cur / nx) | 0 });
    if (cur === start) break;
    cur = came[cur];
  }
  cells.reverse();
  return cells;
}

// 化简折线：去掉共线中间点（保留方向变化处）
function simplify(pts) {
  if (pts.length <= 2) return pts;
  const out = [pts[0]];
  for (let i = 1; i < pts.length - 1; i++) {
    const a = out[out.length - 1], b = pts[i], c = pts[i + 1];
    const cross = (b.x - a.x) * (c.y - b.y) - (b.y - a.y) * (c.x - b.x);
    const dot = (b.x - a.x) * (c.x - b.x) + (b.y - a.y) * (c.y - b.y);
    if (Math.abs(cross) < 1e-6 && dot > 0) continue; // 同向共线 → 合并
    out.push(b);
  }
  out.push(pts[pts.length - 1]);
  return out;
}

// 两焊盘之间用 A* 找路径：返回 [{x,y}...] 或 null
function routePair(a, b, obs, g) {
  const s0 = g.cellOf(a.x, a.y), t0 = g.cellOf(b.x, b.y);
  const s = nearestFree(g, s0.ix, s0.iy);
  const t = nearestFree(g, t0.ix, t0.iy);
  if (!s || !t) return null;
  // 起终点短桩：焊盘中心 → 栅格点，必须不碰障碍
  if (!segClear(a.x, a.y, g.wx(s.ix), g.wy(s.iy), obs)) return null;
  if (!segClear(b.x, b.y, g.wx(t.ix), g.wy(t.iy), obs)) return null;
  const cells = aStar(g, s.ix, s.iy, t.ix, t.iy);
  if (!cells) return null;
  const pts = [{ x: a.x, y: a.y }];
  for (const c of cells) pts.push({ x: g.wx(c.ix), y: g.wy(c.iy) });
  pts.push({ x: b.x, y: b.y });
  const simp = simplify(pts);
  return pathClear(simp, obs) ? simp : null;
}

// 单网络 MST 连接（最近邻 + 回连），返回要布的焊盘对列表
function mstPairs(netPads) {
  const pairs = [];
  if (netPads.length < 2) return pairs;
  const used = [netPads[0]];
  const rest = netPads.slice(1);
  while (rest.length) {
    let best = null;
    for (const a of used) {
      for (let i = 0; i < rest.length; i++) {
        const b = rest[i];
        const d = Math.hypot(a.x - b.x, a.y - b.y);
        if (!best || d < best.d) best = { d, a, i };
      }
    }
    const b = rest.splice(best.i, 1)[0];
    pairs.push([best.a, b]);
    used.push(b);
  }
  return pairs;
}

// ---------- 预布（顺序 + 协商避让） ----------
const prerouted = [], created = [];
const plannedSegments = [];
const layerId = CONFIG.preferLayer;
const preNets = [];
const routes = {};          // net -> { net, segs, width, layer, kind, rank, priority }
const ripLog = [];
let routeSeq = 0;

function netPadsOf(net) { return pads.filter(p => p.net === net); }
function netSpan(net) {
  const ps = netPadsOf(net);
  if (ps.length < 2) return 0;
  const xs = ps.map(p => p.x), ys = ps.map(p => p.y);
  return (Math.max(...xs) - Math.min(...xs)) + (Math.max(...ys) - Math.min(...ys));
}
function netDifficulty(net) { return netPadsOf(net).length * Math.max(1, netSpan(net)); }
function netCoarseRect(net, margin) {
  const ps = netPadsOf(net);
  if (!ps.length) return null;
  const xs = ps.map(p => p.x), ys = ps.map(p => p.y);
  const m = margin || 120;
  return { minX: Math.min(...xs) - m, maxX: Math.max(...xs) + m, minY: Math.min(...ys) - m, maxY: Math.max(...ys) + m };
}

function commitRoute(item, segs) {
  for (const s of segs) plannedSegments.push(s);
  routes[item.net] = { net: item.net, segs, width: item.width, layer: item.layer, kind: item.kind, rank: item.rank || 0, priority: item.priority || 0, seq: ++routeSeq };
  if (!preNets.includes(item.net)) preNets.push(item.net);
}
function removeRoute(net) {
  const r = routes[net];
  if (!r) return null;
  for (let i = plannedSegments.length - 1; i >= 0; i--) {
    if (plannedSegments[i].net === net) plannedSegments.splice(i, 1);
  }
  delete routes[net];
  const ix = preNets.indexOf(net);
  if (ix >= 0) preNets.splice(ix, 1);
  return r;
}
function restoreRoute(r) {
  for (const s of r.segs) plannedSegments.push(s);
  routes[r.net] = r;
  if (!preNets.includes(r.net)) preNets.push(r.net);
}

function planNet(net, width, layer, ignoreNets) {
  const netPads = netPadsOf(net);
  if (netPads.length < 2) return { error: '少于 2 个焊盘' };
  const obs = obstaclesFor(net, width, ignoreNets);
  const g = buildGrid(obs);
  const pairs = mstPairs(netPads);
  const segs = [];
  for (const [a, b] of pairs) {
    const path = routePair(a, b, obs, g);
    if (!path) {
      return { error: `焊盘 ${a.designator}.${a.padNumber}→${b.designator}.${b.padNumber} 无可行路径` };
    }
    for (let i = 0; i < path.length - 1; i++) {
      const p0 = path[i], p1 = path[i + 1];
      if (Math.hypot(p1.x - p0.x, p1.y - p0.y) < 0.01) continue;
      segs.push({ net, layer, x1: snapV(p0.x, CONFIG.grid), y1: snapV(p0.y, CONFIG.grid), x2: snapV(p1.x, CONFIG.grid), y2: snapV(p1.y, CONFIG.grid), width });
    }
  }
  return { segs };
}

// 单端网络预布：成功返回 true；被挡时按协商策略拆低优先级的挡路网络再重试
const skipReasons = {};
function routeSingle(item) {
  const res = planNet(item.net, item.width, item.layer, []);
  if (res.segs) { commitRoute(item, res.segs); return true; }
  let reason = res.error || '无可行路径';
  if (CONFIG.negotiation) {
    const rect = netCoarseRect(item.net, 150);
    const cands = Object.keys(routes)
      .filter(n => routes[n].priority <= item.priority && routes[n].segs.some(sg => segHitsRect(sg.x1, sg.y1, sg.x2, sg.y2, rect)))
      .sort((a, b) => (routes[a].priority - routes[b].priority) || (routes[b].seq - routes[a].seq));
    const ripped = [];
    let okSegs = null;
    for (const n of cands) {
      if (ripped.length >= CONFIG.maxRipUps) break;
      ripped.push(removeRoute(n));
      const retry = planNet(item.net, item.width, item.layer, []);
      if (retry.segs) { okSegs = retry.segs; break; }
    }
    if (okSegs) {
      commitRoute(item, okSegs);
      const entry = { net: item.net, ripped: ripped.map(r => r.net), restored: [], failedAfter: [] };
      // 被拆网络按原优先级从高到低重试（只重试一次，不再递归拆线）
      const retryOrder = ripped.slice().sort((a, b) => (b.priority - a.priority) || (a.seq - b.seq));
      for (const r of retryOrder) {
        const rr = planNet(r.net, r.width, r.layer, []);
        if (rr.segs) {
          commitRoute({ net: r.net, width: r.width, layer: r.layer, kind: r.kind, rank: r.rank, priority: r.priority }, rr.segs);
          entry.restored.push(r.net);
        } else {
          entry.failedAfter.push(r.net);
          skipReasons[r.net] = '协商拆线后重布失败';
        }
      }
      ripLog.push(entry);
      return true;
    }
    // 未能让当前网络通过：恢复被拆的网络，当前网络交还自动布线
    for (const r of ripped) restoreRoute(r);
    if (ripped.length) reason += '（已尝试拆线 ' + ripped.map(r => r.net).join('/') + ' 仍未通过，已恢复）';
  }
  skipReasons[item.net] = reason;
  return false;
}

if (CONFIG.mode !== 'route-keep') {
  // 1) 差分对：P 先布，N 平移同形路径（保持平行）；也参与难度排序（整体最优先）
  const diffItems = [];
  for (const [pNet, nNet] of diffPairs) {
    const pPads = netPadsOf(pNet), nPads = netPadsOf(nNet);
    if (pPads.length !== 2 || nPads.length !== 2) {
      skipped.push({ net: `${pNet}/${nNet}`, reason: '差分对不是 2 焊盘，留给自动布线' });
      continue;
    }
    diffItems.push({ pair: [pNet, nNet], difficulty: netDifficulty(pNet) + netDifficulty(nNet) });
  }
  if (CONFIG.ordering !== 'listed') diffItems.sort((a, b) => b.difficulty - a.difficulty);
  for (const di of diffItems) {
    const [pNet, nNet] = di.pair;
    if (preNets.length >= CONFIG.maxPreNets) { skipped.push({ net: `${pNet}/${nNet}`, reason: '超过 maxPreNets' }); continue; }
    const pPads = netPadsOf(pNet), nPads = netPadsOf(nNet);
    const w = CONFIG.widths.diff;
    const obsP = obstaclesFor(pNet, w, [nNet]);
    const obsN = obstaclesFor(nNet, w, [pNet]);
    const pPath = routePair(pPads[0], pPads[1], obsP, buildGrid(obsP));
    if (!pPath) { skipped.push({ net: `${pNet}/${nNet}`, reason: 'P 网络无可行路径' }); continue; }
    const off = { x: nPads[0].x - pPads[0].x, y: nPads[0].y - pPads[0].y };
    const nPath = pPath.map(pt => ({ x: pt.x + off.x, y: pt.y + off.y }));
    if (!pathClear(nPath, obsN)) { skipped.push({ net: `${pNet}/${nNet}`, reason: 'N 平移路径碰撞，留给自动布线' }); continue; }
    const toSegs = (path, net) => {
      const out = [];
      for (let i = 0; i < path.length - 1; i++) {
        const a = path[i], b = path[i + 1];
        if (Math.hypot(b.x - a.x, b.y - a.y) < 0.01) continue;
        out.push({ net, layer: layerId, x1: snapV(a.x, CONFIG.grid), y1: snapV(a.y, CONFIG.grid), x2: snapV(b.x, CONFIG.grid), y2: snapV(b.y, CONFIG.grid), width: w });
      }
      return out;
    };
    const segsP = toSegs(pPath, pNet), segsN = toSegs(nPath, nNet);
    commitRoute({ net: pNet, width: w, layer: layerId, kind: 'diff', rank: netDifficulty(pNet), priority: 100 }, segsP);
    commitRoute({ net: nNet, width: w, layer: layerId, kind: 'diff', rank: netDifficulty(nNet), priority: 100 }, segsN);
    const lenP = Math.round(pathLen(pPath)), lenN = Math.round(pathLen(nPath));
    prerouted.push({ net: pNet, kind: 'diff', width: w, layer: layerId, segments: segsP.length, length: lenP, skewMil: Math.abs(lenP - lenN) });
    prerouted.push({ net: nNet, kind: 'diff', width: w, layer: layerId, segments: segsN.length, length: lenN, skewMil: Math.abs(lenP - lenN) });
  }

  // 2) 关键单端网络（电源主干 / 晶振）：按难度从难到易（或 listed 顺序）逐条预布
  let critItems = critical.filter(n => !preNets.includes(n)).map(net => {
    const isX = isXtal(net);
    return {
      net,
      width: isX ? CONFIG.widths.xtal : CONFIG.widths.power,
      kind: isX ? 'xtal' : 'power',
      layer: layerId,
      priority: isX ? 60 : 20,
      difficulty: netDifficulty(net),
    };
  });
  if (CONFIG.ordering !== 'listed') critItems.sort((a, b) => b.difficulty - a.difficulty || (b.priority - a.priority));

  // 协商轮次：每轮顺序布一遍，记录失败项；下一轮把失败项提到最前重试（最多 negotiationRounds 轮）
  const failedItems = [];
  let rounds = CONFIG.negotiation ? Math.max(1, Math.min(CONFIG.negotiationRounds || 1, 4)) : 1;
  let queue = critItems.slice();
  for (let round = 0; round < rounds; round++) {
    const nextFailed = [];
    for (const item of queue) {
      if (preNets.includes(item.net)) continue;
      if (preNets.length >= CONFIG.maxPreNets) { skipReasons[item.net] = '超过 maxPreNets'; continue; }
      if (!routeSingle(item)) nextFailed.push(item);
    }
    if (!nextFailed.length || !CONFIG.negotiation) { failedItems.push(...nextFailed); break; }
    if (round === rounds - 1) { failedItems.push(...nextFailed); break; }
    queue = nextFailed;  // 下一轮只重试失败的网络（它们已排在最前）
  }
  for (const item of critItems) {
    const r = routes[item.net];
    if (r) {
      prerouted.push({
        net: item.net, kind: item.kind, width: item.width, layer: item.layer,
        segments: r.segs.length,
        length: Math.round(r.segs.reduce((s, g2) => s + Math.hypot(g2.x2 - g2.x1, g2.y2 - g2.y1), 0)),
      });
    } else if (!skipped.some(x => x.net === item.net)) {
      // 已在协商拆线后失败或本轮失败的网络
      skipped.push({ net: item.net, reason: skipReasons[item.net] || '无可行路径' });
    }
  }
  // 被协商拆掉、重试仍失败的其它网络补记 skipped（上面循环只覆盖 critical 列表，这里兜底）
  for (const e of ripLog) {
    for (const n of (e.failedAfter || [])) {
      if (!skipped.some(x => x.net === n)) skipped.push({ net: n, reason: '协商拆线后重布失败' });
    }
  }
}

// ---------- 写回 EDA ----------
let createdCount = 0;
if (!CONFIG.dryRun && CONFIG.mode !== 'route-keep') {
  for (const s of plannedSegments) {
    try {
      const line = await eda.pcb_PrimitiveLine.create(s.net, s.layer, s.x1, s.y1, s.x2, s.y2, s.width, CONFIG.lockPreRouted);
      created.push({ net: s.net, ok: true, primitiveId: line && (line.getState_PrimitiveId ? line.getState_PrimitiveId() : line.primitiveId) });
      createdCount++;
    } catch (e) {
      created.push({ net: s.net, ok: false, err: e.message });
    }
  }
}

// ---------- 其余网络自动布线（KEEP 模式） ----------
let autoRoute = null;
if (CONFIG.allowRouteRemainder && (CONFIG.mode === 'preroute+route' || CONFIG.mode === 'route-keep') && !CONFIG.dryRun) {
  const layers = [{ id: 1, dir: 'H' }, { id: 2, dir: 'V' }];
  const powerNets = nets.filter(n => isPower(n));
  const gndNets = nets.filter(n => isGnd(n));
  const engineConfig = { layers, keepExisting: true };
  const classes = [];
  if (powerNets.length) classes.push({ name: 'PWR', nets: powerNets, width: CONFIG.widths.power, priority: 20 });
  if (gndNets.length) classes.push({ name: 'GND', nets: gndNets, width: CONFIG.widths.gnd, priority: 30 });
  if (classes.length) engineConfig.classes = classes;
  if (CONFIG.skipPreNetsInRouter && preNets.length) engineConfig.skipNets = preNets;
  try {
    const job = await eda.pcb_Document.startAutoRouting({
      optimization: EPCB_AutoRoutingOptimization[CONFIG.optimization] !== undefined
        ? EPCB_AutoRoutingOptimization[CONFIG.optimization] : EPCB_AutoRoutingOptimization.ULTRA_FAST,
      existingPrimitiveMode: EPCB_AutoRoutingExistingPrimitiveMode.KEEP,
      engineConfig,
    });
    const jobId = typeof job === 'string' ? job : (job && (job.jobId || job.id));
    let status = null;
    const t0 = Date.now();
    while (jobId && Date.now() - t0 < CONFIG.timeoutMs) {
      status = await eda.pcb_Document.getAutoJobStatus(jobId);
      const st = status && (status.state || status.status);
      if (st === 'completed' || st === 'failed' || st === 'canceled') break;
      await new Promise(r => setTimeout(r, CONFIG.pollMs));
    }
    let log = null;
    try { log = await eda.pcb_Document.getAutoJobLog(jobId); } catch (e) { log = { err: e.message }; }
    let summary = null;
    if (log && Array.isArray(log.logs)) {
      const lines = log.logs.map(l => l.message || '');
      summary = {
        resultLine: lines.find(m => m.includes('segs') || m.includes('violations')) || null,
        finalLine: lines.find(m => m.includes('已写回')) || null,
        errLine: lines.find(m => /error|FAILED/i.test(m)) || null,
      };
    }
    autoRoute = { jobId, state: status && (status.state || status.status), summary };
  } catch (e) {
    autoRoute = { error: e.message };
  }
}

return {
  mode: CONFIG.mode,
  dryRun: CONFIG.dryRun,
  preRoutedNets: preNets,
  prerouted,
  ordered: preNets.slice(),
  negotiation: { enabled: !!CONFIG.negotiation, rounds: CONFIG.negotiationRounds, ripUps: ripLog },
  skipped,
  segmentsPlanned: plannedSegments.length,
  createdCount,
  createdErrors: created.filter(c => !c.ok),
  autoRoute,
  note: '预布后务必跑 board-snapshot.js + score-board.py + DRC 复核；若违规增加，回滚并改用 route-keep 或让自动布线全权处理',
};
