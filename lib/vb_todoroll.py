#!/usr/bin/env python3
"""0.2.37 breath todo-roll: 待办表的"滚法", 程序管, 不靠脑子.
  周三、周六: 提醒窗跟她核 ②近两周逾期, 每回处理 5 件(办掉/定期限/作废); 选出的处理不了就挂账换下一件, 凑够 5 件.
  每回处理满 5 件后: 程序自动从③里挑最老的 5 件往②里滚(给那件打上 `提到：②（日期）`; 表按这个标记排, 行不搬位置, 免得搬丢), 一天一回, ②一圈一圈转; ②里能核的不够 5 件时 pick 也会先从③补.
  挂着·等谁: mark --how hold --who X 给那行加 `挂着：X`, pick 和自动滚都跳过它; 等的人回了 mark --how unhold 拿掉.
  每月月底: 提醒窗跟她把③整块过一遍: 每件要么提到①或②, 要么作废(作废=整行挪进完结本, 写"她 某日 作废"+说法), 要有说法.
命令: breath todo-roll pick | mark --id T-x --how done|due|void|park | up --id T-x --to 1|2 --why 说法 | status   (都可带 --session SID 或 --book/--done, --today 试验用)
只有 pick(自动提) / mark / up 会改待办本(整行原位改一格、或整行挪进完结本, 原子写); 表和提醒只读."""
import datetime
import hashlib
import json
import os
import re
import sys

import vb_todoview as V

PER_ROUND = 5
PARK_DAYS = 14
WEEKLY = (2, 5)           # 周三、周六


def _state_file(book):
    d = os.environ.get("VB_TODO_ROLL_STATE")
    if not d:
        import engine
        d = engine.state_dir()
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "todo_roll_" + hashlib.sha1(os.path.abspath(book).encode()).hexdigest()[:10] + ".json")


def load_state(book):
    try:
        with open(_state_file(book), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(book, st):
    p = _state_file(book)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def last_day(d):
    nxt = d.replace(day=28) + datetime.timedelta(days=4)
    return (nxt - datetime.timedelta(days=nxt.day)).day


def is_weekly(today):
    return today.weekday() in WEEKLY


def is_month_end(today):
    return today.day >= last_day(today) - 2


def pickable(items, today):
    """② 里今天能拿出来核的: 不是做到一半、没有未到的期限、没有 14 天内的挂账."""
    out = []
    for it in items:
        if V.bucket(it, today) != "2":
            continue
        if it["hold"]:
            continue
        if it["due"] and it["due"] > today:
            continue
        if it["park"] and (today - it["park"]).days < PARK_DAYS:
            continue
        out.append(it)
    out.sort(key=lambda x: V.sort_key(x))      # 最老的在前
    return out


def month_pending(items, today, st):
    done = set((st.get("month") or {}).get(today.strftime("%Y-%m"), []))
    return [it for it in items if V.bucket(it, today) == "3" and it["id"] not in done]


def cmd_prefix(sid, book=None):
    breath = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "breath")
    return f"python3 {breath} todo-roll"


def _sess_arg(sid, book):
    return f" --session {sid}" if sid else (f" --book {book}" if book else "")


def reminder_text(book, text, today, sid=None):
    """表末尾接的提醒段(只读). 周三周六且今天还没处理满 5 件 / 月底且③还有没过的 → 有话; 否则空串."""
    items = V.parse(text, today.year)
    if not items:
        return ""
    st = load_state(book)
    sa = _sess_arg(sid, book)
    out = []
    if is_weekly(today):
        h = int((st.get("handled") or {}).get(today.isoformat(), 0))
        if h < PER_ROUND:
            out.append(f"\n【滚单提醒·今天{V.wday(today)}】到了跟她核②“近两周逾期”的日子：每回处理 {PER_ROUND} 件（办掉 / 定期限 / 作废），今天已处理 {h} 件、还差 {PER_ROUND - h} 件。"
                       f"先跑 {cmd_prefix(sid)} pick{sa} ，它给你今天要核的那几件和每件怎么记；选出的她说处理不了，就记挂账换下一件，凑够 {PER_ROUND} 件；在等别人的记 `mark --how hold --who 谁`。处理满 {PER_ROUND} 件，程序自己从③里把最老的 {PER_ROUND} 件滚进②。")
    if is_month_end(today):
        left = month_pending(items, today, st)
        if left:
            out.append(f"\n【月底整理·今天{V.wday(today)}】到了把③“三周以上未处理”整块跟她过一遍的日子：还有 {len(left)} 件没过。每件要么提到①或②、要么作废，都要有说法。"
                       f"先跑 {cmd_prefix(sid)} status{sa} 看哪些没过，每件定了就记：提上去 `up --id T-xxxx --to 1或2 --why 说法`；作废 `mark --id T-xxxx --how void --why 说法`。")
    return "\n".join(out) + ("\n" if out else "")


# ───────────────────────── 改本子(只改一格 / 整行挪走) ─────────────────────────

def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read().split("\n")


def _write(path, lines):
    tmp = path + ".tmp_todoroll"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    os.replace(tmp, path)


def set_field(line, key, value):
    """表格行或 ｜ 分隔的条, 把 `key：…` 这一格换成 `key：value`(没有就加在最后); 其余原样."""
    new = f"{key}：{value}"
    if re.match(r"^\s*\|", line):
        body = line.strip()
        body = body[1:-1] if body.endswith("|") else body[1:]
        cells = [c.strip() for c in body.split("|")]
        cells = [c for i, c in enumerate(cells) if c or i == 0]
        for i, c in enumerate(cells):
            if re.sub(r"[（(].*?[）)]", "", c.split("：")[0]).strip() == key and "：" in c:
                cells[i] = new
                break
        else:
            cells.append(new)
        return "| " + " | ".join(cells) + " |"
    parts = line.split("｜")
    for i, c in enumerate(parts[1:], 1):
        if re.sub(r"[（(].*?[）)]", "", c.split("：")[0]).strip() == key and "：" in c:
            parts[i] = new
            break
    else:
        parts.append(new)
    return "｜".join(parts)


def remove_field(line, key):
    """把 `key：…` 这一格拿掉(没有就原样)."""
    def is_key(c):
        return re.sub(r"[（(].*?[）)]", "", c.split("：")[0]).strip() == key and "：" in c
    if re.match(r"^\s*\|", line):
        body = line.strip()
        body = body[1:-1] if body.endswith("|") else body[1:]
        cells = [c.strip() for c in body.split("|")]
        cells = [c for i, c in enumerate(cells) if (c or i == 0) and not is_key(c)]
        return "| " + " | ".join(cells) + " |"
    parts = line.split("｜")
    return "｜".join(c for i, c in enumerate(parts) if i == 0 or not is_key(c))


def _find(items, tid):
    for it in items:
        if it["id"] == tid:
            return it
    return None


def append_done(done, row, how, today, why=""):
    if not done:
        raise SystemExit("没有完结本路径(--done 或配置里的 todo_done)，不敢挪。")
    os.makedirs(os.path.dirname(os.path.abspath(done)), exist_ok=True)
    head = f"## 〔滚单处理 {today.isoformat()}〕"
    old = open(done, encoding="utf-8").read() if os.path.isfile(done) else ""
    last_h = next((ln for ln in reversed(old.split("\n")) if ln.startswith("## ")), "")
    with open(done, "a", encoding="utf-8") as f:
        if old and not old.endswith("\n"):
            f.write("\n")
        if last_h != head:
            f.write("\n" + head + "\n")
        f.write(row.rstrip("\n") + "\n")
        f.write(f"  ↳ 她 {today.isoformat()} {V.wday(today)} {how}" + (f"（说法：{why}）" if why else "") + "\n")


def promote_from_3(book, items, today, need):
    """②里能处理的不够 need 件时, 从③里挑最老的往②里提(逐件打 提到：②（日期）). 返回提了哪些."""
    items = [it for it in items if not it["hold"]]
    cand = [it for it in items if V.bucket(it, today) == "3" and it["first"] is not None]
    cand.sort(key=lambda x: V.sort_key(x))
    cand += sorted((it for it in items if V.bucket(it, today) == "3" and it["first"] is None), key=lambda x: x["id"])
    got = []
    if need <= 0 or not cand:
        return got
    lines = _read(book)
    for it in cand[:need]:
        lines[it["line"] - 1] = set_field(lines[it["line"] - 1], "提到", f"②（{today.isoformat()}）")
        got.append(it)
    _write(book, lines)
    return got


def ensure_roll(book, today, st):
    """今天处理满 PER_ROUND 件后, 每回(一天一次)从③挑最老的 PER_ROUND 件滚进②, ②一圈一圈转. 返回提了哪些(今天已滚过/没满 → [])."""
    h = int((st.get("handled") or {}).get(today.isoformat(), 0))
    if h < PER_ROUND or today.isoformat() in (st.get("rolled") or {}):
        return []
    items = V.parse(open(book, encoding="utf-8").read(), today.year)
    got = promote_from_3(book, items, today, PER_ROUND)
    st.setdefault("rolled", {})[today.isoformat()] = [m["id"] for m in got]
    save_state(book, st)
    return got


def md_rows(items):
    out = ["| 编号 | 日期 | 事件 | 备注 | 钩子 |", "|---|---|---|---|---|"]
    out.extend(V.row_md(it) for it in items)
    return "\n".join(out)


def cmd_pick(book, today, sid, n=None):
    text = open(book, encoding="utf-8").read()
    items = V.parse(text, today.year)
    st = load_state(book)
    h = int((st.get("handled") or {}).get(today.isoformat(), 0))
    want = (n or PER_ROUND) - h
    if want <= 0:
        print(f"今天已处理 {h} 件，够 {n or PER_ROUND} 件了，不用再核。")
        got = ensure_roll(book, today, st)
        if got:
            print(f"（程序已从③里把最老的 {len(got)} 件滚进②：{'、'.join(m['id'] for m in got)}）")
        return 0
    pk = pickable(items, today)
    moved = []
    if len(pk) < want:
        moved = promote_from_3(book, items, today, want - len(pk))
        if moved:
            text = open(book, encoding="utf-8").read()
            items = V.parse(text, today.year)
            pk = pickable(items, today)
    sel = pk[:want]
    cp = cmd_prefix(sid) + _sess_arg(sid, book)
    print(f"【滚单·今天{V.wday(today)}核②】今天已处理 {h} 件，再核 {len(sel)} 件（最老的在前）：")
    if moved:
        print(f"（②里能处理的不够，程序已从③里把最老的 {len(moved)} 件提到②：{'、'.join(m['id'] for m in moved)}）")
    if not sel:
        print("（②和③都没有能核的了。）")
        return 0
    print(md_rows(sel))
    print(f"\n每件跟她过，她定了就记（记完这件才算一件）：\n"
          f"  办掉：{cp} mark --id T-xxxx --how done\n"
          f"  定期限：{cp} mark --id T-xxxx --how due --due YYYY-MM-DD\n"
          f"  作废：{cp} mark --id T-xxxx --how void --why 说法\n"
          f"  在等别人（等人回了用 --how unhold）：{cp} mark --id T-xxxx --how hold --who 谁\n"
          f"  她说现在处理不了：{cp} mark --id T-xxxx --how park   （挂账 {PARK_DAYS} 天不再选它；记完再跑一回 pick 换下一件，凑够 {n or PER_ROUND} 件）")
    return 0


def cmd_mark(book, done, today, tid, how, due, why, sid, who=""):
    text = open(book, encoding="utf-8").read()
    items = V.parse(text, today.year)
    it = _find(items, tid)
    if it is None:
        print(f"待办表里没有 {tid}。")
        return 1
    lines = _read(book)
    ln = it["line"] - 1
    st = load_state(book)
    if how == "park":
        lines[ln] = set_field(lines[ln], "挂账", today.isoformat())
        _write(book, lines)
        print(f"{tid} 记了挂账（{PARK_DAYS} 天内不再选它）。不算处理。")
        return 0
    if how == "hold":
        if not who:
            print("挂着要带 --who 等谁")
            return 1
        lines[ln] = set_field(lines[ln], "挂着", who)
        _write(book, lines)
        print(f"{tid} 挂着，等 {who}（pick 挑的时候跳过它）。不算处理。")
        return 0
    if how == "unhold":
        lines[ln] = remove_field(lines[ln], "挂着")
        _write(book, lines)
        print(f"{tid} 等的人回了，回到能挑的里。不算处理。")
        return 0
    if how == "due":
        if not due:
            print("定期限要带 --due YYYY-MM-DD")
            return 1
        datetime.date.fromisoformat(due)
        lines[ln] = set_field(lines[ln], "期限", due)
        _write(book, lines)
        msg = f"{tid} 定了期限 {due}（到期前不再选它）。"
    elif how in ("done", "void"):
        label = "办掉" if how == "done" else "作废"
        if how == "void" and not why:
            print("作废要带 --why 说法（要有说法）")
            return 1
        row = lines[ln]
        append_done(done, row, label, today, why)      # 先写完结本, 写成了才从本子里拿走
        del lines[ln]
        _write(book, lines)
        msg = f"{tid} {label}：整行已挪进完结本，本子里拿走了。"
    else:
        print("--how 要是 done / due / void / park / hold / unhold")
        return 1
    h = st.setdefault("handled", {})
    h[today.isoformat()] = int(h.get(today.isoformat(), 0)) + 1
    if how == "void" or how == "done":
        mm = st.setdefault("month", {}).setdefault(today.strftime("%Y-%m"), [])
        if tid not in mm:
            mm.append(tid)
    save_state(book, st)
    print(msg + f" 今天已处理 {h[today.isoformat()]} 件。")
    got = ensure_roll(book, today, st)
    if got:
        print(f"今天处理满 {PER_ROUND} 件了，程序已从③里把最老的 {len(got)} 件滚进②：{'、'.join(m['id'] for m in got)}。")
    return 0


def cmd_up(book, today, tid, to, why, sid):
    if not why:
        print("提上去要带 --why 说法（要有说法）")
        return 1
    if to not in ("1", "2"):
        print("--to 要是 1 或 2")
        return 1
    text = open(book, encoding="utf-8").read()
    items = V.parse(text, today.year)
    it = _find(items, tid)
    if it is None:
        print(f"待办表里没有 {tid}。")
        return 1
    lines = _read(book)
    mark = "①" if to == "1" else "②"
    lines[it["line"] - 1] = set_field(set_field(lines[it["line"] - 1], "提到", f"{mark}（{today.isoformat()}）"), "月核", f"{today.isoformat()} 提到{mark}：{why}")
    _write(book, lines)
    st = load_state(book)
    mm = st.setdefault("month", {}).setdefault(today.strftime("%Y-%m"), [])
    if tid not in mm:
        mm.append(tid)
    save_state(book, st)
    print(f"{tid} 提到{mark}了（说法已记在那一行）。")
    return 0


def cmd_status(book, today, sid):
    text = open(book, encoding="utf-8").read()
    items = V.parse(text, today.year)
    st = load_state(book)
    g = V.groups(items, today)
    h = int((st.get("handled") or {}).get(today.isoformat(), 0))
    print(f"今天 {today.isoformat()} {V.wday(today)}：①{len(g['1'])} 件、②{len(g['2'])} 件（今天能核的 {len(pickable(items, today))} 件）、③{len(g['3'])} 件。")
    print(f"周三周六核②：{'今天是' if is_weekly(today) else '今天不是'}核②的日子，今天已处理 {h}/{PER_ROUND} 件。")
    left = month_pending(items, today, st)
    print(f"月底整理③：{'到日子了' if is_month_end(today) else '还没到月底'}，本月③里还没过的 {len(left)} 件。")
    if is_month_end(today) and left:
        print(md_rows(sorted(left, key=V.sort_key)))
    return 0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="breath todo-roll")
    ap.add_argument("sub", choices=["pick", "mark", "up", "status"])
    ap.add_argument("--session", default=None)
    ap.add_argument("--book", default=None)
    ap.add_argument("--done", default=None)
    ap.add_argument("--today", default=None)
    ap.add_argument("--id", default=None)
    ap.add_argument("--how", default=None)
    ap.add_argument("--due", default=None)
    ap.add_argument("--to", default=None)
    ap.add_argument("--why", default="")
    ap.add_argument("--who", default="")
    ap.add_argument("--n", type=int, default=None)
    ns = ap.parse_args(argv)
    book, done = ns.book, ns.done
    if not book:
        book, d2 = V.resolve_books(ns.session)
        done = done or d2
    if not book or not os.path.isfile(book):
        print("没有找到待办本。")
        return 1
    today = V.parse_today(ns.today)
    if ns.sub == "pick":
        return cmd_pick(book, today, ns.session, ns.n)
    if ns.sub == "status":
        return cmd_status(book, today, ns.session)
    if not ns.id:
        print("要带 --id T-xxxx")
        return 1
    if ns.sub == "mark":
        return cmd_mark(book, done, today, ns.id, ns.how, ns.due, ns.why, ns.session, ns.who)
    return cmd_up(book, today, ns.id, ns.to, ns.why, ns.session)


if __name__ == "__main__":
    sys.exit(main())
