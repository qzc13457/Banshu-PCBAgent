#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-match-length.py —— match-length.py 等长/差分检查与补偿计划回归。

覆盖：差分对自动配对（_P/_N 与 +/-）、skew 判定与门禁退出码、过孔数不等、蛇形补偿计划
（新增长度≈skew、45° 折线、节距 ≥3W、bbox 合理）、较短网络为 P 时同样生成计划、
未配对差分告警、--plan-out 输出、555 真实板冒烟。

用法：python tests/test-match-length.py
"""
import importlib.util
import json
import math
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "scripts", "match-length.py")
BOARD555 = os.path.join(ROOT, "tests", "boards", "555-breath", "board.json")

spec = importlib.util.spec_from_file_location("match_len_mod", SCRIPT)
ml = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ml)

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def track(net, x1, y1, x2, y2, w=8, layer=1):
    return {"net": net, "x1": x1, "y1": y1, "x2": x2, "y2": y2, "width": w, "layer": layer}


def test_check_and_plan():
    board = {
        "tracks": [track("D_P", 0, 0, 1600, 0), track("D_N", 0, 100, 1500, 100)],
        "vias": [{"x": 10, "y": 10, "d": 20, "net": "D_P"}, {"x": 20, "y": 20, "d": 20, "net": "D_P"},
                 {"x": 30, "y": 30, "d": 20, "net": "D_N"}, {"x": 40, "y": 40, "d": 20, "net": "D_N"}],
    }
    res = ml.check_board(board, tolerance=5.0, amplitude=30.0, spacing=24.0)
    check("配对：识别 1 对 D_P/D_N", res["pairCount"] == 1 and res["pairs"][0]["pair"] == ["D_P", "D_N"], res["pairs"])
    r = res["pairs"][0]
    check("判定：skew=100 超限（tol=5）且过孔数相等", abs(r["skewMil"] - 100) < 1e-6 and not r["ok"] and r["viaMatch"], r)
    plan = r.get("plan") or {}
    check("计划：为较短网络 D_N 生成蛇形补偿", r.get("shorterNet") == "D_N" and plan.get("feasible") is True and plan.get("add"),
          {k: plan.get(k) for k in ("feasible", "bumps", "amplitude", "pitch", "addedLength")})
    check("计划：新增长度≈100mil（误差 ≤ 2.5mil）", abs(plan["addedLength"] - 100) <= 2.5, plan.get("addedLength"))
    # 45° 折线：每段 dx/dy 绝对值相等或沿原方向
    segs = plan["add"]
    ok45 = True
    for s in segs:
        dx, dy = abs(s["x2"] - s["x1"]), abs(s["y2"] - s["y1"])
        if dx > 1e-3 and dy > 1e-3 and abs(dx - dy) > 0.05:
            ok45 = False
    check("计划：拐角全部 45°（无 90°/锐角）", ok45)
    # 节距 ≥ 3W（8mil → 24mil）
    check("计划：蛇形节距 ≥ 3×线宽", plan["pitch"] >= 3 * 8 - 1e-6, plan.get("pitch"))
    xs = [s["x1"] for s in segs] + [s["x2"] for s in segs]
    ys = [s["y1"] for s in segs] + [s["y2"] for s in segs]
    check("计划：蛇形在原线段 bbox 内（不跑出 0..1500）",
          min(xs) >= -1e-6 and max(xs) <= 1500 + 1e-6 and min(ys) >= 100 - 30.01 and max(ys) <= 100 + 30.01,
          {"minX": min(xs), "maxX": max(xs), "minY": min(ys), "maxY": max(ys)})
    # 应用计划后长度应变为 1600 左右
    new_len = sum(math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"]) for s in segs)
    check("计划：绕线后 D_N 总长 ≈ 1600mil", abs(new_len - 1600) <= 2.5, round(new_len, 2))

    # 较短网络是 P 的情况
    board2 = {"tracks": [track("USB_D+", 0, 0, 1500, 0), track("USB_D-", 0, 100, 1600, 100)], "vias": []}
    r2 = ml.check_board(board2)
    p2 = r2["pairs"][0]
    check("配对：+/- 后缀也能识别，且较短网络为 USB_D+ 时生成计划",
          p2["pair"] == ["USB_D+", "USB_D-"] and p2.get("shorterNet") == "USB_D+" and p2["plan"]["feasible"],
          {"pair": p2["pair"], "shorter": p2.get("shorterNet")})


def test_via_mismatch_and_warnings():
    board = {"tracks": [track("A_P", 0, 0, 500, 0), track("A_N", 0, 50, 500, 50)],
             "vias": [{"x": 1, "y": 1, "d": 20, "net": "A_P"}, {"x": 2, "y": 2, "d": 20, "net": "A_P"},
                      {"x": 3, "y": 3, "d": 20, "net": "A_N"}]}
    res = ml.check_board(board)
    r = res["pairs"][0]
    check("过孔：P/N 过孔数不等 → viaMatch=False 且不通过", r["viaMatch"] is False and not r["ok"], r.get("vias"))
    board_w = {"tracks": [track("RX_P", 0, 0, 500, 0)], "vias": []}
    resw = ml.check_board(board_w)
    check("告警：未配对差分网络 RX_P 被提示", any("RX_P" in w for w in resw["warnings"]) and not resw["ok"], resw["warnings"])

    # 等长且过孔相等 → 通过
    board_ok = {"tracks": [track("B_P", 0, 0, 500, 0), track("B_N", 0, 50, 500, 50)], "vias": []}
    res_ok = ml.check_board(board_ok)
    check("通过：等长且无过孔差异 → ok", res_ok["ok"] is True, res_ok)


def test_cli():
    tmp = tempfile.mkdtemp(prefix="len-test-")
    bad = os.path.join(tmp, "bad.json")
    good = os.path.join(tmp, "good.json")
    plan_out = os.path.join(tmp, "plan.json")
    json.dump({"tracks": [track("D_P", 0, 0, 1600, 0), track("D_N", 0, 100, 1500, 100)], "vias": []},
              open(bad, "w", encoding="utf-8"))
    json.dump({"tracks": [track("D_P", 0, 0, 1500, 0), track("D_N", 0, 100, 1500, 100)], "vias": []},
              open(good, "w", encoding="utf-8"))

    p1 = subprocess.run([sys.executable, SCRIPT, bad, "--check", "--plan-out", plan_out, "--json"],
                        capture_output=True, text=True, encoding="utf-8")
    p2 = subprocess.run([sys.executable, SCRIPT, good, "--check"], capture_output=True, text=True, encoding="utf-8")
    check("CLI：超差板 --check 退出码 1", p1.returncode == 1, p1.returncode)
    check("CLI：等长板 --check 退出码 0", p2.returncode == 0, p2.returncode)
    plan_exists = os.path.exists(plan_out)
    plan_data = json.load(open(plan_out, encoding="utf-8")) if plan_exists else {}
    check("CLI：--plan-out 写出补偿计划（含 delete/add）",
          plan_exists and len(plan_data.get("plans", [])) == 1 and plan_data["plans"][0]["add"] and plan_data["plans"][0]["delete"],
          list(plan_data.keys()))

    # 555 基准板：无差分对也不应崩
    p3 = subprocess.run([sys.executable, SCRIPT, BOARD555], capture_output=True, text=True, encoding="utf-8")
    check("555 板：可运行且退出码 0", p3.returncode == 0 and "未识别到差分对" in p3.stdout, p3.stdout[:100])


def main():
    test_check_and_plan()
    test_via_mismatch_and_warnings()
    test_cli()
    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
