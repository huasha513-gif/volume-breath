#!/usr/bin/env python3
"""0.2.32(分支 46tech/memory-cap-1221) 回忆块封顶: 岔路账 / 小本子 / 指针 / 周记 / 顶. 全部纯函数 + 文件读写, 不调模型(写周记的模型由调用方递进来).
0.2.32 起各开关缺省开(见 config.DEFAULTS); 关掉后 core.assemble_block 拼出的块跟 0.2.31 逐字节相同."""
import datetime
import hashlib
import json
import os
import re
import time

DETOUR_FILE = "detours.jsonl"
WEEKLY_INDEX = "weekly_index.jsonl"
WEEKLY_DIR = "weekly"
ALWAYS_MAX_CHARS = 1500
WEEKLY_MAX_CHARS = 1200
WEEKLY_SETTLE_DAYS = 3
WINDOW_FRACTION = 0.08            # block_cap_tokens 缺省 = 窗口 × 这个比例
DETOUR_KINDS = ("纸条被丢", "纸条改走钩子", "归档跳过", "归档卡住", "核对放过", "兜底接线", "估量差超一成", "背书考没过",
                "核账兵没跑成", "周记写坏", "月记写坏", "季记写坏", "年记写坏", "指针对得软", "小本子超长", "周记被动过", "块超顶", "写卷时撞墙", "接回后补做出错")


def sha(t):
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


# ───────── 岔路账 ─────────
def detour(vol_dir, run, kind, text, need=False):
    """往 <卷册目录>/detours.jsonl 追加一行. 出任何错都不抛(账本不能拦呼吸)."""
    try:
        os.makedirs(vol_dir, exist_ok=True)
        row = {"time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "run": run, "kind": kind, "text": text, "need": bool(need)}
        with open(os.path.join(vol_dir, DETOUR_FILE), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row
    except Exception:
        return None


def detour_rows(vol_dir, run=None):
    p = os.path.join(vol_dir, DETOUR_FILE)
    out = []
    try:
        for l in open(p, encoding="utf-8"):
            if l.strip():
                try:
                    r = json.loads(l)
                except ValueError:
                    continue
                if run is None or r.get("run") == run:
                    out.append(r)
    except OSError:
        pass
    return out


def detour_note(rows):
    """【呼吸·岔路】纸条正文(带换行结尾); 没有岔路返回空串."""
    if not rows:
        return ""
    lines = [f"【呼吸·岔路】这回呼吸程序走了 {len(rows)} 次不是正路的路（记在卷册目录 {DETOUR_FILE}）："]
    for i, r in enumerate(rows, 1):
        lines.append(f"{i}. [{r.get('kind')}] {r.get('text')}" + ("（要管）" if r.get("need") else ""))
    return "\n".join(lines) + "\n"


# ───────── 小本子 ─────────
def always_note(path, max_chars=ALWAYS_MAX_CHARS):
    """返回 (要摆的正文或 None, 原因). 文件原文一字不碰; 超 max_chars / 读不到 = 不摆."""
    if not path:
        return None, None
    try:
        t = open(os.path.expanduser(path), encoding="utf-8").read()
    except FileNotFoundError:
        return None, None
    except OSError as ex:
        return None, f"小本子读不到 {path}: {ex}"
    if not t.strip():
        return None, "小本子是空的"
    if len(t) > max_chars:
        return None, f"小本子 {len(t)} 字, 超过 {max_chars} 字, 这回不摆, 请本人删改"
    return t, None


ALWAYS_HEAD = "〔小本子：我自己写给自己的，永远摆在最前面，程序一字不碰〕"


# ───────── 指针 ─────────
ID_RE = re.compile(r"(?<![A-Za-z0-9])(?:[A-Z]{1,2}\d{1,3}|#\d{2,4}(?:\.\d+)*)(?![0-9])")


def _bare(line):
    return re.sub(r"^[\s\-*•]+", "", line).strip()


def _frags(text, n=6):
    """不重叠的 n 字片段(只取连续汉字/字母数字)."""
    out = []
    for run in re.findall(r"[一-鿿A-Za-z0-9]+", text):
        for i in range(0, len(run) - n + 1, n):
            out.append(run[i:i + n])
    return out


def pointer_basis(item_lines, book, book_lines=None, heads=None):
    """这一件在正本里对得硬吗. 返回 (理由, 编号或None) 或 None.
    ① 行里有编号且正本里有同编号(条头); ② 原行逐字照搬在正本里; ③ 同一行上对上 ≥5 个不重叠的 6 字片段且只对上一处."""
    first = _bare(item_lines[0])
    text = "\n".join(item_lines)
    ids = list(dict.fromkeys(ID_RE.findall(first)))
    if ids and heads is not None:
        for i in ids:
            if i in heads:
                return f"编号 {i}", i
    if len(first) >= 6 and first in book:
        return "原行照搬", None
    bl = book_lines if book_lines is not None else book.split("\n")
    fr = list(dict.fromkeys(_frags(text)))
    if len(fr) >= 5:
        hits = [(sum(1 for g in fr if g in l), k) for k, l in enumerate(bl)]
        good = [h for h in hits if h[0] >= 5]
        if len(good) == 1:
            return f"片段对上 {good[0][0]}/{len(fr)}", None
    return None


def pointer_line(item_lines, num=None, head=12):
    first = _bare(item_lines[0])
    first = ID_RE.sub("", first, count=1).lstrip(" ：:、，,-—·（()）") if num else first
    return "→ 正本" + (f" {num}" if num else "") + f"「{first[:head]}…」"


def unmatched_line(item_lines, head=16):
    """对不上正本的件: 一行, 原行开头十来个字(件号前缀不算); 细节翻原卷."""
    t = _bare(" ".join(l.strip() for l in item_lines if l.strip()))
    t = re.sub(r"^\s*\d+[.、)）]\s*", "", t).lstrip(" ：:、，,-—·*（()）")
    return f"「{t[:head]}…」(翻原卷)"


LM_NEG = ("哭", "崩溃", "失望", "难受", "愤怒", "气", "怕", "慌", "疼", "痛", "骂", "吵", "错", "委屈", "不安")


def weekly_landmark_lines(star_lines, n=2):
    """周记收了以后从那一周目录里带 ★ 又带她原话(她：「…」)、没有难过字眼的行挑最多 n 行, 改成地标行(〔甜〕、去掉星号和归档文件名).
    程序挑、不调模型; 原话逐字照目录那行(目录归档时已核过). 同一卷同一段的只留一行; 挑原话最长的, 按日子排."""
    cands = []
    for l in star_lines:
        m = re.match(r"^\s*[-*•]?\s*★\s*(20\d\d-\d\d-\d\d(?:\s+\d{1,2}:\d\d)?)\s*[·・|｜]\s*(.+?)\s*$", l)
        if not m:
            continue
        body = re.sub(r"\s*[·・]\s*(?:archive/)?vol_\d{4}\.md\s*$", "", m.group(2))
        if not PTRTAIL_RE.search(body):
            continue
        q = re.search(r"她：「(.+?)」", body)
        if not q or any(w in body for w in LM_NEG):
            continue
        what, rest = body.split("·", 1)[0].strip(), body.split("·", 1)[1:]
        cands.append((len(q.group(1)), m.group(1), f"- {m.group(1)} · 〔甜〕{what} · " + " · ".join(x.strip() for x in rest)))
    cands.sort(key=lambda c: -c[0])
    out, seen = [], set()
    for _, d, line in cands:
        k = PTRTAIL_RE.search(line).group(0)
        if k in seen:
            continue
        seen.add(k)
        out.append((d, line))
        if len(out) >= n:
            break
    return [l for _, l in sorted(out)]


PTRTAIL_RE = re.compile(r"卷(\d+)第(\d+)段\s*$")


# ───────── 周记 ─────────
def week_of(start_iso):
    """卷起始日子(带时区的 ISO 或 Z 结尾 UTC)→ 'YYYY-Www'(周一开头, 本机时区即新西兰)."""
    d = datetime.datetime.fromisoformat(start_iso.replace("Z", "+00:00")).astimezone()
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def parse_dt(s):
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def weekly_index(vol_dir):
    p = os.path.join(vol_dir, WEEKLY_INDEX)
    out = {}
    try:
        for l in open(p, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                out[r["week"]] = r
    except (OSError, ValueError):
        pass
    return out


def weekly_text(vol_dir, week):
    return open(os.path.join(vol_dir, WEEKLY_DIR, f"{week}.md"), encoding="utf-8").read()


def weekly_verify(vol_dir, index=None):
    """周记每回开工核 sha: 返回 (好的 {周: 行}, 坏的 [说明]). 被动过/读不到的不用."""
    index, good, bad = (index if index is not None else weekly_index(vol_dir)), {}, []
    for w, r in index.items():
        try:
            if sha(weekly_text(vol_dir, w)) != r["sha256"]:
                bad.append(f"周记 {w} 的 sha 对不上(被动过)")
                continue
        except OSError as ex:
            bad.append(f"周记 {w} 读不到: {ex}")
            continue
        good[w] = r
    return good, bad


def weeks_ready(entries, eligible_vols, now=None, settle_days=WEEKLY_SETTLE_DAYS, done=()):
    """哪些周可以收了: 这一周所有卷(按起始日子归周)都在 eligible_vols(已降到只留②和目录的归档卷)里, 且最晚归档的那卷满 settle_days 天.
    只看 active/archived 的卷, 返回 [(周, [卷号...])] 按周先后."""
    now = now or datetime.datetime.now().astimezone()
    weeks = {}
    for e in entries:
        if e.get("status") not in ("active", "archived") or e.get("kind") == "legacy":
            continue
        weeks.setdefault(week_of(e["start_iso"]), []).append(e)
    out = []
    for w in sorted(weeks):
        if w in done:
            continue
        es = weeks[w]
        if not all(e["vol"] in eligible_vols and e["status"] == "archived" for e in es):
            continue
        last = max((parse_dt(e.get("archived_at") or "") for e in es if e.get("archived_at")), default=None)
        if last is None or (now - last).total_seconds() < settle_days * 86400:
            continue
        out.append((w, sorted(e["vol"] for e in es)))
    return out


QUOTE_RE = re.compile(r"「([^「」\n]{2,300})」")
VOLREF_RE = re.compile(r"卷\s*(\d+)")
DATE_RE = re.compile(r"(?:(\d{4})-)?(\d{1,2})-(\d{1,2})|(\d{1,2})月(\d{1,2})日")


def _squash(t):
    return re.sub(r"\s+", "", t)


def _line_days(line):
    out = []
    for m in DATE_RE.finditer(line):
        mo, d = (m.group(2), m.group(3)) if m.group(2) else (m.group(4), m.group(5))
        out.append((int(mo), int(d)))
    return out


def check_weekly(sections, vol_spans, corpus):
    """sections = {'big': [行], 'quotes': [行], 'lessons': [行]}; vol_spans = {卷号: (起 date, 止 date)}; corpus = 这几卷原卷正文拼起来.
    返回 (好的 sections, [问题]). ①每行要带卷号、日子要落在那一卷的时段里(±1 天); ②每个引号逐字在原卷里; ③每行带卷号. 问题非空 = 核不过."""
    problems, out, flat = [], {k: [] for k in sections}, _squash(corpus)
    for k in ("big", "lessons"):
        for l in sections.get(k, []):
            vs = [int(v) for v in VOLREF_RE.findall(l)]
            if not vs or any(v not in vol_spans for v in vs):
                problems.append(f"[{k}] 没带本周的卷号: {l[:30]}")
                continue
            if k == "big":
                days = _line_days(l)
                if not days:
                    problems.append(f"[big] 没带日子: {l[:30]}")
                    continue
                ok = False
                for v in vs:
                    lo, hi = vol_spans[v]
                    for mo, d in days:
                        for yr in (lo.year, hi.year):
                            try:
                                x = datetime.date(yr, mo, d)
                            except ValueError:
                                continue
                            if lo - datetime.timedelta(days=1) <= x <= hi + datetime.timedelta(days=1):
                                ok = True
                if not ok:
                    problems.append(f"[big] 日子不在那一卷的时段里: {l[:30]}")
                    continue
            out[k].append(l)
    for l in sections.get("quotes", []):
        qs = QUOTE_RE.findall(l)
        if not qs:
            problems.append(f"[quotes] 没有引号: {l[:30]}")
            continue
        miss = [q for q in qs if _squash(q) not in flat]
        if miss:
            problems.append(f"[quotes] 引号对不上原卷: 「{miss[0][:20]}」")
            continue
        out["quotes"].append(l)
    for k in ("big", "quotes"):
        if not out[k] and sections.get(k):
            problems.append(f"[{k}] 一行都没留下")
    return out, problems


def render_weekly(week, vols, secs, star_lines, pointer_lines, written_at):
    """周记文件正文: 四栏; ④ 整栏程序填(pointer_lines), ★ 行程序原样带进来."""
    b = [f"# 周记 {week}（卷 {min(vols)}–{max(vols)}，写于 {written_at}；原卷在 archive/）", "",
         "①这一周的大事", *secs["big"], "",
         "②她这一周最要紧的几句原话", *secs["quotes"]]
    if star_lines:
        b += ["（目录里带★的行，程序原样带进来）", *star_lines]
    b += ["", "③我这一周做错的、学会的", *secs["lessons"], "", "④还没办完的（程序填，指针）", *(pointer_lines or ["本周无"]), ""]
    return "\n".join(b)


def weekly_pointer_line(row):
    return f"卷 {min(row['vols'])}–{max(row['vols'])} → 周记 {row['week']}（原卷在 archive/）"


def parse_sections(text):
    """从写手交回的正文拆 ①②③ 三栏的行(只认以①②③开头的栏目名行)."""
    keys, cur, out = {"①": "big", "②": "quotes", "③": "lessons"}, None, {"big": [], "quotes": [], "lessons": []}
    for l in text.split("\n"):
        s = l.strip()
        if s[:1] in keys and not s.startswith("- "):
            cur = keys[s[0]]
            continue
        if cur and s and s != "本周无":
            out[cur].append(s if s.startswith("-") else "- " + s)
    return out


def write_weekly(vol_dir, week, vols, entries, read_vol, read_idx, runner, pointer_lines, words_text, retries=1, log=lambda m: None, run=None):
    """写一段周记并落盘+进索引. runner(user_prompt) → 写手交回的正文. 核不过重写 retries 回, 还不过 → 不收、记岔路账, 返回 None.
    read_vol(v) 原卷全文, read_idx(v) 一行一事的目录. 返回索引行."""
    spans = {}
    for e in entries:
        if e["vol"] in vols:
            a, b = parse_dt(e["start_iso"]).astimezone().date(), parse_dt(e["end_iso"]).astimezone().date()
            spans[e["vol"]] = (a, b)
    corpus = "\n".join(read_vol(v) for v in vols)
    idxs = {v: read_idx(v) for v in vols}
    star = [l.strip() for v in vols for l in idxs[v].split("\n") if re.match(r"^\s*[-*•]?\s*★", l)]
    mat = "\n\n".join(f"══ 卷 {v} 原卷 ══\n{read_vol(v)}\n── 卷 {v} 目录 ──\n{idxs[v]}" for v in vols)
    prompt = f"{words_text}\n\n这一周是 {week}，本周的卷：{vols}。\n\n{mat}"
    last = []
    for rnd in range(retries + 1):
        try:
            raw = runner(prompt if rnd == 0 else prompt + "\n\n上一回核不过，原因：" + "；".join(last[:6]) + "。照原卷改一遍。")
        except Exception as ex:
            last = [f"写手出错 {type(ex).__name__}: {ex}"]
            continue
        secs, last = check_weekly(parse_sections(raw), spans, corpus)
        if not last and sum(len(l) for k in secs for l in secs[k]) > WEEKLY_MAX_CHARS:
            last = [f"超过 {WEEKLY_MAX_CHARS} 字"]
        if not last:
            break
        log(f"周记 {week} 第 {rnd + 1} 回核不过: {last[:3]}")
    if last:
        detour(vol_dir, run, "周记写坏", f"周记 {week}（卷 {vols}）核不过没收: {'；'.join(last[:3])}", need=True)
        return None
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    text = render_weekly(week, vols, secs, star, pointer_lines, now)
    os.makedirs(os.path.join(vol_dir, WEEKLY_DIR), exist_ok=True)
    p = os.path.join(vol_dir, WEEKLY_DIR, f"{week}.md")
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(p + ".tmp", p)
    row = {"week": week, "vols": sorted(vols), "sha256": sha(text), "chars": len(text), "written_at": now}
    with open(os.path.join(vol_dir, WEEKLY_INDEX), "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


# ───────── 顶和按窗比例 ─────────
def window_tokens(cfg):
    w = cfg.get("window_tokens")
    if w:
        return int(w)
    tt = cfg.get("trigger_tokens") or 880000
    return int(tt / 0.88)


def resolve_sizes(cfg, user_keys=()):
    """size_by_window 开着时: block_cap_tokens 缺省 = 窗口×8%; keep_raw/graft_cap 配置里没写才按窗口比例出(1m 窗 = 24万/37万), cut_band 没写就 [0.5, 1.1].
    返回 {键: 值}(只含要改的); size_by_window 关着返回 {}."""
    if not cfg.get("size_by_window"):
        return {}
    w = window_tokens(cfg)
    out = {}
    if not cfg.get("block_cap_tokens"):
        out["block_cap_tokens"] = int(w * WINDOW_FRACTION)
    if "keep_raw" not in user_keys:
        out["keep_raw"] = int(w * 0.24)
    if "graft_cap" not in user_keys or cfg.get("graft_cap") is None:
        out["graft_cap"] = int(w * 0.37)
    if "cut_band" not in user_keys:
        out["cut_band"] = [0.5, 1.1]
    return out
