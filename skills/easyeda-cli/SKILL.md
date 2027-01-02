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

> 数值规则已抽成机器可读配置 `rules/*.yaml`（线宽-载流表、间距矩阵、过孔、去耦距离、courtyard、DFM 底线、评分权重、布局退火权重），由 `score-board.py` / `optimize-layout.py` / `validate-deliverables.py` 直接读取执行；下面五份知识库全文保留**原理、场景与案例**，数值冲突时以 `rules/*.yaml` 与器件 Datasheet / 板厂能力表为准。

本 Skill 目录下附带五份知识库全文；另有 `live-calibration.md`（V4.1.140 真机校准实测记录：API 差异、全部脚本实跑结果、复跑步骤，改脚本前先看）：

1. **`design-rules-reference.md`**《PCB 设计规则知识库》（26 章 + 5 附录，含布线/电源完整性/信号完整性/高速接口/EMC/安规/热设计/DFM/DFA/DFT/阻焊钢网/评审清单/错误案例/EDA 规则参数表）。
2. **`placement-rules-reference.md`**《PCB 器件布局规则及注意事项》（18 章，专门讲"摆器件"：布局十步法、分区与地规划、courtyard 间距、按器件类型布局、按功能模块模板、电气/热/机械/工艺注意事项、约 120 条评审检查表、30 例常见错误、决策速查表）。
3. **`layout-techniques-reference.md`**《PCB 器件布局与 Layout 技巧手册》v1.0（11 章 + 3 附录，讲"手法 How"而非"限值 What"：布局十手法、布线八步、BGA 扇出算式、去耦/DCDC/晶振/MOS 等关键器件技巧、差分/等长/残桩实测数值、反技巧 20 条、救火技巧、EDA 效率、速查卡）。
4. **`hardware-design-handbook-reference.md`**《硬件设计规范手册 v2.0》（合订本，覆盖前两份并向上延伸：第 0 部分总则 + 阶段门 G0–G6 + 交付物矩阵 RACI + 18 项设计输入清单 + DFx 目标；第 1–3 部分原理图/布局/布线制造全文；第 4 部分全流程易漏问题约 150 条；第 5 部分六道阶段门检查表总集；第 6 部分 70 例案例库；附录 A–D 速查/模板/术语/标准）。
5. **`pcb-design-tips-270101-reference.md`**《PCB 设计技巧手册 270101》v3 增补版（13 维 136 条基线规则 + **734 条**抓取规则（161 篇文档 / 97 个来源）+ 附录 A 九阶段检查清单；编号 `维度码-序号` 如 `PL-01`、`RT-03` 可直接引用；附录 E 为板叔学习批注：E.1–E.3 与既有四份的关系、6S-TP4056 连接器朝向整改、三条流程动作，E.4 为 v2 增补（TI 高速/USB/升压/充电器应用笔记 + 乐鑫 ESP32 指南），**E.5 为 v3 增补（嘉立创EDA Wiki 中文规范 59 页 + 嘉立创工艺 6 篇 + ESP32-C3 + TI 以太网 PHY / DRV7308）**）。对应规则库 `D:/22222/pachong/out/pcb_rules.jsonl`（870 条）。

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
  - **13 维规则速查与出图前检查清单**（流程 WF / 叠层 SK / 封装 LB / 布局 PL / 电源 PW / 接地 GD / 布线 RT / 高速 HS / 模拟 AN / EMC EM / 热与功率 TH / DFM DF / 射频 RF，编号可直接引用）→ `pcb-design-tips-270101-reference.md` 第 1–13 章；**出图前九阶段逐项判定 → 附录 A**；**连接器朝向整改与板边接口定型表 → 附录 E**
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
13. **真机先冒烟、门禁不绕过**：新会话/新客户端/改脚本后先 `smoke-live.js`（`missingCritical` 必须为空）；布局完成先过 `check-interfaces.py`/`score-board.py` 的 `veto` 门禁，`veto=true` 不得布线或导出；布线前先 `apply-rules.js` 让 EDA 规则与 YAML 一致。改了 JS 脚本按 `live-calibration.md` 在 Demo 副本上复跑校准。

---

## 7. 工具链脚本（感知-决策-执行-验证闭环）

专家包 `scripts/` 目录内置一套量化闭环脚本，让板叔从"凭感觉盲调"变成"有指标、可比较、能回滚"：

| 脚本 | 类型 | 用途 |
| --- | --- | --- |
| `board-snapshot.js` | invoke 函数体 | 只读导出器件/焊盘/网络/走线/过孔/板框/槽孔/DRC 为 board.json |
| `score-board.py` | Python | 消费 board.json，算权重制体检分数（默认满分 90）+ Markdown 报告；含连接器接口一票否决门禁（`_summary.gate`） |
| `smoke-live.js` | invoke 函数体 | 真机只读冒烟：逐项探测关键 API 是否存在/返回形状，`missingCritical` 必须为空 |
| `apply-rules.js` | invoke 函数体 | 把 rules 数值落进 EDA：写 Banshu_* Track/Spacing/Via 规则 + 建 PWR/GND/DIFF 网络类 + 类/sub 规则引用 + 读回核对；`dryRun:true` 只预览 |
| `check-interfaces.py` | Python | 连接器接口检查：开口朝向（rotation 反推）/ 12mm 插拔走廊 / 贴边，一票否决；已并入 score-board |
| `check-netlist.py` | Python | 原理图/网表层检查：单点网络、重复位号、命名冲突/别名拆分、BOM 交叉、原理图↔PCB 一致性 diff |
| `design-calc.py` | Python | 设计前置计算器：`trace-width`/`vias`/`power-budget`/`impedance`（载流线宽、过孔、电源预算、阻抗与反推线宽） |
| `rule-search.py` | Python | 检索 `rules/pcb-rules.jsonl`（870 条规则）：关键词、`--dim`、`--id`、`--dims`、`--json` |
| `check-pour.py` | Python | 铺铜检查：格栅连通分量查孤岛（DRC Island 语义）+ 同网焊盘热焊盘自由边 <2 告警 |
| `match-length.py` | Python | 差分对识别/等长检查（默认 ±5mil，读 YAML）+ 45° 蛇形补偿计划（`--plan-out`） |
| `apply-length.js` | invoke 函数体 | 按 match-length 计划删原直线段并画蛇形走线（dryRun/deleteOld/lockNew） |
| `panel-plan.py` | Python | 拼板规划：行列选优、工艺边、V-cut 线、CNC 间隙、3 个 Mark 点坐标（只规划） |
| `make-engine-config.js` | invoke 函数体 | 从网表自动推导网络类，生成 2–4 套 engineConfig 候选 |
| `validate-deliverables.py` | Python | 验收 Gerber/BOM/网表/**坐标文件**：层齐全、Gerber 内容解析（光圈/图元/包围盒/对齐）、Excellon 钻孔（孔径/孔数/Via 对照）、板框闭合、LCSC/位号、三方位号核对 |
| `run-benchmarks.py` | Python | 批量跑 tests/boards/ 基准板：按 `spec.json` targetMetrics 判 PASS/FAIL、`--baseline` 判回退、`--gate` 失败退出码 1 |
| `render-shot.js` | invoke 函数体 | 把当前 PCB 渲染图落盘 PNG，供板叔读图做视觉复核/视觉回归 |
| `place-block.js` | invoke 函数体 | 9 个模块模板布局（buck/ldo/usbc/xtal/typec-charge/mcu-minimal/i2c-sensor/usb-uart/dual-power）：按锚点 IC 引脚网络自动绑定角色器件并摆放 |
| `place-near-pin.js` | invoke 函数体 | 按引脚几何把小器件（去耦/分压/限流）摆到锚点 IC 引脚旁（自动旋转/网格/碰撞检测） |
| `legalize.js` | invoke 函数体 | 碰撞检测 + 推开重叠（只动未锁定件，锁定件为固定锚点） |
| `optimize-layout.py` | Python | 退火优化：HPWL+去耦+重叠+板边+功能簇+禁布区+3D 限高；支持旋转/镜像（连接器禁转、镜像仅 R/C/L 两脚件），输出 layout-targets.json |
| `apply-layout.js` | invoke 函数体 | 把 layout-targets.json（或内联坐标表）批量写回 EDA：坐标/旋转/镜像（只动未锁定件；mirror→底层 id=2 待真机校准） |
| `gen-rule-defaults.py` | Python | 从 `rules/layout.yaml`+`design-rules.yaml` 生成 JS 布局脚本 DEFAULTS 块，`--check` 校验同步 |
| `preroute.js` | invoke 函数体 | 关键网络预布（A* 栅格：电源主干/差分对/晶振）+ 难度排序 + 协商避让（拆低优先级已布网→重试→恢复）+ KEEP 重布 |
| `pour-stitch.js` | invoke 函数体 | GND 铺铜（顶层/底层）+ 重建覆铜 + 板边缝合过孔（SUTURE） |
| `silkscreen-tidy.js` | invoke 函数体 | 位号压焊盘时挪到器件外框外侧 |
| `drc-fix.js` | invoke 函数体 | DRC 12 类分类修复：走线/走线-过孔间距删线重布、出板边挪件、孤立过孔间距删孔；槽孔/丝印/未布通给 suggestion 交人工 |
| `render-board.py` | Python | board.json → 标注图 PNG（顶层/底层/位号/飞线/DRC + 连接器开口箭头/极性 +/-/位号碰撞红框）；`--diff old.json` 差异叠加图+JSON；`--ascii` 区域表 |
| `rules_loader.py` | Python | 零依赖 YAML 子集读取器：加载 `rules/*.yaml`、`--get <文件> <路径>` 取值（脚本与 Agent 共用） |
| `design-state.py` | Python | 项目状态与断点续做：init/resume/decide/lock/baseline/attempt/approve/reject（写 `.banshu/design-state.json`） |
| `run-log.py` | Python | 运行存档 + 失败案例库：start/add/finish/list/summarize（写 `.banshu/runs/` 与 failure-library.md） |

**使用要点**：

- `board-snapshot.js` / `make-engine-config.js` 通过 `invoke --code-file` 运行，返回 JSON；先检查顶层 `ok`，再取 `value`。
- `board-snapshot.js` 字段兼容：走线字段可能是 `x1/y1/x2/y2` 或 `startX/startY/endX/endY`，板框可能是 `polygon:['R',x,y,w,h,...]` 或 `path` 点数组——脚本已兜住。**V4.1.140 实测**：走线在 `pcb_PrimitiveLine`（宽度字段 `lineWidth`，无 `pcb_PrimitiveTrack`）；`pcb_PrimitiveSlot` 不存在（快照带 `slotApiMissing:true`，槽孔只能从 DRC 的 `Slot Region` 违规读到）；`pcb_Net.getNetlist()` 返回字符串；矩形板框 `['R',x,y,w,h]` 的 **y 是顶边**（向下延伸 `[y-h, y]`），脚本用焊盘落点自动判定方向，同时兼容历史快照的左下角约定。`pcb_Drc.getDrcResult()` 实测为 `{state,totalCount,failedItems,violations:[{errorType,ruleName,obj1Type,obj2Type,position,...}]}`，score-board/drc-fix 均已兼容。
- **真机首跑先跑 `smoke-live.js`**（只读）：输出 `{ok, counts, checks, missingCritical, missingOptional, notes}`；`missingCritical` 非空就不要继续业务脚本。实测 555/6S 两个 Demo 会话 `ok:true`，可选缺失项仅 `pcb_PrimitiveTrack`、`pcb_PrimitiveSlot`。
- `apply-rules.js [--args '{"dryRun":true}']`：读当前设计规则配置写 `Banshu_Track_20mil/24mil/8mil`、`Banshu_Spacing_8mil`、`Banshu_Via_12_24`，再建 `PWR/GND/DIFF` 网络类并把规则名写到类条目与每个 `sub`（`overwriteNetRules` 会整体覆写，脚本保留其它条目）。实测 V4.1.140：`createNetClass/addNetToNetClass/getNetRules/overwriteNetRules/overwriteCurrentRuleConfiguration` 可用；覆写后配置名变「自定义配置」；字段比较需容差（EDA 回写 0.6096→0.6095999999999999），脚本已做幂等。**布线前跑**；已布线板先 dryRun 评估——电源/地 8mil 间距会暴露旧走线的 6mil 间距。
- `check-interfaces.py board.json [--json] [--out report.md]`：识别板边连接器（USB/TYPE-C/HDMI/RJ45/DC/FPC 等关键词）与排针端子（HDR/XH2.54/CONN-TH 等）；开口方向 = 局部 -Y 绕 rotation 逆时针（`rf 0→(0,-1)`、`90→(1,0)`）；沿开口 12mm 内必须有板边（否则若贴着别的边就是朝向错→veto，离所有边都远→not-at-edge veto）；前沿离边 >80mil 告警；前沿→板边插拔走廊（宽=连接器宽+两侧30mil）被其它器件压住→blocked veto；排针只在离边 >500mil 时告警。CLI 退出码 1=veto。参数在 `rules/design-rules.yaml` 的 `placement.connector.*`（含 `edge_connector_keywords`/`header_keywords`）。**6S Demo 实测**：J1 USB-C `rotation=0` 开口朝板内 → veto；555 Demo J1/J2 通过。
- `check-netlist.py --schematic <x.enet> [--snapshot board.json] [--bom BOM.csv]`：`.enet` 是嘉立创导出的 JSON（`components[].pinInfoMap[].net`），snapshot 是 board.json；错误（退出码 1）= 重复位号/单点网络/命名冲突（大小写或分隔符差异）/别名组拆分（`rules.nets.alias_groups`）/BOM 缺 LCSC 或位号不一致/原理图↔PCB 位号·网络·成员不一致；提醒 = 空网络引脚、疑似地命名、未配对差分（`_P` 无 `_N`）、自动命名（`NET5`/`N$1`）。Demo 555 三源（.enet+board.json+BOM）实测 0 错误、12 网络、原理图↔PCB 完全一致。
- `design-calc.py <子命令>`：`trace-width --current 3 [--layer inner] [--oz 2] [--dt 10]`（IPC-2221 + YAML 载流表取保守值，1A→12mil / 3A 外层→54mil / 3A 内层→141mil）、`vias --current 3 [--power 1.5]`（载流/热/阵列最小取 max）、`power-budget --input 5 --load "3.3V:0.5" --load "5V:2"`、`impedance --type microstrip|stripline|diff --width --height --er [--spacing] [--target 90|--preset usb2]`（给 target 时二分反推线宽；公式为工程估算）。
- `panel-plan.py --snapshot board.json --qty 4 [--method vcut|cnc] [--cols --rows --rail-width --gap --no-fiducial]`：输出行列/面板尺寸/每联坐标/V-cut 线/Mark 点/利用率；工艺边校验 `dfm.edge_rail_mm`(3~8mm)。**只做规划**，不写 EDA、不出 Gerber。
- `validate-deliverables.py` 新增：`parse_gerber`（逐层 光圈/图元/bbox mm；铜层空或超板框>0.5mm 报错）、`parse_excellon`（PTH/NPTH、刀具、孔数、bbox；PTH=0/文件空报错；孔径<`dfm.min_drill_mil` 提醒；Via 孔数 vs `snapshot.viaCount` 提醒）、BOM 编码/分隔符自动识别与位号去重、`--cpl` 坐标文件（位号/坐标/层与 BOM 一致）、snapshot 位号三方核对。Demo 555 实测：GKO 25.4×27.94mm、PTH 26 孔 + NPTH 2 孔、Via 12 孔、全套通过。
- `score-board.py` 新增 `detail.interfaces` 与 `_summary.gate`（`pass|veto`）/`_summary.veto`，**不改加权总分**（555 基准仍 55.0）：`veto` 时报告顶部标「一票否决（J1）— 不得进入布线/导出」并列出原因。
- `score-board.py board.json --out report.md`：产出可读报告；`--json` 追加 JSON 明细。
- `validate-deliverables.py --gerber ... --bom ... --netlist ...`：BOM 兼容 UTF-16 LE 与 Tab/逗号分隔；位号可能逗号合并（如 `R3,R7`）——脚本已拆分。
- `run-benchmarks.py tests/boards/ [--baseline <上次结果.json>] [--gate] [--regress-tolerance 0.01]`：按 `spec.json` 的 `targetMetrics`（drc/unrouted/decouplingRate/courtyardOverlap/edgeOkRate）+ 连接器 veto 判 PASS/FAIL；`--baseline` 输出「本次 vs 基线」差值并标记 regression；`--gate` 时门禁失败或回退退出码 1。结果写 `tests/boards/_last_benchmark.json`（含 metrics/gate/baselineDelta/regression）。
- 基准板清单与黄金网表见 `tests/boards/README.md`；每块板的 `spec.json` 记录目标指标与 `targetMetrics` 门禁阈值。
- `render-shot.js`：`OUT_PATH`（PNG 绝对路径，建议 `output/shots/`，命名 `<board>-<stage>-<n>.png` 成对存 before/after）与可选 `PCB_UUID`（先激活 PCB 文档）已支持 `--args '{"outPath":"...","pcbUuid":"..."}'` 覆盖；调用 `getCurrentRenderedAreaImage()` 落盘。**实测无头会话可截图**（blob 为 image/png，约 79KB；`sys_FileSystem.saveFileToFileSystem` 成功）。返回 `{ ok, saved, path, size, err }`；blob 为 null 时先确认焦点在 PCB 画布。读图复核清单与交叉验证规则见 agent 主文件「视觉复核经验区」/`agents/references/stage-vision.md`。
- `rule-search.py "关键词" [--dim routing|stackup|...] [--id HS-02] [--type baseline|crawled] [--limit N] [--all] [--dims] [--json]`：检索 `rules/pcb-rules.jsonl` 870 条规则；退出码 0=有命中，1=无命中，2=文件缺失。
- `gen-rule-defaults.py [--check|--print]`：把 `rules/layout.yaml` 的 `constraints.{grid_mil,clearance_mil,edge_margin_mil,bbox_gap_mil}` 生成到 `place-block.js`/`place-near-pin.js`/`legalize.js`/`apply-layout.js` 的 `DEFAULTS` 块（并核对 `design-rules.yaml` 的 `placement.*` 一致）；改了 YAML 先运行它，`--check` 在 `tests/test-rules.py` 中校验。
- `check-pour.py board.json [--pitch 20] [--clearance 8] [--min-island-cells 4] [--json]`：铺铜格栅连通分量查孤岛（同网对象分量已连接，独立分量=孤岛，并统计 DRC Island 语义）、同网焊盘四边自由采样 <2 判热焊盘连接不足；有孤岛/热焊盘问题退出码 1，无铺铜退出码 0 并提示先跑 `pour-stitch.js`。
- `match-length.py board.json [--tolerance 5] [--pair A_P:A_N] [--check] [--plan-out plan.json] [--json]`：自动识别差分对（`_P/_N`、`+/-`、`p/P` 等后缀）；算长度/skew/过孔数一致性；超限对给 45° 蛇形补偿计划（节距 ≥max(3W,spacing)，bump 增量 2a(√2−1)）。`--check` 有失败对退出码 1。`apply-length.js` 读 plan（`CONFIG.planFile`/`inline`）删原直线段并建蛇形段。
- `place-near-pin.js` / `place-block.js` / `legalize.js` / `apply-layout.js`：均为 invoke 函数体，改顶部 `CONFIG` 后运行；只动 `primitiveLock=false` 的器件，锁定件不动。**DEFAULTS 块由 `gen-rule-defaults.py` 生成勿手改**（grid/clearance/edgeMargin/gap 来自 `rules/layout.yaml`），CONFIG 引用 DEFAULTS。焊盘宽高需从 `pcb_PrimitivePad.getAll()` 的 `getState_Pad()` 形状数组取（`['RECT',w,h,r]`/`['ELLIPSE'|'OBLONG'|'NGON',w,h]`），按坐标匹配；器件 bbox 用焊盘 bbox + clearance 近似（footprint 无 bbox）。
- 布局标准流程：`place-block.js`（9 模板，角色可用 `anchor` 换锚点如 CC 电阻贴 J1、`prefix` 限位号前缀）→ `place-near-pin.js` → `legalize.js` → `board-snapshot.js` + `score-board.py` →（可选）`optimize-layout.py` + `apply-layout.js` → 再体检 + `check-interfaces.py` + `render-shot.js` 读图。
- `optimize-layout.py board.json --out layout-targets.json [--iters 8000] [--seed 42] [--no-rotate] [--no-mirror]`：退火含 HPWL/重叠/板边/去耦/功能簇/禁布区/限高；state=(x,y,rotation,mirror)，旋转固定前缀 J/USB/HDR/CON/SW，镜像仅 R/C/L 两脚件；输出 moves 含 `to:{x,y,rotation,mirror}` 与指标（HPWL/overlaps/edgeViolations/decoupleViolations/clusterViolations/keepoutViolations/heightViolations/clusters）；`apply-layout.js` 的 `CONFIG.targetsFile` 指向该文件（`applyRotation:true`，`mirror` 写回底层 `bottomLayerId:2` 待真机校准）。
- 布线标准流程：`preroute.js`（关键网络预布，`mode:'preroute-only'`）→ 体检打分 → 继续 `startAutoRouting` KEEP 模式布其余（`preroute.js` 的 `preroute+route` 一步到位；只保留既有线用 `route-keep`）→ `pour-stitch.js` → `check-pour.py` → `drc-fix.js`（有违规时）→ `silkscreen-tidy.js` → `match-length.py`/`apply-length.js`（差分超限时）→ `render-board.py` 看图 → 导出验收。
- `preroute.js`：`criticalNets:'auto'` 选电源主干（不含 GND）/晶振/差分对；10mil 栅格 A*（`grid` 可调），障碍为其它网络焊盘/走线/过孔（按 `clearance+width/2` 膨胀）；`ordering:'difficulty'`（默认，优先级打底）或 `'listed'`；`negotiation:true` 时被挡可拆优先级≤自己且粗包围盒相交的已布网络→重试→恢复/重布，结果记 `negotiation:{enabled,rounds,ripUps:[{net,ripped,restored,failedAfter}]}`、`maxRipUps` 限拆线数；差分对按难度合并排队并记 `skewMil`；极速引擎下网络范围由 `engineConfig.skipNets` 控制（`RoutingNets`/`ignoreNets` 不生效），`keepExisting:true` 配合 `existingPrimitiveMode: KEEP`。
- `pour-stitch.js`：铺铜网络必须已存在；`PCB_PrimitivePour.create(net, layer, polygon, fillMethod, preserveSilos, name, priority, lineWidth, lock)` 后必须 `PCB_PrimitivePour.rebuildAllCopperRegions()`；缝合孔 `PCB_PrimitiveVia.create(net,x,y,hole,dia,viaType, null,null,lock)`，`viaType` 用 `EPCB_PrimitiveViaType.SUTURE`（值 2）；`clearExisting:true` 先删同层同网旧铺铜。铺铜后必须重新 DRC（孤岛/热焊盘/槽孔冲突）+ `check-pour.py` 复核。
- `silkscreen-tidy.js`：位号按 `PCB_PrimitiveString.getAll()` 的 `getState_Text() === 器件位号` 匹配（丝印层 3/4）；压焊盘则按 上→下→左→右 挪位，`PCB_PrimitiveString.modify(pid,{x,y})`；无位置返回 `no-fit` 交人工。
- `drc-fix.js`：`pcb_Drc.check(true,false,true)` → `getDrcResult()` 展平嵌套树（叶子带 `errorType`/`errorObjType`/`objs`/`pos`/`errData.obj1Type,obj2Type`）；`classify` 12 类：`slot/unconnected/silkscreen/board-edge/track-edge/short/via-clearance/hole/track-clearance/clearance-other/other`，其中 `via-clearance` 仅在 `!hasTrack`（孤立过孔）时删过孔 `PCB_PrimitiveVia.delete([id])`（`maxViaDeletes` 上限），`Track to Via` 有走线时归 `track-clearance` 删线（避免误删过孔）；删线/删孔后 KEEP 重布 + 复检；`manual` 项带 `suggestion`（数值计算/route-keep/silkscreen-tidy），返回 `classes`/`viaDeleteResults`；复检变差（`worsened`）提示回滚。**泪滴无 API，跳过或人工加。**
- `render-board.py board.json --out board.png [--width 1400] [--layers top|bottom|both] [--ascii] [--json] [--diff old.json] [--diff-json path] [--no-connectors] [--no-polarity] [--no-label-check]`：零第三方依赖（纯标准库 PNG）；颜色 顶层红/底层蓝/通孔焊盘黄/过孔橙/飞线绿虚/DRC 红叉/锁定件青框；语义标注：连接器开口箭头（绿=朝外/红=朝内/黄=排针端子，复用 `check-interfaces.py` 的 `opening_vector` 与关键词）、极性件 +/-（二极管/LED 阳极+阴极-，电解电容 +/-）、位号碰撞红框（位号互撞或压其它焊盘）；JSON 摘要含 `connectors/polarityMarks/labelCollisions`；`--diff old.json` 输出差异叠加图（红虚线=删线、绿虚线=增线、黄框=旧位置→新位置箭头）与 `diff`（moved/addedComponents/removedComponents/addedTracks/removedTracks/addedVias/removedVias/drc/identical）；`--ascii` 输出区域占用表（无读图能力时降级）；DRC 坐标会自动判断 mil 或 mm（×39.37）并在 `notes` 提示。
- 回归测试（16 个脚本，共 286 项断言）：`node tests/test-layout-primitives.cjs`（布局原语 + 9 模板，21 项）、`node tests/test-routing-strategies.cjs`（预布/协商避让/铺铜/丝印/DRC 扩类/蛇形应用，32 项）、`node tests/test-apply-rules.cjs`（规则落地/网络类/幂等，16 项）、`python tests/test-render-board.py`（渲染/箭头/极性/碰撞/diff，33 项）、`python tests/test-rules.py`（规则解析/接入/DEFAULTS 同步，27 项）、`python tests/test-layout-optimizer.py`（旋转/镜像/功能簇/禁布区/限高，17 项）、`python tests/test-pour-check.py`（铺铜孤岛/热焊盘，10 项）、`python tests/test-match-length.py`（差分等长/蛇形计划，16 项）、`python tests/test-check-interfaces.py`（连接器接口/门禁，16 项）、`python tests/test-check-netlist.py`（网表检查/ECO diff/BOM，19 项）、`python tests/test-validate-deliverables.py`（交付深度验收，17 项）、`python tests/test-design-calc.py`（设计计算器，19 项）、`python tests/test-panel-plan.py`（拼板规划，9 项）、`python tests/test-benchmarks-gate.py`（基准门禁/回退，12 项）、`python tests/test-design-state.py`（状态/审批/续做，12 项）、`python tests/test-run-log.py`（运行存档/失败案例库，10 项）。
- 机器可读规则在 `rules/`：`design-rules.yaml`（线宽载流/间距/过孔/去耦/DFM/网络约定含 `nets.alias_groups` 与 `auto_name_patterns`/**连接器检查参数**/等长公差）、`scoring.yaml`（体检权重阈值）、`layout.yaml`（退火权重/旋转镜像/功能簇/禁布区/限高默认值）、`pcb-rules.jsonl`（870 条规则，`rule-search.py` 检索）。`score-board.py` / `optimize-layout.py` / `validate-deliverables.py` / `check-interfaces.py` / `match-length.py` 默认自动读取；JS 布局脚本 `DEFAULTS` 由 `gen-rule-defaults.py` 从 YAML 生成（`--check` 校验）。取值用 `python scripts/rules_loader.py --get design-rules.yaml decoupling.high_freq_max_mm`。`make-engine-config.js` 默认值同步自 `design-rules.yaml`，覆盖用 `--args '{"rules":{...}}'`；`apply-rules.js` 把同一套数值写进 EDA 设计规则（默认值同样与 YAML 同步，可用 `--args '{"rules":{...}}'` 覆盖）。
- 状态与续做：开工先 `python scripts/design-state.py resume`（新项目 `init --project <名>`）；决策 `decide`、锁定件 `lock`、每轮体检后 `baseline --board board.json`、多方案 `attempt --scheme ... --score ...`；四道审批节点（schematic→layout→routing→export）由用户确认后 `approve <node>`，全部通过为 done。
- 运行存档：`python scripts/run-log.py start --project <名> --stage layout` 建 run；`add <run> --kind snapshot|engine-config|drc|report|job-log|netlist|image|note --file <path>` 归档；`finish <run> --score <分> --verdict pass|fail --failure "<签名>"` 收尾；`summarize` 生成 `failure-library.md/json`（失败分类 → 根因/已有脚本/处置，未归类进「待沉淀」）。运行时数据默认在 `.banshu/`，不要删除。
