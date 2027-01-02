#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-check-interfaces.py —— 连接器接口检查回归测试。

覆盖：规则读取、连接器识别（edge/header）、555 基准通过、rotation=180 触发一票否决、
      插拔路径被器件挡住、score-board 门禁集成（不改加权总分）、CLI 退出码。

用法：python tests/test-check-interfaces.py
"""
import copy
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
RULES = os.path.join(ROOT, "rules")
BOARD = os.path.join(ROOT, "tests", "boards", "555-breath", "board.json")

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

spec = importlib.util.spec_from_file_location("check_interfaces", os.path.join(SCRIPTS, "check-interfaces.py"))
iface = importlib.util.module_from_spec(spec)
spec.loader.exec_module(iface)

spec2 = importlib.util.spec_from_file_location("score_board_mod", os.path.join(SCRIPTS, "score-board.py"))
score_mod = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(score_mod)

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def base_board():
    with open(BOARD, "r", encoding="utf-8") as f:
        return json.load(f)


def synthetic_blocker_board():
    """1000x1000 板；USB-C 在 y=300 处开口朝下（-Y），前沿到板边 270mil 走廊里放了 R9。"""
    return {
        "components": [
            {"designator": "J1", "footprint": "USB-C-SMD_TYPE-C-16PIN", "x": 500, "y": 300, "rotation": 0},
            {"designator": "R9", "footprint": "R0603", "x": 500, "y": 120, "rotation": 0},
        ],
        "pads": [
            {"designator": "J1", "x": 450, "y": 300, "w": 20, "h": 60, "net": "GND"},
            {"designator": "J1", "x": 550, "y": 300, "w": 20, "h": 60, "net": "VBUS"},
            {"designator": "R9", "x": 480, "y": 120, "w": 30, "h": 30, "net": "A"},
            {"designator": "R9", "x": 520, "y": 120, "w": 30, "h": 30, "net": "B"},
        ],
        "boardOutline": [{"layer": 11, "polygon": ["R", 0, 0, 1000, 1000, 0, 0], "closed": True}],
    }


def main():
    # 1) 规则读取（来自 design-rules.yaml）
    r = iface.load_connector_rules()
    check("规则：mating_clearance 12mm → 472.44mil", abs(r["mating_clearance_mil"] - 12.0 / 0.0254) < 0.01,
          round(r["mating_clearance_mil"], 2))
    check("规则：edge 关键词含 USB/TYPE-C，header 含 HDR/XH2.54",
          "USB" in r["edge_keywords"] and "TYPE-C" in r["edge_keywords"]
          and "HDR" in r["header_keywords"] and "XH2.54" in r["header_keywords"])
    check("规则：header_max_edge_mil=500 / edge_margin_max_mil=80",
          r["header_max_edge_mil"] == 500 and r["edge_margin_max_mil"] == 80)

    # 2) 555 基准：J1 板边连接器通过，J2 排针通过，无否决
    board = base_board()
    res = iface.check_interfaces(board)
    by_des = {c["designator"]: c for c in res["connectors"]}
    check("555：识别 2 个连接器（J1 edge / J2 header）",
          res["connectorCount"] == 2 and by_des["J1"]["kind"] == "edge" and by_des["J2"]["kind"] == "header",
          {k: v["kind"] for k, v in by_des.items()})
    check("555：J1 开口朝下（0,-1）且朝板边 → pass",
          by_des["J1"]["opening"] == [0.0, -1.0] and by_des["J1"]["orientationOk"] is True
          and by_des["J1"]["status"] == "pass", by_des["J1"].get("issues"))
    check("555：整体无否决、无违规", res["veto"] is False and len(res["violations"]) == 0)

    # 3) 把 J1 转 180°（开口朝板内）→ 一票否决 orientation
    bad = copy.deepcopy(board)
    for c in bad["components"]:
        if c["designator"] == "J1":
            c["rotation"] = 180
    res_bad = iface.check_interfaces(bad)
    j1bad = {c["designator"]: c for c in res_bad["connectors"]}["J1"]
    check("旋转 180°：J1 开口 (0,1) → veto orientation",
          res_bad["veto"] is True and j1bad["status"] == "veto"
          and any(v["type"] == "orientation" and v["designator"] == "J1" for v in res_bad["violations"]),
          res_bad["violations"])

    # 4) 插拔走廊被挡：R9 在 J1 前沿到板边之间 → veto blocked
    syn = synthetic_blocker_board()
    res_blk = iface.check_interfaces(syn)
    j1blk = {c["designator"]: c for c in res_blk["connectors"]}["J1"]
    check("走廊被挡：J1 检出 blocked 且 blockedBy 含 R9",
          res_blk["veto"] is True and j1blk["status"] == "veto"
          and "R9" in (j1blk.get("blockedBy") or []),
          {"blockedBy": j1blk.get("blockedBy"), "issues": j1blk.get("issues")})
    # 4b) 去掉挡路器件后应通过（R9 移到走廊外）
    syn2 = synthetic_blocker_board()
    for c in syn2["components"]:
        if c["designator"] == "R9":
            c["x"], c["y"] = 900, 900
    for p in syn2["pads"]:
        if p["designator"] == "R9":
            p["x"] = 880 if p["x"] < 500 else 920
            p["y"] = 900
    res_ok = iface.check_interfaces(syn2)
    check("走廊清空后：无 veto", res_ok["veto"] is False, res_ok["violations"])

    # 5) 无板框：不否决，给 warn 提示无法检查
    nop = synthetic_blocker_board()
    nop["boardOutline"] = []
    res_nop = iface.check_interfaces(nop)
    check("无板框：不误杀（veto=False）且有 no-board-outline 提醒",
          res_nop["veto"] is False
          and any(w["type"] == "no-board-outline" for w in res_nop["warnings"]),
          res_nop["warnings"])

    # 6) score-board 集成：555 总分不变（55.0）且门禁通过；转 180° 后总分仍 55.0 但 gate=veto
    total, detail = score_mod.score(board)
    check("score：555 总分仍 55.0 且 gate=pass",
          total == 55.0 and detail["_summary"]["gate"] == "pass"
          and detail["interfaces"]["veto"] is False, (total, detail["_summary"].get("gate")))
    total_bad, detail_bad = score_mod.score(bad)
    check("score：旋转 180° 后总分仍 55.0（不占权重）但 gate=veto",
          total_bad == 55.0 and detail_bad["_summary"]["gate"] == "veto"
          and detail_bad["_summary"]["veto"] is True, (total_bad, detail_bad["_summary"].get("gate")))
    report_bad = score_mod.render_report(total_bad, detail_bad)
    check("score 报告：含「一票否决」与 J1", "一票否决" in report_bad and "J1" in report_bad)
    report_ok = score_mod.render_report(total, detail)
    check("score 报告：通过时显示门禁通过", "门禁（连接器朝向/插拔净空）：通过" in report_ok)

    # 7) CLI 退出码：通过=0，否决=1
    with tempfile.TemporaryDirectory() as tmp:
        bad_path = os.path.join(tmp, "bad.json")
        with open(bad_path, "w", encoding="utf-8") as f:
            json.dump(bad, f, ensure_ascii=False)
        p_ok = subprocess.run([sys.executable, os.path.join(SCRIPTS, "check-interfaces.py"), BOARD],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        p_bad = subprocess.run([sys.executable, os.path.join(SCRIPTS, "check-interfaces.py"), bad_path, "--json"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("CLI：555 通过 → 退出码 0", p_ok.returncode == 0, p_ok.returncode)
        check("CLI：旋转 180° → 退出码 1 且输出含 veto", p_bad.returncode == 1 and '"veto": true' in p_bad.stdout,
              p_bad.returncode)

    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
