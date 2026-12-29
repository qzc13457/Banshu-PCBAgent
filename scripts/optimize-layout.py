#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""optimize-layout.py —— 基于连接度的布局优化（模拟退火）。

用法：
  python optimize-layout.py board.json --out layout-targets.json [--iters 8000] [--seed 42]

输入：board-snapshot.js 导出的 board.json（components / pads / boardOutline）。
输出：layout-targets.json（moves: designator -> to{x,y} + before/after 指标），
      供 scripts/apply-layout.js 应用回 EDA。

目标函数（越小越好）：
  1) HPWL 总飞线长（各网络焊盘 bbox 半周长之和）
  2) 重叠惩罚（器件焊盘 bbox 相交）
  3) 板边惩罚（bbox 越出板框内缩 edgeMargin）
  4) 去耦惩罚（小器件到其电源网络 IC 焊盘的距离超过 decoupleLimit）

约束：只移动未锁定器件（primitiveLock=false），锁定件为固定锚点；
      坐标网格吸附；保留器件旋转（本版不改 rotation）。
"""

import argparse
import json
import math
import os
import random
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import rules_loader

GND_NAMES = {'GND', 'VSS', 'VEE', 'AGND', 'DGND', 'PGND'}
POWER_KEYS = ('VBUS', 'VCC', 'VDD', 'VIN', 'VOUT', 'BAT', 'PWR', '3V3', '5V', 'VREF', 'VBAT')


def is_gnd_name(n):
    return (n or '').upper() in GND_NAMES


def is_power_name(n):
    u = (n or '').upper()
    if not u or is_gnd_name(u):
        return False
    if any(k in u for k in POWER_KEYS):
        return True
    if u.startswith('+'):
        return True
    return False


def get_board_bounds(snapshot):
    """从 boardOutline 解析板框矩形（兼容 ['R',x,y,w,h,...] 与 path 点数组）。"""
    outlines = snapshot.get('boardOutline', []) or []
    xs, ys = [], []
    for o in outlines:
        poly = o.get('polygon')
        if isinstance(poly, list) and len(poly) >= 5 and poly[0] == 'R':
            x, y, w, h = float(poly[1]), float(poly[2]), float(poly[3]), float(poly[4])
            xs += [x, x + w]
            ys += [y - h, y]
        for pt in (o.get('path') or []):
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                xs.append(float(pt[0]))
                ys.append(float(pt[1]))
    if not xs:
        return None
    return {'minX': min(xs), 'minY': min(ys), 'maxX': max(xs), 'maxY': max(ys)}


def snap(v, g):
    return round(v / g) * g


class LayoutOptimizer:
    def __init__(self, snap_data, grid=5.0, edge_margin=40.0, decouple_limit=78.74,
                 w_hpwl=1.0, w_overlap=30.0, w_edge=20.0, w_decouple=8.0,
                 min_ic_pins=4, max_cap_pins=2, cap_prefixes=None):
        self.grid = float(grid)
        self.edge_margin = float(edge_margin)
        self.decouple_limit = float(decouple_limit)
        self.w_hpwl = w_hpwl
        self.w_overlap = w_overlap
        self.w_edge = w_edge
        self.w_decouple = w_decouple
        self.min_ic_pins = int(min_ic_pins)
        self.max_cap_pins = int(max_cap_pins)
        self.cap_prefixes = tuple(cap_prefixes or ('C', 'CAP'))
        self.bounds = get_board_bounds(snap_data)

        comps = snap_data.get('components', []) or []
        pads = snap_data.get('pads', []) or []
        self.comps = {}
        for c in comps:
            d = c.get('designator')
            if not d:
                continue
            self.comps[d] = {
                'x': float(c.get('x', 0)), 'y': float(c.get('y', 0)),
                'rotation': float(c.get('rotation', 0) or 0),
                'locked': bool(c.get('primitiveLock', False)),
                'footprint': c.get('footprint'),
            }

        self.comp_pads = defaultdict(list)
        self.pads = []
        for p in pads:
            d = p.get('designator')
            if d not in self.comps:
                continue
            cx, cy = self.comps[d]['x'], self.comps[d]['y']
            item = {
                'designator': d,
                'net': p.get('net') or '',
                'dx': float(p.get('x', 0) or 0) - cx,
                'dy': float(p.get('y', 0) or 0) - cy,
                'w': float(p.get('w', 0) or 0),
                'h': float(p.get('h', 0) or 0),
            }
            self.pads.append(item)
            self.comp_pads[d].append(item)

        self.nets = defaultdict(list)
        for i, p in enumerate(self.pads):
            if p['net']:
                self.nets[p['net']].append(i)

        self.comp_nets = defaultdict(set)
        for p in self.pads:
            if p['net']:
                self.comp_nets[p['designator']].add(p['net'])

        self.state = {d: (c['x'], c['y']) for d, c in self.comps.items()}
        self.movable = [d for d, c in self.comps.items() if not c['locked']]

        # 器件连接图（共享网络的器件互为邻居）
        self.neighbors = defaultdict(set)
        for net, ids in self.nets.items():
            des = {self.pads[i]['designator'] for i in ids}
            for a in des:
                for b in des:
                    if a != b:
                        self.neighbors[a].add(b)

        self._init_decouple()

    # ---------- 几何 ----------
    def _bbox(self, des):
        x, y = self.state[des]
        ps = self.comp_pads.get(des) or []
        if not ps:
            return (x, y, x, y)
        minx = miny = float('inf')
        maxx = maxy = float('-inf')
        for p in ps:
            w = p['w'] or 10.0
            h = p['h'] or 10.0
            px = x + p['dx']
            py = y + p['dy']
            minx = min(minx, px - w / 2)
            maxx = max(maxx, px + w / 2)
            miny = min(miny, py - h / 2)
            maxy = max(maxy, py + h / 2)
        return (minx, miny, maxx, maxy)

    def _pair_overlap(self, a, b):
        ax1, ay1, ax2, ay2 = self._bbox(a)
        bx1, by1, bx2, by2 = self._bbox(b)
        ox = min(ax2, bx2) - max(ax1, bx1)
        oy = min(ay2, by2) - max(ay1, by1)
        if ox > 0 and oy > 0:
            return ox + oy
        return 0.0

    def _net_hpwl(self, net):
        ids = self.nets.get(net) or []
        if len(ids) < 2:
            return 0.0
        xs, ys = [], []
        for i in ids:
            p = self.pads[i]
            x, y = self.state[p['designator']]
            xs.append(x + p['dx'])
            ys.append(y + p['dy'])
        return (max(xs) - min(xs)) + (max(ys) - min(ys))

    def total_hpwl(self):
        return sum(self._net_hpwl(n) for n in self.nets)

    # ---------- 惩罚项 ----------
    def _comp_overlap_pen(self, des):
        pen = 0.0
        for d2 in self.comps:
            if d2 == des:
                continue
            pen += self._pair_overlap(des, d2)
        return pen

    def _comp_edge_pen(self, des):
        if not self.bounds:
            return 0.0
        x1, y1, x2, y2 = self._bbox(des)
        m = self.edge_margin
        pen = 0.0
        if x1 < self.bounds['minX'] + m:
            pen += (self.bounds['minX'] + m) - x1
        if x2 > self.bounds['maxX'] - m:
            pen += x2 - (self.bounds['maxX'] - m)
        if y1 < self.bounds['minY'] + m:
            pen += (self.bounds['minY'] + m) - y1
        if y2 > self.bounds['maxY'] - m:
            pen += y2 - (self.bounds['maxY'] - m)
        return pen

    def _is_cap_footprint(self, d):
        """按封装名判断是否电容（C0603 / CAP...）；无封装信息时保留原启发式。"""
        fp = (self.comps[d].get('footprint') or '').upper()
        if not fp:
            return True
        return any(fp.startswith(str(px).upper()) or str(px).upper() in fp for px in self.cap_prefixes)

    def _init_decouple(self):
        """识别去耦电容：电容封装、≤2 引脚、连 GND + 电源网络，且该电源网络上有 IC（引脚≥4）。"""
        self.decouple_info = {}
        for d, ps in self.comp_pads.items():
            if len(ps) > self.max_cap_pins:
                continue
            if not self._is_cap_footprint(d):
                continue
            nets = {p['net'] for p in ps if p['net']}
            if not any(is_gnd_name(n) for n in nets):
                continue
            pwr = [n for n in nets if not is_gnd_name(n) and is_power_name(n)]
            if not pwr:
                continue
            for pn in pwr:
                ids = self.nets.get(pn) or []
                ic_ids = [i for i in ids
                          if self.pads[i]['designator'] != d
                          and len(self.comp_pads.get(self.pads[i]['designator'], [])) >= self.min_ic_pins]
                if not ic_ids:
                    continue
                cap_ids = [i for i in ids if self.pads[i]['designator'] == d]
                self.decouple_info[d] = {'net': pn, 'cap_ids': cap_ids, 'ic_ids': ic_ids}
                break
        self.decouple_anchor_map = defaultdict(set)
        for cap, info in self.decouple_info.items():
            for ii in info['ic_ids']:
                self.decouple_anchor_map[self.pads[ii]['designator']].add(cap)

    def _decouple_pen_for(self, cap):
        info = self.decouple_info.get(cap)
        if not info:
            return 0.0
        best = float('inf')
        for ci in info['cap_ids']:
            cp = self.pads[ci]
            cx = self.state[cap][0] + cp['dx']
            cy = self.state[cap][1] + cp['dy']
            for ii in info['ic_ids']:
                ip = self.pads[ii]
                ix = self.state[ip['designator']][0] + ip['dx']
                iy = self.state[ip['designator']][1] + ip['dy']
                dist = math.hypot(cx - ix, cy - iy)
                if dist < best:
                    best = dist
        if best == float('inf'):
            return 0.0
        return max(0.0, best - self.decouple_limit)

    def _comp_decouple_pen(self, des):
        pen = 0.0
        if des in self.decouple_info:
            pen += self._decouple_pen_for(des)
        for cap in self.decouple_anchor_map.get(des, ()):
            if cap != des:
                pen += self._decouple_pen_for(cap)
        return pen

    # ---------- 总成本与增量 ----------
    def total_cost(self):
        des_list = list(self.comps)
        ov = 0.0
        for i in range(len(des_list)):
            for j in range(i + 1, len(des_list)):
                ov += self._pair_overlap(des_list[i], des_list[j])
        edge = sum(self._comp_edge_pen(d) for d in des_list)
        dec = sum(self._decouple_pen_for(c) for c in self.decouple_info)
        return (self.total_hpwl() * self.w_hpwl + ov * self.w_overlap +
                edge * self.w_edge + dec * self.w_decouple)

    def delta_cost(self, des, nx, ny):
        old = self.state[des]
        old_hpwl = sum(self._net_hpwl(n) for n in self.comp_nets.get(des, ()))
        old_ov = self._comp_overlap_pen(des)
        old_edge = self._comp_edge_pen(des)
        old_dec = self._comp_decouple_pen(des)
        self.state[des] = (nx, ny)
        new_hpwl = sum(self._net_hpwl(n) for n in self.comp_nets.get(des, ()))
        new_ov = self._comp_overlap_pen(des)
        new_edge = self._comp_edge_pen(des)
        new_dec = self._comp_decouple_pen(des)
        self.state[des] = old
        return ((new_hpwl - old_hpwl) * self.w_hpwl +
                (new_ov - old_ov) * self.w_overlap +
                (new_edge - old_edge) * self.w_edge +
                (new_dec - old_dec) * self.w_decouple)

    # ---------- 退火 ----------
    def optimize(self, iters=8000, seed=42):
        rng = random.Random(seed)
        if not self.movable:
            raise SystemExit('没有可移动的器件（全部已锁定 primitiveLock=true）')
        cur_cost = self.total_cost()
        best_cost = cur_cost
        best_state = dict(self.state)
        T0 = max(50.0, cur_cost * 0.02)
        T_end = 0.5
        g = self.grid

        for it in range(iters):
            frac = it / max(1, iters - 1)
            T = T0 * ((T_end / T0) ** frac)
            step = max(g, 200.0 * ((5.0 / 200.0) ** frac))
            des = rng.choice(self.movable)
            x, y = self.state[des]

            if rng.random() < 0.2:
                # 引导移动：往共享网络的邻居质心方向挪
                nb = [d for d in self.neighbors.get(des, ()) if d in self.state]
                if not nb:
                    continue
                tx = sum(self.state[d][0] for d in nb) / len(nb)
                ty = sum(self.state[d][1] for d in nb) / len(nb)
                nx = snap(tx + rng.uniform(-60, 60), g)
                ny = snap(ty + rng.uniform(-60, 60), g)
            else:
                nx = snap(x + rng.uniform(-step, step), g)
                ny = snap(y + rng.uniform(-step, step), g)

            if (nx, ny) == (x, y):
                continue
            dc = self.delta_cost(des, nx, ny)
            if dc <= 0 or rng.random() < math.exp(-dc / max(T, 1e-9)):
                self.state[des] = (nx, ny)
                cur_cost += dc
                if cur_cost < best_cost:
                    best_cost = cur_cost
                    best_state = dict(self.state)

        self.state = best_state
        return best_cost

    # ---------- 指标与输出 ----------
    def count_overlaps(self):
        des_list = list(self.comps)
        n = 0
        for i in range(len(des_list)):
            for j in range(i + 1, len(des_list)):
                if self._pair_overlap(des_list[i], des_list[j]) > 0:
                    n += 1
        return n

    def count_edge_violations(self):
        return sum(1 for d in self.comps if self._comp_edge_pen(d) > 1e-6)

    def count_decouple_violations(self):
        return sum(1 for c in self.decouple_info if self._decouple_pen_for(c) > 1e-6)

    def metrics(self):
        return {
            'hpwl': round(self.total_hpwl(), 1),
            'overlaps': self.count_overlaps(),
            'edgeViolations': self.count_edge_violations(),
            'decoupleViolations': self.count_decouple_violations(),
            'decoupleCaps': sorted(self.decouple_info.keys()),
            'cost': round(self.total_cost(), 1),
        }

    def moves(self):
        out = []
        for d in self.movable:
            x0, y0 = self.comps[d]['x'], self.comps[d]['y']
            x1, y1 = self.state[d]
            if abs(x1 - x0) > 1e-6 or abs(y1 - y0) > 1e-6:
                out.append({
                    'designator': d,
                    'from': {'x': round(x0, 2), 'y': round(y0, 2)},
                    'to': {'x': round(x1, 2), 'y': round(y1, 2)},
                })
        return out


def main():
    ap = argparse.ArgumentParser(description='基于连接度的布局优化（模拟退火）')
    ap.add_argument('board', help='board-snapshot.js 导出的 board.json')
    ap.add_argument('--out', default='layout-targets.json', help='输出坐标 JSON（供 apply-layout.js）')
    ap.add_argument('--rules', default=None, help='布局规则 yaml（默认 rules/layout.yaml）')
    ap.add_argument('--iters', type=int, default=None, help='退火迭代次数（默认取 rules/layout.yaml）')
    ap.add_argument('--seed', type=int, default=None, help='随机种子（默认取 rules/layout.yaml）')
    ap.add_argument('--grid', type=float, default=None, help='网格吸附（mil，默认取 rules/layout.yaml）')
    ap.add_argument('--edge-margin', type=float, default=None, help='距板边最小距离（mil，默认取 rules/layout.yaml）')
    ap.add_argument('--decouple-limit', type=float, default=None, help='去耦距离上限（mil，默认取 rules/layout.yaml）')
    args = ap.parse_args()

    # 规则优先：CLI 显式参数 > rules/layout.yaml > 内置兜底
    try:
        rules = rules_loader.load_rules(args.rules or 'layout.yaml')
    except Exception:
        rules = {}
    g = lambda path, default: rules_loader.get_path(rules, path, default)
    iters = args.iters if args.iters is not None else g('optimizer.anneal.iters', 8000)
    seed = args.seed if args.seed is not None else g('optimizer.anneal.seed', 42)
    grid = args.grid if args.grid is not None else g('constraints.grid_mil', 5.0)
    edge_margin = args.edge_margin if args.edge_margin is not None else g('constraints.edge_margin_mil', 40.0)
    decouple_limit = (args.decouple_limit if args.decouple_limit is not None
                      else g('constraints.decouple_limit_mil', 78.74))
    w_hpwl = g('optimizer.weights.hpwl', 1.0)
    w_overlap = g('optimizer.weights.overlap', 30.0)
    w_edge = g('optimizer.weights.edge', 20.0)
    w_decouple = g('optimizer.weights.decouple', 8.0)
    min_ic_pins = g('constraints.min_ic_pins', 4)
    max_cap_pins = g('constraints.max_cap_pins', 2)
    cap_prefixes = g('constraints.cap_footprint_prefixes', ['C', 'CAP'])

    with open(args.board, 'r', encoding='utf-8') as f:
        snap_data = json.load(f)

    opt = LayoutOptimizer(snap_data, grid=grid,
                          edge_margin=edge_margin,
                          decouple_limit=decouple_limit,
                          w_hpwl=w_hpwl, w_overlap=w_overlap,
                          w_edge=w_edge, w_decouple=w_decouple,
                          min_ic_pins=min_ic_pins, max_cap_pins=max_cap_pins,
                          cap_prefixes=cap_prefixes)
    if not opt.movable:
        print('没有可移动的器件（全部锁定）', file=sys.stderr)
        return 1
    before = opt.metrics()
    best = opt.optimize(iters, seed)
    after = opt.metrics()
    moves = opt.moves()

    result = {
        'board': (snap_data.get('project') or {}).get('name') or args.board,
        'generatedBy': 'optimize-layout.py',
        'grid': grid,
        'iterations': iters,
        'seed': seed,
        'rules': {'weights': {'hpwl': w_hpwl, 'overlap': w_overlap, 'edge': w_edge, 'decouple': w_decouple},
                  'edge_margin_mil': edge_margin, 'decouple_limit_mil': decouple_limit},
        'moves': moves,
        'metrics': {'before': before, 'after': after},
        'note': 'apply with scripts/apply-layout.js (CONFIG.targetsFile = this file), then board-snapshot + score-board',
    }
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print('布局优化完成')
    print('  器件: 共 %d，可移动 %d，锁定 %d' % (len(opt.comps), len(opt.movable), len(opt.comps) - len(opt.movable)))
    print('  HPWL: %.0f -> %.0f mil' % (before['hpwl'], after['hpwl']))
    print('  重叠对: %d -> %d' % (before['overlaps'], after['overlaps']))
    print('  板边违规: %d -> %d' % (before['edgeViolations'], after['edgeViolations']))
    print('  去耦违规: %d -> %d' % (before['decoupleViolations'], after['decoupleViolations']))
    print('  移动器件数: %d' % len(moves))
    print('  输出: %s' % args.out)
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main())
