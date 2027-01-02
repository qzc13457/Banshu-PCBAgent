#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-rules.py —— 机器可读规则回归测试。

覆盖：YAML 子集解析（嵌套/列表/行内/注释/引号/布尔）、rules/*.yaml 关键数值、
score-board 按 scoring.yaml 权重计分（含权重覆盖）、validate-deliverables 按 DFM 规则验收、
optimize-layout 读取 layout.yaml 权重。

用法：python tests/test-rules.py
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
RULES = os.path.join(ROOT, "rules")
BOARD = os.path.join(ROOT, "tests", "boards", "555-breath", "board.json")

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import rules_loader

spec = importlib.util.spec_from_file_location("score_board_mod", os.path.join(SCRIPTS, "score-board.py"))
score_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(score_mod)

spec2 = importlib.util.spec_from_file_location("validate_mod", os.path.join(SCRIPTS, "validate-deliverables.py"))
val_mod = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(val_mod)

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def main():
    # 1) YAML 子集解析
    text = """
# 注释
version: 2
name: "板叔: 规则"
enabled: true
empty:
nested:
  a: 1
  b: 2.5
  list: [1, 2, 3]
  inline: {x: 10, y: "z"}
  items:
    - name: one
      w: 10
    - name: two
      w: 20
  blocks:
    - - 1
    - - 2
"""
    data = rules_loader.parse_yaml_text(text)
    check("解析：顶层标量/引号/布尔/空值",
          data["version"] == 2 and data["name"] == "板叔: 规则" and data["enabled"] is True and data["empty"] is None)
    n = data["nested"]
    check("解析：嵌套映射与行内列表/映射",
          n["a"] == 1 and n["b"] == 2.5 and n["list"] == [1, 2, 3] and n["inline"] == {"x": 10, "y": "z"})
    check("解析：列表项为内联映射（含后续同级键）",
          len(n["items"]) == 2 and n["items"][0] == {"name": "one", "w": 10} and n["items"][1]["w"] == 20,
          n["items"])

    # 2) rules/*.yaml 关键数值
    design = rules_loader.load_rules("design-rules.yaml")
    check("design-rules：线宽默认值 20/24/10 mil",
          rules_loader.get_path(design, "trace_width.default_power_mil") == 20
          and rules_loader.get_path(design, "trace_width.default_gnd_mil") == 24
          and rules_loader.get_path(design, "trace_width.default_signal_mil") == 10)
    table = rules_loader.get_path(design, "trace_width.current_table")
    check("design-rules：载流表 5 行且首行 10mil/0.89A",
          isinstance(table, list) and len(table) == 5
          and table[0]["width_mil"] == 10 and abs(table[0]["current_a"] - 0.89) < 1e-9)
    check("design-rules：间距矩阵 signal→power = 8mil",
          rules_loader.get_path(design, "clearance.matrix.signal.power") == 8)
    check("design-rules：去耦 2mm / 板边 40mil",
          rules_loader.get_path(design, "decoupling.high_freq_max_mm") == 2.0
          and rules_loader.get_path(design, "placement.edge_margin_mil") == 40)
    layers = rules_loader.get_path(design, "dfm.gerber_required_layers")
    check("design-rules：DFM 要求 8 个 Gerber 层",
          isinstance(layers, list) and len(layers) == 8 and "GKO" in layers and "GTL" in layers, layers)
    check("design-rules：GND 网络名含 GND/AGND",
          "GND" in rules_loader.get_path(design, "nets.ground_names")
          and "AGND" in rules_loader.get_path(design, "nets.ground_names"))

    scoring = rules_loader.load_rules("scoring.yaml")
    w = rules_loader.get_path(scoring, "weights")
    check("scoring：权重合计 90（总分=权重之和）", sum(w.values()) == 90, w)
    check("scoring：阈值 edge 40mil / decouple 2mm",
          rules_loader.get_path(scoring, "thresholds.edge_margin_mil") == 40
          and rules_loader.get_path(scoring, "thresholds.decoupling_max_mm") == 2.0)

    layout = rules_loader.load_rules("layout.yaml")
    check("layout：权重 hpwl=1/overlap=30/edge=20/decouple=8/cluster/keepout/height",
          rules_loader.get_path(layout, "optimizer.weights") == {
              "hpwl": 1.0, "overlap": 30.0, "edge": 20.0, "decouple": 8.0,
              "cluster": 6.0, "keepout": 40.0, "height": 25.0})
    check("layout：网格 5mil / 去耦上限 78.74mil",
          rules_loader.get_path(layout, "constraints.grid_mil") == 5
          and abs(rules_loader.get_path(layout, "constraints.decouple_limit_mil") - 78.74) < 1e-9)
    check("get_rule：点号取值与兜底",
          rules_loader.get_rule("design-rules.yaml", "decoupling.high_freq_max_mm") == 2.0
          and rules_loader.get_rule(design, "not.exist", "fallback") == "fallback")

    # 3) score-board 读取 scoring.yaml（默认 55 分），并支持权重覆盖
    board = json.load(open(BOARD, encoding="utf-8"))
    total, detail = score_mod.score(board)
    check("score-board：555 板按 scoring.yaml 计分 = 55.0", total == 55.0, total)
    check("score-board：明细带规则来源（权重/阈值）",
          detail.get("_rules", {}).get("weights", {}).get("drc") == 20
          and detail.get("_rules", {}).get("thresholds", {}).get("edge_margin_mil") == 40)
    custom = {
        "weights": {"unrouted": 0, "via": 30, "decoupling": 0, "courtyard": 0, "edge": 0, "drc": 0},
        "thresholds": dict(score_mod.DEFAULT_THRESHOLDS),
    }
    total2, _ = score_mod.score(board, custom)
    check("score-board：权重覆盖生效（via=30 → 总分 30）", total2 == 30.0, total2)

    # 4) validate-deliverables 读取 DFM 规则
    dfm = val_mod.resolve_dfm_rules()
    check("validate：DFM 规则 8 层 + PTH/NPTH 分开",
          len(dfm["required_layers"]) == 8 and dfm["drill_split"] is True, dfm)
    tmp = tempfile.mkdtemp(prefix="rules-test-")
    try:
        empty_zip = os.path.join(tmp, "empty.zip")
        with zipfile.ZipFile(empty_zip, "w") as z:
            z.writestr("readme.txt", "x")
        r, problems = val_mod.check_gerber_layers(empty_zip, required_layers=dfm["required_layers"],
                                                  drill_split=dfm["drill_split"])
        check("validate：空 Gerber 报 8 层缺失 + 2 个钻孔缺失",
              len(r["missing"]) == 8 and len(problems) == 10, len(problems))
        ok_zip = os.path.join(tmp, "ok.zip")
        with zipfile.ZipFile(ok_zip, "w") as z:
            for ext in dfm["required_layers"]:
                z.writestr("board.%s" % ext.lower(), "x")
            z.writestr("board.Drill_PTH.drl", "x")
            z.writestr("board.Drill_NPTH.drl", "x")
        r2, problems2 = val_mod.check_gerber_layers(ok_zip, required_layers=dfm["required_layers"],
                                                    drill_split=dfm["drill_split"])
        check("validate：齐全 Gerber + PTH/NPTH 分开 → 0 问题", len(problems2) == 0 and r2["drill_separated"],
              problems2)

        # 5) optimize-layout 读取 layout.yaml（--iters 200 快速验证）
        out = os.path.join(tmp, "layout-targets.json")
        p = subprocess.run([sys.executable, os.path.join(SCRIPTS, "optimize-layout.py"), BOARD,
                            "--out", out, "--iters", "200"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        res = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {}
        check("optimize-layout：退出码 0 且输出带规则权重",
              p.returncode == 0 and res.get("rules", {}).get("weights", {}).get("overlap") == 30.0
              and res.get("rules", {}).get("edge_margin_mil") == 40.0,
              res.get("rules"))

        # 6) gen-rule-defaults：JS 布局脚本 DEFAULTS 与 rules/*.yaml 同步
        gp = subprocess.run([sys.executable, os.path.join(SCRIPTS, "gen-rule-defaults.py"), "--check"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("gen-rule-defaults：--check 通过（DEFAULTS 与 layout.yaml 同步）",
              gp.returncode == 0, gp.stdout.strip() or gp.stderr.strip())
        lm = rules_loader.get_path(layout, "constraints")
        expect = {"grid": lm["grid_mil"], "clearance": lm["clearance_mil"],
                  "edgeMargin": lm["edge_margin_mil"], "gap": lm["bbox_gap_mil"]}
        # design-rules 的 placement 与 layout constraints 一致（同一组默认值两处不漂移）
        check("gen-rule-defaults：layout.yaml 与 design-rules.yaml 布局默认值一致",
              expect["grid"] == rules_loader.get_path(design, "placement.grid_mil")
              and expect["clearance"] == rules_loader.get_path(design, "placement.clearance_mil")
              and expect["edgeMargin"] == rules_loader.get_path(design, "placement.edge_margin_mil")
              and expect["gap"] == rules_loader.get_path(design, "placement.bbox_gap_mil"), expect)
        import re as _re
        for fname in ("place-block.js", "place-near-pin.js", "legalize.js", "apply-layout.js"):
            js = open(os.path.join(SCRIPTS, fname), encoding="utf-8").read()
            m = _re.search(r"const DEFAULTS = \{([^}]*)\};", js)
            vals = {}
            if m:
                for kv in m.group(1).split(","):
                    if ":" in kv:
                        k, v = kv.split(":", 1)
                        vals[k.strip()] = int(v.strip())
            used = all(("DEFAULTS.%s" % k) in js for k in vals) and bool(vals)
            check("gen-rule-defaults：%s 含 DEFAULTS 块并在 CONFIG 引用" % fname,
                  bool(vals) and used and all(vals[k] == expect[k] for k in vals), vals)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
