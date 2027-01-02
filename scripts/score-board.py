#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
score-board.py —— 板子体检评分器

消费 board-snapshot.js 导出的 board.json，计算量化指标并生成评分报告。
让 Agent 能自己判断「这版布局/布线好不好」，而不是靠人看图盲评。

用法：
    python score-board.py board.json [--rules rules/scoring.yaml] [--json] [--out report.md]

指标（每一项都有目标值，按达标情况给分；权重/阈值来自 rules/scoring.yaml）：
    1. 未布通网络数（目标 0）
    2. 总走线长（越短越好，但相对值，报告绝对值）
    3. 过孔数（越少越好）
    4. 去耦电容到所属 IC 电源脚距离 ≤2mm 达标率（目标 100%）
    5. courtyard 重叠数（目标 0，用包围盒近似）
    6. 器件距板边 ≥40mil 达标率（目标 100%）
    7. DRC 违规分类计数（目标 0）
    8. 飞线总长 / 每网络 HPWL（半周长，衡量布局紧密度）
    门禁（不计入加权分）：连接器接口（朝向/12mm 插拔走廊/贴边）由 check-interfaces.py 检查，
        一票否决（veto）时 _summary.gate='veto'，报告标「不得进入布线/导出」，总分保持不变。

总分 = 各权重之和（默认 90；权重合计即满分）。权重/阈值从 rules/scoring.yaml 读取，
去耦距离/网络命名约定从 rules/design-rules.yaml 读取；修改规则文件即可调整评分口径。

单位约定：EDA 坐标单位为 mil（1 mil = 0.0254 mm）。距离换算时按需处理。
"""
import argparse
import json
import math
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import rules_loader

# 连接器接口检查（一票否决门禁）；文件名带连字符，按路径加载
try:
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("check_interfaces_mod", os.path.join(HERE, "check-interfaces.py"))
    iface_mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(iface_mod)
except Exception:  # pragma: no cover
    iface_mod = None

MIL_TO_MM = 0.0254

# 默认值（与 rules/scoring.yaml、rules/design-rules.yaml 保持一致；规则文件缺失时兜底）
DEFAULT_WEIGHTS = {
    "unrouted": 20, "via": 15, "decoupling": 15,
    "courtyard": 10, "edge": 10, "drc": 20,
}
DEFAULT_THRESHOLDS = {
    "unrouted_penalty_per_net": 5,
    "via_good_max": 30,
    "via_penalty_step": 5,
    "via_penalty_per_step": 1,
    "decoupling_max_mm": 2.0,
    "edge_margin_mil": 40,
    "overlap_penalty_per_pair": 2,
    "drc_penalty_per_violation": 2,
    "bbox_default_w_mil": 60,
    "bbox_default_h_mil": 60,
}
DEFAULT_POWER_PATTERNS = ("VBUS", "VCC", "VDD", "BAT", "GND", "VIN", "VOUT", "+", "PWR", "5V", "3V3", "3.3V")
DEFAULT_GROUND_NAMES = ("GND", "VSS", "VEE", "AGND", "DGND", "PGND")
DEFAULT_CAP_PREFIXES = ("C", "CAP")


def resolve_rules(rules=None):
    """加载并合并规则：scoring.yaml（权重/阈值）+ design-rules.yaml（去耦/网络约定）。

    rules 参数可为 None（默认 rules/）、scoring.yaml 路径、或已合并的 dict。
    """
    if isinstance(rules, dict) and "weights" in rules and "thresholds" in rules:
        out = {
            "weights": dict(DEFAULT_WEIGHTS),
            "thresholds": dict(DEFAULT_THRESHOLDS),
            "power_patterns": DEFAULT_POWER_PATTERNS,
            "ground_names": DEFAULT_GROUND_NAMES,
            "cap_prefixes": DEFAULT_CAP_PREFIXES,
        }
        out["weights"].update(rules.get("weights") or {})
        out["thresholds"].update(rules.get("thresholds") or {})
        for key in ("power_patterns", "ground_names", "cap_prefixes"):
            if rules.get(key):
                out[key] = tuple(rules[key])
        return out
    try:
        scoring = rules_loader.load_rules(rules if isinstance(rules, str) else "scoring.yaml")
    except Exception:
        scoring = {}
    try:
        design = rules_loader.load_rules("design-rules.yaml")
    except Exception:
        design = {}

    weights = dict(DEFAULT_WEIGHTS)
    weights.update(scoring.get("weights") or {})
    thresholds = dict(DEFAULT_THRESHOLDS)
    thresholds.update(scoring.get("thresholds") or {})

    dec = design.get("decoupling") or {}
    if "high_freq_max_mm" in dec:
        thresholds["decoupling_max_mm"] = float(dec["high_freq_max_mm"])
    nets = design.get("nets") or {}
    return {
        "weights": weights,
        "thresholds": thresholds,
        "power_patterns": tuple(nets.get("power_patterns") or DEFAULT_POWER_PATTERNS),
        "ground_names": tuple(nets.get("ground_names") or DEFAULT_GROUND_NAMES),
        "cap_prefixes": tuple(dec.get("cap_footprint_prefixes") or DEFAULT_CAP_PREFIXES),
        "source": {"scoring": scoring.get("version"), "design": design.get("version")},
    }


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def parse_drc(drc):
    """从 DRC 结果里提取违规总数与分类计数，兼容多种返回结构。

    实测 V4.1.140 的 getDrcResult 形状：
      {state:'passed'|'failed', totalCount, failedItems, violations:[{ruleName,errorType,obj1Type,obj2Type,...}]}
    也兼容旧结构/嵌套树：每组 {name, list:[...]}，叶子含 errorType/errorObjType/ruleName；
    以及直接列表、空列表 []。
    """
    if drc is None:
        return {"total": None, "byType": {}, "raw": None}
    by_type = defaultdict(int)

    # 实测形状：顶层 dict 带 totalCount / violations
    if isinstance(drc, dict) and ("totalCount" in drc or "violations" in drc):
        viols = drc.get("violations") or []
        total = drc.get("totalCount")
        if not isinstance(total, (int, float)):
            total = len(viols)
        for v in viols:
            if not isinstance(v, dict):
                continue
            t = (v.get("errorType") or v.get("ruleName")
                 or v.get("errorObjType") or "unknown")
            by_type[str(t)] += 1
        return {"total": int(total), "byType": dict(by_type), "raw": drc}

    leaves = []

    def walk(node, depth=0):
        if depth > 10:
            return
        if isinstance(node, list):
            for item in node:
                walk(item, depth + 1)
        elif isinstance(node, dict):
            # 叶子判定：带 errorType / errorObjType / ruleName 且无再嵌套 list 的违规节点
            keys = list(node.keys())
            if ("errorType" in keys or "errorObjType" in keys) and "list" not in keys:
                leaves.append(node)
                return
            # 递归子 list
            if "list" in node:
                walk(node["list"], depth + 1)
            for v in node.values():
                if isinstance(v, (list, dict)):
                    walk(v, depth + 1)

    walk(drc)

    # 空列表/空结构 = 0 违规；有叶子则按叶子数计
    if isinstance(drc, list) and len(drc) == 0:
        total = 0
    elif leaves:
        total = len(leaves)
    else:
        total = None
    for leaf in leaves:
        t = (leaf.get("errorObjType") or leaf.get("errorType")
             or leaf.get("ruleName") or leaf.get("name") or "unknown")
        by_type[str(t)] += 1

    return {"total": total, "byType": dict(by_type), "raw": drc}


def bbox_overlap(a, b):
    """两个矩形（x,y,w,h）是否重叠（含边相触）。"""
    ax1, ay1 = a["x"] - a["w"] / 2, a["y"] - a["h"] / 2
    ax2, ay2 = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
    bx1, by1 = b["x"] - b["w"] / 2, b["y"] - b["h"] / 2
    bx2, by2 = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
    return not (ax2 <= bx1 or bx2 <= ax1 or ay2 <= by1 or by2 <= ay1)


def component_bbox(comp, pads, default_w=60, default_h=60):
    """用器件引脚包围盒近似器件 body 尺寸；无引脚时用默认尺寸。"""
    xs, ys = [], []
    for p in pads:
        if p.get("designator") == comp.get("designator"):
            xs.append(p["x"]); ys.append(p["y"])
    if xs:
        w = max(xs) - min(xs) + default_w / 2
        h = max(ys) - min(ys) + default_h / 2
        cx = (max(xs) + min(xs)) / 2
        cy = (max(ys) + min(ys)) / 2
        return {"x": cx, "y": cy, "w": max(w, default_w), "h": max(h, default_h)}
    return {"x": comp.get("x", 0), "y": comp.get("y", 0), "w": default_w, "h": default_h}


def _count_pads_inside(bounds, pads, tol=1.0):
    """统计落在矩形内的焊盘中心数，用于判定板框 Y 方向哪一种是约定。"""
    if not bounds:
        return 0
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
    """从板框折线推断板框矩形。

    兼容：
      - polygon ['R', x, y, w, h]：实测 EDA 输出 y 为顶边、向下延伸（[y-h, y]）；
        历史快照/黄金数据用左下角约定（[y, y+h]）；用焊盘落点数量自动选更合理的一种。
      - path 点数组。
    """
    outlines = snapshot.get("boardOutline", [])
    pads = snapshot.get("pads", [])
    rects = []
    xs, ys = [], []
    for o in outlines:
        poly = o.get("polygon")
        if poly and isinstance(poly, list) and poly[0] == "R" and len(poly) >= 5:
            x, y, w, h = poly[1], poly[2], poly[3], poly[4]
            cand_yup = {"minX": x, "maxX": x + w, "minY": y - h, "maxY": y}   # EDA 实测：y 为顶边
            cand_ybottom = {"minX": x, "maxX": x + w, "minY": y, "maxY": y + h}  # 左下角约定
            n_up = _count_pads_inside(cand_yup, pads)
            n_bottom = _count_pads_inside(cand_ybottom, pads)
            rects.append(cand_yup if n_up > n_bottom else cand_ybottom)
        path = o.get("path")
        if path:
            for pt in path:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    xs.append(pt[0]); ys.append(pt[1])
    if rects:
        if xs:
            return {"minX": min(min(xs), min(r["minX"] for r in rects)),
                    "maxX": max(max(xs), max(r["maxX"] for r in rects)),
                    "minY": min(min(ys), min(r["minY"] for r in rects)),
                    "maxY": max(max(ys), max(r["maxY"] for r in rects))}
        # 多个矩形取并集
        return {"minX": min(r["minX"] for r in rects), "maxX": max(r["maxX"] for r in rects),
                "minY": min(r["minY"] for r in rects), "maxY": max(r["maxY"] for r in rects)}
    if xs:
        return {"minX": min(xs), "minY": min(ys), "maxX": max(xs), "maxY": max(ys)}
    return None


def compute_net_hpwl(pads):
    """每个网络的 HPWL（半周长）：(maxX-minX)+(maxY-minY)，跨区走线的度量。"""
    nets = defaultdict(list)
    for p in pads:
        if p.get("net"):
            nets[p["net"]].append(p)
    hpwl = {}
    for net, ps in nets.items():
        if len(ps) < 2:
            hpwl[net] = 0
            continue
        xs = [p["x"] for p in ps]; ys = [p["y"] for p in ps]
        hpwl[net] = (max(xs) - min(xs)) + (max(ys) - min(ys))
    return hpwl


def is_power_net(net, patterns=None):
    """判断网络名是否为电源/地（用于去耦电容归属推断）。"""
    n = (net or "").upper()
    pats = patterns or DEFAULT_POWER_PATTERNS
    return any(k in n for k in pats)


def identify_decoupling_caps(components, pads, prefixes=None):
    """启发式识别去耦电容：位号 C 开头，且至少一个引脚接电源网络、另一个接地。"""
    by_des = defaultdict(list)
    for p in pads:
        by_des[p.get("designator")].append(p)

    prefixes = prefixes or DEFAULT_CAP_PREFIXES
    caps = []
    for c in components:
        des = (c.get("designator") or "")
        if not any(des.upper().startswith(str(px).upper()) for px in prefixes):
            continue
        ps = by_des.get(des, [])
        nets = [p.get("net") for p in ps]
        has_pwr = any(is_power_net(n) for n in nets if n)
        has_gnd = any((n or "").upper() == "GND" for n in nets)
        if has_pwr and has_gnd:
            caps.append({"designator": des, "pads": ps, "comp": c})
    return caps


def find_ic_power_pads(components, pads, cap_pads):
    """找到电容电源脚附近的 IC 电源脚（最近的非电容器件上的同网络引脚）。"""
    cap_net = None
    for p in cap_pads:
        if is_power_net(p.get("net")):
            cap_net = p.get("net")
            break
    if not cap_net:
        return []
    # 候选：同网络、且不属于该电容本身、属于 IC（U 开头或大器件）的引脚
    candidates = []
    for p in pads:
        if p.get("net") == cap_net and p.get("designator") != cap_pads[0].get("designator"):
            candidates.append(p)
    return candidates


def compute_decoupling_distance(caps, pads, max_mm=2.0):
    """计算每个去耦电容到所属 IC 电源脚的最近距离，返回达标统计。"""
    results = []
    for cap in caps:
        cap_pads = cap["pads"]
        ic_pads = find_ic_power_pads([], pads, cap_pads)
        if not ic_pads:
            continue
        # 电容中心
        cx = sum(p["x"] for p in cap_pads) / len(cap_pads)
        cy = sum(p["y"] for p in cap_pads) / len(cap_pads)
        dmin = min(math.hypot(p["x"] - cx, p["y"] - cy) for p in ic_pads)
        dmm = dmin * MIL_TO_MM
        results.append({
            "designator": cap["designator"],
            "dist_mil": round(dmin, 1),
            "dist_mm": round(dmm, 3),
            "ok": dmm <= max_mm,
        })
    return results


def compute_edge_distance(components, board_bounds, margin=40.0):
    """器件距板边距离，检查 ≥margin mil 达标率。"""
    if not board_bounds:
        return []
    results = []
    min_x, min_y = board_bounds["minX"], board_bounds["minY"]
    max_x, max_y = board_bounds["maxX"], board_bounds["maxY"]
    for c in components:
        x, y = c.get("x", 0), c.get("y", 0)
        d = min(x - min_x, max_x - x, y - min_y, max_y - y)
        results.append({
            "designator": c.get("designator"),
            "dist_mil": round(d, 1),
            "ok": d >= margin,
        })
    return results


def compute_courtyard_overlaps(components, pads, default_w=60, default_h=60):
    """用包围盒近似检测 courtyard 重叠（IPC-7351B 建议两器件最小间距 0.5mm≈20mil）。"""
    bboxes = []
    for c in components:
        bb = component_bbox(c, pads, default_w=default_w, default_h=default_h)
        bb["designator"] = c.get("designator")
        bboxes.append(bb)
    overlaps = []
    for i in range(len(bboxes)):
        for j in range(i + 1, len(bboxes)):
            if bbox_overlap(bboxes[i], bboxes[j]):
                overlaps.append((bboxes[i]["designator"], bboxes[j]["designator"]))
    return overlaps


def detect_unrouted_nets(snapshot, pads):
    """未布通网络：网表里有、但走线/铜皮里没出现（且非单焊盘网络）的网络。"""
    nets_in_pads = defaultdict(int)
    for p in pads:
        if p.get("net"):
            nets_in_pads[p["net"]] += 1

    routed_nets = set()
    for t in snapshot.get("tracks", []):
        if t.get("net"):
            routed_nets.add(t["net"])
    for r in snapshot.get("regions", []):
        if r.get("net"):
            routed_nets.add(r["net"])

    unrouted = []
    for net, cnt in nets_in_pads.items():
        if cnt >= 2 and net not in routed_nets:
            unrouted.append(net)
    return unrouted


def score(snapshot, rules=None):
    """主评分函数。返回 (总分, 明细)。总分=权重之和（默认满分 90），权重/阈值来自 rules/scoring.yaml。"""
    r = resolve_rules(rules)
    w = r["weights"]
    th = r["thresholds"]
    components = snapshot.get("components", [])
    pads = snapshot.get("pads", [])
    board_bounds = get_board_bounds(snapshot)
    detail = {}

    # 1. 未布通网络
    unrouted = detect_unrouted_nets(snapshot, pads)
    detail["unrouted"] = {"nets": unrouted, "count": len(unrouted), "score": 0}
    detail["unrouted"]["score"] = max(
        0, w["unrouted"] - len(unrouted) * th["unrouted_penalty_per_net"]
    )

    # 2. 总走线长（报告绝对值，不做主观扣分，但纳入 report）
    total_len = snapshot.get("totalTrackLength", 0)
    detail["totalTrackLength"] = {"value_mil": total_len, "value_mm": round(total_len * MIL_TO_MM, 1)}

    # 3. 过孔数
    via_count = snapshot.get("viaCount", 0)
    # 经验：小型板过孔 <30 算好，>80 偏多。按线性扣。
    if via_count <= th["via_good_max"]:
        via_score = w["via"]
    else:
        over = via_count - th["via_good_max"]
        steps = over // th["via_penalty_step"]
        via_score = max(0, w["via"] - steps * th["via_penalty_per_step"])
    detail["via"] = {"count": via_count, "score": via_score}

    # 4. 去耦距离
    caps = identify_decoupling_caps(components, pads, prefixes=r["cap_prefixes"])
    dec_res = compute_decoupling_distance(caps, pads, max_mm=th["decoupling_max_mm"])
    if dec_res:
        ok_cnt = sum(1 for r_ in dec_res if r_["ok"])
        rate = ok_cnt / len(dec_res)
        dec_score = round(w["decoupling"] * rate, 1)
    else:
        rate, ok_cnt, dec_score = None, None, w["decoupling"]  # 无去耦电容则不扣分
    detail["decoupling"] = {"results": dec_res, "ok": ok_cnt, "total": len(dec_res),
                            "rate": rate, "score": dec_score, "max_mm": th["decoupling_max_mm"]}

    # 5. courtyard 重叠
    overlaps = compute_courtyard_overlaps(
        components, pads,
        default_w=th["bbox_default_w_mil"], default_h=th["bbox_default_h_mil"],
    )
    overlap_score = max(0, w["courtyard"] - len(overlaps) * th["overlap_penalty_per_pair"])
    detail["courtyard"] = {"overlaps": overlaps, "count": len(overlaps), "score": overlap_score}

    # 6. 器件距板边
    edge_res = compute_edge_distance(components, board_bounds, margin=th["edge_margin_mil"])
    if edge_res:
        edge_ok = sum(1 for r_ in edge_res if r_["ok"])
        edge_rate = edge_ok / len(edge_res)
        edge_score = round(w["edge"] * edge_rate, 1)
    else:
        edge_ok, edge_rate, edge_score = None, None, w["edge"]
    detail["edge"] = {"results": edge_res, "ok": edge_ok, "total": len(edge_res),
                      "rate": edge_rate, "score": edge_score, "margin_mil": th["edge_margin_mil"]}

    # 7. DRC
    drc = parse_drc(snapshot.get("drc"))
    drc_total = drc["total"]
    if drc_total is None:
        drc_score = w["drc"]  # 无法解析则中性给满分，避免误扣
        drc_state = "unknown"
    elif drc_total == 0:
        drc_score = w["drc"]
        drc_state = "clean"
    else:
        drc_score = max(0, w["drc"] - drc_total * th["drc_penalty_per_violation"])
        drc_state = "violations"
    detail["drc"] = {"total": drc_total, "byType": drc["byType"], "state": drc_state, "score": drc_score}

    # 7.5 连接器接口（朝向/插拔净空）—— 一票否决门禁，不占权重分（保历史基线可比）
    iface = None
    try:
        iface = iface_mod.check_interfaces(snapshot) if iface_mod else None
    except Exception as e:
        iface = {"ok": False, "veto": False, "error": str(e), "connectors": [], "violations": [], "warnings": []}
    if iface is None:
        iface = {"ok": False, "veto": False, "error": "check-interfaces.py 未加载",
                 "connectors": [], "violations": [], "warnings": []}
    detail["interfaces"] = iface

    # 8. 飞线总长 / HPWL
    hpwl = compute_net_hpwl(pads)
    total_hpwl = sum(hpwl.values())
    detail["hpwl"] = {"perNet": hpwl, "total_mil": round(total_hpwl, 1),
                      "total_mm": round(total_hpwl * MIL_TO_MM, 1)}

    total_score = (detail["unrouted"]["score"] + via_score + dec_score
                   + overlap_score + edge_score + drc_score)
    detail["_summary"] = {
        "total": round(total_score, 1),
        "components": len(components),
        "pads": len(pads),
        "nets": len(hpwl),
        "tracks": snapshot.get("trackCount", 0),
        "vias": via_count,
        "regions": snapshot.get("regionCount", 0),
        "boardBounds": board_bounds,
        "veto": bool(iface.get("veto")),
        "gate": "veto" if iface.get("veto") else "pass",
    }
    detail["_rules"] = {"weights": w, "thresholds": th, "maxTotal": sum(w.values())}
    return round(total_score, 1), detail


def render_report(score, detail):
    """生成 Markdown 报告。"""
    lines = []
    lines.append("# 板子体检报告")
    lines.append("")
    s = detail["_summary"]
    max_total = detail.get("_rules", {}).get("maxTotal", 100)
    lines.append(f"## 总览")
    lines.append("")
    lines.append(f"- **总分：{score} / {max_total}**")
    iface = detail.get("interfaces") or {}
    if iface.get("veto"):
        v_names = ", ".join(sorted({v.get("designator", "?") for v in iface.get("violations", [])}))
        lines.append(f"- **门禁（连接器朝向/插拔净空）：一票否决（{v_names}）— 不得进入布线/导出**")
    else:
        lines.append("- 门禁（连接器朝向/插拔净空）：通过")
    lines.append(f"- 器件数：{s['components']}　焊盘数：{s['pads']}　网络数：{s['nets']}")
    lines.append(f"- 走线段数：{s['tracks']}　过孔数：{s['vias']}　铜皮区：{s['regions']}")
    if s["boardBounds"]:
        b = s["boardBounds"]
        lines.append(f"- 板框：({b['minX']}, {b['minY']}) → ({b['maxX']}, {b['maxY']})")
    lines.append("")
    lines.append("## 各项指标")
    lines.append("")
    lines.append("| 指标 | 数值 | 得分 |")
    lines.append("| --- | --- | --- |")
    lines.append(f"| 未布通网络 | {detail['unrouted']['count']} | {detail['unrouted']['score']}/20 |")
    lines.append(f"| 总走线长 | {detail['totalTrackLength']['value_mm']} mm | — |")
    lines.append(f"| 过孔数 | {detail['via']['count']} | {detail['via']['score']}/15 |")
    dec = detail["decoupling"]
    dec_txt = f"{dec['ok']}/{dec['total']}" if dec["total"] else "无去耦电容"
    lines.append(f"| 去耦距离≤2mm | {dec_txt} | {dec['score']}/15 |")
    lines.append(f"| courtyard 重叠 | {detail['courtyard']['count']} | {detail['courtyard']['score']}/10 |")
    edge = detail["edge"]
    edge_txt = f"{edge['ok']}/{edge['total']}" if edge["total"] else "板框未知"
    lines.append(f"| 距板边≥40mil | {edge_txt} | {edge['score']}/10 |")
    drc = detail["drc"]
    lines.append(f"| DRC 违规 | {drc['total'] if drc['total'] is not None else '未知'} | {drc['score']}/20 |")
    iface = detail.get("interfaces") or {}
    if iface.get("connectorCount"):
        n_veto = len(iface.get("violations") or [])
        lines.append(f"| 连接器接口（门禁） | {iface.get('connectorCount', 0)} 个 / 否决 {n_veto} | {'通过' if not iface.get('veto') else '否决'} |")
    lines.append(f"| 飞线 HPWL 总长 | {detail['hpwl']['total_mm']} mm | — |")
    lines.append("")
    # 明细
    if detail["unrouted"]["nets"]:
        lines.append("### 未布通网络")
        lines.append("")
        lines.append(", ".join(detail["unrouted"]["nets"]))
        lines.append("")
    if detail["courtyard"]["overlaps"]:
        lines.append("### courtyard 重叠")
        lines.append("")
        for a, b in detail["courtyard"]["overlaps"]:
            lines.append(f"- {a} ↔ {b}")
        lines.append("")
    if drc["byType"]:
        lines.append("### DRC 违规分类")
        lines.append("")
        for t, n in drc["byType"].items():
            lines.append(f"- {t}: {n}")
        lines.append("")
    iface = detail.get("interfaces") or {}
    if iface.get("violations"):
        lines.append("### 一票否决项（连接器接口）")
        lines.append("")
        for v in iface["violations"]:
            lines.append(f"- **{v.get('designator')}** [{v.get('type')}] {v.get('detail')}")
        lines.append("")
    dec_res = detail["decoupling"]["results"]
    if dec_res:
        bad = [r for r in dec_res if not r["ok"]]
        if bad:
            lines.append("### 去耦超标（>2mm）")
            lines.append("")
            for r in bad:
                lines.append(f"- {r['designator']}: {r['dist_mm']} mm")
            lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="板子体检评分器")
    ap.add_argument("snapshot", help="board-snapshot.js 导出的 board.json 路径")
    ap.add_argument("--rules", help="评分规则 yaml（默认 rules/scoring.yaml；权重/阈值从该文件读取）")
    ap.add_argument("--json", action="store_true", help="额外输出 JSON 明细")
    ap.add_argument("--out", help="报告输出路径（Markdown）")
    args = ap.parse_args()

    snapshot = load_json(args.snapshot)
    score_val, detail = score(snapshot, args.rules)
    report = render_report(score_val, detail)

    print(report)
    if args.json:
        print("\n" + json.dumps(detail, ensure_ascii=False, indent=2))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(report + "\n")
        print(f"\n[已写入] {args.out}")


if __name__ == "__main__":
    main()
