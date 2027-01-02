#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-benchmarks-gate.py —— run-benchmarks.py 门禁与基线回退回归测试。

覆盖：spec.json targetMetrics 提取与判定（drc/unrouted/decouplingRate/courtyardOverlap/edgeOkRate）、
      连接器 veto 一票否决、CLI --gate 通过/失败退出码、--baseline 相对基线回退判定。

用法：python tests/test-benchmarks-gate.py
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "scripts", "run-benchmarks.py")
BOARD = os.path.join(ROOT, "tests", "boards", "555-breath", "board.json")

spec = importlib.util.spec_from_file_location("run_benchmarks_mod", SCRIPT)
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def main():
    # 1) 提取指标
    detail = {
        "drc": {"total": 0}, "unrouted": {"count": 0},
        "decoupling": {"rate": 1.0}, "courtyard": {"count": 0}, "edge": {"rate": 1.0},
        "_summary": {"veto": False},
    }
    m = rb.extract_metrics(detail)
    check("指标提取：全达标板",
          m == {"drc": 0, "unrouted": 0, "decouplingRate": 1.0, "courtyardOverlap": 0,
                "edgeOkRate": 1.0, "connectorVeto": False}, m)
    m_none = rb.extract_metrics({
        "drc": {"total": None}, "unrouted": {"count": 2}, "decoupling": {"rate": None},
        "courtyard": {"count": 1}, "edge": {"rate": None}, "_summary": {"veto": True},
    })
    check("指标提取：rate=None 视为 1.0，veto 透传",
          m_none["decouplingRate"] == 1.0 and m_none["edgeOkRate"] == 1.0
          and m_none["connectorVeto"] is True, m_none)

    # 2) 门禁判定
    spec_ok = {"targetMetrics": {"drc": 0, "unrouted": 0, "decouplingRate": 1.0,
                                 "courtyardOverlap": 0, "edgeOkRate": 1.0}}
    g1 = rb.evaluate_gate(m, spec_ok)
    check("门禁：全达标 → PASS 且 5 项检查齐全", g1["passed"] and len(g1["checks"]) == 5, g1["checks"])
    bad = dict(m, drc=2, unrouted=1, decouplingRate=0.5, courtyardOverlap=1, edgeOkRate=0.75)
    g2 = rb.evaluate_gate(bad, spec_ok)
    check("门禁：5 项全不达标 → FAIL 列出 5 条原因",
          not g2["passed"] and len(g2["reasons"]) == 5, g2["reasons"])
    g3 = rb.evaluate_gate(m, {"targetMetrics": {"drc": 0}})
    check("门禁：spec 只写 drc 时只检查 drc（1 项）", g3["passed"] and len(g3["checks"]) == 1)
    g4 = rb.evaluate_gate(dict(m, connectorVeto=True), spec_ok)
    check("门禁：连接器一票否决 → FAIL",
          not g4["passed"] and any("一票否决" in r for r in g4["reasons"]), g4["reasons"])
    g5 = rb.evaluate_gate({}, spec_ok)
    check("门禁：缺失指标按失败处理", not g5["passed"], g5["reasons"])

    # 3) CLI --gate：合成基准目录（复制 555 board + 自定义 spec）
    tmp = tempfile.mkdtemp(prefix="bench-gate-")
    try:
        bdir = os.path.join(tmp, "boards")
        bsub = os.path.join(bdir, "demo")
        os.makedirs(bsub)
        shutil.copy(BOARD, os.path.join(bsub, "board.json"))
        # 先算出 555 快照当前指标，用「宽松 spec」保证通过
        total, det = rb.score_board(os.path.join(bsub, "board.json"))
        cur = rb.extract_metrics(det)
        loose_spec = {"targetMetrics": {
            "drc": cur["drc"], "unrouted": cur["unrouted"],
            "decouplingRate": cur["decouplingRate"], "courtyardOverlap": cur["courtyardOverlap"],
            "edgeOkRate": cur["edgeOkRate"],
        }}
        with open(os.path.join(bsub, "spec.json"), "w", encoding="utf-8") as f:
            json.dump(loose_spec, f)
        p1 = subprocess.run([sys.executable, SCRIPT, bdir, "--gate"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
        check("CLI：门禁达标 → 退出码 0 且输出 PASS",
              p1.returncode == 0 and "[PASS] demo" in p1.stdout, p1.stdout[-300:])

        # 严格 spec → 失败退出码 1
        strict_spec = {"targetMetrics": {"drc": 0, "unrouted": 0, "decouplingRate": 1.0}}
        with open(os.path.join(bsub, "spec.json"), "w", encoding="utf-8") as f:
            json.dump(strict_spec, f)
        p2 = subprocess.run([sys.executable, SCRIPT, bdir, "--gate"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
        check("CLI：门禁不达标 → 退出码 1 且输出 FAIL",
              p2.returncode == 1 and "[FAIL] demo" in p2.stdout, p2.returncode)

        # 非严格模式：门禁失败也返回 0
        p3 = subprocess.run([sys.executable, SCRIPT, bdir], capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
        check("CLI：不带 --gate 时门禁失败仍返回 0", p3.returncode == 0)

        # 基线回退：构造更高基线分 → 回退且 --gate 退出码 1
        base_path = os.path.join(tmp, "base.json")
        with open(base_path, "w", encoding="utf-8") as f:
            json.dump({"demo": {"total": total + 5.0}}, f)
        p4 = subprocess.run([sys.executable, SCRIPT, bdir, "--baseline", base_path, "--gate"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
        saved = json.load(open(os.path.join(bdir, "_last_benchmark.json"), encoding="utf-8"))
        check("CLI：相对基线回退 → 标记 regression 且退出码 1",
              p4.returncode == 1 and saved["demo"]["regression"] is True
              and saved["demo"]["baselineDelta"] == -5.0 and "回退" in p4.stdout,
              saved["demo"].get("baselineDelta"))
        # 相同基线：不判回退
        with open(base_path, "w", encoding="utf-8") as f:
            json.dump({"demo": {"total": total}}, f)
        p5 = subprocess.run([sys.executable, SCRIPT, bdir, "--baseline", base_path, "--gate"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
        saved5 = json.load(open(os.path.join(bdir, "_last_benchmark.json"), encoding="utf-8"))
        check("CLI：与基线持平不判回退", saved5["demo"]["regression"] is False, saved5["demo"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
