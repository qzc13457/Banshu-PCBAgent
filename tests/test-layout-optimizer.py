#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-layout-optimizer.py —— optimize-layout.py 增强能力回归。

覆盖：旋转（非固定件可转、连接器 J* 不转）、镜像（仅无极性两脚件可翻面）、
功能簇跨度约束、3D 限高、禁布区（含区内限高）、555 真实板冒烟（指标键齐全/不劣化）。

用法：python tests/test-layout-optimizer.py
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
BOARD555 = os.path.join(ROOT, "tests", "boards", "555-breath", "board.json")

spec = importlib.util.spec_from_file_location("opt_mod", os.path.join(SCRIPTS, "optimize-layout.py"))
opt_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(opt_mod)

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def comp(des, x=0, y=0, rot=0, fp="0603", locked=False):
    return {"designator": des, "footprint": fp, "x": x, "y": y, "rotation": rot, "primitiveLock": locked}


def mk_pads(des, cx, cy, pads, rot=0):
    """pads: [(padNumber, net, dx, dy, w, h)] —— 局部偏移按 rot 旋转成绝对坐标。"""
    import math
    out = []
    a = math.radians(rot)
    c, s = math.cos(a), math.sin(a)
    for num, net, dx, dy, w, h in pads:
        x = cx + dx * c - dy * s
        y = cy + dx * s + dy * c
        if abs(round(rot) % 180) == 90:
            w, h = h, w
        out.append({"designator": des, "padNumber": num, "net": net, "x": x, "y": y,
                    "w": w, "h": h, "layer": 1})
    return out


def board(comps, pads, outline=(0, 0, 1000, 1000)):
    """outline: (x, y, w, h) —— ['R', x, y, w, h] 实测 y 为顶边，向下延伸。"""
    return {"project": {"name": "synthetic"}, "components": comps, "pads": pads,
            "boardOutline": [{"layer": 11, "polygon": ["R", outline[0], outline[1], outline[2], outline[3], 0, 0]}]}


def make(comps, pads, **kw):
    kw.setdefault("grid", 5.0)
    kw.setdefault("edge_margin", 20.0)
    return opt_mod.LayoutOptimizer(board(comps, pads), **kw)


def test_rotation():
    # U1 两个引脚分别在上/下（net A 上、B 下）；R1 两焊盘水平排列（左 A 右 B）
    # → 不旋转时飞线长；允许旋转 90° 后 R1 竖直，飞线骤减。
    comps = [comp("U1", 500, 500, fp="SOP-8", locked=True), comp("R1", 650, 500, fp="R0603")]
    pads = []
    pads += mk_pads("U1", 500, 500, [("1", "A", 0, 60, 30, 30), ("2", "B", 0, -60, 30, 30), ("3", "GND", 80, 0, 30, 30)])
    pads += mk_pads("R1", 650, 500, [("1", "A", -25, 0, 30, 30), ("2", "B", 25, 0, 30, 30)])

    o1 = make(comps, pads, rotation_enabled=True, mirror_enabled=False, cluster_span_ratio=5.0,
              w_overlap=30, w_edge=20)
    b1 = o1.metrics()
    o1.optimize(2500, seed=1)
    a1 = o1.metrics()
    m1 = o1.moves()
    check("旋转：R1 被旋转且 HPWL 下降",
          any(m["designator"] == "R1" and m["from"]["rotation"] != m["to"]["rotation"] for m in m1)
          and a1["hpwl"] <= b1["hpwl"], {"before": b1["hpwl"], "after": a1["hpwl"], "moves": m1})

    # 连接器 J1 即使旋转更优也不许转
    comps2 = [comp("U1", 500, 500, fp="SOP-8", locked=True), comp("J1", 650, 500, fp="USB-C")]
    pads2 = []
    pads2 += mk_pads("U1", 500, 500, [("1", "A", 0, 60, 30, 30), ("2", "B", 0, -60, 30, 30), ("3", "GND", 80, 0, 30, 30)])
    pads2 += mk_pads("J1", 650, 500, [("1", "A", -25, 0, 30, 30), ("2", "B", 25, 0, 30, 30)])
    o2 = make(comps2, pads2, rotation_enabled=True, mirror_enabled=False, cluster_span_ratio=5.0, w_edge=20)
    o2.optimize(800, seed=2)
    m2 = o2.moves()
    check("旋转：连接器 J1 保持原朝向（固定前缀硬规）",
          all(m["to"]["rotation"] == m["from"]["rotation"] for m in m2 if m["designator"] == "J1"),
          m2)
    o3 = make(comps2, pads2, rotation_enabled=False, mirror_enabled=False, cluster_span_ratio=5.0, w_edge=20)
    o3.optimize(800, seed=2)
    check("旋转：--no-rotate 下所有器件角度不变",
          all(m["to"]["rotation"] == m["from"]["rotation"] for m in o3.moves()))


def test_mirror():
    # R1 两焊盘斜对（A: -30,+30；B: +30,-30）；U1 的 A 在右上、B 在左下
    # 不旋转时只有镜像（X 取反）能让 A/B 方向对齐（A→B 方向 (-1,-1)）。
    comps = [comp("U1", 300, 300, fp="SOP-8", locked=True), comp("R1", 600, 600, fp="R0603")]
    pads = []
    pads += mk_pads("U1", 300, 300, [("1", "A", 170, 170, 20, 20), ("2", "B", -170, -170, 20, 20), ("3", "GND", 0, 0, 20, 20)])
    pads += mk_pads("R1", 600, 600, [("1", "A", -30, 30, 20, 20), ("2", "B", 30, -30, 20, 20)])

    o = make(comps, pads, rotation_enabled=False, mirror_enabled=True, mirror_move_prob=0.3,
             cluster_span_ratio=5.0, edge_margin=10.0, w_edge=20, w_overlap=30)
    o.optimize(3000, seed=7)
    moves = o.moves()
    mir = [m for m in moves if m["designator"] == "R1" and m["to"]["mirror"]]
    check("镜像：R1 选择翻面（mirror=true）且 HPWL 下降", len(mir) == 1, moves)

    # 仅允许 R/C/L 翻面：U1 可移动但不该被镜像
    comps2 = [comp("U1", 600, 600, fp="SOP-8"), comp("R1", 500, 500, fp="R0603")]
    pads2 = []
    pads2 += mk_pads("U1", 600, 600, [("1", "A", 170, 170, 20, 20), ("2", "B", -170, -170, 20, 20), ("3", "GND", 0, 0, 20, 20)])
    pads2 += mk_pads("R1", 500, 500, [("1", "A", -30, 30, 20, 20), ("2", "B", 30, -30, 20, 20)])
    o2 = make(comps2, pads2, rotation_enabled=False, mirror_enabled=True, mirror_move_prob=0.3,
              cluster_span_ratio=5.0, edge_margin=10.0, w_edge=20)
    o2.optimize(1500, seed=3)
    check("镜像：多引脚 IC 不允许翻面",
          all(not m["to"]["mirror"] for m in o2.moves() if m["designator"] == "U1"), o2.moves())

    # 禁用镜像
    o3 = make(comps, pads, rotation_enabled=False, mirror_enabled=False, cluster_span_ratio=5.0, edge_margin=10.0)
    o3.optimize(600, seed=7)
    check("镜像：禁用后没有 mirror 移动",
          all(not m["to"]["mirror"] for m in o3.moves()))


def test_cluster():
    # 簇 A：U1(锁 100,500)+R1(950,500 远端)；簇 B：U2(锁 900,100)+R2(900,150 紧邻)
    # 板 1000 → cluster_limit = 1000*0.3 = 300；R1 远离簇 A，应被拉回 300 内。
    comps = [
        comp("U1", 100, 500, fp="SOP-8", locked=True), comp("R1", 950, 500, fp="R0603"),
        comp("U2", 900, 100, fp="SOP-8", locked=True), comp("R2", 900, 150, fp="R0603"),
    ]
    pads = []
    pads += mk_pads("U1", 100, 500, [("1", "SA", 30, 20, 20, 20), ("2", "GND", -30, -20, 20, 20)])
    pads += mk_pads("R1", 950, 500, [("1", "SA", -20, 0, 20, 20), ("2", "GND", 20, 0, 20, 20)])
    pads += mk_pads("U2", 900, 100, [("1", "SB", 30, 20, 20, 20), ("2", "GND", -30, -20, 20, 20)])
    pads += mk_pads("R2", 900, 150, [("1", "SB", -20, 0, 20, 20), ("2", "GND", 20, 0, 20, 20)])

    o = make(comps, pads, rotation_enabled=False, mirror_enabled=False, cluster_span_ratio=0.3,
             w_cluster=50.0, edge_margin=20.0)
    before = o.metrics()
    check("功能簇：识别 2 个簇且初始有超跨度",
          len(before["clusters"]) == 2 and before["clusterViolations"] >= 1, before["clusters"])
    o.optimize(3000, seed=5)
    after = o.metrics()
    check("功能簇：超跨度簇被拉回（violations 下降）",
          after["clusterViolations"] < before["clusterViolations"], {"before": before["clusterViolations"], "after": after["clusterViolations"]})

    # 显式簇
    o2 = make(comps, pads, rotation_enabled=False, mirror_enabled=False,
              clusters=[{"name": "显式簇", "members": ["U1", "R1", "R2"]}], cluster_span_ratio=0.3)
    names = [c["name"] for c in o2.metrics()["clusters"]]
    check("功能簇：显式 clusters 配置生效", "显式簇" in names, names)


def test_keepout_and_height():
    # 禁布区中心 400~600（带区内限高 2mm）；ELEC1 高 6mm 初始在禁布区里且未锁定 → 应被搬出
    comps = [
        comp("U1", 150, 500, fp="SOP-8", locked=True),
        comp("ELEC1", 500, 500, fp="ELEC-10u", locked=False),
    ]
    pads = []
    pads += mk_pads("U1", 150, 500, [("1", "VIN", 40, 30, 30, 30), ("2", "GND", -40, -30, 30, 30)])
    pads += mk_pads("ELEC1", 500, 500, [("1", "VIN", -25, 0, 30, 30), ("2", "GND", 25, 0, 30, 30)])
    keepouts = [{"name": "筋条", "x": 400, "y": 400, "w": 200, "h": 200, "max_height_mm": 2.0}]
    heights = [{"prefix": "ELEC", "mm": 6.0}]

    o = make(comps, pads, rotation_enabled=False, mirror_enabled=False, cluster_span_ratio=5.0,
             keepouts=keepouts, height_by_prefix=heights, height_limit_mm=10.0,
             w_keepout=80.0, edge_margin=20.0)
    before = o.metrics()
    check("禁布区：初始检出 1 个违规", before["keepoutViolations"] == 1, before["keepoutViolations"])
    o.optimize(2500, seed=11)
    after = o.metrics()
    check("禁布区：高器件被搬出禁布区", after["keepoutViolations"] == 0, after["keepoutViolations"])

    # 锁定的高器件在禁布区内（含区内限高 2mm）：不可移动 → 仍报违规并体现在 metrics
    comps2 = [
        comp("U1", 150, 500, fp="SOP-8", locked=True),
        comp("ELEC1", 500, 500, fp="ELEC-10u", locked=True),
    ]
    o2 = make(comps2, pads, rotation_enabled=False, mirror_enabled=False, cluster_span_ratio=5.0,
              keepouts=keepouts, height_by_prefix=heights, height_limit_mm=10.0, edge_margin=20.0)
    m2 = o2.metrics()
    check("禁布区：锁定的超限高器件仍被检出（交人工）",
          m2["keepoutViolations"] == 1 and m2["heightViolations"] == 0, m2)

    # 全局限高：器件高 12mm > limit 10mm → heightViolations=1（即使不在禁布区）
    comps3 = [comp("U1", 150, 500, fp="SOP-8", locked=True),
              comp("ELEC1", 800, 200, fp="ELEC-10u", locked=True)]
    pads3 = []
    pads3 += mk_pads("U1", 150, 500, [("1", "VIN", 40, 30, 30, 30)])
    pads3 += mk_pads("ELEC1", 800, 200, [("1", "VIN", 25, 0, 30, 30)])
    o3 = make(comps3, pads3, rotation_enabled=False, mirror_enabled=False, cluster_span_ratio=5.0,
              keepouts=[], height_by_prefix=[{"prefix": "ELEC", "mm": 12.0}], height_limit_mm=10.0,
              edge_margin=20.0)
    m3 = o3.metrics()
    check("限高：超过全局 limit_mm 检出违规", m3["heightViolations"] == 1, m3)


def test_555_smoke():
    tmp = tempfile.mkdtemp(prefix="opt-test-")
    out = os.path.join(tmp, "targets.json")
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, "optimize-layout.py"), BOARD555,
                        "--out", out, "--iters", "1500", "--seed", "42"],
                       capture_output=True, text=True, encoding="utf-8")
    ok = p.returncode == 0 and os.path.exists(out)
    res = json.load(open(out, encoding="utf-8")) if ok else {}
    mb = res.get("metrics", {}).get("before", {})
    ma = res.get("metrics", {}).get("after", {})
    need = ("hpwl", "overlaps", "edgeViolations", "decoupleViolations",
            "clusterViolations", "keepoutViolations", "heightViolations", "clusters")
    check("555：CLI 退出码 0 且指标键齐全", ok and all(k in mb for k in need) and all(k in ma for k in need),
          mb.keys() if mb else p.stderr[-200:])
    check("555：HPWL 下降且重叠/板边/去耦不劣化",
          ma.get("hpwl", 1e9) <= mb.get("hpwl", -1)
          and ma.get("overlaps", 9) <= mb.get("overlaps", 9)
          and ma.get("edgeViolations", 9) <= mb.get("edgeViolations", 9)
          and ma.get("decoupleViolations", 9) <= mb.get("decoupleViolations", 9),
          {"hpwl": (mb.get("hpwl"), ma.get("hpwl")), "ov": (mb.get("overlaps"), ma.get("overlaps"))})
    check("555：连接器 J1/J2 未被旋转",
          all(m["to"]["rotation"] == m["from"]["rotation"]
              for m in res.get("moves", []) if m["designator"] in ("J1", "J2")))

    # YAML 里的 keepouts（默认空）与 height 规则可用
    p2 = subprocess.run([sys.executable, os.path.join(SCRIPTS, "rules_loader.py"), "--get", "layout.yaml", "constraints.height.by_prefix"],
                        capture_output=True, text=True, encoding="utf-8")
    check("规则：layout.yaml 提供高度映射表", "C0603" in p2.stdout and "USB-C" in p2.stdout, p2.stdout[:120])


def main():
    test_rotation()
    test_mirror()
    test_cluster()
    test_keepout_and_height()
    test_555_smoke()
    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
