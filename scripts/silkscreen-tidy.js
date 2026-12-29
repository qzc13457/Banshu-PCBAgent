// silkscreen-tidy.js —— 布线策略库③：丝印位号整理（把压焊盘的位号挪到器件外框外侧）。
// 用法：本文件为「函数体」格式（invoke --code-file 会包进 async function run(){...}）。
// 调用前改下面 CONFIG；返回 { checked, bad, moved, results }。
// 关键 API：PCB_PrimitiveString.getAll / modify；位号文本按 text === 器件位号 匹配。

const CONFIG = {
  layers: [3, 4],       // 顶层丝印=3，底层丝印=4
  padMargin: 3,         // 文本与焊盘最小间隙（mil）
  compMargin: 10,       // 文本距器件焊盘包围盒的偏移（mil）
  boardEdge: 10,        // 距板边最小距离（mil）
  maxMoves: 100,
  dryRun: false,
};

// ---------- 读器件 / 焊盘 ----------
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const compByDes = {};
for (const c of comps) compByDes[c.designator] = c;

const padsByDes = {};
for (const c of comps) {
  let ps = [];
  try { ps = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.primitiveId)) || []; } catch (e) {}
  padsByDes[c.designator] = ps;
}
// 焊盘尺寸补全（器件焊盘无宽高，从 pcb_PrimitivePad 形状数组按坐标匹配；缺省 12x14mil）
const sizeMap = {};
try {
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
} catch (e) {}
const allPads = [];
for (const c of comps) {
  for (const p of (padsByDes[c.designator] || [])) {
    const s = sizeMap[Math.round(p.x * 10) + ',' + Math.round(p.y * 10)];
    allPads.push({ x: p.x, y: p.y, w: s ? s.w : 12, h: s ? s.h : 14, net: p.net || '' });
  }
}
if (!allPads.length) {
  return { error: '没有读到任何焊盘', checked: 0, bad: 0, moved: 0, results: [] };
}

// 板框
let boardRect = null;
try {
  for (const pl of ((await eda.pcb_PrimitivePolyline.getAll()) || [])) {
    const poly = pl.polygon && pl.polygon.polygon;
    if (Array.isArray(poly) && poly[0] === 'R' && poly.length >= 5) {
      boardRect = { minX: poly[1], minY: poly[2] - poly[4], maxX: poly[1] + poly[3], maxY: poly[2] };
      break;
    }
  }
} catch (e) {}

function bboxOfDes(des) {
  const ps = padsByDes[des] || [];
  if (!ps.length) {
    const c = compByDes[des];
    return { minX: c.x - 20, maxX: c.x + 20, minY: c.y - 20, maxY: c.y + 20 };
  }
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const p of ps) {
    const pp = allPads.find(q => q.x === p.x && q.y === p.y) || { w: 12, h: 14 };
    minX = Math.min(minX, p.x - pp.w / 2); maxX = Math.max(maxX, p.x + pp.w / 2);
    minY = Math.min(minY, p.y - pp.h / 2); maxY = Math.max(maxY, p.y + pp.h / 2);
  }
  return { minX, minY, maxX, maxY };
}
function rectsOverlap(a, b) {
  return a.minX < b.maxX && a.maxX > b.minX && a.minY < b.maxY && a.maxY > b.minY;
}
const padRects = allPads.map(p => ({
  minX: p.x - p.w / 2 - CONFIG.padMargin, maxX: p.x + p.w / 2 + CONFIG.padMargin,
  minY: p.y - p.h / 2 - CONFIG.padMargin, maxY: p.y + p.h / 2 + CONFIG.padMargin,
}));
function textRect(cx, cy, w, h) { return { minX: cx - w / 2, maxX: cx + w / 2, minY: cy - h / 2, maxY: cy + h / 2 }; }
function hitsAnyPad(r) { for (const pr of padRects) if (rectsOverlap(r, pr)) return true; return false; }
function inBoard(r) {
  if (!boardRect) return true;
  const m = CONFIG.boardEdge;
  return r.minX >= boardRect.minX + m && r.maxX <= boardRect.maxX - m &&
         r.minY >= boardRect.minY + m && r.maxY <= boardRect.maxY - m;
}

// ---------- 读丝印字符串 ----------
const strings = [];
try {
  for (const s of ((await eda.pcb_PrimitiveString.getAll()) || [])) {
    const g = (fn, alt) => (typeof s[fn] === 'function' ? s[fn]() : s[alt]);
    strings.push({
      ref: s,
      pid: g('getState_PrimitiveId', 'primitiveId'),
      text: g('getState_Text', 'text') || '',
      x: g('getState_X', 'x'), y: g('getState_Y', 'y'),
      fontSize: g('getState_FontSize', 'fontSize') || 30,
      layer: g('getState_Layer', 'layer'),
    });
  }
} catch (e) {
  return { error: '读取丝印字符串失败: ' + e.message, checked: 0, bad: 0, moved: 0, results: [] };
}

const results = [];
let checked = 0, bad = 0, moved = 0;

for (const s of strings) {
  const text = String(s.text).trim();
  const des = Object.keys(compByDes).find(d => d === text);
  if (!des) continue;
  if (CONFIG.layers.length && s.layer !== undefined && !CONFIG.layers.includes(s.layer)) continue;
  if (typeof s.x !== 'number' || typeof s.y !== 'number') continue;
  checked++;

  const fs = s.fontSize || 30;
  const tw = Math.max(fs * 0.62 * Math.max(1, text.length), fs * 0.7);
  const th = fs * 1.05;
  const curRect = textRect(s.x, s.y, tw, th);
  const anchorInPad = padRects.some(pr => s.x >= pr.minX && s.x <= pr.maxX && s.y >= pr.minY && s.y <= pr.maxY);
  if (!anchorInPad && !hitsAnyPad(curRect)) continue; // 不压焊盘，跳过
  bad++;

  if (moved >= CONFIG.maxMoves) {
    results.push({ designator: des, status: 'max-moves-reached' });
    continue;
  }
  const bb = bboxOfDes(des);
  const cx = (bb.minX + bb.maxX) / 2, cy = (bb.minY + bb.maxY) / 2;
  const gm = CONFIG.compMargin;
  const cands = [
    { name: 'above', x: cx, y: bb.maxY + gm + th / 2 },
    { name: 'below', x: cx, y: bb.minY - gm - th / 2 },
    { name: 'left', x: bb.minX - gm - tw / 2, y: cy },
    { name: 'right', x: bb.maxX + gm + tw / 2, y: cy },
    { name: 'above-left', x: bb.minX + tw / 2, y: bb.maxY + gm + th / 2 },
    { name: 'above-right', x: bb.maxX - tw / 2, y: bb.maxY + gm + th / 2 },
  ];
  let chosen = null;
  for (const c of cands) {
    const r = textRect(c.x, c.y, tw, th);
    if (!hitsAnyPad(r) && inBoard(r)) { chosen = c; break; }
  }
  if (!chosen) {
    results.push({ designator: des, status: 'no-fit', from: { x: s.x, y: s.y } });
    continue;
  }
  const item = { designator: des, status: 'moved', from: { x: s.x, y: s.y }, to: { x: Math.round(chosen.x), y: Math.round(chosen.y) }, place: chosen.name };
  if (!CONFIG.dryRun) {
    try {
      await eda.pcb_PrimitiveString.modify(s.pid, { x: item.to.x, y: item.to.y });
      item.applied = true;
      moved++;
    } catch (e) {
      item.status = 'failed';
      item.err = e.message;
    }
  } else {
    moved++;
  }
  results.push(item);
}

return { checked, bad, moved, dryRun: CONFIG.dryRun, results };
