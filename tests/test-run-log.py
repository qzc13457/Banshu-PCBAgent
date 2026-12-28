#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-run-log.py —— 运行存档与失败案例库回归测试。

覆盖：start/add/finish/list、文件归档与索引、失败签名分类聚合、
未归类失败进入「待沉淀」、failure-library.md/json 输出。

用法：python tests/test-run-log.py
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
SCRIPT = os.path.join(ROOT, "scripts", "run-log.py")
BOARD = os.path.join(ROOT, "tests", "boards", "555-breath", "board.json")

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def run(root, *args):
    p = subprocess.run([sys.executable, SCRIPT, "--root", root] + list(args),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        print("命令失败：%s\nstdout=%s\nstderr=%s" % (args, p.stdout, p.stderr))
    return p


def main():
    tmp = tempfile.mkdtemp(prefix="run-log-test-")
    root = os.path.join(tmp, "runs")
    try:
        # 运行 1：失败（走线间距 + 去耦）
        p = run(root, "start", "--project", "555呼吸灯", "--stage", "layout", "--json")
        d1 = json.loads(p.stdout)
        run1, dir1 = d1["runId"], d1["runDir"]
        check("start：创建 run 目录与 run.json（running）",
              os.path.isfile(os.path.join(dir1, "run.json"))
              and json.load(open(os.path.join(dir1, "run.json"), encoding="utf-8"))["status"] == "running")

        cfg = os.path.join(tmp, "engine-baseline.json")
        json.dump({"name": "baseline"}, open(cfg, "w", encoding="utf-8"))
        run(root, "add", run1, "--kind", "snapshot", "--file", BOARD)
        run(root, "add", run1, "--kind", "engine-config", "--file", cfg)
        meta1 = json.load(open(os.path.join(dir1, "run.json"), encoding="utf-8"))
        names = [f["name"] for f in meta1["files"]]
        check("add：快照与配置归档到 run 目录并记录元数据",
              len(meta1["files"]) == 2 and "snapshot-board.json" in names
              and "engine-config-engine-baseline.json" in names
              and os.path.isfile(os.path.join(dir1, "snapshot-board.json")), names)

        run(root, "finish", run1, "--score", "55", "--verdict", "fail",
            "--failure", "drc:Track to Track:3", "--failure", "去耦距离超标 C1")
        meta1 = json.load(open(os.path.join(dir1, "run.json"), encoding="utf-8"))
        check("finish：记录分数/结论/失败签名并置 finished",
              meta1["status"] == "finished" and meta1["score"] == 55.0 and meta1["verdict"] == "fail"
              and len(meta1["failures"]) == 2)

        # 运行 2：通过但带 1 条同签名 + 1 条未知失败
        p = run(root, "start", "--project", "555呼吸灯", "--stage", "routing", "--json")
        d2 = json.loads(p.stdout)
        run2, dir2 = d2["runId"], d2["runDir"]
        run(root, "finish", run2, "--score", "78", "--verdict", "pass",
            "--failure", "drc:Track to Track:2", "--failure", "神秘错误 xyz")

        # list
        pl = run(root, "list", "--json")
        runs = json.loads(pl.stdout)
        check("list：索引含 2 次运行", len(runs) == 2 and {r["id"] for r in runs} == {run1, run2})

        # summarize
        ps = run(root, "summarize")
        md_path = os.path.join(root, "failure-library.md")
        js_path = os.path.join(root, "failure-library.json")
        data = json.load(open(js_path, encoding="utf-8"))
        md = open(md_path, encoding="utf-8").read()
        check("summarize：输出 md/json 且统计 2 次运行 4 条失败",
              os.path.isfile(md_path) and os.path.isfile(js_path)
              and data["runs"] == 2 and data["failureRecords"] == 4, (data["runs"], data["failureRecords"]))
        cats = {c["key"]: c for c in data["categories"]}
        check("summarize：走线间距聚合 2 次、去耦 1 次、未归类 1 次",
              cats.get("track-clearance", {}).get("count") == 2
              and cats.get("decoupling", {}).get("count") == 1
              and cats.get("other", {}).get("count") == 1, list(cats))
        check("summarize：失败映射到已有脚本（drc-fix / place-near-pin）",
              "drc-fix.js" in cats["track-clearance"]["auto"]
              and "place-near-pin.js" in cats["decoupling"]["auto"])
        sigs = {s["signature"]: s for s in data["signatures"]}
        check("summarize：原始签名计数正确",
              sigs["drc:Track to Track:3"]["count"] == 1
              and sigs["drc:Track to Track:2"]["category"] == "track-clearance")
        check("summarize：Markdown 含分类表、处置策略与待沉淀区",
              "高频失败分类" in md and "走线间距违规" in md and "drc-fix.js" in md
              and "待沉淀" in md and "神秘错误 xyz" in md)
        check("summarize：命令输出含分类计数", "走线间距违规: 2" in ps.stdout, ps.stdout.strip())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
