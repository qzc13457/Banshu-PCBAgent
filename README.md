<p align="center">
  <img src="avatars/expert.png" width="140" alt="板叔头像" />
</p>

<h1 align="center">板叔 · PCB 设计专家</h1>

<p align="center">
  <strong>用自然语言驱动嘉立创 EDA 专业版，从原理图到可打样文件的全流程 PCB 设计 Agent。</strong>
  <strong>#嘉立创EDA AI生态热身赛</strong>
  
</p>

<p align="center">
  <img src="https://img.shields.io/badge/WorkBuddy-Agent%20Expert-4B6BFB" alt="WorkBuddy Agent Expert" />
  <img src="https://img.shields.io/badge/JLCEDA%20Pro-v4.1.70%2B-FF6A00" alt="JLCEDA Pro v4.1.70+" />
  <img src="https://img.shields.io/badge/OS-Windows%20%7C%20macOS%20%7C%20Linux-2EA44F" alt="Platform" />
  <img src="https://img.shields.io/badge/version-1.2.0-blue" alt="Version 1.2.0" />
</p>

「板叔」是一个面向硬件工程师的 PCB 设计 Agent 专家包（WorkBuddy Expert）。它不只是给建议，而是通过 `easyeda-cli` 直接驱动你本机安装的 **嘉立创 EDA 专业版（JLCEDA Pro）** 桌面客户端，在真实工程里完成器件选型、原理图绘制、PCB 布局布线、DRC 校验与生产文件导出。

> 一句话：**描述你的电路需求，板叔负责选型、画原理图、摆器件、布线，最后交付可直接打样的 Gerber 与 BOM。**

## 目录

- [核心亮点](#核心亮点)
- [功能一览](#功能一览)
- [工作流程](#工作流程)
- [内置工程知识](#内置工程知识)
- [量化闭环工具链](#量化闭环工具链感知--决策--执行--验证)
- [人机协作与人工接管](#人机协作与人工接管)
- [环境要求](#环境要求)
- [安装](#安装)
- [快速开始](#快速开始)
- [版本与更新记录](#版本与更新记录)
- [仓库结构](#仓库结构)
- [常见问题](#常见问题)
- [已知限制与免责声明](#已知限制与免责声明)
- [参与贡献](#参与贡献)
- [许可](#许可)

## 核心亮点

- **真实操作 EDA**：通过嘉立创 EDA 专业版 CLI 操作真实客户端与工程文件，放置器件、画导线与网络标签、绘制板框、自动布线、导出 Gerber/BOM，而不是只生成文本方案。
- **开箱自包含**：`easyeda-cli` 操作手册、客户端探测脚本、布局布线知识库全部随专家包内置，通过 `plugin.json` 自动加载，无需再额外安装同名 Skill。
- **内置工程经验**：沉淀 22 条自动布线优化规则（四层：操作/质量/信号/收口），并内置四套知识库——《PCB 设计规则知识库》（26 章）、《PCB 器件布局规则及注意事项》（18 章）、《PCB 器件布局与 Layout 技巧手册》（11 章，讲"手法 How"）与《硬件设计规范手册》（v2.0 合订本：阶段门 G0–G6、设计输入清单、全流程易漏问题约 150 条、检查表、70 例案例库），设计中主动套用；规则冲突时以器件 Datasheet / 原厂 Layout Guide 为准。
- **读图视觉复核**：几何脚本是尺子，渲染图是眼睛。`render-board.py` 把 board.json 画成标注图（位号/网络/飞线/DRC/锁定件，零依赖 PNG；无读图能力时降级 `--ascii` 区域表），板叔自己读图检查 DRC 查不出的语义错误（连接器方向、极性标记、丝印遮挡、装配观感），改前改后成对存图做视觉回归，交付前再做目检。
- **算法化布局**：布局原语脚本（`place-block` 模块模板 / `place-near-pin` 贴脚摆放 / `legalize` 推开重叠）+ 连接度退火优化（`optimize-layout.py` + `apply-layout.js`），全程只动未锁定件、锁定件当固定锚点，把"手填坐标"升级成可复算的算法。
- **布线策略库**：关键网络先预布（`preroute.js` 10mil 栅格 A*：电源主干/差分对/晶振）→ 其余网络 `KEEP` 模式自动布线 → `pour-stitch.js` GND 铺铜 + 板边缝合孔 → `silkscreen-tidy.js` 整理位号 → `drc-fix.js` 按类型修 DRC（走线间距删线重布、板边挪件、槽孔交人工）。
- **人机协作布局**：人负责定边界、锁定关键器件，AI 只布局未锁定器件；每轮输出 DRC 与渲染图供人查看，再用一句话精准微调。
- **知道何时求助**：盲试不过三、越改越差时，自动回退到最近稳定基线并给出具体的接管建议；人工在 EDA 里改完后，它读回状态继续剩余工作。
- **工程化底座**：数值规则抽成机器可读 `rules/*.yaml`（脚本直接读取执行，不靠模型记忆）；`design-state.py` 把设计决策、锁定件、基线、方案分数与四道审批节点落盘，随时断点续做；`run-log.py` 存档每次运行并把高频失败归纳成失败案例库，映射到已有检查/修复脚本，形成「失败 → 检查」飞轮。
- **可打样的交付物**：输出 Gerber（含铜层、钻孔、丝印、阻焊、钢网、板框）、带 LCSC 立创编号的 BOM 与网表，并回读磁盘校验文件完整性。

## 功能一览

| 阶段 | 能力 | 产出 |
| --- | --- | --- |
| 原理图设计 | 需求分析 → 器件选型（库搜索获取 `libraryUuid`、封装与 LCSC 编号）→ 放置器件 → 绘制导线与网络标签 → 网表验证 | 连接正确的原理图与网表 |
| PCB 布局布线 | 原理图导入 → 人机协作布局 → 板框绘制 → 带优化规则的自动布线 → DRC 校验 → 视觉复核（读图自检） | 低过孔、0 违规、全布通且观感合理的走线 |
| 生产交付 | 导出 Gerber、BOM、网表，回读核对位号与网络数量，输出渲染图 | 可打样的生产文件与交付报告 |

交付结果以结构化形式报告：器件清单（位号、器件、封装、关键参数、LCSC 编号）、布线关键指标（层数、焊盘数、网络数、导线数、过孔数、违规数、布通率）以及交付文件的绝对路径与用途说明。

## 工作流程

```mermaid
flowchart LR
    A[需求沟通] --> B[环境探测]
    B --> C[选型与原理图]
    C --> D[网表验证]
    D --> E[导入 PCB]
    E --> F[人机协作布局]
    F --> G[带规则自动布线]
    G --> H[DRC 体检与视觉复核]
    H -->|反馈微调| F
    H -->|校验通过| I[导出 Gerber / BOM / 网表]
```

1. **环境探测与续做**：自动定位本机嘉立创 EDA 专业版客户端，检查版本、发行版（大陆版 / 国际版）与桥接状态，并切换到半离线模式建立持久会话；先用 `design-state.py resume` 看有没有断点，有就从上次的阶段/基线接着做。
2. **方案与选型**：先确认关键设计决策（供电方式、充电管理、保护方案等），用 `design-state.py decide` 落盘，再检索器件库锁定型号、符号与封装。
3. **绘制原理图**：创建工程与原理图页，放置器件、绘制导线与网络标签，最后用网表核对全部连接，请用户确认（`approve schematic`）。
4. **转 PCB（人机协作）**：导入器件与网络后，由人画板框、锁定关键器件，AI 只布局未锁定件；先用 `rule-search.py` 按当前阶段检索规则经验，再走布局原语（模板/贴脚/推开/退火，含旋转/镜像/功能簇/限高/禁布区）→ `check-interfaces.py` 连接器朝向一票否决 → 布线策略库（难度排序预布 + 协商拆线重布 → 铺铜/缝合 → `check-pour.py` 孤岛/热焊盘检查 → 丝印 → DRC 分类修复 → 差分等长 `match-length.py`/`apply-length.js`）、跑 DRC、**出标注图先自检（连接器开口箭头/极性/位号碰撞红框）**，改版用 `render-board.py --diff old.json` 做视觉回归，再把图交给人按反馈迭代；每轮体检后 `design-state.py baseline` / `attempt` 记分，布局/布线分别 `approve`。
5. **导出交付**：导出 Gerber、BOM、网表到本地工程目录，跑 `validate-deliverables.py` 验收、`run-benchmarks.py --gate` 过基准门禁，回读磁盘验证内容完整，报告文件路径与打样说明；`approve export` 后 `run-log.py finish` 归档本次运行与失败签名。

## 内置工程知识

### 布线优化规则

Agent 主文件（`agents/pcb-design-expert.md`）固化了 **22 条自动布线经验，按四层组织**：

- **操作层（7 条）**：先板框后布线、布局优先、电源网络加粗、层方向策略、极速引擎、作业模型轮询、先建规则再布线。
- **质量层（6 条）**：线宽按载流算、3W/4W 间距串扰、45° 拐角禁颈缩、过孔三禁与载流、参考平面与回流过孔、布线顺序八步。
- **信号层（5 条）**：差分对优先级、等长=等延时、残桩背钻阈值、BGA 扇出算式、串阻/端接位置。
- **收口层（4 条）**：布线后铺铜避让、DRC 清零 + 人工复核、DFM 底线、交付验证。

### 随包知识库

| 文件 | 内容 |
| --- | --- |
| `skills/easyeda-cli/SKILL.md` | JLCEDA Pro CLI 操作手册：探测、会话与 `invoke`、Source API 原理图操作、PCB 作业模型、人机协作布局、导出与铁律 |
| `skills/easyeda-cli/design-rules-reference.md` | 《PCB 设计规则知识库》v1.0：26 章 + 5 附录，覆盖布线、电源/信号完整性、高速接口、EMC、安规、热设计、DFM/DFA/DFT、评审清单与错误案例 |
| `skills/easyeda-cli/placement-rules-reference.md` | 《PCB 器件布局规则及注意事项》v1.0：18 章，覆盖布局十步法、分区与地规划、courtyard 间距、按器件/模块的布局模板、约 120 条评审检查表与 30 例常见错误 |
| `skills/easyeda-cli/layout-techniques-reference.md` | 《PCB 器件布局与 Layout 技巧手册》v1.0：11 章 + 3 附录，讲"手法 How"——布局十手法、布线八步、BGA 扇出算式、去耦/DCDC/晶振/MOS 关键器件技巧、差分/等长/残桩实测数值、反技巧 20 条、救火技巧与速查卡 |
| `skills/easyeda-cli/hardware-design-handbook-reference.md` | 《硬件设计规范手册》v2.0 合订本：阶段门 G0–G6、交付物矩阵、18 项设计输入清单、DFx 目标、原理图/布局/布线制造全文、全流程易漏问题约 150 条、六道阶段门检查表、70 例案例库与附录模板 |
| `skills/easyeda-cli/pcb-design-tips-270101-reference.md` | 《PCB 设计技巧手册》增补（270101）：实测口径与速查卡 |
| `skills/easyeda-cli/live-calibration.md` | 真机校准记录：API 实测结果、字段口径与未验证项（如 apply-layout 镜像写回） |
| `rules/pcb-rules.jsonl` | 结构化规则库 **870 条**（baseline 136 / crawled 734），覆盖 routing/stackup/grounding/highspeed/library/rf/emc/dfm/placement/thermal/power/analog/workflow，供 `rule-search.py` 检索 |

Agent 主提示词（`agents/pcb-design-expert.md`，已瘦身为 262 行 / 38KB 的「工序 + 闸门 + 工具索引」）只保留流程约束与速查，详细经验按阶段放在 `agents/references/`（7 个文件），用到哪个阶段读哪个，避免一次性灌满上下文：

| 阶段 | 何时读 | 参考文件 |
| --- | --- | --- |
| 布局阶段经验 | 布局/摆件/禁布区/限高相关 | `agents/references/stage-layout.md` |
| 布线阶段经验 | 预布/重布/铺铜/DRC 修复相关 | `agents/references/stage-routing.md` |
| 视觉复核经验 | 出图自检与视觉回归 | `agents/references/stage-vision.md` |
| 设计规则知识 | 查具体规则条目 | `agents/references/knowledge-design-rules.md` |
| 技巧手册（270101） | 查实测数值/技巧 | `agents/references/knowledge-tips-270101.md` |
| 硬件设计规范手册 | 查阶段门/交付物/案例 | `agents/references/knowledge-hw-handbook.md` |
| 工程化/工具链背景 | 查脚本职责与回归方式 | `agents/references/engineering.md` |

**规则检索（`scripts/rule-search.py`）**：需要某条具体规则时不用翻整本手册，直接查 870 条规则库（零依赖，纯标准库）：

```bash
python scripts/rule-search.py "差分 等长"          # 关键词检索（默认返回 8 条）
python scripts/rule-search.py --dim highspeed      # 按维度筛
python scripts/rule-search.py --id HS-02 --json    # 按编号取详情
python scripts/rule-search.py --dims               # 看各维度条目数
```

常规任务直接用下表硬规则速查，遇到具体领域问题再按需检索或翻阅原文。例如：

| 主题 | 关键规则 |
| --- | --- |
| 线宽与载流 | 常规最小线宽/间距 0.15/0.15 mm（6/6 mil）；1 oz 铜、ΔT=10℃ 时按 50% 降额取用；大电流优先铺铜 + 多过孔 |
| 去耦电容 | 0.1 µF 距 IC 电源脚 ≤2 mm 且同层；每个电容独立过孔；路径为「电源平面 → 过孔 → 电容 → 过孔 → IC 脚」 |
| 晶振 | 距 IC ≤10 mm（32.768 kHz ≤5 mm），不跨层不过孔，下方挖空并包地 |
| ESD / TVS | 紧贴连接器 ≤5 mm，地脚短粗或多过孔直连地平面，先保护后走线 |
| DFM 底线 | 环宽 ≥0.15 mm，阻焊桥 ≥0.1 mm，丝印不压焊盘且距焊盘 ≥0.15 mm，板框层必须闭合 |

## 量化闭环工具链（感知 → 决策 → 执行 → 验证）

板叔最大的短板是「看不见电路板」——无头模式下只有文本和零散坐标，只能靠人看图反馈。为补齐这一环，专家包内置了一套**量化闭环脚本**，让板叔能自己判断「这版布局/布线好不好」，把「凭感觉盲调」变成「有指标、可比较、能回滚」：

| 脚本 | 环节 | 作用 |
| --- | --- | --- |
| `board-snapshot.js` | 感知 | 只读导出器件/焊盘/网络/走线/过孔/板框/槽孔/DRC 为 board.json |
| `render-board.py` | 感知（视觉） | board.json → 标注图 PNG（顶层/底层/位号/飞线/DRC；**连接器开口箭头绿=朝外/红=朝内、极性件 +/- 标记、位号碰撞红框**）；`--diff old.json` 输出两版差异叠加图 + JSON（移动器件/增删走线过孔/DRC 变化）；`--ascii` 区域占用表 |
| `render-shot.js` | 感知（视觉） | 把当前 PCB 渲染图落盘 PNG，供视觉复核 / 视觉回归 |
| `score-board.py` | 决策 | 权重制体检分数（默认满分 90，权重/阈值来自 `rules/scoring.yaml`）：未布通、去耦距离、courtyard 重叠、距板边、DRC 分类、过孔数、走线长；连接器 veto 一票否决 |
| `make-engine-config.js` | 决策 | 从网表自动推导网络类（电源加粗/电流等级/差分对/层方向），生成 2–4 套布线配置候选 |
| `design-calc.py` | 决策（前置计算） | 线宽载流（IPC-2221 + 规则表取保守值）、过孔数量、功耗预算、微带/带状/差分阻抗估算与反推线宽 |
| `rule-search.py` | 决策（知识检索） | 检索 `rules/pcb-rules.jsonl` 870 条规则：关键词/维度/编号/JSON 输出 |
| `check-interfaces.py` | 验证（一票否决） | 连接器识别与朝向判定（开口向量/插拔净空/贴边/走廊阻挡）；veto 时不得进入布线/导出 |
| `check-netlist.py` | 验证（网表） | 网表体检：电源别名拆网、自动命名网络、单点/悬空网络、重复位号、BOM↔网表↔PCB 一致性 |
| `check-pour.py` | 验证（铺铜） | 铺铜格栅连通分量查孤岛（DRC Island 语义复核）+ 同网焊盘热焊盘辐条数量（<2 边告警） |
| `match-length.py` | 验证/执行（等长） | 自动识别差分对（_P/_N、+/- 等），算组内 skew/过孔数，输出蛇形补偿计划（45° 蛇形、节距≥3W） |
| `apply-length.js` | 执行（等长） | 按 `match-length.py --plan-out` 的计划删原直线段并画蛇形走线（dryRun 可预览） |
| `validate-deliverables.py` | 验证 | 交付前验收：Gerber 层齐全、钻孔 PTH/NPTH 分开、板框闭合、BOM 有 LCSC 编号、器件数一致 |
| `run-benchmarks.py` | 验证（门禁） | 批量跑基准板：按 `spec.json` 的 `targetMetrics` 判 PASS/FAIL、`--baseline` 判相对基线回退，`--gate` 失败退出码 1 |
| `panel-plan.py` | 执行（拼板） | 拼板方案：行列阵列、工艺边（规则边距范围）、V-cut/CNC、Mark 点、利用率（只规划不改 EDA） |
| `place-block.js` | 布局（执行） | 9 个模块模板（buck/ldo/usbc/xtal/typec-charge/mcu-minimal/i2c-sensor/usb-uart/dual-power）：按锚点 IC 引脚网络绑定角色并摆放，支持角色 `anchor`/`prefix` |
| `place-near-pin.js` | 布局（执行） | 按引脚几何把小器件（去耦/分压/限流）摆到锚点引脚旁：自动旋转、网格吸附、碰撞检测 |
| `legalize.js` | 布局（执行） | 碰撞检测 + 推开重叠（只动未锁定件，锁定件为固定锚点） |
| `optimize-layout.py` | 布局（决策） | 退火优化：HPWL + 去耦 + 重叠 + 板边 + **功能簇跨度 + 禁布区 + 3D 限高**；支持**旋转/镜像**（连接器/排针/开关禁转，镜像仅 R/C/L 两脚件），输出 layout-targets.json |
| `apply-layout.js` | 布局（执行） | 布局结果批量写回 EDA：坐标/旋转/镜像（只动未锁定件）；`bottomLayerId=2` 的镜像写回待真机校准 |
| `gen-rule-defaults.py` | 规则（生成） | 从 `rules/layout.yaml` / `design-rules.yaml` 生成 JS 布局脚本的 DEFAULTS 块并校验同步（`--check`） |
| `preroute.js` | 布线（执行） | 关键网络预布：10mil 栅格 A*（电源主干/差分对/晶振），**按难度排序 + 协商式避让（被挡拆低优先级已布网络→重试→恢复/重布，记 ripUps）**，再 KEEP 模式让引擎布其余网络 |
| `pour-stitch.js` | 布线（执行） | GND 铺铜（顶层/底层）+ 重建覆铜 + 板边缝合过孔（SUTURE） |
| `silkscreen-tidy.js` | 布线（执行） | 位号压焊盘时挪到器件外框外侧（上→下→左→右） |
| `drc-fix.js` | 验证/修复 | DRC 按 12 类修复：走线间距删线重布、器件出板边挪件、过孔间距删孤立过孔（不误删有走线连接的过孔）、槽孔/丝印/未布通给处理建议交人工，返回分类计数 |
| `rules/*.yaml` + `rules_loader.py` | 规则（配置） | 机器可读规则（设计规则/评分/布局）+ 零依赖 YAML 读取器；Agent 用 `--get` 取值 |
| `apply-rules.js` | 规则（执行） | 把线宽/间距/过孔规则与网络类（PWR/GND/DIFF）写进 EDA 设计规则配置并读回核对 |
| `design-state.py` | 状态（续做） | 项目状态落盘：设计决策、锁定件、基线快照、方案分数、四道审批节点；`resume` 输出断点续做摘要 |
| `run-log.py` | 归档（飞轮） | 运行存档（快照/配置/DRC/报告/日志）+ 失败签名汇总生成失败案例库，映射已有检查/修复脚本 |
| `smoke-live.js` | 校准（真机） | 任意 EDA 脚本首跑前做 API 冒烟：检查 API 是否存在、返回结构非空，输出 missingCritical/optional |

**基准测试集**（`tests/boards/`）收录 8 块代表性板：555 呼吸灯、Type-C 充电、LDO、Buck、MCU 最小系统、I2C 传感器、USB 转串口、双面板电源。每块板含 `spec.json`（黄金网表、目标尺寸、`targetMetrics`：drc/unrouted/decouplingRate/courtyardOverlap/edgeOkRate）；目前 555 呼吸灯附真实 `board.json` 快照可直接跑，其余板待真机导出快照后纳入门禁。`run-benchmarks.py --gate` 是改动后的回归门禁，`--baseline` 用来判定总分是否相对基线回退。

### 视觉复核（读图能力，感知层第二通道）

几何脚本是尺子（量得准但看不出语义），渲染图是眼睛（看得出对错但量不准距离）——两者互补：

- **标注图优先**：`python scripts/render-board.py board.json --out board.png`（纯标准库、零依赖）直接画出顶层红/底层蓝/通孔焊盘黄/过孔橙/飞线绿虚/DRC 红叉/锁定件青框/位号白字；并自动叠加语义标注：**连接器开口箭头（绿=朝外、红=朝内、黄=排针/端子，复用 `check-interfaces.py` 的开口向量）**、**极性件 +/- 标记（二极管/LED 阳极+ 阴极-，电解电容+/-）**、**位号碰撞红框（位号文字互撞或压其它焊盘）**；JSON 摘要给出 `connectors/polarityMarks/labelCollisions`；`--no-connectors/--no-polarity/--no-label-check` 可关闭；`--ascii` 输出区域占用表，宿主不支持读图时降级使用。客户端真实渲染用 `render-shot.js`（`getCurrentRenderedAreaImage` 落盘 PNG）。
- **看图清单**：① 语义错误（连接器朝向、极性标记、丝印压焊盘/遮挡、器件出框贴边）→ ② 布局质量自评（分区、电源路径、密度、观感）→ ③ 走线观感（电源主干、绕远、粗细）→ ④ 交付前目检（丝印可读、极性可见、连接器朝向、装配无遮挡）。
- **交叉验证防幻觉**：视觉结论必须用几何数据复核（如"位号压焊盘"→ 用坐标距离核实；"贴边"→ 用距板边数值核实），冲突时以几何为准。
- **视觉回归**：改前改后成对存图（`shots/<board>-<stage>-<n>.png`），保留最近 3 轮；也可直接 `python scripts/render-board.py new/board.json --diff old/board.json --out diff.png --diff-json diff.json`，叠加显示删除走线（红虚线）/新增走线（绿虚线）/旧位置→新位置（黄框+箭头），JSON 给出移动器件、增删走线过孔与 DRC 变化，`identical` 可做机器判定。
- **触发点**：布局完成后、布线完成后、每次微调/重布前后、交付前、人工接管前后——按检查点出图，不是每改一个坐标都截。

### 布局原语与自动布局（把"手填坐标"升级成真算法）

手填坐标靠 LLM 空间想象力，不稳定。以下脚本把布局变成**可复算、可复现、尊重锁定件**的算法（全程只动 `primitiveLock=false` 的器件）：

| 步骤 | 脚本 | 做什么 |
| --- | --- | --- |
| 1 | `place-block.js` | 9 个模块模板：buck/ldo/usbc/xtal + typec-charge/mcu-minimal/i2c-sensor/usb-uart/dual-power，按锚点 IC 引脚网络自动绑定角色（CIN/L/COUT/RFB/CC1/CC2/晶振/复位/BOOT/D±串阻/保护二极管等）并摆到引脚旁；角色可用 `anchor` 换锚点、`prefix` 限定位号前缀 |
| 2 | `place-near-pin.js` | 按引脚几何摆单件：锚点选 U 开头 IC + 电源网络优先，自动旋转让另一焊盘朝外，网格吸附 + 碰撞检测 |
| 3 | `legalize.js` | 推开重叠：双未锁各推一半、一锁一未锁推未锁的、双锁只记 conflicts 交人工 |
| 4 | `optimize-layout.py` | 连接度退火：HPWL×1 + 重叠×30 + 板边×20 + 去耦×8 + 功能簇×6 + 禁布区×40 + 限高×25；state 含 `(x,y,rotation,mirror)`，带旋转/镜像移动（J/USB/HDR/CON/SW 禁转、仅 R/C/L 两脚件可镜像）；锁定件固定锚点，输出坐标 JSON |
| 5 | `apply-layout.js` | 读 layout-targets.json 批量写回 EDA 坐标/旋转/镜像（`onlyUnlocked` 保护锁定件；镜像写回底层 id=2 待真机校准） |
| — | `gen-rule-defaults.py` | 把 `rules/layout.yaml` 的网格/间隙/板边距生成到 4 个 JS 布局脚本的 DEFAULTS 块，`--check` 校验同步（`test-rules.py` 覆盖） |

**验证**：`node tests/test-layout-primitives.cjs`（mock EDA + 555 板真实数据，21 项断言，含 5 个新模板）；`python tests/test-layout-optimizer.py`（旋转/镜像/功能簇/禁布区/限高/555 冒烟，17 项断言）；`python scripts/optimize-layout.py tests/boards/555-breath/board.json` 看 HPWL 是否下降、各类违规是否归零（555 板实测 HPWL 8741→2645 mil，旋转 8 次、镜像 6 次，J1/J2 未被旋转）。

### 布线策略库（关键网络预布 → KEEP 重布 → 铺铜/缝合 → 丝印 → DRC 修复）

自动布线只跑一次质量看运气。把布线拆成可组合、可单独验证、可回滚的策略步骤：

| 步骤 | 脚本 | 做什么 |
| --- | --- | --- |
| 1 | `preroute.js` | 关键网络（电源主干/差分对/晶振）用 10mil 栅格 A* 预布成走线（避让其它网络焊盘/走线/过孔），再以 `KEEP` 模式 + `skipNets` 让引擎布其余网络；差分对 P 布完 N 平移同形路径；**多网排序按难度（优先级打底）+ 协商式避让**：被挡时拆掉优先级更低且包围盒相交的已布网络→重试→恢复/重布被拆网络，结果记 `negotiation.ripUps` |
| 2 | `pour-stitch.js` | 顶层/底层 GND 铺铜（`PCB_PrimitivePour.create` + `rebuildAllCopperRegions`）+ 板边缝合过孔（`viaType=SUTURE`，避开焊盘/已有过孔） |
| 3 | `silkscreen-tidy.js` | 位号文本压焊盘时，按 上→下→左→右 挪到器件外框外侧；无位置返回 `no-fit` 交人工 |
| 4 | `drc-fix.js` | DRC 展平分类扩展到 12 类：走线间距/走线-过孔删线重布、器件出板边挪件、**过孔间距删孤立过孔（有走线连接的不误删）**、板边/短路/槽孔/丝印/未布通分别给处理建议（`suggestion`）交人工；返回 `classes` 计数，复检变差提示回滚 |
| 5 | `match-length.py` | 自动识别差分对并检查组内等长（默认 ±5mil，来自 `design-rules.yaml` 的 `usb_connector_zh.intra_pair_skew_mil`，支持 `--tolerance` 覆盖）、过孔数一致性；对超限对给出 45° 蛇形补偿计划（`--plan-out`） |
| 6 | `apply-length.js` | 按计划删掉原直线段并绘制蛇形走线（`dryRun/deleteOld/lockNew` 可配），无匹配原线记 `unmatched` 不新建 |
| — | `check-pour.py` | 铺铜验收：格栅连通分量查孤岛（与 DRC Island 语义复核）、同网焊盘热焊盘自由边 <2 判 single-spoke/disconnected |

> 泪滴（teardrop）在 JLCEDA CLI 中无 API，跳过或人工加；槽孔冲突（如 USB-C 定位槽）自动改风险高，默认交人工接管。

**验证**：`node tests/test-routing-strategies.cjs`（mock EDA + 555 板真实数据，32 项断言，含协商避让/DRC 扩类/等长应用）；`python tests/test-pour-check.py`（10 项：孤岛/热焊盘/干净铺铜/DRC 语义/CLI 退出码）；`python tests/test-match-length.py`（16 项：配对/skew/蛇形计划/过孔不一致/CLI）；`python tests/test-render-board.py`（33 项：渲染、箭头、极性、碰撞、diff）。

### 工程化与知识升级（规则配置 / 断点续做 / 失败案例库）

闭环跑得久不能靠继续堆提示词，而是三件工程化基建，运行时数据默认落在工程目录 `.banshu/`：

**① 规则从 Markdown 变成机器可读配置（`rules/*.yaml`）**

| 文件 | 内容 | 读取方 |
| --- | --- | --- |
| `rules/design-rules.yaml` | 线宽-载流表、间距矩阵、过孔参数、去耦距离、布局约束、DFM 底线、网络命名约定 | `score-board.py`、`validate-deliverables.py`、`make-engine-config.js`（`--args`） |
| `rules/scoring.yaml` | 体检各项权重与扣分阈值（权重之和即满分，默认 90） | `score-board.py`、`design-state.py`、`run-benchmarks.py` |
| `rules/layout.yaml` | 退火成本权重（含 cluster/keepout/height）、退火参数（含旋转/镜像概率）、功能簇/禁布区/限高/网格/板边/去耦约束 | `optimize-layout.py`、`gen-rule-defaults.py` |
| `rules/pcb-rules.jsonl` | 870 条结构化设计规则（13 个维度，baseline/crawled 来源标记） | `rule-search.py` |

- 零依赖加载器 `scripts/rules_loader.py`（纯标准库解析 YAML 子集），命令行 `python scripts/rules_loader.py --get design-rules.yaml decoupling.high_freq_max_mm` 可取单个值。
- Markdown 只保留原理与案例，**数值由代码强制执行**；冲突优先级：Datasheet / 主控 Layout Guide > 板厂工艺能力表 > `rules/*.yaml`。
- 改规则只改 YAML：`python scripts/gen-rule-defaults.py`（把布局默认值同步进 JS 脚本 DEFAULTS 块）→ `python tests/test-rules.py`（含 DEFAULTS 同步校验）→ `python scripts/run-benchmarks.py tests/boards/ --gate` 看基准分数与门禁 → `design-state.py decide` 记决策。
- `apply-rules.js` 进一步把线宽/间距/过孔规则与网络类（PWR/GND/DIFF）写进 EDA 设计规则配置并读回核对；`check-netlist.py` 补网表层检查（电源别名拆网/自动命名/悬空/重复位号/BOM 交叉核对）；`design-calc.py` 提供布线前的线宽/过孔/阻抗计算；`panel-plan.py` 做拼板与工艺边/Mark 点规划。

**② 项目状态与断点续做（`design-state.py` → `.banshu/design-state.json`）**

- 记录：设计决策、锁定器件、基线快照（分数/指标 + `baselines/` 副本）、已尝试方案与分数、四道审批节点（原理图确认 → 布局确认 → 布线确认 → 导出确认）；当前阶段自动取「第一个未通过的节点」，全部通过为 `done`。
- 常用命令：`init --project <名>`、`resume`（开工先看断点）、`decide`、`lock`、`baseline --board board.json`、`attempt --scheme <名> --score <分>`、`approve <node>` / `reject <node>`。
- 多步操作尽量封装进单个脚本减少轮次消耗（`maxTurns` 已放宽到 80），`resume` 摘要本身就是压缩后的上下文。

**③ 失败案例库与运行日志（`run-log.py` → `.banshu/runs/`）**

- 每次运行 `start` 建 run 目录，`add --kind snapshot|engine-config|drc|report|job-log|netlist|image|note --file <path>` 归档，`finish --score <分> --verdict pass|fail --failure "<签名>"` 记录结论与失败签名。
- `summarize` 生成 `failure-library.md/json`：按失败签名分类聚合（走线间距、板边、槽孔、丝印、去耦、courtyard、未布通、布局原语、布线配置、交付验收、未归类），每类给出**根因 + 已有自动检查/修复脚本 + 处置策略**；未匹配的进「待沉淀」。
- 飞轮：高频失败 → 脚本检查（`score-board.py` / `validate-deliverables.py` + `FAILURE_TAXONOMY` 映射）→ 布局模板（`place-block.js`）→ 修复策略（`drc-fix.js` 等）→ 规则条目（`rules/*.yaml`）。

**验证**：`python tests/test-rules.py`（27 项）、`python tests/test-design-state.py`（12 项）、`python tests/test-run-log.py`（10 项）、`python tests/test-benchmarks-gate.py`（12 项）。

## 人机协作与人工接管

全自动布局只能看飞线长度，理解不了「充电芯片贴 USB 口、晶振贴主控、去耦电容骑电源脚」这类电路意图。因此板叔**默认采用人机协作模式：人定意图，AI 执行与校验**。

| 环节 | 谁负责 | 做法 |
| --- | --- | --- |
| 板框 / 禁布区 | 人 | 在 EDA 里画板框与禁布区，AI 读取并遵守 |
| 关键器件定位 | 人 | 直接拖到位并锁定（`primitiveLock=true`），或用一句话让板叔代锁 |
| 其余器件布局 | AI | 只对未锁定器件按功能归属与就近原则计算坐标并 `modify` |
| 布线 | AI | 极速引擎 + 电源加粗 + 层方向，自动绕开已放置器件 |
| 校验 | AI | 跑 DRC 并输出渲染图给人看 |
| 微调 | 人 | 看图反馈：「U2 左移 100mil」「D2 放板边」 |

核心约束：**布局阶段不使用 `startAutoLayout()`**（它不尊重锁定件，会重排所有器件），而是由 Agent 逐个移动未锁定器件；布线阶段才使用 `startAutoRouting`。随包提供的 `scripts/collab-layout-template.js` 就是「只动未锁定器件」的脚本骨架：

```javascript
const comps = await eda.pcb_PrimitiveComponent.getAll();
const locked = comps.filter(c => c.primitiveLock);   // 人已定位，AI 绝不改动
const free   = comps.filter(c => !c.primitiveLock); // AI 只布局这些
```

**人工接管机制**：同一问题连续 3 次尝试仍未解决、修复动作导致违规数不降反升、或遇到纯几何死结时，板叔会立即停下，先回退到最近一次稳定基线，说明卡在哪一步以及建议人工做什么；你在 EDA 里改好后，它读回当前状态，从你的成果继续完成布线、DRC 与导出，而不是推倒重来。

## 环境要求

| 依赖 | 要求 |
| --- | --- |
| 宿主 | WorkBuddy 桌面客户端（支持 `agent` 型专家包的版本） |
| EDA 客户端 | 嘉立创 EDA 专业版桌面客户端 **v4.1.70+**，推荐 **v4.1.118+** |
| 发行版 | 大陆版 `lceda-pro`（[lceda.cn](https://lceda.cn/)）或国际版 `easyeda-pro`（[easyeda.com](https://easyeda.com/)），两者不可混用会话 |
| 操作系统 | Windows、macOS、Linux（随包探测脚本均已支持，Windows 提供 PowerShell / CMD 包装） |
| Python | Python 3（仅标准库；用于 `score-board.py` / `optimize-layout.py` / `design-state.py` / `run-log.py` / `render-board.py` / `validate-deliverables.py` / `run-benchmarks.py` / `rules_loader.py` / `rule-search.py` / `check-interfaces.py` / `check-netlist.py` / `check-pour.py` / `match-length.py` / `design-calc.py` / `panel-plan.py` / `gen-rule-defaults.py`；Windows 建议设置 `PYTHONUTF8=1`） |
| Node.js | 可选；仅在运行 `tests/test-*.cjs` 回归测试时需要（`.js` 工具链脚本通过 `invoke --code-file` 在 EDA 内执行） |
| 其他 | 无需额外预装 Skill；`easyeda-cli` 已随专家包自带 |

> 说明：专家包封装的是「如何调用 CLI」的知识与脚本，CLI 本体无法随包分发。因此目标机器必须先自行安装嘉立创 EDA 专业版桌面客户端；板叔不会也不能替你下载安装。

## 安装

### 方式一：克隆到 WorkBuddy 专家目录（推荐）

专家需要放在 WorkBuddy 的 `my-experts` 专家目录下才能被检测和注册。

**Windows（PowerShell）：**

```powershell
$market = "$env:USERPROFILE/.workbuddy/plugins/marketplaces/my-experts/plugins"
New-Item -ItemType Directory -Force -Path $market | Out-Null
git clone <你的仓库地址> "$market/pcb-design-expert"
```

**macOS / Linux：**

```bash
mkdir -p ~/.workbuddy/plugins/marketplaces/my-experts/plugins
git clone <你的仓库地址> ~/.workbuddy/plugins/marketplaces/my-experts/plugins/pcb-design-expert
```

> 目录名建议保持 `pcb-design-expert`，与 `.codebuddy-plugin/plugin.json` 中的 `name` 一致，注册时会写入 `marketplace.json`。

**注册到 WorkBuddy：** `register_expert.py` 由 WorkBuddy 内置的「专家管理（expert-manager）」技能提供，不在本仓库内。任选一种方式：

- 在 WorkBuddy 里直接说：**「把 `pcb-design-expert` 专家目录注册到我的专家」**，由专家管理技能完成校验与注册；
- 或手动运行专家管理技能目录下的脚本：

```bash
python3 register_expert.py "<你的专家目录>/pcb-design-expert"
```

注册完成后重启 WorkBuddy（或刷新专家列表），即可在「专家中心 → 我的专家」中看到 **板叔 · PCB 设计专家**。

### 方式二：使用压缩包安装

在 GitHub 仓库页面选择 **Code → Download ZIP**（或自行打包），解压并把目录重命名为 `pcb-design-expert`，放到与方式一相同的目录后执行注册步骤：

```bash
# 可选：用 WorkBuddy 专家管理技能的打包脚本生成规范 ZIP
python3 package_expert.py <专家目录> ./dist
```

也可以直接手动压缩：

```bash
zip -r pcb-design-expert.zip pcb-design-expert/
```

> 如果只是临时试用，也要保证解压后的目录位于 `~/.workbuddy/plugins/marketplaces/my-experts/plugins/` 下，否则专家中心可能检测不到。

### 验证安装与客户端探测

安装后可用随包脚本确认 EDA 客户端可被发现：

**Windows（PowerShell）：**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\detect-easyeda-cli.ps1 -Text -Doctor
```

**macOS / Linux / Git Bash：**

```bash
bash scripts/detect-easyeda-cli.sh --text --doctor
```

探测结果中的关键字段：

| 字段 | 含义 |
| --- | --- |
| `ok` | 是否找到可用安装 |
| `distribution` | `lceda-pro`（大陆版）或 `easyeda-pro`（国际版） |
| `version` | 客户端版本，需 ≥ 4.1.70 |
| `onPath` | 是否已加入 PATH；为 `false` 时使用绝对路径调用 |
| `ambiguous` | 是否同时存在两个发行版（需由你指定驱动哪一个） |
| `doctor.connected` | 编辑器桥接是否已连通 |

平时无需手动执行，板叔每次开工前都会自动重跑探测。

## 快速开始

在 WorkBuddy 中切换到专家 **板叔**，直接描述需求即可。

| 场景 | 示例指令 |
| --- | --- |
| 新板设计 | 帮我设计一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电 |
| 布线优化 | 优化我这块 PCB 板的布线效果 |
| 生产导出 | 导出我这块 PCB 的 Gerber 和 BOM 文件 |
| 人机协作 | 把 U1 锁在 (700,-740)，C1 贴着 U1 的 4 脚；U2 左移 100mil |
| 问题排查 | J1 的 VBUS 焊盘出不了线，帮我看看怎么调整 |

**提问小技巧**：一次说清功能、供电方式、关键器件、接口类型、板框尺寸或结构限制，会显著减少来回确认。例如：

> 帮我设计一块 12V 输入、5V/2A 输出的降压板，用 Type-C 供电，带电源指示灯和 SWD 调试口，板子不超过 50×40 mm。

## 版本与更新记录

当前版本：**v1.2.0**（2027-01-02），与 `.codebuddy-plugin/plugin.json` 的 `version` 保持一致。

### v1.2.0（2027-01-02）— 算法与知识层升级

#### 新增能力

- **知识层：主文件瘦身 + 阶段参考 + 规则检索**
  - `agents/pcb-design-expert.md` 从 799 行 / 102.9KB 精简为 262 行 / 38.3KB（工序 + 闸门 + 工具索引），详细经验拆到 `agents/references/` 7 个文件（stage-layout/routing/vision、knowledge-design-rules/tips-270101/hw-handbook、engineering），按阶段按需读。
  - 新增 `rules/pcb-rules.jsonl`（870 条规则）与 `scripts/rule-search.py`：关键词 / `--dim` / `--id` / `--dims` / `--json` 检索。
- **布局：真算法化**
  - `optimize-layout.py` 重写：退火 state 扩展为 `(x,y,rotation,mirror)`；新增功能簇约束（信号网连通分量 + 显式 clusters）、禁布区（keepout）、3D 限高（全局 + 按封装前缀）；连接器/排针/开关禁转（开口朝外铁规），镜像仅限 R/C/L 两脚件；`--no-rotate/--no-mirror` 可关。
  - `place-block.js` 模板从 4 个扩展到 9 个（新增 typec-charge、mcu-minimal、i2c-sensor、usb-uart、dual-power），角色支持 `anchor`/`prefix`。
  - `apply-layout.js` 支持写回 `rotation` 与 `mirror`；`rules/layout.yaml` 升到 version 2（新权重/旋转/镜像/簇/禁布区/限高配置）。
- **布线：协商避让 + 自动化收口**
  - `preroute.js` 多网顺序改为难度排序（优先级打底），新增协商式避让（rip-up & reroute）：被挡时拆低优先级已布网络→重试→恢复/重布，结果记 `negotiation.ripUps`。
  - `drc-fix.js` 分类扩展到 12 类：新增过孔间距删孤立过孔、板边/短路/槽孔/丝印/未布通处理建议（`suggestion`），返回 `classes`/`viaDeleteResults`。
  - 新增 `check-pour.py`（铺铜孤岛/热焊盘检查）、`match-length.py`（差分等长检查 + 蛇形计划）、`apply-length.js`（应用蛇形计划）。
- **视觉：语义标注 + 视觉回归**
  - `render-board.py` 新增连接器开口箭头（绿=朝外/红=朝内/黄=排针端子，复用 `check-interfaces.py` 的 `opening_vector` 与关键词）、极性件 +/- 标记、位号碰撞红框；`--diff old.json` 输出两版差异叠加图 + JSON（移动器件/增删走线过孔/DRC 变化/identical 判定）。
- **工程化与一致性**
  - 新增 `gen-rule-defaults.py`：把 `rules/layout.yaml` + `design-rules.yaml` 的布局默认值生成到 `place-block.js/place-near-pin.js/legalize.js/apply-layout.js` 的 DEFAULTS 块，`--check` 校验同步（`test-rules.py` 覆盖）。
  - `run-benchmarks.py` 新增 `spec.json` targetMetrics 门禁（drc/unrouted/decouplingRate/courtyardOverlap/edgeOkRate + 连接器 veto）、`--gate` 退出码、`--baseline` 回退判定（`--regress-tolerance`）。
  - `check-interfaces.py` 兼容 `edge_connector_keywords` 字段名；补齐 `README.md` 与真机校准记录。
  - 新增工具：`check-interfaces.py`（连接器一票否决）、`check-netlist.py`、`design-calc.py`、`panel-plan.py`、`apply-rules.js`、`smoke-live.js`（v1.1.0 之后陆续加入，本版统一纳入文档与回归）。

#### 升级注意与兼容性

- 插件版本统一为 **1.2.0**（`.codebuddy-plugin/plugin.json` 与 README 一致）。新增能力为增量，原有流程不变。
- `rules/layout.yaml` 权重新增 3 项（cluster/keepout/height），旧 `_last_benchmark.json` 仅在同一规则版本下可直接比较；评分权重仍合计 90。
- `apply-layout.js` 的镜像写回按 `bottomLayerId=2` 推测实现，**尚未真机验证**，首次使用请先 `dryRun` 并用 `board-snapshot.js` 回读核对层号后更新 `skills/easyeda-cli/live-calibration.md`。

#### 回归验证（v1.2.0）

16 个测试脚本全部通过（共 286 项断言）：

```bash
python tests/test-rules.py                 # 27
python tests/test-render-board.py          # 33
python tests/test-layout-optimizer.py      # 17
python tests/test-pour-check.py            # 10
python tests/test-match-length.py          # 16
python tests/test-check-interfaces.py      # 16
python tests/test-check-netlist.py         # 19
python tests/test-design-calc.py           # 19
python tests/test-panel-plan.py            # 9
python tests/test-validate-deliverables.py # 17
python tests/test-design-state.py          # 12
python tests/test-run-log.py               # 10
python tests/test-benchmarks-gate.py       # 12
node tests/test-layout-primitives.cjs      # 21
node tests/test-routing-strategies.cjs     # 32
node tests/test-apply-rules.cjs            # 16
```

另：`python scripts/run-benchmarks.py tests/boards/ --gate` 可运行（当前 555 真实快照仅完成部分布线：unrouted=11、decoupling=0/3，门禁如实判 FAIL，待真机全流程导出新快照后转 PASS）；`python scripts/gen-rule-defaults.py --check` 同步通过。


### v1.1.0（2026-12-28）— 量化闭环、算法化布局布线与工程化底座

#### 新增能力

- **感知与视觉复核**
  - `board-snapshot.js`：只读导出器件/焊盘/网络/走线/过孔/板框/槽孔/DRC 为 `board.json`。
  - `render-board.py`：零第三方依赖把 `board.json` 渲染成标注图 PNG（顶层/底层/位号/飞线/DRC/锁定件），支持 `--ascii` 区域占用表与 `--json` 摘要。
  - `render-shot.js`：调用客户端 `getCurrentRenderedAreaImage()` 把当前 PCB 渲染图落盘 PNG，用于视觉复核与改前改后回归。
- **量化打分与多方案决策**
  - `score-board.py`：按 `rules/scoring.yaml` 权重制评分（**默认满分 90**），输出未布通网络、去耦距离、courtyard 重叠、板边、DRC 分类、过孔数、走线长与 Markdown 报告。
  - `make-engine-config.js`：从网表推导网络类（电源加粗/电流等级/差分对/层方向），生成 2–4 套布线配置候选。
- **算法化布局（全程只动未锁定件）**
  - `place-block.js`（buck/ldo/usbc/xtal 模块模板）、`place-near-pin.js`（按引脚几何贴脚摆放）、`legalize.js`（碰撞检测 + 推开重叠）。
  - `optimize-layout.py`（连接度退火：HPWL + 重叠 + 板边 + 去耦，读取 `rules/layout.yaml`）与 `apply-layout.js`（坐标批量写回 EDA）。
- **布线策略库**
  - `preroute.js`（10mil 栅格 A* 预布电源主干/差分对/晶振，再以 KEEP + `skipNets` 重布其余网络）、`pour-stitch.js`（顶层/底层 GND 铺铜 + 重建覆铜 + 板边缝合过孔）、`silkscreen-tidy.js`（位号避让焊盘）、`drc-fix.js`（走线间距删线重布、器件出板边挪件；槽孔等高风险交人工）。
- **验证与回归**
  - `validate-deliverables.py`：交付前验收 Gerber 八层齐全、PTH/NPTH 钻孔分开、板框闭合、BOM 含 LCSC 编号、器件数一致。
  - `run-benchmarks.py`：批量跑基准板并对比基线分数。
  - 基准测试集 `tests/boards/`：8 块代表性板（555 呼吸灯、Type-C 充电、LDO、Buck、MCU 最小系统、I2C 传感器、USB 转串口、双面板电源）；每块含 `spec.json`，其中 555 呼吸灯附真实 `board.json` 快照可直接跑。
  - 6 个回归测试脚本（共 85 项断言）：`test-rules.py`（21 项）、`test-design-state.py`（12 项）、`test-run-log.py`（10 项）、`test-render-board.py`（12 项）、`test-layout-primitives.cjs`（11 项）、`test-routing-strategies.cjs`（19 项）。
- **工程化底座**
  - 机器可读规则 `rules/design-rules.yaml`、`rules/scoring.yaml`、`rules/layout.yaml` + 零依赖读取器 `scripts/rules_loader.py`（纯标准库 YAML 子集）。
  - `design-state.py`：设计决策、锁定件、基线快照、方案分数、四道审批节点（原理图 → 布局 → 布线 → 导出）落盘 `.banshu/design-state.json`，支持 `resume` 断点续做。
  - `run-log.py`：运行存档（快照/配置/DRC/报告/日志）与失败签名聚合生成 `failure-library.md/json`，把高频失败映射到已有检查/修复脚本。
  - `.gitignore` 新增忽略运行时目录 `.banshu/` 与基准测试默认输出 `tests/boards/_last_benchmark.json`。
- **知识库与提示词**
  - `agents/pcb-design-expert.md`：布线规则由 8 条扩展到 **22 条（四层：操作/质量/信号/收口）**，新增感知-决策-执行-验证闭环、布局原语、布线策略、视觉复核与人工接管规范，`maxTurns` 放宽到 80。
  - 新增第四套知识库 `skills/easyeda-cli/layout-techniques-reference.md`《PCB 器件布局与 Layout 技巧手册》v1.0（11 章 + 3 附录）；`skills/easyeda-cli/SKILL.md` 新增第 7 节工具链脚本说明（含使用要点与回归命令）。

#### 修复与一致性

- 统一评分口径：修正 `rules/README.md` 中「体检 100 分制」为「权重制，权重之和即满分（默认 90）」，与 `scoring.yaml`、脚本和 README 一致。
- 修复 4 个 Python 回归测试在 Windows 默认 GBK 控制台打印中文/`✓`/`✗` 时的 `UnicodeEncodeError`，统一以 UTF-8 输出并让子进程启用 UTF-8 模式。
- 校正 README 视觉复核「看图清单」对 ④ 交付前目检的表述。

#### 升级注意与兼容性

- 插件版本由 **1.0.0 → 1.1.0**；新增能力为增量，原有 `easyeda-cli` 探测、原理图、PCB 作业与导出流程不变。
- 首次使用新脚本会在工程目录生成 `.banshu/`（`design-state.json`、`baselines/`、`runs/`、`failure-library.*`）；升级或续做时请保留该目录，不要删除（已加入 `.gitignore`）。
- 评分采用权重制，当前默认权重合计 **90**（未布通 20 / 过孔 15 / 去耦 15 / courtyard 10 / 板边 10 / DRC 20）。v1.0.0 没有体检分，基线分数自 v1.1.0 起建立；若想改成百分制，请调整 `rules/scoring.yaml` 权重并记录决策，旧基线仅在同一规则版本下可直接比较。
- `drc-fix.js` 自动修复范围仅限走线间距（删线重布）与器件出板边两类；槽孔/禁布区冲突、非走线间距、丝印类默认交人工接管；泪滴（teardrop）在 CLI 中无 API，需人工添加。

#### 回归验证（v1.1.0）

以下 6 个测试在 v1.1.0 全部通过（共 85 项断言）：

```bash
python tests/test-rules.py
python tests/test-design-state.py
python tests/test-run-log.py
python tests/test-render-board.py
node tests/test-layout-primitives.cjs
node tests/test-routing-strategies.cjs
```

另验证 `python scripts/rules_loader.py --get ...` 与 `python scripts/run-benchmarks.py tests/boards/` 可正常运行（555 呼吸灯基准板体检 55.0/90）。

### v1.0.0（2026-12-28）— 初始版本

- 首个公开版本：`easyeda-cli` 自包含 Skill + 客户端探测脚本，支持从需求/选型、原理图、PCB 布局布线、DRC 到 Gerber/BOM 导出的全流程。
- 内置 8 条布线优化规则与 3 套工程知识库（《PCB 设计规则知识库》《PCB 器件布局规则及注意事项》《硬件设计规范手册》v2.0），默认人机协作布局与「盲试不过三」人工接管机制。

## 仓库结构

```text
Banshu-PCBAgent/
├── .codebuddy-plugin/
│   └── plugin.json                       # 专家包元数据（名称、版本、挂载的 agent 与 skill）
├── .gitignore                            # Git 忽略规则（注册标记、打包产物、.banshu/ 运行时数据）
├── .gitattributes                        # 换行符规范（Shell 脚本强制 LF）
├── agents/
│   ├── pcb-design-expert.md              # 板叔主提示词（262 行：能力、工序、闸门、工具索引）
│   └── references/                       # 阶段经验按需加载（7 个文件）
│       ├── stage-layout.md               # 布局阶段经验
│       ├── stage-routing.md              # 布线阶段经验
│       ├── stage-vision.md               # 视觉复核经验
│       ├── knowledge-design-rules.md     # 设计规则知识速查
│       ├── knowledge-tips-270101.md      # 技巧手册（270101）速查
│       ├── knowledge-hw-handbook.md      # 硬件设计规范手册速查
│       └── engineering.md                # 工程化/工具链背景
├── rules/                                # 机器可读规则配置（脚本直接读取，数值唯一来源）
│   ├── design-rules.yaml                 # 线宽-载流表、间距矩阵、过孔、去耦、布局、连接器接口、DFM、网络约定
│   ├── scoring.yaml                      # 体检评分权重与扣分阈值（权重之和即满分，默认 90）
│   ├── layout.yaml                       # 布局退火权重/参数/旋转/镜像/功能簇/禁布区/限高
│   ├── pcb-rules.jsonl                   # 870 条结构化设计规则（rule-search.py 检索）
│   └── README.md                         # 规则说明、优先级、读取方式与改规则流程
├── skills/
│   └── easyeda-cli/
│       ├── SKILL.md                      # JLCEDA Pro CLI 操作手册
│       ├── design-rules-reference.md     # 《PCB 设计规则知识库》
│       ├── placement-rules-reference.md  # 《PCB 器件布局规则及注意事项》
│       ├── layout-techniques-reference.md  # 《PCB 器件布局与 Layout 技巧手册》
│       ├── hardware-design-handbook-reference.md  # 《硬件设计规范手册》v2.0
│       ├── pcb-design-tips-270101-reference.md    # 《PCB 设计技巧手册》增补
│       └── live-calibration.md           # 真机 API 校准记录（含未验证项）
├── scripts/
│   ├── detect-easyeda-cli.sh/.ps1/.cmd   # 客户端探测脚本（Bash / PowerShell / CMD）
│   ├── collab-layout-template.js         # 人机协作布局脚本模板（只移动未锁定器件）
│   ├── board-snapshot.js                 # 板子体检：导出器件/网络/走线/过孔/板框/DRC 为 JSON
│   ├── score-board.py                    # 体检评分器（权重制默认满分 90 + 连接器 veto）
│   ├── make-engine-config.js             # 从网表自动推导网络类 + 生成多套布线配置
│   ├── design-calc.py                    # 线宽/过孔/功耗/阻抗前置计算
│   ├── rule-search.py                    # 检索 rules/pcb-rules.jsonl（870 条）
│   ├── check-interfaces.py               # 连接器朝向/插拔净空/贴边 一票否决
│   ├── check-netlist.py                  # 网表体检 + 原理图↔PCB↔BOM 一致性
│   ├── check-pour.py                     # 铺铜孤岛 / 热焊盘连接检查
│   ├── match-length.py                   # 差分等长检查 + 蛇形补偿计划
│   ├── apply-length.js                   # 应用蛇形等长计划
│   ├── validate-deliverables.py          # 交付验收：Gerber/BOM/网表完整性检查
│   ├── run-benchmarks.py                 # 批量基准 + targetMetrics 门禁 + 基线回退
│   ├── panel-plan.py                     # 拼板/工艺边/Mark 点规划
│   ├── render-shot.js                    # 截图：PCB 渲染图落盘 PNG
│   ├── render-board.py                   # 标注图：board.json → PNG（含开口箭头/极性/位号碰撞/diff）
│   ├── place-block.js                    # 9 个模块模板布局
│   ├── place-near-pin.js                 # 按引脚几何摆小器件
│   ├── legalize.js                       # 碰撞检测 + 推开重叠
│   ├── optimize-layout.py                # 退火布局优化（旋转/镜像/簇/禁布区/限高）
│   ├── apply-layout.js                   # 应用 layout-targets.json（坐标/旋转/镜像）
│   ├── gen-rule-defaults.py              # 生成并校验 JS 脚本 DEFAULTS 块
│   ├── preroute.js                       # 关键网络预布（A* + 难度排序 + 协商避让）
│   ├── pour-stitch.js                    # GND 铺铜 + 重建覆铜 + 板边缝合过孔
│   ├── silkscreen-tidy.js                # 位号避让焊盘
│   ├── drc-fix.js                        # DRC 12 类分类修复 + 建议
│   ├── rules_loader.py                   # 零依赖 YAML 子集解析器 + 规则读取
│   ├── apply-rules.js                    # 把规则写进 EDA 网络类与设计规则
│   ├── design-state.py                   # 项目状态与断点续做
│   ├── run-log.py                        # 运行存档 + 失败案例库
│   └── smoke-live.js                     # 真机 API 冒烟校准
├── tests/
│   ├── test-*.py / test-*.cjs            # 16 个回归测试脚本（共 286 项断言）
│   └── boards/                           # 基准测试集：8 块代表性板（spec.json 定义 targetMetrics）
├── avatars/
│   └── expert.png                        # 专家头像
├── LICENSE                               # MIT 开源协议
└── README.md
```

> 运行时目录 `.banshu/`（设计状态、基线快照、运行存档与失败案例库）由脚本在工程目录下自动生成，已被 `.gitignore` 忽略；需要断点续做时请保留，不要删除。

## 常见问题

<details>
<summary><b>探测返回 <code>ok:false</code>，找不到 EDA 客户端？</b></summary>

请确认已安装嘉立创 EDA 专业版桌面客户端且版本 ≥ 4.1.70。自定义安装路径或未加入 PATH 时，探测脚本会搜索常见安装目录与 Windows 注册表；如仍未找到，请把安装目录加入 PATH，或在对话中直接告诉板叔可执行文件的绝对路径。探测脚本只读，不会自动下载或安装客户端。
</details>

<details>
<summary><b>自动布线报 <code>AUTO_ROUTE_FAILED</code>？</b></summary>

通常是 Board Outline 层（id=11）没有闭合板框。先在 EDA 里画好板框，或让板叔用 `pcb_MathPolygon.createPolygon` / `PCB_PrimitivePolyline` 绘制闭合板框，再重新布线。
</details>

<details>
<summary><b>导出文件失败，或工程保存在云端？</b></summary>

只有半离线（`half_offline`）模式才能使用本地文件系统与落盘导出。可让板叔执行 `lceda-pro mode switch --target half_offline` 切换模式后重试；在线模式下工程在云端，不会写到本地。
</details>

<details>
<summary><b>同时装了大陆版和国际版怎么办？</b></summary>

探测结果里 `ambiguous:true` 时，脚本只选出一个默认项，并提示存在两个发行版。请明确告诉板叔要驱动哪一个（`lceda-pro` 还是 `easyeda-pro`），且不要混用两个版本的会话。
</details>

<details>
<summary><b>DRC 一直修不好，为什么板叔不继续改了？</b></summary>

这是有意设计的「人工接管」保护：同一问题连续 3 次未解决，或修复后违规数不降反升，继续盲改只会越改越乱。板叔会回退到最近稳定状态，告诉你问题在哪、建议怎么改。你手动调整后，它会读回状态继续完成剩余工作。
</details>

<details>
<summary><b>无头模式下为什么导不出 3D 渲染图？</b></summary>

无头会话无法导出光追 3D 渲染（`exportImage` 返回 `null`）。可用 `render-board.py`（`board.json` → 标注图 PNG，零依赖，带位号/网络/飞线/DRC）或 `render-shot.js`（`getCurrentRenderedAreaImage` 落盘 PNG，客户端真实渲染）做视觉复核与回归，或直接在 EDA 客户端里查看。
</details>

<details>
<summary><b>API 或命令行为与文档不一致？</b></summary>

CLI 命令与 API 会随客户端版本变化。板叔以已安装客户端的 `--help` 与 `doc` 输出为权威来源，写脚本前会先查询本地客户端定义，而不是死记文档。
</details>

<details>
<summary><b>想改线宽/去耦距离/评分权重，要改脚本吗？</b></summary>

不用。数值规则都在 `rules/*.yaml`：`design-rules.yaml`（线宽载流/间距/去耦/连接器/DFM）、`scoring.yaml`（体检权重阈值）、`layout.yaml`（退火权重/约束/旋转镜像/功能簇/禁布区/限高）。Python 脚本启动时自动读取；JS 布局脚本的默认值用 `python scripts/gen-rule-defaults.py` 从 YAML 生成到 DEFAULTS 块（`--check` 校验同步）。改完跑 `python tests/test-rules.py` 与 `python scripts/run-benchmarks.py tests/boards/ --gate` 确认没有回归/回退，并用 `design-state.py decide` 记一条决策。`make-engine-config.js` 在 EDA 内无法读文件，默认值已同步，需要覆盖时用 `invoke --args '{"rules":{"widthPower":24}}'` 传入。

**想查某条具体规则/经验怎么办？** 直接 `python scripts/rule-search.py "关键词"`（或 `--dim highspeed` / `--id HS-02`）检索 `rules/pcb-rules.jsonl` 的 870 条规则；更详细的手法与案例在 `agents/references/` 与 `skills/easyeda-cli/*-reference.md`。
</details>

<details>
<summary><b>中途关掉对话/上下文太长，怎么接着做？</b></summary>

项目状态落在工程目录 `.banshu/design-state.json`：设计决策、锁定件、基线分数与快照副本、已尝试方案、四道审批节点（原理图 → 布局 → 布线 → 导出）。下次开工先跑 `python scripts/design-state.py resume`，它会告诉你当前阶段、最新基线、最佳方案和下一步该做什么。运行时目录 `.banshu/` 不要删。
</details>

<details>
<summary><b>失败案例库怎么积累、怎么用？</b></summary>

每次运行 `run-log.py start/add/finish` 把快照、engineConfig、DRC、报告、作业日志归档，并在 `finish --failure "<签名>"` 记下失败签名；`run-log.py summarize` 按类别聚合生成 `failure-library.md/json`，每类给出根因、已有检查/修复脚本与处置策略，未匹配的进「待沉淀」。高频失败随后被转成脚本检查、布局模板、修复策略或 `rules/*.yaml` 条目。
</details>

## 已知限制与免责声明

- **需要本机桌面客户端**：本专家不是纯云端服务，必须配合已安装的嘉立创 EDA 专业版桌面客户端使用。
- **复杂板仍需工程师主导**：无头环境下 Agent 看不到真实画布，复杂布局默认走人机协作；高速接口阻抗、叠层设计、HDI 与安规隔离等，请按原厂 Layout Guide 和板厂工艺能力表人工复核。
- **投板前请务必人工审核**：AI 生成的设计可能出错。量产或打样前，请人工复核原理图、封装、位号、DRC、载流、阻抗及安规要求；本项目不替代专业硬件工程师的评审与签核，不对因直接投板造成的损失负责。
- **版本差异**：CLI 的 API、枚举与导出行为可能随嘉立创 EDA 专业版更新而变化，请以当前客户端实际输出为准。
- **自动修复范围有限**：`drc-fix.js` 自动修走线间距/走线-过孔间距（删线重布）、器件出板边、孤立过孔间距（删孔）等；槽孔/禁布区冲突、丝印类、未布通网络默认给出处理建议交人工接管；泪滴（teardrop）在 CLI 中无 API，需人工添加。
- **镜像写回待真机验证**：`apply-layout.js` 的 `mirror=true` 写回按底层 `layer=2` 实现，尚未在真机验证；首次批量应用请先 `dryRun` + `board-snapshot.js` 回读确认层号，并把实测结果补进 `skills/easyeda-cli/live-calibration.md`。
- **基准门禁数据仍少**：8 块基准板中仅 555 呼吸灯有真实 `board.json`，其余板只有 `spec.json`；门禁逻辑已可用，但完整覆盖需真机逐板导出快照。
- **规则解析器是 YAML 子集**：`rules_loader.py` 为零依赖只支持 `rules/*.yaml` 用到的 YAML 子集（嵌套映射、列表、行内 `[]`/`{}`、引号/数字/布尔/注释、`|`/`>` 块），不支持锚点、多文档、标签等高级特性；运行时状态与日志默认写在工程目录 `.banshu/`。

## 参与贡献

欢迎提交 Issue 和 PR：

- 报告问题时请附上：WorkBuddy 版本、嘉立创 EDA 专业版版本与发行版、探测脚本输出（注意脱敏本地路径）、复现步骤、期望结果与实际结果。
- 改进提示词、布线规则或知识库时，请保持 `agents/pcb-design-expert.md` 与 `skills/easyeda-cli/` 下参考文档一致，并用 WorkBuddy「专家管理」技能提供的 `validate_expert.py` 校验后再提交。
- 改动脚本、规则或提示词后，请跑通「版本与更新记录」中的 16 个回归测试；改了 `rules/layout.yaml` / `design-rules.yaml` 的布局默认值还要跑 `python scripts/gen-rule-defaults.py --check`；涉及规则数值时还要跑 `python scripts/run-benchmarks.py tests/boards/ --gate` 对比基准分数与门禁。
- 新增脚本或知识库时沿用现有目录结构，文档内 Windows 路径统一使用正斜杠，便于跨平台。

## 许可

本项目基于 [MIT License](LICENSE) 开源。
