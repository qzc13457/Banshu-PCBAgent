#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
match-length.py —— 等长 / 差分自动化（读 board.json）：差分对识别、长度/过孔差判定、蛇形绕线补偿计划。

用法：
  python scripts/match-length.py board.json                         # 检查 + 生成补偿计划（不写文件）
  python scripts/match-length.py board.json --check                 # 门禁模式：有超差/过孔不匹配退出码 1
  python scripts/match-length.py board.json --plan-out length-plan.json
  python scripts/match-length.py board.json --tolerance 5 --amplitude 30 --spacing 24 --bump-limit 60

判定（数值取 rules/design-rules.yaml）：
  - 差分对：网络名后缀 _P/_N、+/-、P/N 且基名相同（自动配对，也可 --pair A_P:A_N 显式指定）
  - 对内长度差 |L(P)-L(N)| ≤ tolerance（默认取 highspeed.usb_connector_zh.intra_pair_skew_mil=5mil）
  - P/N 过孔数相等（不相等直接报 viaMismatch）
  - 每对给出：长度、过孔数、skew、是否达标、建议补偿量
补偿计划（给 apply-length.js 应用 / 或人工照改）：
  - 对较短网络的较长直线段，按 45° 蛇形绕线（每节提升 a、顶宽 flat、节距 spacing）生成替换线段；
  - 自动选 bump 数 n 与顶宽，使新增长度 ≈ 差值（误差 ≤ tolerance/2）；放不下则 feasible=false 并给出建议。
  - 蛇形间距强制 ≥ max(3×线宽, spacing) 以满足自耦合约束。
"""
import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import rules_loader

PAIR_PATTERNS = ('_P', '_N', '+', '-')
SQRT2 = math.sqrt(2.0)


def load_rules():
    try:
        return rules_loader.load_rules('design-rules.yaml')
    except Exception:
        return {}


def detect_pairs(nets, explicit=None):
    """返回 [(pNet, nNet, base), ...]；explicit 为 ['A_P:A_N', ...]。"""
    pairs = []
    used = set()
    for item in (explicit or []):
        if ':' not in item:
            continue
        a, b = [x.strip() for x in item.split(':', 1)]
        if a in nets and b in nets and a not in used and b not in used:
            pairs.append((a, b, a.rstrip('+-').rstrip('_P').rstrip('_N')))
            used.add(a)
            used.add(b)
    for n in sorted(nets):
        if n in used:
            continue
        base = None
        mate_suffix = None
        for suf, msuf in (('_P', '_N'), ('+', '-'), ('p', 'n'), ('P', 'N')):
            if n.endswith(suf) and len(n) > len(suf):
                base = n[:-len(suf)]
                mate_suffix = msuf
                break
        if base is None:
            continue
        mate = base + mate_suffix
        if mate in nets and mate not in used and mate != n:
            pairs.append((n if n.endswith(('_P', '+', 'p', 'P')) else mate,
                          mate if n.endswith(('_P', '+', 'p', 'P')) else n, base))
            used.add(n)
            used.add(mate)
    return pairs


def net_stats(tracks, vias):
    length = {}
    vias_n = {}
    segs = {}
    for t in tracks:
        net = t.get('net')
        if not net:
            continue
        x1, y1 = t.get('x1', t.get('startX')), t.get('y1', t.get('startY'))
        x2, y2 = t.get('x2', t.get('endX')), t.get('y2', t.get('endY'))
        if None in (x1, y1, x2, y2):
            continue
        d = math.hypot(x2 - x1, y2 - y1)
        length[net] = length.get(net, 0.0) + d
        segs.setdefault(net, []).append({
            'x1': float(x1), 'y1': float(y1), 'x2': float(x2), 'y2': float(y2),
            'width': float(t.get('width') or 10), 'layer': t.get('layer'), 'len': d,
        })
    for v in vias:
        net = v.get('net')
        if net:
            vias_n[net] = vias_n.get(net, 0) + 1
    return length, vias_n, segs


def plan_serpentine(seg, delta, amplitude=30.0, spacing=24.0, tolerance=5.0, bump_limit=60):
    """在直线段 seg 上生成 45° 蛇形绕线替换方案，新增长度 ≈ delta。

    每个 bump：沿 u 前进 b = 2a + flat，路径长度 2*sqrt2*a + flat，新增 2a(sqrt2-1)。
    """
    x1, y1, x2, y2 = seg['x1'], seg['y1'], seg['x2'], seg['y2']
    L = math.hypot(x2 - x1, y2 - y1)
    width = seg.get('width') or 10.0
    min_pitch = max(3.0 * width, spacing)
    res = {'feasible': False, 'net': seg.get('net'), 'delta': round(delta, 2)}
    if L < 1e-6 or delta <= 0:
        res['reason'] = '无需补偿或线段长度为 0'
        return res
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
    vx, vy = -uy, ux
    a_max = min(amplitude, bump_limit)
    # 选 bump 数 n 与振幅 a：尽量使 n*b 不超过线段可用长度（留 10% 余量），且新增≈delta
    best = None
    for n in range(1, 41):
        # 每节所需沿 u 进度至少 2a+flat，flat ≥ 0；节距约束：相邻 bump 起点间距 ≥ min_pitch
        # 先按最大振幅估算所需长度
        a = a_max
        extra_per = 2.0 * a * (SQRT2 - 1.0)
        if n * extra_per < delta * 0.98:
            # 振幅不够 -> 增加 bump 或用满振幅仍不足则不可行
            continue
        # 调整振幅使总新增接近 delta
        a_need = delta / (n * 2.0 * (SQRT2 - 1.0))
        if a_need > a_max:
            continue
        a_use = max(5.0, a_need)
        flat = 0.0
        b = 2.0 * a_use + flat
        # 节距：每节起点间隔 = b，需 ≥ min_pitch；若 b < min_pitch 则加顶宽 flat 补足（不加长度）
        if b < min_pitch:
            flat = min_pitch - 2.0 * a_use
            b = 2.0 * a_use + flat
        total_need = n * b
        if total_need > L * 0.9:
            continue
        best = (n, a_use, flat, b)
        break
    if not best:
        res['reason'] = '线段太短或所需补偿过大，无法在单段内完成（可增大 amplitude/bump-limit 或手动换段）'
        return res
    n, a, flat, b = best
    total_need = n * b
    start_off = (L - total_need) / 2.0
    pts = [{'x': x1, 'y': y1}]
    cur = start_off
    if start_off > 1e-6:
        # 先沿原方向直走到蛇形起点，避免首段出现非 45° 浅斜线
        pts.append({'x': round(x1 + ux * start_off, 3), 'y': round(y1 + uy * start_off, 3)})
    for i in range(n):
        p0 = (x1 + ux * cur, y1 + uy * cur)
        p1 = (p0[0] + ux * a + vx * a, p0[1] + uy * a + vy * a)
        p2 = (p1[0] + ux * flat, p1[1] + uy * flat)
        p3 = (p2[0] + ux * a - vx * a, p2[1] + uy * a - vy * a)
        pts.append({'x': round(p1[0], 3), 'y': round(p1[1], 3)})
        pts.append({'x': round(p2[0], 3), 'y': round(p2[1], 3)})
        pts.append({'x': round(p3[0], 3), 'y': round(p3[1], 3)})
        cur += b
        if cur < L - 1e-6:
            pts.append({'x': round(x1 + ux * cur, 3), 'y': round(y1 + uy * cur, 3)})
    pts.append({'x': x2, 'y': y2})
    # 去重相邻同点
    clean = [pts[0]]
    for p in pts[1:]:
        if math.hypot(p['x'] - clean[-1]['x'], p['y'] - clean[-1]['y']) > 1e-6:
            clean.append(p)
    new_len = sum(math.hypot(clean[i + 1]['x'] - clean[i]['x'], clean[i + 1]['y'] - clean[i]['y']) for i in range(len(clean) - 1))
    added = new_len - L
    segs = []
    for i in range(len(clean) - 1):
        a_pt, b_pt = clean[i], clean[i + 1]
        if math.hypot(b_pt['x'] - a_pt['x'], b_pt['y'] - a_pt['y']) < 1e-6:
            continue
        segs.append({
            'net': seg.get('net'), 'layer': seg.get('layer'), 'width': seg.get('width'),
            'x1': round(a_pt['x'], 3), 'y1': round(a_pt['y'], 3),
            'x2': round(b_pt['x'], 3), 'y2': round(b_pt['y'], 3),
        })
    res.update({
        'feasible': abs(added - delta) <= max(tolerance, 0.5),
        'bumps': n, 'amplitude': round(a, 2), 'flat': round(flat, 2), 'pitch': round(b, 2),
        'addedLength': round(added, 2), 'originalSegmentLength': round(L, 2),
        'delete': {'net': seg.get('net'), 'layer': seg.get('layer'), 'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2},
        'add': segs,
        'bbox': {
            'minX': round(min(p['x'] for p in clean), 2), 'maxX': round(max(p['x'] for p in clean), 2),
            'minY': round(min(p['y'] for p in clean), 2), 'maxY': round(max(p['y'] for p in clean), 2),
        },
    })
    return res


def check_board(board, tolerance=5.0, amplitude=30.0, spacing=24.0, bump_limit=60, explicit_pairs=None,
                make_plan=True):
    tracks = board.get('tracks') or []
    vias = board.get('vias') or []
    length, vias_n, segs = net_stats(tracks, vias)
    nets = set(length.keys()) | set(vias_n.keys())
    pairs = detect_pairs(nets, explicit_pairs)
    results = []
    warnings = []
    paired = set()
    for p_net, n_net, base in pairs:
        paired.update([p_net, n_net])
        lp, ln = length.get(p_net, 0.0), length.get(n_net, 0.0)
        vp, vn = vias_n.get(p_net, 0), vias_n.get(n_net, 0)
        skew = abs(lp - ln)
        len_ok = skew <= tolerance + 1e-6
        via_ok = vp == vn
        item = {
            'pair': [p_net, n_net], 'base': base,
            'lengthMil': {p_net: round(lp, 2), n_net: round(ln, 2)},
            'skewMil': round(skew, 2), 'toleranceMil': tolerance,
            'vias': {p_net: vp, n_net: vn}, 'viaMatch': via_ok,
            'lengthMatch': len_ok, 'ok': len_ok and via_ok,
        }
        if not len_ok and make_plan:
            shorter = p_net if lp < ln else n_net
            delta = skew
            cand = sorted(segs.get(shorter, []), key=lambda s: -s['len'])
            plan = None
            for sg in cand:
                sg2 = dict(sg)
                sg2['net'] = shorter
                plan = plan_serpentine(sg2, delta, amplitude=amplitude, spacing=spacing,
                                       tolerance=tolerance, bump_limit=bump_limit)
                if plan.get('feasible') or plan.get('add'):
                    break
            item['shorterNet'] = shorter
            item['plan'] = plan
        if not via_ok:
            item['note'] = 'P/N 过孔数不相等：优先统一过孔（差分对过孔数必须相等）再绕等长'
        results.append(item)

    for n in sorted(nets):
        if n in paired:
            continue
        up = n.upper()
        if up.endswith(('_P', '_N', '+', '-')) or (len(n) > 1 and n[-1] in 'PN' and n[-2].isalnum()):
            # 只对疑似差分命名但未配对的告警
            if up.endswith(('_P', '_N')) or up.endswith(('+', '-')):
                warnings.append('疑似差分网络未配对: %s' % n)

    ok = all(r['ok'] for r in results) and not warnings
    return {
        'ok': ok,
        'toleranceMil': tolerance,
        'pairs': results,
        'pairCount': len(results),
        'failedPairs': [r['pair'] for r in results if not r['ok']],
        'warnings': warnings,
        'params': {'amplitude': amplitude, 'spacing': spacing, 'bumpLimit': bump_limit},
    }


def main():
    rules = load_rules()
    default_tol = rules_loader.get_path(rules, 'highspeed.usb_connector_zh.intra_pair_skew_mil', 5.0)
    ap = argparse.ArgumentParser(description='等长/差分检查与蛇形绕线补偿计划')
    ap.add_argument('snapshot', help='board-snapshot.js 导出的 board.json')
    ap.add_argument('--tolerance', type=float, default=None,
                    help='对内长度差上限 mil（默认取 design-rules.yaml intra_pair_skew_mil=%.1f）' % float(default_tol))
    ap.add_argument('--amplitude', type=float, default=30.0, help='蛇形振幅上限 mil（默认 30）')
    ap.add_argument('--spacing', type=float, default=24.0, help='蛇形节距下限 mil（默认 24）')
    ap.add_argument('--bump-limit', type=float, default=60.0, help='振幅硬上限 mil（默认 60）')
    ap.add_argument('--pair', action='append', default=None, help='显式差分对 A_P:A_N（可重复）')
    ap.add_argument('--check', action='store_true', help='门禁模式：有超差或过孔不等即退出码 1')
    ap.add_argument('--plan-out', default=None, help='把补偿计划写入 JSON（供 apply-length.js）')
    ap.add_argument('--json', action='store_true', help='输出 JSON 摘要')
    args = ap.parse_args()
    tol = args.tolerance if args.tolerance is not None else float(default_tol)

    try:
        with open(args.snapshot, 'r', encoding='utf-8') as f:
            board = json.load(f)
    except Exception as e:
        print('读取快照失败: %s' % e, file=sys.stderr)
        return 2
    if isinstance(board, dict) and 'value' in board and 'components' not in board:
        board = board['value']

    res = check_board(board, tolerance=tol, amplitude=args.amplitude, spacing=args.spacing,
                      bump_limit=args.bump_limit, explicit_pairs=args.pair)

    if args.plan_out:
        plans = []
        for r in res['pairs']:
            plan = r.get('plan')
            if plan and plan.get('add'):
                plans.append({
                    'pair': r['pair'], 'shorterNet': r['shorterNet'],
                    'skewMil': r['skewMil'], 'feasible': plan.get('feasible'),
                    'delete': plan['delete'], 'add': plan['add'],
                    'addedLength': plan.get('addedLength'), 'bumps': plan.get('bumps'),
                    'reason': plan.get('reason'),
                })
        with open(args.plan_out, 'w', encoding='utf-8') as f:
            json.dump({'generatedBy': 'match-length.py', 'toleranceMil': tol, 'plans': plans},
                      f, ensure_ascii=False, indent=2)
        res['planFile'] = os.path.abspath(args.plan_out)
        res['planCount'] = len(plans)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if not res['pairs']:
            print('未识别到差分对（可用 --pair A_P:A_N 显式指定）')
        for r in res['pairs']:
            pn = r['pair']
            mark = 'PASS' if r['ok'] else 'FAIL'
            print('[%s] %s / %s  长度 %.1f / %.1f mil  skew=%.1f (限 %.1f)  过孔 %d/%d%s' % (
                mark, pn[0], pn[1],
                r['lengthMil'][pn[0]], r['lengthMil'][pn[1]], r['skewMil'], r['toleranceMil'],
                r['vias'][pn[0]], r['vias'][pn[1]], '' if r['viaMatch'] else ' (过孔数不等)'))
            plan = r.get('plan')
            if plan:
                if plan.get('add'):
                    print('   补偿计划: 网络 %s 绕 %d 节蛇形 (振幅 %.1f, 节距 %.1f)，新增 %.1f mil，可行=%s' % (
                        r.get('shorterNet'), plan['bumps'], plan['amplitude'], plan['pitch'],
                        plan['addedLength'], plan['feasible']))
                else:
                    print('   补偿计划不可行: %s' % plan.get('reason'))
        for w in res['warnings']:
            print('警告: ' + w)
        if args.plan_out:
            print('补偿计划已写入: %s（可用 scripts/apply-length.js 应用）' % args.plan_out)
        print('结论: %s' % ('全部达标' if res['ok'] else '存在超差/告警'))
    if args.check and not res['ok']:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
