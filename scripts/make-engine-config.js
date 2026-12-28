// make-engine-config.js —— 从网表和规则表自动推导布线配置 + 生成多套候选方案。
// 用法：本文件为「函数体」格式（invoke --code-file 会包进 async function run(){...}）。
// 产出：2~4 套 engineConfig 候选（供布线时轮询跑 + score-board.py 打分选最优）。

// ============ 0) 读取当前 PCB 的网表与器件引脚 ============
let comps = [];
try { comps = await eda.pcb_PrimitiveComponent.getAll(); } catch (e) {}

const pads = [];
for (const c of (comps || [])) {
  try {
    const ps = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.primitiveId);
    for (const p of (ps || [])) {
      pads.push({ designator: c.designator, net: p.net, x: p.x, y: p.y, padNumber: p.padNumber });
    }
  } catch (e) { /* 忽略单器件失败 */ }
}

// 取信号层（用于层方向配置）
let signalLayers = [];
try {
  const layers = await eda.pcb_Layer.getAllLayers();
  signalLayers = (layers || []).filter(l => l.type === 'SIGNAL' && l.layerStatus === 1)
    .map(l => ({ id: l.id, name: l.name }));
} catch (e) {}

// ============ 1) 网络分析 ============
const netPins = {};        // net -> [{designator, padNumber}]
const netDesignators = {}; // net -> Set(designator)
for (const p of pads) {
  const n = p.net;
  if (!n) continue;
  if (!netPins[n]) { netPins[n] = []; netDesignators[n] = new Set(); }
  netPins[n].push(p);
  netDesignators[n].add(p.designator);
}

// 电源/地网络识别（网络名 + 连接器件数启发式）
function isPowerNet(net) {
  const n = (net || '').toUpperCase();
  if (/(VBUS|VCC|VDD|VIN|VOUT|PWR|BAT|5V|3V3|3\.3V|GND|VSS|VEE)/.test(n)) return true;
  if (/^\+/.test(net || '')) return true;
  // 启发式：连接 ≥4 个不同器件且不是明显信号名的，很可能是电源/地
  const des = netDesignators[net] || new Set();
  return des.size >= 4;
}

function isGroundNet(net) {
  const n = (net || '').toUpperCase();
  return n === 'GND' || n === 'VSS' || n === 'VEE';
}

const powerNets = [];
const signalNets = [];
const gndNets = [];
for (const net of Object.keys(netPins)) {
  if (isGroundNet(net)) gndNets.push(net);
  else if (isPowerNet(net)) powerNets.push(net);
  else signalNets.push(net);
}

// 差分对识别：成对出现的同名 ±/P/N 网络（如 USB_DP/USB_DM、D0_P/D0_N）
function findDiffPairs() {
  const pairs = [];
  const nets = Object.keys(netPins);
  const used = new Set();
  for (const n of nets) {
    if (used.has(n)) continue;
    const base = n.replace(/[_\-]?[PN]$/i, '').replace(/[_\-]?[+\-]$/, '');
    for (const m of nets) {
      if (m === n || used.has(m)) continue;
      const mBase = m.replace(/[_\-]?[PN]$/i, '').replace(/[_\-]?[+\-]$/, '');
      if (mBase === base && base !== n && base !== m) {
        pairs.push([n, m]);
        used.add(n); used.add(m);
        break;
      }
    }
  }
  return pairs;
}
const diffPairs = findDiffPairs();

// ============ 2) 电流等级 → 线宽映射（规则源：rules/design-rules.yaml） ============
// 默认值与 rules/design-rules.yaml 的 trace_width / clearance / via 保持一致；
// 若调用时通过 --args '{"rules": {...}}' 传入覆盖项（可从 rules_loader.py --get 取），优先用传入值。
const RULE_DEFAULTS = {
  widthPower: 20, widthGnd: 24, widthSignal: 10, widthDiff: 8,
  priorityPower: 20, priorityGnd: 30, priorityDiff: 40,
  clearance: 6, via: { d: 20, h: 12 },
};
const RULE_ARGS = (typeof __CLI__ !== 'undefined' && __CLI__ && __CLI__.args && __CLI__.args.rules) || {};
const R = Object.assign({}, RULE_DEFAULTS, RULE_ARGS);
const WIDTH_POWER = R.widthPower;
const WIDTH_GND = R.widthGnd;
const WIDTH_SIGNAL = R.widthSignal;
const WIDTH_DIFF = R.widthDiff;

// ============ 3) 生成 2~4 套候选 engineConfig ============
const candidates = [];

function buildConfig(layers, classes, rules) {
  return { layers, classes, rules };
}

const baseLayersH = signalLayers.length >= 2
  ? [{ id: signalLayers[0].id, dir: 'H' }, { id: signalLayers[1].id, dir: 'V' }]
  : signalLayers.map(l => ({ id: l.id, dir: 'H' }));

const baseLayersV = signalLayers.length >= 2
  ? [{ id: signalLayers[0].id, dir: 'V' }, { id: signalLayers[1].id, dir: 'H' }]
  : signalLayers.map(l => ({ id: l.id, dir: 'V' }));

// 方案 1：电源加粗 + GND 更粗 + 层方向 H/V（推荐基线）
const cls1 = [
  { name: 'PWR', nets: powerNets, width: WIDTH_POWER, priority: R.priorityPower },
  { name: 'GND', nets: gndNets, width: WIDTH_GND, priority: R.priorityGnd },
];
candidates.push({
  name: 'baseline', desc: `电源${WIDTH_POWER}mil+GND${WIDTH_GND}mil，层H/V`,
  config: buildConfig(baseLayersH, cls1, { clearance: R.clearance, via: R.via }),
});

// 方案 2：仅电源加粗（更保守，GND 也归 PWR 类，避免过度约束）
const cls2 = [
  { name: 'PWR', nets: [...powerNets, ...gndNets], width: WIDTH_POWER, priority: R.priorityPower },
];
candidates.push({
  name: 'power-only', desc: `仅电源${WIDTH_POWER}mil（含GND），层H/V`,
  config: buildConfig(baseLayersH, cls2, { clearance: R.clearance, via: R.via }),
});

// 方案 3：层方向反转 V/H（有时能减少过孔，需实测对比）
const cls3 = cls1;
candidates.push({
  name: 'flip-layers', desc: '电源+GND加粗，层V/H反转',
  config: buildConfig(baseLayersV, cls3, { clearance: R.clearance, via: R.via }),
});

// 方案 4（仅当有差分对时）：差分对单独加类（同名 P/N 同宽同优先）
if (diffPairs.length > 0) {
  const diffNets = [];
  for (const [a, b] of diffPairs) { diffNets.push(a, b); }
  const cls4 = [
    { name: 'PWR', nets: powerNets, width: WIDTH_POWER, priority: R.priorityPower },
    { name: 'GND', nets: gndNets, width: WIDTH_GND, priority: R.priorityGnd },
    { name: 'DIFF', nets: diffNets, width: WIDTH_DIFF, priority: R.priorityDiff },
  ];
  candidates.push({
    name: 'with-diff', desc: `差分对(${diffPairs.length}对)加类，层H/V`,
    config: buildConfig(baseLayersH, cls4, { clearance: R.clearance, via: R.via }),
  });
}

// ============ 4) 返回分析结果 + 候选配置 ============
return {
  analysis: {
    componentCount: (comps || []).length,
    netCount: Object.keys(netPins).length,
    powerNets, gndNets, signalNets,
    diffPairs,
    signalLayers: signalLayers.map(l => ({ id: l.id, name: l.name })),
  },
  rules: R,
  candidateCount: candidates.length,
  candidates,
  // 推荐：默认跑 baseline，若有过孔/违规问题再试其它
  recommended: 'baseline',
};
