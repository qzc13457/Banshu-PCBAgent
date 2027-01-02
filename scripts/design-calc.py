#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
design-calc.py —— 设计前置计算器（选型/布局/布线前「先算」而不是背数字）。

子命令：
  trace-width   载流 → 推荐线宽（IPC-2221 公式 + rules/design-rules.yaml 载流表，取更保守值）
  vias          电流/功耗 → 过孔数量（载流 + 热 + 电源阵列最小值）
  power-budget  用电负载 → 总功耗、输入电流，并给出输入主干线宽/过孔建议
  impedance     微带线/带状线/差分微带线 阻抗估算，或按目标阻抗反推线宽（--target / --preset usb2）

规则来源：rules/design-rules.yaml（trace_width.current_table / inner_layer_factor /
  high_current_threshold_a、via.*、highspeed.diff_impedance_ohm）。所有结果都是工程估算，
  投板前以板厂叠层/阻抗计算和器件 Datasheet 为准。

用法示例：
  python scripts/design-calc.py trace-width --current 3
  python scripts/design-calc.py trace-width --current 3 --layer inner
  python scripts/design-calc.py vias --current 3
  python scripts/design-calc.py vias --current 2 --power 1.5 --dt-max 40
  python scripts/design-calc.py power-budget --input 5 --efficiency 0.85 --load "3.3V:0.5" --load "灯带:5V:2"
  python scripts/design-calc.py impedance --type diff --width 0.35 --height 0.2 --spacing 0.2 --er 4.2
  python scripts/design-calc.py impedance --type diff --preset usb2 --height 0.2 --spacing 0.2 --er 4.2
"""
import argparse
import json
import math
import os
import re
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
DEFAULT_CURRENT_TABLE = [
    {"width_mil": 10, "current_a": 0.89},
    {"width_mil": 20, "current_a": 1.46},
    {"width_mil": 30, "current_a": 1.96},
    {"width_mil": 50, "current_a": 2.84},
    {"width_mil": 100, "current_a": 4.70},
]


def load_rules(rules=None):
    design = None
    if rules_loader is not None:
        try:
            design = rules_loader.load_rules(rules if isinstance(rules, str) else "design-rules.yaml")
        except Exception:
            design = None
    g = (lambda path, default: rules_loader.get_path(design or {}, path, default)) if rules_loader else (lambda p, d: d)
    table = g("trace_width.current_table", DEFAULT_CURRENT_TABLE) or DEFAULT_CURRENT_TABLE
    return {
        "table": table,
        "inner_factor": float(g("trace_width.inner_layer_factor", 0.5)),
        "high_current_a": float(g("trace_width.high_current_threshold_a", 3.0)),
        "min_track_mil": float(g("trace_width.min_mil", 6)),
        "via_current_a": float(g("via.current_per_via_a", 1.0)),
        "via_array_min": int(g("via.power_array_min", 4)),
        "via_drill_mil": float(g("via.drill_mil", 12)),
        "via_dia_mil": float(g("via.diameter_mil", 24)),
        "via_pitch_min_mil": float(g("via.power_pitch_min_mil", 31.5)),
        "via_pitch_max_mil": float(g("via.power_pitch_max_mil", 47.2)),
        "diff_targets": g("highspeed.diff_impedance_ohm", {}) or {},
    }


def _table_width_mil(current, table, oz=1.0):
    """按 YAML 载流表（1oz 基准）log-log 插值/外推所需线宽（mil）。"""
    pts = sorted([(float(r["current_a"]), float(r["width_mil"])) for r in table if r.get("current_a")])
    if not pts or current <= 0:
        return 0.0
    if current <= pts[0][0]:
        w = pts[0][1] * (current / pts[0][0])
    else:
        w = None
        for (i1, w1), (i2, w2) in zip(pts, pts[1:]):
            if current <= i2:
                t = math.log(current / i1) / math.log(i2 / i1)
                w = w1 * (w2 / w1) ** t
                break
        if w is None:
            i_last, w_last = pts[-1]
            w = w_last * (current / i_last) ** (1.0 / 0.725)
    return w / max(oz, 1e-9)


def ipc_trace_width_mil(current, layer="outer", dt_c=10.0, oz=1.0):
    """IPC-2221 外层/内层载流公式：I = k·ΔT^0.44·A^0.725（A 为 mil²）。"""
    k = 0.048 if layer == "outer" else 0.024
    area = (current / (k * (dt_c ** 0.44))) ** (1.0 / 0.725)
    thickness_mil = 1.378 * oz
    return area / thickness_mil


def calc_trace_width(current, layer="outer", dt_c=10.0, oz=1.0, rules=None):
    R = load_rules(rules)
    layer = "inner" if str(layer).lower().startswith("in") else "outer"
    ipc = ipc_trace_width_mil(current, layer, dt_c, oz)
    table = _table_width_mil(current, R["table"], oz=oz)
    if layer == "inner":
        table /= R["inner_factor"]
    raw = max(ipc, table, R["min_track_mil"] if current > 0 else 0.0)
    rec_mil = math.ceil(raw - 1e-9)
    notes = []
    if current > R["high_current_a"]:
        notes.append(f"电流 {current}A > {R['high_current_a']}A：优先铺铜/开窗加锡，或 2oz 铜/更宽走线")
    if layer == "inner":
        notes.append(f"内层按 {R['inner_factor']} 系数折减（同电流线宽约为外层 {1 / R['inner_factor']:.1f} 倍）")
    notes.append("结果 = max(IPC-2221 公式, rules 载流表) 并向上取整到 1mil；10℃ 温升、1oz 基准")
    return {
        "current_a": current, "layer": layer, "delta_t_c": dt_c, "copper_oz": oz,
        "ipc_width_mil": round(ipc, 2), "table_width_mil": round(table, 2),
        "recommended_mil": int(rec_mil),
        "recommended_mm": round(rec_mil * MIL_TO_MM, 3),
        "notes": notes,
    }


def calc_vias(current=0.0, power_w=None, dt_max_c=40.0, rth_per_via_c_w=80.0, rules=None):
    R = load_rules(rules)
    per_via = R["via_current_a"]
    n_cur = int(math.ceil(current / per_via - 1e-9)) if current and current > 0 else 0
    n_th = int(math.ceil(power_w * rth_per_via_c_w / dt_max_c - 1e-9)) if power_w and power_w > 0 else 0
    active = (current and current > 0) or (power_w and power_w > 0)
    n = max(n_cur, n_th, R["via_array_min"] if active else 1)
    notes = []
    notes.append(f"单孔载流按 {per_via}A（Ø{R['via_drill_mil']:.0f}/{R['via_dia_mil']:.0f}mil）")
    if power_w:
        notes.append(f"热过孔估算：{power_w}W × {rth_per_via_c_w}℃/W ÷ {dt_max_c}℃ → {n_th} 个（每孔热阻按 {rth_per_via_c_w}℃/W 经验值，供量级参考）")
    if active:
        notes.append(f"铺铜/电源过孔阵列不少于 {R['via_array_min']} 个，pitch 建议 "
                     f"{R['via_pitch_min_mil'] * MIL_TO_MM:.1f}~{R['via_pitch_max_mil'] * MIL_TO_MM:.1f}mm")
    return {
        "current_a": current, "power_w": power_w,
        "count_by_current": n_cur, "count_by_thermal": n_th,
        "array_min": R["via_array_min"], "recommended": n,
        "via_drill_mil": R["via_drill_mil"], "via_diameter_mil": R["via_dia_mil"],
        "pitch_mm": [round(R["via_pitch_min_mil"] * MIL_TO_MM, 2), round(R["via_pitch_max_mil"] * MIL_TO_MM, 2)],
        "notes": notes,
    }


def _num(s):
    return float(re.sub(r"[vVaAwW]$", "", str(s).strip()))


def parse_load(spec):
    """'V:A' 或 '名称:V:A' → (name, voltage, current)；容忍 3.3V/0.5A 这种带单位写法。"""
    parts = [p.strip() for p in str(spec).split(":")]
    if len(parts) == 2:
        return f"L{parse_load.idx}", _num(parts[0]), _num(parts[1])
    if len(parts) == 3:
        return parts[0], _num(parts[1]), _num(parts[2])
    raise ValueError(f"负载格式应为 V:A 或 名称:V:A，收到：{spec}")


parse_load.idx = 0


def calc_power_budget(input_v, load_specs, efficiency=0.85, rules=None):
    loads = []
    for spec in load_specs or []:
        parse_load.idx += 1
        name, v, i = parse_load(spec)
        loads.append({"name": name, "voltage_v": v, "current_a": i, "power_w": round(v * i, 3)})
    out_w = sum(l["power_w"] for l in loads)
    if input_v <= 0:
        raise ValueError("输入电压必须 > 0")
    eff = efficiency if 0 < efficiency <= 1 else 0.85
    in_w = out_w / eff
    in_i = in_w / input_v
    trace = calc_trace_width(in_i, "outer", 10.0, 1.0, rules)
    vias = calc_vias(in_i, None, 40.0, 80.0, rules)
    notes = []
    notes.append(f"效率按 {eff * 100:.0f}% 估算；实际以电源方案效率曲线为准")
    notes.append("输入主干线宽/过孔按输出总功率折算到输入电流给出")
    return {
        "input_voltage_v": input_v, "efficiency": eff,
        "loads": loads, "total_output_w": round(out_w, 3),
        "input_power_w": round(in_w, 3), "input_current_a": round(in_i, 3),
        "suggestion": {"trace_mil": trace["recommended_mil"], "vias": vias["recommended"],
                       "trace_detail": trace},
        "notes": notes,
    }


# ==================== 阻抗估算 ====================

def microstrip_z0(w_mm, h_mm, er):
    """单端微带线（Hammerstad 近似，忽略铜厚）。返回 (Z0, er_eff)。"""
    if w_mm <= 0 or h_mm <= 0 or er <= 1:
        raise ValueError("width/height 必须 > 0，er 必须 > 1")
    u = w_mm / h_mm
    a = 1 + (1 / 49) * math.log((u ** 4 + (u / 52) ** 2) / (u ** 4 + 0.432)) + (1 / 18.7) * math.log(1 + (u / 18.1) ** 3)
    b = 0.564 * ((er - 0.9) / (er + 3)) ** 0.053
    er_eff = (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u) ** (-a * b)
    if u <= 1:
        z0 = (60 / math.sqrt(er_eff)) * math.log(8 / u + u / 4)
    else:
        z0 = (120 * math.pi) / (math.sqrt(er_eff) * (u + 1.393 + 0.667 * math.log(u + 1.444)))
    return z0, er_eff


def stripline_z0(w_mm, b_mm, er, t_mm=0.035):
    """带状线（上下地平面间距 b，导体居中）。返回 (Z0, er)。"""
    if w_mm <= 0 or b_mm <= 0 or er <= 1:
        raise ValueError("width/height 必须 > 0，er 必须 > 1")
    z0 = (60 / math.sqrt(er)) * math.log(1.9 * (b_mm + t_mm) / (0.8 * w_mm + t_mm))
    return z0, er


def coupled_microstrip_zdiff(w_mm, s_mm, h_mm, er):
    """边沿耦合差分微带线估算：Zdiff ≈ 2·Z0·(1 - 0.48·e^(-0.96·s/h))。返回 (Zdiff, Z0, er_eff)。"""
    if s_mm <= 0:
        raise ValueError("spacing 必须 > 0")
    z0, er_eff = microstrip_z0(w_mm, h_mm, er)
    zdiff = 2 * z0 * (1 - 0.48 * math.exp(-0.96 * s_mm / h_mm))
    return zdiff, z0, er_eff


def calc_impedance(kind="microstrip", width=None, height=None, er=4.2, spacing=None,
                   thickness=0.035, target=None, rules=None):
    R = load_rules(rules)
    kind = (kind or "microstrip").lower()
    notes = ["公式为工程估算（忽略阻焊/铜厚/蚀刻因子影响），投板前以板厂阻抗计算/叠层为准"]
    result = {"type": kind, "width_mm": width, "height_mm": height, "er": er,
              "spacing_mm": spacing, "thickness_mm": thickness}
    if target is not None:
        def fn(w):
            return _z_at(kind, w, height, er, spacing, thickness)
        lo, hi = 0.02, 5.0
        if fn(lo) < target or fn(hi) > target:
            result["solveError"] = "目标阻抗超出可解范围（0.02~5mm 线宽）"
        else:
            for _ in range(60):
                mid = (lo + hi) / 2
                if fn(mid) > target:
                    lo = mid
                else:
                    hi = mid
            result["suggestedWidthMm"] = round((lo + hi) / 2, 3)
            width = result["suggestedWidthMm"]
            result["width_mm"] = width
            notes.append(f"已按目标 {target}Ω 反推线宽：{width}mm（在给定 height/er/spacing 下）")
    if width is None or height is None:
        if "suggestedWidthMm" not in result:
            raise ValueError("需要 --width 与 --height（或给 --target 自动求解线宽）")
    z, z0, er_eff = _z_detail(kind, width, height, er, spacing, thickness)
    result["impedance_ohm"] = round(z, 2)
    if kind == "diff":
        result["singleEndedZ0_ohm"] = round(z0, 2)
        result["er_eff"] = round(er_eff, 3)
    elif kind == "microstrip":
        result["er_eff"] = round(er_eff, 3)
    result["target_ohm"] = target
    result["notes"] = notes
    result["presets"] = {k: v for k, v in (R.get("diff_targets") or {}).items() if isinstance(v, (int, float))}
    return result


def _z_at(kind, w, h, er, s, t):
    if kind == "diff":
        return coupled_microstrip_zdiff(w, s, h, er)[0]
    if kind == "stripline":
        return stripline_z0(w, h, er, t)[0]
    return microstrip_z0(w, h, er)[0]


def _z_detail(kind, w, h, er, s, t):
    if kind == "diff":
        zd, z0, eff = coupled_microstrip_zdiff(w, s, h, er)
        return zd, z0, eff
    if kind == "stripline":
        z, _ = stripline_z0(w, h, er, t)
        return z, z, er
    z, eff = microstrip_z0(w, h, er)
    return z, z, eff


def _print(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser(description="板叔设计前置计算器（线宽/过孔/功耗/阻抗）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("trace-width", help="载流 → 推荐线宽")
    p1.add_argument("--current", type=float, required=True, help="电流 A")
    p1.add_argument("--layer", default="outer", choices=["outer", "inner"], help="外层/内层")
    p1.add_argument("--dt", type=float, default=10.0, help="允许温升 ℃（默认 10）")
    p1.add_argument("--oz", type=float, default=1.0, help="铜厚 oz（默认 1）")
    p1.add_argument("--rules", help="design-rules.yaml")
    p1.add_argument("--json", action="store_true")

    p2 = sub.add_parser("vias", help="电流/功耗 → 过孔数量")
    p2.add_argument("--current", type=float, default=0.0, help="载流 A")
    p2.add_argument("--power", type=float, help="需散掉的功耗 W（可选，算热过孔）")
    p2.add_argument("--dt-max", type=float, default=40.0, help="允许温升 ℃（默认 40）")
    p2.add_argument("--rth-per-via", type=float, default=80.0, help="单过孔热阻 ℃/W（经验值，默认 80）")
    p2.add_argument("--rules", help="design-rules.yaml")
    p2.add_argument("--json", action="store_true")

    p3 = sub.add_parser("power-budget", help="负载 → 总功耗/输入电流/输入主干建议")
    p3.add_argument("--input", type=float, required=True, help="输入电压 V")
    p3.add_argument("--efficiency", type=float, default=0.85, help="转换效率（默认 0.85）")
    p3.add_argument("--load", action="append", required=True, help="负载 'V:A' 或 '名称:V:A'，可重复")
    p3.add_argument("--rules", help="design-rules.yaml")
    p3.add_argument("--json", action="store_true")

    p4 = sub.add_parser("impedance", help="阻抗估算 / 按目标反推线宽")
    p4.add_argument("--type", default="microstrip", choices=["microstrip", "stripline", "diff"])
    p4.add_argument("--width", type=float, help="线宽 mm")
    p4.add_argument("--height", type=float, required=True, help="介质高度 mm（stripline 为上下地平面总间距 b）")
    p4.add_argument("--er", type=float, default=4.2, help="介电常数（FR4≈4.2）")
    p4.add_argument("--spacing", type=float, help="差分线间距 mm（type=diff 必填）")
    p4.add_argument("--thickness", type=float, default=0.035, help="导体厚度 mm（stripline 用，默认 1oz≈0.035）")
    p4.add_argument("--target", type=float, help="目标阻抗 Ω（给了就反推线宽）")
    p4.add_argument("--preset", help="目标预设：usb2/usb3/pcie/hdmi_tmds…（读 rules.highspeed.diff_impedance_ohm）")
    p4.add_argument("--rules", help="design-rules.yaml")
    p4.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "trace-width":
        res = calc_trace_width(args.current, args.layer, args.dt, args.oz, args.rules)
        _print(res) if args.json else print(
            f"{args.current}A {args.layer} {args.oz}oz ΔT={args.dt}℃ → "
            f"IPC {res['ipc_width_mil']}mil / 表 {res['table_width_mil']}mil → 推荐 {res['recommended_mil']}mil"
            f"（{res['recommended_mm']}mm）\n  提示：" + "；".join(res["notes"]))
    elif args.cmd == "vias":
        res = calc_vias(args.current, args.power, args.dt_max, args.rth_per_via, args.rules)
        _print(res) if args.json else print(
            f"电流 {args.current}A" + (f"，功耗 {args.power}W" if args.power else "") +
            f" → 载流 {res['count_by_current']} 孔 / 热 {res['count_by_thermal']} 孔 / 阵列最小 {res['array_min']} 孔"
            f" → 推荐 {res['recommended']} 孔（Ø{res['via_drill_mil']:.0f}/{res['via_diameter_mil']:.0f}mil，pitch {res['pitch_mm']}mm）")
    elif args.cmd == "power-budget":
        res = calc_power_budget(args.input, args.load, args.efficiency, args.rules)
        if args.json:
            _print(res)
        else:
            print(f"输出总功率 {res['total_output_w']}W；输入 {res['input_power_w']}W @ {args.input}V → 输入电流 {res['input_current_a']}A")
            print(f"建议输入主干：线宽 ≥{res['suggestion']['trace_mil']}mil，过孔 ≥{res['suggestion']['vias']} 个")
            for n in res["notes"]:
                print("  - " + n)
    elif args.cmd == "impedance":
        kind = args.type
        target = args.target
        if args.preset:
            if args.preset not in (load_rules(args.rules).get("diff_targets") or {}):
                ap.error(f"未知 preset：{args.preset}（可选：{', '.join((load_rules(args.rules).get('diff_targets') or {}).keys())}）")
            target = float(load_rules(args.rules)["diff_targets"][args.preset])
            if kind == "microstrip":
                kind = "diff"
        if kind == "diff" and args.spacing is None:
            ap.error("type=diff 需要 --spacing（线间距 mm）")
        if kind == "stripline" and args.spacing is not None:
            pass
        if args.width is None and target is None:
            ap.error("需要 --width，或给 --target/--preset 反推线宽")
        res = calc_impedance(kind, args.width, args.height, args.er, args.spacing,
                             args.thickness, target, args.rules)
        if args.json:
            _print(res)
        else:
            unit = "Zdiff" if kind == "diff" else "Z0"
            print(f"{kind}: {unit} ≈ {res['impedance_ohm']} Ω（w={res['width_mm']}mm, h={res['height_mm']}mm, er={res['er']}"
                  + (f", s={res['spacing_mm']}mm" if kind == "diff" else "") + "）")
            if res.get("suggestedWidthMm"):
                print(f"  按目标 {target}Ω 反推线宽 = {res['suggestedWidthMm']}mm")
            for n in res["notes"]:
                print("  - " + n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
