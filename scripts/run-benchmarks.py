#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run-benchmarks.py —— 批量跑基准测试，对比各板体检分数。

对 tests/boards/ 下每个子目录，找 board.json（board-snapshot.js 导出），
用 score-board.py 打分，汇总成一张对比表，判断改动是否让所有板变好。

用法：
    python scripts/run-benchmarks.py [boards_dir] [--baseline baseline.json]

- boards_dir 默认 tests/boards/
- --baseline 传入上一次的基线结果 JSON，输出「本次 vs 基线」的差值
"""
import argparse
import json
import os
import re
import subprocess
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
    import importlib.util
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


def main():
    ap = argparse.ArgumentParser(description="批量跑基准板体检")
    ap.add_argument("boards_dir", nargs="?", default=os.path.join(HERE, "tests", "boards"))
    ap.add_argument("--baseline", help="基线结果 JSON 路径（对比用）")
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
    print("# 基准板体检汇总\n")
    print("| 板 | 总分 | DRC | 过孔 | 走线长(mm) | 未布通 | 去耦达标 | 相对基线 |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for name, snap in boards.items():
        total, detail = score_board(snap)
        results[name] = {"total": total, "detail": detail}
        if total is None:
            print(f"| {name} | 评分失败 | - | - | - | - | - | - |")
            continue
        s = detail.get("_summary", {}) if detail else {}
        drc = detail.get("drc", {}) if detail else {}
        via = detail.get("via", {}) if detail else {}
        unr = detail.get("unrouted", {}) if detail else {}
        dec = detail.get("decoupling", {}) if detail else {}
        tt = detail.get("totalTrackLength", {}) if detail else {}
        via_c = via.get("count", "-")
        unr_c = unr.get("count", "-")
        drc_t = drc.get("total", "-")
        tt_mm = tt.get("value_mm", "-")
        dec_rate = f"{dec.get('ok')}/{dec.get('total')}" if dec.get("total") else "-"
        # 相对基线
        diff = ""
        if name in baseline:
            b = baseline[name].get("total")
            if b is not None and total is not None:
                d = total - b
                diff = f"{'+' if d > 0 else ''}{d:.1f}"
        print(f"| {name} | {total:.1f} | {drc_t} | {via_c} | {tt_mm} | {unr_c} | {dec_rate} | {diff} |")

    # 保存本次结果（供下次 --baseline）
    out_path = os.path.join(args.boards_dir, "_last_benchmark.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2, default=list)
    print(f"\n[结果已保存] {out_path}")
    print("下次跑时加 --baseline 即可看到相对上版的差值。")


if __name__ == "__main__":
    main()
