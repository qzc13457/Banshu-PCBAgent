#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run-benchmarks.py —— 批量跑基准测试：体检分数 + spec.json 目标门禁 + 相对基线回退判定。

对 tests/boards/ 下每个子目录，找 board.json（board-snapshot.js 导出），
用 score-board.py 打分；若同目录有 spec.json，则按 targetMetrics 判定 pass/fail：
  drc == 0、unrouted == 0、decouplingRate >= 1.0、courtyardOverlap == 0、edgeOkRate >= 1.0
（spec.json 里没写的指标不检查）；连接器接口一票否决（veto）也判失败。

用法：
    python scripts/run-benchmarks.py [boards_dir] [--baseline baseline.json] [--gate] [--regress-tolerance 0.01]

- boards_dir 默认 tests/boards/
- --baseline 传入上一次的基线结果 JSON，输出「本次 vs 基线」的差值，并判定是否回退
- --gate 严格模式：任一块板门禁失败或总分相对基线回退 → 退出码 1（默认只报告不失败）
- --regress-tolerance 允许的总分波动（默认 0.01，小于等于该值的下降不算回退）
"""
import argparse
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCORE_PY = os.path.join(HERE, "score-board.py")


def find_boards(boards_dir):
    boards = {}
    for name in sorted(os.listdir(boards_dir)):
        d = os.path.join(boards_dir, name)
        if not os.path.isdir(d):
            continue
        snap = os.path.join(d, "board.json")
        if os.path.exists(snap):
            boards[name] = snap
    return boards


def score_board(snapshot_path):
    """加载 score-board.py 的 score 函数并评分（按文件路径加载，绕过连字符模块名）。"""
    spec = importlib.util.spec_from_file_location("score_board_mod", SCORE_PY)
    score_board_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(score_board_mod)
    try:
        with open(snapshot_path, "r", encoding="utf-8") as f:
            snapshot = json.load(f)
    except Exception as e:
        return None, {"error": str(e)}
    try:
        total, detail = score_board_mod.score(snapshot)
        return total, detail
    except Exception as e:
        return None, {"error": str(e)}


def extract_metrics(detail):
    """从 score 明细提取 spec.json targetMetrics 对应的指标（None 表示无数据）。"""
    if not detail or detail.get("error"):
        return {}
    dec = detail.get("decoupling") or {}
    edge = detail.get("edge") or {}
    drc = detail.get("drc") or {}
    unr = detail.get("unrouted") or {}
    cy = detail.get("courtyard") or {}
    dec_rate = dec.get("rate")
    edge_rate = edge.get("rate")
    return {
        "drc": drc.get("total"),
        "unrouted": unr.get("count"),
        # 没有去耦电容/没有可判断器件时 score-board 记 rate=None（不扣分），门禁按 1.0 处理
        "decouplingRate": 1.0 if dec_rate is None else round(float(dec_rate), 4),
        "courtyardOverlap": cy.get("count"),
        "edgeOkRate": 1.0 if edge_rate is None else round(float(edge_rate), 4),
        "connectorVeto": bool((detail.get("_summary") or {}).get("veto")),
    }


def evaluate_gate(metrics, spec, detail=None):
    """按 spec.json 的 targetMetrics 判定 pass/fail。返回 {passed, checks:[{metric,value,target,ok}], reasons}。"""
    tm = (spec or {}).get("targetMetrics") or {}
    checks, reasons = [], []

    def add(metric, value, target, ok, op):
        checks.append({"metric": metric, "value": value, "target": target, "op": op, "ok": ok})
        if not ok:
            reasons.append("%s=%s 未达目标 %s %s" % (metric, value, op, target))

    # 固定语义：drc / unrouted / courtyardOverlap 越小越好且目标 0；两个 Rate 越大越好且目标 1.0
    if "drc" in tm:
        v = metrics.get("drc")
        add("drc", v, tm["drc"], v is not None and v <= tm["drc"], "<=")
    if "unrouted" in tm:
        v = metrics.get("unrouted")
        add("unrouted", v, tm["unrouted"], v is not None and v <= tm["unrouted"], "<=")
    if "decouplingRate" in tm:
        v = metrics.get("decouplingRate")
        add("decouplingRate", v, tm["decouplingRate"], v is not None and v >= tm["decouplingRate"] - 1e-9, ">=")
    if "courtyardOverlap" in tm:
        v = metrics.get("courtyardOverlap")
        add("courtyardOverlap", v, tm["courtyardOverlap"], v is not None and v <= tm["courtyardOverlap"], "<=")
    if "edgeOkRate" in tm:
        v = metrics.get("edgeOkRate")
        add("edgeOkRate", v, tm["edgeOkRate"], v is not None and v >= tm["edgeOkRate"] - 1e-9, ">=")
    if metrics.get("connectorVeto"):
        checks.append({"metric": "connectorVeto", "value": True, "target": False, "op": "==", "ok": False})
        reasons.append("连接器接口一票否决（朝向/插拔净空不合格）")
    return {"passed": len(reasons) == 0, "checks": checks, "reasons": reasons, "hasSpec": bool(tm)}


def main():
    ap = argparse.ArgumentParser(description="批量跑基准板体检 + 门禁")
    ap.add_argument("boards_dir", nargs="?", default=os.path.join(HERE, "..", "tests", "boards"))
    ap.add_argument("--baseline", help="基线结果 JSON 路径（对比用）")
    ap.add_argument("--gate", action="store_true", help="严格模式：门禁失败或相对基线回退时退出码 1")
    ap.add_argument("--regress-tolerance", type=float, default=0.01,
                    help="允许的总分下降容差（默认 0.01）")
    args = ap.parse_args()

    boards = find_boards(args.boards_dir)
    if not boards:
        print(f"未在 {args.boards_dir} 找到任何 board.json，请先用 board-snapshot.js 导出快照。")
        sys.exit(1)

    baseline = {}
    if args.baseline and os.path.exists(args.baseline):
        with open(args.baseline, "r", encoding="utf-8") as f:
            baseline = json.load(f)

    results = {}
    gate_failed, regressions = [], []
    print("# 基准板体检汇总\n")
    print("| 板 | 总分 | DRC | 过孔 | 走线长(mm) | 未布通 | 去耦达标 | 门禁 | 相对基线 |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for name, snap in boards.items():
        total, detail = score_board(snap)
        spec_path = os.path.join(os.path.dirname(snap), "spec.json")
        spec = {}
        if os.path.exists(spec_path):
            try:
                with open(spec_path, "r", encoding="utf-8") as f:
                    spec = json.load(f)
            except Exception:
                spec = {}
        metrics = extract_metrics(detail)
        gate = evaluate_gate(metrics, spec, detail) if total is not None else {
            "passed": False, "checks": [], "reasons": ["评分失败"], "hasSpec": bool(spec.get("targetMetrics"))}
        delta = None
        regressed = False
        if name in baseline:
            b = baseline[name].get("total")
            if b is not None and total is not None:
                delta = round(total - b, 2)
                regressed = delta < -abs(args.regress_tolerance)
        if total is not None and not gate["passed"]:
            gate_failed.append((name, gate["reasons"]))
        if regressed:
            regressions.append((name, baseline[name].get("total"), total, delta))
        results[name] = {
            "total": total, "detail": detail, "metrics": metrics,
            "gate": gate, "baselineDelta": delta, "regression": regressed,
        }
        if total is None:
            print(f"| {name} | 评分失败 | - | - | - | - | - | FAIL | - |")
            continue
        s_detail = detail or {}
        drc = s_detail.get("drc", {})
        via = s_detail.get("via", {})
        unr = s_detail.get("unrouted", {})
        dec = s_detail.get("decoupling", {})
        tt = s_detail.get("totalTrackLength", {})
        via_c = via.get("count", "-")
        unr_c = unr.get("count", "-")
        drc_t = drc.get("total", "-")
        tt_mm = tt.get("value_mm", "-")
        dec_rate = f"{dec.get('ok')}/{dec.get('total')}" if dec.get("total") else "-"
        gate_txt = "PASS" if gate["passed"] else ("FAIL: " + "; ".join(gate["reasons"]))
        diff = ""
        if delta is not None:
            sign = "+" if delta > 0 else ""
            diff = f"{sign}{delta:.1f}" + (" (回退)" if regressed else "")
        print(f"| {name} | {total:.1f} | {drc_t} | {via_c} | {tt_mm} | {unr_c} | {dec_rate} | {gate_txt} | {diff} |")

    # 门禁与回退汇总
    print("\n## 门禁结果\n")
    for name, item in results.items():
        g = item["gate"]
        if item["total"] is None:
            print(f"- [FAIL] {name}: 评分失败")
        elif g["passed"]:
            if g["hasSpec"]:
                print(f"- [PASS] {name}: " + ", ".join(
                    f"{c['metric']}={c['value']} {c['op']} {c['target']}" for c in g["checks"]))
            else:
                print(f"- [PASS] {name}: 无 spec.json targetMetrics（仅记录分数）")
        else:
            print(f"- [FAIL] {name}: " + "; ".join(g["reasons"]))
    if regressions:
        print("\n## 相对基线回退\n")
        for name, b, cur, d in regressions:
            print(f"- {name}: 基线 {b} → 本次 {cur}（{d:+.2f}，容差 {args.regress_tolerance}）")

    # 保存本次结果（供下次 --baseline）
    out_path = os.path.join(args.boards_dir, "_last_benchmark.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2, default=list)
    print(f"\n[结果已保存] {out_path}")
    print("下次跑时加 --baseline 即可看到相对上版的差值；加 --gate 可在门禁失败/回退时返回非零退出码。")

    if gate_failed:
        print(f"\n门禁未通过 {len(gate_failed)} 块: " + ", ".join(n for n, _ in gate_failed))
    if regressions:
        print(f"相对基线回退 {len(regressions)} 块: " + ", ".join(n for n, _, _, _ in regressions))
    if args.gate and (gate_failed or regressions):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
