#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/test-panel-plan.py —— 拼板规划回归测试。"""
import importlib.util
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
BOARD = os.path.join(HERE, "boards", "555-breath", "board.json")
spec = importlib.util.spec_from_file_location("panel_plan", os.path.join(SCRIPTS, "panel-plan.py"))
pp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pp)

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def main():
    # 1) snapshot 推导板尺寸：555 = 1000×1100mil = 25.4×27.94mm
    w, h = pp.snapshot_board_size_mm(BOARD)
    check("snapshot 推导板尺寸 25.4×27.94mm", abs(w - 25.4) < 0.01 and abs(h - 27.94) < 0.01, (w, h))

    # 2) 2×2 V-cut：纵向板 → 工艺边在左右，面板 = 60.8 × 55.88
    res = pp.plan_panel(25.4, 27.94, qty=4, cols=2, rows=2, method="vcut")
    check("2×2 V-cut：面板 60.8×55.88，工艺边左右",
          abs(res["panelWidthMm"] - 60.8) < 0.01 and abs(res["panelHeightMm"] - 55.88) < 0.01
          and res["railsOnLongSide"] == "vertical", (res["panelWidthMm"], res["panelHeightMm"]))
    check("2×2：V-cut 线 1 竖 + 1 横，Mark 点 3 个",
          len(res["vcutLines"]) == 2 and len(res["fiducials"]) == 3
          and any(l["type"] == "vertical" and abs(l["x"] - 30.4) < 0.01 for l in res["vcutLines"]), res["vcutLines"])
    check("2×2：板阵列起点 (5,0) 且第二列 x=30.4",
          res["boards"][0]["x"] == 5.0 and res["boards"][0]["y"] == 0.0
          and abs(res["boards"][1]["x"] - 30.4) < 0.01, res["boards"][:2])

    # 3) 横向板 → 工艺边在上下
    res2 = pp.plan_panel(40, 20, qty=2, cols=2, rows=1, method="vcut")
    check("横向板：工艺边在上下，面板 80×30",
          res2["railsOnLongSide"] == "horizontal" and res2["panelWidthMm"] == 80.0 and res2["panelHeightMm"] == 30.0,
          (res2["panelWidthMm"], res2["panelHeightMm"]))

    # 4) CNC 间隙与告警
    res3 = pp.plan_panel(25.4, 27.94, qty=2, cols=2, rows=1, method="cnc", gap=2.0)
    check("CNC：板间距 2mm 计入面板（宽 = 10 + 2×25.4 + 2 = 62.8）",
          abs(res3["panelWidthMm"] - 62.8) < 0.01 and res3["boards"][1]["x"] == 32.4 and res3["vcutLines"] == [],
          (res3["panelWidthMm"], res3["boards"][:2]))
    res4 = pp.plan_panel(25.4, 27.94, qty=1, rail_width=1.0)
    check("工艺边 1mm 超出 3~8mm → 告警", any("工艺边" in x for x in res4["warnings"]), res4["warnings"])

    # 5) 自动选优：qty=4 应选面积最小的方案且联数 ≥ 4
    res5 = pp.plan_panel(25.4, 27.94, qty=4)
    check("自动选优：联数≥4、面板面积最小（4×1=111.6×27.94）",
          res5["boardCount"] >= 4 and abs(res5["panelWidthMm"] - 111.6) < 1e-6
          and abs(res5["panelHeightMm"] - 27.94) < 1e-6, (res5["cols"], res5["rows"], res5["panelWidthMm"], res5["panelHeightMm"]))

    # 6) CLI 正常返回
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, "panel-plan.py"),
                        "--snapshot", BOARD, "--qty", "4", "--json"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("CLI：退出码 0 且输出含 25.4", p.returncode == 0 and "25.4" in p.stdout, p.returncode)

    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
