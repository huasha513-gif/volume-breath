#!/usr/bin/env python3
"""呼吸前派兵查漏 + 没有待办本时自动建两本. 只管"什么时候起兵、起什么兵、兵回来怎么交", 不碰会话文件和接回.

两种起法:
  direct: 手动模式、或用的是自动建的两本(窗不知道这两本, 没法让它报"整理好了") → 回忆一写好就起兵.
  net   : tmux 模式、用的是你自己配的待办本 → 等窗报"整理好了"(breath todo-done); 窗忘了报就走兜底网(vb_flow.todo_net_step, 只看时间):
          回忆写好后待办本、窗、人都安静 N 分钟 → 提醒一次; 提醒后再安静 N 分钟还没报 → 程序替窗起兵.
兵没收完, 引擎不接回(hold); 兵收完交回一张纸条(递进窗; 手动模式只给人看). 兵超时/没起成/没跑完: 记一笔、交一张"没跑成"的纸条, 不拦呼吸.
兵的提示词只认这个窗的这两本、这个窗的这份会话文件, 最前面钉"只许改这两本"(words/audit_prompt.md).
"""
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config as cfgmod  # noqa: E402
import vb_flow  # noqa: E402
import vb_notes  # noqa: E402

PROMPT_FILE = os.path.join(os.path.dirname(HERE), "words", "audit_prompt.md")
HEAD_RE = re.compile(r"核账兵交回[｜|]\s*补\s*(\d+)\s*处[｜|]\s*挪完结\s*(\d+)\s*条[｜|]\s*拿不准\s*(\d+)\s*条")
SAY_RETRY_S = 60.0
SAY_TRIES = 3
AFTER_SAY_S = 8.0          # 纸条递进窗后窗要开一轮, 这几秒里不许接回(免得抢在那一轮前面)


def state_dir():
    d = os.path.join(cfgmod.data_dir(), "state")
    os.makedirs(d, exist_ok=True)
    return d


def report_path(sid):
    return os.path.join(state_dir(), sid + ".todo_done")


def mark_reported(sid, now=None):
    p = report_path(sid)
    with open(p, "a"):
        pass
    t = now if now is not None else time.time()
    os.utime(p, (t, t))
    return p


def reported_at(sid):
    try:
        return os.path.getmtime(report_path(sid))
    except OSError:
        return None


def human_path(sid):
    return os.path.join(state_dir(), sid + ".human.txt")


def push_human(sid, text):
    """给人看的话(手动模式、或 tmux 里也想让人知道的): 追加一行, 钩子下次醒来读出来显示并清掉."""
    with open(human_path(sid), "a", encoding="utf-8") as f:
        f.write(text.replace("\n", " ") + "\n")


def pop_human(sid):
    p = human_path(sid)
    if not os.path.exists(p):
        return []
    q = p + f".{os.getpid()}.{time.time_ns()}"
    try:
        os.rename(p, q)
    except OSError:
        return []
    try:
        with open(q, encoding="utf-8") as f:
            return [l.strip() for l in f if l.strip()]
    finally:
        try:
            os.remove(q)
        except OSError:
            pass


# ───────────────────────── 两本 ─────────────────────────
def project_key(cwd):
    c = os.path.abspath(cwd or "/")
    return (re.sub(r"[^\w\-]+", "_", os.path.basename(c.rstrip("/")) or "root") or "root") + "_" + hashlib.sha1(c.encode()).hexdigest()[:6]


def auto_dir(cwd):
    return os.path.join(cfgmod.data_dir(), "books", project_key(cwd))


def auto_paths(cwd):
    d = auto_dir(cwd)
    return os.path.join(d, "待办.md"), os.path.join(d, "完结.md")


def books_for(cfg, cwd):
    """这个窗这回用哪两本 → dict(todo, done, auto, exists). 配了待办本就原样用(不改格式、不另建); 没配才用自己数据目录里的两本(没有就待建)."""
    t, d = auto_paths(cwd)
    if cfg.get("todo_book") and os.path.abspath(cfg["todo_book"]) != os.path.abspath(t):
        return {"todo": cfg["todo_book"], "done": cfg.get("todo_done"), "auto": False, "exists": os.path.isfile(cfg["todo_book"])}
    return {"todo": t, "done": d, "auto": True, "exists": os.path.isfile(t)}


TODO_HEAD = ("# 待办本（volume-breath 自动建的）\n\n"
             "> 每次呼吸前，核账兵把这一段对话里答应了、没办完的记在这里；办完的挪去同目录的「完结.md」。\n"
             "> 一条一行：`- 年-月-日 时:分｜内容｜到哪｜下一步｜等谁`。用自己的待办本：在 config.json 里设 todo_book / todo_done。\n\n")
DONE_HEAD = ("# 完结本（volume-breath 自动建的）\n\n"
             "> 待办本里办完、作废的条目原文挪到这里，下面一行写依据和日期。\n\n")


def ensure_auto_books(cwd):
    """建两本(已有的不动). 返回 True = 这回新建了."""
    t, d = auto_paths(cwd)
    os.makedirs(os.path.dirname(t), exist_ok=True)
    made = False
    for p, head in ((t, TODO_HEAD), (d, DONE_HEAD)):
        if not os.path.exists(p):
            with open(p, "w", encoding="utf-8") as f:
                f.write(head)
            made = True
    return made


# ───────────────────────── 兵 ─────────────────────────
def fill(tpl, **kw):
    for k, v in kw.items():
        tpl = tpl.replace("{" + k + "}", str(v))
    return tpl


def since_text(since_iso, now=None):
    """兵只看这个时刻以后的对话: 上回接回的时刻; 没有就最近 24 小时. 返回 (UTC 写法, 本地写法)."""
    now = now or datetime.datetime.now().astimezone()
    try:
        t = datetime.datetime.fromisoformat(since_iso) if since_iso else None
    except ValueError:
        t = None
    if t is None:
        t = now - datetime.timedelta(hours=24)
    if t.tzinfo is None:
        t = t.astimezone()
    return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), t.strftime("%Y年%m月%d日%H时%M分")


def build_prompt(tpl, *, todo, done, session_file, workdir, since_iso, name, auto):
    su, sl = since_text(since_iso)
    return fill(tpl, TODO_BOOK=todo, DONE_BOOK=done or "(没有配完结本: 办完的条目挪进待办本末尾「已办完」一节)", SESSION_FILE=session_file,
                WORKDIR=workdir, SINCE_UTC=su, SINCE_LOCAL=sl, NAME=name,
                BOOK_STATE=("这两本是刚自动建的空本，格式照本子开头那段说明写" if auto else "这两本是对方自己的，格式照它已有的写，不要改格式、不要另起新格式"))


GLOB_CHARS = set("*?[]{}\\\r\n")


def _rule_paths(path):
    """路径 → CC 权限规则里的绝对写法(`//绝对路径`); 路径和它解开软链后的真身不同就两个都放.
    权限规则按通配符语义匹配, 路径(或软链真身)里带 * ? [ ] { }、反斜杠、换行或首尾空白, 放行范围可能放宽到旁的文件,
    所以这种路径一律不放行、兵不起(宁可这回不查漏, 也不放宽权限)."""
    out = []
    for p in (os.path.abspath(path), os.path.realpath(path)):
        bad = sorted(GLOB_CHARS & set(p))
        if bad or any(part != part.strip() for part in p.split(os.sep)):
            what = "".join(bad).encode("unicode_escape").decode() if bad else "某一段首尾带空白"
            raise ValueError(f"路径里有放行规则认不准的字符（{what}），这回不起查漏兵，免得放行到别的文件；把这个路径换成不带这些字符的再开")
        if p not in out:
            out.append(p)
    return ["/" + p for p in out]


def audit_permission_args(session_file, books, wd):
    """兵只带 Read/Grep/Glob/Edit/Write, 用 CC 原生权限规则事先放行: 读这个窗的会话文件和工地、读写这个窗的两本账; 别的写一律拒(dontAsk: 不弹框、不等人点头)."""
    allow = []
    if session_file:
        allow += [f"Read({r})" for r in _rule_paths(session_file)]
    if wd:
        allow += [f"Read({r}/**)" for r in _rule_paths(wd)]
    for p in (books.get("todo"), books.get("done")):
        if p:
            for r in _rule_paths(p):
                allow += [f"Read({r})", f"Edit({r})"]
    return ["--tools", "Read,Grep,Glob,Edit,Write", "--permission-mode", "dontAsk", "--allowedTools", *allow]


def audit_argv_env(cfg, base_env=None, *, session_file=None, books=None, wd=None):
    env = {k: v for k, v in (base_env or os.environ).items() if k not in ("TMUX", "TMUX_PANE")}
    env["VOLUME_BREATH_INNER"] = "1"
    cmd = cfg.get("audit_cmd")
    if cmd:
        return [str(x) for x in cmd], env
    model = cfg.get("audit_model") or "sonnet"
    if model == "sonnet" and cfg.get("audit_model_id"):
        env["ANTHROPIC_DEFAULT_SONNET_MODEL"] = cfg["audit_model_id"]
    return ([cfg["claude_bin"], "-p", "--setting-sources", "project", "--model", model, "--effort", cfg.get("audit_effort") or "high"]
            + audit_permission_args(session_file, books or {}, wd)), env


def summarize(text):
    m = HEAD_RE.search(text[:2000])
    if m:
        a, b, z = (int(x) for x in m.groups())
        return f"补了 {a} 处、挪完结 {b} 条、拿不准 {z} 条"
    return "兵交回了，但没按格式写数目，请自己看交回单"


class Auditor:
    """一次呼吸里的核账兵. 引擎在等接回的循环里每几秒调一次 tick(); tick() 返回 True = 兵还没收完, 先别接回."""

    def __init__(self, *, sid, cfg, cwd, session_file, books, started_at, ready_at, direct, say=None, busy=None, log=None,
                 now=time.time, since_iso=None, name=None, notes_dir=None):
        self.sid, self.cfg, self.cwd, self.path = sid, cfg, cwd, session_file
        self.books, self.started_at, self.ready_at = books, started_at, ready_at
        self.direct, self.say, self.busy_fn = direct, say, busy
        self.log = log or (lambda *_: None)
        self.now, self.since_iso = now, since_iso
        self.name = name or (os.path.basename((cwd or "").rstrip("/")) or "这个窗")
        self.notes_dir = notes_dir
        self.reminded_at = None
        self.spawned = False
        self.reason = None
        self.proc = self.au = None
        self.finished = False
        self.outbox = []            # [{text, tries, at}]
        self.hold_until = 0.0
        self.result = None

    # —— 纸条 ——
    def note(self, kind, **kw):
        text = vb_notes.render(kind, self.notes_dir, **kw)
        push_human(self.sid, text)
        if self.say is not None:
            self.outbox.append({"text": text, "tries": 0, "at": 0.0})
        return text

    def flush(self):
        t = self.now()
        for o in list(self.outbox):
            if t < o["at"]:
                continue
            ok = False
            try:
                ok = bool(self.say(o["text"]))
            except Exception as ex:
                self.log(f"纸条递送出错 {type(ex).__name__}: {ex}")
            if ok:
                self.outbox.remove(o)
                self.hold_until = max(self.hold_until, t + AFTER_SAY_S)
                self.log(f"递了纸条: {o['text'][:40]}…")
                break                      # 一张递进去窗要开一轮, 下一张等它说完
            o["tries"] += 1
            o["at"] = t + SAY_RETRY_S
            if o["tries"] >= SAY_TRIES:
                self.outbox.remove(o)
                self.log(f"纸条试了 {SAY_TRIES} 次都没递进窗, 放过: {o['text'][:60]}")

    # —— 起兵 ——
    def start(self, reason):
        cfg = self.cfg
        root = cfg.get("audit_root") or os.path.join(cfgmod.data_dir(), "audit")
        now = datetime.datetime.now()
        base = os.path.join(root, f"{project_key(self.cwd)}_{now:%Y%m%d_%H%M%S}")
        wd, k = base, 1
        while os.path.exists(wd):
            k += 1
            wd = f"{base}_{k}"
        os.makedirs(wd)
        for src, nm in ((self.books["todo"], "待办_before.md"), (self.books.get("done"), "完结_before.md")):
            if src and os.path.isfile(src):
                with open(src, "rb") as f, open(os.path.join(wd, nm), "wb") as g:
                    g.write(f.read())
        with open(cfg.get("audit_prompt") or PROMPT_FILE, encoding="utf-8") as f:
            tpl = f.read()
        prompt = build_prompt(tpl, todo=self.books["todo"], done=self.books.get("done"), session_file=self.path, workdir=wd,
                              since_iso=self.since_iso, name=self.name, auto=self.books["auto"])
        pp, rp, ep = (os.path.join(wd, x) for x in ("prompt.txt", "result.md", "err.txt"))
        with open(pp, "w", encoding="utf-8") as f:
            f.write(prompt)
        try:
            argv, env = audit_argv_env(cfg, session_file=self.path, books=self.books, wd=wd)
        except ValueError as ex:
            self.reason = reason
            self.spawned = True
            self.au = {"wd": wd, "result": rp, "err": ep, "t0": self.now(), "kill_at": None}
            self.finish_fail(str(ex))
            return
        self.log(f"起核账兵({reason}): {argv[:6]}…(只读会话文件、只改两本账), 工地 {wd}")
        self.reason = reason
        self.spawned = True
        self.au = {"wd": wd, "result": rp, "err": ep, "t0": self.now(), "kill_at": None}
        try:
            fin, fout, ferr = open(pp, "rb"), open(rp, "wb"), open(ep, "wb")
            try:
                self.proc = subprocess.Popen(argv, stdin=fin, stdout=fout, stderr=ferr, cwd=self.cwd if self.cwd and os.path.isdir(self.cwd) else wd,
                                             env=env, start_new_session=True)
            finally:
                fin.close(); fout.close(); ferr.close()
        except OSError as ex:
            self.finish_fail(f"没起成：{type(ex).__name__}")
            return
        push_human(self.sid, f"【呼吸·核账】已起兵查漏（工地 {wd}），他收完之前先不接回。")

    def finish_ok(self, text):
        self.finished = True
        self.result = {"ok": True, "text": text}
        self.note("audit_back", summary=summarize(text), path=self.au["result"])

    def finish_fail(self, why):
        self.finished = True
        self.result = {"ok": False, "why": why}
        wd = self.au["wd"] if self.au else "(没建工地)"
        self.note("audit_fail", why=why, path=wd)

    def poll(self):
        rc = self.proc.poll()
        t = self.now()
        limit = float(self.cfg.get("audit_timeout") or 3600)
        if rc is None:
            if t - self.au["t0"] > limit:
                if self.au["kill_at"] is None:
                    self.proc.terminate()
                    self.au["kill_at"] = t
                elif t - self.au["kill_at"] > 15:
                    self.proc.kill()
            return
        try:
            with open(self.au["result"], encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            text = ""
        why = None
        if self.au["kill_at"] is not None:
            why = f"超过 {int(limit // 60)} 分钟没收工，已停掉"
        elif rc != 0:
            why = f"退出码 {rc}"
        elif not text.strip():
            why = "收工了但交回单是空的"
        self.log(f"核账兵收工 rc={rc} {t - self.au['t0']:.0f}s " + (f"失败: {why}" if why else "ok"))
        self.finish_fail(why) if why else self.finish_ok(text)

    # —— 每几秒一次 ——
    def tick(self):
        hold = self._tick()
        self.flush()
        return hold or bool(self.outbox) or self.now() < self.hold_until

    def _tick(self):
        self.flush()
        t = self.now()
        if self.finished:
            return False
        if self.proc is not None:
            self.poll()
            return True
        rep = reported_at(self.sid)
        if vb_flow.signal_valid(rep, self.started_at):
            self.start("窗报了整理好了")
            return True
        if self.direct:
            self.start("直接起(手动模式或自动建的两本)")
            return True
        step = vb_flow.todo_net_step(
            started_at=self.started_at, ready_at=self.ready_at, todo_done_at=rep, now=t, audit_on=True, reminded_at=self.reminded_at,
            spawned=self.spawned, quiet_s=float(self.cfg.get("todo_net_min") or 5) * 60,
            book_mtime=_mtime(self.books["todo"]), last_talk_at=_mtime(self.path), busy=bool(self.busy_fn and self.busy_fn()))
        if step == "remind":
            self.reminded_at = t
            self.note("todo_remind")
        elif step == "spawn":
            self.start("兜底网: 窗没报整理好了")
            self.note("todo_spawned")
        return True


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except (OSError, TypeError):
        return None
