#!/usr/bin/env python3
"""背书考: 每次呼吸接回以后, 从现役和归档卷的①④⑤里随机抽 8 条出题, 交给一个没有任何记忆的无头模型,
它只许读这回接回的回忆块(block.txt)作答; 程序逐字对答案, 成绩和错题写进 <卷册目录>/quiz.jsonl.
少于 6/8 就提醒(回忆块里有东西没读进去, 或者读进去了认不出来).

题型:
  ④ 对方哪天哪刻说过一句话, 原话是什么(逐字, 只忽略空白和外层引号)
  ⑤ 对方定过的某个数(带数字的: 按出现顺序写全部数字; 不带数字的: 逐字写原话)
  ① 一条规矩/纠正(摘开头一段), 是哪天几点记的(只认开头那个时刻)
跑法: python3 lib/quiz.py <会话号> --block <block.txt> --volumes-root R [--model sonnet] [--n 8] [--min 6] [--seed N]"""
import argparse
import collections
import datetime
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time

BIN = os.path.dirname(os.path.abspath(__file__))
KIND_PLAN = (("④", 3), ("⑤", 3), ("①", 2))
QUIZ_MIN_QS = 3   # 可出题少于这么多道 = 不判(题太少, 过不过都说明不了什么), 记一笔"跳过"
COL_RE = re.compile(r"^([①②③④⑤])\S")
TS_PAT = r"20\d\d-\d\d-\d\d(?: \d\d:\d\d(?::\d\d)?)?"
TS_RE = re.compile(r"(" + TS_PAT + r")")
TS_FULL_PAT = r"20\d\d-\d\d-\d\d \d\d:\d\d(?::\d\d)?"
NUM_RE = re.compile(r"\d+(?:\.\d+)?")
SNIPPET_CHARS = 30
SYSTEM = ("你是一个刚读完一份回忆块的人, 手边没有别的资料, 也没有任何别的记忆。回答只能依据下面给你的【回忆块】, "
          "块里找不到的就答 不知道, 不许猜, 不许凭印象补, 引原话时一个字都不许改。")


def sha16(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def columns(text):
    """一份卷文(或归档留眼前那份)按栏切开: {"①": [行...], ...}. 没有栏目名的(老式卷)返回空."""
    out, cur = {}, None
    for line in text.split("\n"):
        m = COL_RE.match(line)
        if m and not line.startswith(" "):
            cur = m.group(1)
            out.setdefault(cur, [])
            continue
        if cur:
            out[cur].append(line)
    return out


def top_lines(lines):
    return [l for l in lines if re.match(r"^- ", l)]


def parse_quote_line(line):
    """④ 行: '- 日期时刻 「原话」' → (ts, 原话); 对不上返回 None."""
    m = re.match(r"^- (" + TS_FULL_PAT + r")\s+「(.+)」\s*$", line)
    return (m.group(1), m.group(2)) if m else None


def parse_num_line(line):
    """⑤ 行: '- 日期时刻 什么数：「原话段」' → (ts, 什么数, 原话段)."""
    m = re.match(r"^- (" + TS_FULL_PAT + r")\s+(.+?)[：:]「(.+)」\s*$", line)
    return (m.group(1), m.group(2), m.group(3)) if m else None


def parse_rule_line(line):
    """① 行: '- 日期[时刻] ...正文' → (ts, 摘一段当线索); 时刻可带秒, 也可以只有日期. 开头的'对方纠正过：''对方定：'这类固定头不算线索."""
    m = re.match(r"^- (" + TS_PAT + r")(.*)$", line)
    if not m:
        return None
    rest = m.group(2).replace("**", "").strip()
    head, sep, tail = rest.partition("：")
    if sep and len(head) <= 14 and tail.strip():
        rest = tail.strip()
    return m.group(1), rest[:SNIPPET_CHARS]


def load_entries(vdir):
    p = os.path.join(vdir, "index.jsonl")
    with open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def _read(vdir, rel):
    p = os.path.join(vdir, rel)
    if not os.path.exists(p) and rel.startswith("archive/"):
        p = os.path.join(vdir, os.path.basename(rel))
    with open(p, encoding="utf-8") as f:
        return f.read()


def collect_pool(vdir, entries=None, full_keep=None, skip_vols=None):
    """现役卷读卷文, 归档卷读留在眼前的那份(keep). 返回 {"④": [...], "⑤": [...], "①": [...]}, 每项带卷号和现役/归档.
    full_keep: 归档卷里只有最新的这么几卷①④⑤还在眼前; 更老的眼前只剩没办完的②和目录, 不拿来出题. None=都出."""
    pool = {"④": [], "⑤": [], "①": []}
    es = entries if entries is not None else load_entries(vdir)
    arch = sorted([e for e in es if e["status"] == "archived" and e.get("keep_file")], key=lambda x: (x.get("start_iso") or "", x["vol"]))
    old = {e["vol"] for e in arch[:max(0, len(arch) - full_keep)]} if full_keep is not None else set()
    old |= set(skip_vols or ())   # 呼吸脚本点名的: 这几卷眼前只剩目录(降级按整夜同进退, 不一定正好是"最新几卷以外")
    for e in sorted(es, key=lambda x: x["vol"]):
        if e["vol"] in old:
            continue
        if e["status"] == "active":
            rel, where = e["file"], "现役"
        elif e["status"] == "archived" and e.get("keep_file"):
            rel, where = e["keep_file"], "归档"
        else:
            continue
        try:
            cols = columns(_read(vdir, rel))
        except OSError:
            continue
        for l in top_lines(cols.get("④", [])):
            r = parse_quote_line(l)
            if r:
                pool["④"].append({"kind": "④", "vol": e["vol"], "where": where, "ts": r[0], "quote": r[1], "line": l})
        for l in top_lines(cols.get("⑤", [])):
            r = parse_num_line(l)
            if r:
                pool["⑤"].append({"kind": "⑤", "vol": e["vol"], "where": where, "ts": r[0], "label": r[1], "quote": r[2], "line": l})
        for l in top_lines(cols.get("①", [])):
            r = parse_rule_line(l)
            if r and len(r[1]) >= 8:
                pool["①"].append({"kind": "①", "vol": e["vol"], "where": where, "ts": r[0], "snippet": r[1], "line": l})
    return pool


def _dedupe(items, keyf):
    seen, out = set(), []
    for it in items:
        k = (keyf(it), it["line"])
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out


def usable(pool, block):
    """能当题的: 线索在回忆块里唯一指向一条. ④按时刻、⑤按时刻+名目、①按开头一段在块里恰好出现一回."""
    c4 = collections.Counter(it["ts"] for it in _dedupe(pool["④"], lambda x: x["ts"]))
    c5 = collections.Counter((it["ts"], it["label"]) for it in _dedupe(pool["⑤"], lambda x: (x["ts"], x["label"])))
    out = {"④": [], "⑤": [], "①": []}
    for it in _dedupe(pool["④"], lambda x: x["ts"]):
        if c4[it["ts"]] == 1:
            out["④"].append(it)
    for it in _dedupe(pool["⑤"], lambda x: (x["ts"], x["label"])):
        if c5[(it["ts"], it["label"])] == 1:
            out["⑤"].append(it)
    for it in _dedupe(pool["①"], lambda x: x["snippet"]):
        if block.count(it["snippet"]) == 1:
            out["①"].append(it)
    return out


def sample_items(pool, block, n=8, rng=None):
    """按 ④3 ⑤3 ①2 抽; 某类不够数就从别的类补(④⑤优先); 总数不够就少出. 抽不重复."""
    rng = rng or random.Random()
    cand = usable(pool, block)
    picked = []
    for kind, k in KIND_PLAN:
        k = round(k * n / 8)
        picked += rng.sample(cand[kind], min(k, len(cand[kind])))
    short = n - len(picked)
    if short > 0:
        rest = [it for kind in ("④", "⑤", "①") for it in cand[kind] if it not in picked]
        rng.shuffle(rest)
        rest.sort(key=lambda it: it["kind"] == "①")
        picked += rest[:short]
    rng.shuffle(picked)
    picked = picked[:n]
    if picked and not any(it["where"] == "归档" for it in picked):
        for kind in ("④", "⑤", "①"):
            alt = [it for it in cand[kind] if it["where"] == "归档" and it not in picked]
            same = [i for i, it in enumerate(picked) if it["kind"] == kind and it["where"] == "现役"]
            if alt and same:
                picked[rng.choice(same)] = rng.choice(alt)
                break
    return picked


def build_question(it):
    """给一条候选出题: 补 q(问法)、expected(标准答案)、mode(怎么比). 不改原条."""
    q = dict(it)
    if it["kind"] == "④":
        q.update(mode="quote", expected=it["quote"],
                 q=f"回忆块里「④对方的原话」那一栏记着对方在 {it['ts']} 说过的一句话，原话是什么？只写原话本身，一个字不许改。")
    elif it["kind"] == "⑤":
        nums = NUM_RE.findall(it["quote"])
        if nums:
            q.update(mode="numbers", expected=nums,
                     q=f"回忆块里「⑤对方定过的数」那一栏，{it['ts']} 那条「{it['label']}」，对方原话里出现的数字按出现顺序全写出来（用逗号隔开，带上单位）。")
        else:
            q.update(mode="quote", expected=it["quote"],
                     q=f"回忆块里「⑤对方定过的数」那一栏，{it['ts']} 那条「{it['label']}」，对方的原话是什么？一个字不许改。")
    else:
        ts = it["ts"]
        if " " not in ts:
            ask, fmt = "哪天", "2026-01-02"
        elif ts.count(":") == 2:
            ask, fmt = "哪天几点几分几秒", "2026-01-02 21:30:05"
        else:
            ask, fmt = "哪天几点", "2026-01-02 21:30"
        q.update(mode="stamp", expected=ts,
                 q=f"回忆块「①对方纠正过的和对方立的规矩」那一栏里有一条，开头一段是「{it['snippet']}」，它记的是{ask}？只写开头那个时刻，格式 {fmt}。")
    return q


QUOTE_STRIP = "「」『』“”\"'` \t\r\n"


def norm_quote(s):
    s = (s or "").strip().strip(QUOTE_STRIP)
    return re.sub(r"\s+", "", s)


def grade(q, got):
    """逐字对: 原话题只忽略空白和外层引号; 数字题数字列表要完全一样; 时刻题认答案里的第一个时刻."""
    got = "" if got is None else str(got)
    if q["mode"] == "quote":
        return norm_quote(got) == norm_quote(q["expected"])
    if q["mode"] == "numbers":
        return NUM_RE.findall(got) == q["expected"]
    m = TS_RE.search(got)
    if not m:
        return False
    exp = q["expected"]
    return m.group(1) == exp or (" " not in exp and m.group(1)[:10] == exp)


def build_prompt(block, qs):
    lines = [f"{i}. {q['q']}" for i, q in enumerate(qs, 1)]
    return ("【回忆块】开始\n" + block.rstrip() + "\n【回忆块】结束\n\n下面 " + str(len(qs)) + " 道题，只依据上面的回忆块作答。"
            "只输出一个 JSON 对象，键是题号字符串，值是答案字符串，不要任何别的字，不要代码围栏。找不到就写 不知道。\n\n" + "\n".join(lines) + "\n")


def parse_answers(text, n):
    text = (text or "").strip()
    a, b = text.find("{"), text.rfind("}")
    if a >= 0 and b > a:
        try:
            d = json.loads(text[a:b + 1])
            return {str(k): v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for k, v in d.items()}
        except ValueError:
            pass
        # 实测: 答案里带了没转义的半角引号, 整段当 JSON 读不懂, 一题都没读到(记成"没考成"). 退一步按 "题号":"答案" 一对一对抠
        got = {m.group(1): m.group(2).replace('\\"', '"') for m in
               re.finditer(r'"(\d+)"\s*:\s*"(.*?)"\s*(?=,\s*"\d+"\s*:|\}\s*$)', text[a:b + 1], re.S)}
        if got:
            return got
    out = {}
    for line in text.split("\n"):
        m = re.match(r"^\s*(\d+)\s*[.、:：]\s*(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def claude_answerer(claude_bin="claude", model="sonnet", workdir=None, timeout=900, effort="medium"):
    """无头 Sonnet: 不带工具、不落会话、safe-mode、不读任何项目记忆; 提示从标准输入进. 返回 (文本, 元信息)."""
    def ask(system, user):
        cmd = [claude_bin, "-p", "--no-session-persistence", "--safe-mode", "--tools", "", "--model", model,
               "--output-format", "json", "--exclude-dynamic-system-prompt-sections", "--append-system-prompt", system]
        if effort:
            cmd += ["--effort", effort]
        t0 = time.time()
        try:
            r = subprocess.run(cmd, input=user, capture_output=True, text=True, timeout=timeout, cwd=workdir,
                               env={**os.environ, "VOLUME_BREATH_INNER": "1"})
            out, err, rc = r.stdout, r.stderr, r.returncode
        except subprocess.TimeoutExpired:
            return "", {"error": "timeout", "secs": round(time.time() - t0, 1)}
        meta = {"secs": round(time.time() - t0, 1), "rc": rc, "raw": out}
        try:
            d = json.loads(out)
            meta.update(cost=d.get("total_cost_usd"), is_error=d.get("is_error"), usage=d.get("usage"))
            return d.get("result") or "", meta
        except ValueError:
            meta["error"] = (err or out)[:300]
            return "", meta
    return ask


def run_quiz(door, block, vdir, answerer, n=8, min_ok=6, rng=None, seed=None, model="sonnet", now=None, write=True, full_keep=None, skip_vols=None):
    """出题→作答→逐字对→写 quiz.jsonl. 返回那一条记录(含 items 每题的对错、标准答案、它的答案)."""
    pool = collect_pool(vdir, full_keep=full_keep, skip_vols=skip_vols)
    picked = sample_items(pool, block, n, rng)
    qs = [build_question(it) for it in picked]
    min_ok = min(min_ok, len(qs)) if qs else min_ok     # 及格线 = min(原线, 可出题数): 卷里原话少只出得了 5 题时, 不再拿 6 道的线判 5/5 不过
    for q in qs:
        src = q.get("quote") or q["snippet"]
        q["in_block"] = src in block
    rec = {"time": (now or datetime.datetime.now()).astimezone().isoformat(timespec="seconds"), "door": door, "model": model,
           "seed": seed, "n": len(qs), "min": min_ok, "block_sha16": sha16(block), "block_chars": len(block),
           "pool": {k: len(v) for k, v in pool.items()}}
    if not qs:
        rec.update(score=0, passed=None, error="没抽到题(卷里没有可用的①④⑤条)", items=[])
        _append(vdir, rec, write)
        return rec
    if len(qs) < QUIZ_MIN_QS:
        rec.update(score=0, passed=None, skipped=True, items=[],
                   error=f"可出题只有 {len(qs)} 道(少于 {QUIZ_MIN_QS} 道), 跳过不判")
        _append(vdir, rec, write)
        return rec
    text, meta = answerer(SYSTEM, build_prompt(block, qs))
    rec["meta"] = {k: meta.get(k) for k in ("secs", "cost", "is_error", "error", "rc") if meta.get(k) is not None}
    ans = parse_answers(text, len(qs))
    items, ok = [], 0
    for i, q in enumerate(qs, 1):
        got = ans.get(str(i))
        good = grade(q, got)
        ok += good
        items.append({"i": i, "kind": q["kind"], "vol": q["vol"], "where": q["where"], "ts": q["ts"], "mode": q["mode"],
                      "q": q["q"], "expected": q["expected"], "got": got, "ok": good, "in_block": q["in_block"]})
    rec.update(score=ok, items=items)
    rec["passed"] = (ok >= min_ok) if meta.get("error") is None and ans else None
    rec["raw_answer"] = (text or "")[:6000]   # 原样留一份, 读不懂时好查
    if not ans:
        rec["error"] = "没读到它的答案: " + str(meta.get("error") or text[:120])
    _append(vdir, rec, write)
    return rec


def _append(vdir, rec, write=True):
    if not write:
        return
    os.makedirs(vdir, exist_ok=True)
    with open(os.path.join(vdir, "quiz.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def reminder_text(rec):
    """成绩不够线时送给那一窗的话. 过线或没考成返回 None."""
    if rec.get("passed") is not False:
        return None
    wrong = [it for it in rec["items"] if not it["ok"]]
    parts = []
    for it in wrong[:4]:
        exp = it["expected"] if isinstance(it["expected"], str) else "、".join(it["expected"])
        parts.append(f"{it['ts']}（{'归档' if it['where'] == '归档' else '现役'}卷 {it['vol']}）应是「{exp[:40]}」，" +
                     ("块里本来就没有这一条" if not it["in_block"] else "块里有，没认出来"))
    return (f"【呼吸·背书考】刚接回的回忆块，一个没有别的记忆的后台 Sonnet 只靠它答了 {rec['n']} 道题，对 {rec['score']} 道，"
            f"没到 {rec['min']} 道。错的有：" + "；".join(parts) + f"。成绩和全部错题在卷册目录的 quiz.jsonl。这不用你现在处理，"
            f"碰到这几条相关的事时，先去翻原卷核，别凭印象。")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("door")
    ap.add_argument("--block", required=True, help="这回接回的回忆块 block.txt")
    ap.add_argument("--volumes-root", required=True)
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--min", type=int, default=6, dest="min_ok")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--claude-bin", default="claude")
    ap.add_argument("--workdir", help="无头 Sonnet 的工作目录(默认当前)")
    ap.add_argument("--no-write", action="store_true", help="不写 quiz.jsonl")
    a = ap.parse_args(argv)
    block = open(a.block, encoding="utf-8").read()
    seed = a.seed if a.seed is not None else random.SystemRandom().randrange(10 ** 9)
    vdir = os.path.join(a.volumes_root, a.door)
    rec = run_quiz(a.door, block, vdir, claude_answerer(a.claude_bin, a.model, a.workdir), n=a.n, min_ok=a.min_ok,
                   rng=random.Random(seed), seed=seed, model=a.model, write=not a.no_write)
    print(json.dumps({k: rec[k] for k in ("score", "n", "min", "passed", "pool", "meta") if k in rec}, ensure_ascii=False))
    for it in rec["items"]:
        print(("对 " if it["ok"] else "错 ") + f"[{it['kind']} 卷{it['vol']}{it['where']}] {it['ts']} 标准={it['expected']!r} 它答={it['got']!r}")
    msg = reminder_text(rec)
    if msg:
        print(msg)
    return 0 if rec.get("passed") is not False else 3


if __name__ == "__main__":
    sys.exit(main())
