// drc-fix.js —— 布线策略库④：DRC 违规按类型自动修（能修的修，修不动/高风险的交人工）。
// 用法：本文件为「函数体」格式（invoke --code-file 会包进 async function run(){...}）。
// 调用前改下面 CONFIG；返回 { before, fixed, manual, after, reroute }。
// 策略：
//   - track-clearance（走线间距）：删掉违规走线 → 自动布线 KEEP 模式重布 → 复检
//   - board-edge（器件出板边）：未锁定件往板内挪 edgeNudge；锁定件交人工
//   - slot（槽孔）/ silkscreen（丝印）/ 其它：默认交人工，不盲目自动改
//   - 同一次运行删除数有上限 maxDeletes；修完若违规不降反升，明确提示回滚

const CONFIG = {
  dryRun: false,
  fixTrackClearance: true,
  fixBoardEdge: true,
  maxDeletes: 12,
  edgeNudge: 30,          // 板边违规器件每次往板内挪多少 mil
  rerouteAfterFix: true,  // 删线后是否用 KEEP 模式重布
  pollMs: 2000,
  timeoutMs: 180000,
};

// ---------- DRC 读取与展平 ----------
function flattenDrc(node, out) {
  if (Array.isArray(node)) { for (const x of node) flattenDrc(x, out); return out; }
  if (node && typeof node === 'object') {
    if (('errorType' in node || 'errorObjType' in node) && !('list' in node)) { out.push(node); return out; }
    if ('list' in node) flattenDrc(node.list, out);
  }
  return out;
}
async function runDrc() {
  try {
    await eda.pcb_Drc.check(true, false, true);
    let res = await eda.pcb_Drc.getDrcResult();
    if (res && typeof res === 'object' && 'value' in res && !Array.isArray(res)) res = res.value;
    return flattenDrc(res, []);
  } catch (e) {
    return { error: e.message };
  }
}
function summarize(leaves) {
  const byType = {};
  for (const lf of leaves) {
    const k = lf.errorObjType || lf.errorType || 'unknown';
    byType[k] = (byType[k] || 0) + 1;
  }
  return { total: leaves.length, byType };
}
function classify(leaf) {
  const t = ((leaf.errorType || '') + ' ' + (leaf.errorObjType || '')).toLowerCase();
  const ed = leaf.errData || {};
  const types = [ed.obj1Type, ed.obj2Type].map(x => String(x || '').toLowerCase());
  if (t.includes('slot')) return 'slot';
  if (t.includes('silk') || t.includes('text') || t.includes('丝印')) return 'silkscreen';
  if ((t.includes('edge') || t.includes('board')) && (types.includes('component') || t.includes('component'))) return 'board-edge';
  if (t.includes('clearance') || t.includes('spacing') || t.includes('short') || t.includes('distance')) {
    if (types.some(x => x.includes('track') || x.includes('line'))) return 'track-clearance';
    return 'clearance-other';
  }
  return 'other';
}

// ---------- 读板子状态 ----------
let boardRect = null;
try {
  for (const pl of ((await eda.pcb_PrimitivePolyline.getAll()) || [])) {
    const poly = pl.polygon && pl.polygon.polygon;
    if (Array.isArray(poly) && poly[0] === 'R' && poly.length >= 5) {
      boardRect = { minX: poly[1], minY: poly[2], maxX: poly[1] + poly[3], maxY: poly[2] + poly[4] };
      break;
    }
  }
} catch (e) {}
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const compById = {};
for (const c of comps) compById[c.primitiveId] = c;

// 网络清单（用于重布时的电源类加粗）
const nets = new Set();
for (const c of comps) {
  try {
    for (const p of ((await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.primitiveId)) || [])) {
      if (p.net) nets.add(p.net);
    }
  } catch (e) {}
}
const netList = Array.from(nets);
const isGnd = n => /^(GND|VSS|VEE|AGND|DGND|PGND)$/i.test(n);
const isPower = n => /(VBUS|VCC|VDD|VIN|VOUT|BAT|PWR|3V3|5V|VREF)/i.test(n) || (n && n.charAt(0) === '+');

// ---------- 1) 首次 DRC ----------
const beforeLeaves = await runDrc();
if (beforeLeaves.error) return { error: 'DRC 运行失败: ' + beforeLeaves.error };
const before = summarize(beforeLeaves);
if (before.total === 0) return { before, fixed: [], manual: [], after: before, reroute: null, note: 'DRC 无违规，无需修复' };

// ---------- 2) 分类 + 修复 ----------
const fixed = [], manual = [];
const toDelete = [];
let deleted = 0;
let nudged = 0;

for (const lf of beforeLeaves) {
  const cat = classify(lf);
  const pos = lf.pos || (lf.errData || {}).position || null;
  const base = { type: cat, errorType: lf.errorType, errorObjType: lf.errorObjType, pos, objs: lf.objs || [] };

  if (cat === 'track-clearance' && CONFIG.fixTrackClearance) {
    const ed = lf.errData || {};
    const pairs = [[lf.objs && lf.objs[0], ed.obj1Type], [lf.objs && lf.objs[1], ed.obj2Type]];
    const trackIds = pairs.filter(([id, ty]) => id && /track|line/i.test(String(ty || ''))).map(([id]) => id);
    const ids = trackIds.length ? trackIds : (lf.objs || []);
    for (const id of ids) {
      if (toDelete.length >= CONFIG.maxDeletes) { manual.push({ ...base, reason: '超过 maxDeletes 上限' }); break; }
      if (!toDelete.includes(id)) toDelete.push(id);
    }
  } else if (cat === 'board-edge' && CONFIG.fixBoardEdge && boardRect) {
    const ed = lf.errData || {};
    const types = [ed.obj1Type, ed.obj2Type];
    const ids = lf.objs || [];
    let ci = types.findIndex(x => /component/i.test(String(x || '')));
    if (ci < 0) ci = 0;
    const comp = compById[ids[ci]];
    if (!comp) { manual.push({ ...base, reason: '找不到对应器件' }); continue; }
    if (comp.primitiveLock) { manual.push({ ...base, designator: comp.designator, reason: '器件已锁定，请人工移动' }); continue; }
    const cx = (boardRect.minX + boardRect.maxX) / 2, cy = (boardRect.minY + boardRect.maxY) / 2;
    const dx = Math.abs(cx - comp.x) > 1 ? Math.sign(cx - comp.x) * CONFIG.edgeNudge : 0;
    const dy = Math.abs(cy - comp.y) > 1 ? Math.sign(cy - comp.y) * CONFIG.edgeNudge : 0;
    const item = { ...base, designator: comp.designator, from: { x: comp.x, y: comp.y }, to: { x: comp.x + dx, y: comp.y + dy } };
    if (!CONFIG.dryRun) {
      try {
        await eda.pcb_PrimitiveComponent.modify(comp.primitiveId, { x: item.to.x, y: item.to.y });
        item.status = 'nudged';
        nudged++;
      } catch (e) { item.status = 'failed'; item.err = e.message; }
    } else { item.status = 'planned-nudge'; nudged++; }
    fixed.push(item);
  } else {
    let reason = '交人工';
    if (cat === 'slot') reason = '槽孔/禁布区冲突，自动改风险高（可能断线），请人工处理或加禁布区';
    else if (cat === 'silkscreen') reason = '丝印问题，可跑 silkscreen-tidy.js 或人工调整';
    else if (cat === 'track-clearance') reason = '已关闭 track-clearance 自动修复';
    else if (cat === 'clearance-other') reason = '非走线类间距（焊盘/铜皮/槽孔），交人工';
    manual.push({ ...base, reason });
  }
}

// ---------- 3) 删除违规走线 ----------
const deleteResults = [];
if (!CONFIG.dryRun) {
  for (const id of toDelete) {
    let ok = false, err = null;
    for (const api of [eda.pcb_PrimitiveTrack, eda.pcb_PrimitiveLine]) {
      if (api && typeof api.delete === 'function') {
        try {
          await api.delete([id]);
          ok = true;
          break;
        } catch (e) { err = e.message; }
      }
    }
    deleteResults.push({ id, ok, err: ok ? undefined : err });
    if (ok) { deleted++; fixed.push({ type: 'track-clearance', action: 'deleted-track', id }); }
  }
} else {
  for (const id of toDelete) { deleted++; fixed.push({ type: 'track-clearance', action: 'planned-delete', id }); }
}

// ---------- 4) KEEP 模式重布 ----------
let reroute = null;
if (CONFIG.rerouteAfterFix && deleted > 0 && !CONFIG.dryRun) {
  const layers = [{ id: 1, dir: 'H' }, { id: 2, dir: 'V' }];
  const classes = [];
  const pwr = netList.filter(n => isPower(n) && !isGnd(n));
  const gnd = netList.filter(n => isGnd(n));
  if (pwr.length) classes.push({ name: 'PWR', nets: pwr, width: 20, priority: 20 });
  if (gnd.length) classes.push({ name: 'GND', nets: gnd, width: 24, priority: 30 });
  try {
    const job = await eda.pcb_Document.startAutoRouting({
      optimization: EPCB_AutoRoutingOptimization.ULTRA_FAST,
      existingPrimitiveMode: EPCB_AutoRoutingExistingPrimitiveMode.KEEP,
      engineConfig: { layers, keepExisting: true, ...(classes.length ? { classes } : {}) },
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
    reroute = { jobId, state: status && (status.state || status.status) };
  } catch (e) { reroute = { error: e.message }; }
}

// ---------- 5) 复检 ----------
let after = null;
if (!CONFIG.dryRun) {
  const afterLeaves = await runDrc();
  after = afterLeaves.error ? { error: afterLeaves.error } : summarize(afterLeaves);
} else {
  after = { total: null, note: 'dryRun 未复检' };
}

const worsened = after && typeof after.total === 'number' && after.total > before.total;
return {
  dryRun: CONFIG.dryRun,
  before,
  fixed,
  manual,
  deleteResults,
  reroute,
  after,
  worsened,
  note: worsened
    ? '⚠ 修复后违规数不降反升，建议回滚（重新导入/重跑布线基线）并交人工接管'
    : '修复后请再跑一次 board-snapshot.js + score-board.py 确认总分',
};
