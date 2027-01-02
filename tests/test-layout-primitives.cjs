// tests/test-layout-primitives.cjs —— 布局原语脚本回归测试（mock EDA + 555 板真实数据）
// 用法：node tests/test-layout-primitives.cjs
// 覆盖：place-near-pin（锚点选择/摆放）、legalize（推开重叠）、place-block（模块匹配）、apply-layout（应用坐标）
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const BOARD = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/boards/555-breath/board.json'), 'utf8'));

function makeEda(board) {
  const comps = board.components.map((c, i) => ({
    primitiveId: 'comp-' + i,
    designator: c.designator,
    x: c.x, y: c.y, rotation: c.rotation || 0,
    primitiveLock: !!c.primitiveLock,
    footprint: { name: c.footprint },
  }));
  const padsByDes = {};
  for (const p of board.pads) (padsByDes[p.designator] = padsByDes[p.designator] || []).push(p);
  const mods = [];
  const eda = {
    pcb_PrimitiveComponent: {
      getAll: async () => comps,
      getAllPinsByPrimitiveId: async (pid) => {
        const c = comps.find(x => x.primitiveId === pid);
        return (padsByDes[c.designator] || []).map(p => ({
          padNumber: p.padNumber, net: p.net, x: p.x, y: p.y,
          width: 0, height: 0, layer: p.layer || 1,
        }));
      },
      modify: async (pid, prop) => {
        const c = comps.find(x => x.primitiveId === pid);
        if (c) Object.assign(c, prop);
        mods.push({ designator: c && c.designator, prop });
      },
    },
    pcb_PrimitivePad: {
      getAll: async () => board.pads.map(p => ({
        x: p.x, y: p.y,
        getState_Pad: () => ['RECT', 30, 35, 5],
      })),
    },
    pcb_PrimitivePolyline: {
      getAll: async () => board.boardOutline.map(o => ({ polygon: { polygon: o.polygon } })),
    },
    sys_FileSystem: {
      readFileFromFileSystem: async (p) => ({ text: async () => fs.readFileSync(p, 'utf8') }),
    },
  };
  return { eda, mods, comps };
}

function loadScript(name, configOverride) {
  let code = fs.readFileSync(path.join(ROOT, 'scripts', name), 'utf8');
  if (configOverride) {
    code = code.replace(/const CONFIG = \{[\s\S]*?\n\};/, 'const CONFIG = ' + JSON.stringify(configOverride) + ';');
  }
  return code;
}

async function run(name, configOverride, board) {
  const { eda, mods, comps } = makeEda(board || BOARD);
  const code = loadScript(name, configOverride);
  const fn = new Function('eda', 'return (async () => {\n' + code + '\n})()');
  const result = await fn(eda);
  return { result, mods, comps };
}

let failed = 0;
function check(name, cond, detail) {
  console.log((cond ? '✓ ' : '✗ ') + name + (detail ? ' — ' + detail : ''));
  if (!cond) failed++;
}

(async () => {
  // 1) place-near-pin：C1 自动锚点应为 U1/VBUS；R3/R7 锚点 J1/CC1、CC2
  const r1 = await run('place-near-pin.js', {
    targets: [{ designator: 'C1' }, { designator: 'R3' }, { designator: 'R7' }],
    grid: 5, clearance: 8, edgeMargin: 40, lock: false, dryRun: true,
  });
  const res1 = r1.result.results || [];
  const c1 = res1.find(r => r.designator === 'C1') || {};
  check('place-near-pin: 3 个目标全部 ok', r1.result.moved === 3, JSON.stringify(res1.map(r => r.status)));
  check('place-near-pin: C1 锚点 = U1/VBUS', c1.anchor && c1.anchor.designator === 'U1' && c1.anchor.net === 'VBUS',
    JSON.stringify(c1.anchor));
  check('place-near-pin: R3 锚点 = J1/CC1', (res1.find(r => r.designator === 'R3') || {}).anchor &&
    res1.find(r => r.designator === 'R3').anchor.net === 'CC1');
  check('place-near-pin: R7 锚点 = J1/CC2', (res1.find(r => r.designator === 'R7') || {}).anchor &&
    res1.find(r => r.designator === 'R7').anchor.net === 'CC2');

  // 2) legalize：把 C1 移到 C2 上制造重叠 → 应推开且无剩余
  const board2 = JSON.parse(JSON.stringify(BOARD));
  const c2 = board2.components.find(c => c.designator === 'C2');
  const c1c = board2.components.find(c => c.designator === 'C1');
  const mdx = c2.x - c1c.x, mdy = c2.y - c1c.y;
  c1c.x = c2.x; c1c.y = c2.y;
  for (const p of board2.pads) if (p.designator === 'C1') { p.x += mdx; p.y += mdy; }
  const r2 = await run('legalize.js', { gap: 6, edgeMargin: 40, maxIters: 80, grid: 5, dryRun: true }, board2);
  check('legalize: 推开重叠（moved>=2）', (r2.result.moved || []).length >= 2, JSON.stringify(r2.result.moved));
  check('legalize: 无剩余冲突', (r2.result.remaining || []).length === 0, JSON.stringify(r2.result.remaining));

  // 3) place-block usbc：CC1→R3、CC2→R7
  const r3 = await run('place-block.js', {
    block: 'usbc', anchor: 'J1', map: {}, grid: 5, clearance: 8, edgeMargin: 40, lock: false, dryRun: true,
  });
  const matched = r3.result.matched || [];
  const cc1 = matched.find(m => m.role === 'CC1') || {};
  const cc2 = matched.find(m => m.role === 'CC2') || {};
  check('place-block usbc: CC1→R3 / CC2→R7', cc1.designator === 'R3' && cc2.designator === 'R7',
    JSON.stringify(matched));
  check('place-block usbc: 2 件摆放 ok', r3.result.moved === 2);

  // 4) apply-layout：inline 坐标应用 + onlyUnlocked 保护
  const r4 = await run('apply-layout.js', {
    targetsFile: '', inline: { C1: { x: 1000, y: -800 }, C2: { x: 1100, y: -800 } },
    grid: 5, onlyUnlocked: true, lockAfter: false, dryRun: false,
  });
  check('apply-layout: 应用 2 件', (r4.result.applied || []).length === 2, JSON.stringify(r4.result));
  check('apply-layout: modify 被调用 2 次', r4.mods.length === 2);

  // 4b) apply-layout：锁定的器件应被跳过
  const board5 = JSON.parse(JSON.stringify(BOARD));
  board5.components.find(c => c.designator === 'C1').primitiveLock = true;
  const r5 = await run('apply-layout.js', {
    targetsFile: '', inline: { C1: { x: 1000, y: -800 }, C2: { x: 1100, y: -800 } },
    grid: 5, onlyUnlocked: true, lockAfter: false, dryRun: false,
  }, board5);
  check('apply-layout: 锁定件被跳过', (r5.result.skipped || []).includes('C1') && (r5.result.applied || []).length === 1,
    JSON.stringify({ skipped: r5.result.skipped, applied: r5.result.applied.length }));

  // ---------- 5) place-block 新增 5 个功能模块模板（合成板） ----------
  function synthBoard(specs, outline) {
    const components = [], pads = [];
    for (const c of specs) {
      components.push({ designator: c.des, footprint: c.fp || '0603', x: c.x, y: c.y, rotation: 0, primitiveLock: !!c.locked });
      for (const [num, net, dx, dy] of c.pads) {
        pads.push({ designator: c.des, padNumber: String(num), net, x: c.x + dx, y: c.y + dy, w: 0, h: 0, layer: 1 });
      }
    }
    const o = outline || [0, 0, 4000, 4000];
    return { project: { name: 'synth' }, components, pads, boardOutline: [{ layer: 11, polygon: ['R', o[0], o[1], o[2], o[3], 0, 0] }] };
  }
  const cfg = (block, anchor) => ({ block, anchor: anchor || 'auto', map: {}, grid: 5, clearance: 8, edgeMargin: 40, lock: false, dryRun: true });

  // 5a) typec-charge：充电 IC + USB-C 双锚点（CC 电阻贴 J1）
  const bCharge = synthBoard([
    { des: 'U1', fp: 'SOP-8', x: 1000, y: 3000, pads: [[1, 'VBUS', -40, 40], [2, 'BAT+', 40, 40], [3, 'PROG', -40, -40], [4, 'CHRG', 40, -40], [5, 'GND', 0, -60]] },
    { des: 'J1', fp: 'USB-C', x: 2500, y: 3000, pads: [[1, 'CC1', -30, 30], [2, 'CC2', 30, 30], [3, 'VBUS', -30, -30], [4, 'GND', 30, -30]] },
    { des: 'C1', fp: 'C0603', x: 1100, y: 3000, pads: [[1, 'VBUS', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'C2', fp: 'C0603', x: 1700, y: 3000, pads: [[1, 'BAT+', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'R1', fp: 'R0603', x: 1200, y: 2600, pads: [[1, 'PROG', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'R2', fp: 'R0603', x: 1500, y: 2600, pads: [[1, 'CHRG', -15, 0], [2, 'VBUS', 15, 0]] },
    { des: 'R3', fp: 'R0603', x: 2800, y: 3300, pads: [[1, 'CC1', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'R7', fp: 'R0603', x: 2800, y: 2700, pads: [[1, 'CC2', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'R9', fp: 'R0603', x: 3300, y: 3300, pads: [[1, 'IO1', -15, 0], [2, 'IO2', 15, 0]] },
  ]);
  const rCharge = await run('place-block.js', cfg('typec-charge'), bCharge);
  const byRole = (res) => { const o = {}; for (const m of (res.matched || [])) o[m.role] = m; return o; };
  const mc = byRole(rCharge.result);
  check('place-block typec-charge: 角色匹配 CIN/COUT/RPROG/RLED/CC1/CC2',
    mc.CIN && mc.CIN.designator === 'C1' && mc.COUT && mc.COUT.designator === 'C2' &&
    mc.RPROG && mc.RPROG.designator === 'R1' && mc.RLED && mc.RLED.designator === 'R2' &&
    mc.CC1 && mc.CC1.designator === 'R3' && mc.CC2 && mc.CC2.designator === 'R7',
    JSON.stringify(rCharge.result.matched));
  check('place-block typec-charge: CC 电阻锚点 = J1，实测摆放 >=5 件',
    mc.CC1 && mc.CC1.anchor === 'J1' && rCharge.result.moved >= 5,
    JSON.stringify({ moved: rCharge.result.moved, anchors: [mc.CC1 && mc.CC1.anchor, mc.CIN && mc.CIN.anchor] }));

  // 5b) mcu-minimal：去耦 + 复位 RC + 晶振 + 两负载电容 + BOOT 电阻
  const bMcu = synthBoard([
    { des: 'U1', fp: 'LQFP-48', x: 1200, y: 3000, pads: [[1, 'VCC', -50, 50], [2, 'NRST', -50, 20], [3, 'BOOT0', -50, -20], [4, 'XTAL1', 50, 50], [5, 'XTAL2', 50, 20], [6, 'GND', 0, -60], [7, 'IO0', 50, -20]] },
    { des: 'C1', fp: 'C0603', x: 1400, y: 3300, pads: [[1, 'VCC', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'C2', fp: 'C0603', x: 1400, y: 2900, pads: [[1, 'NRST', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'R1', fp: 'R0603', x: 1600, y: 2900, pads: [[1, 'NRST', -15, 0], [2, 'IO0', 15, 0]] },
    { des: 'R2', fp: 'R0603', x: 1600, y: 2600, pads: [[1, 'BOOT0', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'X1', fp: 'XTAL-3225', x: 2200, y: 3300, pads: [[1, 'XTAL1', -20, 0], [2, 'XTAL2', 20, 0]] },
    { des: 'C3', fp: 'C0603', x: 2400, y: 3500, pads: [[1, 'XTAL1', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'C4', fp: 'C0603', x: 2400, y: 3000, pads: [[1, 'XTAL2', -15, 0], [2, 'GND', 15, 0]] },
  ]);
  const rMcu = await run('place-block.js', cfg('mcu-minimal'), bMcu);
  const mm = byRole(rMcu.result);
  check('place-block mcu-minimal: 7 个角色全匹配（含晶振/复位 RC/BOOT/两负载电容）',
    mm.CDEC && mm.CDEC.designator === 'C1' && mm.CNRST && mm.CNRST.designator === 'C2' &&
    mm.RNRST && mm.RNRST.designator === 'R1' && mm.RBOOT && mm.RBOOT.designator === 'R2' &&
    mm.XTAL && mm.XTAL.designator === 'X1' && mm.CXTAL1 && mm.CXTAL1.designator === 'C3' &&
    mm.CXTAL2 && mm.CXTAL2.designator === 'C4',
    JSON.stringify(rMcu.result.matched));
  check('place-block mcu-minimal: 摆放 >=6 件', rMcu.result.moved >= 6, rMcu.result.moved);

  // 5c) i2c-sensor：去耦 + SDA/SCL 上拉
  const bI2c = synthBoard([
    { des: 'U1', fp: 'SOT-23-5', x: 1000, y: 3000, pads: [[1, 'VCC', -30, 30], [2, 'GND', -30, -30], [3, 'SDA', 30, 30], [4, 'SCL', 30, -30]] },
    { des: 'C1', fp: 'C0603', x: 1200, y: 3300, pads: [[1, 'VCC', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'R1', fp: 'R0603', x: 1400, y: 3300, pads: [[1, 'SDA', -15, 0], [2, 'VCC', 15, 0]] },
    { des: 'R2', fp: 'R0603', x: 1400, y: 2800, pads: [[1, 'SCL', -15, 0], [2, 'VCC', 15, 0]] },
  ]);
  const rI2c = await run('place-block.js', cfg('i2c-sensor'), bI2c);
  const mi = byRole(rI2c.result);
  check('place-block i2c-sensor: CDEC→C1 / RSDA→R1 / RSCL→R2 且 3 件摆放 ok',
    mi.CDEC && mi.CDEC.designator === 'C1' && mi.RSDA && mi.RSDA.designator === 'R1' &&
    mi.RSCL && mi.RSCL.designator === 'R2' && rI2c.result.moved === 3,
    JSON.stringify({ m: rI2c.result.matched, moved: rI2c.result.moved }));

  // 5d) usb-uart：VBUS/VCC 去耦 + 晶振/负载电容 + D+/D- 串阻
  const bUart = synthBoard([
    { des: 'U1', fp: 'SOP-16', x: 1200, y: 3000, pads: [[1, 'VBUS', -60, 60], [2, 'VCC', -60, 30], [3, 'GND', -60, 0], [4, 'XTAL1', 60, 60], [5, 'XTAL2', 60, 30], [6, 'D+', 60, -20], [7, 'D-', 60, -50]] },
    { des: 'C1', fp: 'C0603', x: 1300, y: 3300, pads: [[1, 'VCC', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'C2', fp: 'C0603', x: 1300, y: 3600, pads: [[1, 'VBUS', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'X1', fp: 'XTAL-3225', x: 2000, y: 3300, pads: [[1, 'XTAL1', -20, 0], [2, 'XTAL2', 20, 0]] },
    { des: 'C3', fp: 'C0603', x: 2200, y: 3500, pads: [[1, 'XTAL1', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'C4', fp: 'C0603', x: 2200, y: 3000, pads: [[1, 'XTAL2', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'R1', fp: 'R0603', x: 1800, y: 2600, pads: [[1, 'D+', -15, 0], [2, 'TXD', 15, 0]] },
    { des: 'R2', fp: 'R0603', x: 1800, y: 2400, pads: [[1, 'D-', -15, 0], [2, 'RXD', 15, 0]] },
  ]);
  const rUart = await run('place-block.js', cfg('usb-uart'), bUart);
  const mu = byRole(rUart.result);
  check('place-block usb-uart: 7 个角色全匹配（去耦/晶振/负载电容/D± 串阻）',
    mu.CVCC && mu.CVCC.designator === 'C1' && mu.CVBUS && mu.CVBUS.designator === 'C2' &&
    mu.XTAL && mu.XTAL.designator === 'X1' && mu.CXTAL1 && mu.CXTAL1.designator === 'C3' &&
    mu.CXTAL2 && mu.CXTAL2.designator === 'C4' && mu.RDP && mu.RDP.designator === 'R1' &&
    mu.RDM && mu.RDM.designator === 'R2',
    JSON.stringify(rUart.result.matched));
  check('place-block usb-uart: 摆放 >=6 件', rUart.result.moved >= 6, rUart.result.moved);

  // 5e) dual-power：输入/输出/储能电容 + 保护二极管 + 指示灯电阻
  const bPow = synthBoard([
    { des: 'U1', fp: 'SOT-223', x: 1000, y: 3000, pads: [[1, 'VIN', -50, 40], [2, 'VOUT', 50, 40], [3, 'GND', 0, -50], [4, 'LED', 50, -40]] },
    { des: 'C1', fp: 'C0603', x: 1150, y: 3000, pads: [[1, 'VIN', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'C2', fp: 'C0603', x: 1600, y: 3000, pads: [[1, 'VOUT', -15, 0], [2, 'GND', 15, 0]] },
    { des: 'C3', fp: 'C0805', x: 1900, y: 3000, pads: [[1, 'VIN', -20, 0], [2, 'GND', 20, 0]] },
    { des: 'D1', fp: 'SOD-123', x: 2200, y: 2600, pads: [[1, 'VIN', -20, 0], [2, 'GND', 20, 0]] },
    { des: 'R1', fp: 'R0603', x: 2500, y: 2600, pads: [[1, 'LED', -15, 0], [2, 'GND', 15, 0]] },
  ]);
  const rPow = await run('place-block.js', cfg('dual-power'), bPow);
  const mp = byRole(rPow.result);
  check('place-block dual-power: CIN/COUT/CBULK/DPROT/RLED 全匹配',
    mp.CIN && mp.CIN.designator === 'C1' && mp.COUT && mp.COUT.designator === 'C2' &&
    mp.CBULK && mp.CBULK.designator === 'C3' && mp.DPROT && mp.DPROT.designator === 'D1' &&
    mp.RLED && mp.RLED.designator === 'R1',
    JSON.stringify(rPow.result.matched));
  check('place-block dual-power: 摆放 >=4 件', rPow.result.moved >= 4, rPow.result.moved);

  // 5f) 未知模板报错时列出全部 9 个模板
  const rBad = await run('place-block.js', cfg('no-such-block'), bI2c);
  check('place-block: 未知模板报错并列出 9 个模板',
    rBad.result.error && (rBad.result.error.match(/typec-charge/) !== null) && (rBad.result.error.match(/dual-power/) !== null),
    rBad.result.error);

  console.log(failed === 0 ? '\n全部通过' : '\n失败 ' + failed + ' 项');
  process.exit(failed === 0 ? 0 : 1);
})();
