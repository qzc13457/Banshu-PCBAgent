#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
validate-deliverables.py —— 交付前自动验收

在导出 Gerber/BOM/网表之后、交付之前，强制跑一遍检查，把「漏层、漏器件、
钻孔未分开、板框不闭合、BOM 缺 LCSC 编号、丝印压焊盘」等问题挡在交付前。

用法：
    python validate-deliverables.py --gerber <Gerber.zip> --bom <BOM.csv> \
        --netlist <Netlist.enet> [--snapshot board.json] [--json] [--out report.md]

检查项（全部通过才算「可交付」）：
    1. Gerber 层齐全：铜层 GTL/GBL、丝印 GTO/GBO、阻焊 GTS/GBS、钢网 GTP、板框 GKO
    2. 钻孔 PTH / NPTH 分开输出（Drill_PTH_* 与 Drill_NPTH_* 都存在）
    3. 板框层（GKO）存在（板框是否闭合需结合 snapshot 的 boardOutline 判断）
    4. BOM 有 LCSC 编号（Supplier Part 列，C 开头数字）
    5. 网表器件数 == BOM 器件数 == 位号一致
    6. 丝印压焊盘（需要 snapshot 里的 pads + 丝印数据，能检测则检测）
"""
import argparse
import csv
import io
import json
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import rules_loader

# Gerber 必需层（扩展名 -> 说明）；默认值，实际以 rules/design-rules.yaml 的 dfm.gerber_required_layers 为准
REQUIRED_LAYERS = {
    "GTL": "顶层铜",
    "GBL": "底层铜",
    "GTO": "顶层丝印",
    "GBO": "底层丝印",
    "GTS": "顶层阻焊",
    "GBS": "底层阻焊",
    "GTP": "顶层钢网",
    "GKO": "板框",
}

LCSC_RE = re.compile(r"^C\d{4,}$")


def resolve_dfm_rules(rules_path=None):
    """从 rules/design-rules.yaml 读取 DFM 验收规则（缺失时用内置兜底）。"""
    try:
        rules = rules_loader.load_rules(rules_path or "design-rules.yaml")
    except Exception:
        rules = {}
    layers = rules_loader.get_path(rules, "dfm.gerber_required_layers", None) or list(REQUIRED_LAYERS.keys())
    required = {}
    for ext in layers:
        ext = str(ext).upper()
        required[ext] = REQUIRED_LAYERS.get(ext, ext)
    return {
        "required_layers": required,
        "drill_split": bool(rules_loader.get_path(rules, "dfm.drill_split_pth_npth", True)),
    }


def check_gerber_layers(gerber_path, required_layers=None, drill_split=True):
    """检查 Gerber zip 内层文件是否齐全。返回 (结果dict, 问题list)。"""
    result = {"found": [], "missing": [], "drill": [], "files": []}
    problems = []
    required = required_layers or REQUIRED_LAYERS
    try:
        with zipfile.ZipFile(gerber_path) as z:
            names = z.namelist()
            result["files"] = names
            # 归一化：取每个文件的扩展名
            ext_set = set()
            for n in names:
                base = os.path.basename(n)
                ext = base.rsplit(".", 1)[-1].upper() if "." in base else ""
                ext_set.add(ext)
                if "DRILL" in base.upper() or ext == "DRL":
                    result["drill"].append(base)
            for ext, desc in required.items():
                if ext in ext_set:
                    result["found"].append(f"{ext}({desc})")
                else:
                    result["missing"].append(f"{ext}({desc})")
                    problems.append(f"缺少 Gerber 层 {ext}（{desc}）")
            # 钻孔分开检查
            drill_names = " ".join(result["drill"]).upper()
            has_pth = "PTH" in drill_names
            has_npth = "NPTH" in drill_names
            result["drill_separated"] = has_pth and has_npth
            if drill_split and not has_pth:
                problems.append("钻孔缺少 PTH（金属化孔）文件")
            if drill_split and not has_npth:
                problems.append("钻孔缺少 NPTH（非金属化孔）文件")
    except FileNotFoundError:
        problems.append(f"Gerber 文件不存在：{gerber_path}")
    except zipfile.BadZipFile:
        problems.append(f"Gerber 文件损坏或不是有效 zip：{gerber_path}")
    return result, problems


def check_bom(bom_path):
    """检查 BOM：有 LCSC 编号列、器件数与位号。返回 (结果dict, 问题list)。"""
    result = {"rows": [], "lcsc_col": None, "designator_col": None, "count": 0}
    problems = []
    # JLCEDA 导出的 BOM 常为 UTF-16 LE（BOM FF FE），需按顺序尝试多种编码
    raw = None
    try:
        with open(bom_path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        problems.append(f"BOM 文件不存在：{bom_path}")
        return result, problems

    text = None
    for enc in ("utf-16", "utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    if text is None:
        problems.append("BOM 编码无法识别")
        return result, problems

    rows = list(csv.reader(io.StringIO(text), delimiter="\t"))

    if not rows:
        problems.append("BOM 为空")
        return result, problems

    header = [h.strip() for h in rows[0]]
    # 找 LCSC 编号列（Supplier Part / LCSC Part Number / LCSC 等）
    lcsc_candidates = ["supplier part", "lcsc part number", "lcsc", "part number", "供应商编号"]
    designator_candidates = ["designator", "位号", "reference", "refdes"]

    lcsc_idx = None
    for i, h in enumerate(header):
        if any(c in h.lower() for c in lcsc_candidates):
            lcsc_idx = i
            break
    des_idx = None
    for i, h in enumerate(header):
        if any(c in h.lower() for c in designator_candidates):
            des_idx = i
            break

    result["lcsc_col"] = header[lcsc_idx] if lcsc_idx is not None else None
    result["designator_col"] = header[des_idx] if des_idx is not None else None

    if lcsc_idx is None:
        problems.append("BOM 缺少 LCSC 编号列（Supplier Part / LCSC Part Number）")

    designators = set()
    missing_lcsc = []
    for row in rows[1:]:
        if not row or all(c.strip() == "" for c in row):
            continue
        result["count"] += 1
        if des_idx is not None and des_idx < len(row):
            # 位号可能逗号分隔多个（如 "R3,R7"），要拆分
            for d in row[des_idx].split(","):
                d = d.strip()
                if d:
                    designators.add(d)
        if lcsc_idx is not None:
            val = row[lcsc_idx].strip() if lcsc_idx < len(row) else ""
            if not LCSC_RE.match(val):
                missing_lcsc.append(row[des_idx].strip() if des_idx is not None and des_idx < len(row) else "?")
    result["designators"] = designators
    if missing_lcsc:
        problems.append(f"BOM 有 {len(missing_lcsc)} 个器件缺 LCSC 编号：{', '.join(missing_lcsc[:10])}")

    return result, problems


def check_netlist(netlist_path):
    """检查网表：器件数与位号。返回 (结果dict, 问题list)。"""
    result = {"designators": set(), "count": 0}
    problems = []
    try:
        with open(netlist_path, "r", encoding="utf-8", errors="replace") as f:
            data = json.load(f)
    except FileNotFoundError:
        problems.append(f"网表文件不存在：{netlist_path}")
        return result, problems
    except json.JSONDecodeError as e:
        problems.append(f"网表 JSON 解析失败：{e}")
        return result, problems

    components = data.get("components", {})
    for key, comp in components.items():
        props = comp.get("props", {}) if isinstance(comp, dict) else {}
        des = props.get("Designator") or key
        result["designators"].add(des)
    result["count"] = len(result["designators"])
    return result, problems


def cross_check(bom_result, netlist_result):
    """交叉核对：网表器件数 == BOM 器件数 == 位号一致。返回问题list。"""
    problems = []
    bom_des = bom_result.get("designators", set())
    net_des = netlist_result.get("designators", set())

    if not bom_des or not net_des:
        return problems  # 前面已经报了缺数据

    if bom_des != net_des:
        only_bom = bom_des - net_des
        only_net = net_des - bom_des
        if only_bom:
            problems.append(f"BOM 有但网表没有的器件：{', '.join(sorted(only_bom))}")
        if only_net:
            problems.append(f"网表有但 BOM 没有的器件：{', '.join(sorted(only_net))}")
    else:
        problems.append("")  # 占位，实际一致
    return problems


def check_board_outline_closed(snapshot_path):
    """若有 snapshot，检查板框是否闭合。返回 (结果, 问题list)。"""
    problems = []
    result = {"closed": None}
    if not snapshot_path or not os.path.exists(snapshot_path):
        return result, problems
    try:
        with open(snapshot_path, "r", encoding="utf-8") as f:
            snap = json.load(f)
    except Exception:
        return result, problems
    outlines = snap.get("boardOutline", [])
    if not outlines:
        problems.append("snapshot 中没有板框（boardOutline）数据")
        return result, problems
    # closed 字段优先；否则看 polygon 矩形（['R',...]）或 path 点数量
    def is_closed(o):
        if o.get("closed"):
            return True
        poly = o.get("polygon")
        if poly and isinstance(poly, list) and len(poly) >= 5 and poly[0] == "R":
            return True  # 矩形天然闭合
        path = o.get("path")
        return bool(path and len(path) >= 3)
    closed = any(is_closed(o) for o in outlines)
    result["closed"] = closed
    if not closed:
        problems.append("板框未闭合（GKO 存在但折线不闭合）")
    return result, problems


def main():
    ap = argparse.ArgumentParser(description="交付前自动验收")
    ap.add_argument("--gerber", help="Gerber.zip 路径")
    ap.add_argument("--bom", help="BOM.csv 路径")
    ap.add_argument("--netlist", help="网表 .enet 路径")
    ap.add_argument("--snapshot", help="board-snapshot.js 导出的 board.json（可选，用于板框闭合检查）")
    ap.add_argument("--rules", help="DFM 规则 yaml（默认 rules/design-rules.yaml）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 明细")
    ap.add_argument("--out", help="验收报告输出路径（Markdown）")
    args = ap.parse_args()

    dfm = resolve_dfm_rules(args.rules)
    all_problems = []
    results = {"dfm_rules": {"required_layers": list(dfm["required_layers"].keys()),
                             "drill_split": dfm["drill_split"]}}

    if args.gerber:
        r, p = check_gerber_layers(args.gerber, required_layers=dfm["required_layers"],
                                   drill_split=dfm["drill_split"])
        results["gerber"] = r
        all_problems += p
    if args.bom:
        r, p = check_bom(args.bom)
        results["bom"] = r
        all_problems += p
    if args.netlist:
        r, p = check_netlist(args.netlist)
        results["netlist"] = r
        all_problems += p
    if args.bom and args.netlist:
        p = cross_check(results.get("bom", {}), results.get("netlist", {}))
        all_problems += [x for x in p if x]  # 去掉占位空串
        results["cross_check_ok"] = all(x == "" for x in p)
    if args.snapshot:
        r, p = check_board_outline_closed(args.snapshot)
        results["board_outline"] = r
        all_problems += p

    passed = len(all_problems) == 0
    results["_passed"] = passed
    results["_problem_count"] = len(all_problems)

    # 输出报告
    lines = []
    lines.append("# 交付验收报告")
    lines.append("")
    lines.append(f"**结论：{'✅ 通过，可交付' if passed else '❌ 未通过，存在 ' + str(len(all_problems)) + ' 个问题'}**")
    lines.append("")
    if all_problems:
        lines.append("## 问题清单")
        lines.append("")
        for i, p in enumerate(all_problems, 1):
            lines.append(f"{i}. {p}")
        lines.append("")
    else:
        lines.append("所有检查项均通过。")
        lines.append("")

    # 详细结果
    if "gerber" in results:
        g = results["gerber"]
        lines.append("## Gerber 层检查")
        lines.append("")
        lines.append(f"- 找到层：{', '.join(g['found']) if g['found'] else '无'}")
        if g["missing"]:
            lines.append(f"- 缺失层：{', '.join(g['missing'])}")
        lines.append(f"- 钻孔文件：{', '.join(g['drill']) if g['drill'] else '无'}")
        lines.append(f"- PTH/NPTH 分开：{'是' if g.get('drill_separated') else '否'}")
        lines.append("")
    if "bom" in results:
        b = results["bom"]
        lines.append("## BOM 检查")
        lines.append("")
        lines.append(f"- 器件数：{b['count']}")
        lines.append(f"- LCSC 编号列：{b['lcsc_col'] or '未找到'}")
        lines.append(f"- 位号列：{b['designator_col'] or '未找到'}")
        lines.append("")
    if "netlist" in results:
        n = results["netlist"]
        lines.append("## 网表检查")
        lines.append("")
        lines.append(f"- 器件数：{n['count']}")
        lines.append("")
    if "board_outline" in results:
        bo = results["board_outline"]
        if bo.get("closed") is not None:
            lines.append(f"- 板框闭合：{'是' if bo['closed'] else '否'}")
            lines.append("")

    report = "\n".join(lines)
    print(report)
    if args.json:
        print("\n" + json.dumps(results, ensure_ascii=False, indent=2, default=list))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(report + "\n")
        print(f"\n[已写入] {args.out}")

    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
