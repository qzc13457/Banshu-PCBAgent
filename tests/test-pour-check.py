#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-pour-check.py —— check-pour.py 铺铜检查回归。

覆盖：孤岛检测（其它网络焊盘墙把铺铜切开）、热焊盘连接不足（单边/0 边）、正常铺铜通过、
DRC 语义类（Island / Thermal）计入、CLI 退出码与 --json。

用法：python tests/test-pour-check.py
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "scripts", "check-pour.py")

spec = importlib.util.spec_from_file_location("check_pour_mod", SCRIPT)
cp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cp)

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def pad(des, num, net, x, y, w=40, h=40, layer=1):
    return {"designator": des, "padNumber": str(num), "net": net, "x": x, "y": y, "w": w, "h": h, "layer": layer}


def mk_board(regions, pads, tracks=None, vias=None, drc=None):
    return {"project": {"name": "pour-test"}, "regions": regions, "pads": pads,
            "tracks": tracks or [], "vias": vias or [], "drc": drc}


GND_POUR = {"layer": 1, "net": "GND", "x": 0, "y": 0, "w": 1000, "h": 1000}


def test_island():
    # 竖直焊盘墙（VBUS）把铺铜切成左右两块；右侧没有同网对象 → 孤岛
    pads = [pad("C1", 1, "GND", 200, 500), pad("C2", 2, "VBUS", 400, 500)]
    for i, y in enumerate(range(20, 1000, 40)):
        pads.append(pad("U9", i, "VBUS", 500, y, 40, 40))
    board = mk_board([GND_POUR], pads)
    res = cp.check_board(board, pitch=20, clearance=8, min_island_cells=4)
    check("孤岛：检测到被焊盘墙切出的孤岛", res["counts"]["islands"] >= 1 and not res["ok"], res["counts"])
    check("孤岛：孤岛位于右半区（x>500）", all(x["at"]["x"] > 500 for x in res["issues"] if x["type"] == "island"),
          [x["at"] for x in res["issues"] if x["type"] == "island"])

    # 把左侧 GND 焊盘移到右侧 → 左侧变孤岛
    board2 = mk_board([GND_POUR], [pad("C1", 1, "GND", 800, 500)] +
                      [pad("U9", i, "VBUS", 500, y, 40, 40) for i, y in enumerate(range(20, 1000, 40))])
    res2 = cp.check_board(board2, pitch=20, clearance=8)
    check("孤岛：换边后孤岛出现在左侧（x<500）",
          res2["counts"]["islands"] >= 1 and all(x["at"]["x"] < 500 for x in res2["issues"] if x["type"] == "island"),
          [x["at"] for x in res2["issues"] if x["type"] == "island"])


def test_thermal():
    # GND 焊盘 A 的 N/E/S 三面被 VBUS 焊盘堵住，仅西侧有铜 → 单边热连接不足
    pads = [
        pad("C1", 1, "GND", 300, 300, 40, 40),
        pad("U1", 1, "VBUS", 300, 345, 40, 40),   # 北
        pad("U1", 2, "VBUS", 345, 300, 40, 40),   # 东
        pad("U1", 3, "VBUS", 300, 255, 40, 40),   # 南
        pad("C2", 1, "GND", 100, 300, 40, 40),    # 左侧同网，使西侧铜区连通
    ]
    board = mk_board([{"layer": 1, "net": "GND", "x": 0, "y": 0, "w": 1000, "h": 1000}], pads)
    res = cp.check_board(board, pitch=20, clearance=8)
    starved = [x for x in res["issues"] if x["type"] == "thermal"]
    check("热焊盘：检出单边连接（single-spoke）", len(starved) == 1 and starved[0]["openSides"] == 1 and
          starved[0]["severity"] == "single-spoke", starved)

    # 本体就是孤岛（无同网连通路径）→ 0 边连接 disconnected
    pads2 = [pad("C1", 1, "GND", 300, 300, 40, 40),
             pad("U1", 1, "VBUS", 300, 345, 40, 40),
             pad("U1", 2, "VBUS", 345, 300, 40, 40),
             pad("U1", 3, "VBUS", 300, 255, 40, 40),
             pad("U1", 4, "VBUS", 255, 300, 40, 40)]
    res2 = cp.check_board(mk_board([{"layer": 1, "net": "GND", "x": 0, "y": 0, "w": 1000, "h": 1000}], pads2), pitch=20, clearance=8)
    st2 = [x for x in res2["issues"] if x["type"] == "thermal"]
    check("热焊盘：四面包围→0 边（disconnected）",
          any(x["openSides"] == 0 and x["severity"] == "disconnected" for x in st2), st2)


def test_clean():
    pads = [pad("C1", 1, "GND", 200, 500), pad("C2", 1, "GND", 700, 500),
            pad("R1", 1, "VBUS", 450, 300, 30, 30)]
    board = mk_board([GND_POUR], pads)
    res = cp.check_board(board, pitch=20, clearance=8)
    check("正常铺铜：无孤岛/无热连接不足 → ok", res["ok"] and res["counts"]["islands"] == 0 and
          res["counts"]["starvedPads"] == 0, res["counts"])


def test_drc_and_cli():
    pads = [pad("C1", 1, "GND", 200, 500)]
    drc = {"state": "failed", "totalCount": 1, "violations": [
        {"errorType": "Island Copper", "ruleName": "Island", "obj1Type": "Region", "position": {"x": 800, "y": 800}},
    ]}
    board = mk_board([GND_POUR], pads, drc=drc)
    res = cp.check_board(board)
    check("DRC：识别 Island 语义类并判不通过", res["counts"]["drcIsland"] == 1 and not res["ok"], res["counts"])

    tmp = tempfile.mkdtemp(prefix="pour-test-")
    good = os.path.join(tmp, "good.json")
    bad = os.path.join(tmp, "bad.json")
    json.dump(mk_board([GND_POUR], pads), open(good, "w", encoding="utf-8"))
    json.dump(board, open(bad, "w", encoding="utf-8"))
    p_good = subprocess.run([sys.executable, SCRIPT, good, "--json"], capture_output=True, text=True, encoding="utf-8")
    p_bad = subprocess.run([sys.executable, SCRIPT, bad], capture_output=True, text=True, encoding="utf-8")
    check("CLI：正常板退出码 0 且 JSON 可解析", p_good.returncode == 0 and json.loads(p_good.stdout)["ok"] is True,
          p_good.stdout[:120])
    check("CLI：有 DRC 孤岛的板退出码 1 且报告含提示", p_bad.returncode == 1 and "DRC 孤岛" in p_bad.stdout,
          p_bad.stdout[:200])

    # 空 regions：不报错，退出码 0，有提示
    empty = os.path.join(tmp, "empty.json")
    json.dump({"regions": [], "pads": []}, open(empty, "w", encoding="utf-8"))
    p_empty = subprocess.run([sys.executable, SCRIPT, empty], capture_output=True, text=True, encoding="utf-8")
    check("CLI：无铺铜区域时退出码 0 并提示先铺铜", p_empty.returncode == 0 and "pour-stitch" in p_empty.stdout,
          p_empty.stdout[:120])


def main():
    test_island()
    test_thermal()
    test_clean()
    test_drc_and_cli()
    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
