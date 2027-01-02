// apply-length.js —— 把 match-length.py 生成的蛇形等长补偿计划写回 EDA（删原直线段 → 建蛇形折线段）。
// 用法：本文件为「函数体」格式（invoke --code-file 会包进 async function run(){...}）。
// 调用前改下面 CONFIG（或 --args 覆盖）；返回 { plans, applied, created, unmatched, dryRun }。
// 输入 JSON：{ plans: [{ pair, shorterNet, delete:{net,layer,x1,y1,x2,y2}, add:[{net,layer,width,x1,y1,x2,y2}] }] }

const CONFIG = {
  planFile: 'D:/22222/JLCP1/tmp/length-plan.json', // match-length.py --plan-out 的输出
  inline: null,          // 也可直接给对象 { plans: [...] }
  matchTol: 1.0,         // 匹配原走线端点的容差（mil，允许方向相反）
  dryRun: false,
  onlyFeasible: true,    // 只应用 feasible=true 的计划（不可行计划交人工）
  deleteOld: true,
  lockNew: false,
};

let data = CONFIG.inline;
if (!data) {
  try {
    const file = await eda.sys_FileSystem.readFileFromFileSystem(CONFIG.planFile);
    if (!file) return { error: '读取失败（文件不存在或无权限）: ' + CONFIG.planFile };
    data = JSON.parse(await file.text());
  } catch (e) {
    return { error: '解析失败: ' + e.message };
  }
}
const plans = (data && data.plans) || [];
if (!plans.length) return { applied: 0, created: 0, unmatched: [], dryRun: CONFIG.dryRun, note: '计划里没有需要补偿的差分对' };

const lines = (await eda.pcb_PrimitiveLine.getAll()) || [];
function lineXY(l) {
  return {
    x1: l.x1 !== undefined ? l.x1 : l.startX,
    y1: l.y1 !== undefined ? l.y1 : l.startY,
    x2: l.x2 !== undefined ? l.x2 : l.endX,
    y2: l.y2 !== undefined ? l.y2 : l.endY,
  };
}
function pidOf(l) {
  if (!l) return null;
  try {
    if (typeof l.getState_PrimitiveId === 'function') return l.getState_PrimitiveId();
    if (typeof l.getState_PrimitiveId === 'undefined' && l.primitiveId !== undefined) return l.primitiveId;
  } catch (e) {}
  return l.primitiveId;
}
function samePt(ax, ay, bx, by, tol) {
  return Math.abs(ax - bx) <= tol && Math.abs(ay - by) <= tol;
}

const applied = [], created = [], unmatched = [], skipped = [];
for (const plan of plans) {
  const del = plan.delete || {};
  if (!plan.feasible && CONFIG.onlyFeasible) {
    skipped.push({ pair: plan.pair, shorterNet: plan.shorterNet, reason: '计划不可行（feasible=false），交人工处理' });
    continue;
  }
  const tol = CONFIG.matchTol;
  const hit = lines.find(l => {
    if ((l.net || '') !== del.net) return false;
    const xy = lineXY(l);
    if (xy.x1 === undefined) return false;
    const fwd = samePt(xy.x1, xy.y1, del.x1, del.y1, tol) && samePt(xy.x2, xy.y2, del.x2, del.y2, tol);
    const rev = samePt(xy.x1, xy.y1, del.x2, del.y2, tol) && samePt(xy.x2, xy.y2, del.x1, del.y1, tol);
    return fwd || rev;
  });
  if (!hit) {
    unmatched.push({ pair: plan.pair, net: del.net, delete: del, reason: '未找到匹配的原直线段（可能已改线，请重新导出 board.json 再生成计划）' });
    continue;
  }
  const item = { pair: plan.pair, shorterNet: plan.shorterNet, deleteId: pidOf(hit), added: 0 };
  if (!CONFIG.dryRun) {
    try {
      if (CONFIG.deleteOld) {
        const delId = pidOf(hit);
        if (!delId) throw new Error('无法取得原走线 primitiveId');
        await eda.pcb_PrimitiveLine.delete([delId]);
      }
      for (const s of (plan.add || [])) {
        try {
          const line = await eda.pcb_PrimitiveLine.create(s.net, s.layer, s.x1, s.y1, s.x2, s.y2, s.width, !!CONFIG.lockNew);
          created.push({ pair: plan.pair, net: s.net, ok: true, primitiveId: line && (line.getState_PrimitiveId ? line.getState_PrimitiveId() : line.primitiveId) });
          item.added++;
        } catch (e) {
          created.push({ pair: plan.pair, net: s.net, ok: false, err: e.message });
        }
      }
      item.applied = true;
    } catch (e) {
      item.applied = false;
      item.err = e.message;
    }
  } else {
    item.added = (plan.add || []).length;
    item.planned = true;
  }
  applied.push(item);
}

return {
  dryRun: CONFIG.dryRun,
  plans: plans.length,
  applied: applied.length,
  created: created.filter(c => c.ok).length,
  createdErrors: created.filter(c => !c.ok),
  unmatched,
  skipped,
  results: applied,
  next: '应用后重跑 board-snapshot.js + match-length.py --check 确认 skew ≤ tolerance，再跑 score-board.py 看总分',
};
