# 布线阶段经验区（预布 → KEEP 重布 → 铺铜 → 丝印 → DRC 修复）

> 何时读：布线阶段（preroute / pour-stitch / silkscreen-tidy / drc-fix / check-pour / match-length）前读。
> 来源：agents/pcb-design-expert.md 阶段化拆分（主文件只留工序/闸门/工具索引，按需读本文件）

## 布线策略经验区（关键网络预布 → KEEP 重布 → 铺铜/缝合 → 丝印 → DRC 修复）

> 自动布线只跑一次 = 质量看运气。把布线拆成**可组合的策略步骤**，每步单独可验证、可回滚：先布难/关键的网络，再让引擎布其余，最后收口（铺铜、缝合孔、丝印）与按类型修 DRC。

### 工具链（按顺序用）

| 步骤 | 脚本 | 干什么 | 什么时候用 |
|---|---|---|---|
| 1 | `preroute.js` | 关键网络（电源主干/差分对/晶振）用 10mil 栅格 A* 预布成走线，再 `KEEP` 模式让引擎布其余网络 | 关键网络走线质量差、或已有满意走线要保留 |
| 2 | `pour-stitch.js` | 顶层/底层 GND 铺铜 + `rebuildAllCopperRegions` + 板边缝合过孔（SUTURE） | 布线基本完成后收口（地回流、散热、EMC） |
| 3 | `silkscreen-tidy.js` | 位号压焊盘时挪到器件外框外侧（上→下→左→右） | 丝印整理、交付前目检发现位号压字 |
| 4 | `drc-fix.js` | DRC 分类：走线间距→删线+KEEP 重布；器件出板边→往板内挪；槽孔等高风险→交人工 | DRC 有违规时，先分类再决定修不修 |

**标准流程**：`board-snapshot.js` 留基线 → `preroute.js`（或 `route-keep`）→ `board-snapshot.js` + `score-board.py` 对比分数 → `pour-stitch.js` → `drc-fix.js`（有违规时）→ `silkscreen-tidy.js` → `render-board.py` 看图自检 → 导出 + `validate-deliverables.py`。

### 预布线（preroute.js）要点

- **只预布值得预布的网络**：电源主干（`VBUS`/`BAT+`/`VCC`/`VIN` 等，不含 `GND`）、晶振/时钟线（`XTAL`/`XIN`/`XOUT`）、成对差分（`_P/_N`）。`maxPreNets` 默认 6，预布太多反而把自动布线的通道堵死。
- **路径算法是栅格 A*（8 方向/45°）**：焊盘尺寸从 `pcb_PrimitivePad.getState_Pad()` 补全，其它网络焊盘按 `clearance + width/2` 膨胀为障碍；细间距连接器（USB-C 0.5mm 间距）周围要允许"绕到焊盘正下方再垂直进焊盘"，直线/L 候选会全部失败，所以用 A* 而不是只试几种折线。
- **差分对**：P 先用 A* 布，N 平移同一路径（偏移 = N 起始焊盘 − P 起始焊盘）保持平行；N 路径碰撞就整对跳过交还自动布线，不要硬布成不等长/不平行。
- **KEEP 模式重布**：`existingPrimitiveMode: EPCB_AutoRoutingExistingPrimitiveMode.KEEP` + `engineConfig.keepExisting: true` + `engineConfig.skipNets: 已预布网络`（极速引擎下 `RoutingNets`/`ignoreNets` 不生效，网络范围只能由 `engineConfig` 控制）。预布线默认不锁定（`lockPreRouted: false`），让引擎必要时能绕；要"死保"某段线再设 `true`。
- **预布后必须体检**：预布是启发式，可能把别的网络堵死 → 跑 `board-snapshot.js` + `score-board.py` 对比未布通网络与总分；变差就回滚，改用 `mode: 'route-keep'` 只保留既有走线重布。

### 铺铜与缝合孔（pour-stitch.js）要点

- 铺铜网络必须是已存在的网络名（不能传空字符串），矩形板框用 `['R', minX+inset, minY+inset, w-2*inset, h-2*inset]` 内缩 `inset`（默认 8mil）避免贴边短路；
- 顶层+底层各铺一块 GND 是双面板常规做法；`clearExisting: true` 用于重跑时先删同层同网旧铺铜，避免叠加；
- 创建后必须 `rebuildAllCopperRegions()`（耗时，单独调用），否则只有边框没有铜；
- 缝合孔沿板边内缩 `inset`（默认 45mil）、间距 `pitch`（默认 150mil）、孔径 12/外径 24mil、`viaType = SUTURE`；自动避开距焊盘/已有过孔 `< clearance + dia/2` 的位置，并限制数量 `max`；
- 铺铜后**必须重新 DRC**：常见问题是孤岛、热焊盘连接不足、铺铜压到槽孔；有违规优先缩小铺铜/加禁布区，不要直接删焊盘。

### 丝印整理（silkscreen-tidy.js）要点

- 位号文本按 `text === 器件位号` 匹配 `PCB_PrimitiveString`；只处理丝印层（3/4）；
- 判定"压焊盘"：文本锚点落在任意焊盘内，或按 `0.62×fontSize×字数 × 1.05×fontSize` 估算的文本包围盒与焊盘矩形相交；
- 候选位置顺序：器件外框上方 → 下方 → 左 → 右 → 上左/上右，取第一个不压任何焊盘且不出板边的位置；
- 找不到位置就返回 `no-fit` 交人工（可能器件太密，需要挪器件而不是挪丝印）。

### DRC 分类修复（drc-fix.js）要点

- 先 `check(true,false,true)` + `getDrcResult()` 展平嵌套树（叶子带 `errorType`/`errorObjType`/`objs`/`pos`/`errData.obj1Type,obj2Type`）；
- **能自动修的**：
  - 走线间距类（`Track to Track/Pad/Via`）：删掉违规走线（`maxDeletes` 上限），再用 `KEEP` 模式重布被删网络，最后复检；
  - 器件出板边：未锁定件朝板中心挪 `edgeNudge`；锁定件不动，交人工；
- **默认交人工的**：槽孔/禁布区冲突（`Slot Region to Track` 这类，自动改可能断线或反复违规——此前 USB-C 槽孔就是人工接管解决的）、非走线类间距（焊盘/铜皮/槽孔）、丝印类（先跑 `silkscreen-tidy.js`）；
- **安全阀**：修复后复检若违规数不降反升（`worsened: true`），立刻提示回滚到修复前基线并转人工接管，不继续盲试；
- **没有 API 的**：泪滴（teardrop）在 JLCEDA CLI 里搜不到接口，跳过或人工加，不要编造 API。

### 验证方法（改脚本后必做）

- mock 回归：`node tests/test-routing-strategies.cjs`（555 板真实数据，19 项断言）——预布网络/走线宽/板框内/KEEP+skipNets、铺铜层数/重建/缝合孔、位号挪位、DRC 分类删线重布交人工；
- 渲染回归：`python tests/test-render-board.py`（PNG 落盘/统计/ASCII/DRC 标记与 mm→mil 换算）；
- 真实会话首跑重点确认：`PCB_PrimitiveLine.create` 坐标单位、`PCB_PrimitivePour.create` 返回对象、`PCB_PrimitiveString.getAll()` 位号匹配、`drc-fix` 删线后 KEEP 重布效果。
