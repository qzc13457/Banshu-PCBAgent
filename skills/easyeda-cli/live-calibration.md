# 真机校准记录（JLCEDA Pro V4.1.140）

> 校准日期：2027-01-02。对象：`Banshu-PCBAgent/Demo` 两个工程复制到临时目录后用 CLI 无头会话（`HALF_OFFLINE`）实跑。
> 目的：本仓库此前 6 套测试全是 mock EDA；这份记录列出真实客户端的 API 差异、每个 JS 脚本的实跑结果、以及据此做的兼容修补。**改 JS 脚本或升级客户端后，按本文末「复跑步骤」重做一次。**

## 0. 会话与样本

| 工程（Demo 副本） | 会话 | 规模 | DRC |
| --- | --- | --- | --- |
| 锂电池555呼吸灯板 | `open --path .../锂电池555呼吸灯板.eprj3`（无头） | 15 器件 / 57 焊盘 / 157 段走线 / 13 过孔 / 12 网 | 0 违规 |
| 6路锂电TP4056充电与5V升压板 | `open --path ...eprj3`（无头）；需等 `dmt_Project.waitForReady()` 后再 `getAllPcbsInfo` | 64 器件 / 192 焊盘 / 641 段走线 / 149 过孔 / 38 网 / 71 文本 | 1 违规（`Safe Spacing` Track↔Slot Region） |

> 注意：555 Demo 的当前几何与 `tests/boards/555-breath/board.json` 黄金快照不同（器件坐标/板框约定都变过）。基准回归仍用黄金快照（分数 55.0，测试依赖它），真机实跑得到 75.0——两份数据都保留、不要互相覆盖。

## 1. 实测 API 差异与已做兼容

| 项 | V4.1.140 实测 | 影响的脚本与修补 |
| --- | --- | --- |
| 矩形板框 `['R', x, y, w, h]` | **y 是顶边，向下延伸 `[y-h, y]`**（如 555: `['R',400,-100,1000,1100]` → y ∈ [-1200,-100]），不是左下角 | `score-board.py` / `check-interfaces.py` 用「焊盘落点数量」在 `[y-h,y]` 与 `[y,y+h]` 间自动选；6 个 JS 脚本（`legalize` / `place-near-pin` / `place-block` / `pour-stitch` / `preroute` / `drc-fix`）统一加 `pickBoardRect(poly, pts)` 启发式。黄金快照仍按左下角解释，测试不受影响 |
| `pcb_Drc.getDrcResult()` | `{state:'passed'\|'failed', totalCount, failedItems, violations:[{ruleName, errorType, layerIds, position, obj1, obj1Type, obj2, obj2Type, explanation, minDistance, clearance}]}`；叶子字段在顶层（没有旧 mock 的 `errData`/`objs`/`list`） | `score-board.py::parse_drc` 先识别 `totalCount/violations`；`drc-fix.js` 的 `flattenDrc` 递归数组字段、`classify`/位置/对象类型取顶层兜底；`Safe Spacing` 且 `obj2Type='Slot Region'` 归 `slot` 交人工（6S 实跑验证） |
| 走线对象 | **没有 `pcb_PrimitiveTrack`**；走线在 `pcb_PrimitiveLine`，字段 `startX/startY/endX/endY`，宽度字段是 **`lineWidth`**（`width` 为 undefined） | `board-snapshot.js` 用 `width ?? lineWidth`；实测 555 快照 157 段、6S 641 段宽度正常读出（如 20mil） |
| 槽孔对象 | **没有 `pcb_PrimitiveSlot`**（`undefined`） | `board-snapshot.js` 加存在性判断，返回 `slotApiMissing:true, slots:[], slotCount:0`；6S 的槽孔只能从 DRC 的 `Slot Region` 违规间接看到 |
| `pcb_Net.getNetlist()` | 返回**字符串**（Protel2 文本），不是数组/对象 | `smoke-live.js` 按字符串统计；`board-snapshot.js` 原样存 `netlist` |
| `pcb_PrimitiveString.getAll()` | 555 Demo 返回 0 条，6S 返回 71 条；555 画面上的位号文字不在 `PrimitiveString` 里 | `silkscreen-tidy.js` 在 555 上会是 `checked:0` 的 no-op，属数据情况；6S 实跑 `checked:64, bad:8, no-fit:8` |
| 设计规则 API | `PCB_Drc` 具备 `createNetClass/addNetToNetClass/getAllNetClasses/getNetRules/overwriteNetRules/getCurrentRuleConfiguration/overwriteCurrentRuleConfiguration`；规则字段值是**规则名**（如 `Track:'Banshu_Track_20mil'`），不是数值；`overwriteCurrentRuleConfiguration` 成功后配置名变为「自定义配置」；被引用的规则须先写进配置（Track 在 `Physics.Track`、间距表在 `Spacing.Safe Spacing`、过孔在 `Physics.Via Size`） | 新增 `apply-rules.js` 按该结构写入并读回核对；字段比较用 1e-6 容差（EDA 回写 `0.6096 → 0.6095999999999999`），重复运行幂等 |
| 无头截图 | `dmt_EditorControl.getCurrentRenderedAreaImage()` 返回 `Blob`（`image/png`，555 约 79KB），`sys_FileSystem.saveFileToFileSystem(path, blob)` 可落盘 | `render-shot.js` 支持 `--args '{"outPath":"...","pcbUuid":"..."}'` 覆盖默认路径/UUID，实跑 `{ok:true, saved:true, size:79561}` |
| 层/网络表细节 | `pcb_Layer.getAllLayers()` 返回 260 条（含库层），需按 `type==='SIGNAL' && layerStatus===1` 过滤；`dmt_Pcb.getAllPcbsInfo()` 可能刚 `open` 时为空，先 `dmt_Project.waitForReady()`；无激活 PCB 时各 `getAll` 返回 null，先 `openDocument(uuid)` + `waitForDocumentReady` | `smoke-live.js` 自动完成 waitForReady / open; `make-engine-config.js` 原有过滤逻辑实测正常 |

## 2. 脚本实跑结果（2027-01-02）

| 脚本 | 会话/模式 | 结果 |
| --- | --- | --- |
| `smoke-live.js` | 555、6S | `ok:true`，关键 API 全过；`missingOptional` 仅 `pcb_PrimitiveTrack`、`pcb_PrimitiveSlot` |
| `board-snapshot.js` | 555、6S | 555: 15/57/157/13/0/DRC 0；6S: 64/192/641/149/1/DRC 1；`slotApiMissing:true`；无其它 Err |
| `make-engine-config.js` | 555 | 12 网 → `PWR=[VBUS,BAT+]`、`GND=[GND]`、3 套候选（baseline / power-only / flip-layers），信号层 Top/Bottom |
| `render-shot.js` | 555 | `{ok:true, saved:true, path:'.../555-render-shot.png', size:79561, type:'image/png'}` |
| `place-near-pin.js` | 555 dryRun，targets=[C1] | `moved:1`：C1 锚点 U1.4/VBUS → (840,-720)，旋转 180° |
| `legalize.js` | 555 dryRun | 无重叠，`moved` 0 |
| `place-block.js` | 555 dryRun，usbc/J1 | `matched` CC1→R3、CC2→R7，`moved:2` |
| `apply-layout.js` | 555 dryRun，inline C1 | 无异常（锁定件跳过逻辑见 mock 测试） |
| `preroute.js` | 555 dryRun，preroute-only | BAT+/VBUS 报「无可行路径」——板上已有 157 条走线，A* 把既有走线当障碍；**预布应在未布线阶段用**，已布线板用 `route-keep` |
| `pour-stitch.js` | 555 dryRun | 板框正确收敛到 (400,-1200)..(1400,-100)；2 块铺铜 planned；缝合孔 23 planned、1 skipped |
| `silkscreen-tidy.js` | 6S dryRun | `checked:64, bad:8, moved:0, no-fit:8`（8 个位号周围无合适空位，交人工） |
| `drc-fix.js` | 6S dryRun | `before.total=1`（`Safe Spacing` Track↔Slot Region）→ 分类 `slot` → `manual:1`；未改板 |
| `apply-rules.js` | 555 dryRun → 真实写入 → 再跑 | dryRun 计划 4 条规则 + PWR(2 网)/GND(1 网)；真实写入 `verified.ok:true`，建 PWR/GND 类、Track 20/24mil、Spacing 8mil、Via 12/24mil；第二次运行 `addedRules:[]`、类 `reuse`（幂等）；之后再跑 DRC 得 34 条 Track-Track 8mil 违规（旧走线按 6mil 布）——预期，说明 `apply-rules` 应在布线前跑 |
| `rule-search.py` / `rule-search` | 离线（无需 EDA） | 对 `rules/pcb-rules.jsonl`（870 条）检索：`--dims` 各维度计数、关键词/`--id`/`--dim`/`--json` 均正常；只读离线，真机不涉及 |
| `check-pour.py` / `match-length.py` / `gen-rule-defaults.py` | 离线（board.json / rules/*.yaml） | 纯标准库离线检查/生成：铺铜孤岛与热焊盘、差分等长与蛇形计划、JS DEFAULTS 同步；真机不涉及 |
| `render-board.py --diff` | 离线（两份 board.json） | 555 黄金快照 vs 改版（移动 R1、删 1 线增 1 线）：输出差异叠加图与 JSON，`moved:1/+T1/-T1/identical:false` 正确 |

## 3. 复跑步骤（改脚本 / 升级客户端后）

```bash
# 1) 复制 Demo 到临时目录（别动原工程）
cp -r Banshu-PCBAgent/Demo/锂电池555呼吸灯板 /tmp/calib-555
# 2) 无头开会话，记下返回的 sessionId
"D:/Program Files/lceda-pro/lceda-pro.exe" open --path "/tmp/calib-555/锂电池555呼吸灯板.eprj3" --timeout 120000
# 3) 真机冒烟（自动 waitForReady / 必要时打开第一块 PCB）
"D:/Program Files/lceda-pro/lceda-pro.exe" invoke --session <id> --code-file scripts/smoke-live.js --timeout 90000
# 4) 只读脚本
... invoke ... scripts/board-snapshot.js
... invoke ... scripts/make-engine-config.js
... invoke ... scripts/render-shot.js --args '{"outPath":"D:/22222/JLCP1/tmp/shots/555.png"}'
# 5) 修改类脚本先做 dryRun 副本（把顶部 CONFIG 的 dryRun 改 true）再 invoke
# 6) 用完关闭自建会话（origin:cli 才可关）
"D:/Program Files/lceda-pro/lceda-pro.exe" session close --session <id> --destroy
# 7) Python 侧直接消费 board.json
python scripts/score-board.py board.json
python scripts/check-interfaces.py board.json
```

## 4. 尚未真机验证（下次优先补）

- `place-block.js` 的 buck / ldo / xtal 模板、`optimize-layout.py` + `apply-layout.js` 的完整布局链路（本轮 only dryRun，且 555 已布线）。
- 自动布线作业（`startAutoRouting` + `getAutoJobStatus` 轮询）与 `preroute.js` 在**未布线**板上的真实效果；`pour-stitch.js` 真实创建铺铜/缝合孔后的 rebuild 与 DRC。
- `apply-rules.js` 写入 8mil 间距规则后，自动布线引擎是否按新规则避让（本轮只验证 DRC 会用它）。
- **`apply-layout.js` 的镜像写回**：`mirror=true` 时目前按 `prop.layer = bottomLayerId(2)` 写回，尚未真机验证层号语义/翻转后焊盘位置；首次使用先 `dryRun` + `board-snapshot.js` 回读核对，并在此记录实测结果。
- `optimize-layout.py` 的旋转/镜像输出（`moves[].to.rotation/mirror`）与 `apply-layout.js` `applyRotation` 在真机上的实际效果（本轮仅在 555 黄金快照跑了离线优化，HPWL 8741→2645 mil、旋转 8 次/镜像 6 次、J1/J2 未旋转）。
- `preroute.js` 的协商式避让（rip-up & reroute）在真机未布线板上的效果与耗时（mock 测试已覆盖拆线/恢复逻辑）。
- `drc-fix.js` 新增的 12 类分类与 `via-clearance` 删孔（`PCB_PrimitiveVia.delete`）在真机 DRC 数据集上的效果（当前仅 mock 验证，真机只跑过 `slot` 类 manual）。
- `match-length.py --plan-out` + `apply-length.js` 蛇形走线在真机走线对象（`pcb_PrimitiveLine.create/delete`）上的创建与 DRC 复核。
