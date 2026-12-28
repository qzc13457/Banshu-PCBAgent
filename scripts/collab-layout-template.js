// 人机协作布局模板 —— 板叔只摆放未锁定的器件，锁定件坐标不动、作为固定障碍物。
// 用法：本文件为「函数体」格式（invoke --code-file 会把它包进 async function run(){...}）。
// 使用前把「未锁定器件的目标坐标」按位号填进 layout 对象；锁定件不要出现在 layout 里。

// 1) 读取全部器件，区分锁定件（人已定）与未锁定件（待 AI 布局）
const comps = await eda.pcb_PrimitiveComponent.getAll();
const byDes = {};
for (const c of comps) byDes[c.designator] = c;

const locked = comps.filter(c => c.primitiveLock);
const free   = comps.filter(c => !c.primitiveLock);

// 2) 目标坐标（仅未锁定件）。单位：mil。坐标需满足：
//    - 距板边 >= 40mil
//    - courtyard 不重叠（0603 同类 >= 0.2mm，细间距 IC 间 >= 0.3~0.5mm）
//    - 优先贴归属 IC 的功能脚（去耦电容贴电源脚、分压电阻贴信号脚、LED 限流贴输出脚）
const layout = {
  // 示例（按实际位号填写）：
  // C1: { x: 580, y: -720 },   // VBUS 去耦，贴 U1 电源脚
  // R1: { x: 850, y: -720 },   // PROG，贴 U1 pad2
  // D2: { x: 1380, y: -520 },  // 呼吸灯，贴 U2 输出脚
};

const results = [];
const moved = [];
for (const des of Object.keys(layout)) {
  const c = byDes[des];
  if (!c) { results.push({ des, err: 'not found' }); continue; }
  if (c.primitiveLock) { results.push({ des, skipped: 'locked' }); continue; } // 锁定件绝不移动
  const t = layout[des];
  await eda.pcb_PrimitiveComponent.modify(c.primitiveId, { x: t.x, y: t.y });
  moved.push({ des, from: [Math.round(c.x), Math.round(c.y)], to: [t.x, t.y] });
}

// 3) 返回结果供核对
return {
  total: comps.length,
  locked: locked.map(c => c.designator),
  free: free.map(c => c.designator),
  moved,
  results,
};
