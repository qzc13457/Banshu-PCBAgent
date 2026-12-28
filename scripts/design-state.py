#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""design-state.py —— 项目状态与断点续做（design-state.json）。

解决「多轮闭环上下文一长就忘、不知道上次做到哪、试过哪些方案、基线多少分」的问题。
把设计决策、锁定器件、基线快照、已尝试方案与分数、四道审批节点落盘到 JSON，
任何时候都能 resume 出「当前阶段 + 下一步做什么」。

默认状态文件：./.banshu/design-state.json（可用 --state 指定）
基线快照副本：./.banshu/baselines/baseline-NN-<时间>.json

用法：
    python scripts/design-state.py init --project 555呼吸灯
    python scripts/design-state.py show
    python scripts/design-state.py decide --topic 充电芯片 --choice TP4056 --reason 1A线性充电成熟方案
    python scripts/design-state.py lock U1 J1
    python scripts/design-state.py baseline --board board.json
    python scripts/design-state.py attempt --scheme baseline --score 72.5 --config engine-baseline.json
    python scripts/design-state.py approve schematic --note 用户确认原理图
    python scripts/design-state.py approve layout
    python scripts/design-state.py approve routing
    python scripts/design-state.py approve export
    python scripts/design-state.py resume

审批节点顺序：schematic（原理图确认）→ layout（布局确认）→ routing（布线确认）→ export（导出确认）。
当前阶段由「第一个未通过的审批节点」自动推导；全部通过为 done。
"""
import argparse
import datetime
import importlib.util
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

DEFAULT_STATE = os.path.join(".banshu", "design-state.json")
APPROVAL_NODES = ("schematic", "layout", "routing", "export")
NODE_NAMES = {
    "schematic": "原理图确认",
    "layout": "布局确认",
    "routing": "布线确认",
    "export": "导出确认",
    "done": "全部完成",
}
NEXT_ACTIONS = {
    "schematic": "完成原理图并用 getNetlist 验证 → 请用户确认 → `design-state.py approve schematic`。",
    "layout": "布局（place-block → place-near-pin → legalize → 需要时 optimize-layout + apply-layout）→ board-snapshot + score-board 体检 → 出图自检 → 请用户确认 → `approve layout`。",
    "routing": "布线（make-engine-config 多方案 → preroute / pour-stitch / silkscreen-tidy / drc-fix）→ 体检打分选最优 → 请用户确认 → `approve routing`。",
    "export": "导出 Gerber/BOM/网表 → validate-deliverables.py 验收 → 交付前目检 → 请用户确认 → `approve export`。",
    "done": "全部审批完成：归档运行日志与失败案例（run-log.py），可交付打样文件。",
}


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _state_dir(path):
    return os.path.dirname(os.path.abspath(path))


def _load(path):
    if not os.path.exists(path):
        raise SystemExit("状态文件不存在：%s（先运行 init）" % path)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save(path, state):
    state["updatedAt"] = _now()
    state["currentStage"] = _compute_stage(state)
    state["nextAction"] = NEXT_ACTIONS.get(state["currentStage"], "")
    os.makedirs(_state_dir(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _compute_stage(state):
    ap = state.get("approvals", {})
    for node in APPROVAL_NODES:
        if (ap.get(node) or {}).get("status") != "approved":
            return node
    return "done"


def _score_board_module():
    spec = importlib.util.spec_from_file_location("score_board_mod", os.path.join(HERE, "score-board.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _approval_marks(state):
    ap = state.get("approvals", {})
    marks = []
    for node in APPROVAL_NODES:
        st = (ap.get(node) or {}).get("status", "pending")
        icon = {"approved": "✅", "rejected": "❌"}.get(st, "⏳")
        marks.append("%s %s" % (NODE_NAMES[node], icon))
    return " / ".join(marks)


def _resume_lines(state):
    lines = []
    lines.append("# 板叔断点续做 · %s" % state.get("project", "未命名项目"))
    lines.append("")
    stage = state.get("currentStage") or _compute_stage(state)
    lines.append("- 当前阶段：**%s**（%s）" % (stage, NODE_NAMES.get(stage, stage)))
    lines.append("- 审批节点：%s" % _approval_marks(state))
    base = state.get("baseline")
    if base:
        m = base.get("metrics") or {}
        lines.append(
            "- 最新基线：score **%s**（DRC %s · 过孔 %s · 未布通 %s · 去耦 %s/%s · 重叠 %s）"
            % (base.get("score"), m.get("drc"), m.get("vias"), m.get("unrouted"),
               m.get("decoupling_ok"), m.get("decoupling_total"), m.get("courtyard_overlaps"))
        )
    else:
        lines.append("- 最新基线：尚未记录（布局/布线后跑 `baseline --board board.json`）")
    best = state.get("bestAttempt")
    if best:
        lines.append("- 最佳方案：#%s %s（score %s）" % (best.get("id"), best.get("scheme"), best.get("score")))
    attempts = state.get("attempts") or []
    if attempts:
        recent = attempts[-5:]
        lines.append("- 已尝试方案（共 %d 次，最近 %d 次）：" % (len(attempts), len(recent)))
        for a in recent:
            lines.append("  - #%s %s · score %s · %s%s" % (
                a.get("id"), a.get("scheme"), a.get("score"), a.get("verdict"),
                (" · " + a.get("note")) if a.get("note") else ""))
    locked = state.get("lockedComponents") or []
    lines.append("- 锁定器件：%s" % (", ".join(locked) if locked else "（无）"))
    decisions = state.get("decisions") or []
    if decisions:
        lines.append("- 设计决策（共 %d 条）：" % len(decisions))
        for d in decisions[-5:]:
            lines.append("  - %s → %s（%s）" % (d.get("topic"), d.get("choice"), d.get("reason") or "无备注"))
    notes = state.get("notes") or []
    if notes:
        lines.append("- 备注：%s" % "；".join(notes[-3:]))
    lines.append("")
    lines.append("**下一步**：%s" % (state.get("nextAction") or NEXT_ACTIONS.get(stage, "")))
    return lines


def cmd_init(args):
    path = args.state
    if os.path.exists(path) and not args.force:
        raise SystemExit("状态文件已存在：%s（加 --force 覆盖）" % path)
    now = _now()
    state = {
        "version": 1,
        "project": args.project,
        "createdAt": now,
        "updatedAt": now,
        "currentStage": "schematic",
        "approvals": {n: {"status": "pending", "at": None, "by": None, "note": ""} for n in APPROVAL_NODES},
        "decisions": [],
        "lockedComponents": [],
        "baselines": [],
        "baseline": None,
        "attempts": [],
        "bestAttempt": None,
        "notes": [],
    }
    if args.note:
        state["notes"].append(args.note)
    _save(path, state)
    print("已创建状态文件：%s（项目：%s）" % (os.path.abspath(path), args.project))
    print("\n".join(_resume_lines(state)))


def cmd_show(args):
    state = _load(args.state)
    if args.json:
        print(json.dumps(state, ensure_ascii=False, indent=2))
    else:
        print("\n".join(_resume_lines(state)))


def cmd_resume(args):
    state = _load(args.state)
    if args.json:
        print(json.dumps({"stage": state.get("currentStage"), "nextAction": state.get("nextAction"),
                          "approvals": state.get("approvals"), "baseline": state.get("baseline"),
                          "bestAttempt": state.get("bestAttempt"), "lockedComponents": state.get("lockedComponents"),
                          "attempts": state.get("attempts")}, ensure_ascii=False, indent=2))
    else:
        print("\n".join(_resume_lines(state)))


def cmd_decide(args):
    state = _load(args.state)
    decisions = state.setdefault("decisions", [])
    entry = {
        "id": len(decisions) + 1,
        "at": _now(),
        "topic": args.topic,
        "choice": args.choice,
        "reason": args.reason or "",
    }
    decisions.append(entry)
    _save(args.state, state)
    print("已记录决策 #%d：%s → %s" % (entry["id"], entry["topic"], entry["choice"]))


def cmd_lock(args):
    state = _load(args.state)
    locked = state.setdefault("lockedComponents", [])
    added = []
    for d in args.designators:
        d = d.strip().upper()
        if d and d not in locked:
            locked.append(d)
            added.append(d)
    _save(args.state, state)
    print("已记录锁定器件：%s（当前锁定：%s）" % (", ".join(added) if added else "无新增", ", ".join(locked) or "无"))
    print("注意：EDA 内以 primitiveLock 为准；此处只记录，布局脚本仍只动 primitiveLock=false 的器件。")


def cmd_unlock(args):
    state = _load(args.state)
    locked = state.setdefault("lockedComponents", [])
    removed = []
    for d in args.designators:
        d = d.strip().upper()
        if d in locked:
            locked.remove(d)
            removed.append(d)
    _save(args.state, state)
    print("已解除记录：%s（当前锁定：%s）" % (", ".join(removed) if removed else "无", ", ".join(locked) or "无"))


def cmd_baseline(args):
    state = _load(args.state)
    if not os.path.exists(args.board):
        raise SystemExit("board.json 不存在：%s" % args.board)
    with open(args.board, "r", encoding="utf-8") as f:
        snapshot = json.load(f)
    mod = _score_board_module()
    total, detail = mod.score(snapshot)

    base_dir = _state_dir(args.state)
    bdir = os.path.join(base_dir, "baselines")
    os.makedirs(bdir, exist_ok=True)
    n = len(state.get("baselines") or []) + 1
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = os.path.join(bdir, "baseline-%02d-%s.json" % (n, ts))
    shutil.copyfile(args.board, dst)

    summary = detail.get("_summary", {})
    dec = detail.get("decoupling", {})
    entry = {
        "id": n,
        "at": _now(),
        "score": total,
        "snapshot": os.path.relpath(dst, base_dir).replace("\\", "/"),
        "source": os.path.abspath(args.board),
        "note": args.note or "",
        "metrics": {
            "drc": detail.get("drc", {}).get("total"),
            "unrouted": detail.get("unrouted", {}).get("count"),
            "vias": summary.get("vias"),
            "tracks": summary.get("tracks"),
            "components": summary.get("components"),
            "nets": summary.get("nets"),
            "hpwl_mm": detail.get("hpwl", {}).get("total_mm"),
            "decoupling_ok": dec.get("ok"),
            "decoupling_total": dec.get("total"),
            "courtyard_overlaps": detail.get("courtyard", {}).get("count"),
            "edge_ok": detail.get("edge", {}).get("ok"),
            "edge_total": detail.get("edge", {}).get("total"),
        },
    }
    state.setdefault("baselines", []).append(entry)
    state["baseline"] = entry
    _save(args.state, state)
    print("已记录基线 #%d：score %.1f（DRC %s · 过孔 %s · 未布通 %s · 去耦 %s/%s）" % (
        n, total, entry["metrics"]["drc"], entry["metrics"]["vias"], entry["metrics"]["unrouted"],
        entry["metrics"]["decoupling_ok"], entry["metrics"]["decoupling_total"]))
    print("快照副本：%s" % dst)


def cmd_attempt(args):
    state = _load(args.state)
    attempts = state.setdefault("attempts", [])
    entry = {
        "id": len(attempts) + 1,
        "at": _now(),
        "scheme": args.scheme,
        "stage": args.stage or state.get("currentStage"),
        "score": args.score,
        "verdict": args.verdict,
        "config": args.config or "",
        "note": args.note or "",
    }
    attempts.append(entry)
    best = state.get("bestAttempt")
    if args.score is not None and (best is None or args.score > best.get("score", -1)):
        state["bestAttempt"] = {"id": entry["id"], "scheme": entry["scheme"], "score": args.score}
    _save(args.state, state)
    print("已记录方案尝试 #%d：%s · score %s · %s" % (entry["id"], entry["scheme"], entry["score"], entry["verdict"]))


def cmd_approve(args):
    state = _load(args.state)
    node = args.node
    idx = APPROVAL_NODES.index(node)
    pending_prev = [p for p in APPROVAL_NODES[:idx]
                    if (state.get("approvals", {}).get(p) or {}).get("status") != "approved"]
    if pending_prev:
        print("[警告] 前置节点未确认：%s（仍记录本次确认）" % ", ".join(pending_prev), file=sys.stderr)
    state.setdefault("approvals", {})[node] = {
        "status": "approved",
        "at": _now(),
        "by": args.by or "user",
        "note": args.note or "",
    }
    _save(args.state, state)
    stage = state["currentStage"]
    print("已确认：%s → 当前阶段：%s（%s）" % (NODE_NAMES[node], stage, NODE_NAMES.get(stage, stage)))
    print("下一步：%s" % state["nextAction"])


def cmd_reject(args):
    state = _load(args.state)
    node = args.node
    state.setdefault("approvals", {})[node] = {
        "status": "rejected",
        "at": _now(),
        "by": args.by or "user",
        "note": args.note or "",
    }
    _save(args.state, state)
    print("已记录驳回：%s（回到该阶段继续修改）" % NODE_NAMES[node])


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--state", default=argparse.SUPPRESS, help="状态文件路径（默认 .banshu/design-state.json）")

    ap = argparse.ArgumentParser(description="板叔项目状态与断点续做")
    ap.add_argument("--state", default=DEFAULT_STATE, help="状态文件路径（默认 .banshu/design-state.json）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", parents=[common], help="初始化项目状态")
    p.add_argument("--project", required=True, help="项目名")
    p.add_argument("--note", help="初始备注")
    p.add_argument("--force", action="store_true", help="覆盖已有状态文件")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("show", parents=[common], help="查看当前状态")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("resume", parents=[common], help="输出断点续做摘要")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_resume)

    p = sub.add_parser("decide", parents=[common], help="记录一条设计决策")
    p.add_argument("--topic", required=True)
    p.add_argument("--choice", required=True)
    p.add_argument("--reason", default="")
    p.set_defaults(func=cmd_decide)

    p = sub.add_parser("lock", parents=[common], help="记录锁定器件位号")
    p.add_argument("designators", nargs="+")
    p.set_defaults(func=cmd_lock)

    p = sub.add_parser("unlock", parents=[common], help="解除锁定记录")
    p.add_argument("designators", nargs="+")
    p.set_defaults(func=cmd_unlock)

    p = sub.add_parser("baseline", parents=[common], help="给 board.json 打分并记录基线快照")
    p.add_argument("--board", required=True, help="board-snapshot.js 导出的 board.json")
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_baseline)

    p = sub.add_parser("attempt", parents=[common], help="记录一次方案尝试与分数")
    p.add_argument("--scheme", required=True, help="方案名（如 baseline / power-only / preroute+route）")
    p.add_argument("--score", type=float, default=None, help="体检总分")
    p.add_argument("--stage", help="所属阶段（默认当前阶段）")
    p.add_argument("--verdict", choices=["candidate", "kept", "rolled_back", "failed"], default="candidate")
    p.add_argument("--config", help="engineConfig 文件路径")
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_attempt)

    p = sub.add_parser("approve", parents=[common], help="确认审批节点")
    p.add_argument("node", choices=list(APPROVAL_NODES))
    p.add_argument("--note", default="")
    p.add_argument("--by", default="user")
    p.set_defaults(func=cmd_approve)

    p = sub.add_parser("reject", parents=[common], help="驳回审批节点（退回该阶段）")
    p.add_argument("node", choices=list(APPROVAL_NODES))
    p.add_argument("--note", default="")
    p.add_argument("--by", default="user")
    p.set_defaults(func=cmd_reject)
    return ap


def main():
    ap = build_parser()
    args = ap.parse_args()
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
