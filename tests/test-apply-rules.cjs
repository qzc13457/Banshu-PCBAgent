// tests/test-apply-rules.cjs —— apply-rules.js 回归测试（mock EDA：规则配置 + 网络类 API）
// 用法：node tests/test-apply-rules.cjs
// 覆盖：dryRun 不落盘、规则写入（Track/Spacing/Via Size）、PWR/GND/DIFF 网络类创建、
//       类与 sub 成员字段、读回核对、幂等（含浮点容差）、applySpacing:false。
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const BOARD = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/boards/555-breath/board.json'), 'utf8'));

function baseConfig() {
  return {
    Physics: {
      Track: {
        copperThickness1oz: { editName: 'copperThickness1oz', unit: 'mm', isSetDefault: true,
          form: { status: 1, data: { 1: { minValue: 0.127, defaultValue: 0.254, maxValue: 2.54 } } } },
      },
      'Via Size': {
        viaSize: { editName: 'viaSize', unit: 'mm', isSetDefault: true,
          form: { viaOuterdiameterMin: 0.5, viaOuterdiameterMax: 10, viaOuterdiameterDefault: 0.61,
                  viaInnerdiameterMin: 0.3, viaInnerdiameterMax: 6.3, viaInnerdiameterDefault: 0.305 } },
      },
    },
    Spacing: {
      'Safe Spacing': {
        copperThickness1oz: { editName: 'copperThickness1oz', unit: 'mm', isSetDefault: true,
          status: 0, tables: { 1: { status: 1, content: [[0.10199878], [0.15200122, 0.15200122]] } } },
      },
    },
  };
}

function netRuleEntry(name) {
  return { type: 'net', name, 'Safe Spacing': 'default', 'Copper Safe Spacing': null, 'Plane Safe Spacing': null,
    Track: 'default', 'Net Length Range': 'default', 'Blind/Buried Via': 'default', 'Via Size': 'default',
    'Plane Zone': 'default', 'Copper Zone': 'default', 'Solder Mask Expansion': 'default',
    'Paste Mask Expansion': 'default', 'Creepage Distance': null, targetNet: null };
}

function makeEda(board, opts = {}) {
  const comps = board.components.map((c, i) => ({
    primitiveId: 'comp-' + i, designator: c.designator, x: c.x, y: c.y,
    rotation: c.rotation || 0, primitiveLock: !!c.primitiveLock, footprint: { name: c.footprint },
  }));
  const padsByDes = {};
  for (const p of board.pads) (padsByDes[p.designator] = padsByDes[p.designator] || []).push(p);
  // 可选：追加两个差分网络（USB_P / USB_N）
  if (opts.withDiff) {
    comps.push({ primitiveId: 'comp-diff', designator: 'X1', x: 0, y: 0, rotation: 0, primitiveLock: false, footprint: { name: 'X' } });
    padsByDes.X1 = [{ padNumber: '1', net: 'USB_P', x: 0, y: 0 }, { padNumber: '2', net: 'USB_N', x: 10, y: 0 }];
  }

  const state = {
    configName: 'JLCPCB Capability(Two Layers Board)',
    config: baseConfig(),
    classes: [],
    netRules: Object.keys(padsByDes).length ? [] : [],
    overwrittenConfig: 0,
    overwriteRules: 0,
  };
  const netNames = new Set();
  for (const des of Object.keys(padsByDes)) for (const p of padsByDes[des]) if (p.net) netNames.add(p.net);
  for (const n of netNames) state.netRules.push(netRuleEntry(n));

  const eda = {
    pcb_PrimitiveComponent: {
      getAll: async () => comps,
      getAllPinsByPrimitiveId: async (pid) => {
        const c = comps.find(x => x.primitiveId === pid);
        return (padsByDes[c.designator] || []).map(p => ({ padNumber: p.padNumber, net: p.net, x: p.x, y: p.y }));
      },
    },
    pcb_Drc: {
      getCurrentRuleConfiguration: async () => ({ name: state.configName, config: JSON.parse(JSON.stringify(state.config)) }),
      overwriteCurrentRuleConfiguration: async (cfg) => {
        state.config = JSON.parse(JSON.stringify(cfg));
        state.configName = '自定义配置';
        state.overwrittenConfig++;
        return true;
      },
      getAllNetClasses: async () => JSON.parse(JSON.stringify(state.classes)),
      createNetClass: async (name, nets, color) => {
        state.classes.push({ name, nets: [...nets], color });
        // 把成员网络从顶层 net 条目挪到类条目 sub（与真实 EDA 行为一致）
        const members = new Set(nets);
        const subs = [];
        state.netRules = state.netRules.filter(r => {
          if (r.type === 'net' && members.has(r.name)) { subs.push(JSON.parse(JSON.stringify(r))); return false; }
          return true;
        });
        state.netRules.push({
          type: 'netClass', name, 'Safe Spacing': 'default', 'Copper Safe Spacing': null, 'Plane Safe Spacing': null,
          Track: 'default', 'Net Length Range': 'default', 'Blind/Buried Via': 'default', 'Via Size': 'default',
          'Plane Zone': 'default', 'Copper Zone': 'default', 'Solder Mask Expansion': 'default',
          'Paste Mask Expansion': 'default', 'Creepage Distance': null, targetNet: null, sub: subs,
        });
        return true;
      },
      addNetToNetClass: async (name, net) => {
        const cls = state.classes.find(c => c.name === name);
        const add = Array.isArray(net) ? net : [net];
        for (const n of add) if (!cls.nets.includes(n)) cls.nets.push(n);
        return true;
      },
      getNetRules: async () => JSON.parse(JSON.stringify(state.netRules)),
      overwriteNetRules: async (rules) => {
        state.netRules = JSON.parse(JSON.stringify(rules));
        state.overwriteRules++;
        return true;
      },
    },
  };
  return { eda, state };
}

function loadCode(extraArgs) {
  const code = fs.readFileSync(path.join(ROOT, 'scripts/apply-rules.js'), 'utf8');
  return { code, extraArgs };
}

async function run(eda, args) {
  const { code } = loadCode(args);
  const fn = new Function('eda', '__CLI__', 'return (async () => {\n' + code + '\n})()');
  return fn(eda, { args: args || {} });
}

let failed = 0;
function check(name, cond, detail) {
  console.log((cond ? '✓ ' : '✗ ') + name + (detail ? ' — ' + detail : ''));
  if (!cond) failed++;
}

(async () => {
  // 1) dryRun：不写配置/不建类/不写规则
  {
    const { eda, state } = makeEda(BOARD);
    const r = await run(eda, { dryRun: true });
    check('dryRun: 返回 ok 且标 dryRun', r.ok === true && r.dryRun === true);
    check('dryRun: 计划 PWR(2 网)/GND(1 网)，4 条命名规则',
      r.classes.length === 2 && r.classes[0].name === 'PWR' && r.classes[0].netsCount === 2
      && r.classes[1].name === 'GND' && r.ruleConfig.addedRules.length === 4,
      JSON.stringify(r.classes.map(c => [c.name, c.netsCount])));
    check('dryRun: 未改配置/未建类/未写规则',
      state.overwrittenConfig === 0 && state.classes.length === 0 && state.overwriteRules === 0);
  }

  // 2) 真实写入（含差分对）
  const { eda, state } = makeEda(BOARD, { withDiff: true });
  const r = await run(eda, {});
  check('写入: ok 且 verified.ok', r.ok === true && r.verified && r.verified.ok === true, JSON.stringify(r.verified));
  const tr = state.config.Physics.Track;
  check('写入: Track 规则 20/24/8mil 默认值(0.508/0.6096/0.2032)',
    tr['Banshu_Track_20mil'] && tr['Banshu_Track_20mil'].form.data['1'].defaultValue === 0.508
    && tr['Banshu_Track_24mil'].form.data['1'].defaultValue === 0.6096
    && tr['Banshu_Track_8mil'] && tr['Banshu_Track_8mil'].form.data['1'].defaultValue === 0.2032);
  const tr20 = tr['Banshu_Track_20mil'].form.data['1'];
  check('写入: Track 20mil 最小 16mil(0.4064) 最大 100mil(2.54)',
    tr20.minValue === 0.4064 && tr20.maxValue === 2.54, JSON.stringify(tr20));
  const sp = state.config.Spacing['Safe Spacing']['Banshu_Spacing_8mil'];
  check('写入: Spacing 规则表内所有间距 ≥ 0.2032mm',
    sp && sp.tables['1'].content.every(row => row.every(v => v >= 0.203199)),
    sp && JSON.stringify(sp.tables['1'].content));
  check('写入: Via Size 规则 12/24mil',
    state.config.Physics['Via Size']['Banshu_Via_12_24']
    && state.config.Physics['Via Size']['Banshu_Via_12_24'].form.viaInnerdiameterDefault === 0.3048
    && state.config.Physics['Via Size']['Banshu_Via_12_24'].form.viaOuterdiameterDefault === 0.6096);
  check('写入: 创建 PWR/GND/DIFF 三个类',
    state.classes.length === 3 && state.classes.map(c => c.name).join(',') === 'PWR,GND,DIFF',
    JSON.stringify(state.classes.map(c => c.name)));
  const diff = state.classes.find(c => c.name === 'DIFF');
  check('写入: DIFF 类含 USB_P/USB_N', diff && diff.nets.includes('USB_P') && diff.nets.includes('USB_N'));
  const pwr = state.netRules.find(x => x.type === 'netClass' && x.name === 'PWR');
  const gnd = state.netRules.find(x => x.type === 'netClass' && x.name === 'GND');
  check('写入: PWR 类条目与 sub 都有 Track/Safe Spacing/Via Size',
    pwr && pwr.Track === 'Banshu_Track_20mil' && pwr['Safe Spacing'] === 'Banshu_Spacing_8mil'
    && pwr['Via Size'] === 'Banshu_Via_12_24'
    && pwr.sub.length === 2 && pwr.sub.every(s => s.Track === 'Banshu_Track_20mil' && s['Safe Spacing'] === 'Banshu_Spacing_8mil'));
  check('写入: GND 类条目 Track=24mil', gnd && gnd.Track === 'Banshu_Track_24mil');
  check('写入: 配置覆写 1 次、netRules 覆写 1 次', state.overwrittenConfig === 1 && state.overwriteRules === 1);

  // 2b) 模拟 EDA 浮点回写（0.6096 → 0.6095999999999999），第二次运行应判幂等
  state.config.Physics.Track['Banshu_Track_24mil'].form.data['1'].defaultValue = 0.6095999999999999;
  state.config.Physics.Track['Banshu_Track_24mil'].form.data['1'].minValue = 0.40639999999999997;
  const r2 = await run(eda, {});
  check('幂等: 第二次运行 addedRules 为空、无配置覆写', r2.ruleConfig.addedRules.length === 0 && state.overwrittenConfig === 1,
    JSON.stringify({ added: r2.ruleConfig.addedRules, overwrites: state.overwrittenConfig }));
  check('幂等: 类状态 reuse 且读回核对 ok',
    r2.classes.every(c => c.status === 'reuse') && r2.verified.ok === true,
    JSON.stringify(r2.classes.map(c => [c.name, c.status])));

  // 3) applySpacing:false 不建间距规则
  {
    const { eda: e2, state: s2 } = makeEda(BOARD);
    const r3 = await run(e2, { applySpacing: false });
    const sp2 = s2.config.Spacing['Safe Spacing'];
    check('applySpacing:false: 不创建间距规则', !sp2['Banshu_Spacing_8mil'] && r3.ok === true
      && r3.classes.every(c => c.spacingRule === null));
  }

  console.log(failed === 0 ? '\n全部通过' : '\n失败 ' + failed + ' 项');
  process.exit(failed === 0 ? 0 : 1);
})();
