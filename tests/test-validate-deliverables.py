#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-validate-deliverables.py —— 交付验收升级回归测试。

覆盖：Demo 全套验收通过、Gerber 逐层解析（GKO 尺寸/光圈/图元）、Excellon 钻孔解析、
      空铜层/铜层出板框报错、空 PTH 报错、坐标文件好坏例、snapshot 位号不一致报错、CLI 退出码。

用法：python tests/test-validate-deliverables.py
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
FIX = os.path.join(HERE, "fixtures", "deliverables")
GERBER = os.path.join(FIX, "555_Gerber.zip")
BOM = os.path.join(FIX, "555_BOM.csv")
ENET = os.path.join(FIX, "555_Netlist.enet")
BOARD = os.path.join(HERE, "boards", "555-breath", "board.json")

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
spec = importlib.util.spec_from_file_location("validate_mod", os.path.join(SCRIPTS, "validate-deliverables.py"))
val = importlib.util.module_from_spec(spec)
spec.loader.exec_module(val)

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def gko_text():
    return "%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.25*%\nG54D10*\nG01X0Y0D02*\nG01X1000000Y0D01*\nG01X1000000Y1000000D01*\nG01X0Y1000000D01*\nG01X0Y0D01*\nM02*\n"


def gtl_text(max_x_mm=10.0):
    x = int(max_x_mm * 100000)
    return f"%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.2*%\nG54D10*\nG01X100000Y100000D02*\nG01X{x}Y500000D01*\nM02*\n"


def make_zip(path, entries):
    with zipfile.ZipFile(path, "w") as z:
        for name, text in entries.items():
            z.writestr(name, text)


def main():
    # 1) Demo 全套验收
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, "validate-deliverables.py"),
                        "--gerber", GERBER, "--bom", BOM, "--netlist", ENET, "--snapshot", BOARD],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = p.stdout
    check("Demo 全套：退出码 0 且结论通过", p.returncode == 0 and "可交付" in out, p.returncode)
    check("报告含 Gerber 内容复核表与板框尺寸 25.4×27.94",
          "Gerber 内容复核" in out and "25.4 × 27.94 mm" in out)
    check("报告含钻孔复核（PTH 26 / NPTH 2 / 最小孔径 0.305）",
          "PTH 总孔数 26 / NPTH 总孔数 2" in out and "0.305" in out)
    check("报告列出逐层包围盒（GLT/GBL/GTO/GTS/GTP/GBO 行）",
          all(f"| {e} |" in out for e in ("GTL", "GBL", "GTO", "GTS", "GTP", "GBO")))

    # 2) Gerber 解析单元
    z = zipfile.ZipFile(GERBER)
    g = val.parse_gerber(z.read("Gerber_BoardOutlineLayer.GKO").decode("utf-8", "replace"))
    check("parse_gerber(GKO)：2 光圈 / 5 图元 / 25.4×27.94mm",
          g["apertures"] == 2 and g["ops"] == 5 and g["bbox_mm"]["w"] == 25.4 and g["bbox_mm"]["h"] == 27.94, g)
    e = val.parse_excellon(z.read("Drill_PTH_Through.DRL").decode("utf-8", "replace"))
    check("parse_excellon(PTH)：金属化 / 刀具 0.305+1.2 / 14 孔",
          e["plated"] is True and e["tools_mm"] == [0.305, 1.2] and e["holeCount"] == 14, e)
    en = val.parse_excellon(z.read("Drill_NPTH_Through.DRL").decode("utf-8", "replace"))
    check("parse_excellon(NPTH)：非金属化 / 2 孔",
          en["plated"] is False and en["holeCount"] == 2 and en["tools_mm"] == [0.75], en)

    # 3) 空铜层 / 铜层超出板框
    with tempfile.TemporaryDirectory() as tmp:
        zp = os.path.join(tmp, "bad1.zip")
        make_zip(zp, {"b.GKO": gko_text(), "b.GTL": ""})
        res, probs = val.check_gerber_content(zp, required_layers={"GKO": "板框", "GTL": "顶层铜"})
        check("空铜层 GTL → 报错", any("GTL" in x for x in probs), probs)

        zp2 = os.path.join(tmp, "bad2.zip")
        make_zip(zp2, {"b.GKO": gko_text(), "b.GTL": gtl_text(50.0)})  # 板框只有 10mm，铜层到 50mm
        res2, probs2 = val.check_gerber_content(zp2, required_layers={"GKO": "板框", "GTL": "顶层铜"})
        check("铜层超出板框 → 报错含「超出板框」", any("超出板框" in x for x in probs2), probs2)

        zp3 = os.path.join(tmp, "ok.zip")
        make_zip(zp3, {"b.GKO": gko_text(), "b.GTL": gtl_text(5.0)})
        res3, probs3 = val.check_gerber_content(zp3, required_layers={"GKO": "板框", "GTL": "顶层铜"})
        check("GKO+GTL 正常 → 无问题且 bbox 正确", probs3 == [] and res3["outline_bbox_mm"]["w"] == 10.0, probs3)

    # 4) 钻孔内容：空 PTH 报错；正常钻孔通过
    with tempfile.TemporaryDirectory() as tmp:
        zp = os.path.join(tmp, "drill-empty.zip")
        make_zip(zp, {"Drill_PTH_Through.DRL": ";TYPE=PLATED\nM48\nMETRIC,LZ,0000.00000\nT01C0.30500\n%\nG90\nT01\nM30\n"})
        dr, dp = val.check_drills(zp)
        check("PTH 钻孔 0 孔 → 报错", any("PTH" in x for x in dp), dp)

        zp2 = os.path.join(tmp, "drill-bad-hole.zip")
        make_zip(zp2, {"Drill_PTH_Through.DRL": ";TYPE=PLATED\nM48\nMETRIC,LZ,0000.00000\nT01C0.20000\n%\nT01\nX1.0Y2.0\nX3.0Y4.0\nM30\n",
                       "Drill_NPTH_Through.DRL": ";TYPE=NON_PLATED\nM48\nMETRIC,LZ,0000.00000\nT01C0.75000\n%\nT01\nX1.0Y1.0\nM30\n"})
        dr2, dp2 = val.check_drills(zp2, dfm={"min_drill_mil": 12})
        check("钻孔解析：2 PTH / 1 NPTH、孔径低于 12mil 给提醒不阻断",
              dr2["pth_holes"] == 2 and dr2["npth_holes"] == 1 and dp2 == []
              and any("min_drill_mil" in n for n in dr2.get("_notes", [])), (dp2, dr2.get("_notes")))

    # 5) 坐标文件检查
    with tempfile.TemporaryDirectory() as tmp:
        good = os.path.join(tmp, "cpl_good.csv")
        des = ["C1", "C2", "C3", "D1", "D2", "J1", "J2", "R1", "R2", "R3", "R5", "R6", "R7", "U1", "U2"]
        with open(good, "w", encoding="utf-8") as f:
            f.write("Designator,Mid X,Mid Y,Layer,Rotation\n")
            for i, d in enumerate(des):
                f.write(f"{d},{1000 + i * 10},{-800 - i * 5},T,{i * 90}\n")
        r, p = val.check_cpl(good, expected_designators=des)
        check("CPL 好例：15 行位号齐全、无问题", p == [] and r["rows"] == 15 and len(r["designators"]) == 15, p)

        bad = os.path.join(tmp, "cpl_bad.csv")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("Designator,Mid X,Mid Y,Layer,Rotation\n")
            f.write("C1,1,2,T,0\nC1,3,4,T,0\nC2,abc,5,T,0\nC3,1,2,X,0\nZZ9,1,2,T,0\n")
        r2, p2 = val.check_cpl(bad, expected_designators=des)
        check("CPL 坏例：重复/非数字/未知层/缺位号/多位号 均报错",
              any("异常" in x for x in p2) and any("缺少位号" in x for x in p2) and any("多出位号" in x for x in p2),
              p2)
        p_cli = subprocess.run([sys.executable, os.path.join(SCRIPTS, "validate-deliverables.py"),
                                "--gerber", GERBER, "--bom", BOM, "--cpl", bad],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("CLI + 坏 CPL → 退出码 1", p_cli.returncode == 1, p_cli.returncode)
        p_ok = subprocess.run([sys.executable, os.path.join(SCRIPTS, "validate-deliverables.py"),
                               "--gerber", GERBER, "--bom", BOM, "--cpl", good],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("CLI + 好 CPL → 退出码 0", p_ok.returncode == 0, p_ok.returncode)

    # 6) snapshot 位号与 BOM 不一致
    with tempfile.TemporaryDirectory() as tmp:
        with open(BOARD, "r", encoding="utf-8") as f:
            snap = json.load(f)
        snap["components"] = [c for c in snap["components"] if c["designator"] != "C3"]
        bad_snap = os.path.join(tmp, "snap_missing_c3.json")
        with open(bad_snap, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False)
        p = subprocess.run([sys.executable, os.path.join(SCRIPTS, "validate-deliverables.py"),
                            "--gerber", GERBER, "--bom", BOM, "--snapshot", bad_snap],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("snapshot 缺 C3 → CLI 退出码 1 且报告含 C3", p.returncode == 1 and "C3" in p.stdout, p.returncode)

    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
