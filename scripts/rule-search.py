#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rule-search.py —— 检索板叔规则库 rules/pcb-rules.jsonl（870 条：136 条基线 + 734 条抓取）。

不把 870 条全塞进提示词，而是按需检索：主文件只留「什么时候来查、怎么查」。

用法：
  python scripts/rule-search.py 去耦 过孔                 # 关键词（空格分词，命中越多越靠前）
  python scripts/rule-search.py --id HS-02                # 按编号精确取
  python scripts/rule-search.py --dim placement           # 按维度过滤（英文名或中文名片段）
  python scripts/rule-search.py --type baseline           # baseline=基线规则 / crawled=抓取规则
  python scripts/rule-search.py --dims                    # 列出全部维度与条目数
  python scripts/rule-search.py 差分 --limit 5 --json     # JSON 输出（给脚本/Agent 解析）
  python scripts/rule-search.py 差分 --all                # 所有关键词都要出现（AND）

退出码：0=有结果；1=无结果；2=读取失败。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_FILES = [
    os.path.join(ROOT, 'rules', 'pcb-rules.jsonl'),
    os.path.join(ROOT, 'pcb_rules.jsonl'),
    os.path.join(os.getcwd(), 'rules', 'pcb-rules.jsonl'),
]


def find_default_file():
    for p in DEFAULT_FILES:
        if os.path.exists(p):
            return p
    return DEFAULT_FILES[0]


def load_rules(path):
    rules = []
    if not os.path.exists(path):
        return None
    with open(path, 'r', encoding='utf-8') as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rules.append(json.loads(line))
            except Exception:
                continue
    return rules


def norm(s):
    return (s or '').strip().lower()


def match_rule(r, terms, use_all=False):
    """返回命中词数（0=不命中）。ID 精确命中单独加权。"""
    if not terms:
        return 1
    hay_id = norm(r.get('id'))
    hay_text = norm(r.get('text'))
    hay_dim = norm(r.get('dimension')) + ' ' + norm(r.get('dimension_zh'))
    hits = 0
    for t in terms:
        tn = norm(t)
        if not tn:
            continue
        if hay_id == tn or tn == hay_id:
            hits += 3
        elif tn in hay_text:
            hits += 2
        elif tn in hay_dim:
            hits += 1
    if use_all:
        found = sum(1 for t in terms if norm(t) in hay_text or norm(t) in hay_dim or norm(t) == hay_id)
        return hits if found == len(terms) else 0
    return hits


def score_rule(r, terms):
    """在 match_rule 命中基础上加权：编号前缀、基线规则、来源评分。"""
    s = match_rule(r, terms)
    if s <= 0:
        return 0.0
    rtype = r.get('type') or ''
    if rtype == 'baseline':
        s += 1.0
    try:
        sc = float(r.get('score') or 0)
    except Exception:
        sc = 0.0
    if sc > 0:
        s += min(sc, 8.0) / 8.0  # 来源评分只做微调（0~1）
    return float(s)


def filter_rules(rules, args):
    out = rules
    if args.id:
        ids = {x.strip().upper() for x in args.id.split(',') if x.strip()}
        out = [r for r in out if str(r.get('id', '')).upper() in ids]
    if args.dim:
        needle = norm(args.dim)
        out = [r for r in out
               if needle in norm(r.get('dimension')) or needle in norm(r.get('dimension_zh'))]
    if args.type:
        out = [r for r in out if norm(r.get('type')) == norm(args.type)]
    return out


def format_rule(r, idx=None, max_text=260):
    text = (r.get('text') or '').replace('\n', ' ').strip()
    if len(text) > max_text:
        text = text[:max_text - 1] + '…'
    srcs = r.get('sources') or []
    src = ''
    if srcs:
        names = []
        for s in srcs[:2]:
            if isinstance(s, dict):
                names.append(str(s.get('title') or s.get('url') or s.get('source') or '')[:40])
            else:
                names.append(str(s)[:40])
        src = '  来源: ' + '; '.join([n for n in names if n])
    head = '[%s] %s' % (r.get('id', '?'), r.get('dimension_zh') or r.get('dimension') or '')
    if r.get('type') == 'baseline':
        head += ' · 基线'
    if r.get('score') is not None:
        head += ' · 评分 %s' % r.get('score')
    prefix = ('%d. ' % idx) if idx is not None else ''
    return '%s%s\n   %s%s' % (prefix, head, text, src)


def main():
    ap = argparse.ArgumentParser(description='检索板叔规则库（rules/pcb-rules.jsonl）')
    ap.add_argument('query', nargs='*', help='关键词（可多个，空格分隔）')
    ap.add_argument('--file', default=None, help='规则库路径（默认 rules/pcb-rules.jsonl）')
    ap.add_argument('--id', help='按编号精确取（多个逗号分隔，如 WF-01,HS-02）')
    ap.add_argument('--dim', help='按维度过滤（英文名/中文名片段，如 placement / 布局）')
    ap.add_argument('--type', choices=['baseline', 'crawled'], help='按类型过滤')
    ap.add_argument('--limit', type=int, default=8, help='最多返回条数（默认 8；0=不限）')
    ap.add_argument('--all', action='store_true', help='所有关键词都必须命中（AND）')
    ap.add_argument('--dims', action='store_true', help='只列维度统计')
    ap.add_argument('--json', action='store_true', help='JSON 输出')
    args = ap.parse_args()

    path = args.file or find_default_file()
    rules = load_rules(path)
    if rules is None:
        print('读取规则库失败: %s 不存在' % path, file=sys.stderr)
        return 2

    if args.dims:
        stat = {}
        for r in rules:
            key = (r.get('dimension') or '?', r.get('dimension_zh') or '?')
            d = stat.setdefault(key, {'total': 0, 'baseline': 0, 'crawled': 0})
            d['total'] += 1
            t = r.get('type')
            if t in ('baseline', 'crawled'):
                d[t] += 1
        rows = sorted(stat.items(), key=lambda kv: -kv[1]['total'])
        if args.json:
            print(json.dumps([{'dimension': k[0], 'dimension_zh': k[1], **v} for k, v in rows],
                             ensure_ascii=False, indent=2))
        else:
            print('规则库: %s（共 %d 条）' % (path, len(rules)))
            print('%-14s %-28s %5s %8s %8s' % ('维度', '中文名', '总数', '基线', '抓取'))
            for (en, zh), v in rows:
                print('%-14s %-28s %5d %8d %8d' % (en, zh, v['total'], v['baseline'], v['crawled']))
        return 0

    pool = filter_rules(rules, args)
    terms = [t for t in (args.query or []) if t.strip()]
    if terms:
        scored = []
        for r in pool:
            if not match_rule(r, terms, use_all=args.all):
                continue
            scored.append((score_rule(r, terms), r))
        # 稳定排序：分数降序，同分按编号
        scored.sort(key=lambda x: (-x[0], str(x[1].get('id', ''))))
        hits = [r for _, r in scored]
    else:
        hits = pool
        if args.id:
            order = {x.strip().upper(): i for i, x in enumerate(args.id.split(','))}
            hits.sort(key=lambda r: order.get(str(r.get('id', '')).upper(), 999))

    total = len(hits)
    if args.limit and args.limit > 0:
        hits = hits[:args.limit]

    if args.json:
        print(json.dumps({'file': path, 'total': total, 'returned': len(hits),
                          'results': hits}, ensure_ascii=False, indent=2))
    else:
        if not hits:
            print('无匹配（规则库 %d 条；可试 --dims 看维度，或换同义词）' % len(rules))
        else:
            print('命中 %d 条（显示 %d，库 %s，共 %d 条）' % (total, len(hits), os.path.basename(path), len(rules)))
            for i, r in enumerate(hits, 1):
                print(format_rule(r, idx=i))
    return 0 if total else 1


if __name__ == '__main__':
    sys.exit(main())
