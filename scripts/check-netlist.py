#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check-netlist.py —— 原理图/网表层自动检查（网表体检 + 原理图↔PCB 一致性 diff + BOM 交叉核对）。

补的是 DRC 查不到的一层：网络命名规范、单点/悬空网络、重复位号、BOM↔网表↔PCB 位号一致、
以及「原理图改了但 PCB 没同步」的 ECO 差异。

数据源（至少给一个）：
  --schematic <file.enet>   嘉立创 EDA 导出的 JSON 网表（components[].pinInfoMap[].net）
  --snapshot  <board.json>  board-snapshot.js 导出的 PCB 快照（components + pads）
  --bom       <BOM.csv>     可选：BOM 交叉核对（LCSC 编号 / 位号一致）
  --rules     <yaml>        默认 rules/design-rules.yaml（nets.* 命名约定与别名组）

检查项：
  错误（阻断，退出码 1）：
    - 重复位号 / 位号为空
    - 单点网络（一个网络只连一个引脚，悬空/漏连）
    - 命名冲突：仅大小写/分隔符不同的网络、同一电源别名组里出现多个独立网络
    - BOM 与设计位号不一致、BOM 缺 LCSC 编号（给了 --bom 时）
    - 原理图↔PCB 不一致：位号/网络/网络成员（给了两个源时）
  提醒（不阻断）：
    - 未连网络的引脚（汇总到器件）、无引脚器件
    - 疑似地网络未纳入 ground_names、未配对差分网络（_P 无 _N）、自动命名网络（NET1/N$…）

用法：
    python scripts/check-netlist.py --schematic out/Netlist.enet --snapshot board.json \
        [--bom BOM.csv] [--json] [--out report.md]
"""
import argparse
import importlib.util
import json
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

DEFAULT_POWER_PATTERNS = ("VBUS", "VCC", "VDD", "VIN", "VOUT", "BAT", "PWR", "5V", "3V3", "3.3V", "VREF")
DEFAULT_GROUND_NAMES = ("GND", "VSS", "VEE", "AGND", "DGND", "PGND")
DEFAULT_ALIAS_GROUPS = [["3V3", "3.3V", "+3V3"], ["5V", "+5V", "VCC5V"]]
DEFAULT_AUTO_PATTERNS = (r"^NET\d+$", r"^N\$\d+$", r"^N\d+$", r"^unnamed")


def resolve_net_rules(rules=None):
    design = None
    if isinstance(rules, dict):
        design = rules
    elif rules_loader is not None:
        try:
            design = rules_loader.load_rules(rules if isinstance(rules, str) else "design-rules.yaml")
        except Exception:
            design = None
    nets = {}
    if isinstance(design, dict):
        nets = design.get("nets") or {}
    return {
        "power_patterns": tuple(nets.get("power_patterns") or DEFAULT_POWER_PATTERNS),
        "ground_names": tuple(nets.get("ground_names") or DEFAULT_GROUND_NAMES),
        "alias_groups": nets.get("alias_groups") or DEFAULT_ALIAS_GROUPS,
        "auto_patterns": nets.get("auto_name_patterns") or list(DEFAULT_AUTO_PATTERNS),
    }


def load_enet(path):
    """解析 .enet JSON 网表。返回统一结构。"""
    out = {"source": "schematic", "path": path, "components": [], "duplicateDesignators": [],
           "nets": {}, "emptyPins": [], "props": {}}
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    comps = data.get("components") or {}
    if not isinstance(comps, dict):
        raise ValueError("网表缺少 components 对象")
    for key, comp in comps.items():
        props = (comp or {}).get("props") or {}
        des = (props.get("Designator") or key or "").strip()
        if not des:
            continue
        out["components"].append(des)
        out["props"][des] = props
        pins = (comp or {}).get("pinInfoMap") or {}
        for pn, pin in pins.items():
            pin = pin or {}
            number = str(pin.get("number") if pin.get("number") is not None else pn)
            net = (pin.get("net") or "").strip()
            if not net:
                out["emptyPins"].append((des, number))
                continue
            out["nets"].setdefault(net, set()).add((des, number))
    out["duplicateDesignators"] = sorted({d for d in out["components"] if out["components"].count(d) > 1})
    return out


def load_snapshot(path):
    """从 board-snapshot.js 的 board.json 提取器件与焊盘网络。"""
    out = {"source": "pcb", "path": path, "components": [], "duplicateDesignators": [],
           "nets": {}, "emptyPins": [], "props": {}}
    with open(path, "r", encoding="utf-8") as f:
        snap = json.load(f)
    for c in snap.get("components", []) or []:
        des = (c.get("designator") or "").strip()
        if des:
            out["components"].append(des)
            out["props"][des] = {"Designator": des, "Footprint": c.get("footprint")}
    for p in snap.get("pads", []) or []:
        des = (p.get("designator") or "").strip()
        number = str(p.get("padNumber") if p.get("padNumber") is not None else "")
        net = (p.get("net") or "").strip()
        if not net:
            out["emptyPins"].append((des, number))
            continue
        out["nets"].setdefault(net, set()).add((des, number))
    out["duplicateDesignators"] = sorted({d for d in out["components"] if out["components"].count(d) > 1})
    return out


def _load_validate_module():
    spec = importlib.util.spec_from_file_location(
        "validate_deliverables_mod", os.path.join(HERE, "validate-deliverables.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _norm_name(name):
    return re.sub(r"[^A-Z0-9]", "", (name or "").upper())


def check_source(src, R):
    """对单个数据源做网络质量检查。返回 (errors, warnings, stats)。"""
    errors, warnings = [], []
    nets = src["nets"]
    comps = src["components"]
    empty_pins = src["emptyPins"]

    # 1) 位号
    if src.get("duplicateDesignators"):
        errors.append({"type": "duplicate-designator",
                       "detail": "重复位号：" + ", ".join(src["duplicateDesignators"])})
    no_pin = [d for d in comps if not any(des == d for net in nets.values() for des, _ in net)
              and not any(des == d for des, _ in empty_pins)]
    if no_pin:
        warnings.append({"type": "component-without-pins",
                         "detail": f"{len(no_pin)} 个器件没有任何引脚记录：" + ", ".join(sorted(set(no_pin))[:10])})

    # 2) 单点网络（悬空）
    singles = sorted(n for n, members in nets.items() if len(members) == 1)
    for n in singles:
        des, pin = next(iter(nets[n]))
        errors.append({"type": "single-pin-net",
                       "detail": f"单点网络 {n}：只连了 {des}.{pin}（悬空/漏连）"})

    # 3) 未连网络引脚（提醒）
    if empty_pins:
        by_des = {}
        for d, _ in empty_pins:
            by_des[d] = by_des.get(d, 0) + 1
        top = ", ".join(f"{d}:{c}" for d, c in sorted(by_des.items(), key=lambda kv: -kv[1])[:10])
        warnings.append({"type": "unconnected-pins",
                         "detail": f"{len(empty_pins)} 个引脚未连网络（{top}）"})

    # 4) 命名冲突（大小写/分隔符归并后同名）
    by_norm = {}
    for n in nets:
        by_norm.setdefault(_norm_name(n), []).append(n)
    for key, names in by_norm.items():
        if len(names) > 1:
            errors.append({"type": "net-name-collision",
                           "detail": "网络名仅大小写/分隔符不同，疑似被拆成多个网络：" + ", ".join(sorted(names))})
    # 首尾空白
    for n in nets:
        if n != n.strip():
            errors.append({"type": "net-name-whitespace", "detail": f"网络名含首尾空白：{n!r}"})

    # 5) 同一电源别名的多个独立网络
    for group in R["alias_groups"]:
        present = [n for n in nets if n in group]
        if len(present) > 1:
            errors.append({"type": "alias-split",
                           "detail": "疑似同一电源被拆成多个独立网络（别名组）：" + ", ".join(sorted(present))})

    # 6) 疑似地网络命名不规范
    ground_like = set()
    gnd_norm = {_norm_name(g) for g in R["ground_names"]}
    for n in nets:
        up = n.upper()
        if ("GND" in up or "VSS" in up or "VEE" in up) and _norm_name(n) not in gnd_norm:
            ground_like.add(n)
    for n in sorted(ground_like):
        warnings.append({"type": "ground-name",
                         "detail": f"疑似地网络未纳入规范地名（{', '.join(R['ground_names'])}）：{n}"})

    # 7) 差分对未配对
    suffix_re = re.compile(r"^(.*?)(_P|_N|_DP|_DM)$")
    for n in sorted(nets):
        m = suffix_re.match(n)
        if not m:
            continue
        base, suf = m.group(1), m.group(2)
        if suf in ("_P",):
            partner = base + "_N"
        elif suf in ("_N",):
            partner = base + "_P"
        elif suf == "_DP":
            partner = base + "_DM"
        else:
            partner = base + "_DP"
        if partner not in nets:
            warnings.append({"type": "diff-unpaired",
                             "detail": f"差分网络未找到配对：{n}（缺 {partner}）"})

    # 8) 自动命名网络
    auto_res = []
    for pat in R["auto_patterns"]:
        try:
            auto_res.append(re.compile(pat, re.I))
        except re.error:
            pass
    autos = sorted(n for n in nets if any(rx.search(n) for rx in auto_res))
    if autos:
        warnings.append({"type": "auto-net-name",
                         "detail": f"{len(autos)} 个网络疑似自动命名（建议起语义名）：" + ", ".join(autos[:10])})

    stats = {
        "components": len(set(comps)),
        "nets": len(nets),
        "emptyPins": len(empty_pins),
        "singlePinNets": len(singles),
    }
    return errors, warnings, stats


def diff_sources(sch, pcb):
    """原理图 ↔ PCB 一致性 diff。返回 (errors, diffdict)。"""
    errors = []
    sch_des = set(sch["components"])
    pcb_des = set(pcb["components"])
    only_sch = sorted(sch_des - pcb_des)
    only_pcb = sorted(pcb_des - sch_des)
    if only_sch:
        errors.append({"type": "diff-missing-on-pcb",
                       "detail": "原理图有但 PCB 没有的器件：" + ", ".join(only_sch)})
    if only_pcb:
        errors.append({"type": "diff-extra-on-pcb",
                       "detail": "PCB 有但原理图没有的器件：" + ", ".join(only_pcb)})

    sch_nets = {n: m for n, m in sch["nets"].items() if m}
    pcb_nets = {n: m for n, m in pcb["nets"].items() if m}
    only_sch_nets = sorted(set(sch_nets) - set(pcb_nets))
    only_pcb_nets = sorted(set(pcb_nets) - set(sch_nets))
    if only_sch_nets:
        errors.append({"type": "diff-net-missing-on-pcb",
                       "detail": "原理图有但 PCB 没有的网络：" + ", ".join(only_sch_nets)})
    if only_pcb_nets:
        errors.append({"type": "diff-net-extra-on-pcb",
                       "detail": "PCB 有但原理图没有的网络：" + ", ".join(only_pcb_nets)})

    mismatches = []
    for n in sorted(set(sch_nets) & set(pcb_nets)):
        if sch_nets[n] != pcb_nets[n]:
            missing_on_pcb = sorted(f"{d}.{p}" for d, p in (sch_nets[n] - pcb_nets[n]))
            extra_on_pcb = sorted(f"{d}.{p}" for d, p in (pcb_nets[n] - sch_nets[n]))
            mismatches.append({"net": n, "missingOnPcb": missing_on_pcb, "extraOnPcb": extra_on_pcb})
            detail = f"网络 {n} 成员不一致"
            if missing_on_pcb:
                detail += "；PCB 缺 " + ", ".join(missing_on_pcb[:8])
            if extra_on_pcb:
                detail += "；PCB 多 " + ", ".join(extra_on_pcb[:8])
            errors.append({"type": "diff-net-members", "detail": detail})

    diff = {
        "onlyInSchematic": only_sch,
        "onlyInPcb": only_pcb,
        "onlyNetsInSchematic": only_sch_nets,
        "onlyNetsInPcb": only_pcb_nets,
        "netMismatches": mismatches,
        "consistent": len(errors) == 0,
    }
    return errors, diff


def check_bom(bom_path, design_components):
    """BOM 交叉核对（复用 validate-deliverables.check_bom）。返回 (errors, warnings, info)。"""
    errors, warnings = [], []
    mod = _load_validate_module()
    res, problems = mod.check_bom(bom_path)
    info = {
        "count": res.get("count"),
        "lcscCol": res.get("lcsc_col"),
        "designatorCol": res.get("designator_col"),
        "designators": sorted(res.get("designators", set())),
    }
    for p in problems:
        errors.append({"type": "bom", "detail": p})
    bom_des = res.get("designators") or set()
    des_set = set(design_components)
    if bom_des and des_set:
        only_bom = sorted(bom_des - des_set)
        only_des = sorted(des_set - bom_des)
        if only_bom:
            errors.append({"type": "bom-only", "detail": "BOM 有但设计没有的位号：" + ", ".join(only_bom)})
        if only_des:
            errors.append({"type": "design-only", "detail": "设计有但 BOM 没有的位号：" + ", ".join(only_des)})
    return errors, warnings, info


def run_checks(schematic=None, snapshot=None, bom=None, rules=None):
    R = resolve_net_rules(rules)
    sch = load_enet(schematic) if schematic else None
    pcb = load_snapshot(snapshot) if snapshot else None
    primary = sch or pcb
    if primary is None:
        raise ValueError("至少需要 --schematic 或 --snapshot 之一")

    errors, warnings, stats = check_source(primary, R)
    result = {
        "sources": {"schematic": schematic, "snapshot": snapshot, "bom": bom},
        "primary": primary["source"],
        "stats": stats,
        "errors": errors,
        "warnings": warnings,
    }
    if sch and pcb:
        d_err, diff = diff_sources(sch, pcb)
        result["errors"] += d_err
        result["diff"] = diff
        if schema_only := None:
            pass
    if bom:
        b_err, b_warn, b_info = check_bom(bom, primary["components"])
        result["errors"] += b_err
        result["warnings"] += b_warn
        result["bom"] = b_info
    # 去重并编号
    for k in ("errors", "warnings"):
        seen = set()
        uniq = []
        for item in result[k]:
            key = (item.get("type"), item.get("detail"))
            if key in seen:
                continue
            seen.add(key)
            uniq.append(item)
        result[k] = uniq
    result["ok"] = len(result["errors"]) == 0
    return result


def render_report(res):
    lines = []
    lines.append("# 网表/原理图层检查报告")
    lines.append("")
    lines.append(f"- 结论：**{'通过' if res['ok'] else '不通过（' + str(len(res['errors'])) + ' 个错误）'}**；提醒 {len(res['warnings'])} 项")
    s = res["stats"]
    lines.append(f"- 主数据源：{res['primary']}；器件 {s['components']}，网络 {s['nets']}，未连网络引脚 {s['emptyPins']}")
    srcs = []
    if res["sources"].get("schematic"):
        srcs.append("原理图 " + os.path.basename(res["sources"]["schematic"]))
    if res["sources"].get("snapshot"):
        srcs.append("PCB " + os.path.basename(res["sources"]["snapshot"]))
    if res["sources"].get("bom"):
        srcs.append("BOM " + os.path.basename(res["sources"]["bom"]))
    if srcs:
        lines.append("- 输入：" + " / ".join(srcs))
    lines.append("")
    if res["errors"]:
        lines.append("## 错误（必须修）")
        lines.append("")
        for e in res["errors"]:
            lines.append(f"- [{e['type']}] {e['detail']}")
        lines.append("")
    if res["warnings"]:
        lines.append("## 提醒")
        lines.append("")
        for w in res["warnings"]:
            lines.append(f"- [{w['type']}] {w['detail']}")
        lines.append("")
    if "diff" in res:
        d = res["diff"]
        lines.append("## 原理图 ↔ PCB 一致性")
        lines.append("")
        lines.append(f"- 一致：{'是' if d['consistent'] else '否'}")
        lines.append(f"- 仅原理图/仅 PCB 器件：{len(d['onlyInSchematic'])} / {len(d['onlyInPcb'])}")
        lines.append(f"- 仅原理图/仅 PCB 网络：{len(d['onlyNetsInSchematic'])} / {len(d['onlyNetsInPcb'])}")
        lines.append(f"- 网络成员不一致：{len(d['netMismatches'])}")
        lines.append("")
    if "bom" in res:
        b = res["bom"]
        lines.append("## BOM 交叉核对")
        lines.append("")
        lines.append(f"- BOM 行数 {b['count']}，位号 {len(b['designators'])} 个；LCSC 列：{b['lcscCol'] or '未找到'}")
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="原理图/网表层自动检查（网表体检 + ECO diff + BOM 核对）")
    ap.add_argument("--schematic", help="原理图导出的 .enet JSON 网表")
    ap.add_argument("--snapshot", help="board-snapshot.js 导出的 board.json")
    ap.add_argument("--bom", help="BOM.csv（可选）")
    ap.add_argument("--rules", help="design-rules.yaml 路径（默认 rules/design-rules.yaml）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 明细")
    ap.add_argument("--out", help="报告输出路径（Markdown）")
    args = ap.parse_args()
    if not args.schematic and not args.snapshot:
        ap.error("至少需要 --schematic 或 --snapshot 之一")
    res = run_checks(args.schematic, args.snapshot, args.bom, args.rules)
    report = render_report(res)
    print(report)
    if args.json:
        print("\n" + json.dumps(res, ensure_ascii=False, indent=2, default=list))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(report + "\n")
        print(f"\n[已写入] {args.out}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
