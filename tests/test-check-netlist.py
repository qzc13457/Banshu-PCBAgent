#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-check-netlist.py —— 原理图/网表层检查回归测试。

覆盖：Demo 三源（.enet + board.json + BOM）通过、单点网络、重复位号、命名冲突/别名拆分、
      未配对差分、自动命名提醒、原理图↔PCB 差异（缺器件/网络成员）、BOM 位号不一致、CLI 退出码。

用法：python tests/test-check-netlist.py
"""
import copy
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
FIX = os.path.join(HERE, "fixtures", "deliverables")
BOARD = os.path.join(HERE, "boards", "555-breath", "board.json")
ENET = os.path.join(FIX, "555_Netlist.enet")
BOM = os.path.join(FIX, "555_BOM.csv")

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
spec = importlib.util.spec_from_file_location("check_netlist", os.path.join(SCRIPTS, "check-netlist.py"))
netmod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(netmod)

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def base_board():
    with open(BOARD, "r", encoding="utf-8") as f:
        return json.load(f)


def has_error(res, etype):
    return any(e.get("type") == etype for e in res["errors"])


def has_warning(res, wtype):
    return any(w.get("type") == wtype for w in res["warnings"])


def main():
    # 1) Demo 三源全量：通过 + 原理图↔PCB 完全一致 + BOM 匹配
    res = netmod.run_checks(schematic=ENET, snapshot=BOARD, bom=BOM)
    check("Demo 三源：ok 且 0 错误", res["ok"] and len(res["errors"]) == 0, res["errors"])
    check("Demo：统计 15 器件 / 12 网络 / 12 空引脚",
          res["stats"] == {"components": 15, "nets": 12, "emptyPins": 12, "singlePinNets": 0}, res["stats"])
    check("Demo：原理图↔PCB 一致", res["diff"]["consistent"] and not res["diff"]["netMismatches"]
          and not res["diff"]["onlyInSchematic"] and not res["diff"]["onlyInPcb"])
    check("Demo：BOM 核对（15 位号 / LCSC 列）",
          res["bom"]["count"] == 14 and len(res["bom"]["designators"]) == 15 and res["bom"]["lcscCol"] == "Supplier Part",
          res["bom"])
    check("Demo：仅 1 条提醒（12 个未连网络引脚汇总到 J1/U1）",
          len(res["warnings"]) == 1 and res["warnings"][0]["type"] == "unconnected-pins"
          and "J1:10" in res["warnings"][0]["detail"], res["warnings"])

    # 2) 单点网络
    b = base_board()
    b["pads"].append({"designator": "C1", "padNumber": "99", "net": "FLOAT_ME", "x": 0, "y": 0, "w": 10, "h": 10})
    r = netmod.run_checks(snapshot=_write_tmp(b))
    check("单点网络 → error single-pin-net", not r["ok"] and has_error(r, "single-pin-net")
          and "FLOAT_ME" in json.dumps(r["errors"], ensure_ascii=False), r["errors"])

    # 3) 重复位号
    b = base_board()
    b["components"].append({"designator": "C1", "footprint": "C0603", "x": 0, "y": 0, "rotation": 0})
    r = netmod.run_checks(snapshot=_write_tmp(b))
    check("重复位号 → error duplicate-designator", has_error(r, "duplicate-designator") and "C1" in json.dumps(r["errors"]))

    # 4) 命名冲突 + 别名拆分 + 未配对差分 + 自动命名
    b = base_board()
    b["pads"] += [
        {"designator": "C1", "padNumber": "91", "net": "vbus", "x": 0, "y": 0, "w": 10, "h": 10},
        {"designator": "C2", "padNumber": "92", "net": "VBUS", "x": 0, "y": 0, "w": 10, "h": 10},
        {"designator": "C1", "padNumber": "93", "net": "3V3", "x": 0, "y": 0, "w": 10, "h": 10},
        {"designator": "C2", "padNumber": "94", "net": "3V3", "x": 0, "y": 0, "w": 10, "h": 10},
        {"designator": "C1", "padNumber": "95", "net": "3.3V", "x": 0, "y": 0, "w": 10, "h": 10},
        {"designator": "C2", "padNumber": "96", "net": "3.3V", "x": 0, "y": 0, "w": 10, "h": 10},
        {"designator": "C1", "padNumber": "97", "net": "USB_P", "x": 0, "y": 0, "w": 10, "h": 10},
        {"designator": "C2", "padNumber": "98", "net": "USB_P", "x": 0, "y": 0, "w": 10, "h": 10},
        {"designator": "C1", "padNumber": "89", "net": "NET5", "x": 0, "y": 0, "w": 10, "h": 10},
        {"designator": "C2", "padNumber": "90", "net": "NET5", "x": 0, "y": 0, "w": 10, "h": 10},
    ]
    r = netmod.run_checks(snapshot=_write_tmp(b))
    check("命名冲突：vbus vs VBUS → error", has_error(r, "net-name-collision"))
    check("别名拆分：3V3 与 3.3V 同时存在 → error alias-split", has_error(r, "alias-split"))
    check("差分未配对：USB_P 缺 USB_N → warn diff-unpaired", has_warning(r, "diff-unpaired"))
    check("自动命名：NET5 → warn auto-net-name", has_warning(r, "auto-net-name"))
    check("地命名规范：未误报正常网络", not has_warning(r, "ground-name"))

    # 5) 原理图↔PCB 差异
    b = base_board()
    # 删掉一个器件 C3 及其焊盘；把 R1 的 GND 焊盘网络改掉 → 缺器件 + 网络成员不一致
    b["components"] = [c for c in b["components"] if c["designator"] != "C3"]
    b["pads"] = [p for p in b["pads"] if p["designator"] != "C3"]
    for p in b["pads"]:
        if p["designator"] == "R1" and p["net"] == "GND":
            p["net"] = "VCC_BAD"
    r = netmod.run_checks(schematic=ENET, snapshot=_write_tmp(b))
    check("PCB 缺器件 C3 → error diff-missing-on-pcb", has_error(r, "diff-missing-on-pcb"))
    check("网络成员不一致：GND 缺 R1 / VCC_BAD 多出 → error",
          has_error(r, "diff-net-members") and has_error(r, "diff-net-extra-on-pcb"), r["errors"][:4])
    check("diff 汇总 netMismatches 非空且标 inconsistent",
          r["diff"]["consistent"] is False and len(r["diff"]["netMismatches"]) >= 1
          and "C3" in r["diff"]["onlyInSchematic"], r["diff"].get("onlyInSchematic"))

    # 6) BOM 位号不一致 + 缺 LCSC
    with tempfile.TemporaryDirectory() as tmp:
        bad_bom = os.path.join(tmp, "bad_bom.csv")
        with open(bad_bom, "w", encoding="utf-8") as f:
            f.write("No.\tQuantity\tComment\tDesignator\tFootprint\tSupplier Part\n")
            f.write("1\t1\t10uF\tC1\tC0603\tC15415\n")
            f.write("2\t1\t100nF\tC2\tC0603\tBADLCSC\n")
            f.write("3\t1\t1uF\tX99\tC0603\tC466770\n")
        r = netmod.run_checks(snapshot=BOARD, bom=bad_bom)
        check("BOM：缺 LCSC 编号 → error bom", has_error(r, "bom"))
        check("BOM：X99 仅 BOM 有 / 其余仅设计有 → error bom-only + design-only",
              has_error(r, "bom-only") and has_error(r, "design-only"), r["errors"][:3])

    # 7) CLI 退出码
    with tempfile.TemporaryDirectory() as tmp:
        bad_snap = _write_tmp(b, tmp)
        p_ok = subprocess.run([sys.executable, os.path.join(SCRIPTS, "check-netlist.py"),
                               "--schematic", ENET, "--snapshot", BOARD, "--bom", BOM],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        p_bad = subprocess.run([sys.executable, os.path.join(SCRIPTS, "check-netlist.py"),
                                "--schematic", ENET, "--snapshot", bad_snap, "--json"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("CLI：Demo 三源 → 退出码 0", p_ok.returncode == 0, p_ok.returncode)
        check("CLI：差异板 → 退出码 1 且输出 JSON 含 diff",
              p_bad.returncode == 1 and '"consistent": false' in p_bad.stdout, p_bad.returncode)

    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


def _write_tmp(obj, tmp=None):
    if tmp is None:
        tmp = tempfile.mkdtemp(prefix="netlist-test-")
    path = os.path.join(tmp, "board-%d.json" % (abs(hash(json.dumps(obj, sort_keys=True, default=str))) % 100000))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    return path


if __name__ == "__main__":
    sys.exit(main())
