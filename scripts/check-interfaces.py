#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check-interfaces.py —— 连接器接口检查（朝向 / 插拔净空 / 贴边），板叔的一票否决门禁。

背景：DRC 查不出「连接器开口朝板内」「连接器离板边太远」「插拔路径被器件挡住」这类语义错误，
      6S-TP4056 返工就是布局时把连接器转了 180° 导致整板重排。本脚本把它变成可执行检查：
      检查到一票否决项（veto）时，无论加权分多高都判不通过，不得进入布线/导出。

检查内容（对每个连接器）：
  1) 识别：按封装/位号关键词分「板边连接器」（USB-C/HDMI/RJ45/DC 座/FPC…）与「排针/端子」。
  2) 朝向：板边连接器的开口方向由 rotation 反推（约定封装局部 -Y 为开口方向，逆时针为正），
     沿开口方向到板边的距离必须 ≤ mating_clearance（默认 12mm；板内插拔净空）。
     若距离 > 12mm 但连接器又贴着别的板边 → 一票否决「开口没朝外」。
  3) 贴边：开口方向到板边的距离减去连接器沿开口方向的外伸量 = 前沿离板边距离；
     超过 edge_margin_max（默认 80mil≈2mm）给 warn（凹进板内）。
  4) 插拔路径：前沿到板边之间的走廊（宽=连接器宽+两侧余量）内若压着别的器件 → 一票否决 blocked。
  5) 排针/端子：只做贴边检查（> 5mm 给 warn），不做朝向判定。

用法：
    python scripts/check-interfaces.py board.json [--rules design-rules.yaml] [--json] [--out report.md]
退出码：0=通过或有 warn；1=存在一票否决（veto）。

规则来源：rules/design-rules.yaml 的 placement.connector.*（缺失时用内置默认值）。
单位：EDA 坐标为 mil；mating_clearance 用 mm 配置并换算为 mil。
"""
import argparse
import json
import math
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
MM_TO_MIL = 1.0 / MIL_TO_MM

DEFAULTS = {
    "orientation": "outward",
    "mating_clearance_mm": 12.0,
    "edge_margin_max_mil": 80.0,
    "angle_tolerance_deg": 45.0,
    "blocker_margin_mil": 30.0,
    "header_max_edge_mil": 500.0,   # 排针/端子离板边超过 ~12.7mm 给 warn
    "edge_keywords": [
        "USB", "TYPE-C", "TYPE_C", "TYPEC", "HDMI", "RJ45", "RJ11", "ETHERNET",
        "DC-JACK", "DCJACK", "DC-005", "AUDIO", "PHONE", "LIGHTNING", "DISPLAYPORT",
        "FPC", "FFC", "SD-CARD", "TF-CARD", "MICRO-USB", "MICROUSB",
    ],
    "header_keywords": [
        "HDR", "HEADER", "XH2.54", "PH2.0", "ZH1.5", "TERMINAL", "SCREW", "JST",
        "CONN-TH", "WAFER", "PIN-H", "PINH",
    ],
}


def load_connector_rules(rules=None):
    """从 design-rules.yaml 的 placement.connector 读取参数，缺失用 DEFAULTS。"""
    out = dict(DEFAULTS)
    design = None
    if rules_loader is not None:
        try:
            design = rules_loader.load_rules(rules if isinstance(rules, str) else "design-rules.yaml")
        except Exception:
            design = None
    if isinstance(rules, dict):
        design = rules
    if not design:
        return out
    conn = None
    if rules_loader is not None:
        try:
            conn = rules_loader.get_path(design, "placement.connector") or None
        except Exception:
            conn = None
    if not isinstance(conn, dict):
        return out
    for key in ("orientation", "angle_tolerance_deg", "blocker_margin_mil",
                "header_max_edge_mil", "edge_keywords", "header_keywords",
                "mating_clearance_mm", "edge_margin_max_mil"):
        if key in conn and conn[key] is not None:
            out[key] = conn[key]
    # design-rules.yaml 里字段名为 edge_connector_keywords；兼容两种写法
    if "edge_connector_keywords" in conn and conn["edge_connector_keywords"]:
        out["edge_keywords"] = conn["edge_connector_keywords"]
    out["mating_clearance_mm"] = float(out["mating_clearance_mm"])
    out["mating_clearance_mil"] = out["mating_clearance_mm"] * MM_TO_MIL
    out["edge_margin_max_mil"] = float(out["edge_margin_max_mil"])
    out["angle_tolerance_deg"] = float(out["angle_tolerance_deg"])
    return out


def _count_pads_inside(bounds, pads, tol=1.0):
    n = 0
    for p in pads or []:
        x, y = p.get("x"), p.get("y")
        if x is None or y is None:
            continue
        if (bounds["minX"] - tol <= x <= bounds["maxX"] + tol
                and bounds["minY"] - tol <= y <= bounds["maxY"] + tol):
            n += 1
    return n


def get_board_bounds(snapshot):
    """板框矩形（与 score-board.py 同一套启发式：兼容 EDA 的 y 顶边与历史左下角约定）。"""
    outlines = snapshot.get("boardOutline", [])
    pads = snapshot.get("pads", [])
    rects = []
    xs, ys = [], []
    for o in outlines:
        poly = o.get("polygon")
        if poly and isinstance(poly, list) and poly[0] == "R" and len(poly) >= 5:
            x, y, w, h = poly[1], poly[2], poly[3], poly[4]
            c1 = {"minX": x, "maxX": x + w, "minY": y - h, "maxY": y}
            c2 = {"minX": x, "maxX": x + w, "minY": y, "maxY": y + h}
            rects.append(c1 if _count_pads_inside(c1, pads) > _count_pads_inside(c2, pads) else c2)
        path = o.get("path")
        if path:
            for pt in path:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    xs.append(pt[0]); ys.append(pt[1])
    if rects:
        b = {"minX": min(r["minX"] for r in rects), "maxX": max(r["maxX"] for r in rects),
             "minY": min(r["minY"] for r in rects), "maxY": max(r["maxY"] for r in rects)}
        if xs:
            b["minX"] = min(b["minX"], min(xs)); b["maxX"] = max(b["maxX"], max(xs))
            b["minY"] = min(b["minY"], min(ys)); b["maxY"] = max(b["maxY"], max(ys))
        return b
    if xs:
        return {"minX": min(xs), "maxX": max(xs), "minY": min(ys), "maxY": max(ys)}
    return None


def classify_connector(comp, rules):
    """返回 'edge' | 'header' | None。按封装/位号关键词判定。"""
    des = (comp.get("designator") or "").upper()
    fp = (comp.get("footprint") or "").upper()
    text = des + " " + fp
    for kw in rules["edge_keywords"]:
        if kw.upper() in text:
            return "edge"
    for kw in rules["header_keywords"]:
        if kw.upper() in text:
            return "header"
    if des.startswith(("J", "CN", "CON", "USB", "DC", "P")):
        # P 开头也可能是 P 沟道 MOS/PTC，排除常见非连接器前缀词
        if fp.startswith(("SOT", "SOD", "TO-", "D-PAK", "POWER")):
            return None
        return "header"
    return None


def pad_bbox(comp, pads_by_des, default_half=30.0):
    ps = pads_by_des.get(comp.get("designator"), [])
    xs, ys = [], []
    for p in ps:
        hw = max(p.get("w") or 0, 8.0) / 2.0
        hh = max(p.get("h") or 0, 8.0) / 2.0
        xs += [p["x"] - hw, p["x"] + hw]
        ys += [p["y"] - hh, p["y"] + hh]
    if xs:
        return min(xs), max(xs), min(ys), max(ys)
    cx, cy = comp.get("x", 0.0), comp.get("y", 0.0)
    return cx - default_half, cx + default_half, cy - default_half, cy + default_half


def opening_vector(rotation_deg):
    """封装局部 -Y 为开口方向，按 rotation 逆时针旋转（实测：rot=90 把局部 -Y 转到 +X）。"""
    th = math.radians(rotation_deg or 0.0)
    return math.sin(th), -math.cos(th)


def dist_along_ray(cx, cy, bounds, vx, vy):
    """从中心沿 (vx,vy) 到板框边界的距离（mil）；中心在框外时返回 0。"""
    best = None
    if abs(vx) > 1e-9:
        t = ((bounds["maxX"] - cx) if vx > 0 else (cx - bounds["minX"])) / abs(vx)
        best = t if best is None else min(best, t)
    if abs(vy) > 1e-9:
        t = ((bounds["maxY"] - cy) if vy > 0 else (cy - bounds["minY"])) / abs(vy)
        best = t if best is None else min(best, t)
    if best is None:
        return 0.0
    return max(0.0, float(best))


def nearest_edge_name(cx, cy, bounds):
    d = {
        "left": cx - bounds["minX"],
        "right": bounds["maxX"] - cx,
        "bottom": cy - bounds["minY"],
        "top": bounds["maxY"] - cy,
    }
    return min(d, key=d.get), d


def project_extent(bbox, cx, cy, vx, vy):
    """bbox 四个角沿 (vx,vy) 方向相对中心的最大投影（即朝该方向的最远伸出量）。"""
    x1, x2, y1, y2 = bbox
    vals = [(x - cx) * vx + (y - cy) * vy for x in (x1, x2) for y in (y1, y2)]
    return max(vals) if vals else 0.0


def bbox_corners(bbox):
    x1, x2, y1, y2 = bbox
    return [(x1, y1), (x1, y2), (x2, y1), (x2, y2),
            ((x1 + x2) / 2.0, (y1 + y2) / 2.0)]


def corridor_blockers(comp_des, own_bbox, center, open_vec, front_extent, corridor_depth,
                      other_bboxes, lateral_half, margin):
    """检查前沿到板边走廊内是否压着别的器件。返回被挡位号列表。"""
    cx, cy = center
    vx, vy = open_vec
    px, py = -vy, vx
    s0 = front_extent
    s1 = front_extent + corridor_depth
    half = lateral_half + margin
    blocked = []
    for des, bb in other_bboxes.items():
        if des == comp_des:
            continue
        for (x, y) in bbox_corners(bb):
            s = (x - cx) * vx + (y - cy) * vy
            t = (x - cx) * px + (y - cy) * py
            if s0 - 1e-6 <= s <= s1 + 1e-6 and abs(t) <= half + 1e-6:
                blocked.append(des)
                break
    return blocked


def check_interfaces(snapshot, rules=None):
    """主检查函数。返回 dict（含 connectors/violations/warnings/veto）。"""
    R = load_connector_rules(rules)
    comps = snapshot.get("components", []) or []
    pads = snapshot.get("pads", []) or []
    pads_by_des = {}
    for p in pads:
        pads_by_des.setdefault(p.get("designator"), []).append(p)
    bounds = get_board_bounds(snapshot)

    result = {
        "ok": True,
        "veto": False,
        "boardBounds": bounds,
        "connectorCount": 0,
        "edgeCount": 0,
        "headerCount": 0,
        "connectors": [],
        "violations": [],
        "warnings": [],
        "rules": {
            "mating_clearance_mm": R["mating_clearance_mm"],
            "mating_clearance_mil": round(R["mating_clearance_mil"], 2),
            "edge_margin_max_mil": R["edge_margin_max_mil"],
            "header_max_edge_mil": R["header_max_edge_mil"],
        },
    }

    # 所有器件的 bbox（用于走廊阻挡检查）
    all_bbox = {}
    for c in comps:
        all_bbox[c.get("designator")] = pad_bbox(c, pads_by_des)

    for comp in comps:
        kind = classify_connector(comp, R)
        if kind is None:
            continue
        des = comp.get("designator")
        cx, cy = comp.get("x", 0.0), comp.get("y", 0.0)
        bb = all_bbox.get(des) or pad_bbox(comp, pads_by_des)
        x1, x2, y1, y2 = bb
        rotation = comp.get("rotation", 0.0) or 0.0
        vx, vy = opening_vector(rotation)
        item = {
            "designator": des,
            "footprint": comp.get("footprint"),
            "kind": kind,
            "x": cx, "y": cy, "rotation": rotation,
            "bbox": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
            "opening": [round(vx, 3), round(vy, 3)],
            "issues": [],
            "status": "pass",
        }
        result["connectors"].append(item)
        result["connectorCount"] += 1
        if kind == "edge":
            result["edgeCount"] += 1
        else:
            result["headerCount"] += 1
            item["edge"] = None
            item["edgeDistanceMil"] = None
        if not bounds:
            item["status"] = "unknown"
            iss = {"designator": des, "type": "no-board-outline", "severity": "warn",
                   "detail": "缺少板框，无法检查连接器朝向/贴边"}
            item["issues"].append(iss)
            result["warnings"].append(iss)
            continue

        nearest, edge_d = nearest_edge_name(cx, cy, bounds)
        item["nearestEdge"] = nearest
        item["edgeDistanceMil"] = round(min(edge_d.values()), 1)
        d_along = dist_along_ray(cx, cy, bounds, vx, vy)
        item["openingDistanceMil"] = round(d_along, 1)

        if kind == "header":
            # 排针/端子：不做朝向判定，只提示离板边过远
            if min(edge_d.values()) > R["header_max_edge_mil"]:
                item["issues"].append({
                    "type": "far-from-edge", "severity": "warn",
                    "detail": f"排针/端子距最近板边 {min(edge_d.values()):.1f}mil > {R['header_max_edge_mil']:.0f}mil",
                })
            item["status"] = "warn" if item["issues"] else "pass"
            for iss in item["issues"]:
                if iss["severity"] == "warn":
                    result["warnings"].append({"designator": des, **iss})
            continue

        # ---- 板边连接器 ----
        front = project_extent(bb, cx, cy, vx, vy)
        lateral = max(abs((x - cx) * (-vy) + (y - cy) * vx)
                      for (x, y) in bbox_corners(bb))
        item["frontExtentMil"] = round(front, 1)
        recess = d_along - front
        item["recessMil"] = round(recess, 1)
        item["frontRecessMm"] = round(recess * MIL_TO_MM, 2)

        clearance = R["mating_clearance_mil"]
        if d_along <= clearance:
            item["orientationOk"] = True
        else:
            # 开口方向 12mm 内没有板边：如果它其实贴着别的边，就是朝向错了
            item["orientationOk"] = False
            near_edge = nearest
            if min(edge_d.values()) <= clearance:
                detail = (f"开口方向 ({vx:.2f},{vy:.2f}) 未朝外：沿开口 12mm 内无板边（{d_along:.0f}mil），"
                          f"最近板边是 {near_edge}（{min(edge_d.values()):.0f}mil）；"
                          f"疑似 rotation={rotation} 朝内，需转回开口朝外")
                item["issues"].append({"type": "orientation", "severity": "veto", "detail": detail})
            else:
                detail = (f"连接器距最近板边 {min(edge_d.values()):.0f}mil（> {clearance:.0f}mil≈{R['mating_clearance_mm']:.0f}mm），"
                          f"插头够不到/插拔空间不足")
                item["issues"].append({"type": "not-at-edge", "severity": "veto", "detail": detail})

        if item.get("orientationOk", False):
            if recess > R["edge_margin_max_mil"]:
                item["issues"].append({
                    "type": "recessed", "severity": "warn",
                    "detail": f"连接器前沿离板边 {recess:.0f}mil（{recess * MIL_TO_MM:.1f}mm），超过 {R['edge_margin_max_mil']:.0f}mil，建议贴近板边",
                })
            # 插拔路径走廊：前沿到板边
            if recess > 1.0:
                blocked = corridor_blockers(des, bb, (cx, cy), (vx, vy), front, recess,
                                            all_bbox, lateral, R["blocker_margin_mil"])
                if blocked:
                    item["issues"].append({
                        "type": "blocked", "severity": "veto",
                        "detail": "插拔路径（前沿→板边）被器件挡住：" + ", ".join(blocked),
                    })
                    item["blockedBy"] = blocked

        # 汇总状态
        sev = [iss["severity"] for iss in item["issues"]]
        if "veto" in sev:
            item["status"] = "veto"
        elif "warn" in sev:
            item["status"] = "warn"
        else:
            item["status"] = "pass"
        for iss in item["issues"]:
            entry = {"designator": des, **iss}
            if iss["severity"] == "veto":
                result["violations"].append(entry)
            else:
                result["warnings"].append(entry)

    result["veto"] = len(result["violations"]) > 0
    result["ok"] = not result["veto"]
    return result


def render_report(res):
    lines = []
    lines.append("# 连接器接口检查报告")
    lines.append("")
    lines.append(f"- 结论：**{'一票否决（不通过）' if res['veto'] else '通过'}**")
    lines.append(f"- 连接器 {res['connectorCount']} 个（板边 {res['edgeCount']} / 排针端子 {res['headerCount']}）")
    if res.get("boardBounds"):
        b = res["boardBounds"]
        lines.append(f"- 板框：({b['minX']}, {b['minY']}) → ({b['maxX']}, {b['maxY']})")
    lines.append("")
    lines.append("| 位号 | 封装 | 类型 | 最近板边 | 距边(mil) | 开口向量 | 前沿离边(mil) | 状态 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for c in res["connectors"]:
        lines.append(
            f"| {c['designator']} | {c.get('footprint') or ''} | {c['kind']} | {c.get('nearestEdge', '-')} | "
            f"{c.get('edgeDistanceMil', '-')} | {c.get('opening')} | {c.get('recessMil', '-')} | {c['status']} |")
    lines.append("")
    if res["violations"]:
        lines.append("## 一票否决项")
        lines.append("")
        for v in res["violations"]:
            lines.append(f"- **{v['designator']}** [{v['type']}] {v['detail']}")
        lines.append("")
    if res["warnings"]:
        lines.append("## 提醒")
        lines.append("")
        for w in res["warnings"]:
            lines.append(f"- {w['designator']} [{w['type']}] {w['detail']}")
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="连接器接口检查（朝向/插拔净空/贴边，一票否决）")
    ap.add_argument("snapshot", help="board-snapshot.js 导出的 board.json")
    ap.add_argument("--rules", help="design-rules.yaml 路径（默认 rules/design-rules.yaml）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 明细")
    ap.add_argument("--out", help="报告写入路径（Markdown）")
    args = ap.parse_args()

    with open(args.snapshot, "r", encoding="utf-8") as f:
        snapshot = json.load(f)
    res = check_interfaces(snapshot, rules=args.rules)
    report = render_report(res)
    print(report)
    if args.json:
        print("\n" + json.dumps(res, ensure_ascii=False, indent=2))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(report + "\n")
        print(f"\n[已写入] {args.out}")
    return 1 if res["veto"] else 0


if __name__ == "__main__":
    sys.exit(main())
