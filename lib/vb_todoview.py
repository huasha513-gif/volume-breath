#!/usr/bin/env python3
"""0.2.37 breath todo-view: 把待办本里"滚动单"排成一张表, 一件一行: 编号｜日期｜事件｜备注｜钩子, 最新的在上.
分块(程序按"头一回记"的日期每回重算, 不靠脑子): 做到一半(单列最前) / ①近一周(第 1–7 天) / ②近两周逾期(第 8–14 天) / ③三周以上未处理(第 15 天起) / 拿不准(最后).
  天数 = 今天 - 头一回记 + 1, 所以今天是 12-22 时, ① 是 12-16 至 12-22. 条目带 `提到：①/②（日期）` 的, 不论天数都排在那一块(月底核/周三周六滚单把③里的老条往上提就是这么做的).
认的格式: 滚动单那一节(标题含"滚动单")里各 ### 小节的表格行
  `| T-0001 | 事件 | 头一回记：2026-12-09 周三 14:05 | 最近动静：… | 等：谁 | 下一步：… | 出处：… | 钩子：她「…」（2026-12-09 14:05） |`
拿不准小节里的编号条(`1. …`); 标题含"两周以上"的那一节里 `> - T-0099 事件｜头一回记：…｜等：…｜下一步：…｜钩子：…` 或表格行; 以及滚动单里 `- T-0214 事件` 这样的散条(日期取它所在小节标题里的日期).
可选字段: 提到：②（2026-12-22） / 期限：2026-12-30 / 挂账：2026-12-22 / 挂着：等谁.
给她看的表只摆 做到一半+①+②, ③和拿不准只留一句件数; 表头写各块件数并跟上一回出表比(上一回的件数记在 state/todo_roll_*.json 的 last_view).
没有滚动单的待办本: 什么都不排(返回空串)."""
import datetime
import os
import re
import sys

HEAD_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
ROW_RE = re.compile(r"^\|\s*(T-\d+)\s*\|(.*)$")
BUL_RE = re.compile(r"^[>\s]*[-*]\s*(T-\d+)\s+(.*)$")
NUM_RE = re.compile(r"^\d+[.、]\s*\S")
DATE_RE = re.compile(r"(?:(\d{4})-)?(\d{1,2})-(\d{1,2})(?:\s*周[一二三四五六日天])?(?:\s*(\d{1,2}:\d[\dx]))?")
KEY_RE = re.compile(r"^([^：:｜|]{1,12}?)[：:](.*)$", re.S)
WD = "一二三四五六日"
NAMES = ("做到一半", "这一周", "一到两周", "两周以上", "拿不准")
BLOCKS = [("half", "做到一半"), ("1", "①近一周"), ("2", "②近两周逾期"), ("3", "③三周以上未处理"), ("unsure", "拿不准")]
KEYMAP = {"头一回记": "first", "最近动静": "last", "等": "wait", "下一步": "next", "出处": "src", "钩子": "hook",
          "提到": "up", "期限": "due", "挂账": "park", "挂着": "hold"}


def short_name(title):
    for n in NAMES:
        if n in title:
            return n
    t = re.sub(r"[①②③④⑤⑥⑦⑧⑨⑩]|—\s*\d+\s*件.*$", "", title)
    return t.strip(" 　#") or title


def parse_date(s, year):
    """'2026-12-09 周三 14:05' / '12-09' → (date, '14:05'|''); 认不出 → (None, '')."""
    m = DATE_RE.search(s or "")
    if not m:
        return None, ""
    try:
        d = datetime.date(int(m.group(1) or year), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None, ""
    return d, m.group(4) or ""


def wday(d):
    return "周" + WD[d.weekday()]


def fields_from_cells(cells):
    f = {"event": cells[0] if cells else ""}
    extra = []
    for c in cells[1:]:
        if not c:
            continue
        m = KEY_RE.match(c)
        k = re.sub(r"[（(].*?[）)]", "", m.group(1)).strip() if m else None
        if k in KEYMAP:
            f[KEYMAP[k]] = m.group(2).strip()
        else:
            extra.append(c)
    f["extra"] = extra
    return f


def row_cells(rest, sep):
    cells = [c.strip() for c in rest.split(sep)]
    while cells and cells[-1] == "":
        cells.pop()
    return cells


def parse(text, year=None):
    """→ [item dict, ...] 按本子里的出现顺序. item: id event first(date|None) time wait next src hook up due park sec line extra. 没有滚动单 → []."""
    year = year or datetime.date.today().year
    lines = text.splitlines()
    roll = None
    for i, ln in enumerate(lines):
        m = HEAD_RE.match(ln)
        if m and "滚动单" in m.group(2):
            roll = (i, len(m.group(1)))
            break
    if roll is None:
        return []
    items, seen = [], set()

    def add(tid, f, sec, lineno, head_text=""):
        if tid in seen:
            return
        seen.add(tid)
        first, tm = parse_date(f.get("first", ""), year)
        if first is None and head_text:
            first, tm = parse_date(head_text, year)
        up = (f.get("up") or "").strip()[:1]
        due, _ = parse_date(f.get("due", ""), year)
        park, _ = parse_date(f.get("park", ""), year)
        items.append({"id": tid, "event": f.get("event", ""), "first": first, "time": tm, "first_raw": f.get("first", ""),
                      "wait": f.get("wait", ""), "next": f.get("next", ""), "src": f.get("src", ""), "hook": f.get("hook", ""),
                      "up": up if up in "①②" and up else "", "due": due, "park": park, "hold": (f.get("hold") or "").strip(), "sec": sec, "line": lineno,
                      "extra": f.get("extra", [])})

    n = len(lines)
    i = roll[0] + 1
    cur, head_text = "", ""
    while i < n:
        ln = lines[i]
        m = HEAD_RE.match(ln)
        if m and len(m.group(1)) <= roll[1]:
            break
        if m:
            cur, head_text = short_name(m.group(2)), m.group(2)
        else:
            r, b = ROW_RE.match(ln), BUL_RE.match(ln)
            if r:
                f = fields_from_cells(row_cells(r.group(2), "|"))
                add(r.group(1), f, cur, i + 1)
            elif b:
                rest = b.group(2)
                f = fields_from_cells(row_cells(rest, "｜")) if "｜" in rest else {"event": rest.strip(), "extra": []}
                add(b.group(1), f, cur, i + 1, head_text)
            elif cur == "拿不准" and NUM_RE.match(ln):
                items.append({"id": "", "event": ln.strip(), "first": None, "time": "", "first_raw": "", "wait": "", "next": "", "src": "",
                              "hook": "", "up": "", "due": None, "park": None, "hold": "", "sec": "拿不准", "line": i + 1, "extra": []})
        i += 1
    for i, ln in enumerate(lines):
        m = HEAD_RE.match(ln)
        if m and "两周以上" in m.group(2) and i > roll[0]:
            lvl = len(m.group(1))
            j = i + 1
            while j < n:
                h = HEAD_RE.match(lines[j])
                if h and len(h.group(1)) <= lvl:
                    break
                r, b = ROW_RE.match(lines[j]), BUL_RE.match(lines[j])
                if r:
                    add(r.group(1), fields_from_cells(row_cells(r.group(2), "|")), "两周以上", j + 1)
                elif b:
                    f = fields_from_cells(row_cells(b.group(2), "｜"))
                    add(b.group(1), f, "两周以上", j + 1)
                j += 1
    return items


def day_no(it, today):
    return None if it["first"] is None else (today - it["first"]).days + 1


def bucket(it, today):
    if it["sec"] == "拿不准":
        return "unsure"
    if it["sec"] == "做到一半":
        return "half"
    if it["up"]:
        return "1" if it["up"] == "①" else "2"
    k = day_no(it, today)
    if k is None or k >= 15:
        return "3"
    return "1" if k <= 7 else "2"


def _cell(s):
    return (s or "").replace("|", "｜").replace("\n", " ").strip()


def date_cell(it):
    if it["first"] is None:
        return it["first_raw"] or "没记日期"
    d = it["first"]
    return f"{d.isoformat()} {wday(d)}" + (f" {it['time']}" if it["time"] else "")


def note_cell(it):
    parts = []
    if it["wait"]:
        parts.append("等：" + it["wait"])
    if it["next"]:
        parts.append("下一步：" + it["next"])
    if it["due"]:
        parts.append("期限：" + it["due"].isoformat())
    if it["park"]:
        parts.append("挂账：" + it["park"].isoformat())
    if it["hold"]:
        parts.append("挂着，等：" + it["hold"])
    if it["up"]:
        parts.append("已提到" + it["up"])
    parts.extend(it["extra"])
    return "；".join(parts)


def row_md(it):
    hook = it["hook"] or "（这件还没记钩子）"
    return f"| {it['id'] or '?'} | {_cell(date_cell(it))} | {_cell(it['event'])} | {_cell(note_cell(it))} | {_cell(hook)} |"


def narrow_item(it, event_max=28, sub_max=70):
    """窄样式(给终端看): 头一行 编号｜日期(不带年)｜事件(截短); 备注和钩子挪到下一行缩进."""
    def cut(s, n):
        s = _cell(s)
        return s if len(s) <= n else s[:n].rstrip() + "…"
    d = it["first"]
    when = f"{_md(d)} {wday(d)}" + (f" {it['time']}" if it["time"] else "") if d else (it["first_raw"] or "没记日期")
    out = [f"{it['id'] or '?'}｜{when}｜{cut(it['event'], event_max)}"]
    if note_cell(it):
        out.append(f"    备注：{cut(note_cell(it), sub_max)}")
    out.append(f"    钩子：{cut(it['hook'] or '（这件还没记钩子）', sub_max)}")
    return "\n".join(out)


def table_lines(rows, style):
    if style == "narrow":
        return [narrow_item(it) for it in rows]
    return ["| 编号 | 日期 | 事件 | 备注 | 钩子 |", "|---|---|---|---|---|"] + [row_md(it) for it in rows]


def render_new(text, today=None, prev=None, style="table"):
    """只列上回出表以后新加的行(跟上一回记下的编号比). 没有滚动单 → 空串."""
    today = today or datetime.date.today()
    items = parse(text, today.year)
    if not items:
        return ""
    if not prev or not isinstance(prev.get("ids"), list):
        return "还没出过表，没法只列新增的；先不带 --new 跑一回整表。\n"
    old = set(prev["ids"])
    rows = sorted((it for it in items if it["id"] and it["id"] not in old), key=sort_key, reverse=True)
    if not rows:
        return f"上回出表（{prev.get('at', '')}）以后没有新加的行。\n"
    return "\n".join([f"【待办表·新增】上回出表（{prev.get('at', '')}）以后新加 {len(rows)} 件："] + table_lines(rows, style)) + "\n"


def sort_key(it):
    d = it["first"] or datetime.date.min
    t = it["time"].replace("x", "9") if it["time"] else "00:00"
    return (d, t, it["id"])


def groups(items, today):
    g = {k: [] for k, _ in BLOCKS}
    for it in items:
        g[bucket(it, today)].append(it)
    for k in g:
        if k != "unsure":
            g[k].sort(key=sort_key, reverse=True)
    return g


def _md(d):
    return f"{d.month:02d}-{d.day:02d}"


def block_title(k, today):
    if k == "1":
        return f"①近一周（{_md(today - datetime.timedelta(days=6))} 至 {_md(today)}，头一回记起第 1–7 天）"
    if k == "2":
        return f"②近两周逾期（{_md(today - datetime.timedelta(days=13))} 至 {_md(today - datetime.timedelta(days=7))}，第 8–14 天还没办完）"
    if k == "3":
        return f"③三周以上未处理（{_md(today - datetime.timedelta(days=14))} 及更早，第 15 天起）"
    if k == "half":
        return "做到一半"
    return "拿不准是否同一件（没有头一回记，不分块）"


def _ids(items):
    return sorted(it["id"] for it in items if it["id"])


def compare_line(items, prev):
    """跟上一回出表比: 清掉几件(上回有、这回没了) / 新加几件(这回有、上回没有). prev = {"ids": [...], "at": "..."} 或 None."""
    if not prev or not isinstance(prev.get("ids"), list):
        return "这是头一回出表，没有上一回可比。"
    now, old = set(_ids(items)), set(prev["ids"])
    return f"跟上一回出表（{prev.get('at', '')}）比：清掉 {len(old - now)} 件、新加 {len(now - old)} 件。"


def render(text, today=None, extra_tail="", prev=None, style="table"):
    """给她看的表只摆 做到一半 + ①近一周 + ②近两周逾期; ③和拿不准只留一句件数(本子里照样全在)."""
    today = today or datetime.date.today()
    items = parse(text, today.year)
    if not items:
        return ""
    g = groups(items, today)
    short = {"half": "做到一半", "1": "①近一周", "2": "②近两周逾期", "3": "③三周以上", "unsure": "拿不准"}
    out = [f"【待办表·今天 {today.isoformat()} {wday(today)}】做到一半 {len(g['half'])} 件｜①近一周 {len(g['1'])} 件｜②近两周逾期 {len(g['2'])} 件｜"
           f"③三周以上 {len(g['3'])} 件（不摆）｜拿不准 {len(g['unsure'])} 件（不摆）。{compare_line(items, prev)}",
           "一件一行，最新的在上；列：编号｜日期（头一回记）｜事件｜备注｜钩子（凭它能翻回原话）" if style != "narrow"
           else "窄样式，最新的在上；头一行：编号｜日期（头一回记）｜事件，下面缩进是备注和钩子"]
    for k in ("half", "1", "2"):
        rows = g[k]
        out.append("")
        out.append(f"【{block_title(k, today)}】{len(rows)} 件")
        if not rows:
            out.append("（没有）")
            continue
        out.extend(table_lines(rows, style))
    out.append("")
    out.append(f"③三周以上还有 {len(g['3'])} 件（不摆，月底一起过）" + (f"；拿不准是否同一件还有 {len(g['unsure'])} 件（不摆，在待办本里）" if g["unsure"] else ""))
    out.append(f"共 {len(items)} 件（{'、'.join(f'{short[k]} {len(g[k])}' for k, _ in BLOCKS)}）")
    return "\n".join(out) + "\n" + extra_tail


def snapshot(items, today):
    return {"ids": _ids(items), "at": datetime.datetime.now().strftime("%m-%d %H:%M"), "day": today.isoformat()}


UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def tmux_panes():
    """→ {窗格号: tmux 会话名(门牌)}; 没有 tmux / 读不了 = {}."""
    import subprocess
    try:
        r = subprocess.run(["tmux", "list-panes", "-a", "-F", "#{pane_id}\t#{session_name}"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return {}
    return dict(ln.split("\t", 1) for ln in r.stdout.splitlines() if "\t" in ln)


def session_of(name, panes=None):
    """--session 给的是门牌名(tmux 会话名)时, 换成那个窗格里最近见到的会话号. 会话号原样返回; 门牌名认不出 = None(绝不拿别的本子顶)."""
    import json
    if not name or UUID_RE.match(name):
        return name
    import engine
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", name)
    seen = engine.seen_dir(False)
    if os.path.isfile(os.path.join(seen, safe + ".json")) or os.path.isfile(engine.state_path(safe, create=False)):
        return name
    panes = tmux_panes() if panes is None else panes
    mine = {p for p, s in panes.items() if s == name}
    best = None
    for f in (os.listdir(seen) if mine and os.path.isdir(seen) else []):
        if not f.endswith(".json"):
            continue
        try:
            with open(os.path.join(seen, f), encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        if d.get("pane") in mine and d.get("sid") and (best is None or float(d.get("at") or 0) > float(best.get("at") or 0)):
            best = d
    return best["sid"] if best else None


def resolve_cfg(sid):
    """→ (cfg, cwd) 按该会话的 seen 记录里的 cwd 和 config 找配置."""
    import json
    import config as cfgmod
    cwd, conf = "", None
    try:
        import engine
        with open(os.path.join(engine.seen_dir(False), re.sub(r"[^A-Za-z0-9_.-]", "_", sid or "") + ".json"), encoding="utf-8") as f:
            d = json.load(f)
        cwd, conf = d.get("cwd") or "", d.get("config") or None
    except (OSError, ValueError, ImportError):
        pass
    old = os.environ.get("VOLUME_BREATH_CONFIG")
    if conf and not old:
        os.environ["VOLUME_BREATH_CONFIG"] = conf
    try:
        return cfgmod.load(cwd or None), cwd
    finally:
        if conf and not old:
            os.environ.pop("VOLUME_BREATH_CONFIG", None)


def view_style(sid):
    """配置 todo_view_style; 读不到 = table."""
    try:
        sid = session_of(sid) if sid else sid
        cfg, _ = resolve_cfg(sid)
        return cfg.get("todo_view_style") or "table"
    except Exception:
        return "table"


def resolve_books(sid):
    """→ (待办本路径|None, 完结本路径|None)."""
    import vb_audit
    if sid:
        sid = session_of(sid)
        if sid is None:
            return None, None
    cfg, cwd = resolve_cfg(sid)
    if cfg.get("todo_book"):
        return os.path.expanduser(cfg["todo_book"]), os.path.expanduser(cfg["todo_done"]) if cfg.get("todo_done") else None
    b = vb_audit.books_for(cfg, cwd)
    return (b["todo"], b.get("done")) if b.get("exists") else (None, None)


def resolve_book(sid):
    return resolve_books(sid)[0]


def parse_today(s):
    if not s:
        return datetime.date.today()
    return datetime.date.fromisoformat(s)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default=None)
    ap.add_argument("--book", default=None)
    ap.add_argument("--done", default=None)
    ap.add_argument("--today", default=None, help="试验用: 假装今天是 YYYY-MM-DD")
    ap.add_argument("--no-remind", action="store_true")
    ap.add_argument("--no-save", action="store_true", help="试验用: 不记这回出表的件数(下回不拿它当上一回)")
    ap.add_argument("--new", action="store_true", help="只列上回出表以后新加的行")
    ap.add_argument("--narrow", action="store_true", help="窄样式(终端里不折行): 事件截短, 备注和钩子换行缩进")
    ap.add_argument("--wide", action="store_true", help="表格样式(配置了 narrow 时用)")
    ns = ap.parse_args(argv)
    if not ns.book and ns.session and session_of(ns.session) is None:
        print(f"认不出 --session {ns.session} 是哪个会话(不是会话号, 也没找到这个门牌名的窗)，不拿别的本子顶。用会话号或 --book 指本子。")
        return 1
    book = ns.book or resolve_book(ns.session)
    if not book or not os.path.isfile(book):
        print("没有找到待办本，没有滚动单可排。")
        return 0
    today = parse_today(ns.today)
    with open(book, encoding="utf-8") as f:
        text = f.read()
    tail = ""
    if not ns.no_remind:
        try:
            import vb_todoroll
            tail = vb_todoroll.reminder_text(book, text, today, ns.session)
        except Exception:      # 提醒只是顺带, 出错不拦表
            tail = ""
    prev, st = None, None
    try:
        import vb_todoroll
        st = vb_todoroll.load_state(book)
        prev = st.get("last_view")
    except Exception:
        pass
    style = "narrow" if ns.narrow else "table" if ns.wide else view_style(ns.session)
    out = render_new(text, today, prev, style) if ns.new else render(text, today, tail, prev, style)
    if ns.new and not prev:
        ns.no_save = True
    if out and st is not None and not ns.no_save:
        try:
            st["last_view"] = snapshot(parse(text, today.year), today)
            vb_todoroll.save_state(book, st)
        except Exception:
            pass
    if not out:
        if any(l.startswith("#") and "滚动单" in l for l in text.split("\n")):      # 0.2.47: 单子在、只是空的
            print("| 待办 |\n|---|\n| 眼下没有没办的事（滚动单是空的） |")
        else:
            print("这个窗的待办本里没有“滚动单”，没有可排的。")
        return 0
    sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
