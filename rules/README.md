# rules/ —— 板叔机器可读规则配置

> 把数值规则从 Markdown 抽成 YAML，让脚本直接读取执行，而不是靠模型记忆。
> Markdown（`skills/easyeda-cli/*-reference.md` 与 agent 主文件）只保留**原理、场景与案例**；**数值**以本目录为准。

## 文件清单

| 文件 | 内容 | 读取方 |
| --- | --- | --- |
| `design-rules.yaml` | 线宽-载流表、间距矩阵、过孔参数、去耦距离、布局约束、DFM 底线、网络命名约定 | `score-board.py`、`validate-deliverables.py`、`make-engine-config.js`（经 `--args`）、`design-state.py`（间接） |
| `scoring.yaml` | 体检权重制评分（权重之和即满分，默认 90）与扣分阈值；如需百分制请调整权重使合计为 100 并记录决策 | `score-board.py`、`design-state.py`、`run-benchmarks.py`（间接） |
| `layout.yaml` | 退火布局成本权重、退火参数、网格/板边/去耦约束 | `optimize-layout.py` |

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
```

脚本内：

```python
import rules_loader
rules = rules_loader.load_rules("design-rules.yaml")
max_mm = rules_loader.get_rule(rules, "decoupling.high_freq_max_mm", 2.0)
```

## 改规则的正确姿势

1. 只改本目录 YAML 的数值，不要在多个脚本里分别硬编码；
2. 改完跑回归：`python tests/test-rules.py`，再跑 `python scripts/run-benchmarks.py tests/boards/` 看基准分数变化；
3. 规则变更若影响评分口径，同步在 `design-state.json` 里记一条决策（`design-state.py decide --topic 规则变更 ...`），旧基线保留可追溯；
4. `make-engine-config.js` 在 EDA 内运行无法直接读 YAML：默认值已与 `design-rules.yaml` 同步，需要覆盖时用
   `invoke --args '{"rules":{"widthPower":24,"widthGnd":30}}'` 传入（可从 `rules_loader.py --get` 取值）。
