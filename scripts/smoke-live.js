// smoke-live.js —— 真机 API 冒烟探测（只读，不改任何图元）。
// 用法：invoke --session <id> --code-file scripts/smoke-live.js [--args '{"openPcb":true}']
// 返回：{ ok, project, pcb, counts, checks:[{name, ok, critical, note}], missingCritical, missingOptional, notes }
// 说明：在任何 EDA 脚本首跑前先跑它，确认当前客户端版本的 API 是否存在、返回结构是否非空。
//       不传 args 时默认会等工程就绪；若当前没有激活的 PCB 且 args.openPcb !== false，会自动打开工程内第一块 PCB。

const A = (typeof __CLI__ !== 'undefined' && __CLI__ && __CLI__.args) || {};
const out = {
  ok: false,
  project: null,
  pcb: null,
  counts: {},
  checks: [],
  missingCritical: [],
  missingOptional: [],
  notes: [],
};

function record(name, ok, critical, note) {
  out.checks.push({ name, ok: !!ok, critical: !!critical, note: note || '' });
  if (!ok) (critical ? out.missingCritical : out.missingOptional).push(name);
}

async function probe(name, critical, fn) {
  try {
    const note = await fn();
    record(name, true, critical, note);
  } catch (e) {
    record(name, false, critical, (e && e.message) || String(e));
  }
}

// 0) 工程与 PCB 文档
try {
  await probe('dmt_Project.getCurrentProjectInfo', true, async () => {
    const info = await eda.dmt_Project.getCurrentProjectInfo();
    if (!info || !info.uuid) throw new Error('返回为空');
    out.project = { name: info.friendlyName || info.name, uuid: info.uuid };
    return out.project.name || '';
  });
  await probe('dmt_Project.waitForReady', true, async () => {
    await eda.dmt_Project.waitForReady();
    return '工程就绪';
  });

  let pcbs = [];
  await probe('dmt_Pcb.getAllPcbsInfo', true, async () => {
    pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || [];
    return 'PCB 数 ' + pcbs.length;
  });

  await probe('dmt_EditorControl.getCurrentPcbInfo', false, async () => {
    const cur = await eda.dmt_Pcb.getCurrentPcbInfo();
    return cur ? cur.uuid + ' / ' + cur.name : '当前无激活 PCB';
  });

  // 若当前无激活 PCB，尝试打开第一块（只影响画布焦点，不改数据）
  if (A.openPcb !== false && pcbs.length > 0) {
    try {
      const cur = await eda.dmt_Pcb.getCurrentPcbInfo();
      if (!cur) {
        await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
        await eda.dmt_EditorControl.waitForDocumentReady(pcbs[0].uuid, 60000);
        out.notes.push('已自动打开 PCB：' + pcbs[0].name);
      }
      const cur2 = await eda.dmt_Pcb.getCurrentPcbInfo();
      if (cur2) out.pcb = { uuid: cur2.uuid, name: cur2.name };
    } catch (e) {
      out.notes.push('打开 PCB 失败：' + e.message);
    }
  }
  await probe('dmt_EditorControl.waitForDocumentReady', false, async () => {
    if (out.pcb) await eda.dmt_EditorControl.waitForDocumentReady(out.pcb.uuid, 30000);
    return out.pcb ? '就绪' : '无激活 PCB，跳过';
  });
} catch (e) {
  out.notes.push('工程探测失败：' + e.message);
}

// 1) 读取类 API：存在性 + 返回结构
await probe('pcb_PrimitiveComponent.getAll', true, async () => {
  const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
  out.counts.components = comps.length;
  if (!comps.length) throw new Error('返回空数组（当前可能未打开 PCB 文档）');
  const c = comps[0];
  return '示例 ' + c.designator + ' / ' + ((c.footprint && c.footprint.name) || '?');
});

await probe('pcb_PrimitiveComponent.getAllPinsByPrimitiveId', true, async () => {
  const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
  if (!comps.length) throw new Error('无器件');
  const pins = (await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(comps[0].primitiveId)) || [];
  out.counts.samplePins = pins.length;
  if (!pins.length) throw new Error('示例器件无引脚');
  const p = pins[0];
  return '字段 ' + Object.keys(p).slice(0, 8).join(',');
});

await probe('pcb_PrimitiveComponent.modify', false, async () => {
  if (typeof eda.pcb_PrimitiveComponent.modify !== 'function') throw new Error('无此方法');
  return '存在（未调用）';
});

await probe('pcb_PrimitivePad.getAll + getState_Pad', true, async () => {
  const pads = (await eda.pcb_PrimitivePad.getAll()) || [];
  out.counts.pads = pads.length;
  if (!pads.length) throw new Error('无焊盘');
  const sample = pads.find(p => typeof p.getState_Pad === 'function') || pads[0];
  const shape = typeof sample.getState_Pad === 'function' ? sample.getState_Pad() : null;
  if (!Array.isArray(shape)) throw new Error('getState_Pad 未返回数组');
  return '示例形状 ' + JSON.stringify(shape).slice(0, 40);
});

await probe('pcb_PrimitiveLine.getAll', true, async () => {
  const lines = (await eda.pcb_PrimitiveLine.getAll()) || [];
  out.counts.lines = lines.length;
  if (lines.length) {
    const l = lines[0];
    const keys = Object.keys(l);
    out.notes.push('line 字段：' + keys.slice(0, 14).join(','));
    if (l.width === undefined) out.notes.push('line.width 为 undefined，疑为 lineWidth=' + l.lineWidth);
  }
  return '线段数 ' + lines.length;
});

await probe('pcb_PrimitiveTrack.getAll', false, async () => {
  if (!eda.pcb_PrimitiveTrack || typeof eda.pcb_PrimitiveTrack.getAll !== 'function') {
    throw new Error('API 不存在（走线可能都在 pcb_PrimitiveLine）');
  }
  const tracks = (await eda.pcb_PrimitiveTrack.getAll()) || [];
  out.counts.tracks = tracks.length;
  return 'track 数 ' + tracks.length;
});

await probe('pcb_PrimitiveVia.getAll', true, async () => {
  const vias = (await eda.pcb_PrimitiveVia.getAll()) || [];
  out.counts.vias = vias.length;
  return '过孔数 ' + vias.length;
});

await probe('pcb_PrimitiveRegion.getAll', false, async () => {
  const regions = (await eda.pcb_PrimitiveRegion.getAll()) || [];
  out.counts.regions = regions.length;
  return '铜皮区 ' + regions.length;
});

await probe('pcb_PrimitivePolyline.getAll', true, async () => {
  const pls = (await eda.pcb_PrimitivePolyline.getAll()) || [];
  out.counts.polylines = pls.length;
  if (!pls.length) throw new Error('无折线（板框可能缺失）');
  const p0 = pls[0];
  out.notes.push('polyline 字段：' + Object.keys(p0).slice(0, 12).join(','));
  return '折线数 ' + pls.length;
});

await probe('pcb_PrimitiveString.getAll + getState_Text', false, async () => {
  const strs = (await eda.pcb_PrimitiveString.getAll()) || [];
  out.counts.strings = strs.length;
  if (!strs.length) return '无丝印文本';
  const s0 = strs[0];
  const txt = typeof s0.getState_Text === 'function' ? s0.getState_Text() : '(无 getState_Text)';
  if (typeof s0.getState_Text !== 'function') throw new Error('getState_Text 不存在');
  return '示例文本 ' + JSON.stringify(txt);
});

await probe('pcb_PrimitiveSlot.getAll', false, async () => {
  if (!eda.pcb_PrimitiveSlot || typeof eda.pcb_PrimitiveSlot.getAll !== 'function') {
    throw new Error('API 不存在（V4.1.140 无此对象；槽孔信息仅能从 DRC 违规读到）');
  }
  const slots = (await eda.pcb_PrimitiveSlot.getAll()) || [];
  out.counts.slots = slots.length;
  return '槽孔数 ' + slots.length;
});

await probe('pcb_PrimitivePour.create / rebuildAllCopperRegions', false, async () => {
  if (!eda.pcb_PrimitivePour) throw new Error('pcb_PrimitivePour 不存在');
  if (typeof eda.pcb_PrimitivePour.create !== 'function') throw new Error('create 不存在');
  if (typeof eda.pcb_PrimitivePour.rebuildAllCopperRegions !== 'function') throw new Error('rebuildAllCopperRegions 不存在');
  return '存在（未调用）';
});

await probe('pcb_Net.getNetlist', true, async () => {
  const net = await eda.pcb_Net.getNetlist();
  if (!net) throw new Error('返回空');
  if (typeof net === 'string') {
    out.counts.netlistChars = net.length;
    out.notes.push('netlist 为字符串（Protel2 文本），长度 ' + net.length);
    return '字符串 ' + net.length + ' 字符';
  }
  out.counts.netlistNets = Array.isArray(net) ? net.length : (net.nets ? net.nets.length : Object.keys(net).length);
  out.notes.push('netlist 类型：' + (Array.isArray(net) ? 'array' : typeof net));
  return '网络条目 ' + out.counts.netlistNets;
});

await probe('pcb_Layer.getAllLayers', true, async () => {
  const layers = (await eda.pcb_Layer.getAllLayers()) || [];
  out.counts.layers = layers.length;
  if (!layers.length) throw new Error('层列表为空');
  return '层数 ' + layers.length;
});

// 2) 布线作业 API
await probe('pcb_Document.startAutoRouting / getAutoJobStatus', true, async () => {
  if (!eda.pcb_Document) throw new Error('pcb_Document 不存在');
  if (typeof eda.pcb_Document.startAutoRouting !== 'function') throw new Error('startAutoRouting 不存在');
  if (typeof eda.pcb_Document.getAutoJobStatus !== 'function') throw new Error('getAutoJobStatus 不存在');
  return '存在（未调用）';
});

// 3) DRC 与规则 API（apply-rules.js 依赖）
await probe('pcb_Drc.check / getDrcResult', true, async () => {
  if (!eda.pcb_Drc) throw new Error('pcb_Drc 不存在');
  if (typeof eda.pcb_Drc.check !== 'function') throw new Error('check 不存在');
  if (typeof eda.pcb_Drc.getDrcResult !== 'function') throw new Error('getDrcResult 不存在');
  return '存在（未调用）';
});

await probe('pcb_Drc.getCurrentRuleConfiguration', true, async () => {
  const cfg = await eda.pcb_Drc.getCurrentRuleConfiguration();
  if (!cfg || !cfg.config) throw new Error('返回无 config');
  out.notes.push('当前规则配置：' + cfg.name + '；顶层键 ' + Object.keys(cfg.config).join('/'));
  return cfg.name;
});

await probe('pcb_Drc.overwriteCurrentRuleConfiguration', true, async () => {
  if (typeof eda.pcb_Drc.overwriteCurrentRuleConfiguration !== 'function') throw new Error('不存在');
  return '存在（未调用）';
});

await probe('pcb_Drc.getNetRules / overwriteNetRules', true, async () => {
  const nr = await eda.pcb_Drc.getNetRules();
  if (!Array.isArray(nr)) throw new Error('getNetRules 非数组');
  out.counts.netRules = nr.length;
  const cls = nr.find(x => x.type === 'netClass');
  const net = nr.find(x => x.type === 'net');
  out.notes.push('netRules 示例：' + JSON.stringify(net || cls || nr[0]).slice(0, 260));
  return '条目 ' + nr.length;
});

await probe('pcb_Drc.createNetClass / addNetToNetClass / getAllNetClasses', true, async () => {
  if (typeof eda.pcb_Drc.createNetClass !== 'function') throw new Error('createNetClass 不存在');
  if (typeof eda.pcb_Drc.addNetToNetClass !== 'function') throw new Error('addNetToNetClass 不存在');
  const classes = (await eda.pcb_Drc.getAllNetClasses()) || [];
  out.counts.netClasses = classes.length;
  return '现有网络类 ' + classes.length;
});

await probe('pcb_Drc.getNetByNetRules / getRegionRules', false, async () => {
  const nb = await eda.pcb_Drc.getNetByNetRules();
  const rr = await eda.pcb_Drc.getRegionRules();
  return 'netByNet 键 ' + Object.keys(nb || {}).join('/') + '；regionRules ' + (rr || []).length;
});

await probe('pcb_Drc.getAllDifferentialPairs', false, async () => {
  if (typeof eda.pcb_Drc.getAllDifferentialPairs !== 'function') throw new Error('不存在');
  const dp = (await eda.pcb_Drc.getAllDifferentialPairs()) || [];
  return '差分对 ' + dp.length;
});

// 4) 渲染 / 落盘
await probe('dmt_EditorControl.getCurrentRenderedAreaImage', true, async () => {
  const blob = await eda.dmt_EditorControl.getCurrentRenderedAreaImage();
  if (!blob) throw new Error('返回 null（可能画布未渲染或焦点不在 PCB）');
  return 'blob size=' + blob.size + ' type=' + blob.type;
});

await probe('sys_FileSystem.saveFileToFileSystem', true, async () => {
  if (!eda.sys_FileSystem || typeof eda.sys_FileSystem.saveFileToFileSystem !== 'function') {
    throw new Error('不存在');
  }
  return '存在（未调用）';
});

await probe('pcb_MathPolygon.createPolygon', false, async () => {
  if (!eda.pcb_MathPolygon || typeof eda.pcb_MathPolygon.createPolygon !== 'function') throw new Error('不存在');
  const p = eda.pcb_MathPolygon.createPolygon(['R', 0, 0, 1000, 1000, 0, 0]);
  return '示例 ' + JSON.stringify(p).slice(0, 60);
});

// 5) 原理图 Source API（做原理图时才需要）
await probe('sch_SourcePrimitiveComponent / Wire / Attribute', false, async () => {
  const ok = !!(eda.sch_SourcePrimitiveComponent && eda.sch_SourcePrimitiveWire && eda.sch_SourcePrimitiveAttribute);
  if (!ok) throw new Error('部分类不存在');
  return '存在';
});

out.ok = out.missingCritical.length === 0;
return out;
