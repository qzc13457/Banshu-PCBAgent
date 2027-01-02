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
  python render-board.py board.json --diff old_board.json --out diff.png

标注约定：
  顶层铜（走线/焊盘）红、底层蓝、通孔焊盘黄、过孔橙、飞线绿、DRC 红叉、锁定件青框、位号白字。
  连接器开口箭头：绿=朝外、红=朝内、黄=排针/端子（复用 check-interfaces.py 的开口向量与关键词）。
  极性件：二极管/LED 标 +（阳极）/ -（阴极），电解电容标 + / -。
  位号碰撞：位号文字与其它位号或焊盘重叠时画红框（labelCollisions）；--diff 输出两版差异叠加图。
"""
import argparse
import collections
import importlib.util
import json
import math
import os
import struct
import sys
import zlib

MIL_TO_MM = 0.0254
MM_TO_MIL = 1.0 / MIL_TO_MM
HERE = os.path.dirname(os.path.abspath(__file__))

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
COL_CONN_OUT = (70, 220, 120)
COL_CONN_IN = (255, 80, 80)
COL_CONN_HDR = (250, 210, 80)
COL_POL = (255, 220, 90)
COL_DIFF_ADD = (80, 235, 140)
COL_DIFF_DEL = (255, 90, 90)
COL_DIFF_MOV = (255, 210, 64)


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
            ys += [poly[2], poly[2] + poly[4]]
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


# ---------------- 视觉语义分析（连接器/极性/位号碰撞/版本 diff） ----------------
def _load_iface():
    """动态加载同目录 check-interfaces.py，复用其连接器关键词与开口向量判定。"""
    try:
        p = os.path.join(HERE, 'check-interfaces.py')
        spec = importlib.util.spec_from_file_location('check_interfaces_lib', p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


IFACE = _load_iface()


def opening_vector(rotation_deg):
    """封装局部 -Y 为开口方向，按 rotation 逆时针旋转。优先用 check-interfaces 的实现。"""
    if IFACE is not None:
        return IFACE.opening_vector(rotation_deg)
    th = math.radians(rotation_deg or 0.0)
    return math.sin(th), -math.cos(th)


def connector_rules():
    if IFACE is not None:
        try:
            return IFACE.load_connector_rules(None)
        except Exception:
            return None
    return None


def classify_connector(comp, rules):
    if IFACE is not None and rules is not None:
        try:
            return IFACE.classify_connector(comp, rules)
        except Exception:
            pass
    des = (comp.get('designator') or '').upper()
    if des.startswith(('J', 'CN', 'CON', 'USB', 'DC')):
        return 'header'
    return None


def comp_pad_bbox(comp, pads_by_des):
    """器件焊盘包围盒 (x1,x2,y1,y2)，与渲染步骤 6 的外框口径一致。"""
    ps = pads_by_des.get(comp.get('designator')) or []
    xs, ys = [], []
    for p in ps:
        x, y = p.get('x', 0), p.get('y', 0)
        w = p.get('w') or 28.0
        h = p.get('h') or 34.0
        xs += [x - w / 2, x + w / 2]
        ys += [y - h / 2, y + h / 2]
    if xs:
        return min(xs), max(xs), min(ys), max(ys)
    cx, cy = comp.get('x', 0), comp.get('y', 0)
    return cx - 25, cx + 25, cy - 25, cy + 25


def dist_along_ray(cx, cy, bounds, vx, vy):
    """从中心沿 (vx,vy) 到板框边界的距离（mil）。"""
    best = None
    if abs(vx) > 1e-9:
        t = ((bounds['maxX'] - cx) if vx > 0 else (cx - bounds['minX'])) / abs(vx)
        best = t if best is None else min(best, t)
    if abs(vy) > 1e-9:
        t = ((bounds['maxY'] - cy) if vy > 0 else (cy - bounds['minY'])) / abs(vy)
        best = t if best is None else min(best, t)
    if best is None:
        return 0.0
    return max(0.0, float(best))


def analyze_connectors(comps, pads, bounds, rules=None):
    """识别连接器并判断开口朝向：edge 板边连接器 outward/inward；header 排针 header-outward/header-inward。"""
    R = rules if rules is not None else connector_rules()
    if not isinstance(R, dict):
        R = {
            'edge_keywords': ['USB', 'TYPE-C', 'TYPEC', 'HDMI', 'RJ45', 'DC-JACK', 'DCJACK',
                              'FPC', 'FFC', 'SD-CARD', 'MICRO-USB', 'MICROUSB', 'LIGHTNING'],
            'header_keywords': ['HDR', 'HEADER', 'XH2.54', 'PH2.0', 'ZH1.5', 'JST', 'WAFER',
                                'TERMINAL', 'SCREW', 'PIN-H'],
        }
    clearance = R.get('mating_clearance_mil') or 12.0 * MM_TO_MIL
    pads_by_des = {}
    for p in pads:
        pads_by_des.setdefault(p.get('designator'), []).append(p)
    out = []
    for c in comps:
        kind = classify_connector(c, R)
        if kind is None:
            continue
        cx, cy = c.get('x', 0.0), c.get('y', 0.0)
        rot = c.get('rotation', 0.0) or 0.0
        vx, vy = opening_vector(rot)
        d = dist_along_ray(cx, cy, bounds, vx, vy) if bounds else 0.0
        front = None
        if pads_by_des.get(c.get('designator')):
            x1, x2, y1, y2 = comp_pad_bbox(c, pads_by_des)
            front = max((x - cx) * vx + (y - cy) * vy for x in (x1, x2) for y in (y1, y2))
        if kind == 'edge':
            status = 'outward' if d <= clearance else 'inward'
        else:
            status = 'header-outward' if d <= clearance else 'header-inward'
        out.append({
            'designator': c.get('designator'),
            'footprint': c.get('footprint'),
            'kind': kind,
            'rotation': rot,
            'x': cx, 'y': cy,
            'opening': [round(vx, 3), round(vy, 3)],
            'openingDistanceMil': round(d, 1),
            'frontExtentMil': round(front, 1) if front is not None else None,
            'status': status,
        })
    return out


_DIODE_KEYS = ('LED', 'DIODE', 'SOD', 'DO-', 'SMA', 'SMB', 'SMC', 'TVS', 'SCHOTTKY', '1N4', '1N5')
_ELEC_KEYS = ('CAP-POL', 'CAP_POL', 'CAP-ELEC', 'CAP_ELEC', 'ELECTROLYTIC', 'TANT',
              'ALUM', 'POLAR', 'ECAP', 'CPOL', 'CAP-P')


def analyze_polarity(comps, pads):
    """识别极性件并给出阳极/阴极焊盘坐标（mil）：二极管/LED(+,-)、电解电容(+,-)。"""
    pads_by_des = {}
    for p in pads:
        pads_by_des.setdefault(p.get('designator'), []).append(p)

    def pnum(p):
        return str(p.get('padNumber') or p.get('name') or p.get('padName') or '').upper()

    out = []
    for c in comps:
        des = (c.get('designator') or '').upper()
        fp = (c.get('footprint') or '').upper()
        text = des + ' ' + fp
        ps = pads_by_des.get(c.get('designator')) or []
        if not ps:
            continue
        kind = None
        if any(k in text for k in _DIODE_KEYS) or des.startswith(('ZD', 'TVS', 'DS')):
            kind = 'diode'
        elif any(k in text for k in _ELEC_KEYS):
            kind = 'electrolytic'
        if not kind:
            continue
        if kind == 'diode':
            pos = next((p for p in ps if pnum(p) in ('2', 'A', 'ANODE')), None)
            neg = next((p for p in ps if pnum(p) in ('1', 'K', 'C', 'CATHODE')), None)
        else:
            pos = next((p for p in ps if pnum(p) in ('1', '+', 'POS', 'P')), None)
            neg = next((p for p in ps if pnum(p) in ('2', '-', 'NEG', 'N')), None)
        if pos is None and neg is None:
            pos, neg = ps[0], (ps[1] if len(ps) > 1 else None)
        out.append({
            'designator': c.get('designator'),
            'kind': kind,
            'positive': [round(pos['x'], 1), round(pos['y'], 1)] if pos else None,
            'negative': [round(neg['x'], 1), round(neg['y'], 1)] if neg else None,
        })
    return out


def _rect_overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def label_rects(comps, tp, scale=2):
    """位号文字包围盒（像素坐标），与步骤 6 的绘制位置一致。"""
    out = []
    for c in comps:
        des = c.get('designator')
        if not des:
            continue
        cx, cy = tp(c.get('x', 0), c.get('y', 0))
        x0 = cx - 3 * 6
        y0 = cy - 4 * 2
        out.append({
            'designator': des,
            'rect': [x0, y0, x0 + len(str(des)) * 6 * scale, y0 + 7 * scale],
        })
    return out


def find_label_collisions(comps, pads, tp, layers='both', scale=2):
    """检查位号文字之间、位号与其它器件焊盘之间的重叠，返回碰撞列表与碰撞位号集合。"""
    rects = label_rects(comps, tp, scale=scale)
    hits = collections.OrderedDict()
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            if _rect_overlap(rects[i]['rect'], rects[j]['rect']):
                a, b = rects[i]['designator'], rects[j]['designator']
                hits.setdefault(a, []).append('label:' + b)
                hits.setdefault(b, []).append('label:' + a)
    pad_rects = []
    for p in pads:
        kind = layer_kind(p.get('layer'))
        if layers != 'both' and kind not in (layers, 'multi'):
            continue
        w = p.get('w') or 28.0
        h = p.get('h') or 34.0
        x, y = p.get('x', 0), p.get('y', 0)
        px0, py0 = tp(x - w / 2, y + h / 2)
        px1, py1 = tp(x + w / 2, y - h / 2)
        pad_rects.append((p.get('designator'), [min(px0, px1), min(py0, py1), max(px0, px1), max(py0, py1)]))
    for r in rects:
        for des, pr in pad_rects:
            if des == r['designator']:
                continue
            if _rect_overlap(r['rect'], pr):
                tag = 'pad:' + str(des)
                if tag not in hits.setdefault(r['designator'], []):
                    hits[r['designator']].append(tag)
    collisions = [{'designator': k, 'with': v, 'rect': [round(x, 1) for x in
                  next(r['rect'] for r in rects if r['designator'] == k)]} for k, v in hits.items()]
    return collisions, set(hits.keys())


def _track_key(t):
    x1, y1 = t.get('x1', t.get('startX')), t.get('y1', t.get('startY'))
    x2, y2 = t.get('x2', t.get('endX')), t.get('y2', t.get('endY'))
    if None in (x1, y1, x2, y2):
        return None
    a = (int(round(x1)), int(round(y1)))
    b = (int(round(x2)), int(round(y2)))
    if b < a:
        a, b = b, a
    return (layer_kind(t.get('layer')), int(round(t.get('width') or 0)), a, b)


def _key_track_obj(key, sample):
    return {
        'net': (sample or {}).get('net'),
        'layer': key[0], 'width': key[1],
        'x1': key[2][0], 'y1': key[2][1], 'x2': key[3][0], 'y2': key[3][1],
    }


def diff_boards(old, new, comp_tol=1.0, rot_tol=0.5):
    """对比两版 board.json：移动/增删器件、增删走线/过孔、DRC 变化。"""
    oc = {c.get('designator'): c for c in old.get('components') or [] if c.get('designator')}
    nc = {c.get('designator'): c for c in new.get('components') or [] if c.get('designator')}
    moved, added_c, removed_c = [], [], []
    for des in sorted(set(oc) & set(nc)):
        a, b = oc[des], nc[des]
        dx = b.get('x', 0) - a.get('x', 0)
        dy = b.get('y', 0) - a.get('y', 0)
        dr = (b.get('rotation') or 0) - (a.get('rotation') or 0)
        if abs(dx) > comp_tol or abs(dy) > comp_tol or abs(dr) > rot_tol:
            moved.append({
                'designator': des,
                'from': {'x': round(a.get('x', 0), 1), 'y': round(a.get('y', 0), 1),
                         'rotation': a.get('rotation', 0)},
                'to': {'x': round(b.get('x', 0), 1), 'y': round(b.get('y', 0), 1),
                       'rotation': b.get('rotation', 0)},
                'dx': round(dx, 1), 'dy': round(dy, 1), 'dRotation': round(dr, 1),
            })
    for des in sorted(set(nc) - set(oc)):
        added_c.append({'designator': des, 'x': round(nc[des].get('x', 0), 1), 'y': round(nc[des].get('y', 0), 1)})
    for des in sorted(set(oc) - set(nc)):
        removed_c.append({'designator': des, 'x': round(oc[des].get('x', 0), 1), 'y': round(oc[des].get('y', 0), 1)})

    def track_counters(board):
        cnt, sample = collections.Counter(), {}
        for t in board.get('tracks') or []:
            k = _track_key(t)
            if k:
                cnt[k] += 1
                sample.setdefault(k, t)
        return cnt, sample

    old_t, old_ts = track_counters(old)
    new_t, new_ts = track_counters(new)
    added_tracks = [_key_track_obj(k, new_ts.get(k)) for k, n in (new_t - old_t).items() for _ in range(n)]
    removed_tracks = [_key_track_obj(k, old_ts.get(k)) for k, n in (old_t - new_t).items() for _ in range(n)]

    def via_keys(board):
        c = collections.Counter()
        for v in board.get('vias') or []:
            if v.get('x') is None or v.get('y') is None:
                continue
            c[(int(round(v['x'])), int(round(v['y'])), int(round(v.get('d') or 0)))] += 1
        return c

    old_v, new_v = via_keys(old), via_keys(new)
    added_vias = [{'x': k[0], 'y': k[1], 'd': k[2], 'count': n} for k, n in (new_v - old_v).items()]
    removed_vias = [{'x': k[0], 'y': k[1], 'd': k[2], 'count': n} for k, n in (old_v - new_v).items()]

    old_drc = flatten_drc(old.get('drc'))
    new_drc = flatten_drc(new.get('drc'))

    def by_type(leaves):
        c = collections.Counter()
        for lf in leaves:
            c[lf.get('errorObjType') or lf.get('errorType') or 'DRC'] += 1
        return dict(c)

    identical = (not moved and not added_c and not removed_c and not added_tracks
                 and not removed_tracks and not added_vias and not removed_vias
                 and len(old_drc) == len(new_drc))
    return {
        'identical': identical,
        'moved': moved,
        'addedComponents': added_c,
        'removedComponents': removed_c,
        'addedTracks': added_tracks,
        'removedTracks': removed_tracks,
        'addedVias': added_vias,
        'removedVias': removed_vias,
        'summary': {
            'moved': len(moved), 'addedComponents': len(added_c), 'removedComponents': len(removed_c),
            'addedTracks': len(added_tracks), 'removedTracks': len(removed_tracks),
            'addedVias': len(added_vias), 'removedVias': len(removed_vias),
        },
        'drc': {
            'before': len(old_drc), 'after': len(new_drc),
            'delta': len(new_drc) - len(old_drc),
            'byTypeBefore': by_type(old_drc), 'byTypeAfter': by_type(new_drc),
        },
    }


# ---------------- 渲染 ----------------
def render_png(board, out_path, target_w=1400, layers='both', labels=True,
               airwires=True, drc=True, net_labels=False,
               connectors=True, polarity=True, label_check=True,
               diff_info=None, old_board=None):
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
            x0, y0 = tp(poly[1], poly[2] + poly[4])
            x1, y1 = tp(poly[1] + poly[3], poly[2])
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

    # 6b) 连接器开口箭头（绿=朝外、红=朝内、黄=排针/端子）
    conn_items = analyze_connectors(comps, pads, bounds) if connectors else []
    for it in conn_items:
        cx, cy = tp(it['x'], it['y'])
        vx, vy = it['opening']
        sx, sy = vx, -vy  # 屏幕坐标系 y 向下
        start = (it.get('frontExtentMil') or 0.0) * s + 5.0
        length = 24.0
        p0 = (cx + sx * start, cy + sy * start)
        p1 = (cx + sx * (start + length), cy + sy * (start + length))
        if it['status'] in ('outward', 'header-outward'):
            col = COL_CONN_OUT
        elif it['status'] == 'inward':
            col = COL_CONN_IN
        else:
            col = COL_CONN_HDR
        cv.line(p0[0], p0[1], p1[0], p1[1], col, thick=3)
        bx, by = p1[0] - sx * 10, p1[1] - sy * 10
        perp_x, perp_y = -sy, sx
        cv.line(p1[0], p1[1], bx + perp_x * 6, by + perp_y * 6, col, thick=3)
        cv.line(p1[0], p1[1], bx - perp_x * 6, by - perp_y * 6, col, thick=3)
        tag = 'OUT' if it['status'].endswith('outward') else 'IN'
        tx = p1[0] + (4 if sx >= 0 else -22)
        ty = p1[1] + (4 if sy >= 0 else -12)
        cv.text(tx, ty, tag, col, scale=1)

    # 6c) 极性标记（二极管/LED + 电解电容）
    pol_items = analyze_polarity(comps, pads) if polarity else []
    for it in pol_items:
        for key, ch in (('positive', '+'), ('negative', '-')):
            pt = it.get(key)
            if not pt:
                continue
            px, py = tp(pt[0], pt[1])
            cv.rect(px - 7, py - 19, px + 7, py - 1, COL_BG, fill=True)
            cv.text(px - 5, py - 17, ch, COL_POL, scale=2)

    # 6d) 位号碰撞红框
    if labels and label_check:
        col_items, col_des = find_label_collisions(comps, pads, tp, layers=layers)
        for r in label_rects(comps, tp, scale=2):
            if r['designator'] in col_des:
                x0, y0, x1, y1 = r['rect']
                cv.rect(x0 - 2, y0 - 2, x1 + 2, y1 + 2, COL_DRC, thick=1)
    else:
        col_items, col_des = [], set()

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
            p0, p1 = tp(poly[1], poly[2] + poly[4]), tp(poly[1] + poly[3], poly[2])
            cv.rect(p0[0], p0[1], p1[0], p1[1], COL_OUTLINE, thick=2)
        path = o.get('path')
        if isinstance(path, (list, tuple)) and len(path) >= 2:
            pts = [tp(pt[0], pt[1]) for pt in path if isinstance(pt, (list, tuple)) and len(pt) >= 2]
            for i in range(len(pts) - 1):
                cv.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], COL_OUTLINE, thick=2)
            if len(pts) >= 3:
                cv.line(pts[-1][0], pts[-1][1], pts[0][0], pts[0][1], COL_OUTLINE, thick=2)

    # 9b) 两版差异叠加（--diff）：红虚线=删除走线，绿虚线=新增走线，黄虚线框=旧位置→新位置箭头
    if diff_info:
        for t in diff_info.get('removedTracks') or []:
            p0, p1 = tp(t['x1'], t['y1']), tp(t['x2'], t['y2'])
            cv.dashed(p0[0], p0[1], p1[0], p1[1], COL_DIFF_DEL, dash=6, gap=4)
        for t in diff_info.get('addedTracks') or []:
            p0, p1 = tp(t['x1'], t['y1']), tp(t['x2'], t['y2'])
            cv.dashed(p0[0], p0[1], p1[0], p1[1], COL_DIFF_ADD, dash=4, gap=4)
        half = max(8.0, 25.0 * s)

        def dashed_box(cx, cy, h, col):
            cv.dashed(cx - h, cy - h, cx + h, cy - h, col, dash=4, gap=3)
            cv.dashed(cx - h, cy + h, cx + h, cy + h, col, dash=4, gap=3)
            cv.dashed(cx - h, cy - h, cx - h, cy + h, col, dash=4, gap=3)
            cv.dashed(cx + h, cy - h, cx + h, cy + h, col, dash=4, gap=3)

        for m in diff_info.get('moved') or []:
            ox, oy = tp(m['from']['x'], m['from']['y'])
            nx, ny = tp(m['to']['x'], m['to']['y'])
            dashed_box(ox, oy, half, COL_DIFF_MOV)
            cv.line(ox, oy, nx, ny, COL_DIFF_MOV, thick=2)
            cv.circle(nx, ny, 5, COL_DIFF_MOV, thick=2)
            cv.text(ox + half + 3, oy - 6, m['designator'], COL_DIFF_MOV, scale=1)
        for c0 in diff_info.get('removedComponents') or []:
            ox, oy = tp(c0['x'], c0['y'])
            dashed_box(ox, oy, half, COL_DIFF_DEL)
            cv.text(ox - half, oy - half - 10, '-' + str(c0.get('designator')), COL_DIFF_DEL, scale=1)
        for c0 in diff_info.get('addedComponents') or []:
            nx, ny = tp(c0['x'], c0['y'])
            dashed_box(nx, ny, half, COL_DIFF_ADD)
            cv.text(nx - half, ny - half - 10, '+' + str(c0.get('designator')), COL_DIFF_ADD, scale=1)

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
    if conn_items:
        legend.append((COL_CONN_OUT, 'CONN OUT'))
        legend.append((COL_CONN_IN, 'CONN IN'))
    if pol_items:
        legend.append((COL_POL, 'POLARITY +/-'))
    if diff_info:
        legend.append((COL_DIFF_ADD, 'DIFF ADD'))
        legend.append((COL_DIFF_DEL, 'DIFF DEL'))
        legend.append((COL_DIFF_MOV, 'DIFF MOVE'))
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
    if diff_info:
        ds = diff_info.get('summary') or {}
        dd = (diff_info.get('drc') or {}).get('delta', 0)
        diff_banner = 'DIFF  MOV %d  +C %d  -C %d  +T %d  -T %d  DRC %+d' % (
            ds.get('moved', 0), ds.get('addedComponents', 0), ds.get('removedComponents', 0),
            ds.get('addedTracks', 0), ds.get('removedTracks', 0), dd)
        cv.text(222, 38, diff_banner, COL_DIFF_MOV, scale=1)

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
            'connectors': len(conn_items), 'polarity': len(pol_items),
            'labelCollisions': len(col_items),
        },
        'connectors': conn_items,
        'polarityMarks': pol_items,
        'labelCollisions': col_items,
        'diff': diff_info,
        'layers': layers,
        'notes': notes,
    }
    if diff_info:
        notes.append('差异叠加图：红虚线=删除走线，绿虚线=新增走线，黄框=旧位置，黄箭头=新位置')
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
    ap.add_argument('--no-connectors', action='store_true', help='不画连接器开口箭头')
    ap.add_argument('--no-polarity', action='store_true', help='不画极性件 +/- 标记')
    ap.add_argument('--no-label-check', action='store_true', help='不做位号碰撞检测/红框')
    ap.add_argument('--diff', metavar='OLD_JSON', help='与旧版 board.json 对比，输出差异叠加图与 JSON 摘要')
    ap.add_argument('--diff-json', metavar='PATH', help='把 diff 明细写入 JSON 文件')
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

    diff_info = None
    if args.diff:
        try:
            with open(args.diff, 'r', encoding='utf-8') as f:
                old_board = json.load(f)
        except Exception as e:
            print('读取旧版快照失败: %s' % e, file=sys.stderr)
            return 2
        if isinstance(old_board, dict) and 'value' in old_board and 'components' not in old_board:
            old_board = old_board['value']
        diff_info = diff_boards(old_board, board)
        if args.diff_json:
            with open(args.diff_json, 'w', encoding='utf-8') as f:
                json.dump(diff_info, f, ensure_ascii=False, indent=2)

    if args.out:
        out_path = args.out
    elif args.diff:
        out_path = os.path.splitext(args.snapshot)[0] + '-diff.png'
    else:
        out_path = os.path.splitext(args.snapshot)[0] + '-render.png'
    summary = render_png(board, out_path, target_w=args.width, layers=args.layers,
                         labels=not args.no_labels, airwires=not args.no_airwires,
                         drc=not args.no_drc, net_labels=args.net_labels,
                         connectors=not args.no_connectors, polarity=not args.no_polarity,
                         label_check=not args.no_label_check, diff_info=diff_info)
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
        if summary['connectors']:
            print('连接器: ' + ', '.join('%s[%s]' % (x['designator'], x['status']) for x in summary['connectors']))
        if summary['polarityMarks']:
            print('极性件: ' + ', '.join('%s[%s]' % (x['designator'], x['kind']) for x in summary['polarityMarks']))
        if summary['labelCollisions']:
            print('位号碰撞: ' + ', '.join('%s↔%s' % (x['designator'], '/'.join(x['with'])) for x in summary['labelCollisions']))
        if diff_info:
            ds = diff_info['summary']
            print('差异: 移动%d 增件%d 删件%d 增线%d 删线%d 增孔%d 删孔%d DRC %d→%d (%+d)' % (
                ds['moved'], ds['addedComponents'], ds['removedComponents'],
                ds['addedTracks'], ds['removedTracks'], ds['addedVias'], ds['removedVias'],
                diff_info['drc']['before'], diff_info['drc']['after'], diff_info['drc']['delta']))
        for n in summary['notes']:
            print('提示: ' + n)
    return 0


if __name__ == '__main__':
    sys.exit(main())
