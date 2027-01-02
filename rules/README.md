# rules/ —— 板叔机器可读规则配置

> 把数值规则从 Markdown 抽成 YAML，让脚本直接读取执行，而不是靠模型记忆。
> Markdown（`skills/easyeda-cli/*-reference.md` 与 agent 主文件）只保留**原理、场景与案例**；**数值**以本目录为准。

## 文件清单

| 文件 | 内容 | 读取方 |
| --- | --- | --- |
| `design-rules.yaml` | 线宽-载流表、间距矩阵、过孔参数、去耦距离、布局约束（含连接器朝向/净空/关键词）、DFM 底线（含最小孔径/工艺边范围）、网络命名约定（含别名组/自动命名正则） | `score-board.py`、`check-interfaces.py`、`check-netlist.py`、`design-calc.py`、`panel-plan.py`、`validate-deliverables.py`、`optimize-layout.py`（去耦上限）、`make-engine-config.js`/`apply-rules.js`（经 `--args`）、`design-state.py`（间接） |
| `scoring.yaml` | 体检权重制（默认满分 90）各项权重与扣分阈值 | `score-board.py`、`design-state.py`、`run-benchmarks.py`（门禁与回退判定） |
| `layout.yaml` | version 2：退火成本权重（hpwl/overlap/edge/decouple/cluster/keepout/height）、退火参数（含旋转/镜像概率）、旋转黑名单（J/USB/HDR/CON/SW 禁转）、镜像白名单（R/C/L 两脚件）、功能簇/禁布区/限高约束、网格/板边/间隙默认值 | `optimize-layout.py`、`gen-rule-defaults.py`（生成 JS DEFAULTS） |
| `pcb-rules.jsonl` | 870 条结构化设计规则（baseline 136 / crawled 734；13 个维度：routing 211 / stackup 133 / grounding 92 / highspeed 84 / library 75 / rf 62 / emc 52 / dfm 39 / placement 33 / thermal 33 / power 31 / analog 13 / workflow 12），每行一条 JSON（id/text/dim/type/score） | `rule-search.py`（关键词/`--dim`/`--id`/`--dims`/`--json`） |

## 优先级（冲突时）

**器件 Datasheet / 主控 Layout Guide > 板厂工艺能力表 > 本目录通用规则 > 脚本内置兜底值**。

## 读取方式

零依赖（纯标准库）加载器：`scripts/rules_loader.py`，支持本目录用到的 YAML 子集（嵌套映射、列表、行内 `[]`/`{}`、引号字符串、数字、布尔、注释、`|`/`>` 块）。

```bash
# 查看整份规则（JSON）
python scripts/rules_loader.py rules/design-rules.yaml

# 取单个值（供 Agent / JS 脚本使用）
python scripts/rules_loader.py --get design-rules.yaml decoupling.high_freq_max_mm
python scripts/rules_loader.py --get scoring.yaml weights.drc
python scripts/rules_loader.py --get layout.yaml optimizer.weights.overlap

# 列出全部规则文件
python scripts/rules_loader.py --list

# 检索 870 条规则（pcb-rules.jsonl）
python scripts/rule-search.py "差分 等长"
python scripts/rule-search.py --dim highspeed --limit 5
python scripts/rule-search.py --id HS-02 --json
python scripts/rule-search.py --dims
```

脚本内：

```python
import rules_loader
rules = rules_loader.load_rules("design-rules.yaml")
max_mm = rules_loader.get_rule(rules, "decoupling.high_freq_max_mm", 2.0)
```

## 改规则的正确姿势

1. 只改本目录 YAML 的数值，不要在多个脚本里分别硬编码；
2. 改了 `layout.yaml` 的 `constraints` 或 `design-rules.yaml` 的 `placement` 默认值后，先跑 `python scripts/gen-rule-defaults.py` 把新值生成到 `place-block.js`/`place-near-pin.js`/`legalize.js`/`apply-layout.js` 的 `DEFAULTS` 块（`--check` 可只校验），再跑回归：`python tests/test-rules.py`（含 DEFAULTS 同步校验与两文件一致性核对），最后 `python scripts/run-benchmarks.py tests/boards/ --gate` 看基准门禁与相对基线回退；
3. 规则变更若影响评分口径，同步在 `design-state.json` 里记一条决策（`design-state.py decide --topic 规则变更 ...`），旧基线保留可追溯；
4. `make-engine-config.js`、`apply-rules.js` 在 EDA 内运行无法直接读 YAML：默认值已与 `design-rules.yaml` 同步，需要覆盖时用
   `invoke --args '{"rules":{"widthPower":24,"widthGnd":30}}'` 传入（可从 `rules_loader.py --get` 取值）；`apply-rules.js` 还支持 `dryRun:true`、`applySpacing:false`、`prune:true`。
5. 连接器检查参数在 `placement.connector.*`（`edge_connector_keywords`/`header_keywords`/`mating_clearance_mm`/`edge_margin_max_mil`/`header_max_edge_mil`/`blocker_margin_mil`），改完跑 `python tests/test-check-interfaces.py`。
6. 等长公差在 `usb_connector_zh.intra_pair_skew_mil`（默认 5mil），`match-length.py` 启动时读取，`--tolerance` 可临时覆盖。
