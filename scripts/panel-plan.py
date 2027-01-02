#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
panel-plan.py —— 拼板方案与工艺边/Mark 点规划（只做规划，不改 EDA / 不生成 Gerber）。

从板子尺寸（或 board-snapshot 的 board.json）计算拼板方案：
  - 行列数选择（按目标数量最小面板面积）与板阵列坐标
  - 工艺边（默认 5mm，必须落在 rules/design-rules.yaml 的 dfm.edge_rail_mm 范围内）
  - V-cut（0 间距）/ CNC（留间隙）两种拼板方式与切割线坐标
  - 3 个光学 Mark 点（L 型分布）坐标
  - 料利用率与注意事项（V-cut 到走线 ≥0.4mm、矩形板才适合 V-cut 等）

用法：
    python scripts/panel-plan.py --board-width 25.4 --board-height 27.94 --qty 4 [--method vcut|cnc]
    python scripts/panel-plan.py --snapshot board.json --qty 6 --cols 3
    [--rail-width 5] [--gap 2] [--fiducial/--no-fiducial] [--json] [--out plan.md]
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
try:
    import rules_loader
except Exception:  # pragma: no cover
    rules_loader = None

MIL_TO_MM = 0.0254


def _count_pads_inside(bounds, pads, tol=1.0):
    n = 0
    for p in pads or []:
        x, y = p.get("x"), p.get("y")
        if x is None or y is None:
            continue
        if bounds["minX"] - tol <= x <= bounds["maxX"] + tol and bounds["minY"] - tol <= y <= bounds["maxY"] + tol:
            n += 1
    return n


def snapshot_board_size_mm(snapshot_path):
    """从 board.json 的 boardOutline 推导板子宽高（mm）。"""
    with open(snapshot_path, "r", encoding="utf-8") as f:
        snap = json.load(f)
    pads = snap.get("pads", [])
    rects = []
    xs, ys = [], []
    for o in snap.get("boardOutline", []) or []:
        poly = o.get("polygon")
        if poly and isinstance(poly, list) and poly[0] == "R" and len(poly) >= 5:
            x, y, w, h = poly[1], poly[2], poly[3], poly[4]
            c1 = {"minX": x, "maxX": x + w, "minY": y - h, "maxY": y}
            c2 = {"minX": x, "maxX": x + w, "minY": y, "maxY": y + h}
            rects.append(c1 if _count_pads_inside(c1, pads) > _count_pads_inside(c2, pads) else c2)
        for pt in (o.get("path") or []):
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                xs.append(pt[0]); ys.append(pt[1])
    if rects:
        b = {"minX": min(r["minX"] for r in rects), "maxX": max(r["maxX"] for r in rects),
             "minY": min(r["minY"] for r in rects), "maxY": max(r["maxY"] for r in rects)}
    elif xs:
        b = {"minX": min(xs), "maxX": max(xs), "minY": min(ys), "maxY": max(ys)}
    else:
        raise ValueError("snapshot 中找不到矩形板框 boardOutline")
    return (b["maxX"] - b["minX"]) * MIL_TO_MM, (b["maxY"] - b["minY"]) * MIL_TO_MM


def resolve_rules(rules=None):
    design = None
    if rules_loader is not None:
        try:
            design = rules_loader.load_rules(rules if isinstance(rules, str) else "design-rules.yaml")
        except Exception:
            design = None
    rail = None
    if rules_loader is not None and isinstance(design, dict):
        rail = rules_loader.get_path(design, "dfm.edge_rail_mm", None)
    rail_min, rail_max = 3.0, 8.0
    if isinstance(rail, list) and len(rail) == 2:
        rail_min, rail_max = float(rail[0]), float(rail[1])
    return {
        "rail_min_mm": rail_min,
        "rail_max_mm": rail_max,
        "vcut_to_trace_mm": 0.4,
        "corner_radius_mm": [1.0, 2.0],
    }


def plan_panel(w_mm, h_mm, qty=1, cols=None, rows=None, rail_width=None,
               method="vcut", gap=2.0, fiducial=True, rules=None):
    R = resolve_rules(rules)
    notes = []
    warnings = []
    if w_mm <= 0 or h_mm <= 0:
        raise ValueError("板子宽高必须 > 0")
    if rail_width is None:
        rail_width = min(R["rail_max_mm"], max(R["rail_min_mm"], 5.0))
    if not (R["rail_min_mm"] <= rail_width <= R["rail_max_mm"]):
        warnings.append(f"工艺边 {rail_width}mm 不在规则范围 {R['rail_min_mm']}~{R['rail_max_mm']}mm 内")
    method = (method or "vcut").lower()
    if method not in ("vcut", "cnc"):
        warnings.append(f"未知拼板方式 {method}，按 vcut 处理")
        method = "vcut"
    gap = 0.0 if method == "vcut" else max(0.0, float(gap))
    if method == "vcut" and gap > 0:
        notes.append("V-cut 拼板板间距按 0 处理（共用边切割）")

    # 行列：显式指定优先；否则枚举 cols 选面积最小的方案
    if cols and rows:
        best = (int(cols), int(rows))
    else:
        best = None
        best_area = None
        upper = int(qty) if qty else 1
        upper = max(1, min(upper, 200))
        for c in range(1, upper + 1):
            r = (int(qty) + c - 1) // c
            if cols and not rows and c != int(cols):
                continue
            if rows and not cols and r != int(rows):
                continue
            grid_w = c * w_mm + (c - 1) * gap
            grid_h = r * h_mm + (r - 1) * gap
            # 工艺边加在长边：横向板(w>=h) 加在上下，纵向板加在左右
            if w_mm >= h_mm:
                pw, ph = grid_w, grid_h + 2 * rail_width
            else:
                pw, ph = grid_w + 2 * rail_width, grid_h
            area = pw * ph
            if best_area is None or area < best_area - 1e-9:
                best_area = area
                best = (c, r)
        if best is None:
            best = (1, max(1, int(qty)))
    c, r = best
    grid_w = c * w_mm + (c - 1) * gap
    grid_h = r * h_mm + (r - 1) * gap
    rails_on_long_side = "horizontal" if w_mm >= h_mm else "vertical"
    if rails_on_long_side == "horizontal":
        panel_w, panel_h = grid_w, grid_h + 2 * rail_width
        x0, y0 = 0.0, rail_width
    else:
        panel_w, panel_h = grid_w + 2 * rail_width, grid_h
        x0, y0 = rail_width, 0.0

    boards = []
    idx = 0
    for ri in range(r):
        for ci in range(c):
            idx += 1
            boards.append({
                "index": idx,
                "col": ci,
                "row": ri,
                "x": round(x0 + ci * (w_mm + gap), 3),
                "y": round(y0 + ri * (h_mm + gap), 3),
                "rotation": 0,
            })

    vcut_lines = []
    if method == "vcut":
        for ci in range(1, c):
            x = x0 + ci * w_mm + (ci - 1) * gap
            vcut_lines.append({"type": "vertical", "x": round(x, 3),
                               "y1": round(y0, 3), "y2": round(y0 + grid_h, 3)})
        for ri in range(1, r):
            y = y0 + ri * h_mm + (ri - 1) * gap
            vcut_lines.append({"type": "horizontal", "y": round(y, 3),
                               "x1": round(x0, 3), "x2": round(x0 + grid_w, 3)})

    fiducials = []
    if fiducial:
        inset = 3.0
        fiducials = [
            {"name": "FID1", "x": inset, "y": inset},
            {"name": "FID2", "x": round(panel_w - inset, 3), "y": inset},
            {"name": "FID3", "x": inset, "y": round(panel_h - inset, 3)},
        ]

    board_area = w_mm * h_mm * c * r
    utilization = board_area / (panel_w * panel_h) if panel_w * panel_h else 0.0
    if c * r > qty > 0:
        notes.append(f"整板网格共 {c * r} 联，目标数量 {qty}（多出 {c * r - qty} 联可空贴/不贴片）")
    if method == "vcut":
        notes.append("V-cut 仅适用于矩形板；走线/焊盘距切割线需 ≥ " + str(R["vcut_to_trace_mm"]) + "mm，拼板分界处不要放跨板器件")
    else:
        notes.append(f"CNC 锣槽拼板：板间距 {gap}mm，建议加邮票孔/连接桥；锣槽到走线 ≥0.3mm")
    if fiducial:
        notes.append("Mark 点：距板边 3mm，1mm 铜点 + 2mm 阻焊开窗，周围 1mm 无铜/无丝印")
    if rail_width >= 5:
        notes.append("工艺边 ≥5mm 可放 Mark 点/定位孔；如用 V-cut 工艺边建议 5~8mm")

    return {
        "input": {"boardWidthMm": round(w_mm, 3), "boardHeightMm": round(h_mm, 3), "targetQty": qty},
        "method": method,
        "cols": c,
        "rows": r,
        "boardCount": c * r,
        "gapMm": gap,
        "railWidthMm": rail_width,
        "railsOnLongSide": rails_on_long_side,
        "panelWidthMm": round(panel_w, 3),
        "panelHeightMm": round(panel_h, 3),
        "utilization": round(utilization, 4),
        "boards": boards,
        "vcutLines": vcut_lines,
        "fiducials": fiducials,
        "cornerRadiusMm": R["corner_radius_mm"],
        "warnings": warnings,
        "notes": notes,
    }


def render_report(res):
    lines = []
    lines.append("# 拼板方案（只做规划）")
    lines.append("")
    lines.append(f"- 单板：{res['input']['boardWidthMm']} × {res['input']['boardHeightMm']} mm")
    lines.append(f"- 方案：{res['cols']} × {res['rows']} = **{res['boardCount']} 联**，方式 {res['method'].upper()}，板间距 {res['gapMm']}mm")
    lines.append(f"- 拼板尺寸：**{res['panelWidthMm']} × {res['panelHeightMm']} mm**，工艺边 {res['railWidthMm']}mm（加在面板{'上下' if res['railsOnLongSide'] == 'horizontal' else '左右'}长边）")
    lines.append(f"- 板料利用率：{res['utilization'] * 100:.1f}%")
    lines.append("")
    lines.append("## 贴片坐标（拼板坐标，原点左下）")
    lines.append("")
    lines.append("| # | 列 | 行 | X(mm) | Y(mm) |")
    lines.append("| --- | --- | --- | --- | --- |")
    for b in res["boards"]:
        lines.append(f"| {b['index']} | {b['col'] + 1} | {b['row'] + 1} | {b['x']} | {b['y']} |")
    lines.append("")
    if res["vcutLines"]:
        lines.append("## V-cut 线")
        lines.append("")
        for l in res["vcutLines"]:
            if l["type"] == "vertical":
                lines.append(f"- 竖切 x={l['x']} mm（y {l['y1']}~{l['y2']}）")
            else:
                lines.append(f"- 横切 y={l['y']} mm（x {l['x1']}~{l['x2']}）")
        lines.append("")
    if res["fiducials"]:
        lines.append("## Mark 点")
        lines.append("")
        for f in res["fiducials"]:
            lines.append(f"- {f['name']}: ({f['x']}, {f['y']}) mm")
        lines.append("")
    if res["warnings"]:
        lines.append("## 告警")
        lines.append("")
        for w in res["warnings"]:
            lines.append(f"- {w}")
        lines.append("")
    if res["notes"]:
        lines.append("## 注意")
        lines.append("")
        for n in res["notes"]:
            lines.append(f"- {n}")
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="拼板方案与工艺边/Mark 点规划")
    ap.add_argument("--snapshot", help="board-snapshot.js 导出的 board.json（自动取板框尺寸）")
    ap.add_argument("--board-width", type=float, help="单板宽 mm")
    ap.add_argument("--board-height", type=float, help="单板高 mm")
    ap.add_argument("--qty", type=int, default=1, help="目标板数")
    ap.add_argument("--cols", type=int, help="指定列数")
    ap.add_argument("--rows", type=int, help="指定行数")
    ap.add_argument("--rail-width", type=float, help="工艺边宽 mm（默认 5，需在规则 3~8mm 内）")
    ap.add_argument("--method", default="vcut", choices=["vcut", "cnc"], help="拼板方式")
    ap.add_argument("--gap", type=float, default=2.0, help="CNC 拼板板间距 mm")
    ap.add_argument("--no-fiducial", action="store_true", help="不生成 Mark 点")
    ap.add_argument("--rules", help="design-rules.yaml 路径")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", help="报告输出路径")
    args = ap.parse_args()

    if args.snapshot:
        w, h = snapshot_board_size_mm(args.snapshot)
    elif args.board_width is not None and args.board_height is not None:
        w, h = args.board_width, args.board_height
    else:
        ap.error("需要 --snapshot，或同时提供 --board-width 与 --board-height")
    res = plan_panel(w, h, qty=args.qty, cols=args.cols, rows=args.rows,
                     rail_width=args.rail_width, method=args.method, gap=args.gap,
                     fiducial=not args.no_fiducial, rules=args.rules)
    report = render_report(res)
    print(report)
    if args.json:
        print("\n" + json.dumps(res, ensure_ascii=False, indent=2))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(report + "\n")
        print(f"\n[已写入] {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
