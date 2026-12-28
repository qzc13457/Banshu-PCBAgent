// tests/test-routing-strategies.cjs —— 布线策略库回归测试（mock EDA + 555 板真实数据）
// 用法：node tests/test-routing-strategies.cjs
// 覆盖：preroute（关键网络预布 + KEEP 重布）、pour-stitch（铺铜/重建/缝合孔）、
//       silkscreen-tidy（位号压焊盘挪位）、drc-fix（分类/删线/重布/交人工）
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const BOARD = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/boards/555-breath/board.json'), 'utf8'));

// 全局枚举（invoke 环境由 EDA 注入）
global.EPCB_AutoRoutingOptimization = { COMPLETION: 1, FASTER: 0, ULTRA_FAST: 2 };
global.EPCB_AutoRoutingExistingPrimitiveMode = { KEEP: 'keep', REMOVE: 'remove' };
global.EPCB_PrimitiveViaType = { VIA: 0, BLIND: 1, SUTURE: 2 };
global.EPCB_PrimitiveRegionRuleType = { NO_WIRES: 'NO_WIRES' };

function makeEda(board, opts = {}) {
  const comps = board.components.map((c, i) => ({
    primitiveId: 'comp-' + i, designator: c.designator,
    x: c.x, y: c.y, rotation: c.rotation || 0,
    primitiveLock: !!c.primitiveLock, footprint: { name: c.footprint },
  }));
  const padsByDes = {};
  for (const p of board.pads) (padsByDes[p.designator] = padsByDes[p.designator] || []).push(p);
  const createdLines = [], createdVias = [], createdPours = [], deleted = [], mods = [], jobs = [];
  const drcQueue = (opts.drcQueue || []).slice();
  let jobSeq = 0;

  const eda = {
    pcb_PrimitiveComponent: {
      getAll: async () => comps,
      getAllPinsByPrimitiveId: async (pid) => {
        const c = comps.find(x => x.primitiveId === pid);
        return (padsByDes[c.designator] || []).map(p => ({
          padNumber: p.padNumber, net: p.net, x: p.x, y: p.y, width: 0, height: 0, layer: p.layer || 1,
        }));
      },
      modify: async (pid, prop) => {
        const c = comps.find(x => x.primitiveId === pid);
        if (c) Object.assign(c, prop);
        mods.push({ designator: c && c.designator, prop });
      },
    },
    pcb_PrimitivePad: {
      // 近似真实焊盘尺寸：USB-C(J1) 细间距小焊盘、电池座(J2) 大焊盘、其余 30x35
      getAll: async () => board.pads.map(p => ({
        x: p.x, y: p.y,
        getState_Pad: () => (p.designator === 'J1' ? ['RECT', 10, 30, 4] : p.designator === 'J2' ? ['RECT', 40, 40, 4] : ['RECT', 30, 35, 5]),
      })),
    },
    pcb_PrimitivePolyline: {
      getAll: async () => board.boardOutline.map(o => ({ polygon: { polygon: o.polygon } })),
    },
    pcb_PrimitiveLine: {
      getAll: async () => (opts.existingLines || []).map(l => ({ x1: l.x1, y1: l.y1, x2: l.x2, y2: l.y2, width: l.width, net: l.net, layer: l.layer })),
      create: async (net, layer, x1, y1, x2, y2, width, lock) => {
        createdLines.push({ net, layer, x1, y1, x2, y2, width, lock });
        return { getState_PrimitiveId: () => 'line-' + createdLines.length };
      },
      delete: async (ids) => { deleted.push(...ids); return true; },
    },
    pcb_PrimitiveTrack: {
      delete: async (ids) => { deleted.push(...ids); return true; },
    },
    pcb_PrimitiveVia: {
      getAll: async () => (opts.existingVias || []).map(v => ({ x: v.x, y: v.y, d: 20, net: v.net || '' })),
      create: async (net, x, y, hole, dia, viaType) => {
        createdVias.push({ net, x, y, hole, dia, viaType });
        return { getState_PrimitiveId: () => 'via-' + createdVias.length };
      },
    },
    pcb_PrimitivePour: {
      getAll: async () => (opts.existingPours || []).map((p, i) => ({
        getState_PrimitiveId: () => 'pour-' + i, getState_Net: () => p.net, getState_Layer: () => p.layer,
      })),
      create: async (net, layer, polygon, fillMethod, preserveSilos, name, priority, lineWidth) => {
        createdPours.push({ net, layer, polygon, fillMethod, name, priority, lineWidth });
        return { getState_PrimitiveId: () => 'pour-new-' + createdPours.length };
      },
      delete: async (ids) => { deleted.push(...ids); return true; },
      rebuildAllCopperRegions: async () => { eda._rebuilt = true; return []; },
    },
    pcb_MathPolygon: {
      createPolygon: (def) => ({ def }),
    },
    pcb_PrimitiveString: {
      getAll: async () => (opts.strings || []).map((s, i) => ({
        getState_PrimitiveId: () => 'str-' + i,
        getState_Text: () => s.text, getState_X: () => s.x, getState_Y: () => s.y,
        getState_FontSize: () => s.fontSize || 30, getState_Layer: () => s.layer || 3,
      })),
      modify: async (pid, prop) => { mods.push({ pid, prop }); return true; },
    },
    pcb_Drc: {
      check: async () => true,
      getDrcResult: async () => (drcQueue.length ? drcQueue.shift() : []),
    },
    pcb_Document: {
      startAutoRouting: async (props) => {
        jobs.push(props);
        return 'job-' + (++jobSeq);
      },
      getAutoJobStatus: async () => ({ state: 'completed' }),
      getAutoJobLog: async () => ({ logs: [{ message: 'segs=10 violations=0' }, { message: '已写回' }] }),
    },
    sys_FileSystem: {
      readFileFromFileSystem: async (p) => ({ text: async () => fs.readFileSync(p, 'utf8') }),
    },
  };
  return { eda, createdLines, createdVias, createdPours, deleted, mods, jobs, comps };
}

function loadScript(name, configOverride) {
  let code = fs.readFileSync(path.join(ROOT, 'scripts', name), 'utf8');
  if (configOverride) {
    code = code.replace(/const CONFIG = \{[\s\S]*?\n\};/, 'const CONFIG = ' + JSON.stringify(configOverride) + ';');
  }
  return code;
}

async function run(name, configOverride, board, opts) {
  const env = makeEda(board || BOARD, opts || {});
  const code = loadScript(name, configOverride);
  const fn = new Function('eda', 'return (async () => {\n' + code + '\n})()');
  const result = await fn(env.eda);
  return { result, ...env };
}

let failed = 0;
function check(name, cond, detail) {
  console.log((cond ? '✓ ' : '✗ ') + name + (detail ? ' — ' + detail : ''));
  if (!cond) failed++;
}

(async () => {
  // ---------- 1) preroute：预布电源主干 + 其余 KEEP 重布 ----------
  const r1 = await run('preroute.js', {
    mode: 'preroute+route', criticalNets: 'auto', maxPreNets: 6,
    widths: { power: 20, gnd: 24, diff: 8, xtal: 10 }, diffGap: 8, clearance: 8,
    edgeMargin: 15, grid: 5, preferLayer: 1, lockPreRouted: false,
    allowRouteRemainder: true, skipPreNetsInRouter: true,
    optimization: 'ULTRA_FAST', dryRun: false, pollMs: 10, timeoutMs: 2000,
  });
  const rr = r1.result;
  const preNets = rr.preRoutedNets || [];
  check('preroute: 预布了电源网络（VBUS/BAT+ 至少 1 个）',
    preNets.includes('VBUS') || preNets.includes('BAT+'), JSON.stringify(preNets));
  check('preroute: 生成走线段且宽度=20mil（电源）',
    r1.createdLines.length > 0 && r1.createdLines.filter(l => l.net === 'VBUS').every(l => l.width === 20),
    `segments=${r1.createdLines.length}`);
  check('preroute: 所有预布段在板框内',
    r1.createdLines.every(l =>
      l.x1 >= 400 && l.x1 <= 1400 && l.x2 >= 400 && l.x2 <= 1400 &&
      l.y1 >= -1200 && l.y1 <= -100 && l.y2 >= -1200 && l.y2 <= -100));
  check('preroute: 自动布线用 KEEP 模式 + skipNets 排除预布网络',
    r1.jobs.length === 1 &&
    r1.jobs[0].existingPrimitiveMode === 'keep' &&
    r1.jobs[0].engineConfig.keepExisting === true &&
    Array.isArray(r1.jobs[0].engineConfig.skipNets) &&
    r1.jobs[0].engineConfig.skipNets.length === preNets.length,
    JSON.stringify({ mode: r1.jobs[0] && r1.jobs[0].existingPrimitiveMode, skip: r1.jobs[0] && r1.jobs[0].engineConfig.skipNets }));
  check('preroute: 作业轮询到 completed', rr.autoRoute && rr.autoRoute.state === 'completed', JSON.stringify(rr.autoRoute));

  // 1b) route-keep 模式：不预布，直接 KEEP 重布
  const r1b = await run('preroute.js', {
    mode: 'route-keep', criticalNets: 'auto', maxPreNets: 6,
    widths: { power: 20, gnd: 24, diff: 8, xtal: 10 }, diffGap: 8, clearance: 8,
    edgeMargin: 15, grid: 5, preferLayer: 1, lockPreRouted: false,
    allowRouteRemainder: true, skipPreNetsInRouter: true,
    optimization: 'ULTRA_FAST', dryRun: false, pollMs: 10, timeoutMs: 2000,
  });
  check('preroute route-keep: 不新建预布线、只发 KEEP 作业',
    r1b.createdLines.length === 0 && r1b.jobs.length === 1 && r1b.jobs[0].existingPrimitiveMode === 'keep');

  // ---------- 2) pour-stitch：铺铜 + 重建 + 缝合孔 ----------
  const r2 = await run('pour-stitch.js', {
    pour: { nets: ['GND'], layers: [1, 2], fillMethod: 'solid', preserveSilos: false, priority: 5, lineWidth: 10, inset: 8, clearExisting: false },
    rebuild: true,
    stitch: { enable: true, net: 'GND', inset: 45, pitch: 150, hole: 12, dia: 24, max: 40, clearance: 20 },
    dryRun: false, notes: [],
  });
  check('pour-stitch: 顶层+底层各 1 块 GND 铺铜', r2.createdPours.length === 2 &&
    r2.createdPours.every(p => p.net === 'GND' && p.fillMethod === 'solid'), JSON.stringify(r2.createdPours.map(p => p.layer)));
  check('pour-stitch: 调用了 rebuildAllCopperRegions', r2.result.rebuild && r2.result.rebuild.ok === true);
  check('pour-stitch: 生成了缝合过孔（SUTURE 类型）',
    r2.createdVias.length > 0 && r2.createdVias.length <= 40 && r2.createdVias.every(v => v.viaType === 2 && v.net === 'GND'),
    `vias=${r2.createdVias.length}`);
  check('pour-stitch: 缝合孔都在板框内且距边≈inset',
    r2.createdVias.every(v => v.x >= 400 + 45 && v.x <= 1400 - 45 && v.y >= -1200 + 45 && v.y <= -100 - 45));

  // 2b) clearExisting：旧铺铜被删除
  const r2b = await run('pour-stitch.js', {
    pour: { nets: ['GND'], layers: [1], fillMethod: 'solid', preserveSilos: false, priority: 5, lineWidth: 10, inset: 8, clearExisting: true },
    rebuild: false, stitch: { enable: false, net: 'GND', inset: 45, pitch: 150, hole: 12, dia: 24, max: 40, clearance: 20 },
    dryRun: false, notes: [],
  }, BOARD, { existingPours: [{ net: 'GND', layer: 1 }, { net: 'VBUS', layer: 1 }] });
  check('pour-stitch: clearExisting 只删同网同层旧铺铜', r2b.deleted.length === 1 && r2b.deleted[0] === 'pour-0',
    JSON.stringify(r2b.deleted));

  // ---------- 3) silkscreen-tidy：压焊盘的位号被挪开 ----------
  const u1 = BOARD.components.find(c => c.designator === 'U1');
  const u1Pad = BOARD.pads.find(p => p.designator === 'U1');
  const r1c = BOARD.components.find(c => c.designator === 'R1');
  const strings = [
    { text: 'U1', x: u1Pad.x, y: u1Pad.y, fontSize: 30, layer: 3 },   // 压在焊盘上 → 应挪走
    { text: 'R1', x: 450, y: -150, fontSize: 30, layer: 3 },          // 空白区 → 不动
    { text: 'GND', x: 600, y: -300, fontSize: 30, layer: 3 },         // 非位号 → 忽略
  ];
  const r3 = await run('silkscreen-tidy.js', {
    layers: [3, 4], padMargin: 3, compMargin: 10, boardEdge: 10, maxMoves: 100, dryRun: false,
  }, BOARD, { strings });
  check('silkscreen-tidy: 检查 2 个位号，1 个压焊盘', r3.result.checked === 2 && r3.result.bad === 1, JSON.stringify({ checked: r3.result.checked, bad: r3.result.bad }));
  check('silkscreen-tidy: 挪走 1 个位号且调用 modify',
    r3.result.moved === 1 && r3.mods.length === 1 && r3.mods[0].pid === 'str-0',
    JSON.stringify(r3.mods));
  check('silkscreen-tidy: 新位置不压焊盘（与 U1 焊盘中心距离拉开）',
    r3.result.results.some(x => x.status === 'moved' && Math.hypot(x.to.x - u1Pad.x, x.to.y - u1Pad.y) > 30),
    JSON.stringify(r3.result.results));

  // ---------- 4) drc-fix：分类 → 删线 → KEEP 重布 → 复检 ----------
  const drcBefore = [{
    name: 'Clearance Error',
    list: [{
      name: 'Track to Pad',
      list: [{
        errorType: 'Clearance Error', errorObjType: 'Track to Pad',
        objs: ['track-bad-1', 'pad-x'], pos: { x: 700, y: -700 },
        errData: { obj1Type: 'Track', obj2Type: 'Pad', position: { x: 700, y: -700 } },
      }],
    }, {
      name: 'Slot Region to Track',
      list: [{
        errorType: 'Clearance Error', errorObjType: 'Slot Region to Track',
        objs: ['track-bad-2', 'slot-1'], pos: { x: 760, y: -1000 },
        errData: { obj1Type: 'Track', obj2Type: 'Slot Region', position: { x: 760, y: -1000 } },
      }],
    }],
  }];
  const r4 = await run('drc-fix.js', {
    dryRun: false, fixTrackClearance: true, fixBoardEdge: true, maxDeletes: 12,
    edgeNudge: 30, rerouteAfterFix: true, pollMs: 10, timeoutMs: 2000,
  }, BOARD, { drcQueue: [drcBefore, []] });
  check('drc-fix: 修复前识别 2 条违规（1 走线间距 + 1 槽孔）',
    r4.result.before.total === 2 && r4.result.before.byType['Track to Pad'] === 1 && r4.result.before.byType['Slot Region to Track'] === 1,
    JSON.stringify(r4.result.before));
  check('drc-fix: 删除违规走线 track-bad-1',
    r4.deleted.includes('track-bad-1') && r4.result.fixed.some(f => f.action === 'deleted-track' && f.id === 'track-bad-1'),
    JSON.stringify(r4.deleted));
  check('drc-fix: 槽孔类交人工（不自动删线）',
    r4.result.manual.some(m => m.type === 'slot') && !r4.deleted.includes('slot-1'),
    JSON.stringify(r4.result.manual.map(m => m.type)));
  check('drc-fix: 删线后发 KEEP 重布作业', r4.jobs.length === 1 && r4.jobs[0].existingPrimitiveMode === 'keep');
  check('drc-fix: 复检后 0 违规且未恶化', r4.result.after && r4.result.after.total === 0 && r4.result.worsened === false,
    JSON.stringify(r4.result.after));

  // 4b) dryRun：不删不改
  const r4b = await run('drc-fix.js', {
    dryRun: true, fixTrackClearance: true, fixBoardEdge: true, maxDeletes: 12,
    edgeNudge: 30, rerouteAfterFix: true, pollMs: 10, timeoutMs: 2000,
  }, BOARD, { drcQueue: [drcBefore] });
  check('drc-fix dryRun: 不实际删除、不发作业', r4b.deleted.length === 0 && r4b.jobs.length === 0 &&
    r4b.result.fixed.some(f => f.action === 'planned-delete'));

  console.log(failed === 0 ? '\n全部通过' : '\n失败 ' + failed + ' 项');
  process.exit(failed === 0 ? 0 : 1);
})();
