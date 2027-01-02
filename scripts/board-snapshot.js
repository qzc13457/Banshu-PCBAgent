// board-snapshot.js —— 板子体检：把当前 PCB 的完整几何与电气状态导出为 JSON。
// 用法：本文件为「函数体」格式（invoke --code-file 会包进 async function run(){...}）。
// 产出：供 score-board.py 消费的 board.json 快照。
// 设计原则：只读、不修改任何对象；每个数据源独立 try/catch，单源失败不影响其它源。

const S = {}; // snapshot

// 0) 工程与文档元信息
try {
  const info = await eda.dmt_Project.getCurrentProjectInfo();
  S.project = { uuid: info.uuid, name: info.name };
} catch (e) { S.projectErr = e.message; }

// 1) 层信息（信号层、板框层）
try {
  const layers = await eda.pcb_Layer.getAllLayers();
  S.layers = {
    signal: (layers || []).filter(l => l.type === 'SIGNAL' && l.layerStatus === 1)
      .map(l => ({ id: l.id, name: l.name })),
    outline: (layers || []).filter(l => l.name && /outline|board/i.test(l.name))
      .map(l => ({ id: l.id, name: l.name })),
  };
} catch (e) { S.layerErr = e.message; }

// 2) 器件（含锁定状态、封装、位号、位置、旋转）
try {
  const comps = await eda.pcb_PrimitiveComponent.getAll();
  S.components = (comps || []).map(c => ({
    designator: c.designator,
    primitiveId: c.primitiveId,
    x: c.x, y: c.y, rotation: c.rotation,
    primitiveLock: !!c.primitiveLock,
    footprint: c.footprint && c.footprint.name,
  }));
  S.componentCount = (comps || []).length;
} catch (e) { S.compErr = e.message; }

// 3) 引脚（焊盘）：网络、位置、尺寸、形状、层 —— 用于去耦距离 / 飞线 / 网络归属
// 注意：器件焊盘对象没有宽高（p.width 常为 0/undefined），需从 pcb_PrimitivePad.getAll()
// 的 getState_Pad() 形状数组（['RECT',w,h,r] 或 ['ELLIPSE'|'OBLONG'|'NGON',w,h]）按坐标匹配。
let padSizeMap = {};
try {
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
    if (w > 0) padSizeMap[Math.round(p.x * 10) + ',' + Math.round(p.y * 10)] = { w, h };
  }
} catch (e) { /* 尺寸补全失败不阻断，w/h 退回 0 */ }

try {
  const comps = await eda.pcb_PrimitiveComponent.getAll();
  S.pads = [];
  for (const c of (comps || [])) {
    try {
      const ps = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.primitiveId);
      for (const p of (ps || [])) {
        const sz = padSizeMap[Math.round(p.x * 10) + ',' + Math.round(p.y * 10)];
        S.pads.push({
          designator: c.designator,
          primitiveId: c.primitiveId,
          padNumber: p.padNumber, net: p.net,
          x: p.x, y: p.y,
          w: (p.width > 0 ? p.width : (sz ? sz.w : 0)),
          h: (p.height > 0 ? p.height : (sz ? sz.h : 0)),
          shape: p.shape, layer: p.layer,
        });
      }
    } catch (e) { /* 单个器件取引脚失败不阻断 */ }
  }
} catch (e) { S.padErr = e.message; }

// 4) 走线（布线引擎产出的 track，优先；无 track 则退回 line）
// 注意：字段名可能是 x1/y1/x2/y2，也可能是 startX/startY/endX/endY，都要兼容。
function trackToXY(t) {
  const x1 = t.x1 !== undefined ? t.x1 : t.startX;
  const y1 = t.y1 !== undefined ? t.y1 : t.startY;
  const x2 = t.x2 !== undefined ? t.x2 : t.endX;
  const y2 = t.y2 !== undefined ? t.y2 : t.endY;
  return { x1, y1, x2, y2 };
}
try {
  let tracks = [];
  if (eda.pcb_PrimitiveTrack && eda.pcb_PrimitiveTrack.getAll) {
    const t = await eda.pcb_PrimitiveTrack.getAll();
    tracks = (t || []).map(l => {
      const xy = trackToXY(l);
      return { kind: 'track', net: l.net, layer: l.layer, width: (l.width !== undefined ? l.width : l.lineWidth),
               x1: xy.x1, y1: xy.y1, x2: xy.x2, y2: xy.y2 };
    });
  }
  if (tracks.length === 0) {
    const lines = await eda.pcb_PrimitiveLine.getAll();
    tracks = (lines || []).map(l => {
      const xy = trackToXY(l);
      // 实测 V4.1.140 的 line 用 lineWidth 而不是 width（truthy 兜底）
      return { kind: 'line', net: l.net, layer: l.layer, width: (l.width !== undefined ? l.width : l.lineWidth),
               x1: xy.x1, y1: xy.y1, x2: xy.x2, y2: xy.y2 };
    });
  }
  S.tracks = tracks;
  S.trackCount = tracks.length;
  // 总走线长（单位与坐标一致，通常 mil）
  let totalLen = 0;
  for (const t of tracks) {
    const dx = (t.x2 || 0) - (t.x1 || 0), dy = (t.y2 || 0) - (t.y1 || 0);
    totalLen += Math.sqrt(dx * dx + dy * dy);
  }
  S.totalTrackLength = Math.round(totalLen);
} catch (e) { S.trackErr = e.message; }

// 5) 过孔
try {
  const vias = await eda.pcb_PrimitiveVia.getAll();
  S.vias = (vias || []).map(v => ({
    x: v.x, y: v.y, d: v.d || v.diameter, h: v.h || v.hole, net: v.net, layer: v.layer,
  }));
  S.viaCount = (vias || []).length;
} catch (e) { S.viaErr = e.message; }

// 6) 铺铜 / 区域（铜皮）
try {
  const regions = await eda.pcb_PrimitiveRegion.getAll();
  S.regions = (regions || []).map(r => ({
    layer: r.layer, net: r.net, x: r.x, y: r.y, w: r.width, h: r.height,
  }));
  S.regionCount = (regions || []).length;
} catch (e) { S.regionErr = e.message; }

// 7) 板框（闭合折线，Board Outline 层）
// 注意：折线的几何可能放在 polygon.polygon（形如 ['R', x, y, w, h, 0, 0] 矩形），
// 也可能放在 path（点数组），两种都要兜住。
try {
  const polylines = await eda.pcb_PrimitivePolyline.getAll();
  S.boardOutline = (polylines || []).map(p => {
    const poly = p.polygon && p.polygon.polygon;
    return {
      layer: p.layer,
      polygon: poly || null,                 // 原始矩形/多边形定义
      path: p.path || null,                  // 点数组（若有）
      lineWidth: p.lineWidth,
      primitiveId: p.primitiveId,
      closed: !!(p.closed || (p.path && p.path.length >= 3) || (poly && poly[0] === 'R')),
    };
  });
} catch (e) { S.outlineErr = e.message; }

// 8) 槽孔（人工接管常涉及的 USB-C 定位槽等）
try {
  // 实测 V4.1.140 没有 pcb_PrimitiveSlot（undefined），要有存在性兜底
  if (!eda.pcb_PrimitiveSlot || typeof eda.pcb_PrimitiveSlot.getAll !== 'function') {
    S.slots = []; S.slotCount = 0; S.slotApiMissing = true;
  } else {
    const slots = await eda.pcb_PrimitiveSlot.getAll();
    S.slots = (slots || []).map(s => ({ x: s.x, y: s.y, w: s.width, h: s.height, layer: s.layer }));
    S.slotCount = (slots || []).length;
  }
} catch (e) { S.slotErr = e.message; }

// 9) PCB 网表（用于未布通检测、网络清单）
try {
  const net = await eda.pcb_Net.getNetlist();
  S.netlist = net;
} catch (e) { S.netlistErr = e.message; }

// 10) DRC（严格模式，拿到分类计数）
try {
  await eda.pcb_Drc.check(true, false, true);
  let result = null;
  try { result = await eda.pcb_Drc.getDrcResult(); } catch (e) { result = { err: e.message }; }
  S.drc = result;
} catch (e) { S.drcErr = e.message; }

// 输出
return S;
