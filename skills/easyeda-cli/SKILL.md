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

> 数值规则已抽成机器可读配置 `rules/*.yaml`（线宽-载流表、间距矩阵、过孔、去耦距离、courtyard、DFM 底线、评分权重、布局退火权重），由 `score-board.py` / `optimize-layout.py` / `validate-deliverables.py` 直接读取执行；下面四份知识库全文保留**原理、场景与案例**，数值冲突时以 `rules/*.yaml` 与器件 Datasheet / 板厂能力表为准。

本 Skill 目录下附带四份知识库全文：

1. **`design-rules-reference.md`**《PCB 设计规则知识库》（26 章 + 5 附录，含布线/电源完整性/信号完整性/高速接口/EMC/安规/热设计/DFM/DFA/DFT/阻焊钢网/评审清单/错误案例/EDA 规则参数表）。
2. **`placement-rules-reference.md`**《PCB 器件布局规则及注意事项》（18 章，专门讲"摆器件"：布局十步法、分区与地规划、courtyard 间距、按器件类型布局、按功能模块模板、电气/热/机械/工艺注意事项、约 120 条评审检查表、30 例常见错误、决策速查表）。
3. **`layout-techniques-reference.md`**《PCB 器件布局与 Layout 技巧手册》v1.0（11 章 + 3 附录，讲"手法 How"而非"限值 What"：布局十手法、布线八步、BGA 扇出算式、去耦/DCDC/晶振/MOS 等关键器件技巧、差分/等长/残桩实测数值、反技巧 20 条、救火技巧、EDA 效率、速查卡）。
4. **`hardware-design-handbook-reference.md`**《硬件设计规范手册 v2.0》（合订本，覆盖前两份并向上延伸：第 0 部分总则 + 阶段门 G0–G6 + 交付物矩阵 RACI + 18 项设计输入清单 + DFx 目标；第 1–3 部分原理图/布局/布线制造全文；第 4 部分全流程易漏问题约 150 条；第 5 部分六道阶段门检查表总集；第 6 部分 70 例案例库；附录 A–D 速查/模板/术语/标准）。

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
  - **Layout 手法与技巧**（十手法、布线八步、BGA 扇出算式、去耦/DCDC/晶振/MOS 技巧、差分/等长/残桩数值、反技巧、救火）→ `layout-techniques-reference.md` 第 1–11 章
  - **全流程规范**（阶段门、设计输入清单、DFx 目标、易漏问题、检查表、案例库）→ `hardware-design-handbook-reference.md` 第 0/4/5/6 部分；模块原理图模板 → 第 1.9 节；按器件/功能布局模板 → 第 2.5/2.6 节；叠层/阻抗/DFM/下单模板 → 第 3 部分与附录 B
- 数值冲突时优先级：**器件 Datasheet / 主控 Layout Guide > 板厂工艺能力表 > 知识库通用经验**。
- 核心硬规则的浓缩版已写入 agent 主文件的「设计规则经验区」「布局经验区」「Layout 技巧经验区」与「全流程规范经验区」，常规任务直接用它即可。

## 6. 铁律

1. 从已安装客户端发现，不靠记忆与本文件；`doc` 查询渐进式：`--search` → `--class-name` → `--method-name`，**绝不裸跑 `doc api` / `doc format`**（会倾倒整个命名空间撑爆上下文）。
2. 每个响应检查 `ok`；`invoke` 额外检查 `value`；Source 方法检查自身 `ok` 并 `throw`。
3. 路径一律用正斜杠 `C:/...`，含空格要加引号。
4. 只写进 `SYS_FileSystem.getProjectsPaths()` 返回的工程根目录内。
5. 自己建的会话用完 `session close --session <id> --destroy` 关闭；`origin:user` 的会话绝不关闭。
6. 需要用户决策的值（工程名、导出目标、导出内容）先问，不臆造。
7. 长操作先告知用户并提高 `--timeout`。
8. 不要用 `stop` / `session abort` / `activate`，除非用户明确要求。
9. 无头会话无法导出光追 3D 渲染（`exportImage` 返回 null），视觉确认改用 2D 渲染图（`render-shot.js` 落盘 PNG 后读图），或让用户打开客户端看。
10. 大 base64 不要回传（会 502），降分辨率或直接写本地文件。
11. **盲试不过三，超过就请人**：同一问题连续 3 次尝试未解、或修复导致违规数不降反升时，立即回退到最近稳定基线并主动请用户人工接管，不要继续埋头重试。人工改完后读回状态，从人工成果继续剩余工作，不要重头再来。
12. **状态与规则要落盘**：开工先 `design-state.py resume`；每轮体检后 `baseline`、多方案 `attempt`、阶段确认后 `approve`；运行结束 `run-log.py finish` 记失败签名并定期 `summarize`。数值规则只改 `rules/*.yaml`（不要改脚本硬编码），改完跑 `tests/test-rules.py` 与基准回归。

---

## 7. 工具链脚本（感知-决策-执行-验证闭环）

专家包 `scripts/` 目录内置一套量化闭环脚本，让板叔从"凭感觉盲调"变成"有指标、可比较、能回滚"：

| 脚本 | 类型 | 用途 |
| --- | --- | --- |
| `board-snapshot.js` | invoke 函数体 | 只读导出器件/焊盘/网络/走线/过孔/板框/槽孔/DRC 为 board.json |
| `score-board.py` | Python | 消费 board.json，算权重制体检分数（默认满分 90）+ Markdown 报告 |
| `make-engine-config.js` | invoke 函数体 | 从网表自动推导网络类，生成 2–4 套 engineConfig 候选 |
| `validate-deliverables.py` | Python | 验收 Gerber/BOM/网表：层齐全、钻孔分开、LCSC 编号、器件一致、板框闭合 |
| `run-benchmarks.py` | Python | 批量跑 tests/boards/ 基准板，对比分数做回归 |
| `render-shot.js` | invoke 函数体 | 把当前 PCB 渲染图落盘 PNG，供板叔读图做视觉复核/视觉回归 |
| `place-block.js` | invoke 函数体 | 模块模板布局（buck/ldo/usbc/xtal）：按锚点 IC 引脚网络自动绑定角色器件并摆放 |
| `place-near-pin.js` | invoke 函数体 | 按引脚几何把小器件（去耦/分压/限流）摆到锚点 IC 引脚旁（自动旋转/网格/碰撞检测） |
| `legalize.js` | invoke 函数体 | 碰撞检测 + 推开重叠（只动未锁定件，锁定件为固定锚点） |
| `optimize-layout.py` | Python | 连接度退火优化（HPWL+去耦+重叠+板边），输出 layout-targets.json |
| `apply-layout.js` | invoke 函数体 | 把 layout-targets.json（或内联坐标表）批量写回 EDA（只动未锁定件） |
| `preroute.js` | invoke 函数体 | 关键网络预布（A* 栅格寻路：电源主干/差分对/晶振）+ KEEP 模式重布其余网络 |
| `pour-stitch.js` | invoke 函数体 | GND 铺铜（顶层/底层）+ 重建覆铜 + 板边缝合过孔（SUTURE） |
| `silkscreen-tidy.js` | invoke 函数体 | 位号压焊盘时挪到器件外框外侧 |
| `drc-fix.js` | invoke 函数体 | DRC 按类型修：走线间距删线+KEEP 重布、器件出板边挪件、槽孔交人工 |
| `render-board.py` | Python | board.json 渲染成标注图 PNG（顶层/底层/位号/飞线/DRC）+ `--ascii` 区域表 |
| `rules_loader.py` | Python | 零依赖 YAML 子集读取器：加载 `rules/*.yaml`、`--get <文件> <路径>` 取值（脚本与 Agent 共用） |
| `design-state.py` | Python | 项目状态与断点续做：init/resume/decide/lock/baseline/attempt/approve/reject（写 `.banshu/design-state.json`） |
| `run-log.py` | Python | 运行存档 + 失败案例库：start/add/finish/list/summarize（写 `.banshu/runs/` 与 failure-library.md） |

**使用要点**：

- `board-snapshot.js` / `make-engine-config.js` 通过 `invoke --code-file` 运行，返回 JSON；先检查顶层 `ok`，再取 `value`。
- `board-snapshot.js` 字段兼容：走线字段可能是 `x1/y1/x2/y2` 或 `startX/startY/endX/endY`，板框可能是 `polygon:['R',x,y,w,h,...]` 或 `path` 点数组——脚本已兜住。
- `score-board.py board.json --out report.md`：产出可读报告；`--json` 追加 JSON 明细。
- `validate-deliverables.py --gerber ... --bom ... --netlist ...`：BOM 兼容 UTF-16 LE 与 Tab/逗号分隔；位号可能逗号合并（如 `R3,R7`）——脚本已拆分。
- `run-benchmarks.py tests/boards/ --baseline <上次结果.json>`：输出「本次 vs 基线」差值。
- 基准板清单与黄金网表见 `tests/boards/README.md`；每块板的 `spec.json` 记录目标指标。
- `render-shot.js`：改顶部 `OUT_PATH`（PNG 绝对路径，建议 `output/shots/`，命名 `<board>-<stage>-<n>.png` 成对存 before/after）与可选 `PCB_UUID`（先激活 PCB 文档，避免截到原理图）；调用 `getCurrentRenderedAreaImage()`（不传 tabId，取焦点画布）落盘。返回 `{ ok, saved, path, size, err }`；`err` 提示 blob 为 null 时先确认焦点在 PCB 画布。读图复核清单与交叉验证规则见 agent 主文件「视觉复核经验区」。
- `place-near-pin.js` / `place-block.js` / `legalize.js` / `apply-layout.js`：均为 invoke 函数体，改顶部 `CONFIG` 后运行；只动 `primitiveLock=false` 的器件，锁定件不动。焊盘宽高需从 `pcb_PrimitivePad.getAll()` 的 `getState_Pad()` 形状数组取（`['RECT',w,h,r]`/`['ELLIPSE'|'OBLONG'|'NGON',w,h]`），按坐标匹配；器件 bbox 用焊盘 bbox + clearance 近似（footprint 无 bbox）。
- 布局标准流程：`place-block.js` → `place-near-pin.js` → `legalize.js` → `board-snapshot.js` + `score-board.py` →（可选）`optimize-layout.py` + `apply-layout.js` → 再体检 + `render-shot.js` 读图。
- `optimize-layout.py board.json --out layout-targets.json [--iters 8000] [--seed 42]`：输出 moves + before/after 指标（HPWL/overlaps/edgeViolations/decoupleViolations）；`apply-layout.js` 的 `CONFIG.targetsFile` 指向该文件。
- 布线标准流程：`preroute.js`（关键网络预布，`mode:'preroute-only'`）→ 体检打分 → 继续 `startAutoRouting` KEEP 模式布其余（`preroute.js` 的 `preroute+route` 一步到位；只保留既有线用 `route-keep`）→ `pour-stitch.js` → `drc-fix.js`（有违规时）→ `silkscreen-tidy.js` → `render-board.py` 看图 → 导出验收。
- `preroute.js`：`criticalNets:'auto'` 选电源主干（不含 GND）/晶振/差分对；10mil 栅格 A*（`grid` 可调），障碍为其它网络焊盘/走线/过孔（按 `clearance+width/2` 膨胀）；差分对 P 布完 N 平移同形路径，碰撞则整对跳过；极速引擎下网络范围由 `engineConfig.skipNets` 控制（`RoutingNets`/`ignoreNets` 不生效），`keepExisting:true` 配合 `existingPrimitiveMode: KEEP`。
- `pour-stitch.js`：铺铜网络必须已存在；`PCB_PrimitivePour.create(net, layer, polygon, fillMethod, preserveSilos, name, priority, lineWidth, lock)` 后必须 `PCB_PrimitivePour.rebuildAllCopperRegions()`；缝合孔 `PCB_PrimitiveVia.create(net,x,y,hole,dia,viaType, null,null,lock)`，`viaType` 用 `EPCB_PrimitiveViaType.SUTURE`（值 2）；`clearExisting:true` 先删同层同网旧铺铜。铺铜后必须重新 DRC（孤岛/热焊盘/槽孔冲突）。
- `silkscreen-tidy.js`：位号按 `PCB_PrimitiveString.getAll()` 的 `getState_Text() === 器件位号` 匹配（丝印层 3/4）；压焊盘则按 上→下→左→右 挪位，`PCB_PrimitiveString.modify(pid,{x,y})`；无位置返回 `no-fit` 交人工。
- `drc-fix.js`：`pcb_Drc.check(true,false,true)` → `getDrcResult()` 展平嵌套树（叶子带 `errorType`/`errorObjType`/`objs`/`pos`/`errData.obj1Type,obj2Type`）；`Track to *` 删线（`PCB_PrimitiveTrack.delete`/`PCB_PrimitiveLine.delete([id])`，`maxDeletes` 上限）→ KEEP 重布 → 复检；器件出板边未锁定件朝板中心挪 `edgeNudge`；槽孔/丝印/非走线间距交人工；复检变差（`worsened`）提示回滚。**泪滴无 API，跳过或人工加。**
- `render-board.py board.json --out board.png [--width 1400] [--layers top|bottom|both] [--ascii] [--json]`：零第三方依赖（纯标准库 PNG）；颜色约定 顶层红/底层蓝/通孔焊盘黄/过孔橙/飞线绿虚/DRC 红叉/锁定件青框；`--ascii` 输出区域占用表（无读图能力时降级）；DRC 坐标会自动判断 mil 或 mm（×39.37）并在 `notes` 提示。
- 回归测试：`node tests/test-layout-primitives.cjs`（4 个布局原语，11 项）、`node tests/test-routing-strategies.cjs`（预布/铺铜缝合/丝印/DRC 修复，19 项）、`python tests/test-render-board.py`（渲染 12 项）、`python tests/test-rules.py`（规则解析与接入）、`python tests/test-design-state.py`（状态/审批/续做）、`python tests/test-run-log.py`（运行存档/失败案例库）。
- 机器可读规则在 `rules/`：`design-rules.yaml`（线宽载流/间距/过孔/去耦/DFM/网络约定）、`scoring.yaml`（体检权重阈值）、`layout.yaml`（退火权重与约束）。`score-board.py` / `optimize-layout.py` / `validate-deliverables.py` 默认自动读取；取值用 `python scripts/rules_loader.py --get design-rules.yaml decoupling.high_freq_max_mm`。`make-engine-config.js` 默认值同步自 `design-rules.yaml`，覆盖用 `--args '{"rules":{...}}'`。
- 状态与续做：开工先 `python scripts/design-state.py resume`（新项目 `init --project <名>`）；决策 `decide`、锁定件 `lock`、每轮体检后 `baseline --board board.json`、多方案 `attempt --scheme ... --score ...`；四道审批节点（schematic→layout→routing→export）由用户确认后 `approve <node>`，全部通过为 done。
- 运行存档：`python scripts/run-log.py start --project <名> --stage layout` 建 run；`add <run> --kind snapshot|engine-config|drc|report|job-log|netlist|image|note --file <path>` 归档；`finish <run> --score <分> --verdict pass|fail --failure "<签名>"` 收尾；`summarize` 生成 `failure-library.md/json`（失败分类 → 根因/已有脚本/处置，未归类进「待沉淀」）。运行时数据默认在 `.banshu/`，不要删除。
