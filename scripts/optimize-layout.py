#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""optimize-layout.py —— 基于连接度的布局优化（模拟退火，含旋转/镜像/功能簇/3D 限高/禁布区）。

用法：
  python optimize-layout.py board.json --out layout-targets.json [--iters 8000] [--seed 42]

输入：board-snapshot.js 导出的 board.json（components / pads / boardOutline）。
输出：layout-targets.json（moves: designator -> to{x,y,rotation,mirror} + before/after 指标），
      供 scripts/apply-layout.js 应用回 EDA。

目标函数（越小越好）：
  1) HPWL 总飞线长（各网络焊盘 bbox 半周长之和）
  2) 重叠惩罚（器件焊盘 bbox 相交）
  3) 板边惩罚（bbox 越出板框内缩 edgeMargin）
  4) 去耦惩罚（小器件到其电源网络 IC 焊盘的距离超过 decoupleLimit）
  5) 功能簇惩罚（同一信号簇成员跨度超过 cluster_span_ratio × 板长边）
  6) 禁布区惩罚（器件 bbox 落入 keepouts；带 max_height_mm 的禁布区还校验器件高度）
  7) 限高惩罚（器件高度超过 height.limit_mm）

约束：只移动未锁定器件（primitiveLock=false），锁定件为固定锚点；
      坐标网格吸附；旋转仅对非固定前缀件（连接器/开关默认禁止旋转，守「开口朝外」铁规）；
      镜像（翻面）仅对配置允许的无极性两脚件；全部参数来自 rules/layout.yaml（CLI 可覆盖）。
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
MM_TO_MIL = 39.3701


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
            ys += [y, y + h]
        for pt in (o.get('path') or []):
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                xs.append(float(pt[0]))
                ys.append(float(pt[1]))
    if not xs:
        return None
    return {'minX': min(xs), 'minY': min(ys), 'maxX': max(xs), 'maxY': max(ys)}


def snap(v, g):
    return round(v / g) * g


def rot_xy(dx, dy, deg):
    """逆时针旋转（度）。"""
    if not deg:
        return dx, dy
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return dx * c - dy * s, dx * s + dy * c


def norm_rot(deg):
    return int(round(float(deg) / 90.0) * 90) % 360


class LayoutOptimizer:
    def __init__(self, snap_data, grid=5.0, edge_margin=40.0, decouple_limit=78.74,
                 w_hpwl=1.0, w_overlap=30.0, w_edge=20.0, w_decouple=8.0,
                 min_ic_pins=4, max_cap_pins=2, cap_prefixes=None,
                 w_cluster=6.0, w_keepout=40.0, w_height=25.0,
                 rotation_enabled=True, rotation_fixed_prefixes=None,
                 mirror_enabled=True, mirror_prefixes=None, mirror_max_pads=2,
                 cluster_span_ratio=0.45, cluster_min_size=2, clusters=None,
                 height_limit_mm=10.0, height_default_mm=1.5, height_by_prefix=None,
                 keepouts=None, rotate_move_prob=0.15, mirror_move_prob=0.05):
        self.grid = float(grid)
        self.edge_margin = float(edge_margin)
        self.decouple_limit = float(decouple_limit)
        self.w_hpwl = w_hpwl
        self.w_overlap = w_overlap
        self.w_edge = w_edge
        self.w_decouple = w_decouple
        self.w_cluster = w_cluster
        self.w_keepout = w_keepout
        self.w_height = w_height
        self.min_ic_pins = int(min_ic_pins)
        self.max_cap_pins = int(max_cap_pins)
        self.cap_prefixes = tuple(cap_prefixes or ('C', 'CAP'))
        self.rotation_enabled = bool(rotation_enabled)
        self.rotation_fixed_prefixes = tuple(p.upper() for p in (rotation_fixed_prefixes or ('J', 'USB', 'HDR', 'CON', 'SW')))
        self.mirror_enabled = bool(mirror_enabled)
        self.mirror_prefixes = tuple(p.upper() for p in (mirror_prefixes or ('R', 'C', 'L')))
        self.mirror_max_pads = int(mirror_max_pads)
        self.cluster_span_ratio = float(cluster_span_ratio)
        self.cluster_min_size = int(cluster_min_size)
        self.explicit_clusters = clusters or []
        self.rotate_move_prob = float(rotate_move_prob)
        self.mirror_move_prob = float(mirror_move_prob)
        self.bounds = get_board_bounds(snap_data)

        self.height_limit_mm = float(height_limit_mm)
        self.height_default_mm = float(height_default_mm)
        self.height_by_prefix = []
        for item in (height_by_prefix or []):
            if isinstance(item, dict) and item.get('prefix'):
                self.height_by_prefix.append((str(item['prefix']).upper(), float(item.get('mm', self.height_default_mm))))
        self.keepouts = []
        for i, k in enumerate(keepouts or []):
            if not isinstance(k, dict):
                continue
            if all(x in k for x in ('x', 'y', 'w', 'h')):
                minx, miny = float(k['x']), float(k['y'])
                maxx, maxy = minx + float(k['w']), miny + float(k['h'])
            elif all(x in k for x in ('minX', 'minY', 'maxX', 'maxY')):
                minx, miny, maxx, maxy = float(k['minX']), float(k['minY']), float(k['maxX']), float(k['maxY'])
            else:
                continue
            mh = k.get('max_height_mm')
            self.keepouts.append({
                'name': k.get('name') or ('keepout-%d' % (i + 1)),
                'minX': min(minx, maxx), 'maxX': max(minx, maxx),
                'minY': min(miny, maxy), 'maxY': max(miny, maxy),
                'maxHeightMm': float(mh) if mh is not None else None,
            })

        comps = snap_data.get('components', []) or []
        pads = snap_data.get('pads', []) or []
        self.comps = {}
        for c in comps:
            d = c.get('designator')
            if not d:
                continue
            self.comps[d] = {
                'x': float(c.get('x', 0)), 'y': float(c.get('y', 0)),
                'rotation': norm_rot(c.get('rotation', 0) or 0),
                'mirror': bool(c.get('mirror', False)),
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

        # state: designator -> (x, y, rotation, mirror)
        self.state = {d: (c['x'], c['y'], c['rotation'], c['mirror']) for d, c in self.comps.items()}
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
        self._init_heights()
        self._init_clusters()

    # ---------- 旋转 / 镜像 ----------
    def _rot_allowed(self, d):
        if not self.rotation_enabled:
            return False
        up = d.upper()
        return not any(up.startswith(p) for p in self.rotation_fixed_prefixes)

    def _mirror_allowed(self, d):
        if not self.mirror_enabled:
            return False
        up = d.upper()
        if not any(up.startswith(p) for p in self.mirror_prefixes):
            return False
        return len(self.comp_pads.get(d) or []) <= self.mirror_max_pads

    # ---------- 焊盘世界坐标 ----------
    def _pad_world(self, des, p):
        x, y, rot, mir = self.state[des]
        dx, dy = p['dx'], p['dy']
        if mir:
            dx = -dx
        theta = rot - self.comps[des]['rotation']
        rx, ry = rot_xy(dx, dy, theta)
        w, h = p['w'] or 10.0, p['h'] or 10.0
        if abs(norm_rot(theta)) == 90:
            w, h = h, w
        return x + rx, y + ry, w, h

    # ---------- 几何 ----------
    def _bbox(self, des):
        x, y = self.state[des][0], self.state[des][1]
        ps = self.comp_pads.get(des) or []
        if not ps:
            return (x, y, x, y)
        minx = miny = float('inf')
        maxx = maxy = float('-inf')
        for p in ps:
            px, py, w, h = self._pad_world(des, p)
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
            px, py, _, _ = self._pad_world(p['designator'], p)
            xs.append(px)
            ys.append(py)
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
            cx, cy, _, _ = self._pad_world(cap, cp)
            for ii in info['ic_ids']:
                ip = self.pads[ii]
                ix, iy, _, _ = self._pad_world(ip['designator'], ip)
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

    # ---------- 功能簇 ----------
    def _init_clusters(self):
        parent = {d: d for d in self.comps}

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        for net, ids in self.nets.items():
            if is_gnd_name(net) or is_power_name(net):
                continue  # 电源/地是全局网，不用于聚类
            des = sorted({self.pads[i]['designator'] for i in ids})
            for a in des[1:]:
                union(des[0], a)

        groups = defaultdict(list)
        for d in sorted(self.comps):
            groups[find(d)].append(d)
        clusters = []
        used = set()
        for v in groups.values():
            if len(v) >= self.cluster_min_size:
                clusters.append({'name': 'cluster-' + v[0], 'members': sorted(v)})
                used.update(v)
        # 显式簇：可新增/覆盖
        for c in self.explicit_clusters:
            if not isinstance(c, dict):
                continue
            members = [m for m in (c.get('members') or []) if m in self.comps]
            if len(members) >= 2:
                clusters.append({'name': c.get('name') or 'explicit', 'members': sorted(set(members))})
                used.update(members)

        self.clusters = clusters
        self.cluster_limit = None
        if self.bounds:
            span = max(self.bounds['maxX'] - self.bounds['minX'], self.bounds['maxY'] - self.bounds['minY'])
            self.cluster_limit = span * self.cluster_span_ratio
        self.comp_clusters = defaultdict(list)
        for ci, c in enumerate(clusters):
            for m in c['members']:
                self.comp_clusters[m].append(ci)

    def _cluster_span(self, cluster):
        xs = [self.state[m][0] for m in cluster['members']]
        ys = [self.state[m][1] for m in cluster['members']]
        if not xs:
            return 0.0
        return max(max(xs) - min(xs), max(ys) - min(ys))

    def _cluster_pen(self, cluster):
        if self.cluster_limit is None:
            return 0.0
        return max(0.0, self._cluster_span(cluster) - self.cluster_limit)

    def _comp_cluster_pen(self, des):
        pen = 0.0
        for ci in self.comp_clusters.get(des, ()):
            pen += self._cluster_pen(self.clusters[ci])
        return pen

    # ---------- 3D 限高 / 禁布区 ----------
    def _init_heights(self):
        self.heights = {}
        for d in self.comps:
            fp = (self.comps[d].get('footprint') or '').upper()
            h = self.height_default_mm
            for pref, mm in self.height_by_prefix:  # 先匹配者优先
                if fp and fp.startswith(pref):
                    h = mm
                    break
            self.heights[d] = h

    def comp_height(self, des):
        return self.heights.get(des, self.height_default_mm)

    def _keepout_pen_for(self, des):
        if not self.keepouts:
            return 0.0
        x1, y1, x2, y2 = self._bbox(des)
        h_mm = self.comp_height(des)
        pen = 0.0
        for k in self.keepouts:
            ox = min(x2, k['maxX']) - max(x1, k['minX'])
            oy = min(y2, k['maxY']) - max(y1, k['minY'])
            if ox > 0 and oy > 0:
                pen += max(1.0, ox) + max(1.0, oy)
                if k['maxHeightMm'] is not None and h_mm > k['maxHeightMm'] + 1e-6:
                    pen += 200.0 + (h_mm - k['maxHeightMm']) * 50.0
        return pen

    def _height_pen_for(self, des):
        h_mm = self.comp_height(des)
        if h_mm > self.height_limit_mm + 1e-6:
            return (h_mm - self.height_limit_mm) * 100.0
        return 0.0

    # ---------- 总成本与增量 ----------
    def total_cost(self):
        des_list = list(self.comps)
        ov = 0.0
        for i in range(len(des_list)):
            for j in range(i + 1, len(des_list)):
                ov += self._pair_overlap(des_list[i], des_list[j])
        edge = sum(self._comp_edge_pen(d) for d in des_list)
        dec = sum(self._decouple_pen_for(c) for c in self.decouple_info)
        clu = sum(self._cluster_pen(c) for c in self.clusters)
        keep = sum(self._keepout_pen_for(d) for d in des_list)
        height = sum(self._height_pen_for(d) for d in des_list)
        return (self.total_hpwl() * self.w_hpwl + ov * self.w_overlap +
                edge * self.w_edge + dec * self.w_decouple +
                clu * self.w_cluster + keep * self.w_keepout + height * self.w_height)

    def delta_cost(self, des, new_state):
        old = self.state[des]
        nets = self.comp_nets.get(des, ())
        old_hpwl = sum(self._net_hpwl(n) for n in nets)
        old_ov = self._comp_overlap_pen(des)
        old_edge = self._comp_edge_pen(des)
        old_dec = self._comp_decouple_pen(des)
        old_clu = self._comp_cluster_pen(des)
        old_keep = self._keepout_pen_for(des)
        old_h = self._height_pen_for(des)
        self.state[des] = new_state
        new_hpwl = sum(self._net_hpwl(n) for n in nets)
        new_ov = self._comp_overlap_pen(des)
        new_edge = self._comp_edge_pen(des)
        new_dec = self._comp_decouple_pen(des)
        new_clu = self._comp_cluster_pen(des)
        new_keep = self._keepout_pen_for(des)
        new_h = self._height_pen_for(des)
        self.state[des] = old
        return ((new_hpwl - old_hpwl) * self.w_hpwl +
                (new_ov - old_ov) * self.w_overlap +
                (new_edge - old_edge) * self.w_edge +
                (new_dec - old_dec) * self.w_decouple +
                (new_clu - old_clu) * self.w_cluster +
                (new_keep - old_keep) * self.w_keepout +
                (new_h - old_h) * self.w_height)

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
        rotatable = [d for d in self.movable if self._rot_allowed(d)]
        mirrorable = [d for d in self.movable if self._mirror_allowed(d)]

        for it in range(iters):
            frac = it / max(1, iters - 1)
            T = T0 * ((T_end / T0) ** frac)
            step = max(g, 200.0 * ((5.0 / 200.0) ** frac))
            des = rng.choice(self.movable)
            x, y, rot, mir = self.state[des]
            r = rng.random()
            nx, ny, nrot, nmir = x, y, rot, mir

            if r < self.mirror_move_prob and des in mirrorable:
                nmir = not mir
                # 镜像后原地往往偏出，带一点小扰动
                nx = snap(x + rng.uniform(-step, step), g)
                ny = snap(y + rng.uniform(-step, step), g)
            elif r < self.mirror_move_prob + self.rotate_move_prob and des in rotatable:
                nrot = (rot + rng.choice([90, -90, 180])) % 360
                nx = snap(x + rng.uniform(-step / 2, step / 2), g)
                ny = snap(y + rng.uniform(-step / 2, step / 2), g)
            elif rng.random() < 0.2:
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

            if (nx, ny, nrot, nmir) == (x, y, rot, mir):
                continue
            dc = self.delta_cost(des, (nx, ny, nrot, nmir))
            if dc <= 0 or rng.random() < math.exp(-dc / max(T, 1e-9)):
                self.state[des] = (nx, ny, nrot, nmir)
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

    def count_cluster_violations(self):
        return sum(1 for c in self.clusters if self._cluster_pen(c) > 1e-6)

    def count_keepout_violations(self):
        return sum(1 for d in self.comps if self._keepout_pen_for(d) > 1e-6)

    def count_height_violations(self):
        return sum(1 for d in self.comps if self._height_pen_for(d) > 1e-6)

    def metrics(self):
        return {
            'hpwl': round(self.total_hpwl(), 1),
            'overlaps': self.count_overlaps(),
            'edgeViolations': self.count_edge_violations(),
            'decoupleViolations': self.count_decouple_violations(),
            'clusterViolations': self.count_cluster_violations(),
            'keepoutViolations': self.count_keepout_violations(),
            'heightViolations': self.count_height_violations(),
            'decoupleCaps': sorted(self.decouple_info.keys()),
            'clusters': [{'name': c['name'], 'members': c['members']} for c in self.clusters],
            'cost': round(self.total_cost(), 1),
        }

    def moves(self):
        out = []
        for d in self.movable:
            x0, y0, r0, m0 = self.comps[d]['x'], self.comps[d]['y'], self.comps[d]['rotation'], self.comps[d]['mirror']
            x1, y1, r1, m1 = self.state[d]
            moved = abs(x1 - x0) > 1e-6 or abs(y1 - y0) > 1e-6 or r1 != r0 or m1 != m0
            if not moved:
                continue
            out.append({
                'designator': d,
                'from': {'x': round(x0, 2), 'y': round(y0, 2), 'rotation': r0, 'mirror': m0},
                'to': {'x': round(x1, 2), 'y': round(y1, 2), 'rotation': r1, 'mirror': m1},
            })
        return out


def main():
    ap = argparse.ArgumentParser(description='基于连接度的布局优化（模拟退火，含旋转/镜像/簇/限高/禁布区）')
    ap.add_argument('board', help='board-snapshot.js 导出的 board.json')
    ap.add_argument('--out', default='layout-targets.json', help='输出坐标 JSON（供 apply-layout.js）')
    ap.add_argument('--rules', default=None, help='布局规则 yaml（默认 rules/layout.yaml）')
    ap.add_argument('--iters', type=int, default=None, help='退火迭代次数（默认取 rules/layout.yaml）')
    ap.add_argument('--seed', type=int, default=None, help='随机种子（默认取 rules/layout.yaml）')
    ap.add_argument('--grid', type=float, default=None, help='网格吸附（mil，默认取 rules/layout.yaml）')
    ap.add_argument('--edge-margin', type=float, default=None, help='距板边最小距离（mil，默认取 rules/layout.yaml）')
    ap.add_argument('--decouple-limit', type=float, default=None, help='去耦距离上限（mil，默认取 rules/layout.yaml）')
    ap.add_argument('--no-rotate', action='store_true', help='禁用旋转（只平移）')
    ap.add_argument('--no-mirror', action='store_true', help='禁用镜像（不翻面）')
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

    with open(args.board, 'r', encoding='utf-8') as f:
        snap_data = json.load(f)

    opt = LayoutOptimizer(
        snap_data, grid=grid, edge_margin=edge_margin, decouple_limit=decouple_limit,
        w_hpwl=g('optimizer.weights.hpwl', 1.0),
        w_overlap=g('optimizer.weights.overlap', 30.0),
        w_edge=g('optimizer.weights.edge', 20.0),
        w_decouple=g('optimizer.weights.decouple', 8.0),
        w_cluster=g('optimizer.weights.cluster', 6.0),
        w_keepout=g('optimizer.weights.keepout', 40.0),
        w_height=g('optimizer.weights.height', 25.0),
        min_ic_pins=g('constraints.min_ic_pins', 4),
        max_cap_pins=g('constraints.max_cap_pins', 2),
        cap_prefixes=g('constraints.cap_footprint_prefixes', ['C', 'CAP']),
        rotate_move_prob=g('optimizer.anneal.rotate_move_prob', 0.15),
        mirror_move_prob=g('optimizer.anneal.mirror_move_prob', 0.05),
        rotation_enabled=(not args.no_rotate) and bool(g('optimizer.rotation.enabled', True)),
        rotation_fixed_prefixes=g('optimizer.rotation.fixed_designator_prefixes', ['J', 'USB', 'HDR', 'CON', 'SW']),
        mirror_enabled=(not args.no_mirror) and bool(g('optimizer.mirror.enabled', True)),
        mirror_prefixes=g('optimizer.mirror.designator_prefixes', ['R', 'C', 'L']),
        mirror_max_pads=g('optimizer.mirror.max_pads', 2),
        cluster_span_ratio=g('constraints.cluster_span_ratio', 0.45),
        cluster_min_size=g('constraints.cluster_min_size', 2),
        clusters=g('constraints.clusters', []),
        height_limit_mm=g('constraints.height.limit_mm', 10.0),
        height_default_mm=g('constraints.height.default_mm', 1.5),
        height_by_prefix=g('constraints.height.by_prefix', []),
        keepouts=g('constraints.keepouts', []),
    )
    if not opt.movable:
        print('没有可移动的器件（全部锁定）', file=sys.stderr)
        return 1
    before = opt.metrics()
    best = opt.optimize(iters, seed)
    after = opt.metrics()
    moves = opt.moves()
    rotated = [m['designator'] for m in moves if m['from']['rotation'] != m['to']['rotation']]
    mirrored = [m['designator'] for m in moves if m['from']['mirror'] != m['to']['mirror']]

    result = {
        'board': (snap_data.get('project') or {}).get('name') or args.board,
        'generatedBy': 'optimize-layout.py',
        'grid': grid,
        'iterations': iters,
        'seed': seed,
        'rules': {
            'weights': {'hpwl': opt.w_hpwl, 'overlap': opt.w_overlap, 'edge': opt.w_edge,
                        'decouple': opt.w_decouple, 'cluster': opt.w_cluster,
                        'keepout': opt.w_keepout, 'height': opt.w_height},
            'edge_margin_mil': edge_margin, 'decouple_limit_mil': decouple_limit,
            'rotation': {'enabled': opt.rotation_enabled, 'fixedPrefixes': list(opt.rotation_fixed_prefixes)},
            'mirror': {'enabled': opt.mirror_enabled, 'prefixes': list(opt.mirror_prefixes)},
            'cluster_span_ratio': opt.cluster_span_ratio,
            'keepouts': opt.keepouts,
            'height_limit_mm': opt.height_limit_mm,
        },
        'moves': moves,
        'metrics': {'before': before, 'after': after},
        'note': 'apply with scripts/apply-layout.js (CONFIG.targetsFile = this file), then board-snapshot + score-board',
    }
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print('布局优化完成')
    print('  器件: 共 %d，可移动 %d，锁定 %d，功能簇 %d' % (
        len(opt.comps), len(opt.movable), len(opt.comps) - len(opt.movable), len(opt.clusters)))
    print('  HPWL: %.0f -> %.0f mil' % (before['hpwl'], after['hpwl']))
    print('  重叠对: %d -> %d' % (before['overlaps'], after['overlaps']))
    print('  板边违规: %d -> %d' % (before['edgeViolations'], after['edgeViolations']))
    print('  去耦违规: %d -> %d' % (before['decoupleViolations'], after['decoupleViolations']))
    print('  功能簇超跨度: %d -> %d' % (before['clusterViolations'], after['clusterViolations']))
    print('  禁布区违规: %d -> %d' % (before['keepoutViolations'], after['keepoutViolations']))
    print('  限高违规: %d -> %d' % (before['heightViolations'], after['heightViolations']))
    print('  移动器件数: %d（旋转 %d，镜像 %d）' % (len(moves), len(rotated), len(mirrored)))
    if rotated:
        print('  旋转件: ' + ', '.join(rotated))
    if mirrored:
        print('  镜像件: ' + ', '.join(mirrored))
    print('  输出: %s' % args.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
