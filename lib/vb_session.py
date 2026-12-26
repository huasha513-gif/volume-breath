#!/usr/bin/env python3
"""只读会话文件的两件事: 最近一轮实际用量; 对方在会话里说没说话(不算钩子/呼吸递进来的纸条)."""
import datetime
import json
import os
import re

NOTE_PREFIXES = ("【呼吸·", "【系统·")


def last_usage(path):
    """会话文件尾部最近一轮的用量(送入的 + 那一轮写出来的, 0.2.11); 之后又有分界线(压过了, 还没新用量) 或读不到 → None."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    for window in (300_000, 4_000_000, 40_000_000):
        with open(path, "rb") as f:
            start = max(0, size - window)
            f.seek(start)
            data = f.read()
        lines = data.split(b"\n")
        if start > 0:
            lines = lines[1:]
        for raw in reversed(lines):
            if b'"compact_boundary"' in raw:
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                if d.get("subtype") == "compact_boundary" and not d.get("isSidechain"):
                    return None
            if b'"usage"' not in raw or b'"assistant"' not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            m = d.get("message") or {}
            if d.get("type") != "assistant" or d.get("isSidechain") or str(m.get("model") or "<").startswith("<"):
                continue
            us = m.get("usage") or {}
            tot = us.get("input_tokens", 0) + us.get("cache_read_input_tokens", 0) + us.get("cache_creation_input_tokens", 0)
            if tot > 0:
                # 0.2.11: 加上这一轮写出来的(思考+回话)。下一次真请求要把它们一起送进去, CC 撞墙也是这么算的;
                # 只算送入的会少算一两万, 长思考的窗算着"没到线"其实已经过了。
                return tot + (us.get("output_tokens", 0) or 0)
        if start == 0:
            break
    return None


def _usage_total(d):
    """一条会话记录是不是主线程的真请求结果: 是就返回 送入+写出 的 token 数(跟 last_usage 同一个算法), 不是返回 None."""
    m = d.get("message") or {}
    if d.get("type") != "assistant" or d.get("isSidechain") or str(m.get("model") or "<").startswith("<"):
        return None
    us = m.get("usage") or {}
    tot = us.get("input_tokens", 0) + us.get("cache_read_input_tokens", 0) + us.get("cache_creation_input_tokens", 0)
    return tot + (us.get("output_tokens", 0) or 0) if tot > 0 else None


def first_usage_after_boundary(path):
    """0.2.31(分支): 最后一条分界线(接回)之后头一次真请求的用量(送入的 + 那一次写出来的; 算法同 last_usage); 分界线之后还没有真请求 / 没有分界线 / 读不到 → None.
    last_usage 取的是"当时最后一次", 钩子晚到一拍(窗接回后头一轮已经读文件、跑工具了)就把窗自己干的活也算成了"接回后的用量"(2026-12-21 实测多出 1.3 万)."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    for window in (300_000, 4_000_000, 40_000_000):
        with open(path, "rb") as f:
            start = max(0, size - window)
            f.seek(start)
            data = f.read()
        lines = data.split(b"\n")
        if start > 0:
            lines = lines[1:]
        bi = None
        for k in range(len(lines) - 1, -1, -1):
            if b'"compact_boundary"' in lines[k]:
                try:
                    d = json.loads(lines[k])
                except ValueError:
                    continue
                if d.get("subtype") == "compact_boundary" and not d.get("isSidechain"):
                    bi = k
                    break
        if bi is not None:
            for raw in lines[bi + 1:]:
                if b'"usage"' not in raw or b'"assistant"' not in raw:
                    continue
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                t = _usage_total(d)
                if t is not None:
                    return t
            return None
        if start == 0:
            return None
    return None


def human_text(d):
    """一条会话记录如果是真人敲的话, 返回正文; 工具结果、钩子/命令/系统提醒、呼吸和核账兵递进来的纸条都返回 None."""
    if d.get("type") != "user" or d.get("isSidechain") or d.get("isMeta") or d.get("isCompactSummary"):
        return None
    c = (d.get("message") or {}).get("content")
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return None
        c = "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(c, str):
        return None
    t = c.strip()
    if not t or t.startswith(NOTE_PREFIXES):
        return None
    if t.startswith("<") and any(t.startswith(x) for x in ("<command-", "<local-command", "<system-reminder", "<task-notification", "<bash-")):
        return None
    return t


def last_human(path, windows=(300_000, 4_000_000, 40_000_000, None)):
    """0.2.10 R2: 会话文件里最后一句对方的话(human_text 认的那种) → [uuid, timestamp 原文]; 没有/读不到 → None.
    从尾巴往前按窗口放大着找(大会话文件不整份读). windows: 0.2.31 钩子里只给前两档(钩子有超时, 不能整份读几个 G), 缺省照旧."""
    try:
        size = os.path.getsize(path)
    except (OSError, TypeError):
        return None
    for window in windows:
        with open(path, "rb") as f:
            start = 0 if window is None else max(0, size - window)
            f.seek(start)
            data = f.read()
        lines = data.split(b"\n")
        if start > 0:
            lines = lines[1:]
        for raw in reversed(lines):
            if b'"user"' not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if human_text(d) is not None:
                return [d.get("uuid"), d.get("timestamp")]
        if start == 0:
            break
    return None


def _ts(d):
    try:
        return datetime.datetime.fromisoformat(str(d.get("timestamp")).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


HER_ONLY = False      # 0.2.49: 配了 human_lines_stamped(别的窗、大厅帖也会敲进这个窗)时, 只有行首带时刻的和"【…回短信】"开头的才算对方说话
HER_LINE_RE = re.compile(r"^(?:\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})?\]|【[^】]{0,6}回短信】)")
PASTE_WRAP_RE = re.compile(r"^<pasted_content[^>]*>\s*")


class HumanWatch:
    """从某个字节位置往后盯会话文件, 记下每一条真人输入的时刻; spoke_since(t) = t 以后有没有对方的话."""

    def __init__(self, path, offset=None):
        self.path = path
        try:
            self.off = os.path.getsize(path) if offset is None else offset
        except OSError:
            self.off = 0
        self.times = []

    def poll(self):
        try:
            with open(self.path, "rb") as f:
                f.seek(self.off)
                data = f.read()
        except OSError:
            return
        end = data.rfind(b"\n")
        if end < 0:
            return
        self.off += end + 1
        for raw in data[:end + 1].splitlines():
            if b'"user"' not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            said = human_text(d)
            if said is not None and (not HER_ONLY or HER_LINE_RE.match(PASTE_WRAP_RE.sub("", said))):
                t = _ts(d)
                if t is not None:
                    self.times.append(t)

    def spoke_since(self, t):
        self.poll()
        return any(x >= t for x in self.times)

    def last_since(self, t):
        """t 以后对方最后一句话的时刻; 没有返回 None."""
        self.poll()
        ts = [x for x in self.times if x >= t]
        return max(ts) if ts else None
