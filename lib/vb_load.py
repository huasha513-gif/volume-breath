#!/usr/bin/env python3
"""把内核(core.py)当库装进来用: 一份内核, 各处只带"称呼 + 几个常数 + 本子写法"。

内核里对人的称呼统一写成"对方"。要换称呼(human)、或换几个模块级常数(栏目名、禁词表、认字的正则……), 不改内核文件,
在装入时按源码换好再执行: 称呼是整份源码里逐字换; 常数是按名字找到那一条顶层赋值、整条换成给的表达式(找不到就报错,
免得内核改了名字这边悄悄不生效)。这样由这些常数算出来的别的常数(栏目规矩、栏目名的正则……)也跟着是新的。

    core = load_core(human="TA", consts={"BANNED": "('某个词',)"}, name="my_core")

同一组参数只装一次(按 name 记在 sys.modules)。不带参数 = 原样的内核。
"""
import ast
import hashlib
import os
import sys
import types

LIB = os.path.dirname(os.path.abspath(__file__))
DEFAULT_HUMAN = "对方"


def core_source(human=None, consts=None, path=None):
    """返回 (换好的源码, 原文件 sha256). consts: {常数名: 右边的 Python 表达式源码}."""
    path = path or os.path.join(LIB, "core.py")
    with open(path, encoding="utf-8") as f:
        src = f.read()
    sha = hashlib.sha256(src.encode("utf-8")).hexdigest()
    if consts:
        tree = ast.parse(src)
        spans = {}
        for n in tree.body:
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                spans.setdefault(n.targets[0].id, (n.lineno - 1, n.end_lineno))
        miss = [k for k in consts if k not in spans]
        if miss:
            raise KeyError(f"内核里没有这几个顶层常数: {miss}")
        lines = src.split("\n")
        for k in sorted(consts, key=lambda k: -spans[k][0]):
            a, b = spans[k]
            ast.parse("(" + consts[k] + "\n)", mode="eval")      # 表达式写错在这里就报
            lines[a:b] = [f"{k} = (" + consts[k] + "\n)"]
        src = "\n".join(lines)
    if human and human != DEFAULT_HUMAN:
        src = src.replace(DEFAULT_HUMAN, human)
    return src, sha


def load_core(human=None, consts=None, name=None, path=None):
    path = path or os.path.join(LIB, "core.py")
    plain = not consts and (not human or human == DEFAULT_HUMAN)
    name = name or ("vb_core" if plain else "vb_core_" + hashlib.sha256(repr((human, sorted((consts or {}).items()))).encode()).hexdigest()[:10])
    if name in sys.modules:
        return sys.modules[name]
    if LIB not in sys.path:
        sys.path.insert(0, LIB)
    src, sha = core_source(human, consts, path)
    mod = types.ModuleType(name)
    mod.__file__ = path
    mod.__dict__["VB_SOURCE_SHA256"] = sha
    mod.__dict__["VB_PROFILE"] = {"human": human or DEFAULT_HUMAN, "consts": sorted(consts or {})}
    sys.modules[name] = mod
    try:
        exec(compile(src, path, "exec"), mod.__dict__)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return mod


def version():
    """插件版本号(读 .claude-plugin/plugin.json), 读不到给 '?'. 各处开跑时记进日志, 好知道用的是哪一版内核."""
    import json
    try:
        with open(os.path.join(os.path.dirname(LIB), ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            return str(json.load(f).get("version") or "?")
    except (OSError, ValueError):
        return "?"
