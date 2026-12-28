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
</p>

「板叔」是一个面向硬件工程师的 PCB 设计 Agent 专家包（WorkBuddy Expert）。它不只是给建议，而是通过 `easyeda-cli` 直接驱动你本机安装的 **嘉立创 EDA 专业版（JLCEDA Pro）** 桌面客户端，在真实工程里完成器件选型、原理图绘制、PCB 布局布线、DRC 校验与生产文件导出。

> 一句话：**描述你的电路需求，板叔负责选型、画原理图、摆器件、布线，最后交付可直接打样的 Gerber 与 BOM。**

## 目录

- [核心亮点](#核心亮点)
- [功能一览](#功能一览)
- [工作流程](#工作流程)
- [内置工程知识](#内置工程知识)
- [人机协作与人工接管](#人机协作与人工接管)
- [环境要求](#环境要求)
- [安装](#安装)
- [快速开始](#快速开始)
- [仓库结构](#仓库结构)
- [常见问题](#常见问题)
- [已知限制与免责声明](#已知限制与免责声明)
- [参与贡献](#参与贡献)
- [许可](#许可)

## 核心亮点

- **真实操作 EDA**：通过嘉立创 EDA 专业版 CLI 操作真实客户端与工程文件，放置器件、画导线与网络标签、绘制板框、自动布线、导出 Gerber/BOM，而不是只生成文本方案。
- **开箱自包含**：`easyeda-cli` 操作手册、客户端探测脚本、布局布线知识库全部随专家包内置，通过 `plugin.json` 自动加载，无需再额外安装同名 Skill。
- **内置工程经验**：沉淀 8 条自动布线优化规则，并内置三套知识库——《PCB 设计规则知识库》（26 章）、《PCB 器件布局规则及注意事项》（18 章）与《硬件设计规范手册》（v2.0 合订本：阶段门 G0–G6、设计输入清单、全流程易漏问题约 150 条、检查表、70 例案例库），设计中主动套用；规则冲突时以器件 Datasheet / 原厂 Layout Guide 为准。
- **人机协作布局**：人负责定边界、锁定关键器件，AI 只布局未锁定器件；每轮输出 DRC 与渲染图供人查看，再用一句话精准微调。
- **知道何时求助**：盲试不过三、越改越差时，自动回退到最近稳定基线并给出具体的接管建议；人工在 EDA 里改完后，它读回状态继续剩余工作。
- **可打样的交付物**：输出 Gerber（含铜层、钻孔、丝印、阻焊、钢网、板框）、带 LCSC 立创编号的 BOM 与网表，并回读磁盘校验文件完整性。

## 功能一览

| 阶段 | 能力 | 产出 |
| --- | --- | --- |
| 原理图设计 | 需求分析 → 器件选型（库搜索获取 `libraryUuid`、封装与 LCSC 编号）→ 放置器件 → 绘制导线与网络标签 → 网表验证 | 连接正确的原理图与网表 |
| PCB 布局布线 | 原理图导入 → 人机协作布局 → 板框绘制 → 带优化规则的自动布线 → DRC 校验 | 低过孔、0 违规、全布通的走线 |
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
    G --> H[DRC 与渲染图]
    H -->|反馈微调| F
    H -->|校验通过| I[导出 Gerber / BOM / 网表]
```

1. **环境探测**：自动定位本机嘉立创 EDA 专业版客户端，检查版本、发行版（大陆版 / 国际版）与桥接状态，并切换到半离线模式建立持久会话。
2. **方案与选型**：先确认关键设计决策（供电方式、充电管理、保护方案等），再检索器件库锁定型号、符号与封装。
3. **绘制原理图**：创建工程与原理图页，放置器件、绘制导线与网络标签，最后用网表核对全部连接。
4. **转 PCB（人机协作）**：导入器件与网络后，由人画板框、锁定关键器件，AI 只布局未锁定件，再带优化规则自动布线、跑 DRC、出渲染图，按反馈迭代。
5. **导出交付**：导出 Gerber、BOM、网表到本地工程目录，回读磁盘验证内容完整，并报告文件路径与打样说明。

## 内置工程知识

### 布线优化规则

Agent 主文件（`agents/pcb-design-expert.md`）固化了 8 条自动布线经验：

1. **先板框后布线**：自动布线前必须在 Board Outline 层（id=11）画闭合板框，否则会报 `AUTO_ROUTE_FAILED`。
2. **布局优先于布线**：自动布局只看飞线长度，不按功能分组；小板上先按功能块手动聚簇再布线，效果显著更清爽。
3. **电源网络加粗**：为 `VBUS`、`BAT+`、`GND`、`VCC` 等电源/地网络单独设置更宽线宽（约 20 mil）与更高优先级。
4. **层方向策略**：双面板指定顶层水平、底层垂直走线方向，减少过孔。
5. **极速引擎**：使用 `EPCB_AutoRoutingOptimization.ULTRA_FAST` 搭配 `engineConfig`，兼顾速度与可控性。
6. **作业模型轮询**：通过 `getAutoJobStatus` 轮询到 `completed`，并从 `getAutoJobLog` 核对过孔数、导线数、`violations=0`、无开路网络。
7. **布线后铺铜（可选）**：GND 铺铜可消除地线飞线、改善散热与 EMC。
8. **交付验证**：导出前回读网表与器件数量，确认位号、网络数与预期一致，避免漏器件。

### 随包知识库

| 文件 | 内容 |
| --- | --- |
| `skills/easyeda-cli/SKILL.md` | JLCEDA Pro CLI 操作手册：探测、会话与 `invoke`、Source API 原理图操作、PCB 作业模型、人机协作布局、导出与铁律 |
| `skills/easyeda-cli/design-rules-reference.md` | 《PCB 设计规则知识库》v1.0：26 章 + 5 附录，覆盖布线、电源/信号完整性、高速接口、EMC、安规、热设计、DFM/DFA/DFT、评审清单与错误案例 |
| `skills/easyeda-cli/placement-rules-reference.md` | 《PCB 器件布局规则及注意事项》v1.0：18 章，覆盖布局十步法、分区与地规划、courtyard 间距、按器件/模块的布局模板、约 120 条评审检查表与 30 例常见错误 |
| `skills/easyeda-cli/hardware-design-handbook-reference.md` | 《硬件设计规范手册》v2.0 合订本：阶段门 G0–G6、交付物矩阵、18 项设计输入清单、DFx 目标、原理图/布局/布线制造全文、全流程易漏问题约 150 条、六道阶段门检查表、70 例案例库与附录模板 |

Agent 主提示词中还浓缩了三份知识库的「硬规则速查」，常规任务直接套用，遇到具体领域问题再按需翻阅原文。例如：

| 主题 | 关键规则 |
| --- | --- |
| 线宽与载流 | 常规最小线宽/间距 0.15/0.15 mm（6/6 mil）；1 oz 铜、ΔT=10℃ 时按 50% 降额取用；大电流优先铺铜 + 多过孔 |
| 去耦电容 | 0.1 µF 距 IC 电源脚 ≤2 mm 且同层；每个电容独立过孔；路径为「电源平面 → 过孔 → 电容 → 过孔 → IC 脚」 |
| 晶振 | 距 IC ≤10 mm（32.768 kHz ≤5 mm），不跨层不过孔，下方挖空并包地 |
| ESD / TVS | 紧贴连接器 ≤5 mm，地脚短粗或多过孔直连地平面，先保护后走线 |
| DFM 底线 | 环宽 ≥0.15 mm，阻焊桥 ≥0.1 mm，丝印不压焊盘且距焊盘 ≥0.15 mm，板框层必须闭合 |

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

## 仓库结构

```text
Banshu-PCBAgent/
├── .codebuddy-plugin/
│   └── plugin.json                       # 专家包元数据（名称、展示信息、挂载的 agent 与 skill）
├── .gitignore                            # Git 忽略规则（注册标记、打包产物、系统与编辑器文件）
├── .gitattributes                        # 换行符规范（Shell 脚本强制 LF）
├── agents/
│   └── pcb-design-expert.md              # 板叔主提示词：能力、布线/布局规则、协作流程、接管机制、输出规范
├── skills/
│   └── easyeda-cli/
│       ├── SKILL.md                        # JLCEDA Pro CLI 操作手册
│       ├── design-rules-reference.md       # 《PCB 设计规则知识库》
│       ├── placement-rules-reference.md    # 《PCB 器件布局规则及注意事项》
│       └── hardware-design-handbook-reference.md  # 《硬件设计规范手册》v2.0
├── scripts/
│   ├── detect-easyeda-cli.sh             # 客户端探测脚本（Bash / Git Bash）
│   ├── detect-easyeda-cli.ps1            # 客户端探测脚本（PowerShell）
│   ├── detect-easyeda-cli.cmd            # Windows CMD 包装
│   └── collab-layout-template.js         # 人机协作布局脚本模板（只移动未锁定器件）
├── avatars/
│   └── expert.png                        # 专家头像
├── LICENSE                               # MIT 开源协议
└── README.md
```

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

无头会话无法导出光追 3D 渲染（`exportImage` 返回 `null`）。可用 2D 渲染图（`getCurrentRenderedAreaImage`）或 Gerber 解析做视觉确认，或直接在 EDA 客户端里查看。
</details>

<details>
<summary><b>API 或命令行为与文档不一致？</b></summary>

CLI 命令与 API 会随客户端版本变化。板叔以已安装客户端的 `--help` 与 `doc` 输出为权威来源，写脚本前会先查询本地客户端定义，而不是死记文档。
</details>

## 已知限制与免责声明

- **需要本机桌面客户端**：本专家不是纯云端服务，必须配合已安装的嘉立创 EDA 专业版桌面客户端使用。
- **复杂板仍需工程师主导**：无头环境下 Agent 看不到真实画布，复杂布局默认走人机协作；高速接口阻抗、叠层设计、HDI 与安规隔离等，请按原厂 Layout Guide 和板厂工艺能力表人工复核。
- **投板前请务必人工审核**：AI 生成的设计可能出错。量产或打样前，请人工复核原理图、封装、位号、DRC、载流、阻抗及安规要求；本项目不替代专业硬件工程师的评审与签核，不对因直接投板造成的损失负责。
- **版本差异**：CLI 的 API、枚举与导出行为可能随嘉立创 EDA 专业版更新而变化，请以当前客户端实际输出为准。

## 参与贡献

欢迎提交 Issue 和 PR：

- 报告问题时请附上：WorkBuddy 版本、嘉立创 EDA 专业版版本与发行版、探测脚本输出（注意脱敏本地路径）、复现步骤、期望结果与实际结果。
- 改进提示词、布线规则或知识库时，请保持 `agents/pcb-design-expert.md` 与 `skills/easyeda-cli/` 下参考文档一致，并用 WorkBuddy「专家管理」技能提供的 `validate_expert.py` 校验后再提交。
- 新增脚本或知识库时沿用现有目录结构，文档内 Windows 路径统一使用正斜杠，便于跨平台。

## 许可

本项目基于 [MIT License](LICENSE) 开源。
