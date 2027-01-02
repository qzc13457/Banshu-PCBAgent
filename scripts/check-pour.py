#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check-pour.py —— 铺铜质量检查（读 board.json，纯标准库）：孤岛 / 热焊盘连接不足 / 浮空铺铜。

用法：
  python scripts/check-pour.py board.json                # 文本报告，有问题退出码 1
  python scripts/check-pour.py board.json --json         # JSON 摘要
  python scripts/check-pour.py board.json --pitch 20 --clearance 8 --min-island-cells 4

检查项：
  1) DRC 语义类：抓取 DRC 里 Island/孤岛、Thermal/热焊盘/Starved 类条目（EDA 已报的直接计入）；
  2) 孤岛（栅格连通）：把铺铜矩形按 --pitch 栅格化，其它网络焊盘/走线/过孔按 clearance 膨胀为占用；
     剩余可用格做 4 邻域连通分量；不含任何同网络焊盘/过孔/走线的分量 = 孤岛（面积 ≥ min-island-cells）；
     整块铺铜没有任何同网连接 = 浮空铺铜（单独 warn）；
  3) 热焊盘连接：对落在铺铜区内、同层的同网焊盘，检查其四条边外侧是否有可用铜面；
     ≤1 条边有铜 = 热焊盘/连接不足（0 边=断开，单边=焊接易立碑/载流不足，应加辐条或调整铺铜/间距）。
"""

import argparse
import json
import math
import sys
from collections import deque

# 铺铜区域的默认 layer 归一化
def layer_kind(layer):
    if isinstance(layer, str):
        l = layer.lower()
        if 'bottom' in l or l in ('b', 'bot'):
            return 'bottom'
        if 'top' in l or l in ('t', 'top'):
            return 'top'
        return 'multi'
    if layer == 2:
        return 'bottom'
    if layer == 1:
        return 'top'
    return 'multi'


def pad_rect(p):
    w = p.get('w') or 28.0
    h = p.get('h') or 34.0
    return (p['x'] - w / 2.0, p['y'] - h / 2.0, p['x'] + w / 2.0, p['y'] + h / 2.0, w, h)


def pt_seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 < 1e-9:
        return math.hypot(px - x1, py - y1)
    t = ((px - x1) * dx + (py - y1) * dy) / l2
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def flatten_drc_leaves(drc):
    leaves = []

    def walk(node):
        if isinstance(node, list):
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            if 'violations' in node and isinstance(node['violations'], list):
                for v in node['violations']:
                    if isinstance(v, dict):
                        leaves.append(v)
                return
            if ('errorType' in node or 'errorObjType' in node or 'ruleName' in node) and 'list' not in node:
                leaves.append(node)
                return
            for k, v in node.items():
                if k == 'list' or isinstance(v, (list, dict)):
                    walk(v)

    if drc is None:
        return leaves
    if isinstance(drc, dict) and 'value' in drc:
        drc = drc['value']
    walk(drc)
    return leaves


class Grid:
    """铺铜区栅格：-1=被阻挡，>=0=连通分量编号。"""

    def __init__(self, rect, pitch):
        self.min_x, self.min_y, self.max_x, self.max_y = rect
        self.pitch = pitch
        self.nx = max(1, int(math.ceil((self.max_x - self.min_x) / pitch)))
        self.ny = max(1, int(math.ceil((self.max_y - self.min_y) / pitch)))
        self.blocked = [[False] * self.nx for _ in range(self.ny)]
        self.comp = [[-1] * self.nx for _ in range(self.ny)]

    def cell_center(self, ix, iy):
        return (self.min_x + (ix + 0.5) * self.pitch, self.min_y + (iy + 0.5) * self.pitch)

    def cell_of(self, x, y):
        ix = int((x - self.min_x) / self.pitch)
        iy = int((y - self.min_y) / self.pitch)
        return max(0, min(self.nx - 1, ix)), max(0, min(self.ny - 1, iy))


def analyze_pour(region, pads, tracks, vias, pitch, clearance, min_island_cells):
    """返回该铺铜区的 {islands:[...], starved:[...], components, freeCells, floating, net}。"""
    net = region.get('net') or ''
    lk = layer_kind(region.get('layer'))
    x, y, w, h = float(region.get('x', 0)), float(region.get('y', 0)), float(region.get('w', 0)), float(region.get('h', 0))
    if w <= 0 or h <= 0:
        return {'net': net, 'error': '区域宽高无效（等待真实覆铜几何或 region 未填充）'}
    rect = (x, y, x + w, y + h)
    g = Grid(rect, pitch)

    # 收集障碍
    other_pads = []
    same_pads = []
    for p in pads:
        plk = layer_kind(p.get('layer'))
        if plk not in (lk, 'multi'):
            continue
        r = pad_rect(p)
        if (p.get('net') or '') == net:
            same_pads.append((p, r))
        else:
            other_pads.append(r)
    other_tracks, same_tracks = [], []
    for t in tracks:
        tlk = layer_kind(t.get('layer'))
        if tlk not in (lk, 'multi'):
            continue
        x1, y1 = t.get('x1', t.get('startX')), t.get('y1', t.get('startY'))
        x2, y2 = t.get('x2', t.get('endX')), t.get('y2', t.get('endY'))
        if None in (x1, y1, x2, y2):
            continue
        item = (float(x1), float(y1), float(x2), float(y2), float(t.get('width') or 10))
        if (t.get('net') or '') == net:
            same_tracks.append(item)
        else:
            other_tracks.append(item)
    other_vias, same_vias = [], []
    for v in vias:
        if v.get('x') is None:
            continue
        d = float(v.get('d') or 20)
        item = (float(v['x']), float(v['y']), d)
        if (v.get('net') or '') == net:
            same_vias.append(item)
        else:
            other_vias.append(item)

    # 栅格占用
    for iy in range(g.ny):
        for ix in range(g.nx):
            cx, cy = g.cell_center(ix, iy)
            blocked = False
            for x1, y1, x2, y2, pw, ph in other_pads:
                if x1 - clearance <= cx <= x2 + clearance and y1 - clearance <= cy <= y2 + clearance:
                    blocked = True
                    break
            if not blocked:
                for x1, y1, x2, y2, tw in other_tracks:
                    if pt_seg_dist(cx, cy, x1, y1, x2, y2) <= tw / 2.0 + clearance:
                        blocked = True
                        break
            if not blocked:
                for vx, vy, vd in other_vias:
                    if math.hypot(cx - vx, cy - vy) <= vd / 2.0 + clearance:
                        blocked = True
                        break
            g.blocked[iy][ix] = blocked

    # 连通分量
    comp_sizes = []
    for iy in range(g.ny):
        for ix in range(g.nx):
            if g.blocked[iy][ix] or g.comp[iy][ix] != -1:
                continue
            cid = len(comp_sizes)
            q = deque([(ix, iy)])
            g.comp[iy][ix] = cid
            size = 0
            while q:
                ax, ay = q.popleft()
                size += 1
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    bx, by = ax + dx, ay + dy
                    if 0 <= bx < g.nx and 0 <= by < g.ny and not g.blocked[by][bx] and g.comp[by][bx] == -1:
                        g.comp[by][bx] = cid
                        q.append((bx, by))
            comp_sizes.append(size)

    # 每个分量是否含同网对象
    connected = [False] * len(comp_sizes)

    def mark_rect(x1, y1, x2, y2):
        ix0, iy0 = g.cell_of(x1, y1)
        ix1, iy1 = g.cell_of(x2, y2)
        for iy in range(iy0, iy1 + 1):
            for ix in range(ix0, ix1 + 1):
                c = g.comp[iy][ix]
                if c >= 0:
                    connected[c] = True

    for p, (x1, y1, x2, y2, pw, ph) in same_pads:
        # 同网焊盘所在格（不计阻挡）算连接
        mark_rect(x1 - pitch * 0.5, y1 - pitch * 0.5, x2 + pitch * 0.5, y2 + pitch * 0.5)
    for vx, vy, vd in same_vias:
        r = vd / 2.0 + pitch
        mark_rect(vx - r, vy - r, vx + r, vy + r)
    for x1, y1, x2, y2, tw in same_tracks:
        steps = max(1, int(math.hypot(x2 - x1, y2 - y1) / (pitch / 2.0)))
        for i in range(steps + 1):
            t = i / steps
            cx, cy = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
            r = tw / 2.0 + pitch
            mark_rect(cx - r, cy - r, cx + r, cy + r)

    islands = []
    free_cells = sum(comp_sizes)
    for cid, size in enumerate(comp_sizes):
        if size >= min_island_cells and not connected[cid]:
            # 代表性坐标
            rep = None
            for iy in range(g.ny):
                for ix in range(g.nx):
                    if g.comp[iy][ix] == cid:
                        rep = g.cell_center(ix, iy)
                        break
                if rep:
                    break
            islands.append({'cells': size, 'area_mil2': round(size * pitch * pitch),
                            'at': {'x': round(rep[0], 1), 'y': round(rep[1], 1)}})
    floating = len(comp_sizes) > 0 and not any(connected) and len(islands) > 0

    # 同网焊盘热连接：四条边外侧采样自由格
    starved = []
    for p, (x1, y1, x2, y2, pw, ph) in same_pads:
        # 只检查中心落在铺铜区内（或 bbox 与铺铜区相交）的同层同网焊盘
        if x2 < rect[0] or x1 > rect[2] or y2 < rect[1] or y1 > rect[3]:
            continue
        if layer_kind(p.get('layer')) not in (lk,):
            continue  # 仅铺铜所在层的焊盘才算热焊盘连接
        depth = max(pitch, 2.0)
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        sides = {
            'W': (x1 - depth / 2.0, y1 + ph * 0.2, x1 - depth / 2.0, y2 - ph * 0.2),
            'E': (x2 + depth / 2.0, y1 + ph * 0.2, x2 + depth / 2.0, y2 - ph * 0.2),
            'S': (x1 + pw * 0.2, y1 - depth / 2.0, x2 - pw * 0.2, y1 - depth / 2.0),
            'N': (x1 + pw * 0.2, y2 + depth / 2.0, x2 - pw * 0.2, y2 + depth / 2.0),
        }
        open_sides = []
        for name, (sx1, sy1, sx2, sy2) in sides.items():
            # 在该边中点附近取 3 个采样点
            found = False
            for t in (0.2, 0.5, 0.8):
                sx = sx1 + (sx2 - sx1) * t
                sy = sy1 + (sy2 - sy1) * t
                if sx < rect[0] or sx > rect[2] or sy < rect[1] or sy > rect[3]:
                    continue
                ix, iy = g.cell_of(sx, sy)
                if not g.blocked[iy][ix]:
                    found = True
                    break
            # 边端点（拐角）也算：若边中点采样都在区域外则取不到
            if not found:
                for sx, sy in (((sx1 + sx2) / 2.0, (sy1 + sy2) / 2.0),):
                    if rect[0] <= sx <= rect[2] and rect[1] <= sy <= rect[3]:
                        ix, iy = g.cell_of(sx, sy)
                        if not g.blocked[iy][ix]:
                            found = True
            if found:
                open_sides.append(name)
        if len(open_sides) < 2:
            starved.append({
                'designator': p.get('designator'), 'padNumber': p.get('padNumber'),
                'net': net, 'layer': region.get('layer'),
                'openSides': len(open_sides), 'sides': open_sides,
                'at': {'x': round(mx, 1), 'y': round(my, 1)},
                'severity': 'disconnected' if len(open_sides) == 0 else 'single-spoke',
            })

    return {
        'net': net, 'layer': region.get('layer'), 'rect': {'x': x, 'y': y, 'w': w, 'h': h},
        'grid': {'nx': g.nx, 'ny': g.ny, 'pitch': pitch},
        'components': len(comp_sizes), 'freeCells': free_cells,
        'islands': islands, 'floating': floating, 'starvedPads': starved,
    }


def check_board(board, pitch=20.0, clearance=8.0, min_island_cells=4):
    regions = board.get('regions') or []
    pads = board.get('pads') or []
    tracks = board.get('tracks') or []
    vias = board.get('vias') or []

    pours = []
    issues = []
    warnings = []
    for i, r in enumerate(regions):
        res = analyze_pour(r, pads, tracks, vias, pitch, clearance, min_island_cells)
        res['index'] = i
        pours.append(res)
        if res.get('error'):
            warnings.append('区域 #%d: %s' % (i, res['error']))
        if not res.get('net'):
            warnings.append('区域 #%d 缺少铺铜网络名' % i)
        for isl in res.get('islands', []):
            issues.append({
                'type': 'island', 'pour': i, 'net': res.get('net'),
                'cells': isl['cells'], 'area_mil2': isl['area_mil2'], 'at': isl['at'],
            })
        if res.get('floating'):
            warnings.append('区域 #%d（net=%s）整块铺铜没有任何同网连接（浮空铺铜）' % (i, res.get('net')))
        for pad in res.get('starvedPads', []):
            issues.append({'type': 'thermal', 'pour': i, 'net': res.get('net'), **pad})

    # DRC 语义类
    drc_island, drc_thermal = [], []
    for lf in flatten_drc_leaves(board.get('drc')):
        txt = ' '.join(str(lf.get(k, '') or '') for k in ('errorType', 'errorObjType', 'ruleName')).lower()
        if 'island' in txt or '孤岛' in txt or 'dead copper' in txt:
            drc_island.append({'errorType': lf.get('errorType'), 'errorObjType': lf.get('errorObjType'), 'pos': lf.get('pos')})
        if 'thermal' in txt or '热焊盘' in txt or 'starved' in txt or 'spoke' in txt:
            drc_thermal.append({'errorType': lf.get('errorType'), 'errorObjType': lf.get('errorObjType'), 'pos': lf.get('pos')})

    summary = {
        'ok': len(issues) == 0 and len(drc_island) == 0 and len(drc_thermal) == 0,
        'pourCount': len(regions),
        'pours': pours,
        'issues': issues,
        'drcIsland': drc_island,
        'drcThermal': drc_thermal,
        'counts': {
            'islands': sum(1 for x in issues if x['type'] == 'island'),
            'starvedPads': sum(1 for x in issues if x['type'] == 'thermal'),
            'drcIsland': len(drc_island),
            'drcThermal': len(drc_thermal),
        },
        'warnings': warnings,
        'params': {'pitch': pitch, 'clearance': clearance, 'minIslandCells': min_island_cells},
    }
    return summary


def main():
    ap = argparse.ArgumentParser(description='铺铜检查：孤岛 / 热焊盘连接不足 / 浮空铺铜')
    ap.add_argument('snapshot', help='board-snapshot.js 导出的 board.json')
    ap.add_argument('--pitch', type=float, default=20.0, help='栅格 pitch（mil，默认 20）')
    ap.add_argument('--clearance', type=float, default=8.0, help='其它网络障碍膨胀间距（mil，默认 8）')
    ap.add_argument('--min-island-cells', type=int, default=4, help='判定孤岛的最小格数（默认 4）')
    ap.add_argument('--json', action='store_true', help='只输出 JSON')
    args = ap.parse_args()

    try:
        with open(args.snapshot, 'r', encoding='utf-8') as f:
            board = json.load(f)
    except Exception as e:
        print('读取快照失败: %s' % e, file=sys.stderr)
        return 2
    if isinstance(board, dict) and 'value' in board and 'components' not in board:
        board = board['value']

    res = check_board(board, pitch=args.pitch, clearance=args.clearance, min_island_cells=args.min_island_cells)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if res['pourCount'] == 0:
            print('未发现铺铜区域（regions 为空）：先跑 pour-stitch.js 铺铜并重建覆铜再检查。')
        print('铺铜检查：%s（%d 块铺铜）' % ('通过' if res['ok'] else '有问题', res['pourCount']))
        for p in res['pours']:
            if p.get('error'):
                print('  区域#%d net=%s: %s' % (p['index'], p.get('net'), p['error']))
                continue
            print('  区域#%d net=%s layer=%s 连通分量=%d 可用格=%d 孤岛=%d 热连接不足=%d' % (
                p['index'], p.get('net'), p.get('layer'), p['components'], p['freeCells'],
                len(p.get('islands', [])), len(p.get('starvedPads', []))))
            for isl in p.get('islands', []):
                print('    孤岛: %d 格 (~%d mil²) 位于 (%.0f, %.0f)' % (
                    isl['cells'], isl['area_mil2'], isl['at']['x'], isl['at']['y']))
            for pad in p.get('starvedPads', []):
                print('    热连接不足: %s.%s (%s) 可用铜边=%d %s' % (
                    pad['designator'], pad['padNumber'], pad['net'], pad['openSides'],
                    '断开' if pad['openSides'] == 0 else '单边/辐条不足'))
        for d in res['drcIsland']:
            print('  DRC 孤岛: %s / %s' % (d['errorType'], d['errorObjType']))
        for d in res['drcThermal']:
            print('  DRC 热焊盘: %s / %s' % (d['errorType'], d['errorObjType']))
        for w in res['warnings']:
            print('  警告: ' + w)
        print('修复建议: 孤岛 → 删孤岛铜/缩小铺铜或加同网缝合孔；热连接不足 → 改全连接/加宽辐条/调铺铜间距。')
    return 0 if res['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
