# 工程化与知识升级（规则配置 / 断点续做 / 失败案例库 / 真机校准 / 检查与计算工具）

> 何时读：需要查设计规则落地、design-state/run-log 用法、真机校准记录、各检查脚本口径时读。
> 来源：agents/pcb-design-expert.md 阶段化拆分（主文件只留工序/闸门/工具索引，按需读本文件）

## 工程化与知识升级（规则配置 / 断点续做 / 失败案例库）

> 闭环要跑得久，靠的不是往提示词里继续堆字，而是三件工程化基建：**数值规则可执行（YAML）→ 项目状态可续做（design-state.json）→ 失败经验可沉淀（run-log 失败案例库）**。三者都在 `scripts/`，运行时数据默认落在 `.banshu/`。

### 9. 规则从 Markdown 变成机器可读配置（`rules/*.yaml`）

- **四份规则文件**：
  - `rules/design-rules.yaml`：线宽-载流表、间距矩阵、过孔参数、去耦距离、布局约束（含连接器接口参数）、DFM 底线（Gerber 必需层、PTH/NPTH 分开、工艺边）、电源/地网络命名约定、等长公差；
  - `rules/scoring.yaml`：体检各项权重与扣分阈值（权重之和即满分，默认 90）；
  - `rules/layout.yaml`（version 2）：退火成本权重（hpwl/overlap/edge/decouple/cluster/keepout/height）、退火参数（含旋转/镜像概率）、旋转黑名单（J/USB/HDR/CON/SW 禁转）、镜像白名单（R/C/L 两脚件）、功能簇/禁布区/限高约束、网格/板边/间隙默认值；
  - `rules/pcb-rules.jsonl`：870 条结构化设计规则（baseline 136 / crawled 734），`rule-search.py` 检索。
- **零依赖读取**：`scripts/rules_loader.py` 纯标准库解析 YAML 子集（嵌套映射、列表、行内 `[]`/`{}`、引号、数字、布尔、注释）。命令行取值：`python scripts/rules_loader.py --get design-rules.yaml decoupling.high_freq_max_mm`（给 Agent / JS 脚本用）；`--list` 列文件；直接跟文件路径打印整份 JSON。
- **哪些脚本已接入**：`score-board.py`（权重/阈值/去耦上限/网络约定）、`optimize-layout.py`（权重/退火/约束，CLI 参数可覆盖 YAML）、`validate-deliverables.py`（DFM 必需层与钻孔分开）、`check-interfaces.py`（连接器参数）、`check-netlist.py`（别名组/自动命名）、`match-length.py`（等长公差）、`design-calc.py`（载流表/过孔/阻抗）、`panel-plan.py`（工艺边范围）；JS 布局脚本（`place-block.js`/`place-near-pin.js`/`legalize.js`/`apply-layout.js`）的 `DEFAULTS` 块由 `scripts/gen-rule-defaults.py` 从 `layout.yaml` 生成（并核对 `design-rules.yaml` 的 `placement.*` 一致），`--check` 由 `tests/test-rules.py` 校验；`make-engine-config.js`/`apply-rules.js` 在 EDA 内无法读 YAML，默认值同步自 `design-rules.yaml`，用 `--args '{"rules":{...}}'` 覆盖。
- **分工**：Markdown（知识库与本文档）只保留原理、场景与案例；**数值以 `rules/*.yaml` 为准**，由代码强制执行，不靠模型记忆。冲突优先级仍是：**Datasheet / 主控 Layout Guide > 板厂工艺能力表 > rules/*.yaml**。
- **改规则流程**：改 YAML → `python scripts/gen-rule-defaults.py` → `python tests/test-rules.py` → `python scripts/run-benchmarks.py tests/boards/ --gate` 看基准门禁与分数变化 → `design-state.py decide --topic 规则变更 --choice ... --reason ...` 记决策（评分口径变了旧基线不可直接横比）。

### 10. 项目状态与断点续做（`design-state.json`）

- **状态文件**：`./.banshu/design-state.json`（`--state` 可指定），记录：`project`、`currentStage`、`approvals`（四道审批节点：`schematic` 原理图确认 → `layout` 布局确认 → `routing` 布线确认 → `export` 导出确认，各含 status/at/by/note）、`decisions`（设计决策）、`lockedComponents`（锁定器件记录，EDA 内仍以 `primitiveLock` 为准）、`baselines`（每次基线的分数/指标 + 快照副本 `baselines/baseline-NN-*.json`）、`attempts`（已尝试方案/参数/分数/结论）、`bestAttempt`、`nextAction`。
- **命令**（都在 `scripts/design-state.py`）：
  - `init --project <名>`（新项目；`--force` 覆盖）；`resume [--json]`（开工第一件事：打印当前阶段、审批进度、基线、最佳方案、锁定件、最近决策与下一步）；
  - `decide --topic --choice --reason`；`lock U1 J1` / `unlock ...`；
  - `baseline --board board.json`：调 `score-board.py` 打分并把 board.json 复制进 `baselines/`，记入最新基线；
  - `attempt --scheme baseline --score 72.5 [--verdict candidate|kept|rolled_back|failed] [--config engine.json] [--note ...]`：多方案对比与回滚留痕，自动更新 `bestAttempt`；
  - `approve <node> [--note]` / `reject <node> [--note]`：当前阶段 = 第一个未通过的审批节点，全部通过为 `done`；前置未确认会警告但不阻断。
- **续做姿势**：新会话/上下文压缩后先 `design-state.py resume`，按摘要接着做；改版前若基线被覆盖，可从 `baselines/` 的历史快照回滚对比。
- **轮次控制**：`maxTurns` 已提到 80，但原则仍是**把多步操作封装进单个脚本**（快照→打分、布局原语链、预布→重布→体检、导出→验收），减少往返轮次与上下文消耗；`design-state.py` 的 resume 摘要本身就是压缩上下文。

### 11. 失败案例库与运行日志（`run-log.py`）

- **运行存档**：`run-log.py start --project <名> --stage layout` 创建 `.banshu/runs/<runId>/`；`add <run> --kind snapshot|engine-config|drc|report|job-log|netlist|image|note|other --file <path>` 归档文件；`finish <run> --score <分> --verdict pass|fail|rolled_back|partial --failure "<签名>"`（`--failure` 可重复）写结论并更新 `index.json`；`list` 查看历史运行。
- **失败签名**：建议格式 `<类别>:<细节>:<数量>`，如 `drc:Track to Track:3`、`去耦距离超标 C1`、`auto_route_failed`、`validate:缺 GKO`。
- **汇总成库**：`run-log.py summarize` 生成 `failure-library.md` / `failure-library.json`：按失败签名分类聚合（走线间距、板边、槽孔、丝印、去耦、courtyard、未布通、布局原语、布线配置、交付验收、未归类），每类给出**根因 + 已有自动检查/修复脚本 + 处置策略**，并列出高频原始签名与示例运行；未匹配的进入「待沉淀」。
- **飞轮**：每次运行结束记失败签名 → 定期 summarize → 高频失败转成：脚本检查（`score-board.py`/`validate-deliverables.py` + 在 `FAILURE_TAXONOMY` 补映射）、布局模板（`place-block.js`）、修复策略（`drc-fix.js` 等）或规则条目（`rules/*.yaml`）；只能人工的保持人工接管并写进本文档教训。

### 12. 真机校准（`smoke-live.js`）+ 规则落地（`apply-rules.js`）+ 接口门禁（`check-interfaces.py`）

- **真机冒烟 `smoke-live.js`**（只读）：确认工程就绪、必要时自动打开第一块 PCB；逐项探测关键 API（器件/引脚/焊盘/走线/过孔/板框/字符串/网络表/DRC/规则配置/渲染截图/落盘）是否存在及返回形状；输出 `{ok, counts, checks, missingCritical, missingOptional, notes}`。`missingCritical` 非空就别继续跑业务脚本。**实测（V4.1.140）**：`pcb_PrimitiveTrack` 不存在（走线在 `pcb_PrimitiveLine`，宽度字段是 `lineWidth`）、`pcb_PrimitiveSlot` 不存在（槽孔只能从 DRC 的 `Slot Region` 读到）、`pcb_Net.getNetlist()` 返回字符串、矩形板框 `['R',x,y,w,h]` 的 y 是顶边（向下延伸）、DRC 结果是 `{state,totalCount,failedItems,violations:[{errorType,ruleName,obj1Type,obj2Type,position,...}]}`。所有兼容修补见 `skills/easyeda-cli/live-calibration.md`。
- **规则落地 `apply-rules.js`**（invoke 函数体，`--args` 可传 `dryRun`、`rules` 覆盖、`applySpacing:false`、`prune:true`）：
  1. 读当前设计规则配置 `getCurrentRuleConfiguration()`，写入命名规则：`Physics.Track` 的 `Banshu_Track_20mil/24mil/8mil`（min=16mil 电源支路、default=目标线宽、max=100mil）、`Spacing.Safe Spacing` 的 `Banshu_Spacing_8mil`（克隆 `copperThickness1oz` 并把全部间距抬到 ≥8mil）、`Physics.Via Size` 的 `Banshu_Via_12_24`；有改动才 `overwriteCurrentRuleConfiguration()`（实测会切成「自定义配置」）；
  2. 按网表启发式建 `PWR`（电源，不含地）/`GND`/`DIFF`（差分对）网络类：`createNetClass` + 缺失成员 `addNetToNetClass`；
  3. 读 `getNetRules()`，给类条目 **和** 每个 `sub` 成员同时写 `Track`/`Safe Spacing`/`Via Size` 的规则名引用，再 `overwriteNetRules()`；
  4. 读回核对规则名存在性 + 类/sub 字段一致 → `verified.ok`；字段比较带 1e-6 容差（EDA 回写 0.6096→0.6095999999999999），重复运行幂等。
  - **何时跑**：布线前（让引擎和 DRC 口径一致）；已布线板先 `dryRun:true` 评估——把电源/地间距抬到 8mil 会暴露旧走线不符新规（555 Demo 实跑复检 34 条 Track-Track 8mil 违规），属预期，别当成脚本 bug。
- **接口门禁 `check-interfaces.py`**：识别板边连接器（USB/HDMI/RJ45/DC/FPC… 关键词）与排针端子（HDR/XH/CONN-TH…）；板边连接器查开口朝向（局部 -Y，逆时针；沿开口 12mm 内必须有板边）、前沿离边（>80mil 告警）、插拔走廊（前沿→板边，两侧留 30mil，被其它器件压住 → veto）；排针只查贴边（>500mil 告警）。输出 `{veto, connectors, violations, warnings}`，CLI 退出码 1=veto；`score-board.py` 已并入为 `detail.interfaces` 与 `_summary.gate`/`veto`，**不改加权总分**（555 基准仍 55.0）。

### 13. 原理图/网表检查（`check-netlist.py`）+ 设计前置计算（`design-calc.py`）+ 交付深度复核（`validate-deliverables.py` / `panel-plan.py`）

- **原理图/网表层 `check-netlist.py`**：数据源 `--schematic <x.enet>`（JLCEDA 导出的 JSON 网表：`components[].pinInfoMap[].net`）与/或 `--snapshot board.json`（PCB 快照 pads），可加 `--bom`。
  - 错误（退出码 1）：重复位号；**单点网络**（只连一个引脚 = 悬空/漏连）；命名冲突（仅大小写/分隔符不同，如 `vbus` vs `VBUS`）；**别名组拆分**（`rules.nets.alias_groups`：`3V3/3.3V/+3V3`、`5V/+5V/VCC5V` 同时出现 → 疑似同一电源被拆成多个网络）；BOM 缺 LCSC/位号不一致；**原理图↔PCB 一致性 diff**（位号缺/多、网络缺/多、网络成员 `位号.引脚` 不一致）。
  - 提醒：未连网络引脚（按器件汇总，555 的 J1 有 10 个空脚属正常）、无引脚器件、疑似地网络未纳入 `ground_names`、未配对的差分网络（`_P` 无 `_N`）、自动命名网络（`NET5`/`N$1`）。
  - 用法：`python scripts/check-netlist.py --schematic out/Netlist.enet --snapshot board.json --bom out/BOM.csv [--json]`；纯 PCB 快照也能跑：`--snapshot board.json`。
- **设计前置计算 `design-calc.py`**（先算后画；数值取 `rules/design-rules.yaml` 的载流表/过孔/高速目标）：
  - `trace-width --current 3 [--layer outer|inner] [--oz 1] [--dt 10]`：同时算 IPC-2221 公式与 YAML 载流表（log-log 插值/外推），取更保守者向上取整到 1mil；内层按 `inner_layer_factor:0.5` 加宽；>3A 提示铺铜/加厚铜。如 1A→12mil、3A 外层→54mil、3A 内层→141mil、3A 2oz→27mil。
  - `vias --current 3 [--power 1.5 --dt-max 40 --rth-per-via 80]`：`max(载流孔数=ceil(I/1A), 热孔数=ceil(P·Rθ/ΔT), 阵列最小 4)`，给 pitch 0.8~1.2mm；热孔按每孔 80℃/W 经验值，只作量级参考。
  - `power-budget --input 5 --efficiency 0.85 --load "3.3V:0.5" --load "灯带:5V:2"`：总输出功率/输入功率/输入电流，并直接给出输入主干的线宽与过孔建议（5V/11.65W/0.85 → 输入 2.74A → 48mil + 4 孔）。
  - `impedance --type microstrip|stripline|diff --width --height --er [--spacing --thickness] [--target 90 | --preset usb2]`：Hammerstad 微带、带状线、边沿耦合差分（`Zdiff≈2Z0(1-0.48e^-0.96s/h)`）；给 `--target/--preset` 时二分反推线宽（如 h=0.2/spacing=0.2/er=4.2 的 90Ω → 宽 0.338mm）。**是工程估算，投板前以板厂叠层/阻抗计算为准。**
- **交付深度复核 `validate-deliverables.py`**（除层名/钻孔文件存在外，新增）：
  - `parse_gerber` 逐层解析 `%FSLAX..%/%MOMM%/%ADD/G01 X..Y..D0x` → 光圈数/图元数/包围盒(mm)，报告成表；铜层（GTL/GBL）与板框 GKO 不得为空；铜层 bbox 超出板框 >0.5mm 报错，非铜丝印/阻焊超 >3mm 仅提醒；GKO 尺寸用于复核板框；
  - `parse_excellon` 解析 `.DRL`：PTH/NPTH、刀具直径、孔数、bbox；PTH 总孔数为 0 或文件标 PTH 却 0 孔 → 报错；孔径 < `dfm.min_drill_mil` 提醒；`Drill_*Via*.DRL` 孔数与 `snapshot.viaCount` 不一致只提醒；
  - BOM：编码自动识别（UTF-16 BOM/UTF-8/GBK）、分隔符自动（Tab/逗号）、位号重复报错、LCSC 编号校验；与网表/snapshot 位号三方核对；
  - `--cpl` 坐标文件（Designator/Mid X/Mid Y/Layer/Rotation）：列齐全、坐标数值、层合法、位号不重复、与 BOM/网表位号一致（缺/多都报错）；
  - Demo 555 实测：GKO 25.4×27.94mm，GTL 260 图元，PTH 26 孔 + NPTH 2 孔（Via 12 孔 = snapshot.viaCount），全套通过。
- **拼板规划 `panel-plan.py`**（不改 EDA、不出 Gerber）：按目标联数枚举行列取面板面积最小方案；工艺边默认 5mm 并校验在 `dfm.edge_rail_mm` 3~8mm 内（加在长边）；V-cut 留 0 间距并给切割线坐标，CNC 留间隙（默认 2mm）；输出每联左下角坐标 + 3 个 L 型 Mark 点（距边 3mm）+ 利用率与注意事项（V-cut 到走线 ≥0.4mm、矩形板才适合 V-cut）。用法：`python scripts/panel-plan.py --snapshot board.json --qty 4 [--method vcut|cnc] [--cols --rows]`。

### 14. 算法与知识层（v1.2.0：规则检索 / 布局增强 / 协商铺地 / 等长 / 视觉 diff / 基准门禁）

- **规则检索 `rule-search.py`**：`rules/pcb-rules.jsonl` 870 条（baseline 136 / crawled 734；routing 211、stackup 133、grounding 92、highspeed 84、library 75、rf 62、emc 52、dfm 39、placement 33、thermal 33、power 31、analog 13、workflow 12）。用法：`python scripts/rule-search.py "差分 等长"`、`--dim highspeed`、`--id HS-02 --json`、`--dims`、`--limit N`、`--all`；匹配打分 ID +3 / text +2 / dim +1，baseline 略优先；无命中退出码 1。Agent 主文件已瘦身为「工序+闸门+工具索引」（262 行/38KB），详细经验在 `agents/references/` 7 个文件按阶段读。
- **布局增强 `optimize-layout.py`**：state=(x,y,rotation,mirror)；退火算 HPWL/重叠/板边/去耦/功能簇跨度/禁布区/限高；功能簇 = 信号网（非 GND/电源）连通分量 + 显式 `clusters`；`rotation.fixed_designator_prefixes`（J/USB/HDR/CON/SW）禁转，`mirror.designator_prefixes`（R/C/L）+ `max_pads:2` 才可镜像；`keepouts` 支持矩形/max_height_mm，`height` 支持默认/全局/按封装前缀；指标多出 `clusterViolations/keepoutViolations/heightViolations/clusters`；CLI `--no-rotate/--no-mirror`。555 板实测 HPWL 8741→2645mil、旋转 8/镜像 6、J1/J2 未旋转、各类违规 0。`place-block.js` 增 5 个模板（typec-charge/mcu-minimal/i2c-sensor/usb-uart/dual-power）与角色 `anchor`/`prefix`，共 9 个模板。`apply-layout.js` 写回 rotation/mirror（mirror→底层 id=2，**未真机验证**，见 live-calibration）。
- **布线协商与修复 `preroute.js` / `drc-fix.js`**：`preroute.js` 新增 `ordering:'difficulty'|'listed'`、`negotiation:true`、`negotiationRounds:3`、`maxRipUps:2`；A* 障碍把其它网已规划段（`plannedSegments`）算进去；被挡时拆优先级≤自己且粗包围盒相交的已布网→重试→恢复/重布，返回 `negotiation.ripUps` 与 `ordered`；差分项带 `skewMil`。`drc-fix.js` 分类 12 类（slot/unconnected/silkscreen/board-edge/track-edge/short/via-clearance/hole/track-clearance/clearance-other/other），`via-clearance` 仅 `!hasTrack` 删孤立过孔（`maxViaDeletes`），`Track to Via` 有走线时归 `track-clearance` 删线；`manual` 带 `suggestion`；返回 `classes`/`viaDeleteResults`。
- **铺铜与等长自动化**：`check-pour.py` 用格栅连通分量查孤岛（同网对象分量算已连接，独立分量=孤岛，报告并与 DRC Island 语义对照）+ 同网焊盘四边自由采样 `<2` 判 `single-spoke`/`disconnected`（0 边）；有铺铜问题退出码 1。`match-length.py` 配对 `_P/_N`、`+/-` 等后缀（或 `--pair A_P:A_N`），读 YAML 等长公差（默认 5mil），算 skew/过孔一致性与 45° 蛇形计划（bump 新增长度 `2a(√2−1)`，节距 `≥max(3W,spacing)`）；`apply-length.js` 删原直线段并按计划建蛇形段。
- **视觉语义与 diff `render-board.py`**：连接器开口箭头（复用 `check-interfaces.py` 的 `classify_connector`/`opening_vector`/`load_connector_rules`，绿=朝外/红=朝内/黄=排针）、极性件 +/-（二极管/LED 阳极+阴极-、电解电容 +/-）、位号碰撞红框（位号互撞/压其它焊盘）；`--diff old.json` 差异叠加图 + JSON（moved/added/removedComponents、addedTracks/removedTracks、addedVias/removedVias、drc before/after/delta、identical），`--diff-json` 可单独落盘。
- **一致性**：`gen-rule-defaults.py` 把 `layout.yaml` constraints 生成到 4 个 JS 布局脚本 `DEFAULTS` 块并核对 `design-rules.yaml` placement 一致；`run-benchmarks.py` 按 `spec.json targetMetrics` 判 PASS/FAIL（含连接器 veto）、`--baseline` 记 regression、`--gate` 失败退出码 1、`--regress-tolerance` 容差。

### 验证方法（改脚本/规则后必做）

- `python tests/test-rules.py`：YAML 解析 + 规则关键数值 + score-board 权重覆盖 + validate DFM 规则 + optimize-layout 读规则 + gen-rule-defaults DEFAULTS 同步（27 项）；
- `python tests/test-design-state.py`：init/decide/lock/baseline（555 板 55.0 分）/attempt/approve/reject/resume 全流程（12 项）；
- `python tests/test-run-log.py`：start/add/finish/list/summarize，失败分类聚合与「待沉淀」输出（10 项）；
- `node tests/test-layout-primitives.cjs`：layout/place-near-pin/place-block（含 5 个新模板）/apply-layout（21 项）；
- `node tests/test-routing-strategies.cjs`：预布（含难度排序与协商避让）、铺铜缝合、丝印、DRC 扩类（12 类/删孔/建议）、apply-length（32 项）；
- `node tests/test-apply-rules.cjs`：apply-rules 的 dryRun/写入/网络类/幂等/applySpacing 关闭（16 项）；
- `python tests/test-render-board.py`：渲染/PNG/ASCII/DRC 单位 + 连接器箭头/极性/位号碰撞/diff 叠加与 CLI（33 项）；
- `python tests/test-layout-optimizer.py`：旋转/镜像/功能簇/禁布区/限高/555 冒烟（17 项）；
- `python tests/test-pour-check.py`：孤岛/热焊盘/干净铺铜/DRC 语义/CLI 退出码（10 项）；
- `python tests/test-match-length.py`：配对/skew/蛇形计划/过孔一致性/CLI（16 项）；
- `python tests/test-check-interfaces.py`：连接器识别/朝向/走廊阻挡/无板框/score 门禁/CLI 退出码（16 项）；
- `python tests/test-check-netlist.py`：Demo `.enet`+board+BOM 三源通过、单点网络/重复位号/命名冲突/别名拆分/差分未配对/自动命名、原理图↔PCB 差异、BOM 位号不一致、CLI 退出码（19 项）；
- `python tests/test-validate-deliverables.py`：Demo 全套验收、Gerber/Excellon 解析、空铜层/铜层出框/空 PTH、坐标文件好坏例、snapshot 位号不一致（17 项）；
- `python tests/test-design-calc.py`：1A/3A/内层/2oz 线宽、过孔（载流+热）、电源预算、微带/差分/带状阻抗与 90Ω/50Ω 反推、CLI JSON（19 项）；
- `python tests/test-panel-plan.py`：板尺寸推导、2×2 V-cut 面板/切割线/Mark 点、横向板、CNC 间隙、工艺边告警、自动选优（9 项）；
- `python tests/test-benchmarks-gate.py`：指标提取/门禁判定/连接器 veto/--gate 退出码/基线回退（12 项）；
- 全量共 16 个测试脚本、286 项断言；相关真机未验证项见 `skills/easyeda-cli/live-calibration.md` 第 4 节（含 `apply-layout.js` 镜像写回）。
