#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-design-calc.py —— 设计前置计算器回归测试。

覆盖：载流→线宽（外层/内层/2oz/大电流提示）、过孔（载流+热+阵列）、电源预算、
      微带/带状/差分阻抗估算与反推线宽（preset usb2）、CLI JSON。

用法：python tests/test-design-calc.py
"""
import importlib.util
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
spec = importlib.util.spec_from_file_location("design_calc", os.path.join(SCRIPTS, "design-calc.py"))
dc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dc)

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def main():
    # 1) 线宽
    r = dc.calc_trace_width(1.0)
    check("1A 外层：IPC≈11.83 / 表≈11.77 / 推荐 12mil(0.305mm)",
          abs(r["ipc_width_mil"] - 11.83) < 0.15 and abs(r["table_width_mil"] - 11.77) < 0.15
          and r["recommended_mil"] == 12 and r["recommended_mm"] == 0.305, r)
    r3 = dc.calc_trace_width(3.0)
    check("3A 外层：≈54mil（公式 53.8 / 表 53.9）",
          r3["recommended_mil"] == 54 and 53 <= r3["ipc_width_mil"] <= 55
          and 53 <= r3["table_width_mil"] <= 55, r3)
    r3i = dc.calc_trace_width(3.0, layer="inner")
    check("3A 内层：显著加宽（推荐≥100mil，表值=外层/0.5）",
          r3i["recommended_mil"] >= 100 and abs(r3i["table_width_mil"] - r3["table_width_mil"] * 2) < 0.2
          and any("内层" in n for n in r3i["notes"]), r3i)
    r2oz = dc.calc_trace_width(3.0, oz=2.0)
    check("3A 2oz：线宽约减半（27mil 左右）",
          26 <= r2oz["recommended_mil"] <= 29 and r2oz["recommended_mil"] < r3["recommended_mil"], r2oz)
    r5 = dc.calc_trace_width(5.0)
    check("5A：>3A 给出铺铜/加厚铜提示", any("铺铜" in n for n in r5["notes"]), r5["notes"])

    # 2) 过孔
    v = dc.calc_vias(current=3.0)
    check("3A 过孔：载流 3 / 热 0 / 阵列最小 4 → 推荐 4",
          v["count_by_current"] == 3 and v["count_by_thermal"] == 0 and v["recommended"] == 4, v)
    v2 = dc.calc_vias(current=2.0, power_w=1.5, dt_max_c=40.0, rth_per_via_c_w=80.0)
    check("2A+1.5W：热 3 孔 / 载流 2 → 推荐 max(3,2,4)=4",
          v2["count_by_current"] == 2 and v2["count_by_thermal"] == 3 and v2["recommended"] == 4, v2)
    v3 = dc.calc_vias(current=2.0, power_w=4.0, dt_max_c=40.0)
    check("2A+4W：热 8 孔 → 推荐 8（热受限）",
          v3["count_by_thermal"] == 8 and v3["recommended"] == 8, v3)

    # 3) 电源预算
    pb = dc.calc_power_budget(5.0, ["3.3V:0.5", "灯带:5V:2"], efficiency=0.85)
    check("电源预算：输出 11.65W / 输入 13.706W / 输入电流 2.741A",
          pb["total_output_w"] == 11.65 and pb["input_power_w"] == 13.706 and pb["input_current_a"] == 2.741, pb)
    check("电源预算：输入主干建议线宽≥40mil、过孔 4 个",
          pb["suggestion"]["trace_mil"] == 48 and pb["suggestion"]["vias"] == 4, pb["suggestion"])
    check("负载解析：带单位写法与命名", pb["loads"][0]["name"] == "L1" and pb["loads"][1]["name"] == "灯带"
          and pb["loads"][0]["power_w"] == 1.65 and pb["loads"][1]["power_w"] == 10.0, pb["loads"])

    # 4) 阻抗
    ms = dc.calc_impedance("microstrip", 0.35, 0.2, 4.2)
    check("微带 0.35/0.2/4.2：Z0≈54Ω，er_eff≈3.17",
          abs(ms["impedance_ohm"] - 54.04) < 0.3 and abs(ms["er_eff"] - 3.171) < 0.02, ms)
    df = dc.calc_impedance("diff", 0.35, 0.2, 4.2, spacing=0.2)
    check("差分 0.35/0.2 间距 0.2：Zdiff≈88.2Ω",
          abs(df["impedance_ohm"] - 88.21) < 0.5 and abs(df["singleEndedZ0_ohm"] - 54.04) < 0.5, df)
    usb = dc.calc_impedance("diff", None, 0.2, 4.2, spacing=0.2, target=90.0)
    check("USB 90Ω 反推线宽≈0.338mm，回代 Zdiff≈90",
          abs(usb["suggestedWidthMm"] - 0.338) < 0.01 and abs(usb["impedance_ohm"] - 90.0) < 0.3, usb)
    sl = dc.calc_impedance("stripline", 0.2, 0.4, 4.2, thickness=0.035)
    check("带状线 0.2 / 间距 0.4 / t0.035：Z0≈42.3Ω", abs(sl["impedance_ohm"] - 42.28) < 0.5, sl)
    ms50 = dc.calc_impedance("microstrip", None, 0.2, 4.2, target=50.0)
    check("微带 50Ω 反推线宽后回代误差 <0.5Ω",
          ms50.get("suggestedWidthMm") and abs(ms50["impedance_ohm"] - 50.0) < 0.5, ms50)
    try:
        dc.calc_impedance("diff", 0.35, 0.2, 4.2, spacing=None)
        check("diff 缺 spacing 应报错", False)
    except Exception:
        check("diff 缺 spacing 应报错", True)

    # 5) CLI JSON
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, "design-calc.py"),
                        "trace-width", "--current", "1", "--json"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    ok_json = False
    try:
        ok_json = json.loads(p.stdout)["recommended_mil"] == 12
    except Exception:
        pass
    check("CLI：trace-width --json 可解析且 1A→12mil", p.returncode == 0 and ok_json, p.stdout[:80])
    p2 = subprocess.run([sys.executable, os.path.join(SCRIPTS, "design-calc.py"),
                         "impedance", "--type", "diff", "--preset", "usb2", "--height", "0.2",
                         "--spacing", "0.2", "--json"],
                        capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("CLI：impedance --preset usb2 退出码 0 且反推线宽 0.338",
          p2.returncode == 0 and '"suggestedWidthMm": 0.338' in p2.stdout, p2.stdout[:100])

    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
