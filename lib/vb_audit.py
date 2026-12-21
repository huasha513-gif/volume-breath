#!/usr/bin/env python3
"""呼吸前派兵查漏 + 没有待办本时自动建两本. 只管"什么时候起兵、起什么兵、兵回来怎么交", 不碰会话文件和接回.

起法: 等窗报"整理好了"(breath todo-done)才起; 窗忘了报就走兜底网(vb_flow.todo_net_step, 只看时间):
      回忆写好后待办本、窗、人都安静 N 分钟 → 提醒一次; 提醒后再安静 N 分钟还没报 → 程序替窗起兵.
兵没收完, 引擎不接回(hold); 兵收完交回一张纸条(递进窗). 兵超时/没起成/没跑完: 记一笔、交一张"没跑成"的纸条, 不拦呼吸.
兵的提示词只认这个窗的这两本、这个窗的这份会话文件, 最前面钉"只许改这两本"(words/audit_prompt.md).
"""
import datetime
import fcntl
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
import vb_cycle  # noqa: E402

PROMPT_FILE = os.path.join(os.path.dirname(HERE), "words", "audit_prompt.md")
ROLL_RE = re.compile(r"去重并了\s*(\d+)\s*条[｜|]\s*判不成立没加\s*(\d+)\s*条")
HEAD_RE = re.compile(r"核账兵交回[｜|]\s*补\s*(\d+)\s*处[｜|]\s*挪完结\s*(\d+)\s*条[｜|]\s*拿不准\s*(\d+)\s*条")
SAY_RETRY_S = 60.0
SAY_TRIES = 3
EMPTY_MCP_CONFIG = '{"mcpServers":{}}'   # 配 --strict-mcp-config: 项目 .mcp.json、你自己全局配的、账号连接器的 MCP 一个都不起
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


def ready_path(sid):
    return os.path.join(state_dir(), sid + ".ready")


def mark_ready(sid, now=None):
    """窗(或人)报"放行": 记个时刻, 接回那头认这一声(要在这回呼吸开始以后记的才算)."""
    p = ready_path(sid)
    with open(p, "a"):
        pass
    t = now if now is not None else time.time()
    os.utime(p, (t, t))
    return p


def ready_signal_at(sid):
    try:
        return os.path.getmtime(ready_path(sid))
    except OSError:
        return None


def clear_signals(sid):
    for p in (report_path(sid), ready_path(sid)):
        try:
            os.remove(p)
        except OSError:
            pass


def human_path(sid):
    return os.path.join(state_dir(), sid + ".human.txt")


def push_human(sid, text):
    """给人看的话(tmux 里也想让人在屏上知道的): 追加一行, 钩子下次醒来读出来显示并清掉."""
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


def book_key(cfg=None):
    """可选的本子名: 环境变量 VOLUME_BREATH_BOOK_KEY 优先, 再看 config 的 book_key; 都没有 = None(照旧按目录算).
    只留字母数字下划线横线(别的换成下划线, 改过的再加 6 位哈希免得撞名), 所以不会写出数据目录外面去."""
    raw = (os.environ.get("VOLUME_BREATH_BOOK_KEY") or "").strip() or str((cfg or {}).get("book_key") or "").strip()
    if not raw:
        return None
    safe = re.sub(r"[^\w\-]+", "_", raw).strip("_")[:60]
    if safe != raw or not safe:
        safe = (safe or "key") + "_" + hashlib.sha1(raw.encode()).hexdigest()[:6]
    return safe


def auto_dir(cwd, cfg=None):
    return os.path.join(cfgmod.data_dir(), "books", book_key(cfg) or project_key(cwd))


def auto_paths(cwd, cfg=None):
    d = auto_dir(cwd, cfg)
    return os.path.join(d, "待办.md"), os.path.join(d, "完结.md")


def books_for(cfg, cwd):
    """这个窗这回用哪两本 → dict(todo, done, auto, exists). 配了待办本就原样用(不改格式、不另建); 没配才用自己数据目录里的两本(没有就待建)."""
    t, d = auto_paths(cwd, cfg)
    if cfg.get("todo_book") and os.path.abspath(cfg["todo_book"]) != os.path.abspath(t):
        return {"todo": cfg["todo_book"], "done": cfg.get("todo_done"), "auto": False, "exists": os.path.isfile(cfg["todo_book"])}
    return {"todo": t, "done": d, "auto": True, "exists": os.path.isfile(t)}


TODO_HEAD = ("# 待办本（volume-breath 自动建的）\n\n"
             "> 每次呼吸前，核账兵把这一段对话里答应了、没办完的记在这里；办完的挪去同目录的「完结.md」。\n"
             "> 一条一行：`- 年-月-日 时:分｜内容｜到哪｜下一步｜等谁`。用自己的待办本：在 config.json 里设 todo_book / todo_done。\n\n")
DONE_HEAD = ("# 完结本（volume-breath 自动建的）\n\n"
             "> 待办本里办完、作废的条目原文挪到这里，下面一行写依据和日期。\n\n")


def ensure_auto_books(cwd, cfg=None):
    """建两本(已有的不动). 返回 True = 这回新建了."""
    t, d = auto_paths(cwd, cfg)
    os.makedirs(os.path.dirname(t), exist_ok=True)
    made = False
    for p, head in ((t, TODO_HEAD), (d, DONE_HEAD)):
        try:
            with open(p, "x", encoding="utf-8") as f:   # 排他新建: 两个会话同时第一次建, 后到的不会把先建的冲掉
                f.write(head)
            made = True
        except FileExistsError:
            pass
    return made


# ───────────────────────── 写入锁 ─────────────────────────
def lock_targets(books):
    """兵实际会写的每个文件(非空的待办本、完结本, 0.2.10 R3 起还有漏记文件 gap)的真实路径, 去重、排序:
    软链别名、共用同一本、别的窗把同一个文件配成自己的待办本, 都归到同一把锁."""
    ps = {os.path.realpath(p) for p in (books.get("todo"), books.get("done"), books.get("gap")) if p}
    return sorted(ps)


def lock_path(target):
    """一个路径对应的锁文件: 放在本子真实路径的旁边, 叫 .<真实文件名>.breath.lock. 按真实路径定位, 软链别名、
    不同数据目录(VOLUME_BREATH_HOME / CLAUDE_CONFIG_DIR 不同)指到同一本时, 拿的都是同一个锁文件."""
    real = os.path.realpath(target)
    return os.path.join(os.path.dirname(real), "." + os.path.basename(real) + ".breath.lock")


def try_lock(books):
    """对兵要写的每个真实路径按固定顺序各拿一把独占文件锁(不等). 返回 (句柄列表, None) = 全拿到; (None, "busy") = 有一把被别的兵握着;
    (None, "error:...") = 锁文件开不了/锁不上. 任何一把没拿到就把已拿的全放掉. 进程死了内核自动放锁; 句柄默认不让子进程继承(起兵时单独传给兵)."""
    fds = []
    try:
        for target in lock_targets(books):
            p = lock_path(target)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o644)
            fds.append(fd)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        unlock(fds)
        return None, "busy"
    except OSError as ex:
        unlock(fds)
        return None, f"error:{type(ex).__name__}"
    if not fds:
        return None, "error:NoTarget"
    return fds, None


def unlock(fds):
    """只关自己手里的这份句柄, 不用 LOCK_UN(它会连兵手里同一个打开的文件描述一起放掉). 传给兵的话, 锁还跟着兵握着, 兵退出才真放."""
    for fd in fds or ():
        try:
            os.close(fd)
        except OSError:
            pass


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


def label_prompt(tpl, cfg):
    """0.2.13: 兵的提示词里也用配置的称呼(human_label; 没填 = 照旧"对方")."""
    hl = (cfg or {}).get("human_label")
    return tpl.replace("对方", hl) if hl and hl != "对方" else tpl


def build_prompt(tpl, *, todo, done, session_file, workdir, since_iso, name, auto, gap=None):
    su, sl = since_text(since_iso)
    return fill(tpl, TODO_BOOK=todo, DONE_BOOK=done or "(没有配完结本: 办完的条目挪进待办本末尾「已办完」一节)", SESSION_FILE=session_file,
                WORKDIR=workdir, SINCE_UTC=su, SINCE_LOCAL=sl, NAME=name,
                GAP_FILE=(gap or "(这个窗没有单独的漏记文件, 漏记若有就在待办本里)"),
                # 0.2.10 R3: 有漏记文件时, 第一行和"别的不碰"那条都把它列进可写范围(只许加预判行), 跟第 4 条不打架
                GAP_SCOPE=(f"，外加往漏记文件 {gap} 里每条下面加预判行（那个文件别的一个字不动）" if gap else ""),
                WRITE_SET=("这两本和那个漏记文件" if gap else "这两本"),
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
    for p in (books.get("todo"), books.get("done"), books.get("gap")):      # gap = 程序追加的漏记文件(0.2.10: 兵只许往每条下面加建议处置行)
        if p:
            for r in _rule_paths(p):
                allow += [f"Read({r})", f"Edit({r})"]
    return ["--tools", "Read,Grep,Glob,Edit,Write", "--permission-mode", "dontAsk", "--allowedTools", *allow]


MODEL_UNKNOWN_MARKS = ("unrecognized_model", "isn't described by this version's model catalog", "model not found", "There's an issue with the selected model")


def audit_argv_env(cfg, base_env=None, *, session_file=None, books=None, wd=None):
    env = {k: v for k, v in (base_env or os.environ).items() if k not in ("TMUX", "TMUX_PANE")}
    env["VOLUME_BREATH_INNER"] = "1"
    cmd = cfg.get("audit_cmd")
    if cmd:
        return [str(x) for x in cmd], env
    model = cfg.get("audit_model") or "sonnet"
    if model == "sonnet" and cfg.get("audit_model_id"):
        env["ANTHROPIC_DEFAULT_SONNET_MODEL"] = cfg["audit_model_id"]
    return ([cfg["claude_bin"], "-p", "--setting-sources", "project", "--strict-mcp-config", "--mcp-config", EMPTY_MCP_CONFIG,
             "--model", model, "--effort", cfg.get("audit_effort") or "high"]
            + audit_permission_args(session_file, books or {}, wd)), env


def summarize(text):
    m = HEAD_RE.search(text[:2000])
    if m:
        a, b, z = (int(x) for x in m.groups())
        out = f"补了 {a} 处、挪完结 {b} 条、拿不准 {z} 条"
        r = ROLL_RE.search(text[m.end():m.end() + 200])
        if r:
            out += f"、去重并了 {r.group(1)} 条、判不成立没加 {r.group(2)} 条"
        return out
    return "兵交回了，但没按格式写数目，请自己看交回单"


class Outbox:
    """要递进窗的纸条排队: 窗忙/框里有草稿递不进就隔 retry_s 再试, 试满 tries 次放过. 递进一张后窗要开一轮, 这几秒里 pending() 都是 True."""

    def __init__(self, say=None, now=time.time, log=None, mail=None, mail_ttl_s=1800):
        self.say, self.now = say, now
        self.log = log or (lambda *_: None)
        self.items = []             # [{text, tries, at, max, retry}]
        self.hold_until = 0.0
        self.mail = mail            # 0.2.31: vb_mailbox.Mailbox 或 None(None = 老样子, 递不进就重试到放过); 有的话: 第一回递不进输入框就把纸条放进待递队列, 钩子下次醒来带进模型那一轮
        self.mail_ttl_s = mail_ttl_s
        self.detour = None          # 0.2.32: 岔路账回调 detour(kind, text, need=False), 引擎设; None = 不记

    def _det(self, kind, text, need=False):
        if self.detour is not None:
            try:
                self.detour(kind, text, need)
            except Exception:
                pass

    def put(self, text, tries=SAY_TRIES, retry_s=SAY_RETRY_S, still_valid=None, on_sent=None, on_drop=None,
            silent_since=None, stale_at_graft=True):
        """still_valid: 递之前再问一次前提还在不在(比如"对方没回"), 不在了就撤下不递; on_sent: 真递进窗了才回报(进了待递队列、试满交给钩子的也算);
        on_drop: 撤下或试满放过时回报.
        silent_since / stale_at_graft: 只在有待递队列时用, 见 vb_mailbox.Mailbox.publish."""
        if self.say is not None:
            self.items.append({"text": text, "tries": 0, "at": 0.0, "max": tries, "retry": retry_s,
                               "valid": still_valid, "sent": on_sent, "drop": on_drop, "mid": None,
                               "silent_since": silent_since, "stale": stale_at_graft})

    @staticmethod
    def _call(fn):
        if fn is not None:
            try:
                fn()
            except Exception:
                pass

    def _mail_do(self, fn, *a):
        try:
            return fn(*a)
        except Exception as ex:                 # 待递队列出任何岔子都不能拦呼吸: 退回老样子
            self.log(f"待递队列出错 {type(ex).__name__}: {ex}(这张照老办法处理)")
            return None

    def flush(self):
        t = self.now()
        for o in list(self.items):
            if t < o["at"]:
                break                      # 排头的还没到重试时刻: 后面的也等, 纸条按先后递
            if o.get("valid") is not None:
                try:
                    still = bool(o["valid"]())
                except Exception as ex:          # 前提核不了 = 当前提不成立: 不递、不算递达, 标记照样收尾
                    self.log(f"纸条前提核验出错 {type(ex).__name__}: {ex}")
                    still = False
                if not still:
                    self.items.remove(o)
                    self.log(f"纸条前提已不成立, 撤下没递: {(o['text']() if callable(o['text']) else o['text'])[:40]}…")
                    if o["mid"]:
                        self._mail_do(self.mail.withdraw, o["mid"], "前提不成立")
                    self._call(o.get("drop"))
                    continue
            got = self._mail_do(self.mail.claim, o["mid"], "tmux") if o["mid"] else True
            if got is None:
                got = True                 # 队列自己出错(不是"被别人领走"): 当没有队列, 照老办法往输入框递
            if not got:
                # 队里那张已经不在 pending: 钩子带走了(算递到了)、或过期/被撤了
                where = self._mail_do(self.mail.state_of, o["mid"])
                self.items.remove(o)
                if where == "taken_hook":
                    self.hold_until = max(self.hold_until, t + AFTER_SAY_S)   # 钩子带进去的, 窗要开一轮, 同样不许抢在前面接回
                    self.log(f"纸条已由钩子带进窗了(窗忙时递的): {(o['text']() if callable(o['text']) else o['text'])[:40]}…")
                    self._call(o.get("sent"))
                else:
                    self.log(f"纸条在待递队列里已是 {where}, 不再递")
                    self._call(o.get("drop"))
                continue
            ok, txt = False, ""
            try:
                txt = o["text"]() if callable(o["text"]) else o["text"]
                ok = bool(self.say(txt))
            except Exception as ex:
                self.log(f"纸条递送出错 {type(ex).__name__}: {ex}")
            if ok:
                self.items.remove(o)
                self.hold_until = max(self.hold_until, t + AFTER_SAY_S)
                self.log(f"递了纸条: {txt[:40]}…")
                self._call(o.get("sent"))
                break                      # 一张递进去窗要开一轮, 下一张等它说完
            if o["mid"]:
                self._mail_do(self.mail.release, o["mid"])      # 领了没打成, 放回队里让钩子还能带
            elif self.mail is not None and txt:
                o["mid"] = self._mail_do(self.mail.publish, txt, self.mail_ttl_s, o.get("silent_since"), o.get("stale", True))
                if o["mid"]:
                    self.log(f"纸条递不进输入框, 放进待递队列(下一次钩子醒来带进窗): {txt[:40]}…")
                    self._det("纸条改走钩子", f"纸条递不进输入框, 改走钩子带进来: {txt[:30]}")
            o["tries"] += 1
            o["at"] = t + o["retry"]
            if o["tries"] >= o["max"]:
                self.items.remove(o)
                if o["mid"]:
                    # 0.2.31: 试满不再"放过": 纸条留在待递队列里等钩子(到时限才作废), 引擎这边按"交出去了"算
                    self.log(f"纸条试了 {o['max']} 次没打进输入框, 留在待递队列等钩子带进窗(时限 {int(self.mail_ttl_s)}s): {str(txt)[:60]}")
                    self._call(o.get("sent"))
                else:
                    self.log(f"纸条试了 {o['max']} 次都没递进窗, 放过: {str(txt)[:60]}")
                    self._det("纸条被丢", f"纸条试了 {o['max']} 次没递进窗被放过: {str(txt)[:30]}", need=True)
                    self._call(o.get("drop"))
            break

    def pending(self):
        return bool(self.items) or self.now() < self.hold_until


class Auditor:
    """一次呼吸里的核账兵. 引擎在等接回的循环里每几秒调一次 tick(); tick() 返回 True = 兵还没收完, 先别接回."""

    def __init__(self, *, sid, cfg, cwd, session_file, books, started_at, ready_at=None, say=None, busy=None, log=None,
                 now=time.time, since_iso=None, name=None, notes_dir=None, outbox=None):
        self.sid, self.cfg, self.cwd, self.path = sid, cfg, cwd, session_file
        self.books, self.started_at, self.ready_at = books, started_at, ready_at
        self.say, self.busy_fn = say, busy
        self.log = log or (lambda *_: None)
        self.box = outbox if outbox is not None else Outbox(say, now, self.log)
        self.now, self.since_iso = now, since_iso
        self.name = name or (os.path.basename((cwd or "").rstrip("/")) or "这个窗")
        self.notes_dir = notes_dir
        self.reminded_at = None
        self.spawned = False
        self.reason = None
        self.proc = self.au = None
        self.finished = False
        self.result = None
        self.lock_fd = None
        self.bound = None          # 0.2.10 R2: 核过的范围 {"human": 起兵时最后一句对方的话, "books": 收工放锁前各本的样子}
        self.lock_wait_since = None
        self.lock_told = False
        self.finished_at = None
        self.forced = None         # 0.2.19: 引擎撞线/撞墙直接接回时记下缘由; 之后交回的纸条换口径(不问同意、不放行)

    # —— 纸条 ——
    def note(self, kind, **kw):
        text = vb_notes.render(kind, self.notes_dir, **kw)
        push_human(self.sid, text)
        self.box.put(text)
        return text

    @property
    def outbox(self):
        return self.box.items

    @property
    def hold_until(self):
        return self.box.hold_until

    def flush(self):
        self.box.flush()

    # —— 起兵 ——
    def _get_lock(self):
        """起兵前拿这两本的锁. True = 拿到了, 可以起; False = 这拍不起: 别的会话的兵在改这两本(下一拍再试), 或锁上不了/等太久(已交"没跑成"纸条, 不起兵)."""
        if self.lock_fd is not None:
            return True
        fds, err = try_lock(self.books)
        if fds is not None:
            self.lock_fd = fds
            self.lock_wait_since = None
            return True
        if err != "busy":
            self.log(f"写入锁拿不到({err}), 这回不起兵: {lock_targets(self.books)}")
            self.spawned = True
            self.au = None
            self.finish_fail(f"写入锁上不了（{err}），为免两个兵同时改这两本，这回不查漏了")
            return False
        t = self.now()
        if self.lock_wait_since is None:
            self.lock_wait_since = t
            self.log("另一个会话的兵正在改这两本，等它交回再起")
        if not self.lock_told:
            self.lock_told = True
            push_human(self.sid, vb_notes.render("books_busy", self.notes_dir))
        limit = float(self.cfg.get("audit_timeout") or 3600)
        if t - self.lock_wait_since > limit:
            self.spawned = True
            self.au = None
            self.finish_fail(f"另一个会话的兵一直握着这两本，等了超过 {int(limit // 60)} 分钟，这回不查漏了")
        return False

    def _release_lock(self):
        fds, self.lock_fd = self.lock_fd, None
        unlock(fds)

    def start(self, reason):
        """起兵. 返回 False = 锁被别的会话的兵握着, 没起(下一拍再试); True = 已处理(起了或没起成、已交了纸条)."""
        if not self._get_lock():
            return False
        try:
            self._start(reason)
        except BaseException:
            self._release_lock()
            raise
        return True

    def _start(self, reason):
        cfg = self.cfg
        root = cfg.get("audit_root") or os.path.join(cfgmod.data_dir(), "audit")
        now = datetime.datetime.now()
        base = os.path.join(root, f"{project_key(self.cwd)}_{now:%Y%m%d_%H%M%S}")
        os.makedirs(root, exist_ok=True)
        wd, k = base, 1
        while True:
            try:
                os.mkdir(wd)   # 原子建目录: 两个兵同一秒起, 后到的拿下一个号, 不撞同一个工地
                break
            except FileExistsError:
                k += 1
                wd = f"{base}_{k}"
        for src, nm in ((self.books["todo"], "待办_before.md"), (self.books.get("done"), "完结_before.md"), (self.books.get("gap"), "漏记_before.md")):
            if src and os.path.isfile(src):
                with open(src, "rb") as f, open(os.path.join(wd, nm), "wb") as g:
                    g.write(f.read())
        with open(cfg.get("audit_prompt") or PROMPT_FILE, encoding="utf-8") as f:
            tpl = f.read()
        tpl = label_prompt(tpl, cfg)
        prompt = build_prompt(tpl, todo=self.books["todo"], done=self.books.get("done"), session_file=self.path, workdir=wd,
                              since_iso=self.since_iso, name=self.name, auto=self.books["auto"], gap=self.books.get("gap"))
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
        self.pp, self.argv, self.env = pp, argv, env
        self.fell_back = False
        self.bound = {"human": vb_cycle.human_bound(self.path)}     # 0.2.10 R2: 起兵前封上界, 兵至少读到这里; 后来的话不算它核过
        try:
            self._spawn()
        except OSError as ex:
            self.finish_fail(f"没起成：{type(ex).__name__}")
            return
        push_human(self.sid, f"【呼吸·核账】已起兵查漏（工地 {wd}），他收完之前先不接回。")

    def _spawn(self):
        fin, fout, ferr = open(self.pp, "rb"), open(self.au["result"], "wb"), open(self.au["err"], "wb")
        try:
            self.proc = subprocess.Popen(self.argv, stdin=fin, stdout=fout, stderr=ferr, cwd=self.au["wd"],
                                         env=self.env, start_new_session=True,
                                         pass_fds=tuple(self.lock_fd or ()))
        finally:
            fin.close(); fout.close(); ferr.close()

    def _model_unknown(self):
        """兵的 stderr 说"这个模型号我不认"(旧版 CC 不认 audit_model_id)."""
        try:
            with open(self.au["err"], encoding="utf-8", errors="replace") as f:
                e = f.read(20000)
        except OSError:
            return False
        return any(k in e for k in MODEL_UNKNOWN_MARKS)

    def _retry_builtin_sonnet(self):
        """起兵失败又是模型不认: 去掉 ANTHROPIC_DEFAULT_SONNET_MODEL 重起一回, 用这版 CC 自带的 sonnet 别名. 起成返回 True."""
        if self.fell_back or "ANTHROPIC_DEFAULT_SONNET_MODEL" not in (self.env or {}):
            return False
        if not self._model_unknown():
            return False
        self.fell_back = True
        bad = self.env.pop("ANTHROPIC_DEFAULT_SONNET_MODEL")
        self.log(f"核账兵不认模型 {bad}, 去掉 ANTHROPIC_DEFAULT_SONNET_MODEL 重起一回(退到本版自带 Sonnet)")
        try:
            self._spawn()
        except OSError:
            return False
        self.au["t0"] = self.now()
        self.au["kill_at"] = None
        return True

    def finish_ok(self, text):
        if isinstance(self.bound, dict):        # 0.2.10 R2: 还握着锁时记下兵改完的各本(放锁以后别的写手才进得来)
            self.bound["books"] = vb_cycle.books_state([self.books.get("todo"), self.books.get("done"), self.books.get("gap")])
        self._release_lock()
        self.finished = True
        self.finished_at = getattr(self, "now", time.time)()
        self.result = {"ok": True, "text": text}
        self.note("audit_back_forced" if self.forced else "audit_back", summary=summarize(text) + ("（退到了本版自带 Sonnet）" if self.fell_back else ""), path=self.au["result"])

    def finish_fail(self, why):
        self._release_lock()
        self.finished = True
        self.finished_at = getattr(self, "now", time.time)()
        self.result = {"ok": False, "why": why}
        getattr(getattr(self, "box", None), "_det", lambda *a, **k: None)("核账兵没跑成", f"核账兵没跑成: {str(why)[:80]}", need=True)
        wd = self.au["wd"] if self.au else "(没建工地)"
        self.note("audit_fail_forced" if self.forced else "audit_fail", why=why, path=wd)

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
        if why and self._retry_builtin_sonnet():
            return
        self.log(f"核账兵收工 rc={rc} {t - self.au['t0']:.0f}s " + (f"失败: {why}" if why else "ok"))
        if self.fell_back:
            why = f"{why}（已退到本版自带 Sonnet 重起过一回）" if why else None
            if not why:
                text = "（核账兵退到了本版自带 Sonnet）\n" + text
        self.finish_fail(why) if why else self.finish_ok(text)

    # —— 每几秒一次 ——
    def tick(self):
        hold = self._tick()
        self.flush()
        return hold or self.box.pending()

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
        net_min = self.cfg.get("todo_net_min")
        net_min = 5.0 if net_min is None else float(net_min)        # 0.2.24: 没配 = 5; 0(或负数) = 关掉兜底网, 只等窗自己报整理好了
        step = None if net_min <= 0 else vb_flow.todo_net_step(
            started_at=self.started_at, ready_at=self.ready_at, todo_done_at=rep, now=t, audit_on=True, reminded_at=self.reminded_at,
            spawned=self.spawned, quiet_s=net_min * 60,
            book_mtime=_mtime(self.books["todo"]), last_talk_at=_mtime(self.path), busy=bool(self.busy_fn and self.busy_fn()))
        if step == "remind":
            self.reminded_at = t
            self.note("todo_remind")
        elif step == "spawn":
            if self.start("兜底网: 窗没报整理好了"):
                mark_reported(self.sid)          # 找人的钟从这一刻算(跟窗自己报是同一个信号)
                self.note("todo_spawned")
        return True


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except (OSError, TypeError):
        return None
