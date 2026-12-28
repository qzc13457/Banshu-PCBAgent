#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test-render-board.py —— render-board.py 回归测试（用 555 板真实快照）。

用法：python tests/test-render-board.py
覆盖：PNG 落盘与签名、标注统计、ASCII 区域表、DRC 标记绘制、DRC 坐标 mm→mil 自动换算。
"""
import importlib.util
import json
import os
import shutil
import struct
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

    shutil.rmtree(tmp, ignore_errors=True)
    print("\n全部通过" if failed == 0 else "\n失败 %d 项" % failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
