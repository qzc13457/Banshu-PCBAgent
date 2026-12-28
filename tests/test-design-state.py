#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-design-state.py —— 项目状态与断点续做回归测试。

覆盖：init、decide、lock/unlock、baseline（真实 555 板打分 + 快照副本）、
attempt 记录与最佳方案、四道审批节点流转、reject 退回、resume 摘要与 --json。

用法：python tests/test-design-state.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

# 兼容 Windows 默认 GBK 控制台：输出统一 UTF-8，并让子进程默认使用 UTF-8 模式
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
os.environ.setdefault("PYTHONUTF8", "1")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "scripts", "design-state.py")
BOARD = os.path.join(ROOT, "tests", "boards", "555-breath", "board.json")

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def run(state, *args, expect=0):
    p = subprocess.run([sys.executable, SCRIPT, "--state", state] + list(args),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != expect:
        print("命令失败：%s\nstdout=%s\nstderr=%s" % (args, p.stdout, p.stderr))
    return p


def main():
    tmp = tempfile.mkdtemp(prefix="design-state-test-")
    state_path = os.path.join(tmp, "design-state.json")
    try:
        p = run(state_path, "init", "--project", "555呼吸灯", "--note", "初始")
        st = json.load(open(state_path, encoding="utf-8"))
        check("init：创建状态文件且四道审批节点均为 pending",
              p.returncode == 0 and st["project"] == "555呼吸灯"
              and all(st["approvals"][n]["status"] == "pending" for n in ("schematic", "layout", "routing", "export"))
              and st["currentStage"] == "schematic")

        run(state_path, "decide", "--topic", "充电芯片", "--choice", "TP4056", "--reason", "1A线性成熟方案")
        run(state_path, "lock", "u1", "J1")
        st = json.load(open(state_path, encoding="utf-8"))
        check("decide：记录设计决策",
              len(st["decisions"]) == 1 and st["decisions"][0]["choice"] == "TP4056")
        check("lock：位号大写去重记录", st["lockedComponents"] == ["U1", "J1"], st["lockedComponents"])

        p = run(state_path, "baseline", "--board", BOARD)
        st = json.load(open(state_path, encoding="utf-8"))
        base = st.get("baseline") or {}
        snap_copy = os.path.join(os.path.dirname(state_path), base.get("snapshot", ""))
        check("baseline：555 板基线 score=55.0 且记录指标",
              base.get("score") == 55.0 and base["metrics"]["drc"] == 0
              and base["metrics"]["vias"] == 12 and base["metrics"]["unrouted"] == 11, base.get("metrics"))
        check("baseline：快照副本已落盘", os.path.isfile(snap_copy), base.get("snapshot"))
        check("baseline：命令输出包含分数", "55.0" in p.stdout)

        run(state_path, "attempt", "--scheme", "baseline", "--score", "55", "--verdict", "candidate")
        run(state_path, "attempt", "--scheme", "preroute+route", "--score", "68.5", "--verdict", "kept",
            "--config", "engine-a.json", "--note", "预布 BAT+/VBUS")
        st = json.load(open(state_path, encoding="utf-8"))
        check("attempt：记录两次尝试且最佳方案更新为 68.5",
              len(st["attempts"]) == 2 and st["bestAttempt"]["scheme"] == "preroute+route"
              and st["bestAttempt"]["score"] == 68.5, st.get("bestAttempt"))

        p = run(state_path, "approve", "schematic", "--note", "用户确认原理图")
        st = json.load(open(state_path, encoding="utf-8"))
        check("approve：确认原理图 → 阶段推进到 layout",
              st["approvals"]["schematic"]["status"] == "approved" and st["currentStage"] == "layout",
              st["currentStage"])

        p = run(state_path, "reject", "layout", "--note", "C1 太远")
        st = json.load(open(state_path, encoding="utf-8"))
        check("reject：驳回布局 → 仍停在 layout",
              st["approvals"]["layout"]["status"] == "rejected" and st["currentStage"] == "layout")

        run(state_path, "approve", "layout")
        run(state_path, "approve", "routing")
        run(state_path, "approve", "export")
        st = json.load(open(state_path, encoding="utf-8"))
        check("approve：四道节点通过 → 阶段 done",
              st["currentStage"] == "done" and "全部审批完成" in st["nextAction"], st["currentStage"])

        p = run(state_path, "resume")
        check("resume：摘要包含项目/阶段/基线/最佳方案/决策/锁定件",
              "555呼吸灯" in p.stdout and "全部完成" in p.stdout and "55.0" in p.stdout
              and "preroute+route" in p.stdout and "TP4056" in p.stdout and "U1, J1" in p.stdout)
        pj = run(state_path, "resume", "--json")
        data = json.loads(pj.stdout)
        check("resume --json：stage=done 且含 bestAttempt",
              data.get("stage") == "done" and data.get("bestAttempt", {}).get("score") == 68.5)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
