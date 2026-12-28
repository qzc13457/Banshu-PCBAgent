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

  console.log(failed === 0 ? '\n全部通过' : '\n失败 ' + failed + ' 项');
  process.exit(failed === 0 ? 0 : 1);
})();
