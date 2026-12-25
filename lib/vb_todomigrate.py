#!/usr/bin/env python3
"""0.2.38 呼吸开工时认出老样子的待办本(没有"滚动单"那一节), 自动升成滚动本.
做法: 一条一张卡(T-0001…)摆进滚动单, 原本整份一字不改接在末尾【附录】里; 换之前逐条对账(每一条都要有去处, 漏对 0),
再用 todo-view 的读法把卡读回来核一遍; 全过才备份、写对照表、原子换上. 任何一步不过 = 原本一个字节不动, 只把原因告诉窗主.
只认事实不编: 事件是原行照抄(太长就截, 全文在附录), 日期是原行里写的(没写的按迁的那天记并标明), 钩子是原行里的引号原话."""
import datetime
import os
import re

import vb_audit
import vb_todoview as V

EVENT_MAX = 110
EXTS = ("", ".md", ".markdown", ".txt")
HEAD_RE = V.HEAD_RE
APPENDIX_HEAD = "# 【附录·迁卡前原本子（{day} 自动升滚动本时整段下移，一字未改）】"
LIST_RE = re.compile(r"^(\s*)(?:[-*+]|\d{1,3}[a-z]{0,3}[.、)）]|[（(]\d{1,3}[)）]|[A-Z]\d{1,3}[.、])(?:\s+|(?<=、))(.*)$")
BOX_RE = re.compile(r"^\[([ xX/\-~])\]\s*(.*)$")
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
DONE_HEAD_RE = re.compile(r"完结|已办|已完成|已关|归档|作废|\b(?:done|completed|archived?)\b", re.I)
NOTODO_HEAD_RE = re.compile(r"规矩|速查|说明|过程|附录|随身非待办|\b(?:rules|notes|appendix)\b", re.I)
BOX_HEAD_RE = re.compile(r"附录|完结本|归档|\b(?:appendix|archive)\b", re.I)
DONE_MARK_RE = re.compile(r"^[\s*_>]*(?:✅|☑|✔)")
STRUCK_RE = re.compile(r"^\s*~~.*~~\s*$")
HALF_RE = re.compile(r"做到一半|进行中|在做|in progress", re.I)
ISO_RE = re.compile(r"(?<!\d)(20\d\d)[-/年](\d{1,2})[-/月](\d{1,2})日?(?!\d)(?:\s*(?:周[一二三四五六日天])?\s*(\d{1,2}:\d\d))?")
MD_RE = re.compile(r"(?<![\dA-Za-z.\-/#])(?:(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(?![\dA-Za-z.\-])|(\d{1,2})月(\d{1,2})日)(?:\s*(?:周[一二三四五六日天])?\s*(\d{1,2}:\d\d))?")
MMDD_RE = re.compile(r"(?<![\dA-Za-z.\-/#:])(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?![\dA-Za-z])(?=\s*(?:\d{1,2}:\d|她|他|我|[（(]))(?:\s*(\d{1,2}:\d\d))?")
HEAD_MMDD_RE = re.compile(r"(?<![\dA-Za-z.\-/#:_])(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?![\dA-Za-z_])")      # 只给小标题用("候你拍板(0925拍板族)")
QUOTE_RE = re.compile(r"「([^」]{2,})」|“([^”]{2,})”|\"([^\"]{6,})\"")
WAIT_RES = (re.compile(r"等谁[：:]\s*([^｜|；;。\n]{1,30})"), re.compile(r"(?<![一-鿿])等[：:]\s*([^｜|；;。\n]{1,30})"))
NEXT_RE = re.compile(r"(?:下一步|next)[：:]\s*([^｜|\n]{1,60})", re.I)
TID_RE = re.compile(r"T-(\d+)")
FUTURE_DAYS = 60      # 不带年份的日期: 取离升本那天最近、且最多晚它这么多天的那一年
ANCHOR_LEN = 20
NOW_RE = re.compile(r"^(?:做到哪|where we are\b)", re.I)
RULE_LINE_RE = re.compile(r"^(?:记账)?规矩")
KEEP_HEAD_RE = re.compile(r"做到哪|规矩|速查|铁律|须知|\b(?:rules|where we are)\b", re.I)
DROP_HEAD_RE = re.compile(r"过程|说明|附录|\b(?:appendix|notes)\b", re.I)
LEAD_RE = re.compile(r"^[>#\-*+\s🔴📌🧭⭐]+")


class Refused(Exception):
    """这本迁不了(原因写给窗主看)."""


def is_new_style(text):
    return any((m := HEAD_RE.match(ln)) and "滚动单" in m.group(2) for ln in text.split("\n"))


def find_dates(s, today, head=False):
    """→ [(date, 'HH:MM'|'')], 只收认得准的写法. 不带年份的取离 today 最近且不晚于 today+60 天的那年; 晚于 today 的照实返回(期限), 由调用方分开用."""
    out = []

    def add(y, m, d, tm):
        xs = []
        for yy in [y] if y else [today.year - 1, today.year, today.year + 1]:
            try:
                xs.append(datetime.date(yy, int(m), int(d)))
            except ValueError:
                pass
        xs = [x for x in xs if x.year >= 2000 and (x - today).days <= FUTURE_DAYS]
        if xs:
            out.append((min(xs, key=lambda x: abs((x - today).days)), tm or ""))

    for g in ISO_RE.finditer(s):
        add(int(g.group(1)), g.group(2), g.group(3), g.group(4))
    rest = ISO_RE.sub(" ", s)
    for g in MD_RE.finditer(rest):
        add(None, g.group(1) or g.group(3), g.group(2) or g.group(4), g.group(5))
    for g in MMDD_RE.finditer(rest):
        add(None, g.group(1), g.group(2), g.group(3))
    if head:
        for g in HEAD_MMDD_RE.finditer(rest):
            add(None, g.group(1), g.group(2), "")
    return out


def scan(text):
    """→ (items, prose). item: line(1 起) body sub[] head(所在各级标题) mark(勾选框字符|None) table(bool). prose: 不是条目也不是条目续行的正文行号."""
    lines = text.split("\n")
    items, prose, heads = [], [], []
    cur, fence = None, False
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith("```") or s.startswith("~~~"):
            fence = not fence
            if cur:
                cur["sub"].append(ln)
            continue
        if fence:
            if cur:
                cur["sub"].append(ln)
            continue
        h = HEAD_RE.match(ln)
        if h:
            lvl = len(h.group(1))
            heads = [x for x in heads if x[0] < lvl] + [(lvl, h.group(2))]
            cur = None
            continue
        if not s:
            continue
        if s.startswith("|"):
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if TABLE_SEP_RE.match(ln) or TABLE_SEP_RE.match(nxt):
                cur = None
                continue
            body = "｜".join(c.strip() for c in s.strip("|").split("|") if c.strip())
            if body:
                items.append({"line": i + 1, "body": body, "sub": [], "head": [t for _, t in heads], "mark": None, "table": True})
            cur = None
            continue
        m = LIST_RE.match(ln)
        if m and (len(m.group(1).expandtabs(4)) < 2 or cur is None) and not s.startswith(">"):
            body, mark = m.group(2).strip(), None
            b = BOX_RE.match(body)
            if b:
                mark, body = b.group(1), b.group(2).strip()
            if not body:
                continue
            cur = {"line": i + 1, "body": body, "sub": [], "head": [t for _, t in heads], "mark": mark, "table": False}
            items.append(cur)
            continue
        if cur is not None and ln[:1] in (" ", "\t"):
            cur["sub"].append(ln)
            continue
        cur = None
        if not s.startswith(">") and not set(s) <= set("-=═─*_ "):
            prose.append(i + 1)
    return items, prose


def skip_reason(it):
    """不立卡的理由; None = 立卡."""
    open_child = any(re.match(r"^\s*(?:[-*+]|\d+[.、])\s+\[[ /]\]", x) for x in it["sub"])
    done = it["mark"] in ("x", "X") or DONE_MARK_RE.match(it["body"]) or STRUCK_RE.match(it["body"])
    if done and not open_child:
        return "原行自己标了办完/划掉"
    for k, h in enumerate(it["head"]):
        name = re.sub(r"[（(].*?(?:[）)]|$)|#\S+", " ", h)      # 括号里的说明和 # 指路不算节名("增账(…旧写法见 #过程…)"不是过程节)
        if k < len(it["head"]) - 1 and not BOX_HEAD_RE.search(name):
            continue      # 上层标题只有"附录/完结/归档"这种大筐才管到子节; "随身非待办"下面另起的小节照常立卡
        if DONE_HEAD_RE.search(name):
            return f"在“{h[:30]}”这一节(办完/归档类)"
        if NOTODO_HEAD_RE.search(name):
            return f"在“{h[:30]}”这一节(规矩/说明/过程类, 不是待办)"
    return None


def _clean(s):
    return re.sub(r"\s+", " ", s.replace("|", "｜")).strip()


def _cut(s, n):
    s = _clean(s)
    return s if len(s) <= n else s[:n].rstrip() + "…"


def card(it, today):
    body = it["body"]
    whole = "\n".join([body] + it["sub"])
    event, wait, nxt = body, "", ""
    parts = [p.strip() for p in body.split("｜")]
    if len(parts) >= 5 and len(parts[0]) <= 24 and find_dates(parts[0], today):      # 插件自建本的格式: 时间｜内容｜到哪｜下一步｜等谁
        event, nxt, wait = parts[1], parts[3], parts[4]
    elif len(parts) > 1 and parts[1].startswith(("到哪", "下一步", "等")):
        event = parts[0]
    w, n = next(filter(None, (r.search(whole) for r in WAIT_RES)), None), NEXT_RE.search(whole)
    wait = wait or (w.group(1) if w else "")
    nxt = nxt or (n.group(1) if n else "")
    found = find_dates(whole, today)
    due = min((d for d, _ in found if d > today), default=None)      # 将来的日期是期限, 不算"记过/动过的日子"
    dates = [x for x in found if x[0] <= today]
    own = bool(dates)
    if not dates:
        for h in reversed(it["head"]):
            dates = [x for x in find_dates(h, today, head=True) if x[0] <= today]
            if dates:
                break
    first = min(dates, key=lambda x: x[0]) if dates else (today, "")
    last = max(dates, key=lambda x: x[0]) if dates else (today, "")
    q = QUOTE_RE.search(whole)
    return {"event": _cut(event, EVENT_MAX) or "（空行）", "wait": _cut(wait, 30), "next": _cut(nxt, 60),
            "first": first, "last": last, "due": due, "dated": bool(dates), "own_date": own,
            "quote": _cut(next(g for g in q.groups() if g), 60) if q else "",
            "half": it["mark"] in ("/", "-") or "🔄" in body or any(HALF_RE.search(h) for h in it["head"])}


def keep_top(lines):
    """老本子里窗主常读、醒来"读到附录为止"也得看到的: "做到哪/下一步"那一行、规矩速查节. 原样抄到新本子最上面(附录里照旧一字不动)."""
    heads, fence = [], set()
    infence = False
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith(("```", "~~~")):
            infence = not infence
            fence.add(i)
        elif infence:
            fence.add(i)
        else:
            m = HEAD_RE.match(ln)
            if m:
                heads.append((i, len(m.group(1)), re.sub(r"[（(].*?(?:[）)]|$)|#\S+", " ", m.group(2))))
    take, path = set(), []
    for k, (i, lvl, name) in enumerate(heads):
        path = [x for x in path if x[0] < lvl]
        boxed = any(BOX_HEAD_RE.search(n) for _, n in path)
        path.append((lvl, name))
        if boxed or BOX_HEAD_RE.search(name) or DROP_HEAD_RE.search(name) or DONE_HEAD_RE.search(name) or not KEEP_HEAD_RE.search(name):
            continue
        # 一级标题常是整本的大题目: 只抄到下一个标题为止, 免得把整本抄上来
        end = next((j for j, l, _ in heads[k + 1:] if l <= lvl or lvl == 1), len(lines))
        take.update(range(i, end))
    boxed, first_sub = [], True
    for i, ln in enumerate(lines):
        m = None if i in fence else HEAD_RE.match(ln)
        if m:
            boxed = [x for x in boxed if x[0] < len(m.group(1))] + [(len(m.group(1)), bool(BOX_HEAD_RE.search(m.group(2))))]
            if len(m.group(1)) > 1:
                first_sub = False
        if i in fence or ln[:1] in (" ", "\t") or any(b for _, b in boxed):
            continue
        s = LEAD_RE.sub("", ln)
        if NOW_RE.match(s) or (first_sub and ln.startswith(">") and RULE_LINE_RE.match(s)):
            take.add(i)
    out, prev = [], None
    for i in sorted(take):
        if prev is not None and i != prev + 1:
            out.append("")
        out.append(lines[i])
        prev = i
    while out and not out[-1].strip():
        out.pop()
    return out


def anchor(body, lines):
    """原行开头 20 字(撞行就加长): 在附录里搜得到, 上面插多少行都不偏."""
    piece = re.split(r"[|｜]", body)[0].strip() or body
    n = ANCHOR_LEN
    while n < len(piece) and sum(piece[:n] in ln for ln in lines) > 1:
        n += 10
    return piece[:n].rstrip()


def empty_rolling(text, day):
    out = [text.rstrip("\n"), "", f"## 🔁 滚动单（{day} 空本子补上的一节；每件没办的只占一行，固定编号，同一件不重复记）", "",
           "> 出表：breath todo-view；办掉/定期限/作废：breath todo-roll mark。新的一件从 T-0001 起编号，写进下面的表里。", ""]
    for head in ("### ① 做到一半", "### ② 这一周（一周内有动静）", "### ③ 一到两周没动", "### ④ 两周以上没动"):
        out += [head, "", "（眼下没有）", ""]
    return "\n".join(out)


def build(text, today=None):
    """老本子 → (新本子全文, 对账 dict). 不碰磁盘. 对不上抛 Refused."""
    today = today or datetime.date.today()
    day = today.isoformat()
    text_n = text.replace("\r\n", "\n")
    items, prose = scan(text_n)
    if not items:
        if prose:
            raise Refused("认不出一条一条的待办(要列表、勾选框、编号或表格行)")
        info = {"items": [], "cards": [], "skipped": [], "prose": []}
        if not text_n.strip():
            return None, info
        return empty_rolling(text_n, day), info       # 0.2.47: 只有抬头的空本也补一节空滚动单, 原文一字不动
    cards, skipped = [], []
    for it in items:
        why = skip_reason(it)
        if why:
            skipped.append((it, why))
        else:
            cards.append((it, card(it, today)))
    base = max([int(x) for x in TID_RE.findall(text_n)] or [0])
    cards.sort(key=lambda x: (x[1]["first"][0], x[0]["line"]))
    for k, (_, c) in enumerate(cards):
        c["id"] = f"T-{base + k + 1:04d}"

    src = text_n.split("\n")
    title = next((ln for ln in src if ln.strip()), "")
    title = title if title.startswith("# ") and "附录" not in title else "# 待办本"
    groups = [("### ① 做到一半", lambda c: c["half"]),
              ("### ② 这一周（一周内有动静）", lambda c: not c["half"] and (today - c["last"][0]).days < 7),
              ("### ③ 一到两周没动", lambda c: not c["half"] and 7 <= (today - c["last"][0]).days < 14),
              ("### ④ 两周以上没动", lambda c: not c["half"] and (today - c["last"][0]).days >= 14)]
    gap = next((ln for ln in src if ln.startswith("#") and "呼吸核出漏记" in ln), None)

    top_keep = keep_top(src)

    def assemble():
        out = [title, ""]
        if top_keep:
            out += ["> 下面到滚动单之前的几段是从老本子原样搬上来的（附录里也原样留着）；往后改这里。", ""] + top_keep + [""]
        out += [f"## 🔁 滚动单（{day} 自动从老本子升上来；每件没办的只占一行，固定编号，同一件不重复记）", "",
               "> 出表：breath todo-view；办掉/定期限/作废：breath todo-roll mark。新的一件接着往下编号，写进下面的表里。迁卡前的原本子一字未改，在末尾【附录】。", ""]
        for head, pick in groups:
            rows = sorted((x for x in cards if pick(x[1])), key=lambda x: (x[1]["last"][0], x[1]["id"]), reverse=True)
            out += [head, ""]
            if not rows:
                out += ["（眼下没有）", ""]
                continue
            out += ["| 编号 | 事件 | 头一回记 | 最近动静 | 等谁 | 下一步 | 出处 | 钩子 |", "|---|---|---|---|---|---|---|---|"]
            for it, c in rows:
                fd, tm = c["first"]
                first = fd.isoformat() + (f" {tm}" if tm else "")
                extra = "" if c["dated"] else " 原本没记日期，按升本那天记 |"
                where = f"附录里搜⟦{anchor(it['body'], src)}⟧"
                due = f" 期限：{c['due'].isoformat()} |" if c["due"] else ""
                hook = f"原话「{c['quote']}」（{where}）" if c["quote"] else f"原本子{where}"
                out.append(f"| {c['id']} | {c['event']} | 头一回记：{first} | 最近动静：{c['last'][0].isoformat()} | 等：{c['wait'] or '没写'} | "
                           f"下一步：{c['next'] or '没写'} |{due}{extra} 出处：{where} | 钩子：{hook} |")
            out.append("")
        out += ["### ⑤ 拿不准", "", "（眼下没有）", ""]
        if gap:
            out += ["# " + gap.lstrip("#").strip(), "> 新核出的漏记落这里；归位就编号进上面滚动单。迁卡前那批原行在附录里。", ""]
        out += [APPENDIX_HEAD.format(day=day), ""]
        return "\n".join(out) + "\n"

    top = assemble()
    shift = top.count("\n")
    new = top + text_n

    # —— 对账: 过不了就不换 ——
    carded = {it["line"] for it, _ in cards}
    passed = {it["line"] for it, _ in skipped}
    missing = [it["line"] for it in items if (it["line"] in carded) == (it["line"] in passed)]
    if missing:
        raise Refused(f"对账有 {len(missing)} 条没有去处(老本子第 {missing[:5]} 行)")
    if not new.endswith(text_n):
        raise Refused("附录里的原文跟老本子对不上")
    back = sorted(x["id"] for x in V.parse(new, today.year) if x["id"])
    want = sorted(c["id"] for _, c in cards)
    if back != want:
        raise Refused(f"卡读回来对不上(写了 {len(want)} 张, 读出 {len(back)} 张)")
    new_lines = new.split("\n")
    for it, _ in cards + skipped:
        if new_lines[it["line"] - 1 + shift] != src[it["line"] - 1]:
            raise Refused(f"老本子第 {it['line']} 行在附录里对不上")
    return new, {"items": items, "cards": cards, "skipped": skipped, "prose": prose, "shift": shift}


def table_md(book, text, info, today):
    src = text.replace("\r\n", "\n").split("\n")
    where = {it["line"]: c["id"] for it, c in info["cards"]}
    where.update({it["line"]: "不立卡：" + why for it, why in info["skipped"]})
    out = [f"# 待办本自动升滚动本·对照表（{today.isoformat()}）", "", f"本子：{book}",
           f"认出 {len(info['items'])} 条：立卡 {len(info['cards'])}、不立卡 {len(info['skipped'])}、漏对 0。原本子一行不删，整段在新本子末尾【附录】。", "",
           "| 老行号 | 去处 | 现行号 | 原行开头 |", "|---|---|---|---|"]
    for n in sorted(where):
        out.append(f"| {n} | {_clean(where[n])} | {n + info['shift']} | {_cut(src[n - 1], 50)} |")
    out += ["", f"## 没当成条目的正文行（{len(info['prose'])} 行，原样在附录；里面要是有没办的事，手工添一张卡）", ""]
    out += [f"- 老行 {n} → 现行 {n + info['shift']}：{_cut(src[n - 1], 60)}" for n in info["prose"]]
    return "\n".join(out) + "\n"


def _new_file(path, data, mode):
    """排他新建(已有同名的不盖, 后面加 _2 _3…) → 实际路径."""
    root, ext = (path, "") if ".bak_" in path else os.path.splitext(path)
    k, p = 1, path
    while True:
        try:
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        except FileExistsError:
            k += 1
            p = f"{root}_{k}{ext}"
            continue
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        return p


def migrate_book(book, today=None):
    """→ {"status": "ok"|"new"|"empty"|"busy"|"failed", ...}. 只有 ok 改了本子. 不抛."""
    today = today or datetime.date.today()
    book = os.path.realpath(os.path.expanduser(book))
    r = {"status": "failed", "book": book}
    fds = None
    try:
        if os.path.splitext(book)[1].lower() not in EXTS:
            return {**r, "status": "empty"}
        with open(book, "rb") as f:
            old = f.read()
        text = old.decode("utf-8")
        if is_new_style(text):
            return {**r, "status": "new"}
        new, info = build(text, today)
        if new is None:
            return {**r, "status": "empty"}
        fds, why = vb_audit.try_lock({"todo": book})
        if fds is None:
            return {**r, "status": "busy", "why": why}
        st = os.stat(book)
        mode = st.st_mode & 0o7777
        day = today.strftime("%Y%m%d")
        backup = _new_file(f"{book}.bak_{day}", old, mode)
        table = _new_file(f"{os.path.splitext(book)[0]}.对照表_{day}.md", table_md(book, text, info, today).encode("utf-8"), mode)
        tmp = f"{book}.{os.getpid()}.migrate.tmp"
        out = new.encode("utf-8")
        with open(tmp, "wb") as f:
            f.write(out)
        os.chmod(tmp, mode)
        with open(book, "rb") as f:
            if f.read() != old:
                os.unlink(tmp)
                raise Refused("迁的当口本子又被改过, 这回先不换")
        os.replace(tmp, book)
        return {**r, "status": "ok", "backup": backup, "table": table, "cards": len(info["cards"]), "skipped": len(info["skipped"])}
    except Refused as ex:
        return {**r, "why": str(ex)}
    except UnicodeDecodeError:
        return {**r, "why": "本子不是 UTF-8 文字"}
    except Exception as ex:
        return {**r, "why": f"{type(ex).__name__}: {ex}"}
    finally:
        vb_audit.unlock(fds)
