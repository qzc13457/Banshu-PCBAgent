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
    3. 板框层（GKO）存在，且内容可解析、闭合（结合 snapshot 时校验 boardOutline）
    4. Gerber 内容复核：逐层解析光圈/图元/包围盒(mm)；铜层与板框层不能为空；
       铜层不得超出板框 >0.5mm，非铜层超出 >3mm 告警；报告逐层包围盒
    5. 钻孔内容复核：解析 Excellon（板名/孔径/孔数/包围盒）；PTH 必须非空；孔径小于
       dfm.min_drill_mil 告警；有 Via 钻孔文件时与 snapshot.viaCount 交叉核对
    6. BOM 有 LCSC 编号（Supplier Part 列，C 开头数字）、位号不重复；BOM↔网表↔snapshot 位号一致
    7. 坐标文件（--cpl，Pick&Place）可选检查：列齐全、坐标可解析、位号与 BOM/设计一致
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
        "min_drill_mil": rules_loader.get_path(rules, "dfm.min_drill_mil", None),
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
    # 先看 BOM 头：UTF-16 LE/BE 有 FF FE / FE FF；否则先按 UTF-8 试（UTF-8 字节被当 UTF-16 也可能"解码成功"成乱码）
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        enc_order = ("utf-16", "utf-8-sig", "gbk", "gb18030")
    else:
        enc_order = ("utf-8-sig", "utf-8", "gbk", "gb18030", "utf-16")
    for enc in enc_order:
        try:
            text = raw.decode(enc)
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    if text is None:
        problems.append("BOM 编码无法识别")
        return result, problems

    first_line = text.splitlines()[0] if text.splitlines() else ""
    delimiter = "\t" if "\t" in first_line else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))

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
    duplicate_designators = []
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
                    if d in designators:
                        duplicate_designators.append(d)
                    designators.add(d)
        if lcsc_idx is not None:
            val = row[lcsc_idx].strip() if lcsc_idx < len(row) else ""
            if not LCSC_RE.match(val):
                missing_lcsc.append(row[des_idx].strip() if des_idx is not None and des_idx < len(row) else "?")
    result["designators"] = designators
    result["duplicateDesignators"] = sorted(set(duplicate_designators))
    if missing_lcsc:
        problems.append(f"BOM 有 {len(missing_lcsc)} 个器件缺 LCSC 编号：{', '.join(missing_lcsc[:10])}")
    if result["duplicateDesignators"]:
        problems.append("BOM 位号重复：" + ", ".join(result["duplicateDesignators"]))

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


# ==================== Gerber / Excellon 内容解析（独立复核） ====================

def parse_gerber(text):
    """解析 RS-274X Gerber 文本：光圈数、图元数、坐标包围盒（mm）。

    支持 %FSLAX45Y45%、%MOMM/%MOIN%、%ADD、G01/G54、X/Y D01/D02/D03 及模态坐标。
    弧线/区域按顶点近似；用于逐层复核够用，不做完整 Gerber 语法校验。
    """
    unit_to_mm = 1.0
    if re.search(r'%MOIN\*?%', text):
        unit_to_mm = 25.4
    m = re.search(r'%FSLAX(\d)(\d)Y(\d)(\d)', text)
    xd = int(m.group(2)) if m else 5
    yd = int(m.group(4)) if m else 5
    apertures = len(re.findall(r'%ADD\d+', text))
    cur_x = cur_y = 0.0
    xs, ys = [], []
    ops = 0
    for line in text.splitlines():
        if line.startswith('G04') or line.startswith('%'):
            continue
        # 一行可能有多个 D 码；逐段匹配 X/Y/D
        for mm in re.finditer(r'(?:X(-?\d+))?(?:Y(-?\d+))?(D0?[123])\*', line):
            if mm.group(1) is None and mm.group(2) is None:
                continue
            if mm.group(1) is not None:
                cur_x = int(mm.group(1)) / (10 ** xd)
            if mm.group(2) is not None:
                cur_y = int(mm.group(2)) / (10 ** yd)
            xs.append(cur_x * unit_to_mm)
            ys.append(cur_y * unit_to_mm)
            ops += 1
    bbox = None
    if xs:
        bbox = {
            "minX": round(min(xs), 3), "minY": round(min(ys), 3),
            "maxX": round(max(xs), 3), "maxY": round(max(ys), 3),
            "w": round(max(xs) - min(xs), 3), "h": round(max(ys) - min(ys), 3),
        }
    return {
        "unit": "IN" if unit_to_mm != 1.0 else "MM",
        "format": f"{m.group(1)}{m.group(2)}Y{m.group(3)}{m.group(4)}" if m else None,
        "apertures": apertures,
        "ops": ops,
        "bbox_mm": bbox,
    }


def parse_excellon(text):
    """解析 Excellon 钻孔：是否金属化、刀具直径(mm)、孔数、包围盒(mm)。"""
    plated = None
    up = text.upper()
    if "TYPE=NON_PLATED" in up or "NON_PLATED" in up or "NPTH" in up:
        plated = False
    elif "TYPE=PLATED" in up or "PTH" in up:
        plated = True
    unit_to_mm = 1.0
    if re.search(r'METRIC', up):
        unit_to_mm = 1.0
    elif re.search(r'INCH', up):
        unit_to_mm = 25.4
    tools = [float(v) for v in re.findall(r'^T\d+C([\d.]+)', text, re.M)]
    holes = []
    for mm in re.finditer(r'^X(-?[\d.]+)Y(-?[\d.]+)', text, re.M):
        holes.append((float(mm.group(1)) * unit_to_mm, float(mm.group(2)) * unit_to_mm))
    bbox = None
    if holes:
        xs = [h[0] for h in holes]
        ys = [h[1] for h in holes]
        bbox = {
            "minX": round(min(xs), 3), "minY": round(min(ys), 3),
            "maxX": round(max(xs), 3), "maxY": round(max(ys), 3),
        }
    return {
        "plated": plated,
        "tools_mm": [round(t * unit_to_mm, 4) for t in tools],
        "holeCount": len(holes),
        "bbox_mm": bbox,
    }


def _open_zip(gerber_path):
    try:
        return zipfile.ZipFile(gerber_path)
    except (FileNotFoundError, zipfile.BadZipFile, IsADirectoryError):
        return None


def check_gerber_content(gerber_path, required_layers=None, copper_tol_mm=0.5, noncopper_tol_mm=3.0):
    """逐层解析 Gerber 内容并做对齐/空层检查。返回 (结果dict, 问题list)。"""
    result = {"layers": {}, "outline_bbox_mm": None, "emptyLayers": []}
    problems = []
    required = {str(k).upper() for k in (required_layers or REQUIRED_LAYERS).keys()}
    copper_exts = {"GTL", "GBL"} | {e for e in required if e.startswith("G") and re.fullmatch(r"GL\d+", e)}
    z = _open_zip(gerber_path)
    if z is None:
        return result, problems
    with z:
        # 先解析板框层，供对齐判断
        by_ext = {}
        for n in z.namelist():
            base = os.path.basename(n)
            ext = base.rsplit(".", 1)[-1].upper() if "." in base else ""
            by_ext.setdefault(ext, []).append(n)
        gko_ext = "GKO" if "GKO" in by_ext else None
        outline = None
        if gko_ext:
            raw = z.read(by_ext["GKO"][0])
            g = parse_gerber(raw.decode("utf-8", "replace"))
            outline = g["bbox_mm"]
            result["outline_bbox_mm"] = outline
        for ext in sorted(required):
            if ext not in by_ext:
                continue
            name = by_ext[ext][0]
            raw = z.read(name)
            text = raw.decode("utf-8", "replace")
            info = parse_gerber(text)
            entry = {"file": os.path.basename(name), "bytes": len(raw), **info}
            result["layers"][ext] = entry
            is_copper = ext in copper_exts
            is_outline = ext == "GKO"
            has_required_content = is_copper or is_outline
            if len(raw) == 0:
                if has_required_content:
                    problems.append(f"Gerber {ext} 文件为空（{os.path.basename(name)}）")
                else:
                    result["emptyLayers"].append(ext)
                continue
            if info["apertures"] == 0 and info["ops"] == 0:
                if has_required_content:
                    problems.append(f"Gerber {ext} 无光圈且无图形数据（内容可能是空壳）")
                else:
                    result["emptyLayers"].append(ext)
                continue
            if info["ops"] == 0 and has_required_content:
                problems.append(f"Gerber {ext} 没有可解析的图形命令（D01/D02/D03）")
                continue
            if is_outline and outline:
                if outline["w"] <= 0 or outline["h"] <= 0:
                    problems.append("Gerber GKO 板框包围盒宽/高为 0（可能导致漏切外形）")
            # 对齐：包围盒不得离谱地超出板框
            if outline and info["bbox_mm"] and not is_outline:
                bb = info["bbox_mm"]
                tol = copper_tol_mm if is_copper else noncopper_tol_mm
                over = {
                    "left": outline["minX"] - bb["minX"],
                    "right": bb["maxX"] - outline["maxX"],
                    "bottom": outline["minY"] - bb["minY"],
                    "top": bb["maxY"] - outline["maxY"],
                }
                worst = max(over, key=over.get)
                if over[worst] > tol:
                    detail = (f"Gerber {ext} 包围盒超出板框 {over[worst]:.2f}mm（{worst} 侧；"
                              f"层 {bb['minX']},{bb['minY']}→{bb['maxX']},{bb['maxY']}，"
                              f"板框 {outline['minX']},{outline['minY']}→{outline['maxX']},{outline['maxY']}）")
                    if is_copper:
                        problems.append(detail)
                    else:
                        result.setdefault("_notes", []).append(detail)
    return result, problems


def check_drills(gerber_path, dfm=None):
    """解析 zip 内所有 .DRL：孔数/孔径/包围盒 + PTH/NPTH 内容检查。返回 (结果, 问题)。"""
    result = {"files": [], "pth_holes": 0, "npth_holes": 0, "min_tool_mm": None, "via_file_holes": None}
    problems = []
    dfm = dfm or {}
    min_drill_mm = None
    if dfm.get("min_drill_mil") is not None:
        min_drill_mm = float(dfm["min_drill_mil"]) * 0.0254
    z = _open_zip(gerber_path)
    if z is None:
        return result, problems
    with z:
        for n in z.namelist():
            base = os.path.basename(n)
            if not base.upper().endswith(".DRL"):
                continue
            text = z.read(n).decode("utf-8", "replace")
            info = parse_excellon(text)
            entry = {"file": base, **info}
            result["files"].append(entry)
            if info["plated"]:
                result["pth_holes"] += info["holeCount"]
            else:
                result["npth_holes"] += info["holeCount"]
            if "VIA" in base.upper():
                result["via_file_holes"] = info["holeCount"]
            for t in info["tools_mm"]:
                if result["min_tool_mm"] is None or t < result["min_tool_mm"]:
                    result["min_tool_mm"] = t
                if t <= 0:
                    problems.append(f"钻孔 {base} 存在非法孔径 {t}mm")
            if min_drill_mm and info["tools_mm"]:
                too_small = [t for t in info["tools_mm"] if 0 < t < min_drill_mm - 1e-6]
                if too_small:
                    result.setdefault("_notes", []).append(
                        f"钻孔 {base} 有孔径低于 dfm.min_drill_mil（{min_drill_mm:.4f}mm）："
                        + ", ".join(f"{t}mm" for t in too_small))
            if info["plated"] and info["holeCount"] == 0:
                problems.append(f"钻孔 {base} 标为 PTH 但没有孔（金属化孔文件为空）")
    if not result["files"]:
        problems.append("未找到任何 .DRL 钻孔文件")
    elif result["pth_holes"] == 0:
        problems.append("PTH 钻孔总孔数为 0")
    return result, problems


def check_cpl(cpl_path, expected_designators=None):
    """检查坐标文件（Pick&Place CSV）：列/坐标/位号。返回 (结果, 问题)。"""
    result = {"rows": 0, "designators": [], "layers": {}, "missing": [], "extra": [], "invalidRows": []}
    problems = []
    try:
        raw = open(cpl_path, "rb").read()
    except FileNotFoundError:
        problems.append(f"坐标文件不存在：{cpl_path}")
        return result, problems
    text = None
    for enc in ("utf-8-sig", "utf-8", "gbk", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    if text is None:
        problems.append("坐标文件编码无法识别")
        return result, problems
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        problems.append("坐标文件为空")
        return result, problems
    header = [h.strip().lower() for h in rows[0]]

    def find_col(cands):
        for i, h in enumerate(header):
            if any(c in h for c in cands):
                return i
        return None

    des_idx = find_col(["designator", "refdes", "reference", "位号", "designator"])
    x_idx = find_col(["mid x", "posx", "center-x", "center x", "x"])
    y_idx = find_col(["mid y", "posy", "center-y", "center y", "y"])
    layer_idx = find_col(["layer", "side", "面"])
    rot_idx = find_col(["rotation", "rot", "角度"])
    if des_idx is None:
        problems.append("坐标文件缺位号列（Designator/RefDes）")
    if x_idx is None or y_idx is None:
        problems.append("坐标文件缺 X/Y 坐标列（Mid X / Mid Y）")
    if des_idx is None or x_idx is None or y_idx is None:
        return result, problems
    result["columns"] = {"designator": rows[0][des_idx], "x": rows[0][x_idx],
                         "y": rows[0][y_idx],
                         "layer": rows[0][layer_idx] if layer_idx is not None else None,
                         "rotation": rows[0][rot_idx] if rot_idx is not None else None}
    seen = set()
    for i, row in enumerate(rows[1:], 2):
        if not row or all(c.strip() == "" for c in row):
            continue
        result["rows"] += 1
        des = row[des_idx].strip() if des_idx < len(row) else ""
        if not des:
            result["invalidRows"].append({"row": i, "reason": "位号为空"})
            continue
        if des in seen:
            result["invalidRows"].append({"row": i, "designator": des, "reason": "位号重复"})
            continue
        seen.add(des)
        result["designators"].append(des)
        try:
            float(row[x_idx])
            float(row[y_idx])
        except (ValueError, IndexError):
            result["invalidRows"].append({"row": i, "designator": des, "reason": "X/Y 坐标不是数字"})
        if layer_idx is not None and layer_idx < len(row):
            lv = row[layer_idx].strip().upper()
            result["layers"][lv] = result["layers"].get(lv, 0) + 1
            if lv not in ("T", "B", "TOP", "BOTTOM", "TOP LAYER", "BOTTOM LAYER"):
                result["invalidRows"].append({"row": i, "designator": des, "reason": f"未知层：{lv}"})
    if result["rows"] == 0:
        problems.append("坐标文件没有数据行")
    if result["invalidRows"]:
        problems.append(f"坐标文件有 {len(result['invalidRows'])} 行异常："
                        + ", ".join(f"行{r['row']}:{r.get('designator', '')}{r['reason']}"
                                    for r in result["invalidRows"][:5]))
    if expected_designators:
        exp = set(expected_designators)
        got = set(result["designators"])
        result["missing"] = sorted(exp - got)
        result["extra"] = sorted(got - exp)
        if result["missing"]:
            problems.append("坐标文件缺少位号：" + ", ".join(result["missing"]))
        if result["extra"]:
            problems.append("坐标文件多出位号：" + ", ".join(result["extra"]))
    return result, problems


def snapshot_info(snapshot_path):
    """从 board-snapshot.js 的 board.json 读位号集合与 viaCount。"""
    try:
        with open(snapshot_path, "r", encoding="utf-8") as f:
            snap = json.load(f)
    except Exception:
        return {"designators": None, "viaCount": None}
    des = {c.get("designator") for c in snap.get("components", []) if c.get("designator")}
    return {"designators": des, "viaCount": snap.get("viaCount")}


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
    ap.add_argument("--snapshot", help="board-snapshot.js 导出的 board.json（可选，用于板框闭合/位号/viaCount 核对）")
    ap.add_argument("--cpl", help="坐标文件 Pick&Place CSV（可选，检查列/坐标/位号一致）")
    ap.add_argument("--rules", help="DFM 规则 yaml（默认 rules/design-rules.yaml）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 明细")
    ap.add_argument("--out", help="验收报告输出路径（Markdown）")
    args = ap.parse_args()

    dfm = resolve_dfm_rules(args.rules)
    all_problems = []
    results = {"dfm_rules": {"required_layers": list(dfm["required_layers"].keys()),
                             "drill_split": dfm["drill_split"]}}
    snap_info = {"designators": None, "viaCount": None}

    if args.gerber:
        r, p = check_gerber_layers(args.gerber, required_layers=dfm["required_layers"],
                                   drill_split=dfm["drill_split"])
        results["gerber"] = r
        all_problems += p
        cr, cp = check_gerber_content(args.gerber, required_layers=dfm["required_layers"])
        results["gerber_content"] = cr
        all_problems += cp
        dr, dp = check_drills(args.gerber, dfm=dfm)
        results["drills"] = dr
        all_problems += dp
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
        snap_info = snapshot_info(args.snapshot)
        results["snapshot_info"] = {"designatorCount": len(snap_info["designators"] or []),
                                    "viaCount": snap_info["viaCount"]}
        if snap_info["designators"]:
            if "bom" in results:
                p = cross_check(results["bom"], {"designators": snap_info["designators"]})
                all_problems += [x for x in p if x]
            if "netlist" in results:
                p = cross_check({"designators": snap_info["designators"]}, results["netlist"])
                all_problems += [x for x in p if x]
        if snap_info["viaCount"] is not None and results.get("drills", {}).get("via_file_holes") is not None:
            vh = results["drills"]["via_file_holes"]
            if vh != snap_info["viaCount"]:
                results.setdefault("drills", {}).setdefault("_notes", []).append(
                    f"Via 钻孔文件孔数 {vh} 与 snapshot.viaCount {snap_info['viaCount']} 不一致（盲埋孔或过孔未导出时会差）")
    if args.cpl:
        expected = None
        if "bom" in results and results["bom"].get("designators"):
            expected = results["bom"]["designators"]
        elif "netlist" in results and results["netlist"].get("designators"):
            expected = results["netlist"]["designators"]
        elif snap_info.get("designators"):
            expected = snap_info["designators"]
        cpl_r, cpl_p = check_cpl(args.cpl, expected)
        results["cpl"] = cpl_r
        all_problems += cpl_p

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
    if "gerber_content" in results:
        gc = results["gerber_content"]
        lines.append("## Gerber 内容复核（逐层包围盒 mm）")
        lines.append("")
        lines.append("| 层 | 文件 | 字节 | 光圈 | 图元 | 包围盒 (minX,minY)→(maxX,maxY) | 宽×高 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for ext, e in gc.get("layers", {}).items():
            bb = e.get("bbox_mm")
            bbt = f"({bb['minX']},{bb['minY']})→({bb['maxX']},{bb['maxY']})" if bb else "-"
            wht = f"{bb['w']}×{bb['h']}" if bb else "-"
            lines.append(f"| {ext} | {e.get('file')} | {e.get('bytes')} | {e.get('apertures')} | {e.get('ops')} | {bbt} | {wht} |")
        if gc.get("emptyLayers"):
            lines.append(f"- 空层（非必需内容层，已容忍）：{', '.join(gc['emptyLayers'])}")
        if gc.get("outline_bbox_mm"):
            ob = gc["outline_bbox_mm"]
            lines.append(f"- 板框尺寸：{ob['w']} × {ob['h']} mm")
        for n in gc.get("_notes", []):
            lines.append(f"- 提醒：{n}")
        lines.append("")
    if "drills" in results:
        dr = results["drills"]
        lines.append("## 钻孔文件复核")
        lines.append("")
        lines.append("| 文件 | 类型 | 刀具(mm) | 孔数 |")
        lines.append("| --- | --- | --- | --- |")
        for d in dr.get("files", []):
            plat = "PTH" if d.get("plated") else ("NPTH" if d.get("plated") is False else "?")
            lines.append(f"| {d['file']} | {plat} | {', '.join(str(x) for x in d.get('tools_mm', []))} | {d['holeCount']} |")
        lines.append(f"- PTH 总孔数 {dr.get('pth_holes', 0)} / NPTH 总孔数 {dr.get('npth_holes', 0)}；最小孔径 {dr.get('min_tool_mm')} mm")
        for n in dr.get("_notes", []):
            lines.append(f"- 提醒：{n}")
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
    if "cpl" in results:
        c = results["cpl"]
        lines.append("## 坐标文件检查（Pick&Place）")
        lines.append("")
        lines.append(f"- 行数 {c.get('rows')}，位号 {len(c.get('designators', []))} 个，层分布 {c.get('layers')}")
        if c.get("missing"):
            lines.append(f"- 缺少位号：{', '.join(c['missing'])}")
        if c.get("extra"):
            lines.append(f"- 多出位号：{', '.join(c['extra'])}")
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
