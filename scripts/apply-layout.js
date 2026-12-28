// apply-layout.js —— 把外部布局结果（optimize-layout.py 的 layout-targets.json 或手写坐标表）应用到 EDA。
// 用法：本文件为「函数体」格式（invoke --code-file 会包进 async function run(){...}）。
// 调用前改下面 CONFIG；返回 { applied, skipped, notFound, dryRun }。
// 兼容两种输入格式：
//   1) { moves: [{ designator, to: { x, y } }] }   —— optimize-layout.py 输出
//   2) { U1: { x, y }, C1: { x, y }, ... }          —— 手写坐标映射

const CONFIG = {
  targetsFile: "D:/22222/JLCP1/tmp/layout-targets.json", // 布局结果 JSON 绝对路径
  inline: null,          // 也可直接给对象，如 { C1: { x: 640, y: -760 } }；非空时忽略 targetsFile
  grid: 5,               // 网格吸附（mil）
  onlyUnlocked: true,    // true = 只移动未锁定件（保护人工锁定）
  lockAfter: false,      // 应用后是否锁定
  dryRun: false,         // true 只计算不修改
};

// 1) 读取输入
let data = CONFIG.inline;
if (!data) {
  try {
    const file = await eda.sys_FileSystem.readFileFromFileSystem(CONFIG.targetsFile);
    if (!file) return { error: '读取失败（文件不存在或无权限）: ' + CONFIG.targetsFile };
    const text = await file.text();
    data = JSON.parse(text);
  } catch (e) {
    return { error: '解析失败: ' + e.message };
  }
}
// 2) 归一化成 { designator: {x, y} } 映射
const map = {};
if (Array.isArray(data.moves)) {
  for (const m of data.moves) {
    if (m && m.designator && m.to) map[m.designator] = { x: m.to.x, y: m.to.y };
  }
} else if (data && typeof data === 'object') {
  for (const des of Object.keys(data)) {
    const v = data[des];
    if (v && typeof v.x === 'number' && typeof v.y === 'number') map[des] = { x: v.x, y: v.y };
  }
}
const desList = Object.keys(map);
if (!desList.length) return { error: '输入里没有可用的坐标（需要 moves[] 或 {位号:{x,y}}）' };

// 3) 读器件并应用
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const compByDes = {};
for (const c of comps) compByDes[c.designator] = c;

const snap = (v, g) => Math.round(v / g) * g;
const applied = [], skipped = [], notFound = [];
for (const des of desList) {
  const c = compByDes[des];
  if (!c) { notFound.push(des); continue; }
  if (CONFIG.onlyUnlocked && c.primitiveLock) { skipped.push(des); continue; }
  const x = snap(map[des].x, CONFIG.grid), y = snap(map[des].y, CONFIG.grid);
  const item = { designator: des, from: { x: c.x, y: c.y }, to: { x, y } };
  if (!CONFIG.dryRun) {
    try {
      const prop = { x, y };
      if (CONFIG.lockAfter) prop.primitiveLock = true;
      await eda.pcb_PrimitiveComponent.modify(c.primitiveId, prop);
      item.applied = true;
    } catch (e) { item.applied = false; item.err = e.message; }
  }
  applied.push(item);
}
return { applied, skipped, notFound, dryRun: CONFIG.dryRun, note: '应用后请跑 board-snapshot.js + score-board.py 验证分数变化' };
