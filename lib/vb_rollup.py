#!/usr/bin/env python3
"""月记/季记/年记(分支 46tech/rollup-tiers-1221): 周记之上再往上收. 全部纯函数 + 文件读写, 不调模型(写手由调用方递进来).
照周记那套: 只追加; 原卷、原周记/月记/季记一字不动; 引号逐字在来源里; 写坏不收(记岔路账); 进索引记 sha, 开工校验.
月记收周记, 季记收月记, 年记收季记. 来源本身已逐字核过原卷, 所以引号在来源里逐字 = 在原卷里逐字."""
import datetime
import json
import os
import re

import vb_cap

INDEX = "rollup_index.jsonl"
DIR = "rollup"
TIERS = ("monthly", "quarterly", "yearly")
LABEL = {"monthly": "月记", "quarterly": "季记", "yearly": "年记", "weekly": "周记"}
SRC_TIER = {"monthly": "weekly", "quarterly": "monthly", "yearly": "quarterly"}
UNIT = {"monthly": "月", "quarterly": "季", "yearly": "年"}
SPAN = {"monthly": "这个月", "quarterly": "这一季", "yearly": "这一年"}
MAX_CHARS = {"monthly": 1500, "quarterly": 1800, "yearly": 2200}
SETTLE_DAYS = {"monthly": 14, "quarterly": 30, "yearly": 30}
SWITCH = {"monthly": "monthly_rollup", "quarterly": "quarterly_rollup", "yearly": "yearly_rollup"}
WORDS_FILE = {"monthly": "monthly_words.md", "quarterly": "quarterly_words.md", "yearly": "yearly_words.md"}
STAR_RE = re.compile(r"^\s*[-*•]?\s*★")


# ───────── 键: 周 → 月 → 季 → 年 ─────────
def month_of_week(week):
    """ISO 周归月: 看这一周的周四落在哪个月(跨月的周只归一边, 不重不漏)."""
    y, w = week.split("-W")
    d = datetime.date.fromisocalendar(int(y), int(w), 4)
    return f"{d.year}-{d.month:02d}"


def quarter_of_month(m):
    y, mo = m.split("-")
    return f"{y}-Q{(int(mo) - 1) // 3 + 1}"


def year_of_quarter(q):
    return q.split("-")[0]


def parent_key(tier, key):
    """某一段(tier)的 key 归到上一层(tier 的下一档)的哪个 key."""
    return {"weekly": month_of_week, "monthly": quarter_of_month, "quarterly": year_of_quarter}[tier](key)


def start_date(tier, key):
    if tier == "weekly":
        y, w = key.split("-W")
        return datetime.date.fromisocalendar(int(y), int(w), 1)
    if tier == "monthly":
        y, m = key.split("-")
        return datetime.date(int(y), int(m), 1)
    if tier == "quarterly":
        y, q = key.split("-Q")
        return datetime.date(int(y), (int(q) - 1) * 3 + 1, 1)
    return datetime.date(int(key), 1, 1)


def end_date(tier, key):
    """这一段的最后一天(含)."""
    s = start_date(tier, key)
    if tier == "monthly":
        n = datetime.date(s.year + (s.month == 12), s.month % 12 + 1, 1)
    elif tier == "quarterly":
        n = datetime.date(s.year + (s.month == 10), (s.month + 2) % 12 + 1, 1)
    elif tier == "yearly":
        n = datetime.date(s.year + 1, 1, 1)
    else:
        n = s + datetime.timedelta(days=7)
    return n - datetime.timedelta(days=1)


# ───────── 索引 / 校验 ─────────
def rollup_index(vol_dir):
    out = {}
    try:
        for l in open(os.path.join(vol_dir, INDEX), encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                out[(r["tier"], r["key"])] = r
    except (OSError, ValueError):
        pass
    return out


def rollup_path(vol_dir, tier, key):
    return os.path.join(vol_dir, DIR, tier, f"{key}.md")


def rollup_text(vol_dir, tier, key):
    return open(rollup_path(vol_dir, tier, key), encoding="utf-8").read()


def rollup_verify(vol_dir, index=None):
    """开工核 sha: 返回 (好的 {(档, key): 行}, 坏的 [说明])."""
    index, good, bad = (index if index is not None else rollup_index(vol_dir)), {}, []
    for (t, k), r in index.items():
        try:
            if vb_cap.sha(rollup_text(vol_dir, t, k)) != r["sha256"]:
                bad.append(f"{LABEL[t]} {k} 的 sha 对不上(被动过)")
                continue
        except OSError as ex:
            bad.append(f"{LABEL[t]} {k} 读不到: {ex}")
            continue
        good[(t, k)] = r
    return good, bad


# ───────── 什么时候收 ─────────
def _live_weeks(entries):
    return {vb_cap.week_of(e["start_iso"]) for e in entries if e.get("status") in ("active", "archived") and e.get("kind") != "legacy"}


def tiers_ready(entries, weekly_good, rollup_good, rollup_all=(), now=None, switches=None, settle=None):
    """可以收的 [(档, key, [来源 key], [卷号])], 月→季→年先后. weekly_good = {周: 周记索引行}(sha 核过的); rollup_good = {(档, key): 行};
    rollup_all = 索引里所有 (档, key)(含 sha 坏的: 写过就不再写, 免得叠一份).
    月: 这个月所有有卷的周的周记都在, 且月末过了 14 天. 季: 这一季里有周记的各月月记都在(没卷的月不拦), 且季末过了 30 天. 年: 同理各季季记都在, 年末过了 30 天."""
    now = now or datetime.datetime.now().astimezone()
    today = now.date()
    sw = {t: True for t in TIERS} if switches is None else switches
    days = dict(SETTLE_DAYS, **(settle or {}))
    done = set(rollup_all) | set(rollup_good)
    live = _live_weeks(entries)
    out = []
    by_month = {}
    for w in live:
        by_month.setdefault(month_of_week(w), set()).add(w)
    if sw.get("monthly"):
        for m in sorted(by_month):
            ws = by_month[m]
            if ("monthly", m) in done or not all(w in weekly_good for w in ws):
                continue
            if (today - end_date("monthly", m)).days < days["monthly"]:
                continue
            out.append(("monthly", m, sorted(ws), sorted({v for w in ws for v in weekly_good[w]["vols"]})))
    by_q = {}
    for m in by_month:
        by_q.setdefault(quarter_of_month(m), set()).add(m)
    if sw.get("quarterly"):
        for q in sorted(by_q):
            ms = by_q[q]
            if ("quarterly", q) in done or not all(("monthly", m) in rollup_good for m in ms):
                continue
            if (today - end_date("quarterly", q)).days < days["quarterly"]:
                continue
            out.append(("quarterly", q, sorted(ms), sorted({v for m in ms for v in rollup_good[("monthly", m)]["vols"]})))
    by_y = {}
    for q in by_q:
        by_y.setdefault(year_of_quarter(q), set()).add(q)
    if sw.get("yearly"):
        for y in sorted(by_y):
            qs = by_y[y]
            if ("yearly", y) in done or not all(("quarterly", q) in rollup_good for q in qs):
                continue
            if (today - end_date("yearly", y)).days < days["yearly"]:
                continue
            out.append(("yearly", y, sorted(qs), sorted({v for q in qs for v in rollup_good[("quarterly", q)]["vols"]})))
    return out


# ───────── 来源里程序原样带的行 ─────────
def star_lines(texts):
    out = []
    for t in texts:
        for l in t.split("\n"):
            if STAR_RE.match(l) and l.strip() not in out:
                out.append(l.strip())
    return out


def open_lines(texts):
    """来源的④栏(程序填的指针)原样并起来, 去重; '本X无' 不带."""
    out = []
    for t in texts:
        on = False
        for l in t.split("\n"):
            if l.startswith("④"):
                on = True
                continue
            if on:
                s = l.strip()
                if not s:
                    break
                if re.fullmatch(r"本[周月季年]无", s) or s in out:
                    continue
                out.append(s)
    return out


def cap_of(tier, key, overrides=None):
    mult = (overrides or {}).get(key, 1)
    return int(MAX_CHARS[tier] * float(mult))


def parse_body(raw):
    """写手交回的正文: ④ 往后的整栏程序填, 丢掉; 前三栏交给周记同一套拆法."""
    cut = []
    for l in raw.split("\n"):
        if l.strip().startswith("④"):
            break
        if re.fullmatch(r"\s*本[周月季年]无\s*", l):
            continue
        cut.append(l)
    return vb_cap.parse_sections("\n".join(cut))


def render(tier, key, source_keys, vols, secs, stars, open_ls, written_at):
    sp = SPAN[tier]
    b = [f"# {LABEL[tier]} {key}（卷 {min(vols)}–{max(vols)}，收了{LABEL[SRC_TIER[tier]]} {'、'.join(source_keys)}，写于 {written_at}；"
         f"来源和原卷一字没动，在 weekly/、rollup/、archive/）", "",
         f"①{sp}的大事", *secs["big"], "",
         f"②她{sp}最要紧的几句原话", *secs["quotes"]]
    if stars:
        b += ["（来源里带★的行，程序原样带进来）", *stars]
    b += ["", f"③我{sp}做错的、学会的", *secs["lessons"], "", "④还没办完的（程序填，指针）", *(open_ls or [f"本{UNIT[tier]}无"]), ""]
    return "\n".join(b)


def write_tier(vol_dir, tier, key, source_keys, vols, entries, source_texts, runner, words_text, max_chars=None,
               retries=1, log=lambda m: None, run=None, open_override=None):
    """写一段月记/季记/年记并落盘+进索引. source_texts = {来源 key: 正文}. runner(prompt) → 写手交回的正文.
    open_override = 调用方按当下的待办正本/完结本重算的④栏指针(没给 = 把来源的④并起来). 核不过(日子/卷号/引号逐字)重写 retries 回, 还不过不收、记岔路账, 返回 None. 返回索引行."""
    spans = {}
    for e in entries:
        if e["vol"] in vols:
            a, b = vb_cap.parse_dt(e["start_iso"]).astimezone().date(), vb_cap.parse_dt(e["end_iso"]).astimezone().date()
            spans[e["vol"]] = (a, b)
    texts = [source_texts[k] for k in source_keys]
    corpus = "\n".join(texts)
    mat = "\n\n".join(f"══ {LABEL[SRC_TIER[tier]]} {k} ══\n{source_texts[k]}" for k in source_keys)
    prompt = (f"{words_text}\n\n这一段是 {LABEL[tier]} {key}，收的{LABEL[SRC_TIER[tier]]}：{'、'.join(source_keys)}；卷：{sorted(vols)}。\n\n{mat}")
    limit = max_chars or MAX_CHARS[tier]
    prompt += f"\n\n（这一回三栏加起来不超过 {limit} 字。）"
    last = []
    for rnd in range(retries + 1):
        try:
            raw = runner(prompt if rnd == 0 else prompt + "\n\n上一回核不过，原因：" + "；".join(last[:6]) + "。照来源改一遍。")
        except Exception as ex:
            last = [f"写手出错 {type(ex).__name__}: {ex}"]
            continue
        secs, last = vb_cap.check_weekly(parse_body(raw), spans, corpus)
        if not last and sum(len(l) for k in secs for l in secs[k]) > limit:
            last = [f"超过 {limit} 字"]
        if not last:
            break
        log(f"{LABEL[tier]} {key} 第 {rnd + 1} 回核不过: {last[:3]}")
    if last:
        vb_cap.detour(vol_dir, run, f"{LABEL[tier]}写坏", f"{LABEL[tier]} {key}（{LABEL[SRC_TIER[tier]]} {source_keys}）核不过没收: {'；'.join(last[:3])}", need=True)
        return None
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    text = render(tier, key, source_keys, vols, secs, star_lines(texts), open_lines(texts) if open_override is None else open_override, now)
    p = rollup_path(vol_dir, tier, key)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(p + ".tmp", p)
    row = {"tier": tier, "key": key, "sources": list(source_keys), "vols": sorted(vols), "sha256": vb_cap.sha(text), "chars": len(text), "written_at": now}
    with open(os.path.join(vol_dir, INDEX), "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


# ───────── 回忆块里怎么摆 ─────────
def pointer_line(row, vol_dir):
    t = row["tier"]
    return (f"{LABEL[SRC_TIER[t]]} {'、'.join(row['sources'])} → 在{LABEL[t]} {row['key']} 里"
            f"（卷 {min(row['vols'])}–{max(row['vols'])}；那几段原文一字没动，在 {vol_dir}/weekly/ 和 {vol_dir}/rollup/，原卷在 archive/）")


def display(vol_dir, weekly_shown, rollup_good):
    """回忆块里摆什么. weekly_shown = {周: 已拼好的周记正文(含指针行)}(眼前已收成周记的周); rollup_good = {(档, key): 行}.
    某段月记/季记/年记只有在它的来源全都摆得出来(周记在 weekly_shown 里 / 下一档也有效)时才有效; 有效的最高一档把下面的都收成一行"在月记 X 里".
    返回 [正文...] 按时间先后. 没有任何有效的 rollup 时 = weekly_shown 按周先后(跟没这个功能时逐字节一样)."""
    valid = {}

    def ok(t, k):
        if (t, k) in valid:
            return valid[(t, k)]
        r = rollup_good.get((t, k))
        if not r:
            valid[(t, k)] = False
            return False
        src = SRC_TIER[t]
        res = all((s in weekly_shown) if src == "weekly" else ok(src, s) for s in r["sources"])
        valid[(t, k)] = res
        return res

    covered = set()
    for (t, k), r in rollup_good.items():
        if ok(t, k):
            for s in r["sources"]:
                covered.add((SRC_TIER[t], s))
    items = []
    for w, txt in weekly_shown.items():
        if ("weekly", w) not in covered:
            items.append((start_date("weekly", w), 0, txt))
    for (t, k), r in rollup_good.items():
        if ok(t, k) and (t, k) not in covered:
            items.append((start_date(t, k), 1 + TIERS.index(t), rollup_text(vol_dir, t, k).rstrip() + "\n" + pointer_line(r, vol_dir)))
    return [x[2] for x in sorted(items, key=lambda x: (x[0], x[1]))]
