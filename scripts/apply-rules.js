// apply-rules.js —— 把 rules/design-rules.yaml 的数值规则真正落到当前 PCB 的 EDA 设计规则里。
// 用法：invoke --session <id> --code-file scripts/apply-rules.js \
//        [--args '{"dryRun":true,"rules":{"widthPower":20,"widthGnd":24,"spacingPowerMil":8}}']
// 做什么：
//   1) 读当前设计规则配置，写入 Banshu 命名规则：
//      Physics.Track（Banshu_Track_20mil / 24mil / 8mil）、Spacing.Safe Spacing（Banshu_Spacing_8mil）、
//      Physics.Via Size（Banshu_Via_12_24）；再 overwriteCurrentRuleConfiguration 落盘（会变成「自定义配置」）。
//   2) 按网表推导网络类：PWR（电源，不含地）/ GND / DIFF（差分对），createNetClass + addNetToNetClass。
//   3) 给网络类条目 **和** 它的每个 sub 成员写规则引用（Track / Safe Spacing / Via Size），overwriteNetRules。
//   4) 读回核对（规则名存在性 + 类/sub 字段一致），返回报告。
// 实测（V4.1.140）：PCB_Drc 有 createNetClass/addNetToNetClass/getNetRules/overwriteNetRules/
//   getCurrentRuleConfiguration/overwriteCurrentRuleConfiguration；规则字段取值是「规则名」而不是数值。
// 只动未锁定的设计规则数据，不改任何器件/走线；dryRun=true 时只读不写。

const A = (typeof __CLI__ !== 'undefined' && __CLI__ && __CLI__.args) || {};
const DRY = A.dryRun === true;
const MM_PER_MIL = 0.0254;
const R = Object.assign({
  widthPower: 20,        // trace_width.default_power_mil
  widthGnd: 24,          // trace_width.default_gnd_mil
  widthDiff: 8,          // trace_width.default_diff_mil
  minPowerMil: 16,       // trace_width.power_branch_min_mil
  minGndMil: 16,
  minDiffMil: 6,         // trace_width.min_mil
  maxTrackMil: 100,      // 上限放宽，避免误伤大电流加粗走线（YAML 默认最大 2.54mm）
  spacingPowerMil: 8,    // clearance.power_signal_mil
  spacingGndMil: 8,
  viaDrillMil: 12,       // via.drill_mil
  viaDiaMil: 24,         // via.diameter_mil
  includeViaRule: true,
}, A.rules || {});
const NAMES = Object.assign({ power: 'PWR', gnd: 'GND', diff: 'DIFF' }, A.classNames || {});
const COLORS = {
  power: { r: 255, g: 0, b: 0, alpha: 1 },
  gnd: { r: 0, g: 160, b: 0, alpha: 1 },
  diff: { r: 0, g: 112, b: 255, alpha: 1 },
};

const out = {
  ok: false,
  dryRun: DRY,
  classes: [],
  ruleConfig: { name: null, overwritten: false, addedRules: [] },
  netRulesWritten: false,
  verified: null,
  notes: [],
};

// ============ 0) 读网表（与 make-engine-config.js 同款启发式） ============
let comps = [];
try { comps = (await eda.pcb_PrimitiveComponent.getAll()) || []; } catch (e) { out.notes.push('读器件失败: ' + e.message); }
const netDesignators = {};
for (const c of comps) {
  let ps = [];
  try { ps = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.primitiveId)) || []; } catch (e) {}
  for (const p of ps) {
    if (!p.net) continue;
    if (!netDesignators[p.net]) netDesignators[p.net] = new Set();
    netDesignators[p.net].add(c.designator);
  }
}
function isGroundNet(net) {
  const n = (net || '').toUpperCase();
  return ['GND', 'VSS', 'VEE', 'AGND', 'DGND', 'PGND'].includes(n);
}
function isPowerNet(net) {
  const n = (net || '').toUpperCase();
  if (isGroundNet(n)) return false;
  if (/(VBUS|VCC|VDD|VIN|VOUT|PWR|BAT|VREF|5V|3V3|3\.3V)/.test(n)) return true;
  if (/^\+/.test(net || '')) return true;
  const des = netDesignators[net] || new Set();
  return des.size >= 4;
}
function findDiffPairs() {
  const nets = Object.keys(netDesignators);
  const pairs = [];
  const used = new Set();
  for (const n of nets) {
    if (used.has(n)) continue;
    const base = n.replace(/[_\-]?[PN]$/i, '').replace(/[_\-]?[+\-]$/, '');
    for (const m of nets) {
      if (m === n || used.has(m)) continue;
      const mb = m.replace(/[_\-]?[PN]$/i, '').replace(/[_\-]?[+\-]$/, '');
      if (mb === base && base !== n && base !== m) { pairs.push([n, m]); used.add(n); used.add(m); break; }
    }
  }
  return pairs;
}

const powerNets = [], gndNets = [];
for (const net of Object.keys(netDesignators)) {
  if (isGroundNet(net)) gndNets.push(net);
  else if (isPowerNet(net)) powerNets.push(net);
}
const diffPairs = findDiffPairs();
const diffNets = [];
for (const [a, b] of diffPairs) {
  for (const n of [a, b]) {
    if (!isGroundNet(n) && !isPowerNet(n) && !diffNets.includes(n)) diffNets.push(n);
  }
}

const trackRule = (mil) => `Banshu_Track_${mil}mil`;
const spacingRule = (mil) => `Banshu_Spacing_${mil}mil`;
const viaRuleName = `Banshu_Via_${R.viaDrillMil}_${R.viaDiaMil}`;

const plan = [];
if (powerNets.length) {
  plan.push({ key: 'power', name: NAMES.power, nets: powerNets, widthMil: R.widthPower, minMil: R.minPowerMil,
              spacingMil: R.spacingPowerMil, trackRule: trackRule(R.widthPower), spacingRule: spacingRule(R.spacingPowerMil),
              viaRule: R.includeViaRule ? viaRuleName : null, color: COLORS.power });
}
if (gndNets.length) {
  plan.push({ key: 'gnd', name: NAMES.gnd, nets: gndNets, widthMil: R.widthGnd, minMil: R.minGndMil,
              spacingMil: R.spacingGndMil, trackRule: trackRule(R.widthGnd), spacingRule: spacingRule(R.spacingGndMil),
              viaRule: R.includeViaRule ? viaRuleName : null, color: COLORS.gnd });
}
if (diffNets.length) {
  plan.push({ key: 'diff', name: NAMES.diff, nets: diffNets, widthMil: R.widthDiff, minMil: R.minDiffMil,
              spacingMil: null, trackRule: trackRule(R.widthDiff), spacingRule: null,
              viaRule: null, color: COLORS.diff });
}
if (A.applySpacing === false) {
  for (const c of plan) c.spacingRule = null;
}
if (!plan.length) {
  out.notes.push('网表里没有识别到电源/地/差分网络，未创建网络类');
  return out;
}

// ============ 1) 设计规则配置：写入 Banshu_* 命名规则 ============
// 浮点容差比较：EDA 回写会把 0.6096 存成 0.6095999999999999，不能直接 JSON 比较
function deepClose(a, b) {
  if (typeof a === 'number' && typeof b === 'number') return Math.abs(a - b) <= 1e-6;
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) if (!deepClose(a[i], b[i])) return false;
    return true;
  }
  if (a && b && typeof a === 'object' && typeof b === 'object') {
    const ka = Object.keys(a), kb = Object.keys(b);
    if (ka.length !== kb.length) return false;
    for (const k of ka) { if (!(k in b) || !deepClose(a[k], b[k])) return false; }
    return true;
  }
  return a === b;
}
const addedRules = [];
let cfgName = null;
let cfgDirty = false;
try {
  const cur = await eda.pcb_Drc.getCurrentRuleConfiguration();
  if (!cur || !cur.config) throw new Error('getCurrentRuleConfiguration 返回空');
  cfgName = cur.name;
  out.ruleConfig.name = cfgName;
  const cfg = JSON.parse(JSON.stringify(cur.config));

  // 1.1 Track 规则
  cfg['Physics'] = cfg['Physics'] || {};
  cfg['Physics']['Track'] = cfg['Physics']['Track'] || {};
  for (const c of plan) {
    const name = c.trackRule;
    const obj = {
      editName: name, unit: 'mm', isSetDefault: false,
      form: { status: 1, data: { 1: {
        minValue: Number((c.minMil * MM_PER_MIL).toFixed(4)),
        defaultValue: Number((c.widthMil * MM_PER_MIL).toFixed(4)),
        maxValue: Number((R.maxTrackMil * MM_PER_MIL).toFixed(4)),
      } } },
    };
    if (!deepClose(cfg['Physics']['Track'][name], obj)) {
      cfg['Physics']['Track'][name] = obj;
      cfgDirty = true;
      if (!addedRules.some(r => r.type === 'Track' && r.name === name)) {
        addedRules.push({ type: 'Track', name, detail: `min ${c.minMil} / default ${c.widthMil} / max ${R.maxTrackMil} mil` });
      }
    }
  }

  // 1.2 间距规则：克隆 copperThickness1oz，把每个间距抬到不低于 classes 所需 mil
  const spacingNeed = {};
  for (const c of plan) {
    if (A.applySpacing === false || !c.spacingMil) continue;
    spacingNeed[c.spacingRule] = Math.max(spacingNeed[c.spacingRule] || 0, c.spacingMil);
  }
  const safeSpacing = cfg['Spacing'] && cfg['Spacing']['Safe Spacing'];
  if (safeSpacing) {
    const baseKey = Object.keys(safeSpacing).find(k => safeSpacing[k] && safeSpacing[k].tables) || Object.keys(safeSpacing)[0];
    const base = baseKey ? safeSpacing[baseKey] : null;
    for (const ruleName of Object.keys(spacingNeed)) {
      const needMm = spacingNeed[ruleName] * MM_PER_MIL;
      if (!base) { out.notes.push('规则配置里找不到 Safe Spacing 基准表，跳过 ' + ruleName); continue; }
      const obj = JSON.parse(JSON.stringify(base));
      obj.editName = ruleName;
      obj.isSetDefault = false;
      const bump = (tbl) => {
        if (!Array.isArray(tbl)) return;
        for (const row of tbl) {
          if (!Array.isArray(row)) continue;
          for (let i = 0; i < row.length; i++) {
            if (typeof row[i] === 'number' && row[i] < needMm) row[i] = Number(needMm.toFixed(6));
          }
        }
      };
      if (obj.tables) for (const k of Object.keys(obj.tables)) bump(obj.tables[k] && obj.tables[k].content);
      if (Array.isArray(obj.table)) bump(obj.table);
      if (!deepClose(safeSpacing[ruleName], obj)) {
        safeSpacing[ruleName] = obj;
        cfgDirty = true;
        if (!addedRules.some(r => r.type === 'Safe Spacing' && r.name === ruleName)) {
          addedRules.push({ type: 'Safe Spacing', name: ruleName, detail: `所有间距 ≥ ${spacingNeed[ruleName]}mil (${needMm.toFixed(4)}mm)` });
        }
      }
    }
  } else {
    out.notes.push('规则配置缺 Spacing.Safe Spacing，跳过间距规则');
  }

  // 1.3 过孔规则（可选）：克隆 viaSize 并写入 YAML 的钻孔/外径
  if (R.includeViaRule) {
    const viaSizes = cfg['Physics'] && cfg['Physics']['Via Size'];
    const baseVia = viaSizes && (viaSizes['viaSize'] || viaSizes[Object.keys(viaSizes)[0]]);
    if (baseVia) {
      const obj = JSON.parse(JSON.stringify(baseVia));
      obj.editName = viaRuleName;
      obj.isSetDefault = false;
      obj.form = obj.form || {};
      obj.form.viaOuterdiameterDefault = Number((R.viaDiaMil * MM_PER_MIL).toFixed(4));
      obj.form.viaInnerdiameterDefault = Number((R.viaDrillMil * MM_PER_MIL).toFixed(4));
      if (typeof obj.form.viaOuterdiameterMin === 'number') {
        obj.form.viaOuterdiameterMin = Math.min(obj.form.viaOuterdiameterMin, obj.form.viaOuterdiameterDefault);
      }
      if (typeof obj.form.viaInnerdiameterMin === 'number') {
        obj.form.viaInnerdiameterMin = Math.min(obj.form.viaInnerdiameterMin, obj.form.viaInnerdiameterDefault);
      }
      if (!deepClose(viaSizes[viaRuleName], obj)) {
        viaSizes[viaRuleName] = obj;
        cfgDirty = true;
        if (!addedRules.some(r => r.type === 'Via Size' && r.name === viaRuleName)) {
          addedRules.push({ type: 'Via Size', name: viaRuleName, detail: `钻 ${R.viaDrillMil}mil / 外径 ${R.viaDiaMil}mil` });
        }
      }
    } else {
      out.notes.push('规则配置缺 Physics.Via Size，跳过过孔规则');
    }
  }

  out.ruleConfig.addedRules = addedRules;
  if (cfgDirty && !DRY) {
    const saved = await eda.pcb_Drc.overwriteCurrentRuleConfiguration(cfg);
    out.ruleConfig.overwritten = !!saved;
    if (!saved) out.notes.push('overwriteCurrentRuleConfiguration 返回 false');
  } else if (cfgDirty && DRY) {
    out.notes.push('dryRun：将新增/更新 ' + addedRules.length + ' 条命名规则，未写入');
  }
} catch (e) {
  out.notes.push('规则配置处理失败: ' + e.message);
}

// ============ 2) 创建/复用网络类 ============
try {
  let existing = [];
  try { existing = (await eda.pcb_Drc.getAllNetClasses()) || []; } catch (e) {}
  for (const c of plan) {
    const ex = existing.find(x => x && x.name === c.name);
    const exNets = ex && Array.isArray(ex.nets) ? ex.nets : [];
    const missing = c.nets.filter(n => !exNets.includes(n));
    const extra = exNets.filter(n => !c.nets.includes(n));
    c.status = ex ? (missing.length ? 'reuse+add' : 'reuse') : 'created';
    if (!ex) {
      if (!DRY) {
        const ok = await eda.pcb_Drc.createNetClass(c.name, c.nets, c.color);
        if (!ok) { c.status = 'create-failed'; out.notes.push(`创建网络类 ${c.name} 返回 false`); }
      }
    } else if (missing.length) {
      if (!DRY) {
        const ok = await eda.pcb_Drc.addNetToNetClass(c.name, missing);
        if (!ok) { c.status = 'add-failed'; out.notes.push(`向 ${c.name} 追加网络返回 false`); }
      }
    }
    if (extra.length && A.prune === true) {
      if (!DRY) {
        for (const n of extra) {
          try { await eda.pcb_Drc.removeNetFromNetClass(c.name, n); } catch (e) {}
        }
      }
      c.status = 'reuse+pruned';
    } else if (extra.length) {
      out.notes.push(`网络类 ${c.name} 已有其它成员未被移除：${extra.join(', ')}（设 prune:true 可清理）`);
    }
  }
} catch (e) {
  out.notes.push('网络类处理失败: ' + e.message);
}

// ============ 3) 给网络类 + sub 成员写规则引用 ============
try {
  const netRules = (await eda.pcb_Drc.getNetRules()) || [];
  for (const c of plan) {
    const entry = netRules.find(x => x && x.type === 'netClass' && x.name === c.name);
    if (!entry) { out.notes.push(`getNetRules 里找不到网络类 ${c.name}`); continue; }
    const apply = (obj) => {
      obj['Track'] = c.trackRule;
      if (c.spacingRule) obj['Safe Spacing'] = c.spacingRule;
      if (c.viaRule) obj['Via Size'] = c.viaRule;
    };
    apply(entry);
    for (const s of (entry.sub || [])) apply(s);
  }
  if (!DRY) {
    const ok = await eda.pcb_Drc.overwriteNetRules(netRules);
    out.netRulesWritten = !!ok;
    if (!ok) out.notes.push('overwriteNetRules 返回 false');
  } else {
    out.notes.push('dryRun：将把规则引用写入网络类及其 sub 成员，未写入');
  }
} catch (e) {
  out.notes.push('写网络规则失败: ' + e.message);
}

// ============ 4) 读回核对 ============
const classReport = plan.map(c => ({
  name: c.name, key: c.key, netsCount: c.nets.length, nets: c.nets,
  widthMil: c.widthMil, minMil: c.minMil, trackRule: c.trackRule,
  spacingRule: c.spacingRule, viaRule: c.viaRule, status: c.status,
}));
out.classes = classReport;

if (!DRY) {
  const mismatches = [];
  try {
    const cfgNow = await eda.pcb_Drc.getCurrentRuleConfiguration();
    const cc = (cfgNow && cfgNow.config) || {};
    for (const c of plan) {
      if (!cc['Physics'] || !cc['Physics']['Track'] || !cc['Physics']['Track'][c.trackRule]) {
        mismatches.push(`配置缺 Track 规则 ${c.trackRule}`);
      }
      if (c.spacingRule && !(cc['Spacing'] && cc['Spacing']['Safe Spacing'] && cc['Spacing']['Safe Spacing'][c.spacingRule])) {
        mismatches.push(`配置缺 Spacing 规则 ${c.spacingRule}`);
      }
      if (c.viaRule && !(cc['Physics'] && cc['Physics']['Via Size'] && cc['Physics']['Via Size'][c.viaRule])) {
        mismatches.push(`配置缺 Via Size 规则 ${c.viaRule}`);
      }
    }
    const nr = (await eda.pcb_Drc.getNetRules()) || [];
    for (const c of plan) {
      const e = nr.find(x => x && x.type === 'netClass' && x.name === c.name);
      if (!e) { mismatches.push(`网络类 ${c.name} 未出现在 netRules`); continue; }
      if (e['Track'] !== c.trackRule) mismatches.push(`${c.name}.Track=${e['Track']} ≠ ${c.trackRule}`);
      if (c.spacingRule && e['Safe Spacing'] !== c.spacingRule) mismatches.push(`${c.name}.Safe Spacing=${e['Safe Spacing']} ≠ ${c.spacingRule}`);
      for (const s of (e.sub || [])) {
        if (s['Track'] !== c.trackRule) mismatches.push(`${c.name}/${s.name}.Track=${s['Track']} ≠ ${c.trackRule}`);
        if (c.spacingRule && s['Safe Spacing'] !== c.spacingRule) mismatches.push(`${c.name}/${s.name}.Safe Spacing=${s['Safe Spacing']} ≠ ${c.spacingRule}`);
      }
    }
    const clsNow = (await eda.pcb_Drc.getAllNetClasses()) || [];
    for (const c of plan) {
      const e = clsNow.find(x => x && x.name === c.name);
      if (!e) mismatches.push(`getAllNetClasses 缺 ${c.name}`);
    }
    out.verified = { ok: mismatches.length === 0, mismatches };
  } catch (e) {
    out.verified = { ok: false, mismatches: ['核对失败: ' + e.message] };
  }
}

out.ok = DRY || (out.verified && out.verified.ok) || false;
if (DRY) {
  // dryRun 不算失败：只要没抛错、计划已产出即可
  out.ok = out.classes.length > 0;
}
return out;
