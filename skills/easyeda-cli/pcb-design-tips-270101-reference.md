# PCB 设计技巧手册

> 面向「AI PCB 设计 agent」的自学手册：把行业规范、工艺约束与网络上的实战经验，
> 压缩成可检索、可引用、可执行的规则条目。

- 生成日期：2027-01-01
- 知识维度：13 个
- 基线规则：136 条（不依赖网络，来自 IPC/工程实践沉淀）
- 抓取规则：734 条（清洗去重后，来自 97 个来源）
- 抓取文档：161 篇入库

## 0. 使用说明（给 agent 的元规则）

**规则编号**：`维度码-序号`，如 `RT-07` 表示布线章第 7 条。回答设计问题、生成布线建议或做设计评审时，请直接引用编号，便于追溯。

**执行优先级**（冲突时按此顺序裁决）：

1. **工艺能力**：板厂/装配厂的实际能力表 > 手册默认值。
2. **器件手册**：芯片数据手册的布局/布线建议 > 通用经验。
3. **安规与协议**：安规（爬电/间隙）、接口协议（USB/PCIe/以太网）的强制要求 > 本手册经验值。
4. **本手册基线规则**：无上述依据时的默认正确答案。
5. **抓取经验**：作为补充与佐证，出现矛盾时以 1~4 为准。

**使用方式**：

- 布局前：读第 1、2、3、4 章，产出「叠层 + 规则集 + 布局草案」。
- 布线前：读第 5、6、7 章，把关键网络约束写进规则集再动手。
- 出图前：跑附录 A 的九阶段检查清单，逐项给出「通过 / 不通过 / 不适用」与理由。
- 被问到具体数值时，优先引用各章「量化参考」表，并注明「需按板厂能力复核」。

**对 agent 的三种接入方式**（按你的上下文预算选一种，别混用）：

| 接法 | 做法 | 适合 |
| --- | --- | --- |
| 整篇入上下文 | 长上下文模型直接喂本 md，让它在回答前先检索相关章 | 上下文 ≥ 100k，追求一致性 |
| 切片 RAG | 以 `## ` 章为切块单元建索引；再用 `pcb_rules.jsonl` 做逐条召回与去重 | 上下文有限，需要精确引用规则编号 |
| 评审器 | 把附录 A 与各章「自检问题」抽成结构化 checklist，让 agent 只做判定与给理由 | 已有画板能力，缺质量门 |

**建议的执行顺序**（从需求到出图，每步都有可交付物）：

| 步骤 | 阶段 | 应交付的产物 | 对应章节 |
| --- | --- | --- | --- |
| 1 | 需求与工艺确认 | 设计输入清单 + 板厂能力表 | 第 1 章 |
| 2 | 原理图与封装 | ERC 清零的原理图 + 全器件封装 | 第 1、3 章 |
| 3 | 叠层与规则 | 叠层表 + 阻抗线宽 + 设计规则集 | 第 2 章 |
| 4 | 布局 | 分区布局草案 + 关键器件定位 | 第 4、5、11 章 |
| 5 | 布线 | 关键网络先布、约束全满足 | 第 7、8 章 |
| 6 | 电源与地 | 平面、去耦、缝合孔、回流路径 | 第 5、6 章 |
| 7 | 专项复核 | EMC/ESD、模拟、散热、射频专项 | 第 9、10、11、13 章 |
| 8 | DFM/DFT 与出图 | Gerber + BOM + 九阶段清单全通过 | 第 12 章 + 附录 A |

## 目录

1. 设计流程与前期准备
2. 叠层、板材与阻抗控制
3. 元件库、封装与焊盘
4. 布局与摆放
5. 电源完整性与去耦
6. 接地与回流路径
7. 布线规则与走线技巧
8. 高速信号、差分对与时钟
9. 模拟、ADC 与低噪声设计
10. EMC、ESD 与防护
11. 散热、大电流与功率回路
12. 可制造性、测试与装配（DFM/DFT）
13. 射频与天线
14. 附录 A · 九阶段检查清单
15. 附录 B · 来源清单
16. 附录 C · 知识覆盖度
17. 附录 D · 复现方式

## 1. 设计流程与前期准备

**这一章要解决的问题**：在落第一个器件之前把需求、约束、工艺能力确认清楚，避免后期返工。

### 核心原则

- 先把约束写下来再动手：层数、板厚、铜厚、最小线宽/孔、阻抗目标、装配工艺、认证要求，任何一项缺失都会在布线阶段变成返工。
- 原理图是唯一真相源：网络名、器件位号、封装名必须在原理图与 PCB 之间一一对应，禁止在 PCB 里手工改网。
- 把「能不能做出来」前置到设计阶段：先问板厂的工艺能力（最小线宽/线距、最小孔径、纵横比、阻焊桥），再定规则。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| WF-01 | 设计输入清单至少包含：功能框图、接口清单、电源树、机械约束（外形/高度/安装孔）、工作环境温度、目标成本与批量。 | 流程 |
| WF-02 | 原理图完成后先做电气规则检查（ERC）：未连接引脚、单端网络、输出对输出、电源冲突必须清零后再导入 PCB。 | 流程 |
| WF-03 | 建立项目规则集（Design Rules）并纳入版本管理：线宽、间距、过孔、阻焊、丝印、差分、等长规则一次性配好，交给自动检查复用。 | 流程 |
| WF-04 | 评审分三次：布局评审、布线 80% 评审、出图前终审；每次评审留检查记录，问题带责任人闭环。 | 流程 |
| WF-05 | 器件选型优先选有现货、有官方封装库（或 IPC-7351 标准封装）、有参考设计的型号，减少自建封装带来的错漏风险。 | 流程 |
| WF-06 | 关键信号（时钟、复位、电源使能、调试口）在原理图阶段就打上网络类标签，PCB 阶段才能批量施加约束。 | 流程 |
| WF-07 | 所有对外接口在原理图阶段就确定 ESD/滤波/保护器件的位置与型号，不要留到 PCB 阶段再补。 | 流程 |
| WF-08 | 设计变更必须回改原理图与 BOM，禁止只改 PCB；改完重新跑 DRC 与 Gerber 对比。 | 流程 |
| WF-09 | 关键器件（BGA、连接器、晶振、功率器件）在布局前做「封装—实物—规格书」三方核对并存档截图；焊盘尺寸取 IPC-7351 或器件手册名义值，不凭感觉自创封装。 | 封装 |
| WF-10 | 出图后必须用独立 Gerber 查看器逐层复核：阻焊开窗是否包住焊盘、丝印是否压焊盘、钻孔与焊盘是否同心、板框是否闭合、层序是否正确。 | 出图 |
| WF-11 | 给协作者（或 agent）留一张「设计约束卡」：板厚、层数、铜厚、最小线宽线距、最小孔径、阻抗目标、装配工艺、认证要求，一页纸随项目走，避免口头约定失传。 | 协作 |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| 评审节点 | 布局完成 / 布线 80% / 出图前 | 三次强制评审，缺一次不带入下一阶段 |
| 规则集覆盖 | ≥ 12 类 | 线宽、间距、过孔、阻焊、丝印、差分、等长、铜箔、孔环、测试点、禁布区、DRC 严重级 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- To accommodate intricate routing requirements, you may need to increase the layer count, impacting both cost and complexity. （S17）

### 自检问题

- [ ] 设计输入清单是否齐全，缺项是否有人签字确认？
- [ ] ERC 是否清零，是否有被「忽略」的警告未复核？
- [ ] 封装与实物/规格书是否一一核对过（尤其连接器、极性器件、BGA 球阵）？
- [ ] 工艺能力是否已向板厂确认，规则集是否与该能力一致？

## 2. 叠层、板材与阻抗控制

**这一章要解决的问题**：确定层叠结构、介质厚度、铜厚与目标阻抗，能算、能验、能给板厂下单。

### 核心原则

- 叠层先定「地-电源」这对紧耦合平面，再排信号层：信号层必须紧邻一个完整参考平面，最好上下都有。
- 阻抗不是靠猜：用板厂提供的叠层参数（介电常数 Dk、介质厚度、铜厚、阻焊厚度）算线宽，再让板厂出阻抗测试条复核。
- 层数增加不是浪费：四层板相对双层板在 EMC、回流、布线自由度上的收益远大于成本增量。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| SK-01 | 四层板的标准叠层：顶层信号 / 内层地 / 内层电源 / 底层信号；地-电源间距尽量做到 0.1 mm（4 mil）以内，兼作平面电容。 | 叠层 |
| SK-02 | 六层板优先：信号 / 地 / 信号 / 电源 / 地 / 信号，保证每个信号层都贴着完整平面。 | 叠层 |
| SK-03 | 两个信号层不得直接相邻且都走高速线；不可避免时，正交走线（一层横向、一层纵向）降低层间串扰。 | 叠层 |
| SK-04 | 电源平面与地平面成对使用，且电源平面相对地平面内缩 20 倍介质厚度（20H 规则），抑制边缘辐射。 | 叠层 |
| SK-05 | 单端阻抗常用目标 50 Ω ±10%；差分按接口标准：USB2.0 90 Ω、USB3/HDMI/PCIe 85~100 Ω、以太网 100 Ω、CAN 120 Ω 终端匹配。 | 阻抗 |
| SK-06 | 阻抗线宽必须用「实际叠层 + 实际铜厚 + 实际阻焊」计算；同一条网络全程保持同一参考层与同一线宽，中途换层要重新核对。 | 阻抗 |
| SK-07 | 高频（>1 GHz）或低损耗场景选低 Dk/低 Df 板材（Rogers 系列、MEGTRON、Tg170 以上 FR-4）；普通数字板用 Tg150 无卤 FR-4 即可。 | 板材 |
| SK-08 | 铜厚按载流与阻抗双重约束选：常规信号 1 oz（35 µm），大电流用 2 oz 或铜条/铜块；铜厚越大，最小线宽线距能力越差，需与板厂确认。 | 铜厚 |
| SK-09 | 层数确定后把叠层表写进设计文件与制板说明（含介质材料、厚度、铜厚、阻抗目标与测试要求），作为 Gerber 的一部分交付。 | 交付 |
| SK-10 | 需要盲埋孔/背钻时，先确认板厂的 HDI 能力（激光孔最小 0.1 mm、机械孔最小 0.2 mm、纵横比 ≤ 8:1 常规 / 10:1 高阶）。 | 工艺 |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| 单端阻抗 | 50 Ω ± 10% | 射频/高速通用目标 |
| 差分阻抗 | 90 / 100 Ω | USB2.0 用 90 Ω；以太网、PCIe 用 100 Ω |
| 地-电源间距 | ≤ 0.1 mm（4 mil） | 越小平面电容越大、回流越紧 |
| 20H 规则 | 内缩 20 × 介质厚度 | 10 mil 介质约内缩 0.5 mm |
| 常规最小钻孔 | 0.2 mm（机械）/ 0.1 mm（激光） | 以板厂能力表为准 |
| 纵横比 | ≤ 8:1 常规，≤ 10:1 高阶 | 板厚 1.6 mm 时 0.2 mm 孔 = 8:1，已到常规上限 |
| 铜厚 | 1 oz = 35 µm | 2 oz 载流翻倍，但最小线宽变大 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- DDR 信号走线不得走在参考平面边缘或 PCB 板边，否则会对阻抗产生很大影响，确保信号走线和参考平面边缘大于 40mil。 （S100）
- 射频走线需做 50 Ω 阻抗控制，参考平面为芯片邻层。射频走线在做 50 Ω 阻抗控制时，可参考下图所示的 PCB 叠层结构设计。 （S105、S38）
- Ensure a minimum dielectric thickness of 2.56 mil with 2 prepreg plies for an IPC class 3 board. （S17）
- When a board carries both high-load (e.g., 400 V DC bus) and low-potential (e.g., 5 V logic) signals, the stack-up must physically isolate their copper layers. （S17）
- MIPI CSI 差分对需要控制 PCB 阻抗，差分阻抗为 100Ω ±10%。 （S101、S98）
- 一个 1 MHz 的信号，如果上升沿只有 0.5 ns，其临界走线长度仅约 1.25 cm（约 0.5 inch）——短走线也必须做阻抗匹配。 （S51）
- 超高速 SSRX 或 SSTX 对差分阻抗 83.7 90 96.3 Ω （S35）
- Balanced stack-ups ensure uniform copper and dielectric distribution across the center plane. （S01）
- Our design experts can help you build a reliable stack-up with impedance calculations. The DFM engineering team reviews and optimizes your design to ensure it’s ready for manufacturing. （S01）
- For example, a 6-layer board at 1.6 mm needs a carefully designed stack-up (e.g., SIG/GND/PWR/SIG/GND/SIG) to maintain impedance and signal integrity. （S05）
- Controlled impedance is the practice of holding a trace’s impedance to a specified value within a set tolerance, such as 50 ohms single-ended or 100 ohms differential, to ensure impedance accuracy and continuity. （S07）
- You should verify material availability, copper weight limits, dielectric tolerances, lamination constraints, drill capabilities, and copper balance before finalizing a high-load layer stack. （S17）
- 四层板设计不同的是，射频走线线宽会增加，通常为 20 mil 以上，确切数值需要根据阻抗计算公式进行调整，板层的变更也会影响到与阻抗有关的一些参数。 （S38）
- 高速设计需通过合理布线、阻抗控制和制造技术（盲埋孔、背钻、地平面过孔环绕等）来补偿或减小通孔影响。文中给出典型参数计算示例，并汇总厂商和文献经验建议。 （S56）
- SDIO 走线请保证 50 Ω 单端阻抗控制，误差不能大于 ±10%。 （S38、S39）
- 参考文献 ：IPC-2141/IPC-2221标准（阻抗计算）、ISO-2152（电流计算）、厂商应用笔记（TI、Intel、ADI等信号完整性指南）、学术论文（如Simonovich《Via Stubs – Are They all Bad?》、EMA Blog）以及国内专业网站文章等。上述资料提供了通孔寄生参数模型、实验数据和优化建议，可作为设计评审的重要依据。 （S56）
- R > 5 W is required to keep the trace impedance unchanged. （S15）
- Typical capacitor values used on the PCB only keep the impedance low between the frequency range of dc, or near dc, to about 500 MHz. （S28）
- 关键信号走线不跨参考平面分割区，避免回流路径断裂引起辐射和阻抗突变。 （S54）
- Place signal layers next to solid reference planes to ensure clean return paths and controlled impedance. （S01）

### 自检问题

- [ ] 每个信号层是否都紧邻完整参考平面（无跨层无参考的走线）？
- [ ] 阻抗线宽是否用板厂实际叠层算过，是否留了阻抗测试条？
- [ ] 电源/地平面是否成对、是否做了 20H 内缩？
- [ ] 叠层表与制板说明是否随 Gerber 一起交付？

## 3. 元件库、封装与焊盘

**这一章要解决的问题**：封装一次做对：焊盘尺寸、阻焊开窗、丝印、3D 与装配图都符合生产要求。

### 核心原则

- 封装错误的代价高于任何布线错误：它在贴片后才暴露，且整批报废。
- 封装尺寸以 IPC-7351（或板厂推荐 land pattern）为准，密度等级按产品定位选 A（最松）/ B（通用）/ C（最紧）。
- 封装、原理图符号、3D 模型、装配图四件套必须同源同版本，缺一项就视为不完整。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| LB-01 | 焊盘按 IPC-7351B 命名与尺寸生成，密度等级默认用 B（Nominal）；手工焊/维修场景用 A，高密度便携产品用 C。 | 封装 |
| LB-02 | 阻焊开窗采用 NSMD（非阻焊限定）时，开窗比焊盘单边大 0.05 mm；SMD（阻焊限定）时单边大 0.1 mm，且 QFN/BGA 优先 NSMD。 | 阻焊 |
| LB-03 | QFN/DFN 底部散热焊盘必须开窗并打过孔阵列到地平面；过孔直径 0.3 mm、间距 1.0~1.2 mm，孔口做塞孔或开窗分腔避免漏锡。 | 散热焊盘 |
| LB-04 | 细间距器件（0.5 mm pitch 及以下）必须计算阻焊桥：绿色阻焊最小桥宽 0.1 mm，做不出时改用「开窗合并 + 阻焊限定」方案并提前告知板厂。 | 阻焊 |
| LB-05 | 所有器件必须有 courtyard（占地）层，且相邻 courtyard 不得重叠；重叠意味着贴片机吸嘴/回流焊干涉。 | 布局 |
| LB-06 | 极性器件（二极管、钽电容、电解、LED、IC 的 pin1）在丝印上必须有明确标识，且标识不能被器件本体完全遮住。 | 丝印 |
| LB-07 | 连接器、BGA、QFN 等高价值器件的封装必须与实物/规格书逐脚核对，重点是 pin1 方向、脚间距、焊盘长度与本体尺寸。 | 核对 |
| LB-08 | 库元件必须包含：制造商、型号、封装名、引脚定义、数据手册链接；禁止使用来源不明的第三方库直接投产。 | 库管理 |
| LB-09 | 0402 及以下阻容件两侧焊盘必须对称、等面积，避免回流时因润湿力不平衡产生立碑（tombstone）。 | 焊接 |
| LB-10 | 测试点、基准点（fiducial）、安装孔在库里作为独立器件管理，避免被误删或移动。 | 库管理 |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| 环宽（annular ring） | ≥ 0.05 mm（IPC 底线）/ 设计建议 0.15~0.25 mm | 孔偏与板厂对位公差叠加后仍要保住 |
| NSMD 开窗余量 | 焊盘单边 +0.05 mm | 约 2 mil |
| 阻焊桥最小宽度 | 0.10 mm | 部分板厂可做 0.08 mm，需确认 |
| 散热焊盘过孔 | Ø0.3 mm / 间距 1.0~1.2 mm | 阵列覆盖焊盘 60%~80% 面积 |
| 丝印线宽/字高 | ≥ 0.15 mm / ≥ 0.8 mm | 小于此值印不清，且易压焊盘 |
| 基准点 | 铜盘 Ø1 mm + 开窗 Ø2 mm + 周围 2 mm 净空 | 拼板与单板各至少 3 个 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- For this we can use solder mask-defined pads for connectors.Shrinking gold finger lengths by 0.2 mm helps and avoid micro-shorts from laser cutting. （S05）
- Incorporate 1.6 mil of solder mask clearance to avoid short circuits between adjacent pads （S19）
- 例如，在FR4（ ϵ r ≈ 4.4 ）、板厚50mil的条件下，若焊盘直径 D 1 = 20 mil、阻焊直径 D 2 = 40 mil，则计算得通孔寄生电容约 C ≈ 0.31 pF。 （S56）
- When a stencil thickness of 5 mils is designed, a 1:1 stencil aperture ratio to board pad must be used to （S31）
- IPC-7351 can inform surface-mount land pattern practice, but the connector-specific drawing controls pad size, pitch, keepouts, courtyard, mounting holes, and solder mask details. （S10）
- Apply the connector derating curve, use the exact wire and temperature data, follow connector-specific footprint dimensions with IPC-7351 principles where applicable, and keep mating force away from unsupported solder joints. （S10）
- Release the footprint against the exact component drawing and its recommended land pattern. （S10）
- This ensures accurate pad dimensions, proper ground pad via placement, correct solder mask/paste openings, and clear orientation markings, critical for reliable assembly and optimal thermal performance. （S19）
- BGA / QFN 密集贴装： 这类器件对焊盘共面性要求极高，微小的翘曲就会导致焊球开路或桥接，必须用平衡铜严格控制板面平整度。 （S45）
- ‌ ③丝印不要放置焊盘上或开阻焊的区域，避免丝印缺失。 （S71）
- ‌ ①在设计封装焊盘时，确保元件两个焊盘的形状、尺寸完全一致对称。 （S83）
- Claude also checked the USB-C footprint against the manufacturer's drawing and found the old footprint's pads longer and shifted back by 0.25 mm. （S05）
- Via-to-Solder Mask: Keep vias at least 0.2 mm away from solder mask openings to avoid copper exposure. （S05）
- Use Claude Code for stock-checked part searches and the server for symbols, footprints, schematic entry, and routing runs, and keep the circuit decisions, placement, and final review with the engineer. （S05）
- Keep solder-mask clearances compatible with the fabrication process and stencil apertures compatible with paste release. （S10）
- The hole is filled with copper to ensure smooth pad formation and excellent BGA solderability . （S11）
- This important step ensures the EPAD solder paste will not be reflowed into those via voids thus possibly interfering with proper connection. （S28）
- Maintain 4.5 mil of standard spacing between the silkscreen text and the solder mask. （S19）
- Solder mask and silkscreen: get the must-knows （S19）
- LQFP64 is a low-profile QFP variant with 64 pins, 1.4mm body thickness, and 2mm lead-frame footprint, offering similar advantages to standard QFP. （S19）

### 自检问题

- [ ] 每个新封装是否与规格书逐脚核对过（pin1、间距、焊盘长宽）？
- [ ] courtyard 是否齐全、是否互相干涉？
- [ ] QFN/BGA 散热焊盘是否开窗并打过孔？
- [ ] 极性器件丝印是否清晰且不被遮挡？
- [ ] 库里是否存在无型号、无手册、来源不明的器件？

## 4. 布局与摆放

**这一章要解决的问题**：按信号流、电源流与机械约束摆放器件，把问题消灭在走线之前。

### 核心原则

- 布局按「信号流 + 电源流」排：连接器 → 保护/滤波 → 收发器/驱动 → 主控 → 存储/外设，尽量不回头、不交叉。
- 先放「动不了」的：安装孔、连接器、按键、指示灯、天线净空、结构限高件；再放主控与关键 IC；最后放阻容。
- 把噪声源与敏感电路当成两块不同的板来看待：物理距离与地隔离是最便宜、最有效的 EMC 手段。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| PL-01 | 所有连接器沿板边集中布置，方向一致（便于插拔与走线），接口保护器件（TVS/共模电感）紧跟连接器，距离 ≤ 10 mm。 | 接口 |
| PL-02 | 晶振/振荡器紧邻芯片时钟引脚，走线 ≤ 5 mm；晶振下方与四周 3 mm 内不走其他信号线，四周用地包围并打地过孔。 | 时钟 |
| PL-03 | 去耦电容放在芯片电源引脚的同侧，尽量与引脚同一层，距离 ≤ 2~3 mm；不要为了整齐把它们排到板子另一头。 | 电源 |
| PL-04 | DC-DC 的输入电容紧贴输入引脚、输出电容紧贴输出引脚，功率电感与开关节点远离敏感模拟/时钟区域（≥ 10 mm）。 | 电源 |
| PL-05 | 发热器件（LDO、功率管、大电流电阻）分散布置并靠近板边或散热结构，避免紧贴温度敏感器件（晶振、基准源、电解电容）。 | 热 |
| PL-06 | 安装孔周围留 ≥ 3 mm 禁布区（金属螺钉）并接机壳地；板边器件距板边 ≥ 3 mm，V-cut 拼板边距 ≥ 5 mm。 | 机械 |
| PL-07 | 重型器件（大连接器、变压器、电池座）靠近安装孔或板边支撑处，避免板子弯折时焊点受力。 | 机械 |
| PL-08 | 同一功能模块的器件聚成一簇，簇与簇之间留出走线与铺铜通道；布局阶段就要预判主要总线（如 DDR、USB、以太网）的走线通道宽度。 | 布局 |
| PL-09 | 对 ESD 敏感的面（外露按键、USB、天线）与内部电路保持 ≥ 5 mm 距离，中间用地或保护环隔开。 | EMC |
| PL-10 | 可调器件（电位器、拨码开关、跳线）放在手指可及且不遮挡的位置，并保证装配后仍可操作。 | 装配 |
| PL-11 | 极性器件（电解电容、二极管、LED、IC）方向统一朝上或朝同一侧，丝印的极性标记与焊盘一一对应，方便目检、ICT 与返修。 | 极性 |
| PL-12 | 去耦电容按「容值小的离引脚最近」排布：0.1 µF 贴脚（≤ 2 mm）→ 1~10 µF 在其外侧 → 大容量体电容在模块入口；每个电源脚至少一个过孔直接落到地平面。 | 电源 |
| PL-13 | 先放「不可动」的（连接器、安装孔、天线净空、隔离器件、结构限高区），再放主控与外设，最后放阻容；连接器方向必须与线束实际走向一致。 | 顺序 |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| 去耦电容到引脚 | ≤ 2~3 mm | 越近回路电感越小 |
| TVS 到连接器 | ≤ 10 mm | 被保护走线不得先分叉再进 TVS |
| 晶振禁布区 | 四周 3 mm | 下方不走线，仅地 |
| 板边器件距离 | ≥ 3 mm（V-cut ≥ 5 mm） | 铣边公差 + 分板应力 |
| 安装孔禁布 | 孔径 + 3 mm | 金属螺钉需接机壳地 |
| DC-DC 与敏感区 | ≥ 10 mm | 电感/开关节点是主要辐射源 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- 晶振为敏感器件，晶振周围不能放置磁感应器件，比如大电感等，保证晶振周围有干净的大面积地平面。 （S105、S38）
- 晶振需离芯片时钟管脚稍远一些放置，防止晶振干扰到芯片。间距应至少为 2.0 mm。同时晶振走线须用地包起来，周围用密集的地孔屏蔽隔离。 （S105、S38）
- After removal, the PCB pads should be cleaned to remove any solder residue. This also prepares the site for the new component placement. （S19）
- 在电源整体布局时，尽量横平竖直的摆放，不要将器件摆放的过于杂乱，避免增加电源路径（如图4-17所示） （S94）
- 避免电源线与信号线交叉，电源线和敏感信号线要保持一定的安全间距，必要时候可以适当包地隔离处理，以减少干扰。 （S86）
- DC-DC电源芯片在工作时会产生一些热量，所以布局时，应提前注意是否有对热源敏感的器件，避免影响到其他器件的工作（如图4-19所示） （S94）
- Keep non-noisy traces away from areas on the board were they could pick up noise, such as connectors, oscillator （S14）
- 建议根据设计的电路板工作情况选择：高频电路对抗干扰要求高的多用网格，低频电路、有大电流的电路等常用完整的铺铜。 （S103）
- 整体布局时，MIPI CSI 设备尽量靠近 RK3566 放置，尽量缩短走线。 （S101）
- A replacement must satisfy the circuit requirements and the physical constraints of the existing board. （S10）
- 随着现代总线接口频率越来越高，必须谨慎设计印刷电路板（PCB）的布局，以确保解决方案的可靠性。 （S35）
- PCBA Advantage: The internal 40MHz crystal is already shielded and matched, removing the most common cause of boot failures in custom boards. （S05）

### 自检问题

- [ ] 接口保护器件是否紧邻连接器，且被保护走线未分叉？
- [ ] 晶振是否包地、下方无走线、负载电容紧贴？
- [ ] 去耦电容是否在芯片同侧且 ≤ 3 mm？
- [ ] 发热器件是否分散、是否远离温度敏感件？
- [ ] 所有连接器方向是否一致、是否便于装配与返修？

## 5. 电源完整性与去耦

**这一章要解决的问题**：让每颗芯片在瞬态时都拿得到电流：低阻抗电源分配网络 + 就近去耦。

### 核心原则

- 电源完整性的本质是「在关心的频段内把电源-地之间的阻抗做低」，靠的是平面 + 就近去耦 + 短回路，不是堆电容数量。
- 每一级电源都要有明确的输入/输出电容组合与回路，回路面积越小，辐射与纹波越小。
- 电流走最短、最宽的路：先算载流，再定线宽/铜厚/过孔数量，最后才谈美观。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| PW-01 | 每个电源引脚配 0.1 µF 陶瓷电容（0402/0201 优先），电容的地端用过孔直接下到地平面，过孔距焊盘 ≤ 1 mm，禁止用长细线串到公共地。 | 去耦 |
| PW-02 | 电源入口放 10~22 µF 体电容 + 0.1 µF 高频电容并联，体电容负责低频储能，小电容负责高频；两者不要共用一个过孔。 | 去耦 |
| PW-03 | 大电流路径用铺铜而非细线：1 oz 铜、10 °C 温升时 1 mm 宽约可过 2 A（外层），内层约为外层一半，实际按 IPC-2152 计算并留 30% 余量。 | 载流 |
| PW-04 | 电源平面与地平面之间不留缝隙：同一电源域用完整平面，不用细颈连接；必须分割时，分割线不得穿过任何信号的回流路径。 | 平面 |
| PW-05 | DC-DC 功率回路（输入电容 → 上管 → 电感 → 输出电容 → 地）面积最小化，开关节点铜箔小而紧凑（减少 dV/dt 辐射面积），反馈线从输出电容处 Kelvin 取样并远离电感。 | 开关电源 |
| PW-06 | 多路电源按电流大小排序布置，最高电流的电源最靠近入口；LDO 输入输出电容按数据手册取值，不得省掉输出电容。 | 稳压 |
| PW-07 | 模拟电源与数字电源分开供电（或用磁珠/电感隔离），隔离点放在 ADC/DAC 电源引脚附近，磁珠后紧跟去耦电容。 | 模拟电源 |
| PW-08 | 电源过孔数量按载流算：0.3 mm 孔 1 oz 铜约 1.5~2 A/个（温升 10 °C），大电流处用多孔并联，孔距 ≤ 1.2 mm。 | 过孔 |
| PW-09 | 上电时序与使能（EN/PG）走线短、远离噪声源；复位与使能网络加 100 nF 去耦到地，避免误触发。 | 时序 |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| 0.1 µF 到引脚 | ≤ 2~3 mm，过孔 ≤ 1 mm | 回路电感决定高频去耦效果 |
| 电源入口电容 | 10~22 µF + 0.1 µF | 体电容 + 高频电容并联 |
| 载流（1 oz，10 °C） | 外层 1 mm ≈ 2 A；内层 ≈ 1 A | IPC-2152，务必留 30% 余量 |
| 电源过孔载流 | Ø0.3 mm ≈ 1.5~2 A/个 | 1 oz 铜、温升 10 °C |
| 开关回路面积 | 越小越好，节点铜箔 ≤ 必要面积 | dV/dt 辐射与振铃直接相关 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- Mirror copper weights across corresponding layers. If layer 2 uses 4 oz for a power plane, layer N-1 should also have 4 oz. （S17）
- 所有去耦电容应尽量靠近芯片电源引脚，走线长度控制在 5 mm 以内。 （S46）
- With the perfect PCB stack up, the high frequency range can be covered, while the use of traditional decoupling at both the entry point, where the power plane originates, and around the devices that run at high power or surge currents can cover the lower frequency range (<500 MHz). （S28）
- Decoupling close to both the power plane entry point and the VDD pins of the converter or IC is always good; however, for added inherent high frequency decoupling, take advantage of tight power and ground plains of 4 mils or less. （S28）
- 其他每个电源管脚上请放置合适的去耦电容。去耦电容的接地管脚请靠近打地孔，保证较短的返回路径。 （S105、S38）
- Designed a dedicated 24 V power plane for approximately 42 A system current. （S01）
- 放置在底层，则必须使用多个过孔，以尽可能小的电感使电流从 VM 旁路电容器流向 VM 引脚。 （S108）
- If routing over a plane-split is completely unavoidable, place stitching capacitors across the split to provide a （S21、S34）
- The PCB should have a large ground area tied to the enclosure shield that serves as the ground for the bypassing capacitors （S14）
- Specify ground1 and power1 to be close in the stack—separating them by 2 mils to 4 mils forms an inherent high frequency plane capacitor. （S28）
- Bypassing the USB connector and bridge chip, an external FTDI adapter will be connected via a 2.54mm Pin Header . （S05）

### 自检问题

- [ ] 每个电源引脚是否都有就近去耦，且地过孔直连平面？
- [ ] 大电流路径是否按 IPC-2152 算过线宽/铜厚/过孔数？
- [ ] 电源平面是否被分割线切成细颈？
- [ ] DC-DC 回路是否紧凑、反馈是否 Kelvin 取样？
- [ ] 模拟电源隔离点是否在负载附近？

## 6. 接地与回流路径

**这一章要解决的问题**：给每一条信号一条连续的、紧贴的回流路径；地不是「铺满就算」。

### 核心原则

- 地不是「铺满就好」，而是「每条信号的回流都能在紧邻的参考平面上、沿最小环路返回源端」。
- 现代混合信号板的主流做法是：完整地平面 + 按区域分区布局，而不是把地平面切成 AGND/DGND 两块。
- 任何迫使回流绕行的结构（开槽、分割、缺参考层）都会变成天线和串扰放大器。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| GD-01 | 优先使用连续完整的地平面作为所有信号的参考；需要分区时用「布局分区 + 单点桥接」，不要切地平面。 | 地平面 |
| GD-02 | 信号换层时必须保证参考平面连续；若参考平面不同（如地从地换到电源），在过孔旁 0.5 mm 内加一个回流地过孔（stitching via）。 | 回流 |
| GD-03 | 高速信号禁止跨越平面分割缝：跨越点两侧的回流被迫绕行，等效为强辐射天线与阻抗突变。必须跨时，在跨缝处加桥接电容（0.01~0.1 µF）并提供短回流路径。 | 分割 |
| GD-04 | 过孔缝合（ground stitching）：沿板边、屏蔽罩边框、连接器地针、晶振包地，间距 ≤ λ/20（1 GHz 时约 15 mm，实际按 5~10 mm 做更稳）。 | 缝合 |
| GD-05 | 板边包地：沿板边一圈地线并打缝合孔，减小板边辐射与边缘效应。 | 板边 |
| GD-06 | 连接器的地针必须全部接到地平面上，且每个地针旁有过孔；高速连接器的地针不得合并成一根细线。 | 连接器 |
| GD-07 | 机壳地与信号地按结构要求处理：单点连接（0 Ω/磁珠/电容并联）或就近多点连接，金属外壳多点连接更利于 EMC。 | 机壳地 |
| GD-08 | 散热焊盘、屏蔽罩、金属支架的地连接要低阻抗：多过孔、大面积铜，不用单根细线。 | 接地 |
| GD-09 | 避免「地环路」：模拟小信号与功率回流不要共享同一段地路径，采用星形或在源头分开、在电源处汇合。 | 地环路 |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| 缝合孔间距 | ≤ λ/20，实践 5~10 mm | 沿板边、屏蔽框、晶振包地 |
| 换层回流孔 | 距信号过孔 ≤ 0.5 mm | 参考平面变化时必须加 |
| 20H 规则 | 电源平面内缩 20 × 介质厚度 | 抑制边缘辐射 |
| 3W 规则 | 线间距 ≥ 3 × 线宽 | 可降低约 70% 的相邻线串扰 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- MIPI CSI 差分对的参考层需要为完整的地平面，避免出现连续的过孔阻断信号的回流路径的情况。 （S101）
- 信号走线必须仔细布置，以尽量减少对 DRV7308 与 MCU 之间接地平面的切割。 （S108）
- Pay careful attention to grounding: Use a large, unbroken ground reference plane and connect ground islands to the ground plane using numerous vias. Ensure that return paths in the ground plane are not crossed. （S16）
- Add ground-stitching vias adjacent to any signal via transitioning between layers to maintain a continuous return path and keep electromagnetic fields tightly confined around the via structure. Ensure the ground vias connect to the correct reference plane so the return current flows smoothly befo… （S16）
- Place decoupling capacitors as close as possible to the IC’s power and ground pins (preferably in millimeters) to minimize loop inductance. Connect them directly to a solid ground plane and keep the power →capacitor → ground loop as small as possible. A large loop acts like a radiator; a tight lo… （S16）
- 接地平面拼接在一起，以确保连续接地和一致的阻抗。 （S35）
- 未缝合的大片铜皮自身仍可能谐振，必须 密集打过孔缝合 到地平面。 （S45）
- Power and ground planes, 1 oz. copper (0.036 mm thick) （S31）
- To ensure electromagnetic compatibility of your design, build a stack-up with solid reference planes, choose a suitable transmission line structure, maintain continuous return paths with minimal loop area, and manage layer transitions using stitching vias. （S16）
- Via Layout: If your module has a central EPAD, place a 3x3 grid of 0.3mm vias connecting to the bottom Ground plane for heat dissipation. （S05）
- Avoid antennas: Unconnected stubs and traces without return paths act as antennas as do ground and power loops. （S16）
- Use multiple ground vias when required to reduce inductance and improve field containment. The exact spacing should be determined by the stack-up, via dimensions, signal bandwidth, and connector geometry. （S01）
- Partitioning this way allows for a star ground, which keeps return currents localized to that particular circuit section. （S28）
- 寄生电容计算 ：如前所述，通孔对地平面的寄生电容可近似用 C ≈ 1.41 ϵ r T D 1 / ( D 2 − D 1 ) 计算。仍以上例， ϵ r = 4.4 、 T = 50 mil、 D 1 = 20 mil、 D 2 = 40 mil，则 C ≈ 0.31 pF。50Ω系统中，这会导致上升沿T 10–90% 延迟约17ps（ 2.2 × C × Z 0 / 2 ）。若串联使用5个相同通孔，总延迟可叠加到数百皮秒，对5GHz信号将显著影响波形。 （S56）
- 第二层（地层），不走信号线，保证一个完整的地平面。 （S105、S38）
- 放置信号过孔时，建议将接地或返回过孔放置在附近，以便形成一条短的接地路径。 （S106）
- Designs with multiple power rails (e.g., 48 V main bus, 12 V auxiliary, 5 V logic, 3.3 V digital) require either split planes or dedicated planes per rail. （S17）
- 注意 3W 指的是俩根信号线的中心距。例：嘉立创 EDA 软件规则设计中，例如：导线是 5mil，对应 3W 间距，线与线之间的中心距是 15mil,这里安全间 距也就是线与线之间最近的边缘间距是 10mil。图片所示均为中心间距。 （S44）
- 表层这层 GND 铜箔与完整的地平面之间，必须靠 地过孔 连通。 （S65）
- 而直径约 30 mil （约 0.76 mm ）的圆形平衡铜本身面积小、又与走线留有间距，尺寸远低于 λ / 4 ，不会谐振，通常 无需接地 。 （S45）

### 自检问题

- [ ] 是否存在跨分割走线（尤其时钟、总线、复位）？
- [ ] 所有换层信号旁是否有回流地过孔？
- [ ] 板边、屏蔽框、连接器地针是否都打了缝合孔？
- [ ] 地平面是否被器件焊盘/过孔阵列切出细长通道？
- [ ] 模拟地与数字地是否按「分区不分割」处理？

## 7. 布线规则与走线技巧

**这一章要解决的问题**：在有限的板面上走出低串扰、可控阻抗、易返修的线。

### 核心原则

- 布线的三个敌人：串扰（靠间距与参考层）、阻抗突变（靠线宽与参考连续）、回流环路（靠同层走线与就近换层）。
- 能用一层走完的线不要换层；必须换层时，尽量在焊盘附近换，避免过孔残桩。
- 先布关键线（时钟、差分、总线、电源），再布普通线，最后铺铜与整理。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| RT-01 | 线宽按信号类型统一：普通数字信号 ≥ 6 mil（0.15 mm），电源按载流计算，阻抗线按叠层计算；同一网络全程等宽。 | 线宽 |
| RT-02 | 线距遵守 3W 规则（间距 ≥ 3 倍线宽）处理敏感信号；高速/时钟两侧再各留一条地线并打缝合孔，效果更好。 | 间距 |
| RT-03 | 所有走线用 45° 或圆弧转角，禁止 90° 直角与锐角；锐角在蚀刻时易残留药水，且是阻抗突变与尖端放电点。 | 转角 |
| RT-04 | 走线尽量短、直，减少平行长度；同一层内长距离平行走线（> 10 mm）必须拉开间距或加地线隔离。 | 串扰 |
| RT-05 | 过孔尽量少，尤其高速线；必须换层时一次换到底（减少 stub），并在旁边加回流地过孔。 | 过孔 |
| RT-06 | 差分对的过孔必须成对、对称放置，两个过孔间距保持与线间距一致；避免一条线换层另一条不换。 | 差分 |
| RT-07 | 禁止在焊盘上直接走线（除非是散热/载流设计），走线从焊盘中心引出后按规则宽度走；焊盘与线连接处可加泪滴（teardrop）提高可靠性。 | 焊盘 |
| RT-08 | BGA 出线用扇出（fanout）规划：优先从最内圈开始，过孔错列排布，出线尽量短且不交叉；电源地优先用焊盘内过孔直下平面。 | 扇出 |
| RT-09 | 铺铜（copper pour）必须设置与信号线的间距（≥ 0.25 mm）并打足够缝合孔；孤岛铜（死铜）要删除，否则形成天线。 | 铺铜 |
| RT-10 | 走线避免跨越器件下方（尤其晶振、基准源、天线区域）；器件下方铺地可以，走信号不行。 | 禁布 |
| RT-11 | 长度匹配（等长）只在必要时做：同一总线内相对误差 ≤ 5 mil（0.127 mm），差分对内 ≤ 5 mil；补偿走线放在失配点附近，蛇形节距 ≥ 3 倍线宽避免自串扰。 | 等长 |
| RT-12 | 所有对外接口线（USB、网口、串口）在进入板内前先经过保护器件，且保护器件与接口之间不留分支（stub）。 | 接口 |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| 普通信号线宽 | ≥ 6 mil / 0.15 mm | 板厂常规能力可到 4 mil |
| 3W 规则 | 间距 ≥ 3 × 线宽 | 串扰抑制约 70% |
| 等长误差 | 总线内 ≤ 5 mil；差分对内 ≤ 5 mil | 更高速率按协议收紧 |
| 蛇形节距 | ≥ 3 × 线宽 | 避免相邻蛇形段自串扰 |
| 铺铜与信号间距 | ≥ 0.25 mm | 孤岛铜必须删除 |
| 转角 | 45° 或圆弧，禁止 90° | 蚀刻与阻抗双重考虑 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- 图 ESP32-C3 系列芯片四层板电源设计 中黄色高亮信号线即为 3.3 V 电源走线。主干电源走线的线宽建议至少 25 mil。模拟电源 VDD3P3 分支走线建议至少 20 mil。其他分支电源走线建议 10 mil。电源走线周围注意包地良好。 （S105、S38）
- 首先，3W 规则是指：信号线的中心间距不少于 3 倍线宽时，则可保证 70%的电场不互相干扰，称为 3W 规则。使用原因是一般信号线间距足够大时，可以减少信号线之间的串扰。当满足 2W 间距时，可保证 50%的电场不互相干扰。如果要达到 98%的电场不互相干扰，则需使用 10W 间距。 （S44）
- Trace Width: To reduce the voltage drop caused by the 320mA transmission spikes, the primary 3.3V trace should have a width of at least 20-30 mils. （S05）
- Ensure your trace width/spacing and dielectric thicknesses align with the target impedance values (e.g., 50Ω, 90Ω). （S17）
- MIPI 差分对应严格遵循差分规则走线。例如，必须保持相同的长度、相同的宽度、相同的层和固定的线距，并尽可能保持对称，差分对内线长延迟控制在 12mil 以内。 （S101、S98）
- MIPI 差分对尽量减少换层过孔，必须要换层时，不得超过 4 个过孔，并靠近信号过孔放置对称的缝合地孔，缝合地孔和信号过孔中心距不得超过 30mil。 （S101）
- SPKP/SPKN 按照差分走线并整组包地，线宽 20mil，尽量缩短走线。 （S92）
- 走线尽量在 top 层，必须要换层时，最多只能打 2 次过孔，并靠近信号过孔放置对称的缝合地孔，缝合地孔和信号过孔中心距不得超过 30mil，走线拐角尽量用弧线或者钝角，不能为直角或锐角。 （S98）
- LPDDR4/4x DQ 和 DQS 之间与 DM 和 DQS 之间等长可以不严格控制，建议控制在 600mil 以内，但确保 DQ 走线尽可能短。 （S100）
- LPDDR4/4x 的 CA/CMD 信号和 CLK 之间的等长可以不严格控制，建议控制在500mil 以内，但确保走线尽可能短。 （S100）
- MIPI 差分对走线长度必须小于 6inch。 （S101、S98）
- S/PDIF 信号建议全程包地处理，包地的走线间隔 300mil 以内必须有地过孔。 （S92）
- TI recommends keeping via stubs to less than 15 mils. （S21、S34）
- 以一个 1.6 mm 板厚的六层板实例（图 3）：常规叠层下表层 50 Ω 单端线宽约 3.9 mil、内层约 4.8 mil，改用假八层叠层后表层降到约 2.6mil、内层约 5.3mil—— 表层线宽减半 ，细间距 BGA 扇出与高密布线容易得多。 （S52）
- Ensure a 0.2mm gap between pads and adjacent traces, and a 0.5mm spacing between pads. （S05）
- For example, if your highest problem frequency is 1 GHz (wavelength = 18 cm in FR4 material ). λ/20 = 0.9 cm . Therefore, via fence spacing should be less than 9 mm . （S16）
- 于计算出的布线宽度为 6mil 的 PCB 设计，高速差分对之间至少需要 30mil 的间距。 （S35）
- 走线拐角尽量用弧线或者钝角，不能为直角或锐角。 （S101、S95）
- 射频走线在表层，走线不可有过孔，即不能跨层走线，且尽量使用 135° 角走线或是圆弧走线。 （S105、S38）
- Keep trace width consistent throughout the routing path. （S01）

### 自检问题

- [ ] 是否存在跨分割、跨参考层断开的走线？
- [ ] 时钟/复位/使能等敏感网络是否远离板边与接口？
- [ ] 是否有 90° 直角、锐角、焊盘上走线？
- [ ] 差分对是否对称、等长、等间距、过孔成对？
- [ ] 铺铜是否删除孤岛、是否打了缝合孔？
- [ ] 所有对外接口是否先过保护器件、无 stub？

## 8. 高速信号、差分对与时钟

**这一章要解决的问题**：在超过 100 MHz / 上升沿 <1 ns 的场景下保持信号完整性与时序余量。

### 核心原则

- 高速的判据不是频率而是上升沿：当走线延时 > 上升沿的 1/6 时，就必须按传输线处理（FR-4 中约 6 mil/ps，1 ns 上升沿对应约 38 mm）。
- 信号完整性的三件事：阻抗连续、参考连续、回流最短。任何一处破坏都会在眼图上体现。
- 先做约束再布线：长度、间距、参考层、过孔数在规则里定死，靠人工记忆一定会漏。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| HS-01 | 所有高速线（USB3、PCIe、HDMI、DDR、以太网、MIPI）全程保持目标阻抗，参考平面不得中断，不得跨分割。 | 阻抗 |
| HS-02 | 差分对：对内等长 ≤ 5 mil、等间距、同层走完、过孔对称；对间间距 ≥ 5 倍线宽，避免对间串扰；阻抗按协议（85/90/100 Ω）。 | 差分 |
| HS-03 | DDR 类并行总线：地址/命令/控制按组与时钟等长（一般 ±50 mil 内），数据按字节通道与 DQS 等长（±5~25 mil，依速率），并保证每组参考同一平面。 | 并行总线 |
| HS-04 | 时钟线优先走内层（夹在两个平面之间），全程包地并打缝合孔；时钟源与晶体远离板边、连接器 ≥ 10 mm。 | 时钟 |
| HS-05 | 过孔残桩（stub）长度在 > 5 Gbps 时需控制：stub < λ/10，必要时用背钻（backdrill）或盲埋孔；换层过孔尽量一次到底。 | 过孔 |
| HS-06 | 高速连接器与芯片之间的走线不得有分支（stub），测试点用焊盘内过孔或短桩（< 3 mm），否则形成反射。 | 拓扑 |
| HS-07 | AC 耦合电容（如 PCIe/SATA）放在靠近发送端一侧，焊盘与走线等宽过渡，两侧焊盘对称，避免阻抗台阶。 | AC 耦合 |
| HS-08 | 层间串扰：相邻信号层走线正交；同层长距离平行走线拉开 ≥ 3W；对时钟/差分这类强源，用双地线夹住。 | 串扰 |
| HS-09 | 终端匹配（串联/并联/Thevenin/AC）按驱动器手册放置，串联电阻靠近驱动端（≤ 10 mm），并联终端靠近接收端。 | 端接 |
| HS-10 | 用仿真或至少用阻抗/长度报告复核：SI 仿真（或 IBIS）覆盖最差网络；没有仿真条件时严格遵守参考设计与协议布线规范。 | 验证 |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| 传输线判据 | 走线延时 > 上升沿 / 6 | FR-4 约 6 mil/ps，1 ns ≈ 1.5 inch ≈ 38 mm |
| 差分对内等长 | ≤ 5 mil | > 5 Gbps 收紧到 ≤ 2~3 mil |
| 对间间距 | ≥ 5 × 线宽 | 抑制对间串扰 |
| 过孔 stub | < λ/10（> 5 Gbps 必查） | 必要时背钻 |
| 时钟与接口距离 | ≥ 10 mm | 并远离板边 |
| 测试点桩长 | < 3 mm | 否则形成反射 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- Ensure that high-speed differential signals are routed ≥ 90 mils from the edge of the reference plane. （S34、S37）
- Ensure that high-speed differential signals are routed at least 1.5 W (calculated trace-width × 1.5) away from （S34、S37）
- USB 差分对到时钟或高速周期信号的布线间距 50 Mils （S35）
- USB differential pair to any other signal trace spacing 30 Mils （S34）
- 确保将高速差分信号布置在距离参考平面边缘 ≥ 90mil 的位置。 （S35）
- 对时钟、差分、射频等敏感线，建议放宽到 5 W 以上，或干脆将该区域设为禁止铺铜（keep-out）。 （S45）
- 在 阻抗匹配 一文中我们看到 USB 差分 90 Ω 、网口/HDMI 差分 100 Ω 、射频单端 50 Ω 这些目标值由协议或芯片厂商规定。 （S57）
- USB2.0 DP/DM pair differential impedance 81 90 99 Ω （S34）
- Do not route high-speed traces under or near crystals, oscillators, clock signal generators, switching power （S21、S34）
- USB 差分走线尽可能减少打孔换层，从而可以更好的做到阻抗的控制，避免信号的反射。如果必须打孔，请在每次打孔换层的地方加一对地孔回流。 （S105、S39）
- This practice matters for high-speed PCBs because it prevents mismatch between a trace’s impedance and the rest of the signal path to avoid signal reflections, distortions, data errors, and signal integrity complications. （S07）
- Flex boards are typically used in high-frequency applications such as RF communication, telecommunication, computing using signal frequencies above 100MHz, high-speed signal processing, and high-quality analog video such as DDR , HDMI, Gigabit Ethernet, etc. （S17）
- To improve flexibility, the customer later simplified the design to a two-layer flex. Although this reduced mechanical stiffness, it introduced significant routing constraints. Routing high-speed differential pairs, power, and control signals through only two flex layers resulted in closely space… （S18）
- Do not place stubs on the high-speed USB signals because they may cause signal reflections. （S36）
- 对于高速 PCB，建议优先考虑信号完整性和回流路径，再将相邻层正交布线作为辅助优化手段。 （S60）
- 注意高速信号： 对于USB、DDR、高速差分信号以及射频线路，不建议不加区分地批量增加泪滴，应评估局部阻抗变化。 （S69）
- 差分信号内不能有其余走线，若有匹配电阻或上拉电阻，也应该对称摆放。一般差分线间距较小，在电阻的选择上一般不大于0603，否则器件本身尺寸就会导致差分线耦合效果差，影响信号完整性。 （S50）
- Ensure that anti-pad diameter for vias on any high-speed signal are as large as possible (30 mils provides （S34）
- Stripline routing is recommended for all high-speed SerDes signals in the design. （S37）
- PCIe Differential Impedance 72.5 85 97.5 Ω （S37）

### 自检问题

- [ ] 高速网络是否都在规则集里设置了阻抗与长度约束？
- [ ] 是否有跨分割、参考层切换未加回流孔？
- [ ] 差分对是否对称、等长，过孔是否成对？
- [ ] 时钟线是否包地、远离板边与接口？
- [ ] 高速链路上是否有无用的 stub、测试点、分支？
- [ ] 长度/阻抗报告是否已生成并复核？

## 9. 模拟、ADC 与低噪声设计

**这一章要解决的问题**：把 µV 级信号从数字噪声里救出来：分区、隔离、星点、屏蔽。

### 核心原则

- 模拟电路的敌人是噪声的「入侵路径」：电源、地、空间耦合三条，都要堵。
- µV 级信号要靠「缩短路径 + 提高共模抑制」，而不是靠后期软件滤波。
- ADC 的精度上限在布局阶段就决定了：参考源、输入走线、地回流三处决定有效位数。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| AN-01 | 模拟输入走线尽量短（≤ 10 mm）、对称、远离数字总线与时钟 ≥ 5 mm；差分输入按差分规则等长等距。 | 输入 |
| AN-02 | ADC 参考电压引脚紧邻放置基准源与去耦（0.1 µF + 1~10 µF），参考走线单独加宽（≥ 0.5 mm）并远离数字线。 | 基准 |
| AN-03 | 模拟地与数字地采用「分区不分割 + 单点桥接（0 Ω 或磁珠）」；桥接点放在 ADC 下方或电源入口处，宽度 ≥ 3 mm。 | 地 |
| AN-04 | 高阻抗节点（> 1 MΩ）用过孔时要小心漏电与污染：加保护环（guard ring）并接到同电位低阻点，表面做清洁度要求。 | 高阻 |
| AN-05 | 小信号回流不共享大电流地：功率地回路与信号地分开布局，仅在电源入口汇合（星形接地）。 | 星形 |
| AN-06 | 传感器/前端远离 DC-DC、电机驱动、继电器等干扰源 ≥ 20 mm，必要时加屏蔽罩并多点接地。 | 屏蔽 |
| AN-07 | 低噪声 LDO 的输出电容按手册取值，输入端加 RC/磁珠滤波；禁止用开关电源直供高精度模拟前端。 | 供电 |
| AN-08 | 热电偶、应变片等微弱信号用 Kelvin（四线）连接，走线成对并互相贴紧，减小环路面积。 | 测量 |
| AN-09 | ADC 前端加 RC 抗混叠/缓冲：低速（< 1 MSPS）用 R 10~100 Ω + C 1~10 nF 紧贴输入脚；高速 ADC 用差分放大器驱动，反馈网络对称布局、两条反馈走线等长。 | 前端 |
| AN-10 | 多通道 ADC 共用同一基准源与同一采样时钟，并按镜像对称布局，避免通道间增益/相位不一致；采样时钟走线包地，禁止与模拟输入并行。 | 一致性 |
| AN-11 | 数字隔离器/隔离放大器跨接在分割地之间时，隔离栅下方所有层挖空（爬电与间隙按工作电压取：250 V 以内 ≥ 8 mm），只保留隔离器件本体与桥接点。 | 隔离 |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| 模拟走线长度 | ≤ 10 mm 为佳 | 越短引入噪声越少 |
| 与数字线距离 | ≥ 5 mm | 时钟/总线尤其要避让 |
| 地桥接宽度 | ≥ 3 mm | 单点桥接的阻抗要低 |
| 敏感区与干扰源 | ≥ 20 mm | DC-DC、继电器、电机驱动 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- 对于高精度ADC设计，不能仅靠把模拟信号线拉远就保证采样精度，还需要综合考虑参考电压、供电噪声、采样电容驱动能力和整体布局。 （S62）
- Separate analog and digital components to avoid signal interference. （S19）

### 自检问题

- [ ] 模拟输入是否短、对称、远离数字噪声源？
- [ ] 基准源与去耦是否紧邻 ADC 参考脚？
- [ ] AGND/DGND 是否分区不分割、单点桥接？
- [ ] 高阻节点是否加保护环？
- [ ] 模拟前端是否有独立低噪供电？

## 10. EMC、ESD 与防护

**这一章要解决的问题**：让板子能过认证、能扛静电与浪涌，而不是靠后期加屏蔽罩抢救。

### 核心原则

- EMC 是设计出来的，不是测出来的：辐射靠「小环路 + 好回流」，抗扰靠「先泄放再滤波」。
- 所有电缆都是天线：接口处的地、屏蔽、滤波决定了整机的辐射与抗扰水平。
- 防护器件的效果取决于它与被保护线路的连接质量，位置错了等于没装。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| EM-01 | 接口保护链顺序：连接器 → TVS（先泄放）→ 共模电感/磁珠 → RC/LC 滤波 → 芯片；TVS 地端用短粗线（≥ 1 mm）直接到地平面，禁止串联过孔长路径。 | 防护 |
| EM-02 | 被保护信号在 TVS 之前不得分支，TVS 到连接器距离 ≤ 10 mm；TVS 与被保护线之间不留 stub。 | 防护 |
| EM-03 | 所有对外电缆接口的地针必须密集（≥ 每 5 mm 一个）接到地平面上，屏蔽层 360° 搭接，不用单根「猪尾巴」接地。 | 屏蔽 |
| EM-04 | 时钟、晶振、复位、开关电源节点远离板边与连接器（≥ 10 mm），并在其周围用地包围 + 缝合孔。 | 布局 |
| EM-05 | DC-DC 的开关节点铜箔面积最小化，输入回路紧凑；必要时加 RC snubber 或磁珠抑制振铃。 | 开关电源 |
| EM-06 | 板边与屏蔽罩边框打缝合孔，间距 ≤ λ/20（实践 5~10 mm），保证缝隙不成为缝隙天线。 | 缝合 |
| EM-07 | 共模辐射主要来自电缆：在接口处加共模扼流圈，并保证进出线成对、不分开走。 | 共模 |
| EM-08 | 静电放电（ESD）路径设计：让放电电流有明确的低阻抗泄放通道（机壳地/保护地），不经过芯片与信号地。 | ESD |
| EM-09 | 高压/市电区域按安规要求留爬电距离与电气间隙，并在 PCB 上开槽或加隔离带；具体数值按 IPC-2221 表 6-1 与 IEC 62368 核对，且必须留裕量。 | 安规 |
| EM-10 | 同一功能的信号与回线（如 RS485 A/B、CAN H/L）必须成对紧邻走线，减小环路面积；不与其他信号混排。 | 差分接口 |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| TVS 到连接器 | ≤ 10 mm | 越近泄放路径越短 |
| 缝合孔间距 | ≤ λ/20（5~10 mm） | 屏蔽缝与板边通用 |
| 时钟距板边 | ≥ 10 mm | 板边是辐射最强的位置 |
| 接口地针 | ≥ 每 5 mm 一个 | 保证低阻抗回流 |
| 爬电/间隙 | 按 IPC-2221 表 6-1 + 安规标准，留 20% 裕量 | 市电区域通常 ≥ 2.5 mm 起 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- 耳机座/麦克风的 TVS 保护二级管应尽量靠近连接座放置，信号拓扑为：耳机座/麦克风--->TVS--->CPU；出现 ESD 现象时，ESD 电流必须先经过 TVS器件衰减；TVS 器件走线上不要有残桩(Stub)TVS 的地管脚建议尽量增加地过孔，至少保证 2 个 0.4*0.2mm 的过孔，加强静电泄放能力。 （S92）
- When choosing ESD/EMI components, TI recommends selecting devices that permit flow-through routing of the （S21、S34）
- Component-to-annular ring and component-to-hole clearances should be 7 mil and 8 mil, respectively （S19）
- Electrical Performance: Stiffeners should not interfere with the electrical characteristics of the PCB, such as signal integrity or EMI shielding. （S05）
- Safety of the circuit board: If the circuit board must handle high voltage or high current, a thicker PCB is recommended to ensure safe operation and adequate clearance/creepage distances. （S05）
- Clearance to Castellated Pads : The distance between the edge of the nearest stamp hole and the edge of any castellated pad must be ≥ 1.0 mm to prevent stress-induced cracks on the plated barrel during manual board separation. （S05）
- 板边的地过孔形成屏蔽，抑制电磁辐射的散射，有效减少电磁干扰（EMI），保证PCB的电磁兼容性。 （S53）
- HDMI 的 TVS 管应尽量靠近连接座放置，信号拓扑为：HDMI 座--->TVS--->CPU；出现 ESD 现象时，ESD 电流必须先经过 TVS 器件衰减；TVS 器件走线上不要有残桩(Stub)。 （S98）
- Keep any unprotected traces away from protected traces to minimize EMI coupling. （S21、S34）
- TVS 的地管脚建议尽量增加地过孔，至少保证 2 个过孔，加强静电泄放能力。 （S98）
- 1 Signals Below 50 kHz Are Not EMI Concerns 2. . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . （S14）
- 必须在 GND 覆铜和高压信号之间保持高压爬电距离及间隙。 （S108）
- Install EMI filters at all entry/exit points of power inputs, I/O connectors, and communication ports. Filtering before signals reach cables ensures internal noise doesn’t escape and external noise doesn’t enter. Cables without filtering become efficient antennas for high-frequency noise. （S16）
- USB2.0 DP or DM pair common mode impedance 40.5 45 49.5 Ω （S34）
- Shield all cables penetrating the enclosure. Every cable passing through a conductive enclosure must either be shielded or have its signals filtered at the entry point. Unprotected cables will conduct noise in or out, defeating the shield. （S16）
- Each material should be selected based on shielding performance, influence on mechanical bend capabilities, and suitability for controlled impedance designs. （S16）
- The emitter, base and collector must connect to their intended PCB pads. （S10）
- Daniel Beeker of NXP Semiconductors shared his insights about the techniques to avoid EMI in PCBs at PCB West 2022. （S16）
- To achieve electromagnetic compatibility (EMC) on the first attempt, you must understand how electromagnetic fields are generated, contained, and coupled on a board. （S16）
- Surface mount components are recommended here as well for the same reasons discussed for the filter （S33）

### 自检问题

- [ ] 接口保护顺序是否为 连接器→TVS→滤波→芯片？
- [ ] TVS 是否紧邻连接器、地端是否短而粗？
- [ ] 板边/屏蔽框是否打了缝合孔？
- [ ] 时钟与开关节点是否远离板边与接口？
- [ ] 高压区域爬电距离是否核对过安规标准？
- [ ] 所有对外电缆是否成对进出、屏蔽 360° 搭接？

## 11. 散热、大电流与功率回路

**这一章要解决的问题**：把热量从结传到环境，把大电流从源头送到负载，且不烧、不热、不抖。

### 核心原则

- 热从结到环境只有三条路：铜箔、过孔、结构件；三条都要给足。
- 功率回路既要「短」又要「够宽」：短降辐射，宽降损耗与温升。
- 热设计要在布局阶段决定，后期加风扇往往来不及。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| TH-01 | 功率器件下方做散热焊盘并打散热过孔阵列（Ø0.3 mm，间距 1.0~1.2 mm，覆盖焊盘 60%~80%），过孔另一端连到大面积地/电源铜箔。 | 散热 |
| TH-02 | 散热铜箔面积按功耗估算：1 W 功耗在自然对流下约需 10~20 cm² 双面铜箔，加过孔阵列可显著降低热阻。 | 铜箔 |
| TH-03 | 热焊盘的焊接连接方式按工艺选：需要手工焊/返修的用 4 条辐条（thermal relief，辐条宽 ≥ 0.4 mm），功率焊盘用全连接以利导热。 | 焊接 |
| TH-04 | 大电流路径按 IPC-2152 计算：1 oz 铜、10 °C 温升时外层 1 mm ≈ 2 A；电流 > 5 A 时用 2 oz 铜、多并联过孔或铜条。 | 载流 |
| TH-05 | DC-DC 功率回路（输入电容—开关管—电感—输出电容—地）面积最小，且与敏感电路物理隔离；反馈与采样走线 Kelvin 连接并远离电感磁场。 | 功率回路 |
| TH-06 | 电感、变压器下方禁止走信号线（磁场耦合），该区域只放地铜或开窗；必要时加铜屏蔽。 | 磁场 |
| TH-07 | 温度敏感器件（晶振、基准源、电解电容、传感器）远离热源 ≥ 10 mm，并避免放在功率器件正上方或回流风的下游。 | 热敏 |
| TH-08 | 需要散热器/导热垫的位置，在 PCB 上标注禁布区与螺孔，并按结构件实际尺寸核对（别让散热器压到相邻器件）。 | 结构 |
| TH-09 | 功率器件到板边的距离留 ≥ 3 mm，便于加散热片与固定；大功率板考虑铜基板/铝基板或金属芯 PCB。 | 结构 |
| TH-10 | 结温预算按 Tj = Ta + P × (Rθjc + Rθcs + Rθsa) 逐项累加，最坏环境温度再留 20% 余量；Rθ 取器件手册与导热垫实测值，不套用「大概 50 °C/W」。 | 预算 |
| TH-11 | 发热器件之间留 ≥ 5 mm，或在器件之间开贯穿所有铜层的散热槽（宽 ≥ 1 mm）做热隔离；需要均温的并联器件则共用同一块铜面。 | 布局 |
| TH-12 | 温度传感器/热敏电阻贴在被测器件散热焊盘 5 mm 以内，并用独立细走线引出、周围挖地铜，避免测到的是铜箔温度而不是器件温度。 | 测温 |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| 散热过孔 | Ø0.3 mm / 间距 1.0~1.2 mm | 覆盖焊盘 60%~80% 面积 |
| 载流（1 oz，10 °C） | 外层 1 mm ≈ 2 A | IPC-2152，留 30% 余量 |
| 辐条宽度 | ≥ 0.4 mm × 4 条 | 手工焊返修场景 |
| 散热铜箔 | 1 W ≈ 10~20 cm²（自然对流） | 强制风冷可减小 |
| 热敏件与热源 | ≥ 10 mm | 并避开回风下游 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- 如图 ESP32-C3 系列芯片四层板电源设计 所示，如需在模组背面添加散热焊盘 EPAD，建议采用多宫格设计，间隙处盖防焊油墨，地孔打在间隙处。这样可以有效改善模组 EPAD 焊接至底板时的漏锡问题。 （S105、S38）
- 上图中属性为 VDD33 的走线即为 3.3 V 电源走线。与四层板设计不同的是，电源走线需尽可能走在顶层。故需要将芯片中间的散热焊盘缩小，电源走在四周信号管脚与散热焊盘之间，只在不得不换层的位置，打孔至底层穿一段走线。 （S105、S38）
- Thermal vias, 0.3 mm diameter, 1.5 mm pitch （S31）
- Recommendations and guidelines for thermal vias follow. （S31）
- GND铺铜的尺寸应该足够覆盖整个电路板，并且尽可能均匀分布电流负载，使得PCB的散热分布均匀。 （S48）
- Via transitions: size and distribute vias for current and temperature rise; one convenient via should not become the output path’s limiting element. （S10）
- Thicker PCBs (above 1.6 mm, typically 2.0 mm and above) provide superior rigidity, load-bearing capacity, and thermal mass. （S05）
- 数字电路中存在大量尖峰脉冲电流，因此降低地线阻抗显得更有必要，普遍认为，对于全由数字器件组成的电路，应该大面积铺地，但对于一些模拟电路，铺铜所形成的地线环路，反而会引起电磁耦合干扰得不偿失。 （S48）
- 电源/地通孔配置 ：功率平面和地平面的Via尽量靠近，以形成低电感连接；考虑多Via并联分担电流路径。 （S56）
- 第 2 章强调：信号电流必须形成闭合环路，返回电流会沿着地平面、紧贴信号走向流动，以最小化环路面积。 （S73）
- If the device overheats, engineering may need to reduce operating current, improve the thermal design or select another component. （S10）
- 确保过孔连接到适合散热的铜平面。 （S70）
- ‌ 当载流较大，需要多个过孔才能满足载流时，通常使用大面积填充区域包围，简单便捷，需注意填充区域不可过小甚至适当过大，保证过孔处铜皮也满足载流需求。 （S82）
- It’s recommended to add copper reinforcement around the pad and connect pad corners to the copper area, and offset pads on opposite sides for better adhesion. （S05）

### 自检问题

- [ ] 功率器件是否打了散热过孔阵列并连到大铜面？
- [ ] 大电流路径是否按 IPC-2152 算过（线宽/铜厚/过孔数）？
- [ ] 功率回路是否紧凑、是否远离敏感电路？
- [ ] 电感下方是否走了信号线？
- [ ] 散热器/导热垫的禁布区是否与结构件核对？

## 12. 可制造性、测试与装配（DFM/DFT）

**这一章要解决的问题**：让板厂能做得出来、贴片厂能贴得准、测试能测得到、返修能修得动。

### 核心原则

- 设计要向下兼容板厂的最低能力，而不是用「理论可行」的尺寸挑战工艺。
- 测试点、基准点、工艺边在画第一根线之前就要规划，后期加会挤掉布线空间。
- 交付物是一套「可生产」的文件，不是一张漂亮的三维图。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| DF-01 | 所有焊盘/走线/丝印遵守板厂工艺能力：常规最小线宽线距 4/4 mil（0.1 mm）、最小钻孔 0.2 mm、最小环宽 0.15 mm；更细必须提前确认并加价。 | 工艺 |
| DF-02 | 每个网络至少留 1 个测试点（直径 ≥ 1 mm，间距 ≥ 2.54 mm 便于探针），关键电源/地各多留几个；测试点不得被器件遮挡。 | 测试 |
| DF-03 | 基准点（fiducial）：拼板与单板各 ≥ 3 个，铜盘 Ø1 mm、开窗 Ø2 mm、周围 2 mm 无器件无铜（除铜盘）。 | 基准点 |
| DF-04 | 拼板工艺边 ≥ 3~5 mm，V-cut 残留厚度 0.3~0.4 mm；邮票孔孔径 0.5 mm、孔间距 0.8~1.0 mm，连接筋宽 ≥ 3 mm。 | 拼板 |
| DF-05 | 丝印只放在阻焊上，不压焊盘与测试点；丝印线宽 ≥ 0.15 mm、字高 ≥ 0.8 mm，位号方向统一（左→右、下→上）。 | 丝印 |
| DF-06 | 元件间距满足贴片与返修要求：0402 间距 ≥ 0.3 mm、0603 ≥ 0.4 mm、IC 与周边 ≥ 0.5 mm；高器件不遮挡低器件的焊接。 | 装配 |
| DF-07 | 拼板方向与贴片机进板方向一致，阴阳拼板注意二次过炉的器件重量；双面贴片时底面重器件需点胶或支撑。 | 装配 |
| DF-08 | 阻焊开窗、塞孔、盘中孔（VIP）要求写进制板说明：BGA 下过孔建议塞孔（树脂/阻焊塞）避免漏锡。 | 过孔 |
| DF-09 | Gerber 出图包含：各层铜、阻焊、丝印、钻孔（含孔表）、外形（含拼板）、阻抗测试条要求；附 README 说明叠层与工艺。 | 出图 |
| DF-10 | 出图后用 Gerber 查看器逐层复核：是否有孤立铜、缺线、丝印压盘、钻孔偏移、外形与拼板错位。 | 复核 |
| DF-11 | BOM 与装配图同版本发布：位号、型号、封装、极性方向标注齐全；替代料提前标注。 | BOM |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| 常规最小线宽/线距 | 4/4 mil（0.1 mm） | 更细需确认，成本上升 |
| 最小机械钻孔 | 0.2 mm | 0.15 mm 需激光/特殊工艺 |
| 最小环宽 | ≥ 0.15 mm（设计）/ 0.05 mm（IPC 底线） | 对位公差要留裕量 |
| 测试点 | Ø ≥ 1 mm，间距 ≥ 2.54 mm | 探针床夹具通用 |
| 基准点 | 铜 Ø1 mm / 开窗 Ø2 mm / 净空 2 mm | 每面 ≥ 3 个 |
| 工艺边 | ≥ 3~5 mm | V-cut 残留 0.3~0.4 mm |
| 元件间距 | 0402 ≥ 0.3 mm；IC ≥ 0.5 mm | 贴片与返修空间 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- Applying the recommended laser-via aspect ratio of 0.8:1 , the resulting drill diameter is: 4.42 / 0.75 ≈ 5.89 mil, which is less than 6 mil. （S01）
- Buyers should align the BOM, Gerber data, assembly drawings, approved component list and test requirements before releasing the manufacturing package. （S10）
- Incorporate test points facilitating testing during manufacturing or troubleshooting. Avoid test points directly under BGA components and leave a 5.08 mm (200 mil) gap around BGAs. This ensures a safe distance to accommodate testing requirements and minimizes the risk of mechanical stress on the … （S17）
- For the larger boards with dimensions greater than 400 mm, place local fiducials concerning the fine-pitch components, which must be visible after the component has been mounted. （S19）
- Method Two : If you include information about colored silkscreen in the Gerber layer, each individual color must have its own layer. （S04）
- For laser-drilled vias, the recommended aspect ratio is 0.8:1 . （S01）
- Drill File and Gerber Verification: Include the corresponding drill information for every castellated hole and ensure that the drill data, copper layers, solder mask layers, and board outline are aligned. Before submission, review the Gerber files and drill data together to confirm that the inten… （S05）
- Durability: The silkscreen must be resistant to wear and tear during the assembly and operation of the PCB. （S05）
- Assembly inspection should include polarity, seating height, solder coverage, lifted pads, and latch engagement. （S10）
- Keep vulnerable placements away from depanelization stress zones and unsupported board edges, and control rework heating. （S10）
- Estimate the minimum distance between a test point and the component by the formula: L = (0.29 x Height) + 0.7 (in mm) E.g. For height H= 4 mm, L= (0.29 x 4)+ 0.7 = 1.86 mm （S19）
- Mid-range thin PCBs (0.8–1.6 mm) offer the best overall balance between mechanical strength, weight, cost, and manufacturability. （S05）
- To ensure precise probe alignment during testing, place fiducials accurately on the PCB. （S19）
- Avoid designing microvias with an aspect ratio above 0.8:1 , which can make plating less uniform and increase reliability risks. （S01）
- If you later decrease the dielectric thickness to 4 mil without increasing the microvia diameter, the aspect ratio becomes 1:1 , reducing the manufacturing margin. （S01）
- 标准工艺边设计：宽度5-8mm，工艺边上设有Mark点，覆铜处理，无器件伸出 （S104）
- Implement a minimum of 4 mil solder dam to prevent pad encroachment. （S19）
- Verify components listed in the BOM are readily available and have reasonable lead times to avoid production delays. （S19）
- Ensure reference designators are clear on the silkscreen layer. （S19）

### 自检问题

- [ ] 最小线宽/线距/孔径是否在板厂能力内？
- [ ] 每个网络是否有测试点、是否被遮挡？
- [ ] 基准点数量与净空是否满足？
- [ ] 丝印是否压焊盘、字高是否够？
- [ ] 拼板工艺边、V-cut、邮票孔是否符合厂规？
- [ ] Gerber/BOM/装配图是否同版本、是否逐层复核？

## 13. 射频与天线

**这一章要解决的问题**：让 50Ω 从芯片一路到天线都不被破坏：连续参考、干净地、别乱割。

### 核心原则

- 射频的命门是「参考地」：50 Ω 不是线宽算出来的，是线宽+介质+地共同决定的。
- 天线净空区是神圣的：任何铜、丝印、器件、外壳金属进入净空都会破坏谐振与效率。
- 射频路径上不允许有 stub、不允许换参考层、不允许多余过孔。

### 基线规则

| 编号 | 规则（可直接执行） | 类别 |
| --- | --- | --- |
| RF-01 | 射频走线用共面波导（CPWG）或微带线，两侧地铜与线间距按阻抗计算（通常 0.2~0.3 mm），沿线每隔 ≤ λ/20 打地缝合孔（2.4 GHz 约 3~5 mm）。 | 走线 |
| RF-02 | 射频路径全程同一参考层，禁止换层；必须换层时用成对地过孔伴随，且避免 stub。 | 参考 |
| RF-03 | 天线净空区（keepout）内无铜、无丝印、无器件、无过孔；净空尺寸按天线厂商参考设计，外壳塑料介电常数也要计入。 | 天线 |
| RF-04 | 匹配网络（π/T 型）紧邻天线馈点或芯片端口，元件用高 Q 值、小封装（0402），接地过孔 ≥ 2 个/焊盘，走线 ≤ 2 mm。 | 匹配 |
| RF-05 | 射频地与数字地分开布局，仅在馈点/芯片地附近单点连接；射频区域下方地平面完整，不切割。 | 地 |
| RF-06 | 天线远离电池、金属结构、屏、摄像头 ≥ 10 mm，并避开人手握持区。 | 布局 |
| RF-07 | 射频线不跨越任何分割、不平行于时钟/电源长距离走线；与数字线保持 ≥ 3W 或加地屏蔽。 | 隔离 |
| RF-08 | 量产前用矢量网络分析仪测 S11（目标 ≤ -10 dB 在带宽内），并留匹配元件位置做调试余量。 | 验证 |

### 量化参考

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| 缝合孔间距（射频） | ≤ λ/20（2.4 GHz ≈ 6 mm，实践 3~5 mm） | 沿线与地铜边缘 |
| 匹配元件走线 | ≤ 2 mm | 越短寄生越小 |
| S11 目标 | ≤ -10 dB（工作带内） | 留调试余量 |
| 天线净空 | 按厂商参考设计，通常 ≥ 5~10 mm | 净空区内禁铜禁器件 |

### 抓取到的行业实践（原文摘录）

> 来自公开技术文章的经验陈述，保留原文以避免二次转述失真；括号内为来源编号，见附录 B。

- 解决方法： 请确保天线远离晶振，且射频走线附近不要走高频信号，具体可参考章节 射频 。 （S105、S38）
- 如果天线无法伸出板边，馈点还是尽量靠近板边放置，然后请切割掉天线两边和下面的底板，以尽可能地减少底板板材对 PCB 天线的影响，给 PCB 天线一个足够大的净空区域。 （S105、S38）
- 射频天线阻抗要求：单端50欧姆，走线周围要有良好的接地平面，尽可能保证射频信号区域内净空无其他干扰。 （S58）
- The designation matters: 2N2222, 2N2222A, PN2222A and surface-mount relatives must not be treated as one universal component specification. （S10）
- Keep-Out: If the module is fully on the board, you must remove all copper (GND, Power, Signals) on all layers directly underneath the antenna area for at least 15mm. （S05）
- RF & Microwave Design Guide 8 Chapters - 44 Pages - 60 Minute Read What's Inside: Basics of RF and microwave board design Choosing RF materials Trace, grounding, via, and stack-up design Component selection and placement Testing and isolation requirements to avoid interference Download Now （S18）
- Provide a list of components whose height is over 17 mm to avoid interference with probes. （S19）
- Therefore, the impedance traces in the flex layers need to change from microstrip (in the flex area) to stripline once they enter the rigid section. （S17）
- This change ensured smooth fabrication, improved mechanical stability, and ultimately resulted in a manufacturable PCB without compromising performance. （S01）
- Note: Make sure that your PCB manufacturer is capable to provide you the very necessary, very stringent documentation such as MIL-PRF-55110, MIL-PRF-31032, and MIL-PRF-50884. （S01）
- Manufacturing of professional-quality IoT hardware with high reliability can be achieved by using JLCPCB's automated assembly through focusing on the mechanical integration - particularly antenna keep-outs and castellated pad soldering. （S05）
- 避免出现孤岛/游离/悬空铜，如果铺铜区域未连接到电源、信号或地，出现孤岛铜，会形成天线效应，引入干扰信号。 （S48）

### 自检问题

- [ ] 射频线是否全程 50 Ω、参考层连续、无换层？
- [ ] 地缝合孔是否沿射频线打足？
- [ ] 天线净空区是否真的干净（含丝印与内层铜）？
- [ ] 匹配网络是否紧邻端口、地过孔是否够？

## 附录 A · 九阶段检查清单

每一项逐条判定，输出格式：序号 + 结论（通过/不通过/不适用）+ 依据 + 修改建议。

### 阶段 1 · 设计输入

1. [ ] 功能框图、接口清单、电源树是否齐全，每路电源的电压/电流/纹波要求是否明确？
2. [ ] 机械约束（外形、安装孔、限高、连接器位置）是否已拿到 2D/3D 图？
3. [ ] 工作环境（温度、湿度、振动、认证）是否已确认？
4. [ ] 板厂工艺能力（层数、最小线宽线距、最小孔径、阻抗能力、表面处理）是否已确认？
5. [ ] 成本与批量是否影响层数、板材、工艺选择？

### 阶段 2 · 原理图

1. [ ] 每个器件的封装是否已指定且与实物一致？
2. [ ] 电源树是否逐级核算过电流与压降？
3. [ ] 所有对外接口是否有 ESD/浪涌/滤波保护？
4. [ ] 时钟、复位、使能、调试口是否有明确网络名与约束标签？
5. [ ] ERC 是否清零？未使用引脚是否已按手册处理（接地/上拉/悬空）？
6. [ ] 是否有测试点与调试接口（SWD/JTAG/UART）预留？

### 阶段 3 · 叠层与规则

1. [ ] 叠层是否已按信号层-参考层配对规划，每个信号层都有完整参考？
2. [ ] 阻抗目标线宽是否已用板厂叠层参数计算？
3. [ ] 设计规则（线宽、间距、过孔、阻焊、丝印、差分、等长）是否已配置并分类到网络类？
4. [ ] 禁布区（天线、散热器、安装孔、板边）是否已定义？

### 阶段 4 · 布局

1. [ ] 连接器是否沿板边集中、方向一致，保护器件是否紧邻？
2. [ ] 晶振、基准源、模拟前端是否远离 DC-DC、时钟、接口？
3. [ ] 去耦电容是否在芯片同侧、≤ 3 mm？
4. [ ] 发热器件是否分散、是否靠近散热结构？
5. [ ] 重型器件是否靠近安装孔，courtyard 是否干涉？
6. [ ] 主要总线通道是否预留足够宽度，是否有明显交叉？

### 阶段 5 · 布线

1. [ ] 关键信号（时钟、差分、总线、复位）是否优先布完并满足约束？
2. [ ] 是否存在跨分割、参考层中断、无回流孔的换层？
3. [ ] 是否有 90° 直角、锐角、焊盘上走线、孤立铜？
4. [ ] 差分对是否对称、等长、等间距、过孔成对？
5. [ ] 电源路径是否按载流计算过线宽/铜厚/过孔数？
6. [ ] 所有对外接口是否先过保护器件且无 stub？

### 阶段 6 · 电源与地

1. [ ] 每个电源引脚是否都有就近去耦，地过孔直连平面？
2. [ ] 电源平面是否有细颈、是否被分割线切断回流？
3. [ ] 地平面是否完整连续，板边与屏蔽框是否打缝合孔？
4. [ ] 模拟地与数字地是否分区不分割、单点桥接？
5. [ ] DC-DC 回路是否紧凑，反馈是否 Kelvin 取样？

### 阶段 7 · 高速与 SI 复核

1. [ ] 高速网络阻抗、长度、间距约束是否全部满足（跑约束报告）？
2. [ ] 过孔 stub 是否在可接受范围，> 5 Gbps 是否评估背钻？
3. [ ] 差分对间间距是否 ≥ 5W，对间是否串扰风险？
4. [ ] AC 耦合电容、终端匹配位置是否正确？
5. [ ] 是否需要 SI 仿真，最差网络是否已仿？

### 阶段 8 · DFM/DFT

1. [ ] 最小线宽/线距/孔径/环宽是否在板厂能力内？
2. [ ] 每个网络是否有测试点，是否被遮挡？
3. [ ] 基准点、工艺边、V-cut/邮票孔是否符合厂规？
4. [ ] 丝印是否压盘、字高是否够、位号是否齐全？
5. [ ] 拼板方向与贴片工艺是否匹配，阴阳板是否评估过炉风险？

### 阶段 9 · 出图与交付

1. [ ] Gerber 是否包含全部层、钻孔表、外形与拼板？
2. [ ] 是否附叠层表、阻抗要求、工艺说明（表面处理、塞孔、阻焊颜色）？
3. [ ] Gerber 查看器逐层复核是否通过（缺线、孤立铜、错位）？
4. [ ] BOM、装配图、坐标文件是否同版本？
5. [ ] 是否留档：版本号、变更记录、评审记录？

## 附录 B · 来源清单

| 编号 | 来源 | 正文字数 | 链接 |
| --- | --- | --- | --- |
| S16 | ProtoExpress（EMI/EMC 分类） | 72634 | https://www.protoexpress.com/blog/category/design-guidelines/emi-and-emc/ |
| S17 | ProtoExpress（叠层分类） | 74613 | https://www.protoexpress.com/blog/category/design-guidelines/stack-up/ |
| S18 | ProtoExpress（信号完整性分类） | 84812 | https://www.protoexpress.com/blog/category/design-guidelines/signal-integrity/ |
| S19 | ProtoExpress（装配分类） | 50738 | https://www.protoexpress.com/blog/category/design-guidelines/pcb-assembly/ |
| S21 | TI 应用笔记：SLLA414 | 35388 | https://www.ti.com/lit/an/slla414/slla414.pdf |
| S22 | TI 应用笔记：SLLA327 | 20227 | https://www.ti.com/lit/an/slla327/slla327.pdf |
| S23 | 21ic 电子工程网 | 6570 | https://www.21ic.com/ |
| S24 | 华秋 PCB | 4428 | https://www.hqpcb.com/ |
| S01 | ProtoExpress / Sierra Circuits（PCB 设计分类） | 121992 | https://www.protoexpress.com/blog/category/pcb-design/ |
| S04 | PCBWay 博客 | 12152 | https://www.pcbway.com/blog/ |
| S05 | JLCPCB 博客 | 196445 | https://www.jlcpcb.com/blog |
| S07 | MCL 印刷电路博客 | 41862 | https://www.mclpcb.com/blog/ |
| S09 | RayPCB PCB 设计指南 | 17898 | https://www.raypcb.com/pcb-design-guidelines/ |
| S10 | Andwin 电路博客 | 70510 | https://www.andwinpcb.com/blog/ |
| S11 | PCBbuy 技术新闻 | 18103 | https://www.pcbbuy.com/news/ |
| S14 | TI 应用笔记：降低 EMI 的 PCB 设计指南（SZZA009） | 56573 | https://www.ti.com/lit/an/szza009/szza009.pdf |
| S15 | TI 应用笔记：高速接口布局与阻抗匹配（SLLA311） | 24348 | https://www.ti.com/lit/an/slla311/slla311.pdf |
| S28 | ADI 应用笔记 AN-1142：高速 ADC 的 PCB 布局技巧 | 13504 | https://www.analog.com/media/en/technical-documentation/application-notes/AN-1142.pdf |
| S29 | TI 应用笔记 SLVA462：电源与 LDO 的 PCB 布局（散热与噪声） | 14189 | https://www.ti.com/lit/an/slva462/slva462.pdf |
| S30 | TI 应用笔记 SLYT614：热设计常见误区 | 19902 | https://www.ti.com/lit/an/slyt614/slyt614.pdf |
| S31 | TI 应用笔记 SLMA002：PowerPAD 散热增强封装布局 | 64504 | https://www.ti.com/lit/an/slma002/slma002.pdf |
| S32 | TI 应用笔记 SBOA271：放大器与 ADC 的模拟布局 | 5492 | https://www.ti.com/lit/an/sboa271/sboa271.pdf |
| S33 | TI 应用笔记 AN-1149：开关电源布局指南（SNVA021C） | 13194 | https://www.ti.com.cn/cn/lit/an/snva021c/snva021c.pdf |
| S34 | TI 应用笔记 SPRAAR7G：高速接口布局指南（英文） | 43525 | https://www.ti.com/lit/an/spraar7g/spraar7g.pdf |
| S35 | TI 应用笔记 ZHCA059J：高速接口布局指南（中文） | 23495 | https://www.ti.com.cn/cn/lit/an/zhca059j/zhca059j.pdf |
| S36 | TI 应用报告 SPRAbt8：AM335x/AM43xx USB 布局指南 | 20766 | https://www.ti.com.cn/cn/lit/pdf/sprabt8 |
| S37 | TI 应用笔记 SPRACP4A：Jacinto7 高速接口设计指南 | 68395 | https://www.ti.com.cn/lit/an/spracp4a/spracp4a.pdf |
| S38 | Espressif ESP32 硬件设计指南 · PCB 版图布局（中文） | 5484 | https://docs.espressif.com/projects/esp-hardware-design-guidelines/zh_CN/latest/esp32/pcb-layout-design.html |
| S39 | Espressif ESP32-S3 硬件设计指南 · PCB 版图布局（中文） | 6068 | https://docs.espressif.com/projects/esp-hardware-design-guidelines/zh_CN/latest/esp32s3/pcb-layout-design.html |
| S40 | TI 应用报告 SLVAES4：TPS61022/61023 升压变换器布局指南 | 14118 | https://www.ti.com.cn/cn/lit/an/slvaes4/slvaes4.pdf |
| S41 | TI 应用报告 SLVA255：升压变换器开关节点振铃抑制 | 3401 | https://www.ti.com/lit/an/slva255/slva255.pdf |
| S42 | TI 应用报告 SLUA808：bq2570x 开关充电器布局指南 | 13586 | https://www.ti.com/lit/an/slua808/slua808.pdf |
| S44 | 嘉立创EDA Wiki · PCB 中 3W 规则，20H 规则 | 899 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/3w-20h.html |
| S45 | 嘉立创EDA Wiki · 平衡铜的作用与思考 | 5354 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/balanced-copper.html |
| S46 | 嘉立创EDA Wiki · 电容的谐振频率如何影响滤波效果 | 3382 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/cap-affect-filter.html |
| S47 | 嘉立创EDA Wiki · 了解特性阻抗 | 721 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/characteristic-impedance.html |
| S48 | 嘉立创EDA Wiki · PCB 铺铜 | 709 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/copper.html |
| S49 | 嘉立创EDA Wiki · 高速PCB设计中串扰分析与抑制 | 5914 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/crosstalk-analyis-and-suppression.html |
| S50 | 嘉立创EDA Wiki · 嘉立创EDA教育与开源文档中心 | 963 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/difference-pairs.html |
| S51 | 嘉立创EDA Wiki · 怎么区分高速信号与低速信号 | 1226 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/differentiate-sign-speed.html |
| S52 | 嘉立创EDA Wiki · 假叠层 | 2403 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/false-laminated-structure.html |
| S53 | 嘉立创EDA Wiki · PCB 设计时板边为什么要打地过孔 | 563 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/gnd-via.html |
| S54 | 嘉立创EDA Wiki · 高速PCB设计通用布局排布思路 | 1518 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/high-speed-pcb-design.html |
| S55 | 嘉立创EDA Wiki · 等长调节的作用与思考 | 3281 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/homometic-regulation.html |
| S56 | 嘉立创EDA Wiki · PCB设计中通孔的影响 | 5954 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/impact-of-through-holes.html |
| S57 | 嘉立创EDA Wiki · 阻抗计算的作用与思考 | 3082 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/impedance-calculation.html |
| S58 | 嘉立创EDA Wiki · 嘉立创EDA教育与开源文档中心 | 764 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/impedance-matching.html |
| S59 | 嘉立创EDA Wiki · PCB 层压结构 | 613 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/laminated-structure.html |
| S60 | 嘉立创EDA Wiki · PCB 相邻层走线为什么建议采用正交布线？ | 1497 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/pcb-adjacent-orthogonal-routing.html |
| S61 | 嘉立创EDA Wiki · PCB模拟地和数字地到底要不要分开？ | 2386 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/pcb-agnd-dgnd.html |
| S62 | 嘉立创EDA Wiki · PCB设计入门：如何区分普通信号网络、电源网络和特殊网络？ | 4608 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/pcb-differential-nets.html |
| S63 | 嘉立创EDA Wiki · PCB设计完成后为什么必须进行 DRC 检查？ | 2443 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/pcb-drc.html |
| S64 | 嘉立创EDA Wiki · PCB开尔文走线 | 744 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/pcb-kelvin-connection.html |
| S65 | 嘉立创EDA Wiki · PCB设计中包地的作用与思考 | 4839 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/pcb-land-reservation.html |
| S66 | 嘉立创EDA Wiki · PCB与原理图交互设计 | 596 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/pcb-sch-interactive-design.html |
| S67 | 嘉立创EDA Wiki · PCB如何快速选择操作 | 692 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/pcb-select-object.html |
| S68 | 嘉立创EDA Wiki · PCB常见丝印标识 | 1802 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/pcb-silkscreen.html |
| S69 | 嘉立创EDA Wiki · PCB泪滴设计有什么作用？ | 1743 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/pcb-teardrop.html |
| S70 | 嘉立创EDA Wiki · PCB 为什么需要考虑热焊盘和散热过孔？ | 2282 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/pcb-thermal-pad-via.html |
| S71 | 嘉立创EDA Wiki · PCB位号丝印快速调整 | 733 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/pin-number-silkscreen.html |
| S72 | 嘉立创EDA Wiki · 了解正负片 | 435 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/positive-negative-film.html |
| S73 | 嘉立创EDA Wiki · 电源作为参考平面 | 820 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/power-supply-refrence-plane.html |
| S74 | 嘉立创EDA Wiki · 了解回流路径 | 683 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/return-current-path.html |
| S75 | 嘉立创EDA Wiki · PCB设计中铺铜的作用与思考 | 6743 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/role-and-consideration-of-copper-pour.html |
| S76 | 嘉立创EDA Wiki · PCB设计中的安全间距 | 825 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/safety-spacing.html |
| S77 | 嘉立创EDA Wiki · 高速PCB设计中板材的选择 | 2473 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/selection-pcb-board.html |
| S78 | 嘉立创EDA Wiki · 六层板通用叠层参考 | 1718 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/six-layer-laminated-board.html |
| S79 | 嘉立创EDA Wiki · 嘉立创EDA教育与开源文档中心 | 1977 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/solitary-copper.html |
| S80 | 嘉立创EDA Wiki · 什么是Stub线 | 863 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/stub-lines.html |
| S81 | 嘉立创EDA Wiki · 高速PCB设计中端接策略与匹配电路 | 4687 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/termination-strategy-match-circuit.html |
| S82 | 嘉立创EDA Wiki · PCB 电源过孔放置 | 408 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/through-hole-placement.html |
| S83 | 嘉立创EDA Wiki · PCB设计怎么避免元件出现“立碑现象” | 415 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/tombstone-effect.html |
| S84 | 嘉立创EDA Wiki · PCB 常用拓扑结构 | 1039 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/topology.html |
| S85 | 嘉立创EDA Wiki · 两层板如何控制阻抗 | 641 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/two-layer-board-impedance.html |
| S86 | 嘉立创EDA Wiki · 两层板设计规范 | 762 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/two-layer-board-specification.html |
| S87 | 嘉立创EDA Wiki · PCB设计过孔盖油和开窗 | 672 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/via-cover-oil.html |
| S88 | 嘉立创EDA Wiki · 高速PCB设计中过孔效应与优化 | 2146 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/via-hole-effect.html |
| S89 | 嘉立创EDA Wiki · 盘中孔的定义与说明 | 2505 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/via-in-pad.html |
| S90 | 嘉立创EDA Wiki · PCB设计中电压的安全规范 | 1595 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/vol-creepage-clearance.html |
| S91 | 嘉立创EDA Wiki · 天线 | 331 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/moduler-design/antenna.html |
| S92 | 嘉立创EDA Wiki · Audio | 678 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/moduler-design/audio.html |
| S93 | 嘉立创EDA Wiki · 晶振电路 | 304 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/moduler-design/crystal-oscillator-circuit.html |
| S94 | 嘉立创EDA Wiki · DC-DC模块 | 663 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/moduler-design/dc-dc-moduler.html |
| S95 | 嘉立创EDA Wiki · eDP接口 | 448 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/moduler-design/edp.html |
| S96 | 嘉立创EDA Wiki · EMMC | 642 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/moduler-design/emmc.html |
| S97 | 嘉立创EDA Wiki · 以太网模块 | 370 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/moduler-design/ethernet.html |
| S98 | 嘉立创EDA Wiki · HDMI模块 | 665 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/moduler-design/hdmi.html |
| S99 | 嘉立创EDA Wiki · LDO模块 | 546 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/moduler-design/ldo-moduler.html |
| S100 | 嘉立创EDA Wiki · LPDDR4/4X | 613 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/moduler-design/lpddr4.html |
| S101 | 嘉立创EDA Wiki · MIPI接口 | 909 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/moduler-design/mipi.html |
| S102 | 嘉立创EDA Wiki · USB 接口 | 558 | https://wiki.lceda.cn/zh-hans/design-production/pcb-design/moduler-design/usb-interface.html |
| S103 | 嘉立创工艺规范中心（层压结构/拼板/沉铜包边/阻焊/过孔盖油等制造规范） | 6625 | https://www.jlc.com/portal/vtechnology.html |
| S104 | 嘉立创 SMT 工艺边设计规范 | 1271 | https://m.jlc.com/portal/q2i62681.html |
| S105 | Espressif ESP32-C3 硬件设计指南 · PCB 版图布局（中文） | 4495 | https://docs.espressif.com/projects/esp-hardware-design-guidelines/zh_CN/latest/esp32c3/pcb-layout-design.html |
| S106 | TI 应用笔记 ZHCAAW7：以太网 PHY PCB 设计布局检查清单（中文） | 5640 | https://www.ti.com.cn/cn/lit/an/zhcaaw7/zhcaaw7.pdf |
| S107 | TI 应用注释 AN-1469：PHYTER 设计与布局指南（中文 ZHCA219） | 9994 | https://www.ti.com.cn/cn/lit/an/zhca219/zhca219.pdf |
| S108 | TI 应用手册 ZHDA437：DRV7308 QFN 热特性与安规间隙布局指南（中文） | 9177 | https://www.ti.com.cn/cn/lit/an/zhda437/zhda437.pdf |

> 引用与版权：以上内容仅作学习、摘要与二次整理，原文版权归原作者所有；工程决策请以器件手册、标准原文与板厂工艺文件为准。

## 附录 C · 知识覆盖度

用来判断这本手册「哪里厚、哪里薄」：抓取条数明显偏低的维度，说明公开资料里该主题的「可执行句子」少，
更应直接查标准原文或器件手册，而不是依赖本手册。

| 码 | 维度 | 基线规则 | 抓取规则 | 量化参数 | 证据厚度 |
| --- | --- | --- | --- | --- | --- |
| WF | 设计流程与前期准备 | 11 | 1 | 2 | ★ |
| SK | 叠层、板材与阻抗控制 | 10 | 123 | 7 | ★★★ |
| LB | 元件库、封装与焊盘 | 10 | 65 | 6 | ★★★ |
| PL | 布局与摆放 | 13 | 20 | 6 | ★★★ |
| PW | 电源完整性与去耦 | 9 | 22 | 5 | ★★★ |
| GD | 接地与回流路径 | 9 | 83 | 4 | ★★★ |
| RT | 布线规则与走线技巧 | 12 | 199 | 6 | ★★★ |
| HS | 高速信号、差分对与时钟 | 10 | 74 | 6 | ★★★ |
| AN | 模拟、ADC 与低噪声设计 | 11 | 2 | 4 | ★ |
| EM | EMC、ESD 与防护 | 10 | 42 | 5 | ★★★ |
| TH | 散热、大电流与功率回路 | 12 | 21 | 5 | ★★★ |
| DF | 可制造性、测试与装配（DFM/DFT） | 11 | 28 | 7 | ★★★ |
| RF | 射频与天线 | 8 | 54 | 4 | ★★★ |

**语料高频主题**（按命中句数排序，可据此判断行业关注点）：

| 主题词 | 命中句数 |
| --- | --- |
| trace | 79 |
| 走线 | 53 |
| impedance | 48 |
| ground | 48 |
| rf | 44 |
| 阻抗 | 34 |
| high-speed | 33 |
| via | 29 |
| ce | 29 |
| 过孔 | 27 |
| routing | 27 |
| pp | 26 |
| trace width | 26 |
| spacing | 26 |
| 线宽 | 22 |
| ground plane | 21 |
| 差分 | 21 |
| differential | 21 |
| 焊盘 | 20 |
| 布线 | 20 |

## 附录 D · 复现方式

```bash
pip install -r requirements.txt
python -m pcb_crawler crawl      # 抓取并缓存网页/PDF
python -m pcb_crawler mine       # 抽取规则句并按维度归类去重
python -m pcb_crawler build      # 生成手册与 rules.jsonl
python -m pcb_crawler all        # 一条命令跑完
```

新增来源：编辑 `sources.json`，`type` 为 `article` 直接抓单页，`index` 会按 `link_filter` 在索引页里找子页
（过滤词同时匹配 URL 与链接文字，所以中文站点也能用）。

---

## 附录 E · 板叔学习批注（2027-01-01）

> 来源：`PCB设计技巧手册270101.md`（生成日期 2027-01-01，13 个维度、136 条基线规则 + 452 条抓取规则、九阶段检查清单）。全文保留原貌，规则编号 `维度码-序号`（如 `PL-01`、`RT-03`）可直接在评审/报告中引用。**数值冲突时优先级：板厂能力表 > 器件手册 > 安规/协议 > 本手册基线规则 > 抓取经验。**

### E.1 与已有四份知识库的关系（避免重复读）

| 维度 | 已有覆盖 | 本手册增量（优先读这里） |
| --- | --- | --- |
| WF 流程 | 硬件规范 G0–G6 | 11 条基线 + 三次评审节点 + 九阶段清单（附录 A）可判定格式 |
| SK 叠层 | 规范第 3 部分 | 20H 规则、地-电源 ≤0.1mm、盲埋孔纵横比 8:1/10:1、铜厚与阻抗联动 |
| LB 封装 | 布局规则库 | NSMD +0.05mm / SMD +0.1mm、阻焊桥 0.1mm、QFN 散热过孔阵列 |
| PL 布局 | placement + layout 技巧 | `PL-01` 连接器沿板边集中且方向一致、`PL-13` 先放不可动件，**朝向是机械约束不是布线结果** |
| PW 电源 | 规则库第 7 章 | 过孔载流 Ø0.3mm 1.5~2A/个、入口 10~22µF + 0.1µF 不共过孔 |
| GD 接地 | 规则库第 10 章 | 换层回流孔 ≤0.5mm、缝合孔 ≤λ/20（实践 5~10mm） |
| RT 布线 | 规则库第 6 章 | 3W/4W、铺铜间距 ≥0.25mm 且删孤岛、蛇形节距 ≥3W |
| HS 高速 | 规则库第 9 章 | stub <λ/10、差分对间 ≥5W、测试点桩 <3mm |
| AN 模拟 | 规则库第 8 章 | 高阻节点保护环、隔离栅下方挖空（250V 内 ≥8mm） |
| EM EMC | 规则库第 10 章 | 保护链顺序「连接器 → TVS → 共模/滤波 → 芯片」、地针每 5mm 一个 |
| TH 热/大电流 | 规范热设计 | 1W ≈ 10~20cm² 双面铜、热过孔覆盖焊盘 60%~80%、电感下方禁走线 |
| DF 可制造 | 规范 DFM | 测试点 L=(0.29×H)+0.7、丝印距阻焊 ≥4.5mil、基准点 3 个/面 |
| RF 射频 | 少量 | CPWG、匹配元件 ≤2mm、天线净空全层禁铜禁器件（模块板下 ≥15mm） |

### E.2 本板教训 → 上升为硬门禁（2026-12-29 6S-TP4056-5V-Boost 项目）

**错误现象**：USB Type-C 母座开口朝向板内元件、插头方向指向板内。DRC 全过、分数不低、却是一眼假的低级错误——**因为它不是电气/间距规则能查出的问题，而是布局起点就没有把「连接器朝向」当成机械约束先定死**。事后看渲染图时清单里虽写了「连接器是否朝板边」，但没有把它变成摆放前的输入和摆放后的硬校验，等于没查。

**根因**：
1. 摆放脚本把连接器当作普通器件按飞线/坐标网格摆位，朝向未定义（`rotation` 随默认或为走线方便而设）；
2. 连接器「不可动」的优先级只在口头，没有在放置前写成「板边接口定型表」；
3. 视觉复核在布线后才做，朝向问题发现太晚，被迫整板重排。

**整改（已写入 agent 主文件「技巧手册 270101 经验区」与 `rules/design-rules.yaml` 的 `placement.connector`）**：
- **摆放第 0 步：板边接口定型表**。每个连接器必须显式写出：`位号 / 所在板边(上/下/左/右) / 开口法线方向(向外) / 旋转角 / 本体与板边关系(齐平或外探) / 板内插拔净空 / 固定脚与槽孔`。未填表不得开始放置任何器件。
- **开口判定**：以「插头插入方向」为准——插头从板外进入板内，开口必须朝板外；板内一侧（插头本体将占据的区域）必须留出 ≥ 连接器数据手册的插头长度净空（USB-C 线端插头约 12mm，实际按结构图），该区域内禁放任何器件、丝印、高大铜皮与安装柱。
- **朝向不随布线调整**：为走线方便而旋转连接器 = 违规；要改朝向必须回到定型表并由用户/结构确认。
- **摆放后硬校验**：逐个连接器核对 `rotation` 后开口法线是否指向板外，再读渲染图目检；两者都过才允许进入布线。
- **一票否决**：交付前目检若发现任一连接器/接口朝向错误，无论 DRC 与分数如何，直接判不通过、不得导出 Gerber。

### E.3 从本手册新增到流程的三个动作

1. **布局开工前**：按第 1、2、3、4 章产出「叠层 + 规则集 + 布局草案（含板边接口定型表）」；连接器坐标与旋转角是输入，不是布局输出。
2. **布线开工前**：读第 5、6、7 章，把关键网络约束（载流线宽、3W、差分阻抗、回流孔）先写进规则集。
3. **出图前**：按附录 A 九阶段清单逐项输出「序号 + 通过/不通过/不适用 + 依据 + 修改建议」，阶段 4 第 1 项（连接器沿板边集中、方向一致、保护器件紧邻）与阶段 9（Gerber 逐层复核）不得跳过。

### E.4 v2 增补批注（2027-01-01 晚 · 第二次互联网爬取后）

- **v2 语料**：种子 40 个（有效 32 个）、入库文档 93 篇（v1 为 83）、抓取规则 568 条（v1 为 452，+116）、基线规则仍 136 条；`pcb_rules.jsonl` 704 条（含基线）。
- **新增来源**（S33–S42，均见附录 B 来源清单）：
  - TI AN-1149《开关电源布局指南》SNVA021C（S33）
  - TI SPRAAR7G《高速接口布局指南》英文（S34）与 ZHCA059J 中文（S35）
  - TI SPRAbt8《AM335x/AM43xx USB 布局指南》（S36）
  - TI SPRACP4A《Jacinto7 高速接口设计指南》（S37）
  - Espressif ESP32 / ESP32-S3《硬件设计指南 · PCB 版图布局》中文 HTML（S38、S39）
  - TI SLVAES4《TPS61022/61023 升压变换器布局指南》（S40）
  - TI SLVA255《升压变换器开关节点振铃抑制》（S41）
  - TI SLUA808《bq2570x 开关充电器布局指南》（S42）
- **v2 增量要点**（已同步到 agent 主文件「技巧手册 270101 经验区 · v2 增补」与 `rules/design-rules.yaml` 的 `highspeed` 段）：
  1. **USB2.0 量化**：DP/DM 差分 90Ω±10%（81–99Ω），共模 45Ω（40.5–49.5Ω）；总长 4000–12000mil；对间 ≥5W；距其它信号 ≥30mil、距时钟/高速周期信号 50mil；距参考平面边缘 ≥90mil；差分对过孔数相等；stub <15mil；反焊盘尽可能大（≥30mil）；差分换层处成对地孔；不走在晶振/振荡器/开关电源/时钟器件下方。
  2. **协议阻抗表**：USB3 SS 90Ω（83.7–96.3）、PCIe 85Ω（72.5–97.5）、PCIe RefClk 100Ω（85–115）、SATA 100Ω（85–115）、HDMI TMDS 100Ω（90–110）；SerDes 优先内层带状线。
  3. **乐鑫 ESP32 四层参考**：L2 为完整地、不走线；电源主干 ≥25mil、模拟电源分支 ≥20mil、其它分支 12–15mil 且周围包地；RF 走线 50Ω、参考为邻层地、表层无过孔、135°/圆弧、两侧密集地孔、匹配 0201 Z 字摆放；模组天线伸出板边、馈点靠边、净空 ≥15mm（全方向）且下方掏空；去耦地脚就近打地孔；晶振周围禁放磁感应器件（大电感）。
  4. **升压/充电器功率布局**：Q–D–Cout 高频环路最小、输出陶瓷电容跨接二极管阴极与开关管源极；不要用 10mil 细线接电容、功率焊盘不要热焊盘辐条；功率层紧邻地层、小信号层被地层隔开；功率地不流经小信号地；SW 节点上下禁走小信号；反馈从输出电容 Kelvin 取样、远离电感（必要时放电感背面并用地层隔离）；输入陶瓷紧贴 VIN；功率走线 ≥15mil/A、每个标准过孔按 200mA 计、两开关状态电流环同向；振铃加 0.01–2.2µF 高频旁路，必要时 RC snubber。
  5. **其他**：器件到环宽最小 7mil；丝印位号清晰；BOM 器件需有货期。
- **未生效/丢弃**：fanyedu USB 攻略（正文 1244 字 + 100 链接，判为非正文）；乐鑫 PDF 直链 pypdf 取字乱码，改用官方 HTML 文档页后干净入库；S40/S41/S42 的部分原文因既有规则高度重复被去重归并，其要点由上表人工摘要保留。

### E.5 v3 增补批注（2027-01-01 夜 · 第三次互联网爬取后）

- **v3 语料**：种子 105 个（有效 97 个）、入库文档 **161 篇**（v2 为 93）、抓取规则 **734 条**（v2 为 568，+166）、基线规则仍 136 条；`pcb_rules.jsonl` 870 条（含基线）。
- **新增来源**（S44–S108，详见附录 B）：
  - 嘉立创EDA Wiki `wiki.lceda.cn` 共 **59 页**（S44–S102）：模块化设计 14 页（USB 接口、DC-DC、LDO、晶振、以太网、HDMI、MIPI、eDP、LPDDR4/4X、eMMC、天线、RF、SD 卡、音频，多数注明源自《立创·泰山派硬件手册 V1.0》）+ 知识点 45 页（3W/20H、串扰、差分、阻抗计算与匹配、包地、开尔文走线、热焊盘/散热过孔、安全间距、爬电与间隙、立碑、泪滴、盘中孔、过孔盖油、铺铜与平衡铜、假叠层、两层板规范、丝印等）。
  - 嘉立创工艺规范 `jlc.com` 5 篇（S103：层压结构、HDI、铺铜、过孔盖油/塞油/树脂/铜浆、阻焊设计）+ 嘉立创 SMT 工艺边设计规范（S104）。
  - Espressif ESP32-C3 硬件设计指南·PCB 版图布局（S105）。
  - TI 中文应用文档 3 篇：ZHCAAW7《以太网 PHY PCB 设计布局检查清单》（S106）、ZHCA219《AN-1469 PHYTER 设计与布局指南》（S107）、ZHDA437《DRV7308 QFN 热特性与间隙布局指南》（S108）。
- **v3 增量要点**（已同步到 agent 主文件「v3 增补」与 `rules/design-rules.yaml` 的 `usb_connector_zh` / `peripheral` / `crosstalk` / `dfm` / `safety` / `assembly` 段）：
  1. **USB 接口中文硬规（S102，直接对应本板返工点）**：接口靠近板边或按结构定位；输入/输出接口分区放置；端接电阻、ESD、共模电感靠近接口；接口远离 RF 天线/摄像头；差分 90Ω 并包地，包地线距差分 >20mil、沿途打回流地过孔、总长 ≤1800mil；组内等长 ±5mil；换层过孔 ≤2 个且加一对回流地孔；外部端接电阻距主控 <200mil；差分距板边/铺地边缘 ≥90mil，距电源/大电流/DDR/HDMI 等 ≥50mil。
  2. **DC-DC / LDO（S94、S99）**：电感与续流二极管紧贴 PH 开关节点、缩小铜面积；功率地单块铜皮 + 底层铺铜（避开电感）+ 焊盘处过孔；反馈线不走在电感/二极管/大电容/散热焊盘下方、不被大电流环包围，按 10–15mil 信号线即可；电感底部不走线；LDO 按输入→输出一字或 L 型摆放、电容先大后小、GND 朝同一方向。
  3. **晶振（S93）**：负载电容放在晶振与 IC 之间；晶振远离板边/接口/电感/大功率/天线；晶振下方同层净空、邻层不走线；时钟线不打过孔、按类差分走；包地地孔每 50–100mil 一个。
  4. **高速接口量化（S95–S101）**：MIPI/eDP/HDMI 差分 100Ω±10%、对内延迟 ≤12mil、对间 ≤36mil、线长 <6inch、换层 ≤4 孔（HDMI 表层 ≤2 孔）、缝合地孔距信号孔 ≤30mil；对间 ≥3~4W（HDMI CLK–D0 ≥5W）；eMMC 单端 50Ω±10%、clk 到 data ≤120mil、线长 <4inch、串阻距管脚 ≤300mil；DDR 走线不得靠参考平面/板边（>40mil）；以太网 100Ω、长度差 ±10mil、过孔 ≤2、对间 3W、变压器 GND 线 ≥20mil；换层过孔处对称缝合地孔 ≤30mil。
  5. **3W/20H 精确定义（S44）**：3W 指中心距 3×线宽（2W→50%、3W→70%、10W→98% 电场隔离）；时钟/差分/视频/音频/复位线按 3W，普通信号 2W；嘉立创 EDA 的 3W=中心距，5mil 线对应中心距 15mil、边距 10mil。20H：电源平面相对地平面内缩 20×介质厚度。
  6. **DFM 工艺数值（S103、S104、S86）**：常规 2/4 层 1oz 板最小线宽线距 4mil（3.5mil 极限）但设计不挑战极限、建议 ≤6mil；标准过孔 8/16、10/20、12/24、11.8/19.7、13.8/27.6mil，免费打样过孔 >11.8/17.7mil；拼板工艺边 5–8mm 标准、3mm 极限，放长边、四角 R1–R2、需 Mark 点 + 2mm 定位孔 ×4、工艺边区域覆铜；V-cut 板边离线 ≥0.4mm、CNC ≥0.3mm、内槽 ≥0.3mm；过孔盖油条件：阻焊扩展 < −(外径−内径)/2；盘中孔 Ø0.15–0.3mm、厚径比 ≤8:1、焊盘 ≥1.5×孔径；阻焊开窗单边 +0.05mm。
  7. **安规与装配（S69、S83）**：区分电气间隙（空气击穿）与爬电距离（表面污染爬电），污染等级 PD1–PD4，FR4 CTI≈175–400（IIIa 组，≥2000m 海拔需降额）；防立碑：两焊盘形状尺寸对称、两侧连线等宽等长、铺铜两侧一致或梅花发散连接。
- **本轮工程处理**：
  - 给爬虫加了按 seed 的 `min_chars` / `min_blocks` 阈值覆盖（嘉立创 Wiki 条目多为 300–900 字纯清单，默认 1200 字阈值会全部误杀）。
  - 嘉立创 Wiki 的左侧导航不在正文抽取范围内，索引种子抓不到链接（发现 0 链接），改为把 59 个规范页登记成独立 article 种子（S44–S102）；同站 PDF/HTML 抽取均需 UTF-8 直解，避免 requests 按 latin-1 误解码。
  - 嘉立创工艺页部分正文只有 400–900 字且带 20 个导航链接，被 `_is_listing` 判为非正文丢弃（属预期，留下的是 5 篇干货）；fanyedu 仍判非正文。
