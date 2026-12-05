#!/usr/bin/env python3
"""呼吸"周期"记号(0.2.10): 同一个周期里呼吸重来(写卷失败重跑、同一周期第二次开工)时, 开工纸条要说"这是第几回、待办账对过没有、核账兵跑过没有".
这些全凭记号文件判断(窗报"整理好了"那一刻、核账兵交回那一刻各记一笔), 不凭猜. 周期从第一回开工起, 到接回成功止(成功就删记号);
记号超过 MAX_AGE_S 没动算过期(上一个周期留下的不认). 纯函数 + 一个 JSON 文件, 插件引擎和外部调用方共用这一份.
另外放"预告留原话"那一句(只算原话, 不含回忆块和开场包, 再给接回后估量)."""
import json
import os
import time

MAX_AGE_S = 24 * 3600
FORECAST_MAX = 120      # 守长度: 预告那一句最长这么多字(测试卡)
RETRY_MAX = 200         # 守长度: 重来那一句最长这么多字(测试卡)


def wan(n):
    """token 数 → "x.x 万"."""
    return f"{n / 10000:.1f}"


class Cycle:
    def __init__(self, path, now=time.time):
        self.path, self.now = path, now

    def _read(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            return {}
        if not isinstance(d, dict) or self.now() - float(d.get("updated") or 0) > MAX_AGE_S:
            return {}
        return d

    def _write(self, d):
        d["updated"] = self.now()
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = f"{self.path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def peek(self):
        """只读: 这个周期里这一回是第几回(没记号 = 1), 以及前面几回留下的记号."""
        d = self._read()
        return {"n": int(d.get("runs") or 0) + 1, "todo_done_at": d.get("todo_done_at"), "audit_back_at": d.get("audit_back_at"),
                "since": d.get("since"), "covered": d.get("covered")}

    def begin(self):
        """这一回开工: 记一笔(第几回 +1), 返回 peek 的结果. 开工那刻起 todo_done/audit_back 记号继续留着(上一回的), 新记的也写进同一个文件."""
        d = self._read()
        info = self.peek()
        d["runs"] = info["n"]
        d.setdefault("since", self.now())
        self._write(d)
        return info

    def mark(self, key, t=None):
        """记一个记号(todo_done_at / audit_back_at); 已经有就不改(记第一次). 返回是不是这回新记的."""
        d = self._read()
        if d.get(key):
            return False
        d[key] = t or self.now()
        d.setdefault("runs", 1)
        d.setdefault("since", self.now())
        self._write(d)
        return True

    def cover(self, cov):
        """0.2.10 R2: 核账兵交回那一刻核过的范围(covered_now 的结果), 跟 audit_back_at 一起记; 重来时凭它判断"上回核的还算不算数"."""
        d = self._read()
        d["covered"] = cov
        d.setdefault("runs", 1)
        d.setdefault("since", self.now())
        self._write(d)

    def reset_marks(self):
        """0.2.10 R2: 上回核过以后又有新话/本子变了 → 上回的两个记号和范围作废, 这回重新记. 第几回(runs)和周期起点不动."""
        d = self._read()
        if not d:
            return
        for k in ("todo_done_at", "audit_back_at", "covered"):
            d.pop(k, None)
        self._write(d)

    def end(self):
        """接回成功: 周期结束, 删记号."""
        try:
            os.unlink(self.path)
        except OSError:
            pass


def inherited(info):
    """上一回已把待办账对过、核账兵也交回了 → 这回不必重对、不再起核账兵.
    0.2.10 R2: 这只看两个记号; 真要接着用上回的, 调用方还得用 coverage_gap 核"上回核过以后有没有新话、本子变没变"."""
    return bool(info and info.get("n", 1) > 1 and info.get("todo_done_at") and info.get("audit_back_at"))


def books_state(books):
    """每本账(待办/完结/漏记)的真实路径 → [大小, 修改时刻 ns](不在 = None)."""
    bk = {}
    for p in books or ():
        if not p:
            continue
        rp = os.path.realpath(p)
        try:
            st = os.stat(rp)
            bk[rp] = [st.st_size, st.st_mtime_ns]
        except OSError:
            bk[rp] = None
    return bk


def human_bound(path):
    """会话里此刻最后一句对方的话([uuid, 时刻]; 没有 = None)."""
    import vb_session
    return vb_session.last_human(path) if path else None


def covered_now(path, books):
    """0.2.10 R2: 此刻的样子: 会话里最后一句对方的话 + 每本账的大小/修改时刻. 重来时拿它跟上回核账兵记下的范围比;
    记范围不用它(那要用兵起兵时封的上界, 见 vb_audit.Auditor.bound)."""
    return {"human": human_bound(path), "books": books_state(books)}


def coverage_gap(info, path):
    """0.2.10 R2: 上回核账兵交回时记下的范围, 跟此刻比. 返回 "" = 没变(可以接着用上回的); 否则一句原因(这回要重新核)."""
    cov = (info or {}).get("covered")
    if not cov:
        return "上回没记下核过的范围"
    now = covered_now(path, list((cov.get("books") or {}).keys()))
    if now["human"] != cov.get("human"):
        return "上回核账以后对方又说了新的话"
    if now["books"] != (cov.get("books") or {}):
        return "上回核账以后待办本有改动"
    return ""


def stale(info):
    """上回的记号作废后, 这回开工纸条用的 info(不再说"不必重对")."""
    return dict(info or {}, todo_done_at=None, audit_back_at=None, covered=None, stale=True)


def _hm(t):
    return time.strftime("%H:%M", time.localtime(t)) if t else "?"


def retry_line(info, audit_on=True, who="对方"):
    """重来那一句(第 1 回返回空串). 全凭 info 里的记号."""
    if not info or info.get("n", 1) <= 1:
        return ""
    n = info["n"]
    td, ab = info.get("todo_done_at"), info.get("audit_back_at")
    if info.get("stale"):
        return (f"〔这是本周期第 {n} 回呼吸，上一回没走完；上回对过账以后又有新的话或待办本改过，上回的不作数，"
                f"这回照常：先整理待办、报整理好了，核账兵会再跑；{who}明说“接吧”才放行。〕")
    if not audit_on:
        return f"〔这是本周期第 {n} 回呼吸，上一回没走完；这回照旧：待办跟{who}对完、{who}明说“接吧”才放行。〕"
    if td and ab:
        return (f"〔这是本周期第 {n} 回呼吸，上一回没走完。待办账已经对过（{_hm(td)} 报过整理好了），核账兵已跑过并交回（{_hm(ab)}），"
                f"不必重对、不必重报，这回不再起核账兵；只等{who}明说“接吧”才放行。〕")
    if td:
        return (f"〔这是本周期第 {n} 回呼吸，上一回没走完。待办账已经对过（{_hm(td)} 报过整理好了），但核账兵上回没交回，"
                f"这回它会再跑一遍；你不必重对，再报一次“整理好了”就行。〕")
    return f"〔这是本周期第 {n} 回呼吸，上一回没走完；上回没记到“整理好了”，这回照常：先整理待办、报整理好了。〕"


def forecast_line(p, keep_raw=None):
    """预告留原话: 写清只算原话、不含回忆块和开场包, 再给接回后估量(0.2.10 的估法: 留量 + 回忆块 + 开场包)."""
    keep = p.get("est_keep")
    if keep is None:
        return ""
    g = p.get("est_graft")
    s = f"〔这回预计留原话约 {wan(keep)} 万（只算原话，不含回忆块和开场包）"
    if g:
        s += f"；接回后估约 {wan(g)} 万"
    return s + "。〕"


def start_prefix(info, p, audit_on=True, who="对方"):
    """开工纸条最前面加的话: 重来那句(有才有) + 预告那句."""
    return retry_line(info, audit_on, who) + forecast_line(p)
