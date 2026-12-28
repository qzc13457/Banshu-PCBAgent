#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run-log.py —— 运行存档 + 失败案例库（形成飞轮）。

每次布局/布线/交付运行，把网表、engineConfig、作业日志、DRC 结果、体检报告、
渲染图等存档到一次 run 目录；结束时记录分数、结论与失败签名。
`summarize` 汇总高频失败，映射到已有的脚本检查/修复策略，生成 failure-library.md/json，
未覆盖的失败标为「待沉淀」，后续转成脚本检查、规则条目或模板。

默认根目录：./.banshu/runs/
  runs/<runId>/run.json            本次运行元数据
  runs/<runId>/<kind>-<file>       存档文件（snapshot/engine-config/drc/report/job-log/...）
  runs/index.json                  所有运行摘要索引
  runs/failure-library.md/.json    失败案例库（summarize 生成）

用法：
    python scripts/run-log.py start --project 555呼吸灯 --stage layout
    python scripts/run-log.py add <runId|runDir> --kind snapshot --file board.json
    python scripts/run-log.py add <runId|runDir> --kind engine-config --file engine-baseline.json
    python scripts/run-log.py finish <runId|runDir> --score 55 --verdict fail --failure "drc:Track to Track:3"
    python scripts/run-log.py list [--project 555呼吸灯]
    python scripts/run-log.py summarize [--out failure-library.md]
"""
import argparse
import datetime
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

DEFAULT_ROOT = os.path.join(".banshu", "runs")
KINDS = ("snapshot", "engine-config", "drc", "report", "job-log", "netlist", "image", "note", "other")

# 失败分类 → 已有自动检查/修复策略。新增脚本后在这里补一条映射，让失败能自动归因。
FAILURE_TAXONOMY = [
    {
        "key": "track-clearance",
        "title": "走线间距违规",
        "match": ["track to track", "track to pad", "track to via", "track-clearance", "clearance", "走线间距", "间距违规"],
        "cause": "走线间距不足、自动布线过密，或预布把通道堵死",
        "auto": "drc-fix.js（删违规线 + KEEP 重布）；preroute.js 预布关键网络",
        "action": "先跑 drc-fix.js 分类修复；复检不降反升立即回滚基线并转人工接管",
    },
    {
        "key": "board-edge",
        "title": "器件/走线出板边",
        "match": ["board edge", "board-edge", "out of board", "板边", "出框"],
        "cause": "器件/走线超出板框或距板边不足",
        "auto": "drc-fix.js（未锁定件朝板内挪）；legalize.js（板框 clamp）",
        "action": "先挪未锁定件；锁定件出框交人工，必要时回退基线",
    },
    {
        "key": "slot",
        "title": "槽孔/禁布区冲突",
        "match": ["slot", "槽孔", "禁布", "keepout"],
        "cause": "槽孔/禁布区与走线或焊盘冲突，自动改容易断线或反复违规",
        "auto": "无（默认交人工）",
        "action": "回退基线，请人在 EDA 里挪器件/改槽孔，不要盲试",
    },
    {
        "key": "silkscreen",
        "title": "丝印压焊盘/位号重叠",
        "match": ["silkscreen", "丝印", "位号"],
        "cause": "位号文本压焊盘、被遮挡或重叠",
        "auto": "silkscreen-tidy.js（上→下→左→右挪位）；score-board 目检清单",
        "action": "先跑 silkscreen-tidy.js；no-fit 说明器件太密，回布局阶段调整",
    },
    {
        "key": "decoupling",
        "title": "去耦距离超标",
        "match": ["decoupling", "decouple", "去耦"],
        "cause": "去耦电容距所属 IC 电源脚超过 2mm（未按引脚就近摆放）",
        "auto": "place-near-pin.js（贴电源脚）；optimize-layout.py（去耦惩罚权重）",
        "action": "score-board 看去耦超标清单 → place-near-pin 重摆或退火优化 → 复检",
    },
    {
        "key": "courtyard",
        "title": "courtyard 重叠",
        "match": ["courtyard", "overlap", "重叠"],
        "cause": "器件包围盒相交，布局过密或未推开",
        "auto": "legalize.js（推开未锁定件）；score-board.py（重叠计数）",
        "action": "先 legalize.js；双锁定件冲突属人工接管",
    },
    {
        "key": "unrouted",
        "title": "未布通/开路网络",
        "match": ["unrouted", "未布通", "开路", "open net", "open-net"],
        "cause": "布线未完成、预布堵死通道或板框/网络异常",
        "auto": "preroute.js（预布后 KEEP 重布）；score-board.py（未布通计数）",
        "action": "对比预布前后分数；变差就回滚，改 route-keep 或减少预布网络",
    },
    {
        "key": "placement-primitive",
        "title": "布局原语失败",
        "match": ["no-anchor", "no-fit", "no-fit", "place-near-pin", "place-block", "legalize"],
        "cause": "目标件没有锚点 IC、空间不足碰撞或器件被锁定",
        "auto": "place-near-pin.js / place-block.js / legalize.js 的返回码",
        "action": "no-anchor→显式指定锚点；no-fit→先 legalize 腾空间；locked→确认是否该解锁",
    },
    {
        "key": "routing-config",
        "title": "自动布线失败/配置问题",
        "match": ["auto_route_failed", "auto-route", "autoroute", "engineconfig", "engine-config", "布线失败", "route failed"],
        "cause": "板框未闭合、engineConfig 约束过紧或引擎作业失败",
        "auto": "make-engine-config.js（多套候选）；board-snapshot 检查板框；getAutoJobLog",
        "action": "先确认板框闭合；换候选配置/放宽约束；保留 job-log 便于对比",
    },
    {
        "key": "deliverable",
        "title": "交付验收不通过",
        "match": ["gerber", "bom", "lcsc", "drill", "钻孔", "deliverable", "验收", "缺层", "缺器件"],
        "cause": "Gerber 缺层、钻孔未分 PTH/NPTH、BOM 缺 LCSC 编号或器件数不一致",
        "auto": "validate-deliverables.py（交付前强制验收）",
        "action": "按验收报告逐项补齐后重导出；验收通过前不得交付",
    },
]
OTHER_CATEGORY = {
    "key": "other",
    "title": "未归类失败",
    "cause": "暂无匹配的已知失败模式",
    "auto": "无（待沉淀）",
    "action": "人工分析后：能自动检查的写成脚本检查，能写成模板的进 place-block，其余写入规则/检查表",
}


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _root_abs(root):
    return os.path.abspath(root)


def _index_path(root):
    return os.path.join(root, "index.json")


def _run_meta_from_dir(d):
    rj = os.path.join(d, "run.json")
    if not os.path.isfile(rj):
        return None
    try:
        with open(rj, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _load_index(root, rebuild=True):
    path = _index_path(root)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                idx = json.load(f)
            if isinstance(idx, dict) and isinstance(idx.get("runs"), list):
                return idx
        except Exception:
            pass
    idx = {"version": 1, "runs": []}
    if rebuild and os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            d = os.path.join(root, name)
            if not os.path.isdir(d):
                continue
            meta = _run_meta_from_dir(d)
            if meta:
                idx["runs"].append(_index_entry(meta, d))
    return idx


def _index_entry(meta, run_dir, root=None):
    rel = run_dir
    if root:
        try:
            rel = os.path.relpath(run_dir, root).replace("\\", "/")
        except Exception:
            rel = run_dir
    return {
        "id": meta.get("id"),
        "project": meta.get("project"),
        "stage": meta.get("stage"),
        "status": meta.get("status"),
        "score": meta.get("score"),
        "verdict": meta.get("verdict"),
        "failures": meta.get("failures", []),
        "startedAt": meta.get("startedAt"),
        "endedAt": meta.get("endedAt"),
        "dir": rel,
    }


def _save_index(root, idx):
    os.makedirs(root, exist_ok=True)
    idx["updatedAt"] = _now()
    with open(_index_path(root), "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, indent=2)


def _upsert_index(root, entry):
    idx = _load_index(root)
    runs = [r for r in idx.get("runs", []) if r.get("id") != entry.get("id")]
    runs.append(entry)
    runs.sort(key=lambda r: (r.get("startedAt") or "", r.get("id") or ""))
    idx["runs"] = runs
    _save_index(root, idx)


def _resolve_run(root, run):
    if os.path.isdir(run):
        return os.path.abspath(run)
    cand = os.path.join(root, run)
    if os.path.isdir(cand):
        return os.path.abspath(cand)
    # 允许传 runId 前缀（唯一匹配）
    if os.path.isdir(root):
        matches = [n for n in os.listdir(root)
                   if os.path.isdir(os.path.join(root, n)) and n.startswith(run)]
        if len(matches) == 1:
            return os.path.abspath(os.path.join(root, matches[0]))
        if len(matches) > 1:
            raise SystemExit("运行 ID 前缀不唯一：%s（%s）" % (run, ", ".join(matches[:5])))
    raise SystemExit("找不到运行目录：%s（root=%s）" % (run, root))


def _load_run(run_dir):
    meta = _run_meta_from_dir(run_dir)
    if meta is None:
        raise SystemExit("运行目录缺少 run.json：%s" % run_dir)
    return meta


def _save_run(run_dir, meta):
    with open(os.path.join(run_dir, "run.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


def _slug(s):
    s = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_.-]+", "-", str(s or "").strip())
    return s.strip("-") or "project"


def cmd_start(args):
    root = _root_abs(args.root)
    os.makedirs(root, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    run_id = "%s-%s-%s" % (ts, _slug(args.project), _slug(args.stage))
    run_dir = os.path.join(root, run_id)
    n = 2
    while os.path.exists(run_dir):
        run_id = "%s-%s-%s-%d" % (ts, _slug(args.project), _slug(args.stage), n)
        run_dir = os.path.join(root, run_id)
        n += 1
    os.makedirs(run_dir, exist_ok=True)
    meta = {
        "id": run_id,
        "project": args.project,
        "stage": args.stage,
        "tag": args.tag or "",
        "startedAt": _now(),
        "endedAt": None,
        "status": "running",
        "score": None,
        "verdict": None,
        "failures": [],
        "files": [],
        "note": args.note or "",
    }
    _save_run(run_dir, meta)
    _upsert_index(root, _index_entry(meta, run_dir, root))
    if args.json:
        print(json.dumps({"ok": True, "runId": run_id, "runDir": run_dir}, ensure_ascii=False))
    else:
        print("runId: %s" % run_id)
        print("runDir: %s" % run_dir)


def cmd_add(args):
    root = _root_abs(args.root)
    run_dir = _resolve_run(root, args.run)
    meta = _load_run(run_dir)
    files = meta.setdefault("files", [])
    copied = []
    for src in args.file:
        if not os.path.isfile(src):
            print("[跳过] 文件不存在：%s" % src, file=sys.stderr)
            continue
        base = os.path.basename(src)
        if args.name:
            name = args.name if len(args.file) == 1 else "%s-%s" % (args.kind, base)
        else:
            name = "%s-%s" % (args.kind, base)
        dst = os.path.join(run_dir, name)
        k = 2
        stem, ext = os.path.splitext(name)
        while os.path.exists(dst) and os.path.abspath(src) != os.path.abspath(dst):
            dst = os.path.join(run_dir, "%s-%d%s" % (stem, k, ext))
            k += 1
        if os.path.abspath(src) != os.path.abspath(dst):
            shutil.copy2(src, dst)
        files.append({
            "kind": args.kind,
            "name": os.path.basename(dst),
            "source": os.path.abspath(src),
            "size": os.path.getsize(dst),
            "at": _now(),
        })
        copied.append(dst)
    _save_run(run_dir, meta)
    _upsert_index(root, _index_entry(meta, run_dir, root))
    print("已归档 %d 个文件到 %s" % (len(copied), run_dir))
    for c in copied:
        print("  - %s" % os.path.basename(c))


def cmd_finish(args):
    root = _root_abs(args.root)
    run_dir = _resolve_run(root, args.run)
    meta = _load_run(run_dir)
    meta["endedAt"] = _now()
    meta["status"] = "finished"
    if args.score is not None:
        meta["score"] = args.score
    meta["verdict"] = args.verdict
    meta["failures"] = list(args.failure or [])
    if args.note:
        meta["note"] = (meta.get("note") + "；" + args.note) if meta.get("note") else args.note
    _save_run(run_dir, meta)
    _upsert_index(root, _index_entry(meta, run_dir, root))
    print("已结束运行：%s · score=%s · verdict=%s · 失败记录 %d 条" % (
        meta["id"], meta.get("score"), meta.get("verdict"), len(meta.get("failures") or [])))


def cmd_list(args):
    root = _root_abs(args.root)
    idx = _load_index(root)
    runs = [r for r in idx.get("runs", []) if not args.project or r.get("project") == args.project]
    runs.sort(key=lambda r: (r.get("startedAt") or "", r.get("id") or ""), reverse=True)
    if args.limit:
        runs = runs[:args.limit]
    if args.json:
        print(json.dumps(runs, ensure_ascii=False, indent=2))
        return
    if not runs:
        print("暂无运行记录（root=%s）" % root)
        return
    print("| 运行 | 项目 | 阶段 | 状态 | 分数 | 结论 | 失败数 |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for r in runs:
        print("| %s | %s | %s | %s | %s | %s | %d |" % (
            r.get("id"), r.get("project"), r.get("stage"), r.get("status"),
            r.get("score") if r.get("score") is not None else "-",
            r.get("verdict") or "-", len(r.get("failures") or [])))


def classify_failure(signature):
    low = (signature or "").lower()
    for cat in FAILURE_TAXONOMY:
        for kw in cat["match"]:
            if kw in low:
                return cat
    return OTHER_CATEGORY


def _summarize_data(root):
    idx = _load_index(root)
    runs = idx.get("runs", [])
    total_failures = 0
    cat_stats = {}
    sig_stats = {}
    for r in runs:
        for sig in (r.get("failures") or []):
            total_failures += 1
            cat = classify_failure(sig)
            key = cat["key"]
            cs = cat_stats.setdefault(key, {"key": key, "title": cat["title"], "cause": cat["cause"],
                                            "auto": cat["auto"], "action": cat["action"],
                                            "count": 0, "examples": []})
            cs["count"] += 1
            if len(cs["examples"]) < 5:
                cs["examples"].append({"run": r.get("id"), "signature": sig})
            ss = sig_stats.setdefault(sig, {"signature": sig, "count": 0, "category": key,
                                            "lastRun": r.get("id"), "lastAt": r.get("endedAt") or r.get("startedAt")})
            ss["count"] += 1
            ss["lastRun"] = r.get("id")
            ss["lastAt"] = r.get("endedAt") or r.get("startedAt")
    categories = sorted(cat_stats.values(), key=lambda c: (-c["count"], c["key"]))
    for c in categories:
        c["ratio"] = round(c["count"] / total_failures, 3) if total_failures else 0
    signatures = sorted(sig_stats.values(), key=lambda s: (-s["count"], s["signature"]))
    return {
        "generatedAt": _now(),
        "runs": len(runs),
        "failureRecords": total_failures,
        "categories": categories,
        "signatures": signatures,
        "uncategorized": [c for c in categories if c["key"] == "other"],
    }


def _render_failure_library(data):
    lines = []
    lines.append("# 板叔失败案例库（自动汇总）")
    lines.append("")
    lines.append("> 生成时间：%s · 运行记录 %d 次 · 失败记录 %d 条" % (
        data["generatedAt"], data["runs"], data["failureRecords"]))
    lines.append(">")
    lines.append("> 用法：`run-log.py finish <run> --failure \"<签名>\"` 记录失败 → `run-log.py summarize` 汇总。")
    lines.append("")
    if data["failureRecords"] == 0:
        lines.append("暂无失败记录。每次运行结束时用 `finish --failure` 记下失败签名，积累后这里会自动归纳高频失败。")
        lines.append("")
        return "\n".join(lines)
    lines.append("## 高频失败分类")
    lines.append("")
    lines.append("| 分类 | 次数 | 占比 | 根因 | 已有自动检查/修复 | 处置策略 |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for c in data["categories"]:
        lines.append("| %s (%s) | %d | %.0f%% | %s | %s | %s |" % (
            c["title"], c["key"], c["count"], c["ratio"] * 100, c["cause"], c["auto"], c["action"]))
    lines.append("")
    lines.append("## 原始失败签名")
    lines.append("")
    lines.append("| 签名 | 次数 | 关联分类 | 最近出现 |")
    lines.append("| --- | --- | --- | --- |")
    for s in data["signatures"]:
        lines.append("| `%s` | %d | %s | %s |" % (s["signature"], s["count"], s["category"], s["lastRun"] or "-"))
    lines.append("")
    lines.append("## 分类示例")
    lines.append("")
    for c in data["categories"]:
        lines.append("### %s（%d 次）" % (c["title"], c["count"]))
        lines.append("")
        lines.append("- 根因：%s" % c["cause"])
        lines.append("- 自动检查/修复：%s" % c["auto"])
        lines.append("- 处置：%s" % c["action"])
        for ex in c["examples"]:
            lines.append("- 示例：运行 `%s` → `%s`" % (ex["run"], ex["signature"]))
        lines.append("")
    if data["uncategorized"]:
        lines.append("## 待沉淀（暂无自动策略）")
        lines.append("")
        lines.append("以下失败暂未匹配到已有脚本检查，需人工分析后转成脚本检查 / 规则条目 / 布局模板：")
        lines.append("")
        for c in data["uncategorized"]:
            for ex in c["examples"]:
                lines.append("- `%s`（运行 %s）" % (ex["signature"], ex["run"]))
        lines.append("")
    lines.append("## 飞轮：失败 → 检查")
    lines.append("")
    lines.append("1. 能自动检查的失败 → 写进 `score-board.py` / `validate-deliverables.py` 的检查项，并在 `FAILURE_TAXONOMY` 补映射；")
    lines.append("2. 能模板化的布局 → 补进 `place-block.js` 模块模板或 `rules/*.yaml`；")
    lines.append("3. 有明确修法的 → 补进 `drc-fix.js` / `silkscreen-tidy.js` / `preroute.js`；")
    lines.append("4. 只能人工的 → 保持「人工接管」，并在 agent 主文件记录教训。")
    lines.append("")
    return "\n".join(lines)


def cmd_summarize(args):
    root = _root_abs(args.root)
    data = _summarize_data(root)
    out_md = args.out or os.path.join(root, "failure-library.md")
    out_json = args.json_out or os.path.join(root, "failure-library.json")
    os.makedirs(os.path.dirname(os.path.abspath(out_md)), exist_ok=True)
    with open(out_md, "w", encoding="utf-8") as f:
        f.write(_render_failure_library(data) + "\n")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("失败案例库已生成：")
    print("  - %s" % out_md)
    print("  - %s" % out_json)
    print("运行 %d 次，失败记录 %d 条，分类 %d 个" % (data["runs"], data["failureRecords"], len(data["categories"])))
    for c in data["categories"]:
        print("  - %s: %d" % (c["title"], c["count"]))


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=argparse.SUPPRESS, help="运行日志根目录（默认 .banshu/runs）")

    ap = argparse.ArgumentParser(description="板叔运行存档与失败案例库")
    ap.add_argument("--root", default=DEFAULT_ROOT, help="运行日志根目录（默认 .banshu/runs）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("start", parents=[common], help="开始一次运行记录")
    p.add_argument("--project", required=True)
    p.add_argument("--stage", default="design", help="阶段（schematic/layout/routing/export）")
    p.add_argument("--tag", default="")
    p.add_argument("--note", default="")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_start)

    p = sub.add_parser("add", parents=[common], help="归档文件到本次运行")
    p.add_argument("run", help="runId 或 run 目录")
    p.add_argument("--kind", choices=list(KINDS), default="other")
    p.add_argument("--file", action="append", required=True, help="要归档的文件（可重复）")
    p.add_argument("--name", help="归档后的文件名（仅单文件时生效）")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("finish", parents=[common], help="结束运行并记录分数/失败签名")
    p.add_argument("run", help="runId 或 run 目录")
    p.add_argument("--score", type=float, default=None)
    p.add_argument("--verdict", choices=["pass", "fail", "rolled_back", "partial"], default="pass")
    p.add_argument("--failure", action="append", help="失败签名（可重复），如 drc:Track to Track:3")
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_finish)

    p = sub.add_parser("list", parents=[common], help="列出运行记录")
    p.add_argument("--project")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("summarize", parents=[common], help="汇总失败案例库")
    p.add_argument("--out", help="Markdown 输出路径（默认 <root>/failure-library.md）")
    p.add_argument("--json-out", help="JSON 输出路径（默认 <root>/failure-library.json）")
    p.set_defaults(func=cmd_summarize)
    return ap


def main():
    ap = build_parser()
    args = ap.parse_args()
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
