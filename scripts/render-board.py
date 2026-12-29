#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
render-board.py —— 把 board.json 渲染成带标注的 PCB 图（顶层/底层/位号/网络/飞线/DRC）。

零第三方依赖：PNG 用 zlib + struct 手写编码，不依赖 Pillow/numpy。
支持读图的宿主模型直接看 PNG（--out）；不支持读图时用 --ascii 降级为区域占用表。

用法：
  python render-board.py board.json --out board.png
  python render-board.py board.json --ascii --ascii-cols 48
  python render-board.py board.json --out board.png --json
  python render-board.py board.json --layers top --no-airwires

标注约定：
  顶层铜（走线/焊盘）红、底层蓝、通孔焊盘黄、过孔橙、飞线绿、DRC 红叉、锁定件青框、位号白字。
"""
import argparse
import json
import math
import os
import struct
import sys
import zlib

MIL_TO_MM = 0.0254
MM_TO_MIL = 1.0 / MIL_TO_MM

# ---------------- 5x7 点阵字体（列字节，bit0 在顶） ----------------
FONT = {
    '0': (0x3E, 0x51, 0x49, 0x45, 0x3E), '1': (0x00, 0x42, 0x7F, 0x40, 0x00),
    '2': (0x42, 0x61, 0x51, 0x49, 0x46), '3': (0x21, 0x41, 0x45, 0x4B, 0x31),
    '4': (0x18, 0x14, 0x12, 0x7F, 0x10), '5': (0x27, 0x45, 0x45, 0x45, 0x39),
    '6': (0x3C, 0x4A, 0x49, 0x49, 0x30), '7': (0x01, 0x71, 0x09, 0x05, 0x03),
    '8': (0x36, 0x49, 0x49, 0x49, 0x36), '9': (0x06, 0x49, 0x49, 0x29, 0x1E),
    'A': (0x7E, 0x11, 0x11, 0x11, 0x7E), 'B': (0x7F, 0x49, 0x49, 0x49, 0x36),
    'C': (0x3E, 0x41, 0x41, 0x41, 0x22), 'D': (0x7F, 0x41, 0x41, 0x22, 0x1C),
    'E': (0x7F, 0x49, 0x49, 0x49, 0x41), 'F': (0x7F, 0x09, 0x09, 0x09, 0x01),
    'G': (0x3E, 0x41, 0x49, 0x49, 0x7A), 'H': (0x7F, 0x08, 0x08, 0x08, 0x7F),
    'I': (0x00, 0x41, 0x7F, 0x41, 0x00), 'J': (0x20, 0x40, 0x41, 0x3F, 0x01),
    'K': (0x7F, 0x08, 0x14, 0x22, 0x41), 'L': (0x7F, 0x40, 0x40, 0x40, 0x40),
    'M': (0x7F, 0x02, 0x0C, 0x02, 0x7F), 'N': (0x7F, 0x04, 0x08, 0x10, 0x7F),
    'O': (0x3E, 0x41, 0x41, 0x41, 0x3E), 'P': (0x7F, 0x09, 0x09, 0x09, 0x06),
    'Q': (0x3E, 0x41, 0x51, 0x21, 0x5E), 'R': (0x7F, 0x09, 0x19, 0x29, 0x46),
    'S': (0x46, 0x49, 0x49, 0x49, 0x31), 'T': (0x01, 0x01, 0x7F, 0x01, 0x01),
    'U': (0x3F, 0x40, 0x40, 0x40, 0x3F), 'V': (0x1F, 0x20, 0x40, 0x20, 0x1F),
    'W': (0x3F, 0x40, 0x38, 0x40, 0x3F), 'X': (0x63, 0x14, 0x08, 0x14, 0x63),
    'Y': (0x07, 0x08, 0x70, 0x08, 0x07), 'Z': (0x61, 0x51, 0x49, 0x45, 0x43),
    '+': (0x08, 0x08, 0x3E, 0x08, 0x08), '-': (0x08, 0x08, 0x08, 0x08, 0x08),
    '_': (0x40, 0x40, 0x40, 0x40, 0x40), '.': (0x00, 0x60, 0x60, 0x00, 0x00),
    '/': (0x20, 0x10, 0x08, 0x04, 0x02), ':': (0x00, 0x36, 0x36, 0x00, 0x00),
    '?': (0x02, 0x01, 0x51, 0x09, 0x06), ' ': (0x00, 0x00, 0x00, 0x00, 0x00),
}

# ---------------- 配色（深色主题） ----------------
COL_BG = (18, 22, 28)
COL_BOARD = (30, 36, 44)
COL_OUTLINE = (205, 214, 224)
COL_TOP = (229, 72, 77)
COL_TOP_PAD = (255, 116, 116)
COL_BOT = (74, 127, 212)
COL_BOT_PAD = (112, 164, 240)
COL_TH_PAD = (222, 184, 70)
COL_VIA = (242, 160, 60)
COL_AIR = (62, 138, 104)
COL_SILK = (236, 236, 226)
COL_COURT = (84, 94, 106)
COL_LOCKED = (80, 220, 240)
COL_DRC = (255, 64, 64)
COL_DIM = (130, 140, 150)


class Canvas:
    """极简 RGB 画布 + 手写 PNG 编码。"""

    def __init__(self, w, h, bg=COL_BG):
        self.w, self.h = w, h
        self.buf = bytearray(bytes(bg) * (w * h))

    def px(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.buf[i] = c[0]
            self.buf[i + 1] = c[1]
            self.buf[i + 2] = c[2]

    def rect(self, x0, y0, x1, y1, c, fill=False, thick=1):
        x0, x1 = int(round(min(x0, x1))), int(round(max(x0, x1)))
        y0, y1 = int(round(min(y0, y1))), int(round(max(y0, y1)))
        if fill:
            for y in range(max(0, y0), min(self.h, y1 + 1)):
                row = (y * self.w) * 3
                xs, xe = max(0, x0), min(self.w - 1, x1)
                if xe < xs:
                    continue
                seg = bytes(c) * (xe - xs + 1)
                self.buf[row + xs * 3: row + (xe + 1) * 3] = seg
            return
        for t in range(thick):
            self.line(x0, y0 + t, x1, y0 + t, c)
            self.line(x0, y1 - t, x1, y1 - t, c)
            self.line(x0 + t, y0, x0 + t, y1, c)
            self.line(x1 - t, y0, x1 - t, y1, c)

    def line(self, x0, y0, x1, y1, c, thick=1):
        x0, y0, x1, y1 = int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1))
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx - dy
        r = max(0, (thick - 1) // 2)
        while True:
            if thick <= 1:
                self.px(x0, y0, c)
            else:
                for oy in range(-r, thick - r):
                    for ox in range(-r, thick - r):
                        self.px(x0 + ox, y0 + oy, c)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 > -dy:
                err -= dy
                x0 += sx
            if e2 < dx:
                err += dx
                y0 += sy

    def dashed(self, x0, y0, x1, y1, c, dash=6, gap=5):
        dist = math.hypot(x1 - x0, y1 - y0)
        if dist < 1:
            return
        ux, uy = (x1 - x0) / dist, (y1 - y0) / dist
        t = 0.0
        while t < dist:
            t2 = min(dist, t + dash)
            self.line(x0 + ux * t, y0 + uy * t, x0 + ux * t2, y0 + uy * t2, c)
            t = t2 + gap

    def circle(self, cx, cy, r, c, fill=False, thick=1):
        cx, cy = int(round(cx)), int(round(cy))
        r = max(1, int(round(r)))
        if fill:
            for y in range(cy - r, cy + r + 1):
                dx = int(math.sqrt(max(0, r * r - (y - cy) ** 2)))
                for x in range(cx - dx, cx + dx + 1):
                    self.px(x, y, c)
            return
        for deg in range(0, 360, 4 if r > 6 else 10):
            a = math.radians(deg)
            for t in range(thick):
                self.px(int(round(cx + (r - t) * math.cos(a))), int(round(cy + (r - t) * math.sin(a))), c)

    def text(self, x, y, s, c, scale=2):
        """x,y 为左上角（像素）。5x7 点阵，scale=1 → 6x8px/字符。"""
        cx = int(round(x))
        cy = int(round(y))
        for ch in str(s).upper():
            g = FONT.get(ch, FONT['?'])
            for col in range(5):
                bits = g[col]
                for row in range(7):
                    if (bits >> row) & 1:
                        for sy in range(scale):
                            for sx in range(scale):
                                self.px(cx + col * scale + sx, cy + row * scale + sy, c)
            cx += 6 * scale

    def save(self, path):
        raw = bytearray()
        stride = self.w * 3
        for y in range(self.h):
            raw.append(0)
            raw.extend(self.buf[y * stride:(y + 1) * stride])

        def chunk(tag, data):
            return (struct.pack('>I', len(data)) + tag + data +
                    struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF))

        png = b'\x89PNG\r\n\x1a\n'
        png += chunk(b'IHDR', struct.pack('>IIBBBBB', self.w, self.h, 8, 2, 0, 0, 0))
        png += chunk(b'IDAT', zlib.compress(bytes(raw), 6))
        png += chunk(b'IEND', b'')
        with open(path, 'wb') as f:
            f.write(png)


# ---------------- 数据解析 ----------------
def layer_kind(layer):
    """把层字段归一成 top / bottom / multi。"""
    if isinstance(layer, str):
        l = layer.lower()
        if 'bottom' in l or l in ('b', 'bot'):
            return 'bottom'
        if 'multi' in l or 'through' in l:
            return 'multi'
        return 'top'
    if layer == 2:
        return 'bottom'
    if layer == 1:
        return 'top'
    if layer in (3, 4):  # 丝印层不当作铜
        return 'silk'
    return 'multi'


def board_bounds(board):
    """板框包围盒（mil）。优先 boardOutline（['R',x,y,w,h] 或 path 点数组），否则用器件/焊盘。"""
    xs, ys = [], []
    for o in board.get('boardOutline') or []:
        poly = o.get('polygon')
        if isinstance(poly, (list, tuple)) and len(poly) >= 5 and poly[0] == 'R':
            xs += [poly[1], poly[1] + poly[3]]
            ys += [poly[2] - poly[4], poly[2]]
        path = o.get('path')
        if isinstance(path, (list, tuple)):
            for pt in path:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    xs.append(pt[0])
                    ys.append(pt[1])
    if not xs:
        for c in board.get('components') or []:
            xs.append(c.get('x', 0))
            ys.append(c.get('y', 0))
        for p in board.get('pads') or []:
            xs += [p.get('x', 0) - (p.get('w') or 20) / 2, p.get('x', 0) + (p.get('w') or 20) / 2]
            ys += [p.get('y', 0) - (p.get('h') or 20) / 2, p.get('y', 0) + (p.get('h') or 20) / 2]
    if not xs:
        return None
    return {'minX': min(xs), 'minY': min(ys), 'maxX': max(xs), 'maxY': max(ys)}


def flatten_drc(drc):
    """DRC 结果是 {name, list:[...]} 的嵌套树，叶子带 errorType / pos。返回叶子列表。"""
    leaves = []

    def walk(node):
        if isinstance(node, list):
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            if ('errorType' in node or 'errorObjType' in node) and 'list' not in node:
                leaves.append(node)
                return
            if 'list' in node:
                walk(node['list'])

    if drc is None:
        return leaves
    if isinstance(drc, dict) and 'value' in drc:
        drc = drc['value']
    walk(drc)
    return leaves


def drc_points(leaves, bounds):
    """提取 DRC 坐标并自动判断单位（mm→mil 或已是 mil）。"""
    pts, notes = [], []
    for lf in leaves:
        pos = lf.get('pos') or (lf.get('errData') or {}).get('position')
        if isinstance(pos, dict) and 'x' in pos and 'y' in pos:
            pts.append({'x': pos['x'], 'y': pos['y'], 'type': lf.get('errorObjType') or lf.get('errorType') or 'DRC'})
    if not pts or not bounds:
        return pts, notes

    def frac_inside(scale):
        n = 0
        for p in pts:
            x, y = p['x'] * scale, p['y'] * scale
            if bounds['minX'] - 50 <= x <= bounds['maxX'] + 50 and bounds['minY'] - 50 <= y <= bounds['maxY'] + 50:
                n += 1
        return n / len(pts)

    f1 = frac_inside(1.0)
    f2 = frac_inside(MM_TO_MIL)
    if f1 < 0.5 and f2 > f1:
        for p in pts:
            p['x'] *= MM_TO_MIL
            p['y'] *= MM_TO_MIL
        notes.append('DRC 坐标按 mm→mil 换算（×39.37）')
    elif f1 < 0.5:
        notes.append('DRC 坐标大多在板框外（可能是旧数据或单位不明），仅按原值标记')
    return pts, notes


def build_airwires(pads):
    """每个网络用最近邻链连成飞线（未布通提示），返回 [(x1,y1,x2,y2,net)]。"""
    by_net = {}
    for p in pads:
        n = p.get('net')
        if n:
            by_net.setdefault(n, []).append(p)
    wires = []
    for n, ps in by_net.items():
        if len(ps) < 2:
            continue
        rest = ps[1:]
        cur = ps[0]
        while rest:
            rest.sort(key=lambda q: (q['x'] - cur['x']) ** 2 + (q['y'] - cur['y']) ** 2)
            nxt = rest.pop(0)
            wires.append((cur['x'], cur['y'], nxt['x'], nxt['y'], n))
            cur = nxt
    return wires


# ---------------- 渲染 ----------------
def render_png(board, out_path, target_w=1400, layers='both', labels=True,
               airwires=True, drc=True, net_labels=False):
    bounds = board_bounds(board)
    if not bounds:
        raise ValueError('board.json 里没有板框也没有器件，无法确定绘图范围')
    w_mil = max(1.0, bounds['maxX'] - bounds['minX'])
    h_mil = max(1.0, bounds['maxY'] - bounds['minY'])
    margin = 80
    s = min(6.0, max(0.15, (target_w - 2 * margin) / w_mil))
    W = int(w_mil * s + 2 * margin)
    H = int(h_mil * s + 2 * margin)
    H = max(H, 320)

    cv = Canvas(W, H, COL_BG)

    def tp(x, y):
        return (margin + (x - bounds['minX']) * s, H - margin - (y - bounds['minY']) * s)

    notes = []

    # 1) 板内填充
    for o in board.get('boardOutline') or []:
        poly = o.get('polygon')
        if isinstance(poly, (list, tuple)) and len(poly) >= 5 and poly[0] == 'R':
            x0, y0 = tp(poly[1], poly[2])
            x1, y1 = tp(poly[1] + poly[3], poly[2] - poly[4])
            cv.rect(x0, y0, x1, y1, COL_BOARD, fill=True)
            break

    # 2) 飞线
    pads = board.get('pads') or []
    wires = build_airwires(pads) if airwires else []
    for (x1, y1, x2, y2, n) in wires:
        p0, p1 = tp(x1, y1), tp(x2, y2)
        cv.dashed(p0[0], p0[1], p1[0], p1[1], COL_AIR, dash=5, gap=5)

    # 3) 走线
    tracks = board.get('tracks') or []
    drawn_tracks = 0
    for t in tracks:
        kind = layer_kind(t.get('layer'))
        if layers != 'both' and kind != layers:
            continue
        if kind == 'silk':
            continue
        col = COL_TOP if kind in ('top', 'multi') else COL_BOT
        x1, y1 = t.get('x1', t.get('startX')), t.get('y1', t.get('startY'))
        x2, y2 = t.get('x2', t.get('endX')), t.get('y2', t.get('endY'))
        if None in (x1, y1, x2, y2):
            continue
        p0, p1 = tp(x1, y1), tp(x2, y2)
        th = max(1, int(round((t.get('width') or 10) * s)))
        cv.line(p0[0], p0[1], p1[0], p1[1], col, thick=th)
        drawn_tracks += 1

    # 4) 焊盘
    drawn_pads = 0
    for p in pads:
        kind = layer_kind(p.get('layer'))
        if layers != 'both' and kind not in (layers, 'multi'):
            continue
        w = p.get('w') or 0
        h = p.get('h') or 0
        if w <= 0 or h <= 0:
            w, h = 28.0, 34.0
        x, y = p.get('x', 0), p.get('y', 0)
        px0, py0 = tp(x - w / 2, y + h / 2)
        px1, py1 = tp(x + w / 2, y - h / 2)
        if kind == 'top':
            col = COL_TOP_PAD
        elif kind == 'bottom':
            col = COL_BOT_PAD
        else:
            col = COL_TH_PAD
        cv.rect(px0, py0, px1, py1, col, fill=True)
        drawn_pads += 1

    # 5) 过孔（vias 数组可能为空但 viaCount>0，此时只在图例说明）
    vias = board.get('vias') or []
    for v in vias:
        x, y = v.get('x'), v.get('y')
        if x is None or y is None:
            continue
        cx, cy = tp(x, y)
        d = (v.get('d') or 20) * s
        cv.circle(cx, cy, max(2.5, d / 2), COL_VIA, fill=True)
        cv.circle(cx, cy, max(1.0, d / 4), COL_BG, fill=True)

    # 6) 器件外框 + 位号
    comps = board.get('components') or []
    pads_by_des = {}
    for p in pads:
        pads_by_des.setdefault(p.get('designator'), []).append(p)
    for c in comps:
        des = c.get('designator')
        ps = pads_by_des.get(des) or []
        if ps:
            xs = [p['x'] - (p.get('w') or 28) / 2 for p in ps] + [p['x'] + (p.get('w') or 28) / 2 for p in ps]
            ys = [p['y'] - (p.get('h') or 34) / 2 for p in ps] + [p['y'] + (p.get('h') or 34) / 2 for p in ps]
            bx0, bx1, by0, by1 = min(xs) - 10, max(xs) + 10, min(ys) - 10, max(ys) + 10
        else:
            bx0, bx1, by0, by1 = c['x'] - 25, c['x'] + 25, c['y'] - 25, c['y'] + 25
        p0, p1 = tp(bx0, by1), tp(bx1, by0)
        locked = bool(c.get('primitiveLock'))
        cv.rect(p0[0], p0[1], p1[0], p1[1], COL_LOCKED if locked else COL_COURT, thick=2 if locked else 1)
        if labels and des:
            cx, cy = tp(c['x'], c['y'])
            cv.text(cx - 3 * 6, cy - 4 * 2, des, COL_SILK, scale=2)

    # 7) 网络名（可选，标在网络焊盘重心）
    if net_labels:
        by_net = {}
        for p in pads:
            if p.get('net'):
                by_net.setdefault(p['net'], []).append(p)
        for n, ps in by_net.items():
            if len(ps) < 2:
                continue
            mx = sum(p['x'] for p in ps) / len(ps)
            my = sum(p['y'] for p in ps) / len(ps)
            px, py = tp(mx, my)
            cv.text(px, py, n, COL_DIM, scale=1)

    # 8) DRC 标记
    leaves = flatten_drc(board.get('drc')) if drc else []
    dpts, dnotes = drc_points(leaves, bounds) if drc else ([], [])
    notes += dnotes
    for pt in dpts:
        cx, cy = tp(pt['x'], pt['y'])
        for d in range(-7, 8):
            cv.px(int(cx) + d, int(cy) + d, COL_DRC)
            cv.px(int(cx) + d, int(cy) - d, COL_DRC)
        cv.circle(cx, cy, 10, COL_DRC, thick=1)

    # 9) 板框（最上层）
    for o in board.get('boardOutline') or []:
        poly = o.get('polygon')
        if isinstance(poly, (list, tuple)) and len(poly) >= 5 and poly[0] == 'R':
            p0, p1 = tp(poly[1], poly[2]), tp(poly[1] + poly[3], poly[2] - poly[4])
            cv.rect(p0[0], p0[1], p1[0], p1[1], COL_OUTLINE, thick=2)
        path = o.get('path')
        if isinstance(path, (list, tuple)) and len(path) >= 2:
            pts = [tp(pt[0], pt[1]) for pt in path if isinstance(pt, (list, tuple)) and len(pt) >= 2]
            for i in range(len(pts) - 1):
                cv.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], COL_OUTLINE, thick=2)
            if len(pts) >= 3:
                cv.line(pts[-1][0], pts[-1][1], pts[0][0], pts[0][1], COL_OUTLINE, thick=2)

    # 10) 图例 + 标题
    legend = [
        (COL_TOP, 'TOP COPPER'),
        (COL_BOT, 'BOTTOM COPPER'),
        (COL_TH_PAD, 'PAD TH'),
        (COL_VIA, 'VIA'),
        (COL_AIR, 'AIRWIRE'),
        (COL_DRC, 'DRC'),
        (COL_LOCKED, 'LOCKED'),
        (COL_SILK, 'DESIGNATOR'),
    ]
    lx, ly = 12, 12
    cv.rect(lx - 4, ly - 4, lx + 196, ly + len(legend) * 16 + 8, (10, 13, 17), fill=True)
    cv.rect(lx - 4, ly - 4, lx + 196, ly + len(legend) * 16 + 8, (60, 70, 80), thick=1)
    for i, (col, name) in enumerate(legend):
        yy = ly + i * 16
        cv.rect(lx + 2, yy + 2, lx + 16, yy + 12, col, fill=True)
        cv.text(lx + 24, yy + 2, name, COL_SILK, scale=1)

    proj = (board.get('project') or {}).get('name') or 'PCB'
    proj_ascii = ''.join(ch if ord(ch) < 128 else ' ' for ch in proj).strip()
    proj_ascii = ' '.join(proj_ascii.split()) or 'PCB'
    title = '%s  %.1f x %.1f mm  C%d P%d T%d V%d DRC%d' % (
        proj_ascii, w_mil * MIL_TO_MM, h_mil * MIL_TO_MM,
        len(comps), len(pads), len(tracks), board.get('viaCount') or len(vias), len(leaves))
    cv.text(222, 14, title, COL_SILK, scale=2)

    cv.save(out_path)
    summary = {
        'ok': True,
        'out': os.path.abspath(out_path),
        'width': W, 'height': H,
        'pxPerMil': round(s, 3),
        'board': {
            'minX': bounds['minX'], 'minY': bounds['minY'],
            'maxX': bounds['maxX'], 'maxY': bounds['maxY'],
            'widthMil': round(w_mil, 1), 'heightMil': round(h_mil, 1),
            'widthMm': round(w_mil * MIL_TO_MM, 1), 'heightMm': round(h_mil * MIL_TO_MM, 1),
        },
        'counts': {
            'components': len(comps), 'pads': len(pads), 'tracks': len(tracks),
            'tracksDrawn': drawn_tracks, 'padsDrawn': drawn_pads,
            'vias': board.get('viaCount') or len(vias), 'viasDrawn': len(vias),
            'nets': len({p.get('net') for p in pads if p.get('net')}),
            'airwires': len(wires), 'drc': len(leaves), 'drcDrawn': len(dpts),
            'locked': sum(1 for c in comps if c.get('primitiveLock')),
        },
        'layers': layers,
        'notes': notes,
    }
    return summary


# ---------------- ASCII 降级 ----------------
def render_ascii(board, cols=48):
    """把板子切成网格，输出区域占用表（无读图能力时的降级感知）。"""
    bounds = board_bounds(board)
    if not bounds:
        return '（没有板框/器件，无法生成区域表）'
    w_mil = max(1.0, bounds['maxX'] - bounds['minX'])
    h_mil = max(1.0, bounds['maxY'] - bounds['minY'])
    rows = max(8, int(round(cols * (h_mil / w_mil) * 0.5)))
    cw = w_mil / cols
    ch = h_mil / rows

    comps = board.get('components') or []
    pads = board.get('pads') or []
    tracks = board.get('tracks') or []
    leaves = flatten_drc(board.get('drc'))
    dpts, _ = drc_points(leaves, bounds)

    grid = [[{'des': [], 'copper': 0, 'drc': 0} for _ in range(cols)] for _ in range(rows)]

    def cell(x, y):
        ci = int((x - bounds['minX']) / cw)
        ri = int((y - bounds['minY']) / ch)
        return min(cols - 1, max(0, ci)), min(rows - 1, max(0, ri))

    for c in comps:
        ci, ri = cell(c.get('x', 0), c.get('y', 0))
        grid[ri][ci]['des'].append(c.get('designator') or '?')
    for p in pads:
        ci, ri = cell(p.get('x', 0), p.get('y', 0))
        grid[ri][ci]['copper'] += 1
    for t in tracks:
        x1, y1 = t.get('x1', t.get('startX')), t.get('y1', t.get('startY'))
        x2, y2 = t.get('x2', t.get('endX')), t.get('y2', t.get('endY'))
        if None in (x1, y1, x2, y2):
            continue
        steps = max(1, int(max(abs(x2 - x1), abs(y2 - y1)) / max(cw, ch) * 2))
        for i in range(steps + 1):
            ci, ri = cell(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps)
            grid[ri][ci]['copper'] += 1
    for pt in dpts:
        ci, ri = cell(pt['x'], pt['y'])
        grid[ri][ci]['drc'] += 1

    lines = []
    lines.append('+%s+' % ('-' * (cols * 4)))
    for ri in range(rows - 1, -1, -1):  # 上北下南：y 大在上
        row_txt = ''
        for ci in range(cols):
            g = grid[ri][ci]
            if g['drc']:
                row_txt += ' !  '
            elif g['des']:
                row_txt += ('%-4s' % ','.join(g['des'])[:3])
            elif g['copper']:
                row_txt += ' ## '
            else:
                row_txt += ' .. '
        lines.append('|' + row_txt + '|')
    lines.append('+%s+' % ('-' * (cols * 4)))
    lines.append('图例: 位号=器件中心 | ##=有铜(焊盘/走线) | !=DRC | ..=空')
    lines.append('板框 %.1f x %.1f mm | 器件%d 焊盘%d 走线%d 过孔%s 网络%d DRC%d' % (
        w_mil * MIL_TO_MM, h_mil * MIL_TO_MM, len(comps), len(pads), len(tracks),
        board.get('viaCount') or len(board.get('vias') or []),
        len({p.get('net') for p in pads if p.get('net')}), len(leaves)))
    # 器件清单（按区域从左上到右下排序，方便对照）
    ordered = sorted(comps, key=lambda c: (-c.get('y', 0), c.get('x', 0)))
    lines.append('器件: ' + ' '.join(
        '%s(%.0f,%.0f)' % (c.get('designator'), c.get('x', 0), c.get('y', 0)) for c in ordered))
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser(description='把 board.json 渲染成带标注的 PCB 图（纯标准库）')
    ap.add_argument('snapshot', help='board-snapshot.js 导出的 board.json')
    ap.add_argument('--out', '-o', help='输出 PNG 路径（默认 <snapshot>-render.png）')
    ap.add_argument('--width', type=int, default=1400, help='输出图像宽度像素（默认 1400）')
    ap.add_argument('--layers', choices=['both', 'top', 'bottom'], default='both')
    ap.add_argument('--no-labels', action='store_true', help='不画位号')
    ap.add_argument('--no-airwires', action='store_true', help='不画飞线')
    ap.add_argument('--no-drc', action='store_true', help='不画 DRC 标记')
    ap.add_argument('--net-labels', action='store_true', help='在网络重心标网络名')
    ap.add_argument('--ascii', action='store_true', help='输出 ASCII 区域占用表（降级模式）')
    ap.add_argument('--ascii-cols', type=int, default=48)
    ap.add_argument('--json', action='store_true', help='只输出 JSON 摘要')
    args = ap.parse_args()

    try:
        with open(args.snapshot, 'r', encoding='utf-8') as f:
            board = json.load(f)
    except Exception as e:
        print('读取快照失败: %s' % e, file=sys.stderr)
        return 2
    if isinstance(board, dict) and 'value' in board and 'components' not in board:
        board = board['value']  # 兼容 invoke 返回信封

    out_path = args.out or (os.path.splitext(args.snapshot)[0] + '-render.png')
    summary = render_png(board, out_path, target_w=args.width, layers=args.layers,
                         labels=not args.no_labels, airwires=not args.no_airwires,
                         drc=not args.no_drc, net_labels=args.net_labels)
    ascii_txt = render_ascii(board, cols=args.ascii_cols) if args.ascii else None
    if ascii_txt:
        summary['ascii'] = ascii_txt

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        if ascii_txt:
            print(ascii_txt)
            print()
        c = summary['counts']
        print('已输出: %s  (%dx%d px, %.2f px/mil)' % (summary['out'], summary['width'], summary['height'], summary['pxPerMil']))
        print('器件%d 焊盘%d 走线%d 过孔%d 飞线%d DRC%d 锁定%d' % (
            c['components'], c['pads'], c['tracksDrawn'], c['vias'], c['airwires'], c['drc'], c['locked']))
        for n in summary['notes']:
            print('提示: ' + n)
    return 0


if __name__ == '__main__':
    sys.exit(main())
