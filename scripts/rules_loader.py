#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rules_loader.py —— 零依赖 YAML 子集解析器 + 规则读取工具。

板叔的数值规则从 Markdown 抽成 rules/*.yaml，由脚本直接读取执行，
不再靠模型记忆。本模块只用 Python 标准库，支持板叔规则文件用到的 YAML 子集：

  - 注释（# 开头，行内 # 前需有空白）
  - 嵌套映射（缩进）
  - 列表：`- 标量` / `- key: value`（内联映射起始）/ 嵌套块
  - 行内列表 `[a, b]`、行内映射 `{k: v, k2: v2}`
  - 字符串（单/双引号）、整数、浮点、布尔、null
  - 字面块 `|` 与折叠块 `>`

用法（脚本内）：
    import rules_loader
    scoring = rules_loader.load_rules("scoring.yaml")
    max_mm = rules_loader.get_rule(scoring, "thresholds.decoupling_max_mm", 2.0)

用法（命令行，供 Agent/JS 脚本取值）：
    python scripts/rules_loader.py rules/design-rules.yaml           # 打印 JSON
    python scripts/rules_loader.py --get design-rules.yaml decoupling.high_freq_max_mm
    python scripts/rules_loader.py --list                            # 列出规则文件
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_DIR = os.path.normpath(os.path.join(HERE, "..", "rules"))


def _strip_comment(line):
    """去掉行内注释（引号内的 # 不算）。"""
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
    return line


def _split_top(s, sep=","):
    """按顶层分隔符切分（忽略引号与 [] {} 内部的分隔符）。"""
    parts, buf = [], []
    depth = 0
    quote = None
    for ch in s:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ('"', "'"):
            quote = ch
            buf.append(ch)
            continue
        if ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    if buf or parts:
        parts.append("".join(buf))
    return [p.strip() for p in parts if p.strip() != ""]


def _split_key_value(s):
    """把 `key: value` 拆成 (key, value)；value 为空返回 None。"""
    quote = None
    depth = 0
    for i, ch in enumerate(s):
        if quote:
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == ":" and depth == 0:
            if i + 1 == len(s) or s[i + 1] in " \t":
                key = s[:i].strip().strip('"').strip("'")
                val = s[i + 1:].strip()
                return key, (val if val != "" else None)
    return s.strip(), None


_NUM_RE = re.compile(r"^[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?$")


def _parse_scalar(s):
    s = s.strip()
    if s == "" or s in ("null", "Null", "NULL", "~"):
        return None
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        inner = s[1:-1]
        if s[0] == '"':
            try:
                return json.loads(s)
            except Exception:
                return inner
        return inner.replace("''", "'")
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        return [] if not inner else [_parse_scalar(x) for x in _split_top(inner)]
    if s.startswith("{") and s.endswith("}"):
        inner = s[1:-1].strip()
        out = {}
        if inner:
            for item in _split_top(inner):
                k, v = _split_key_value(item)
                out[k] = _parse_scalar(v) if v is not None else None
        return out
    low = s.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if re.fullmatch(r"[+-]?\d+", s):
        try:
            return int(s)
        except ValueError:
            pass
    if _NUM_RE.match(s):
        try:
            return float(s)
        except ValueError:
            pass
    return s


class _Parser:
    def __init__(self, text):
        self.lines = []
        for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            line = _strip_comment(raw).rstrip()
            if not line.strip():
                continue
            if line.strip() in ("---", "..."):
                continue
            indent = len(line) - len(line.lstrip(" "))
            self.lines.append([indent, line.strip()])
        self.i = 0

    def parse(self):
        if not self.lines:
            return {}
        return self._parse_block(self.lines[0][0])

    def _parse_block(self, indent):
        _, text = self.lines[self.i]
        if text == "-" or text.startswith("- "):
            return self._parse_seq(indent)
        return self._parse_map(indent)

    def _parse_map(self, indent):
        out = {}
        while self.i < len(self.lines):
            ind, text = self.lines[self.i]
            if ind != indent:
                if ind < indent:
                    break
                # 缩进异常：跳过当前块，避免死循环
                break
            if text == "-" or text.startswith("- "):
                break
            key, val = _split_key_value(text)
            if val is None:
                self.i += 1
                if self.i < len(self.lines) and self.lines[self.i][0] > indent:
                    out[key] = self._parse_block(self.lines[self.i][0])
                else:
                    out[key] = None
            elif val in ("|", "|-", ">", ">-"):
                self.i += 1
                block = []
                while self.i < len(self.lines) and self.lines[self.i][0] > indent:
                    block.append(self.lines[self.i][1])
                    self.i += 1
                out[key] = ("\n" if val.startswith("|") else " ").join(block)
            else:
                self.i += 1
                out[key] = _parse_scalar(val)
        return out

    def _parse_seq(self, indent):
        out = []
        while self.i < len(self.lines):
            ind, text = self.lines[self.i]
            if ind != indent or not (text == "-" or text.startswith("- ")):
                break
            rest = text[1:].strip()
            if not rest:
                self.i += 1
                if self.i < len(self.lines) and self.lines[self.i][0] > indent:
                    out.append(self._parse_block(self.lines[self.i][0]))
                else:
                    out.append(None)
                continue
            offset = len(text) - len(text[1:].lstrip())
            _, inline_val = _split_key_value(rest)
            is_inline_map = (inline_val is not None and not rest.startswith(('"', "'", "[", "{")))
            if is_inline_map:
                # 把 `- key: value` 重写为虚拟缩进的映射行，交给 _parse_map 处理后续同级键
                self.lines[self.i] = [indent + offset, rest]
                out.append(self._parse_map(indent + offset))
            else:
                self.i += 1
                out.append(_parse_scalar(rest))
        return out


def parse_yaml_text(text):
    """解析 YAML 子集文本为 Python 对象。"""
    return _Parser(text).parse()


def load_rules(path_or_name, rules_dir=None):
    """加载规则文件。可传文件名（相对 rules/）、绝对路径或相对路径。"""
    base = rules_dir or RULES_DIR
    if os.path.isabs(path_or_name) or os.sep in path_or_name or "/" in path_or_name:
        path = path_or_name
    else:
        path = os.path.join(base, path_or_name)
        if not os.path.exists(path) and not path_or_name.endswith((".yaml", ".yml")):
            path += ".yaml"
    with open(path, "r", encoding="utf-8") as f:
        return parse_yaml_text(f.read())


def get_path(data, dotted, default=None):
    """按点号路径取值：get_path(rules, 'decoupling.high_freq_max_mm', 2.0)。"""
    cur = data
    for key in dotted.split("."):
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        elif isinstance(cur, list) and key.isdigit() and int(key) < len(cur):
            cur = cur[int(key)]
        else:
            return default
    return cur


def get_rule(rules, dotted, default=None):
    """rules 可以是 dict、文件路径或文件名。"""
    if isinstance(rules, str):
        rules = load_rules(rules)
    return get_path(rules or {}, dotted, default)


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--list":
        if not os.path.isdir(RULES_DIR):
            print("未找到 rules 目录：%s" % RULES_DIR)
            return 1
        for name in sorted(os.listdir(RULES_DIR)):
            if name.endswith((".yaml", ".yml")):
                print(os.path.join(RULES_DIR, name))
        return 0
    if len(sys.argv) >= 3 and sys.argv[1] == "--get":
        data = load_rules(sys.argv[2])
        val = get_path(data, sys.argv[3], None) if len(sys.argv) > 3 else None
        if isinstance(val, (dict, list)):
            print(json.dumps(val, ensure_ascii=False, indent=2))
        else:
            print(val)
        return 0 if val is not None else 2
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    data = load_rules(sys.argv[1])
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
