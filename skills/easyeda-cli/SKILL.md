---
name: easyeda-cli
description: >-
  Drive the JLCEDA Pro (嘉立创EDA专业版, lceda-pro) desktop client through its
  built-in CLI. Self-contained tool manual bundled inside the "板叔" PCB design
  expert so it can operate the EDA client without relying on a separately
  installed skill. Covers detection, sessions, invoke, Source APIs for
  schematic, the PCB placement/routing job model, and Gerber/BOM export.
---

# JLCEDA Pro CLI — 板叔自带的 EDA 操作手册

本 Skill 是「板叔」专家包自带的工具手册，让板叔在不依赖外部 skill 的情况下，能直接通过命令行驱动嘉立创 EDA 专业版完成原理图、PCB 与打样文件导出。

> **权威来源永远是已安装客户端的 `--help` 与 `doc` 输出，而非本文件。**
> 命令、选项、API 会随版本变化。任何 API 签名、枚举、文件格式字段，在用之前都必须用 `doc` 命令向本地客户端核实。

---

## 1. 环境探测（每次会话开工必做）

不要假设安装路径，也不要假设命令在 `PATH` 上。先跑只读探测脚本（本专家包自带，位于 `<expert>/scripts/`）：

```bash
# Windows Git Bash / macOS / Linux（推荐）
bash "<expert>/scripts/detect-easyeda-cli.sh"
```

```powershell
# 原生 PowerShell
powershell -NoProfile -ExecutionPolicy Bypass -File "<expert>\scripts\detect-easyeda-cli.ps1"
```

探测结果关键字段：`ok`、`distribution`（`lceda-pro` 为大陆版）、`edition`、`installDir`、`executable`、`command`、`onPath`、`version`、`warnings`。

**决策规则：**

1. `ok:false` → 停止，请用户安装桌面客户端（大陆版从 lceda.cn 下载）；**绝不自行下载安装**。
2. `ok:true` → 记录 `executable`（绝对路径）与 `version`。`onPath:true` 直接写 `lceda-pro`；`onPath:false` 用带引号的绝对路径。
3. `ambiguous:true` → 两个版本并存，问用户驱动哪一个，绝不混用会话。
4. `version` 低于 4.1.70 → CLI 不支持，请用户升级。
5. `warnings` 非空 → 逐条阅读并遵守。
6. 每次新会话都要重跑探测。

**确认运行环境与模式：**

```bash
"<executable>" doctor        # 桥接是否连通（connected / versionMatch）
"<executable>" mode query    # ONLINE | HALF_OFFLINE | OFFLINE
```

- `connected:false` → 编辑器没在运行，用 `open` 建会话或让用户打开客户端。
- **半离线（HALF_OFFLINE）模式才能用本地文件系统与落盘导出**；在线模式工程在云端。
- 切换到半离线：`"<executable>" mode switch --target half_offline`

---

## 2. 会话与 invoke

一条编辑器窗口 = 一个会话。核心命令（`lceda-pro` 为大陆版，`easyeda-pro` 为国际版，按探测结果替换）：

| 用途 | 命令 |
| --- | --- |
| 打开会话 | `"<exe>" open --path "<project>.eprj3" --headless false` |
| 列出会话 | `"<exe>" session list` |
| 关闭会话 | `"<exe>" session close --session <id> --destroy` |
| 执行 JS | `"<exe>" invoke --session <id> --code-file <js>` |
| 查 API | `"<exe>" doc api --class-name <Class>` |
| 查格式 | `"<exe>" doc format --class-name <Type>` |
| 校验源码 | `"<exe>" format validate --file <file>` |

`invoke` 要点：

- 返回统一 JSON 信封：**先看顶层 `ok`**，失败读 `error.code`/`error.message`。
- `--code-file` 传文件（或 `-` 传 stdin），大代码别内联（Windows 命令行 ~32KB 上限）。
- 脚本内是 **async 函数体**，用 `return`/`await`，返回值序列化为 JSON。
- **`invoke` 的 `ok:true` 只代表 JS 跑完了，不代表业务成功**——必须检查 `value`，业务失败在脚本里 `throw`。
- `--args '{"k":"v"}'` 传入的对象在脚本里是 `__CLI__.args`。
- `--timeout` 单位 ms（1-86400000），默认 60000。

**脚本内调用 API 用全局对象 `eda`（不是 `require`）。** 例如 `eda.sch_SourcePrimitiveWire`、`eda.dmt_Project`、`eda.pcb_MathPolygon`。

---

## 3. 原理图：优先用 Source API

Source API 直接操作工程源码数据，无需目标页打开，比 canvas API 快很多。核心类（`callPath` = `eda.<callPath>`）：

| Class | callPath | 典型用途 |
| --- | --- | --- |
| `SCH_SourcePrimitiveComponent` | `sch_SourcePrimitiveComponent` | `add`（需 `libraryUuid`+`name`）、`update`、`replace`、`remove` |
| `SCH_SourcePrimitiveWire` | `sch_SourcePrimitiveWire` | `add`、`remove`、`removePinWires` |
| `SCH_SourcePrimitiveAttribute` | `sch_SourcePrimitiveAttribute` | `addNetLabel`、`updateNetLabel`、`removeNetLabel` |
| `SCH_SourcePin` | `sch_SourcePin` | `getGeometry`（拿到引脚 side/length/direction） |
| `SCH_SourceDocument` | `sch_SourceDocument` | `waitForPersistReady`、`getPersistState` |

**寻址三要素**（每个 Source 调用都要带，无"当前页"隐含概念）：

```javascript
const projectId = (await eda.dmt_Project.getCurrentProjectInfo()).uuid;
const schematic = (await eda.dmt_Schematic.getAllSchematicsInfo())[0];
const page = schematic.page[0];
const identity = { projectId, schematicName: schematic.name, pageName: page.name };
```

**写操作：await 调用，再 await 正确的屏障。**

```javascript
const res = await eda.sch_SourcePrimitiveWire.add({ ...identity, line: [[0,0],[100,0]], net: 'GND' });
if (!res.ok) throw new Error(`${res.error.code}: ${res.error.message}`);

// 磁盘新鲜度（落盘前）—— .eprj3 文件夹工程有效
await eda.sch_SourceDocument.waitForPersistReady({ projectId });
// 画布/读模型新鲜度（网表、DRC 前）
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
```

- 网表验证：`getNetlist('Protel2')`（位置参数，非对象）。
- 器件选型：`eda.LIB_Device.search(...)` 返回 `libraryUuid`（系统库）、`name`、`symbolUuid` 与封装。
- 导线端点必须精确重合才相连；仅跨过引脚不连；线段必须水平或垂直；交叉默认不连。
- **同一直线上的器件，引脚 stub 端点不能重合（间距 >100 单位），否则误连。**

---

## 4. PCB：布局布线作业模型

**PCB Source 是 alpha，勿依赖**；用 canvas `PCB_Primitive*` 与作业模型。

流程：

1. `importChanges(undefined, true)` 从原理图导入器件与网络。
2. `startAutoLayout()` 自动布局 → 返回 `jobId`。
3. **先画板框**（自动布线前必须在 Board Outline 层画闭合板框，否则 `AUTO_ROUTE_FAILED`）：

```javascript
const polygon = eda.pcb_MathPolygon.createPolygon(['R', x, y, w, h, 0, 0]);
await eda.pcb_PrimitivePolyline.create('', 11, polygon, 10, false);  // 11 = Board Outline 层
```

4. `startAutoRouting(...)` 自动布线（带优化规则，见 agent 主文件）。
5. 用 `getAutoJobStatus(jobId)` 轮询到 `completed`，`getAutoJobLog` 核对过孔数/导线数/`violations=0`/无开路网络。

### 4.5 人机协作布局：只动未锁定器件

**核心事实：`startAutoLayout()` 无参数、不尊重锁定件**（会把锁定器件一起重排）。因此协作布局**不调自动布局引擎**，而是读取锁定状态后、用 `modify` 逐个摆放未锁定器件。

- 读锁定状态：`pcb_PrimitiveComponent.getAll()` 返回的器件带 `primitiveLock`（布尔）；也可 `getState_PrimitiveLock`。
- 锁定/解锁：`pcb_PrimitiveComponent.modify(primitiveId, { primitiveLock: true/false })`。
- 移动器件：`pcb_PrimitiveComponent.modify(primitiveId, { x, y, rotation })`。

**AI 只对 `primitiveLock === false` 的器件计算目标坐标并 `modify`；锁定件坐标永不改动、作为固定障碍物。**

```javascript
const comps = await eda.pcb_PrimitiveComponent.getAll();
const locked = comps.filter(c => c.primitiveLock);      // 人已定的关键器件
const free   = comps.filter(c => !c.primitiveLock);     // 待 AI 布局
// 对 free 逐个计算目标坐标（功能归属 + 就近 + courtyard 碰撞检测）
for (const c of free) {
  await eda.pcb_PrimitiveComponent.modify(c.primitiveId, { x: targetX, y: targetY });
}
```

**硬约束**：距板边 ≥40mil；courtyard 不重叠；每个未锁定件优先贴归属 IC 的功能脚；布局后必跑 `PCB_Drc.check` 并把违规转成微调。布线阶段才用 `startAutoRouting`（引擎天然绕开已放置器件）。

---

## 5. 导出交付

- Gerber：导出到本地工程目录，包含铜层（GTL/GBL）、阻焊（GTS/GBS）、丝印（GTO/GBO）、板框（GKO）、钻孔文件。
- BOM：含 LCSC 立创编号。
- 网表：`getNetlist('Protel2')`。
- 导出后**必须回读磁盘验证文件存在且完整**。

---

## 5.5 PCB 设计规则参考（按需查阅）

本 Skill 目录下附带三份知识库全文：

1. **`design-rules-reference.md`**《PCB 设计规则知识库》（26 章 + 5 附录，含布线/电源完整性/信号完整性/高速接口/EMC/安规/热设计/DFM/DFA/DFT/阻焊钢网/评审清单/错误案例/EDA 规则参数表）。
2. **`placement-rules-reference.md`**《PCB 器件布局规则及注意事项》（18 章，专门讲"摆器件"：布局十步法、分区与地规划、courtyard 间距、按器件类型布局、按功能模块模板、电气/热/机械/工艺注意事项、约 120 条评审检查表、30 例常见错误、决策速查表）。
3. **`hardware-design-handbook-reference.md`**《硬件设计规范手册 v2.0》（合订本，覆盖前两份并向上延伸：第 0 部分总则 + 阶段门 G0–G6 + 交付物矩阵 RACI + 18 项设计输入清单 + DFx 目标；第 1–3 部分原理图/布局/布线制造全文；第 4 部分全流程易漏问题约 150 条；第 5 部分六道阶段门检查表总集；第 6 部分 70 例案例库；附录 A–D 速查/模板/术语/标准）。

- **遇到具体领域问题再查对应章节**，不要一次性通读全文：
  - 布局流程/分区/间距 → `placement-rules-reference.md` 第 3–5 章
  - 按器件类型布局（电容/电感/晶振/IC/连接器/天线等）→ 第 6–8 章
  - 按功能模块布局模板（Buck/LDO/DDR/以太网/USB-C/无线/音频等）→ 第 9 章
  - 布局电气/热/机械/工艺注意事项 → 第 10–13 章
  - 布局评审检查表（约 120 条）→ 第 15 章；常见错误 30 例 → 第 16 章；决策速查表 → 第 17 章
  - 线宽载流、间距、走线、过孔、差分对 → `design-rules-reference.md` 第 6 章「布线规则」
  - DDR/PCIe/USB/HDMI/以太网/MIPI 等接口 → `design-rules-reference.md` 第 9 章「高速接口专项规则」
  - 电源去耦、PDN → 第 7 章「电源完整性」；反射/串扰/时序 → 第 8 章「信号完整性」
  - ESD/滤波/接地 → 第 10 章「EMC/EMI」；高压爬电/隔离 → 第 11 章「安规与高压间距」
  - 热设计 → 第 12 章；DFM/DFA/DFT → 第 13/14/15 章
  - DCDC/LDO/ADC/晶振/USB-C 等模块模板 → 附录 A；EDA 规则参数、Gerber 层命名 → 附录 B/C
  - **全流程规范**（阶段门、设计输入清单、DFx 目标、易漏问题、检查表、案例库）→ `hardware-design-handbook-reference.md` 第 0/4/5/6 部分；模块原理图模板 → 第 1.9 节；按器件/功能布局模板 → 第 2.5/2.6 节；叠层/阻抗/DFM/下单模板 → 第 3 部分与附录 B
- 数值冲突时优先级：**器件 Datasheet / 主控 Layout Guide > 板厂工艺能力表 > 知识库通用经验**。
- 核心硬规则的浓缩版已写入 agent 主文件的「设计规则经验区」「布局经验区」与「全流程规范经验区」，常规任务直接用它即可。

## 6. 铁律

1. 从已安装客户端发现，不靠记忆与本文件；`doc` 查询渐进式：`--search` → `--class-name` → `--method-name`，**绝不裸跑 `doc api` / `doc format`**（会倾倒整个命名空间撑爆上下文）。
2. 每个响应检查 `ok`；`invoke` 额外检查 `value`；Source 方法检查自身 `ok` 并 `throw`。
3. 路径一律用正斜杠 `C:/...`，含空格要加引号。
4. 只写进 `SYS_FileSystem.getProjectsPaths()` 返回的工程根目录内。
5. 自己建的会话用完 `session close --session <id> --destroy` 关闭；`origin:user` 的会话绝不关闭。
6. 需要用户决策的值（工程名、导出目标、导出内容）先问，不臆造。
7. 长操作先告知用户并提高 `--timeout`。
8. 不要用 `stop` / `session abort` / `activate`，除非用户明确要求。
9. 无头会话无法导出光追 3D 渲染（`exportImage` 返回 null），视觉确认改用 Gerber 解析或让用户打开客户端看。
10. 大 base64 不要回传（会 502），降分辨率或直接写本地文件。
11. **盲试不过三，超过就请人**：同一问题连续 3 次尝试未解、或修复导致违规数不降反升时，立即回退到最近稳定基线并主动请用户人工接管，不要继续埋头重试。人工改完后读回状态，从人工成果继续剩余工作，不要重头再来。
