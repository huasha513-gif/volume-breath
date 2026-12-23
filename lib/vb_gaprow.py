#!/usr/bin/env python3
"""0.2.39: 接回时程序核出的漏记, 确定没办完的直接补进"滚动单"表格(只插新行, 原有行一个字不动); 拿不准的照旧走漏记那一处.
确定 = 不是从归档卷翻出来的、原行明说还没办完/在等、没有办完或作废的说法、内容够长能判"账上没有". 其余一律拿不准.
没有"滚动单"的本子、todos.md 条目引用式的正本: 这里什么都不做."""
import datetime
import os
import re

import vb_todomigrate as M
import vb_todoview as V

OPEN_MORE_RE = re.compile(r"还挂着|挂着|没见|没修|没改|没回|没跑|没发|没写|没交|没试|没清|没看|没开始|在等|待办")
DROP_RE = re.compile(r"作废|取消|不做了|不用做|不用管|过时|不要了|搁置")
NEG_DONE_RE = re.compile(r"(?:还没|没有|没|未)(?:办完|做完|完成|交付|上线|收尾|收口|闭环)")
PROCESS_RE = re.compile(r"放行|呼吸·|呼吸纸条|开始纸条|接回|核账兵|todo[_-]done|滚动本|对照表")     # 呼吸流程自己的话, 不当事情往表里塞
NONE_HEAD_RE = re.compile(r"(?:其他|别的)?没办完的(?:活|事|件)?[：:]")     # 小标题本身带"没办", 不能当"还没办"的凭据
NONE_RE = re.compile(r"(?:本卷|这一卷|这一段)\s*(?:无|没有)\s*[。.）)]?\s*$|[：:]\s*(?:无|没有)\s*[。.）)]?\s*$")
BULLET_RE = re.compile(r"^\s*(?:(?:[-*•]|\d+[a-z]{0,2}[.、)])\s*)+")
HEADER = ["| 编号 | 事件 | 头一回记 | 最近动静 | 等谁 | 下一步 | 出处 | 钩子 |", "|---|---|---|---|---|---|---|---|"]


def certain(gap, done_re, open_re, keys):
    """这条漏记是不是"确定要补": keys = core.todo_keys."""
    if gap.get("from") == "archive":
        return False
    text = "\n".join(gap["item"])
    if NONE_RE.search(text):
        return False
    text = NONE_HEAD_RE.sub("", text)
    if not (open_re.search(text) or OPEN_MORE_RE.search(text)):
        return False
    if done_re.search(NEG_DONE_RE.sub("", text)) or DROP_RE.search(text) or PROCESS_RE.search(text):
        return False
    return len(keys(text)[1]) >= 3


def _roll_span(lines):
    for i, ln in enumerate(lines):
        m = V.HEAD_RE.match(ln)
        if m and "滚动单" in m.group(2):
            lvl = len(m.group(1))
            for j in range(i + 1, len(lines)):
                h = V.HEAD_RE.match(lines[j])
                if h and len(h.group(1)) <= lvl:
                    return i, j
            return i, len(lines)
    return None


def _target(lines, start, end):
    """→ (插在第几行之前, 表头那一行或 None=要新起表头, 要不要新起小节). 优先"这一周"那个小节, 其次别的有表的小节(做到一半/拿不准除外)."""
    secs, cur = [], None
    for i in range(start + 1, end):
        m = V.HEAD_RE.match(lines[i])
        if m:
            cur = {"name": V.short_name(m.group(2)), "head": i, "header": None, "last": None}
            secs.append(cur)
        elif cur is not None and lines[i].lstrip().startswith("|"):
            if cur["header"] is None:
                cur["header"] = lines[i]
            if cur["last"] is None or cur["last"] == i - 1:
                cur["last"] = i
    usable = [s for s in secs if s["name"] not in ("做到一半", "拿不准", "两周以上")]
    week = [s for s in usable if s["name"] == "这一周"]
    for s in week + [s for s in usable if s["last"] is not None]:
        if s["last"] is not None:
            return s["last"] + 1, s["header"], False
        j = s["head"] + 1
        while j < end and not V.HEAD_RE.match(lines[j]):
            j += 1
        while j > s["head"] + 1 and not lines[j - 1].strip():
            j -= 1
        return j, None, False
    j = end
    while j > start + 1 and not lines[j - 1].strip():
        j -= 1
    return j, None, True


def _row(tid, gap, today, with_hook):
    text = "\n".join(gap["item"])
    event = M._cut(BULLET_RE.sub("", gap["item"][0]), 160) or "（空行）"
    dates = [d for d, _ in M.find_dates(text, today) if d <= today]
    first = min(dates) if dates else today
    w = next(filter(None, (r.search(text) for r in M.WAIT_RES)), None)
    wait = M._cut(w.group(1), 30) if w else (m.group(1) if (m := re.search(r"(?:等|待|候)(她|他|对方)", text)) else "没写")
    n = M.NEXT_RE.search(text)
    nxt = M._cut(n.group(1), 60) if n else "核一下还要不要办"
    where = f"呼吸核出 卷 {gap['vol']} 第 {gap['line_no']} 行"
    q = M.QUOTE_RE.search(text)
    hook = f"原话「{M._cut(next(g for g in q.groups() if g), 60)}」（{where}）" if q else where
    cells = [tid, event, f"头一回记：{first.isoformat()}", f"最近动静：{today.isoformat()} 呼吸核出补记", f"等：{wait}",
             f"下一步：{nxt}"]
    if not dates:
        cells.append("原本没记日期，按补记那天记")
    cells.append(f"出处：{where}")
    if with_hook:
        cells.append(f"钩子：{hook}")
    return "| " + " | ".join(cells) + " |", event


def insert(book_text, done_text, gaps, today=None):
    """→ (新本子全文, [(编号, 事件一句), ...]). 本子没有滚动单/核不过 → (原文, [])."""
    today = today or datetime.date.today()
    lines = book_text.split("\n")
    span = _roll_span(lines)
    if span is None or not gaps:
        return book_text, []
    at, header, new_sec = _target(lines, *span)
    base = max([int(x) for x in M.TID_RE.findall(book_text + "\n" + (done_text or ""))] or [0])
    rows, added = [], []
    with_hook = header is None or "钩子" in header
    for k, g in enumerate(gaps, 1):
        tid = f"T-{base + k:04d}"
        row, event = _row(tid, g, today, with_hook)
        rows.append(row)
        added.append((tid, event))
    block = (["", "### 呼吸核出补记", ""] if new_sec else []) + ([""] + HEADER if header is None else []) + rows
    if header is None and at < len(lines) and lines[at].strip():
        block.append("")
    new = "\n".join(lines[:at] + block + lines[at:])
    before = {it["id"] for it in V.parse(book_text, today.year) if it["id"]}
    after = {it["id"] for it in V.parse(new, today.year) if it["id"]}
    if after != before | {t for t, _ in added}:
        return book_text, []
    return new, added


def rows_lines(added, cap=12):
    out = [f"{t} {M._cut(e, 50)}" for t, e in added[:cap]]
    if len(added) > cap:
        out.append(f"（另有 {len(added) - cap} 行没列，跑看新增那条命令看）")
    return "\n".join(out)


def remember_before(book, book_text, today):
    """这本还从没出过表: 把补行之前的编号记成"上一回", todo-view --new 才认得出哪几行是新的."""
    import vb_todoroll as R
    st = R.load_state(book)
    if st.get("last_view"):
        return
    st["last_view"] = V.snapshot(V.parse(book_text, today.year), today)
    R.save_state(book, st)


def view_new_cmd(book):
    import shlex
    breath = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "breath")
    return f"python3 {breath} todo-view --book {shlex.quote(book)} --new"
