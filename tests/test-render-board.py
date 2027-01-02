#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-render-board.py —— render-board.py 回归测试（用 555 板真实快照）。

用法：python tests/test-render-board.py
覆盖：PNG 落盘与签名、标注统计、ASCII 区域表、DRC 标记绘制、DRC 坐标 mm→mil 自动换算、
      连接器开口箭头（绿=朝外/红=朝内）、极性件 +/- 标记、位号碰撞红框、两版 diff 叠加图与 JSON。
"""
import importlib.util
import json
import os
import shutil
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "scripts", "render-board.py")
BOARD = os.path.join(ROOT, "tests", "boards", "555-breath", "board.json")

spec = importlib.util.spec_from_file_location("render_board", SCRIPT)
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)

failed = 0


def check(name, cond, detail=""):
    global failed
    print(("✓ " if cond else "✗ ") + name + (" — " + str(detail) if detail else ""))
    if not cond:
        failed += 1


def main():
    board = json.load(open(BOARD, encoding="utf-8"))
    tmp = tempfile.mkdtemp(prefix="render-test-")

    # 1) 基本渲染：PNG 落盘 + 统计正确
    out = os.path.join(tmp, "555.png")
    s = rb.render_png(board, out)
    check("渲染：PNG 文件存在且 > 10KB", os.path.exists(out) and os.path.getsize(out) > 10000,
          os.path.getsize(out) if os.path.exists(out) else "missing")
    with open(out, "rb") as f:
        sig = f.read(8)
    check("渲染：PNG 签名正确", sig == b"\x89PNG\r\n\x1a\n")
    # 读 IHDR 宽高应与 summary 一致
    with open(out, "rb") as f:
        f.read(16)
        w, h = struct.unpack(">II", f.read(8))
    check("渲染：图像尺寸与摘要一致", w == s["width"] and h == s["height"], "%dx%d" % (w, h))
    c = s["counts"]
    check("渲染：器件 15 / 焊盘 57 / 走线 31",
          c["components"] == 15 and c["pads"] == 57 and c["tracks"] == 31, c)
    check("渲染：飞线 33 条（12 网络）", c["airwires"] == 33 and c["nets"] == 12, c)
    check("渲染：板框尺寸 25.4 x 27.9 mm",
          abs(s["board"]["widthMm"] - 25.4) < 0.2 and abs(s["board"]["heightMm"] - 27.9) < 0.2,
          s["board"])

    # 2) ASCII 区域表
    txt = rb.render_ascii(board, cols=44)
    check("ASCII：包含位号 U1/J1", "U1" in txt and "J1" in txt)
    check("ASCII：包含图例与统计", "DRC0" in txt and "器件15" in txt)
    check("ASCII：网格行数合理", len(txt.splitlines()) >= 10, len(txt.splitlines()))

    # 3) DRC 标记绘制（合成一条落在板内的违规）
    b2 = json.loads(json.dumps(board))
    b2["drc"] = [{"name": "Clearance Error", "list": [{
        "errorType": "Clearance Error", "errorObjType": "Track to Pad",
        "pos": {"x": 700, "y": -700},
    }]}]
    out2 = os.path.join(tmp, "drc.png")
    s2 = rb.render_png(b2, out2)
    check("DRC：识别 1 条违规并绘制", s2["counts"]["drc"] == 1 and s2["counts"]["drcDrawn"] == 1, s2["counts"])
    check("DRC：坐标单位判定为 mil（不换算）",
          not any("mm→mil" in n for n in s2["notes"]), s2["notes"])

    # 4) DRC 坐标 mm→mil 自动换算（pos 以 mm 给：20mm,-30mm → 787,-1181 mil 在板内）
    b3 = json.loads(json.dumps(board))
    b3["drc"] = [{"name": "Clearance Error", "list": [{
        "errorType": "Clearance Error", "errorObjType": "Track to Track",
        "pos": {"x": 20.0, "y": -30.0},
    }]}]
    out3 = os.path.join(tmp, "drc-mm.png")
    s3 = rb.render_png(b3, out3)
    check("DRC：mm 坐标自动换算并标记", any("mm→mil" in n for n in s3["notes"]) and s3["counts"]["drcDrawn"] == 1,
          s3["notes"])

    # 5) 顶层/底层过滤不报错
    out4 = os.path.join(tmp, "top.png")
    s4 = rb.render_png(board, out4, layers="top")
    check("图层过滤：仅顶层可渲染", s4["ok"] and s4["layers"] == "top")

    # 6) 连接器开口箭头：555 板 J1(USB-C) 朝外绿、J2(HDR) 排针朝外
    conns = {c["designator"]: c for c in s["connectors"]}
    check("连接器：识别 J1/J2 且 J1 朝外",
          len(s["connectors"]) == 2 and conns.get("J1", {}).get("kind") == "edge"
          and conns["J1"]["status"] == "outward" and conns["J1"]["opening"] == [0.0, -1.0],
          s["connectors"])
    check("连接器：J2 为排针且开口朝外",
          conns.get("J2", {}).get("kind") == "header" and conns["J2"]["status"] == "header-outward",
          conns.get("J2"))
    b_rot = json.loads(json.dumps(board))
    for c in b_rot["components"]:
        if c["designator"] == "J1":
            c["rotation"] = 180
    s_rot = rb.render_png(b_rot, os.path.join(tmp, "j1-in.png"))
    conns_rot = {c["designator"]: c for c in s_rot["connectors"]}
    check("连接器：J1 转 180° 判为朝内（红）且开口向量翻转",
          conns_rot["J1"]["status"] == "inward" and conns_rot["J1"]["opening"] == [0.0, 1.0],
          conns_rot["J1"])
    s_nc = rb.render_png(board, os.path.join(tmp, "no-conn.png"), connectors=False)
    check("连接器：--no-connectors 可关闭", len(s_nc["connectors"]) == 0 and s_nc["counts"]["connectors"] == 0)

    # 7) 极性件 +/- 标记
    pol = {p["designator"]: p for p in s["polarityMarks"]}
    check("极性：555 板标出 D1/D2 且 D1 阳极在 pad2",
          len(s["polarityMarks"]) == 2 and pol["D1"]["kind"] == "diode"
          and pol["D1"]["positive"] == [700.5, -345.6] and pol["D1"]["negative"] == [700.5, -424.3],
          s["polarityMarks"])
    b_pol = json.loads(json.dumps(board))
    b_pol["components"].append({"designator": "C9", "footprint": "CAP-POL-10uF", "x": 900, "y": -1000, "rotation": 0})
    b_pol["pads"].append({"designator": "C9", "padNumber": "1", "net": "VBUS", "x": 900, "y": -970, "w": 40, "h": 40, "layer": 1})
    b_pol["pads"].append({"designator": "C9", "padNumber": "2", "net": "GND", "x": 900, "y": -1030, "w": 40, "h": 40, "layer": 1})
    s_pol = rb.render_png(b_pol, os.path.join(tmp, "pol.png"))
    pol2 = {p["designator"]: p for p in s_pol["polarityMarks"]}
    check("极性：新增电解电容识别 + / -",
          pol2.get("C9", {}).get("kind") == "electrolytic"
          and pol2["C9"]["positive"] == [900.0, -970.0] and pol2["C9"]["negative"] == [900.0, -1030.0],
          pol2.get("C9"))
    s_np = rb.render_png(board, os.path.join(tmp, "no-pol.png"), polarity=False)
    check("极性：polarity=False 可关闭", len(s_np["polarityMarks"]) == 0)

    # 8) 位号碰撞红框：两器件同位 → 位号重叠
    b_col = {
        "project": {"name": "COLLIDE"},
        "boardOutline": [{"layer": 11, "polygon": ["R", 0, 0, 600, 400]}],
        "components": [
            {"designator": "R1", "footprint": "R0603", "x": 300, "y": 200, "rotation": 0},
            {"designator": "R2", "footprint": "R0603", "x": 300, "y": 200, "rotation": 0},
            {"designator": "R3", "footprint": "R0603", "x": 300, "y": 80, "rotation": 0},
        ],
        "pads": [
            {"designator": "R3", "padNumber": "1", "net": "N", "x": 300, "y": 205, "w": 30, "h": 30, "layer": 1},
        ],
        "tracks": [], "vias": [], "drc": [],
    }
    s_col = rb.render_png(b_col, os.path.join(tmp, "collide.png"))
    col_des = {c["designator"] for c in s_col["labelCollisions"]}
    check("位号碰撞：重叠位号被检出（R1/R2 文字互撞）",
          "R1" in col_des and "R2" in col_des and s_col["counts"]["labelCollisions"] == len(s_col["labelCollisions"]),
          s_col["labelCollisions"])
    check("位号碰撞：555 板无碰撞", s["counts"]["labelCollisions"] == 0, s["labelCollisions"])
    s_col_off = rb.render_png(b_col, os.path.join(tmp, "collide-off.png"), label_check=False)
    check("位号碰撞：label_check=False 可关闭", s_col_off["counts"]["labelCollisions"] == 0)

    # 9) 两版 diff：同一版 → identical；改版 → 移动/增删线/DRC 变化
    d0 = rb.diff_boards(board, json.loads(json.dumps(board)))
    check("diff：相同两版判为 identical", d0["identical"] is True and d0["summary"]["moved"] == 0, d0["summary"])
    b_new = json.loads(json.dumps(board))
    for c in b_new["components"]:
        if c["designator"] == "R1":
            c["x"] += 100
            c["y"] += 50
        if c["designator"] == "C1":
            c["rotation"] = 180
    b_new["components"] = [c for c in b_new["components"] if c["designator"] != "C3"]
    removed_track = b_new["tracks"].pop(0)
    b_new["tracks"].append({"kind": "track", "net": "NEW", "layer": 1, "width": 10,
                            "x1": 700, "y1": -900, "x2": 800, "y2": -900})
    b_new["drc"] = [{"name": "Clearance Error", "list": [{
        "errorType": "Clearance Error", "errorObjType": "Track to Track", "pos": {"x": 700, "y": -700}}]}]
    diff = rb.diff_boards(board, b_new)
    moved_des = {m["designator"] for m in diff["moved"]}
    check("diff：识别移动器件 R1/C1", moved_des == {"R1", "C1"}, diff["moved"])
    r1 = next(m for m in diff["moved"] if m["designator"] == "R1")
    check("diff：R1 位移量正确 (+100,+50)", r1["dx"] == 100.0 and r1["dy"] == 50.0, r1)
    check("diff：识别删除器件 C3", [c["designator"] for c in diff["removedComponents"]] == ["C3"],
          diff["removedComponents"])
    check("diff：识别增删走线各 1 条",
          diff["summary"]["addedTracks"] == 1 and diff["summary"]["removedTracks"] == 1
          and diff["addedTracks"][0]["net"] == "NEW", diff["summary"])
    check("diff：DRC 0→1 且差值 +1",
          diff["drc"]["before"] == 0 and diff["drc"]["after"] == 1 and diff["drc"]["delta"] == 1, diff["drc"])
    check("diff：存在变化时 identical=False", diff["identical"] is False)
    out_diff = os.path.join(tmp, "diff.png")
    s_diff = rb.render_png(b_new, out_diff, diff_info=diff)
    check("diff：差异叠加图落盘且摘要带 diff",
          os.path.exists(out_diff) and os.path.getsize(out_diff) > 10000
          and s_diff["diff"]["summary"]["moved"] == 2, s_diff["diff"]["summary"])
    out_diff_same = os.path.join(tmp, "diff-same.png")
    s_same = rb.render_png(board, out_diff_same, diff_info=d0)
    check("diff：相同两版叠加图也可输出", s_same["diff"]["identical"] is True)

    # 10) CLI --diff + --diff-json
    p_old = os.path.join(tmp, "old.json")
    p_new = os.path.join(tmp, "new.json")
    with open(p_old, "w", encoding="utf-8") as f:
        json.dump(board, f)
    with open(p_new, "w", encoding="utf-8") as f:
        json.dump(b_new, f)
    p_png = os.path.join(tmp, "cli-diff.png")
    p_dj = os.path.join(tmp, "cli-diff.json")
    import subprocess
    proc = subprocess.run([sys.executable, SCRIPT, p_new, "--diff", p_old, "--out", p_png,
                           "--diff-json", p_dj, "--json"], capture_output=True, text=True)
    ok_cli = proc.returncode == 0 and os.path.exists(p_png) and os.path.exists(p_dj)
    cli_sum = json.loads(proc.stdout) if ok_cli else {}
    check("CLI：--diff 生成叠加图与 diff-json",
          ok_cli and cli_sum.get("diff", {}).get("summary", {}).get("moved") == 2,
          proc.stderr.strip()[:200] if not ok_cli else cli_sum.get("diff", {}).get("summary"))

    shutil.rmtree(tmp, ignore_errors=True)
    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
