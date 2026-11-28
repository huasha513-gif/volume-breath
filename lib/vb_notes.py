#!/usr/bin/env python3
"""呼吸递给窗的纸条: 哪一张叫什么名字、文案从哪取、长度怎么守, 都在这一处.

文案一张一个文件: <notes_dir>/<名字>.txt(缺省 = 插件自带 words/notes/, 都是一句话的通用版; 各家可以指到自己的一份).
文件里用 {名字} 占位, render 时填数. 守法(写进测试): ONE_LINE 里的那几张填完数必须是一行、不超过 ONE_LINE_MAX 字;
别的几张不许比 limits.json 里记的字数长(谁往纸条里加话, 测试当场红: 加一句就得减一句).
"""
import json
import os

LIB = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DIR = os.path.join(os.path.dirname(LIB), "words", "notes")

# 统一的名字: 什么时候递
KINDS = {
    "start": "到点、后台开始写",
    "start_plain": "到点、后台开始写(没有先整理待办再报一声这一步的窗用)",
    "ready": "卷写好了、等放行",
    "graft_soon": "放行了、马上要接(请停在空闲)",
    "done": "接回并核过了",
    "fail": "这回停了",
    "fallback": "过了兜底线人还没回",
    "reach1": "找人第一级(起算后 15 分钟)",
    "reach2": "找人第二级(再 15 分钟)",
    "todo_remind": "卷写好了、窗还没报整理好(兜底网·提醒, 递一次)",
    "todo_spawned": "窗仍没报、程序已替窗起了核账兵(兜底网)",
    "start_audit": "到点、后台开始写(配了待办本、会派兵查漏的窗: 先整理待办, 整理完用命令报一声)",
    "todo_auto": "没有待办本、程序自动建了两本",
    "books_busy": "要起核账兵时这两本被另一个会话的兵握着(写入锁), 先等(递一次)",
    "audit_back": "核账兵交回",
    "audit_fail": "核账兵没起成/没跑完",
    "gap": "接回后对账有漏记",
    "no_volume": "人说可以接了, 可没有写好的卷",
    "unverified": "接回了但没核到用量降",
}
ONE_LINE = ("reach1", "reach2", "fail", "todo_remind", "todo_spawned", "books_busy", "audit_back", "audit_fail", "gap", "no_volume", "unverified", "fallback")
ONE_LINE_MAX = 120


class _Keep(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def template(kind, notes_dir=None):
    if kind not in KINDS:
        raise KeyError(f"没有这张纸条: {kind}")
    for d in (notes_dir, DEFAULT_DIR):
        if not d:
            continue
        p = os.path.join(d, kind + ".txt")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                return f.read().rstrip("\n")
    raise FileNotFoundError(f"纸条 {kind} 的文案文件不在({notes_dir or DEFAULT_DIR})")


def render(kind, notes_dir=None, **kw):
    """填好数的纸条正文(没给的占位原样留着, 好一眼看出漏填)."""
    return template(kind, notes_dir).format_map(_Keep(kw))


def problems(kind, text, limits=None):
    """这张纸条守不守法 → 问题列表(空 = 守法)."""
    bad = []
    if kind in ONE_LINE:
        if "\n" in text.strip():
            bad.append(f"{kind} 必须是一行")
        if len(text) > ONE_LINE_MAX:
            bad.append(f"{kind} {len(text)} 字, 超过 {ONE_LINE_MAX}")
    lim = (limits or {}).get(kind)
    if lim and len(text) > lim:
        bad.append(f"{kind} {len(text)} 字, 比记下的上限 {lim} 长(加一句就得减一句)")
    return bad


def load_limits(notes_dir=None):
    """字数上限表跟着文案走: 指了自己的文案目录就只认那个目录里的 limits.json(没有 = 不设上限), 不拿通用版的上限去量别家的文案."""
    p = os.path.join(notes_dir or DEFAULT_DIR, "limits.json")
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}
