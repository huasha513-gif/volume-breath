#!/usr/bin/env python3
"""volume-breath 引擎: 一次呼吸的完整流程(写卷 → 核对 → 归档 → 拼块 → 接回 → 背书考), 状态落在 state/<会话号>.json.

只在 tmux 里的 Claude Code 上工作. 次序:
  开始纸条(窗对对方说一句 + 四样: 反思、新规矩补记忆、重写待办顶那行并贴出、整理待办并 breath todo-done 报整理好了; 这一张不列单子)
  → 报了整理好了才起核账兵(窗忘了报有兜底网, todo_net_min=0 关网) → 核账兵交回(或没跑成; 没派兵的回忆写好时)那一张才叫窗把单子逐条列给对方、问同意,
  对方明说"接吧"/同意, 窗跑 breath ready 放行;
  报了整理好了之后对方一直没说话: 15/30 分钟递两张找人纸条(第二张要窗先说一声再放行); 对方回过话但没说接吧: 从对方最后一句起每 15 分钟轻轻问一回(最多 2 张)
  (程序自己不发短信不打电话); 用量到兜底线还没放行, 递兜底纸条(先说一声再放行);
  回忆写好 + 核账兵交回 + 放行 + 窗空闲才接回: 在输入框打 /resume <会话号>(不回车) → 追加两行 → 回车重新读档; 接回后递【呼吸·完成】纸条让窗自己开口.
成没成由钩子在下一次真请求后按真用量核(不往窗里敲 /context).
用法: engine.py run --session SID --path TRANSCRIPT --cwd CWD --pane %N
      engine.py undo --session SID | status --session SID"""
import argparse
import datetime
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config as cfgmod  # noqa: E402
import vb_load  # noqa: E402
import vb_claude  # noqa: E402
import vb_purge  # noqa: E402


def _boot_core():
    """0.2.13: 配了称呼(human_label 不是"对方")或内核常数(core_consts), 内核按这套装进来, 记成 core 模块, 别处 import core 拿到同一份;
    都没配 = 原样的内核. 配置读不懂就退回原样(钩子不因配置坏掉)."""
    try:
        bc = cfgmod.load(None)
    except Exception:
        bc = {}
    human = bc.get("human_label") or vb_load.DEFAULT_HUMAN
    consts = bc.get("core_consts") or None
    if human == vb_load.DEFAULT_HUMAN and not consts:
        import core as plain
        return plain
    mod = vb_load.load_core(human=human, consts=consts)
    sys.modules["core"] = mod
    return mod


core = _boot_core()
import quiz as bq  # noqa: E402
import vb_audit  # noqa: E402
import vb_mailbox  # noqa: E402
import vb_flow  # noqa: E402
import vb_notes  # noqa: E402
import vb_cycle  # noqa: E402
import vb_health  # noqa: E402
import vb_cap  # noqa: E402
import vb_stamp
import vb_todomigrate  # noqa: E402
import vb_session  # noqa: E402
from vb_session import HumanWatch, first_usage_after_boundary, last_usage  # noqa: E402
from core import Run, Session, Stop, tmux, pane_state, idle_clean, sha256_text, TOKENS_RE, _text_of  # noqa: E402

# 0.2.14: 只认 CC 原样那一行: 行首(可带 ⎿ 和空格) "Context limit reached · /compact or /clear to continue"(2.1.281) 或 "· 0% remaining"(2.1.332), 整行就这些
WALL_RE = re.compile(r"^[\s\u00a0⎿]*Context limit reached\s*·\s*(?:/compact or /clear to continue|\d+% remaining)[\s\u00a0]*$")
WALL_TAIL_LINES = 14        # 0.2.14: 只看屏最底下这几行非空行(状态区), 往上滚过去的、工具结果里的字不算
WALL_QUIET_S = 30           # 0.2.14: 会话文件这么久没新写入才算撞墙(窗还在读文件/回话就不算)


def screen_shows_wall(text):
    """0.2.14: 屏幕文字最底部状态区里有没有 CC 原样的撞墙提示行. 正文/源码里提到那几个字不算."""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    return any(WALL_RE.match(ln) for ln in lines[-WALL_TAIL_LINES:])


# ───────────────────────── 状态文件 ─────────────────────────
SEEN_DIR = "seen"
SEEN_TTL_S = 7 * 86400      # 0.2.19 撞墙巡查只看最近一周钩子见过的会话
SEEN_REFRESH_S = 600        # 同一会话同一窗格, 十分钟内不重写记号


def seen_dir(create=True):
    d = os.path.join(cfgmod.data_dir(), SEEN_DIR)
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def mark_seen(sid, path, cwd, pane, now=None):
    """0.2.19: 钩子每回见到会话就记一笔"哪个会话在哪个窗格"(撞墙巡查靠它; 撞墙时钩子多半不响). 出错不拦."""
    if not (sid and path and pane):
        return
    now = time.time() if now is None else now
    p = os.path.join(seen_dir(), re.sub(r"[^A-Za-z0-9_.-]", "_", sid) + ".json")
    try:
        with open(p, encoding="utf-8") as f:
            old = json.load(f)
        if (old.get("pane") == pane and old.get("path") == path and (old.get("config") or "") == (os.environ.get("VOLUME_BREATH_CONFIG") or "")
                and now - float(old.get("at") or 0) < SEEN_REFRESH_S):
            return
    except (OSError, ValueError):
        pass
    try:
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"sid": sid, "path": path, "cwd": cwd or "", "pane": pane, "at": now,
                       "config": os.environ.get("VOLUME_BREATH_CONFIG") or ""}, f, ensure_ascii=False)   # 0.2.25: 记下见到它时用的是哪份配置
        os.replace(tmp, p)
    except OSError:
        pass

def state_dir(create=True):
    d = os.path.join(cfgmod.data_dir(), "state")
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def state_path(sid, create=True):
    return os.path.join(state_dir(create), sid + ".json")


def calib_path(sid, create=True):
    return os.path.join(state_dir(create), sid + ".calib.json")


def read_calib(sid):
    """0.2.15: 上一回接回按真用量校出的开场包以外的固定量 {"overhead": 数, ...}; 没有/读不了返回 {}."""
    try:
        with open(calib_path(sid, create=False), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_calib(sid, **kw):
    d = read_calib(sid)
    d.update(kw)
    tmp = calib_path(sid) + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, calib_path(sid))
    return d


def read_state(sid):
    try:
        with open(state_path(sid, create=False), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_state(sid, **kw):
    st = read_state(sid)
    st.update(kw)
    st["updated"] = time.time()
    tmp = state_path(sid) + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, state_path(sid))
    return st


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def extras_busy(st):
    """0.2.56: 上一回接回以后补做的(地标/周记)还在跑: 别再起一回呼吸, 两回会同时写卷册."""
    return bool(st.get("extras_pid")) and pid_alive(st.get("extras_pid"))


def door_key_of(cfg, pane, path):
    """0.2.42/0.2.56: 窗的"门牌"(换了新会话号也认得): 配了 book_key 用它; 没配用 tmux 会话名+项目目录."""
    k = os.environ.get("VOLUME_BREATH_BOOK_KEY") or (cfg or {}).get("book_key")
    if not k and pane:
        try:
            name = (tmux("display-message", "-p", "-t", pane, "#{session_name}").stdout or "").strip()
        except Exception:
            name = ""
        k = f"{name}@{os.path.basename(os.path.dirname(os.path.abspath(path)))}" if name and path else ""
    return f"door_{re.sub(r'[^A-Za-z0-9_.@-]', '_', str(k))[-150:]}" if k else None


AUTO_RESERVE_X = 1.5      # 写回忆期间实测长的量 × 这么多 = 墙到开始线至少留的
AUTO_RESERVE_MAX = 0.30   # 最多留窗口的这么多
WALL_FRACTION = 0.92      # Claude Code 的墙大约在窗口的九成二(窗口减去给输出留的那一截; 262144 的窗实测 243061 撞墙)


def auto_floor(cfg):
    """自动开始线最低挪到哪(窗口×70%); 用量还没到这儿, 钩子连量都不用量."""
    t = int(cfg.get("trigger_tokens") or 0)
    window = int(cfg.get("window_tokens") or t / 0.88)
    return min(t, int(window * WALL_FRACTION) - int(window * AUTO_RESERVE_MAX))


def auto_trigger(cfg, keys=()):
    """0.2.56: 开始线按窗口和实测增长往前挪: 墙(窗口×0.92) - min(上回"开始到接回又长了多少"×1.5, 窗口×30%), 比 trigger_tokens 低才用它.
    返回 (开始线, 一句为什么; 没挪就空). 没开开关 / 还没量过 = 原样 trigger_tokens."""
    t = int(cfg.get("trigger_tokens") or 0)
    if not t or not cfg.get("trigger_auto_reserve", False):
        return t, ""
    window = int(cfg.get("window_tokens") or t / 0.88)
    grown = None
    for key in keys:
        key = key() if callable(key) else key
        v = read_calib(key).get("grown") if key else None
        if isinstance(v, (int, float)) and v > 0:
            grown = int(v)
            break
    if not grown:
        return t, ""
    reserve = min(int(grown * AUTO_RESERVE_X), int(window * AUTO_RESERVE_MAX))
    eff = int(window * WALL_FRACTION) - reserve
    if eff >= t:
        return t, ""
    return eff, (f"开始线 {t} 往前挪到 {eff}: 窗口 {window}(墙约 {int(window * WALL_FRACTION)}), 上回写回忆期间又长了 {grown}, "
                 f"按 {AUTO_RESERVE_X} 倍留 {reserve}, 免得写的时候顶到模型自己的墙")


NOT_IN_TMUX ="volume-breath 只在 tmux 里运行的 Claude Code 上工作；现在不在 tmux 里，不会呼吸。（开法：tmux new -s work，再在里面运行 claude）"


def in_tmux(env=None):
    """TMUX 和 TMUX_PANE 都在、tmux 命令也找得到才算在 tmux 里; 拿不准就算不在."""
    env = env if env is not None else os.environ
    return bool(env.get("TMUX") and env.get("TMUX_PANE") and shutil.which("tmux"))


def make_args(cfg, sid, path, cwd):
    d = cfgmod.data_dir()
    a = argparse.Namespace(**{k: v for k, v in cfg.items() if not k.startswith("_")})
    a.session, a.path, a.cwd, a.name = sid, path, cwd, os.path.basename(cwd.rstrip("/")) if cwd else None
    a.backup_root = os.path.join(d, "runs")
    a.volumes_root = os.path.join(d, "volumes")
    a.run_dir = None
    a.head_uuid = None
    a.words_version = None
    a.no_archive = False
    a.model = cfg.get("model")
    a.archive_threshold = int(cfg["archive_threshold"])
    return a


def apply_core_config(cfg):
    core.BANNED = tuple(cfg.get("banned_words") or ())
    core.ARCHIVE_THRESHOLD_TOKENS = int(cfg["archive_threshold"])
    core.DROP_OPEN_PACK = bool(cfg.get("drop_open_pack", True))
    core.DROP_PROBE = bool(cfg.get("drop_probe", True))
    core.COUNT_THINKING = bool(cfg.get("count_thinking", False))
    td = cfg.get("think_deduct") or "share"
    core.THINK_DEDUCT = td if td in ("share", "tokens") else "share"                    # 0.2.31(分支): 写错了按缺省
    te = cfg.get("token_estimator") or "flat"
    core.TOKEN_ESTIMATOR = te if te in ("flat", "cjk") else "flat"
    core.CUT_TIERS = bool(cfg.get("cut_tiers", True))
    core.IMAGE_COUNT = cfg.get("image_count") or "fixed"
    try:
        core.ARCHIVE_TOC_KEEP = max(0, int(cfg.get("archive_toc_keep") or 0))     # 写错了(非数字)按缺省 0 = 不变
    except (TypeError, ValueError):
        core.ARCHIVE_TOC_KEEP = 0
    try:
        core.ARCHIVE_TOC_OLD_LINES = max(0, int(cfg.get("archive_toc_old_lines") or 0))
    except (TypeError, ValueError):
        core.ARCHIVE_TOC_OLD_LINES = 0
    core.ARCHIVE_PATH_SHORT = bool(cfg.get("archive_path_short", False))
    core.STUB_TOOL_RESULTS = bool(cfg.get("stub_tool_results", False))
    core.STUB_THRESHOLD_TOKENS = max(500, int(cfg.get("stub_threshold_tokens") or 1500))
    core.STUB_HEAD_TOKENS = max(50, int(cfg.get("stub_head_tokens") or 300))
    core.STUB_TAIL_TOKENS = max(50, int(cfg.get("stub_tail_tokens") or 300))
    core.STUB_TOOL_IMAGES = bool(cfg.get("stub_tool_images", True))
    mode = str(cfg.get("stub_cut_mode") or "shrink").strip().lower()
    core.STUB_CUT_MODE = mode if mode in core.STUB_CUT_MODES else "shrink"     # 写错了按缺省 shrink(总量真降的那种)
    core.set_dialect(core.Dialect(stamped=bool(cfg.get("human_lines_stamped", False))))
    vb_session.HER_ONLY = bool(cfg.get("human_lines_stamped", False))
    core.set_her_sources(cfg.get("her_names"), cfg.get("her_call_tools"))
    vb_notes.HUMAN = cfg.get("human_label") or None


# ───────────────────────── 引擎 ─────────────────────────
class Engine(Run):
    def door_key(self):
        """0.2.42: 这个窗的"门牌": 换了新会话号, 开场包的实测值还能接着用. 配了 book_key 用它; 没配用 tmux 会话名+项目目录."""
        return door_key_of(getattr(self, "cfg", None), getattr(self, "pane", None), getattr(self, "path", None))

    def overhead_hint(self):
        """本会话上一回接回校出的固定量; 没校过返回 None(开场包按 pack_floor 保底)."""
        v = read_calib(self.sid).get("overhead")
        if not isinstance(v, (int, float)):
            return None
        if getattr(self, "dir", None):
            self.log(f"开场包以外的固定量 {int(v)}: 按本会话上一回接回的真用量")
        return v

    def growth_reserve(self):
        """0.2.50: 本会话(或同门牌)上一回切点到接回之间实际长了多少, 这回切点时先留出来."""
        top = int(self.cfg.get("growth_reserve_max") or 0)
        for key in (self.sid, self.door_key()):
            v = read_calib(key).get("grown") if key else None
            if isinstance(v, (int, float)):
                r = max(0, min(int(v), top))
                if r and getattr(self, "dir", None):
                    self.log(f"给等待期间会长的量先留 {r}(上回实际长了 {int(v)}): 目标上限按少这么多算切点")
                return r
        return 0

    def pack_floor(self):
        """0.2.42: 本会话没校过时开场包的保底: 同一门牌上一回实测的开场包总量; 门牌也没有 = 缺省保底."""
        door = self.door_key()
        v = read_calib(door).get("pack_total") if door else None
        measured = isinstance(v, (int, float))
        floor = int(v) if measured else super().pack_floor()
        if getattr(self, "dir", None) and not isinstance(read_calib(self.sid).get("overhead"), (int, float)):
            self.log(f"开场包: 本会话还没有实测, 至少按 {floor} 算(" + (f"门牌 {door} 上一回接回的实测" if measured else "门牌也没有记录, 缺省保底") + ")")
        return floor

    def __init__(self, args, cfg, pane):
        super().__init__(args)
        self.cfg, self.pane = cfg, pane
        self.grafted_info = None
        self.auditor = None

    def start_extras(self):
        """0.2.56: 接回成了, 挪到后面的地标/周记/月记在后台线程补; 跑着时状态里记 extras_pid, 钩子不会再起一回呼吸."""
        if not self.defer_on() or not getattr(self, "resumed", False):
            return None
        self.st(extras_pid=os.getpid(), extras_since=time.time())

        def go():
            try:
                self.run_deferred_extras()
            except Exception as ex:
                self.detour("接回后补做出错", f"{type(ex).__name__}: {ex}(会话已接上, 不碰; 下回呼吸照常)")
                self.log(f"接回后补做出错 {type(ex).__name__}: {ex}(不碰已接上的会话)")
            finally:
                self.st(extras_pid=None, extras_done=time.time())
        th = threading.Thread(target=go, daemon=True)
        th.start()
        self.log("接回后在后台补: 这回归档卷的地标、周记、月/季/年记")
        return th

    def join_extras(self, th, timeout=3600.0):
        if th is None:
            return
        th.join(timeout)
        if th.is_alive():
            self.log(f"接回后补做 {timeout:.0f}s 还没完, 不等了(状态里 extras_pid 仍在, 进程退出就清)")
        self.save()

    def st(self, **kw):
        return write_state(self.sid, **kw)

    def drop_list_path(self):
        return getattr(self.args, "drop_list", None) or os.path.join(state_dir(False), f"drop_list_{self.sid}.json")

    # —— 总流程 ——
    def run(self):
        a = self.args
        try:
            self.started = time.time()
            self.st(phase="writing", pid=os.getpid(), run_dir=self.dir, pane=self.pane, path=self.path,
                    started=self.started, error=None, vol_dir=self.vols.dir)
            _, why = auto_trigger(self.cfg, (self.sid, self.door_key))
            if why:
                self.log(why)
            self.log(f"开始呼吸 sid={self.sid} 触发={self.cfg['trigger_tokens']} 兜底={self.cfg.get('fallback_tokens')} 目标留原话={a.keep_raw}(只算原话, 不含回忆块和开场包) 摘要词={a.words}")
            self.cycle = vb_cycle.Cycle(os.path.join(state_dir(), self.sid + ".cycle.json"))
            self.cyc = self.cycle.begin()
            if self.cyc["n"] > 1:
                self.log(f"本周期第 {self.cyc['n']} 回呼吸(整理好了记号 {self.cyc['todo_done_at']}, 核账兵交回记号 {self.cyc['audit_back_at']})")
            self.clear_old_signals()
            if not getattr(self.vols, "entries", True) and self.cfg.get("preflight_first", True):
                import vb_preflight      # 0.2.58: 首回呼吸先现场体检(只读); 会话读不出、写卷程序找不到就不开, 免得停在半路
                why = vb_preflight.first_gate(self.sid, self.path, a.cwd or "", self.pane, self.cfg, getattr(self.vols, "dir", None))
                if why:
                    raise Stop(f"首回呼吸体检没过, 这回不开: {why}(体检: breath preflight --session {self.sid})")
                self.log("首回呼吸: 开工前体检过了(会话文件、写卷程序)")
            vb_notes.CARD = bool(self.cfg.get("todo_card_cmd"))
            self.pick_claude()
            self.purge_texts()
            self.backup()
            self.plan()
            # 0.2.10: 开始纸条在起笔写卷之前就排进队(写卷一开头就失败也照发, 窗不会只收到"建账本"那句就没下文)
            self.mail = vb_mailbox.Mailbox(self.sid) if self.cfg.get("note_via_hook", True) else None   # 0.2.31: 递不进输入框的纸条改走钩子(配置 note_via_hook)
            self.outbox = vb_audit.Outbox(self.say, log=self.log, mail=self.mail, mail_ttl_s=float(self.cfg.get("note_hook_ttl_s") or 1800))
            self.outbox.detour = self.detour
            self.hw = HumanWatch(self.path)
            self.audit_begin()
            self.todo_automigrate()
            self.send_start_note()
            self.notify("开始", "开始呼吸了。")
            self.reach_start()
            self.start_write()
            self.wait_both()
            self.assemble_block()
            self.st(block_chars=len(self.block), block_info=self.block_info)
            self.wait_and_graft()
            extras = self.start_extras()      # 0.2.56: 一接上就在后台补, 不等后面背书考、窗开口那些
            self.after_graft()
            self.notify("接回成功", "接回成功了。")
            self.drain_audit()
            self.join_extras(extras)
            self.log("呼吸完成")
            self.notify_flush()
            return 0
        except Stop as e:
            self.fail(str(e))
            return 1
        except Exception as e:
            self.fail(f"脚本出错 {type(e).__name__}: {e}")
            raise

    def purge_texts(self):
        """0.2.45: 剔除名单里带 texts 的句子, 开工第一步(备份之前)从会话文件、卷册、本会话各回的备份里抹掉, 指纹重封."""
        try:
            texts, short = vb_purge.load_texts(self.drop_list_path())
            if short:
                self.log(f"剔除名单里有 {len(short)} 句太短(不到 {vb_purge.MIN_CHARS} 字)或不是字, 没按它抹")
            done_path = os.path.join(state_dir(), self.sid + ".purged.json")
            texts, done = vb_purge.pending(texts, done_path)
            if not texts:
                return
            roots = vb_purge.runs_of(self.args.backup_root, self.sid)
            roots.append(self.cfg.get("audit_root") or os.path.join(cfgmod.data_dir(), "audit"))      # 核账兵工地里也拷着会话
            r = vb_purge.purge(texts, self.path, self.vols.dir, roots, core.parse_volume)
            self.vols = core.Volumes(self.args.volumes_root, self.key)      # 改过字了, 卷册重读
            self.entries = [dict(e) for e in self.vols.entries]
            self.landmarks_text = self.vols.landmarks()
            self.log(f"抹掉 {len(texts)} 句: 动了 {r['files']} 个文件 {r['hits']} 处, 重封指纹 {r['resealed']} 项"
                     + (f"; 写不了的 {len(r['failed'])} 个: {r['failed'][:3]}" if r["failed"] else ""))
            if r["failed"]:
                self.detour("抹除没抹全", f"{len(r['failed'])} 个文件写不了, 下回再抹", need=True)
            else:
                vb_purge.mark_done(texts, done, done_path)
        except Exception as ex:
            self.log(f"抹除出错 {type(ex).__name__}: {ex}(不拦呼吸, 下回再抹)")
            self.detour("抹除没抹全", f"{type(ex).__name__}: {ex}", need=True)

    def pick_claude(self):
        """0.2.41: 开局定好用哪个 claude 程序(写卷、核账兵、背书考同一个), 记进 run.log."""
        path, note = vb_claude.resolve(self.cfg)
        self.cfg["claude_bin"] = self.args.claude_bin = path
        self.log(note)

    def run_reach(self, kind):
        """0.2.45: 跑配置里的 reach_start_cmd / reach_call_cmd; 没配 = 不跑; 出错只记日志."""
        cmd = self.cfg.get(f"reach_{kind}_cmd")
        if not cmd:
            return
        name = {"start": "开始那条通知", "call": "放行前那通电话"}[kind]
        try:
            now, key = time.time(), f"reach_{kind}_at"
            last = read_state(self.sid).get(key)
            if last and now - last < float(self.cfg.get("reach_cmd_gap_s") or 0):
                self.log(f"找对方: {name}这个会话刚跑过, 这回不再跑")
                return
            label = self.cfg.get("notify_label") or self.sid[:8]
            self.st(**{key: now})
            r = subprocess.run([str(c).replace("{label}", label) for c in cmd], capture_output=True, text=True, errors="replace",
                               timeout=600, env={**os.environ, "VOLUME_BREATH_INNER": "1"})
            self.log(f"找对方: {name} rc={r.returncode} {(r.stdout or r.stderr).strip()[-200:]}")
        except Exception as ex:
            self.log(f"找对方: {name}没跑成 {type(ex).__name__}: {ex}(不拦呼吸)")

    def send_todo_card(self):
        """0.2.47: 待办表由程序发给对方(窗贴不贴都有); 一回呼吸一次; 出错只记日志."""
        cmd = self.cfg.get("todo_card_cmd")
        if not cmd or getattr(self, "_carded", False):
            return
        self._carded = True
        try:
            tool = os.path.join(os.path.dirname(HERE), "bin", "breath")
            r = subprocess.run([sys.executable, tool, "todo-view", "--session", self.sid, "--no-remind"], capture_output=True, text=True,
                               errors="replace", timeout=60, env={**os.environ, "VOLUME_BREATH_INNER": "1"})
            table = (r.stdout or "").strip()
            if r.returncode != 0 or "|" not in table:
                self.log(f"待办卡: 表没排出来(rc={r.returncode}): {(r.stderr or table)[-160:]}")
                return
            p = os.path.join(self.dir, "todo_card.md")
            with open(p, "w", encoding="utf-8") as f:
                f.write(table + "\n")
            label = self.cfg.get("notify_label") or self.sid[:8]
            s = subprocess.run([str(c).replace("{file}", p).replace("{label}", label) for c in cmd], capture_output=True, text=True,
                               errors="replace", timeout=60, env={**os.environ, "VOLUME_BREATH_INNER": "1"})
            self.log(f"待办卡: 发给对方 rc={s.returncode} {(s.stdout or s.stderr).strip()[-160:]}")
        except Exception as ex:
            self.log(f"待办卡没发出去 {type(ex).__name__}: {ex}(不拦呼吸)")

    def reach_start(self):
        if not self.cfg.get("reach_start_cmd"):
            return
        th = threading.Thread(target=self.run_reach, args=("start",), daemon=True)
        th.start()
        self.__dict__.setdefault("_notify_threads", []).append(th)

    def call_wait(self, use, now):
        """0.2.45: 离开始太近, 电话先缓一缓(兜底纸条和强制线跟着缓), 用量到硬顶就不缓."""
        return bool(self.cfg.get("reach_call_cmd") and not getattr(self, "_called", False)
                    and now - self.started < float(self.cfg.get("reach_call_after_s") or 0)
                    and (use or 0) < self.hard_line() and self.hw.last_since(self.started) is None)

    def call_her_once(self):
        """0.2.45: 不等对方就要往下走之前(兜底/强制/放行), 对方从开始到现在一句没回就打一通; 一回呼吸只一次; 接没接都照走."""
        if not self.cfg.get("reach_call_cmd") or getattr(self, "_called", False):
            return
        self._called = True
        if self.hw.last_since(self.started) is not None:
            self.log("找对方: 对方回过话, 不打电话")
            return
        self.run_reach("call")

    def tell_fail(self, why):
        """0.2.41: 呼吸没成时跑配置里的 fail_cmd(缺省没配 = 不跑); 同一会话 fail_cmd_gap_s 秒里只跑一次; 出错只记日志."""
        cmd = self.cfg.get("fail_cmd")
        if not cmd:
            return
        try:
            now = time.time()
            last = read_state(self.sid).get("fail_told_at")
            if last and now - last < float(self.cfg.get("fail_cmd_gap_s") or 0):
                self.log("没成通知: 这个会话刚通知过, 这回不再跑 fail_cmd")
                return
            label = self.cfg.get("notify_label") or self.sid[:8]
            values = {"{text}": f"【呼吸·没成】{label}：停在半路：{why}。run 目录 {self.dir}", "{why}": why, "{label}": label}
            argv = []
            for c in cmd:
                c = str(c)
                for k, v in values.items():
                    c = c.replace(k, v)
                argv.append(c)
            r = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=180,
                               env={**os.environ, "VOLUME_BREATH_INNER": "1"})
            self.log(f"没成通知 rc={r.returncode}")
            if r.returncode == 0:
                self.st(fail_told_at=now)
        except Exception as ex:
            self.log(f"没成通知没发出去 {type(ex).__name__}: {ex}")

    def notify(self, step, extra=""):
        """0.2.13: 三步(开始 / 回忆写好 / 接回成功或没成)各按配置 notify_cmd 通知一次; 后台线程跑, 同一步只通知一回, 出错只记日志."""
        cmd = self.cfg.get("notify_cmd")
        if not cmd:
            return False
        try:
            key = {"开始": "start", "回忆写好": "written", "接回成功": "result", "没成": "result"}.get(step, step)
            told = self.__dict__.setdefault("_notified", set())
            if key in told:
                return False
            told.add(key)
            label = self.cfg.get("notify_label") or self.sid[:8]
            text = f"【呼吸·{step}】{label}：{extra}run 目录 {self.dir}"
            argv = [str(c).replace("{text}", text) for c in cmd]

            def go():
                try:
                    r = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=180,
                                       env={**os.environ, "VOLUME_BREATH_INNER": "1"})
                    self.log(f"通知({step}) rc={r.returncode}")
                except Exception as ex:
                    self.log(f"通知({step})没发出去 {type(ex).__name__}: {ex}(不拦呼吸)")
            th = threading.Thread(target=go, daemon=True)
            th.start()
            self.__dict__.setdefault("_notify_threads", []).append(th)
            return True
        except Exception as ex:
            self.log(f"通知({step})出错 {type(ex).__name__}: {ex}(不拦呼吸)")
            return False

    def notify_flush(self, timeout=180.0):
        end = time.time() + timeout
        for th in list(self.__dict__.get("_notify_threads", [])):
            th.join(max(0.0, end - time.time()))

    def fail(self, why):
        self.log(f"呼吸停了: {why}")
        self.result.update(ok=False, error=why)
        try:
            self.save()
        except Exception:
            pass
        self.st(phase="failed", error=why, retry_after=time.time() + (3600 if self.blocked_final else 900), notified_fail=False)
        self.notify("没成", f"停在半路：{why}。")
        self.fail_note(why)
        self.tell_fail(why)
        self.notify_flush()

    def fail_note(self, why):
        """0.2.10: 开始纸条已经排进队/递出去了, 这回又没写成 → 补一张"回忆这回没写成、等下回"(同时把还没递出去的纸条尽量递掉). 出错只记日志."""
        ob = getattr(self, "outbox", None)
        if ob is None or not getattr(self, "pane", None):
            return
        try:
            text = vb_notes.render("fail", None, why=why, state="会话没动、回忆这回没写成，开始纸条里的事先不用做，稍后自动再试", run_dir=self.dir)
            ob.put(text, tries=60, retry_s=2.0)
            for _ in range(30):
                ob.flush()
                if not ob.pending():
                    break
                time.sleep(2)
        except Exception as ex:
            self.log(f"补发没成纸条出错 {type(ex).__name__}: {ex}")

    # —— 呼吸前派兵查漏 ——
    def say(self, text):
        """把一张纸条打进窗的输入框并回车; 窗忙/框里有草稿就不打, 返回 False(调用方隔一会儿再试).
        0.2.10 R1: 只在能证明"整框看得全、整个就是刚打的字"时按回车(core.box_shows_whole: ❯ 那一行就是纸条开头、没有空行、
        没有多出的行). 带换行、或长到占 3 行以上的纸条, 全文写进文件, 框里只打一句指路的短话. 打进去以后对不上(框里夹进了别人的字、或没打进去) → 不按回车、
        不清框(证明不了删的只是自己的字), 记"不明", 不算递到, 留给人处理."""
        if not self.pane:
            return False
        ok, _ = idle_clean(self.pane)
        if not ok:
            return False
        width = self.pane_width()
        typed = text if core.direct_ok(text, width) else self.note_pointer(text, width)
        if typed is None:
            return False
        tmux("send-keys", "-t", self.pane, "-l", typed)
        draft = ""
        for wait in (0.2, 0.3, 0.5, 0.5):          # 等屏幕画完; 画慢了多看几眼
            time.sleep(wait)
            st = pane_state(self.pane)
            draft = st["draft"]
            if core.box_shows_whole(st.get("rows") or [], typed, width):
                tmux("send-keys", "-t", self.pane, "Enter")
                return True
        self.say_unclear = True
        self.log(f"纸条不明: 打进去以后框里看得见的跟打的对不上(可能夹进了人打的字, 或没打进去), 没按回车、没清框, 不算递到, 留给人处理; 看得见的: {draft[:40]!r}")
        return False

    def pane_width(self):
        try:
            return int(tmux("display-message", "-p", "-t", self.pane, "#{pane_width}").stdout.strip())
        except (ValueError, AttributeError):
            return 80

    def note_pointer(self, text, width):
        """长纸条: 全文写进状态目录下的 notes/, 返回框里要打的那一句指路的话; 连这一句都放不下(窗太窄)就返回 None 并记日志."""
        d = os.path.join(state_dir(), "notes")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f"{time.strftime('%Y%m%d_%H%M%S')}_{os.getpid()}_{abs(hash(text)) % 100000:05d}.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.rstrip("\n") + "\n")
        t0 = text.strip()
        k = t0.find("】")
        head = t0[:k + 1] if t0.startswith("【") and 0 < k <= 12 else "【呼吸·纸条】"
        pointer = f"{head}纸条较长，全文在 {path} ，先读完再照做。"
        if not core.direct_ok(pointer, width):
            self.say_unclear = True
            self.log(f"纸条不明: 窗太窄(宽 {width}), 连指路的那句都看不全, 没打; 全文在 {path}, 请把窗加宽")
            return None
        return pointer

    def clear_old_signals(self):
        """上回剩下的"整理好了"/"放行"信号不算数: 开始时清掉(时间戳也只认这回开始以后的)."""
        vb_audit.clear_signals(self.sid)

    def audit_begin(self):
        """起核账兵的准备: 备好两本、造好 Auditor(窗报了整理好了才真起兵). 没开/待办本不在 → self.auditor 留 None."""
        self.auditor = None
        self.books = None
        cyc = getattr(self, "cyc", None)
        if vb_cycle.inherited(cyc):
            gap = vb_cycle.coverage_gap(cyc, getattr(self, "path", None))
            if not gap:
                self.log("核账兵: 本周期上一回已报过整理好了、核账兵也交回了, 之后没有新话、本子没变, 这回不再起(开始纸条里已写明)")
                return
            self.log(f"核账兵: 本周期上一回核过, 但{gap}, 上回的记号作废, 这回照常准备核账")      # 0.2.10 R2
            self.cyc = vb_cycle.stale(cyc)
            if getattr(self, "cycle", None) is not None:
                self.cycle.reset_marks()
        if not self.cfg.get("audit", True) or os.environ.get("BREATH_AUDIT", "").lower() in ("off", "0", "no"):
            self.log("核账兵: 已关(audit=false), 只写回忆")
            return
        books = vb_audit.books_for(self.cfg, self.args.cwd)
        if books["auto"] and vb_audit.ensure_auto_books(self.args.cwd, self.cfg):
            self.log(f"没有配待办本: 自动建了两本 {books['todo']} / {books['done']}")
            books["created"] = True
        elif books["auto"]:
            books["created"] = False
        elif not books["exists"]:
            self.log(f"配置的待办本不在: {books['todo']}, 这回不派兵")
            return
        gp = getattr(self, "gap_pending_path", lambda: None)()          # 程序追加漏记的那份(卷册目录里); 有这份才让兵往它每条下面写建议处置
        books["gap"] = gp if gp and os.path.isfile(gp) else None
        self.books = books
        self.auditor = vb_audit.Auditor(
            sid=self.sid, cfg=self.cfg, cwd=self.args.cwd, session_file=self.path, books=books, started_at=self.started,
            ready_at=None, say=self.say, busy=(lambda: pane_state(self.pane)["busy"]) if self.pane else None, log=self.log,
            since_iso=(self.vols.meta or {}).get("time"), outbox=self.outbox)
        self.log(f"核账兵: 待命(待办本 {books['todo']}, {'自动建的' if books['auto'] else '自己配的'}, 窗报了整理好了/兜底网才起)")

    def todo_automigrate(self):
        """0.2.38: 整理待办那一步之前, 老样子的待办本(没有"滚动单"节)自动升成滚动本; 结果写进开始纸条前面. 开关 todo_automigrate; 出错不拦呼吸."""
        self.migrate_note = ""
        if not self.cfg.get("todo_automigrate", True) or getattr(self.args, "dry_run", False):
            return
        try:
            book = (getattr(self, "books", None) or {}).get("todo") or vb_audit.books_for(self.cfg, self.args.cwd)["todo"]
            if not book or not os.path.isfile(os.path.expanduser(book)):
                return
            r = vb_todomigrate.migrate_book(book)
            if r["status"] == "ok":
                self.log(f"待办本升成滚动本: {r['book']} 立卡 {r['cards']} 不立卡 {r['skipped']} 备份 {r['backup']} 对照表 {r['table']}")
                self.migrate_note = vb_notes.render("todo_migrated", None, todo=r["book"], n=r["cards"], items=r["skipped"], path=r["table"], where=r["backup"]) + "\n"
            elif r["status"] == "failed":
                self.log(f"待办本没迁成(原样留着): {r['book']}: {r.get('why')}")
                self.migrate_note = vb_notes.render("todo_migrate_fail", None, todo=r["book"], why=r.get("why")) + "\n"
            elif r["status"] == "busy":
                self.log(f"待办本正被别的核账兵拿着, 这回不迁: {r['book']}")
        except Exception as ex:
            self.log(f"待办本自动升级出错 {type(ex).__name__}: {ex}(不拦呼吸)")

    def tool_cmd(self, sub):
        return f"python3 {os.path.join(os.path.dirname(HERE), 'bin', 'breath')} {sub} --session {self.sid}"

    def send_start_note(self):
        """开始纸条: 到线就往窗里递(窗忙就等它空, 每 5 秒试一回); 配了/建了待办本的另递一张告诉它两本放哪."""
        kw = dict(head_local=self.p["head_local"], head_text=self.p["head_text"], ready=self.tool_cmd("ready"), view=self.tool_cmd("todo-view"))
        if self.auditor is not None:
            text = vb_notes.render("start_audit", None, report=self.tool_cmd("todo-done"), **kw)
        else:
            text = vb_notes.render("start_plain", None, **kw)
        if self.books and self.books.get("created"):      # 先说两本放哪, 再递开始纸条(不然窗照开始纸条记完了才知道有这两本)
            self.auditor.note("todo_auto", todo=self.books["todo"], done=self.books["done"])
        text = vb_cycle.start_prefix(getattr(self, "cyc", None), self.p, audit_on=self.auditor is not None or vb_cycle.inherited(getattr(self, "cyc", None)), who=self.cfg.get("human_label") or "对方") + text
        text = getattr(self, "migrate_note", "") + text
        self.outbox.put(text, tries=360, retry_s=5.0)

    def stamp_todo(self):
        """窗报"整理好了"(只认这回开始以后的)那一刻, 给待办本最上面盖一行理账日期; 同一回只盖一次(run 目录里的记号文件); 出错只记日志."""
        if not self.cfg.get("todo_stamp", True) or getattr(self.args, "dry_run", False):
            return
        mark = os.path.join(self.dir, "todo_stamped")
        if os.path.exists(mark):
            return
        rep = vb_audit.reported_at(self.sid)
        book = (getattr(self, "books", None) or {}).get("todo") or self.cfg.get("todo_book")
        if not vb_flow.signal_valid(rep, self.started) or not book or not os.path.isfile(book):
            return
        when = datetime.datetime.fromtimestamp(rep).astimezone()
        vol = getattr(self, "new_vol", None)
        try:
            ok = vb_stamp.stamp_book(book, when, vol, self.cfg.get("lang") or "zh")
            with open(mark, "w", encoding="utf-8") as f:
                f.write(f"{when.isoformat(timespec='seconds')} {'ok' if ok else 'fail'}\n")
            self.log(f"待办本盖理账日期{'好了' if ok else '没盖成(不拦呼吸)'}: {book}")
        except Exception as ex:
            self.log(f"待办本盖理账日期出错 {type(ex).__name__}: {ex}(不拦呼吸)")

    def audit_hold(self):
        """True = 核账兵还没收完(或刚递的纸条窗还在读), 先别接回."""
        try:
            Engine.stamp_todo(self)
        except Exception as ex:   # 盖章是顺手的事, 出什么错都不拦呼吸
            self.log(f"待办本盖理账日期出错 {type(ex).__name__}: {ex}(不拦呼吸)")
        if self.auditor is None:
            self.outbox.flush()
            return self.outbox.pending()
        try:
            hold = self.auditor.tick()
            self.mark_cycle()
        except Exception as ex:
            self.log(f"核账兵这头出错 {type(ex).__name__}: {ex}(放过它, 不拦呼吸)")
            self.auditor, hold = None, False
        if hold != getattr(self, "_hold_shown", None):
            self._hold_shown = hold
            self.st(audit_hold=hold)
        return hold

    def mark_cycle(self):
        """周期记号: 窗报了整理好了(只认这回开始以后的)、核账兵交回了(成功的), 各记一笔; 重来时开始纸条凭它们说话."""
        cyc = getattr(self, "cycle", None)
        if cyc is None or self.auditor is None:
            return
        rep = vb_audit.reported_at(self.sid)
        if vb_flow.signal_valid(rep, self.started):
            cyc.mark("todo_done_at", rep)
        if self.auditor.finished and (self.auditor.result or {}).get("ok"):
            if cyc.mark("audit_back_at"):
                # 0.2.10 R2: 记下核账兵实际核过的范围: 起兵那一刻会话里最后一句对方的话(兵至少读到这里) + 兵收工、放锁前各本的样子.
                # 不取此刻的会话尾巴(兵收工以后、这一拍之前进来的话兵没读过). 兵没带这个范围就不记, 重来时照常再核.
                bound = getattr(self.auditor, "bound", None)
                if isinstance(bound, dict) and "human" in bound and "books" in bound:
                    cyc.cover(bound)

    # —— 等回忆写好 + 放行 ——
    def released(self):
        return vb_flow.signal_valid(vb_audit.ready_signal_at(self.sid), self.started)

    def memo_ready_text(self):
        """0.2.17: 回忆写好了递给窗的"待办列给对方+问同意"那一张(只在没派核账兵时递)."""
        return vb_notes.render("memo_ready", None, vol=self.new_vol, audit="")

    def memo_ready_due(self):
        """0.2.17: 派了核账兵就不递——兵交回(audit_back)或没跑成(audit_fail)那张已经合了这一张, 只说一次; 没派兵、对方未放行才递."""
        return self.auditor is None and not self.released()

    def pane_alive(self):
        try:
            r = tmux("display-message", "-p", "-t", self.pane, "#{pane_id}")
        except Exception:
            return True
        return r.returncode == 0 and r.stdout.strip() == self.pane

    def reach_step(self, reach, now):
        """报了整理好了(没核账兵的从开始纸条)之后对方一直没在会话里说话: 15 分钟递一张、再 15 分钟再递一张, 叫窗去找. 程序自己不发短信不打电话."""
        mode = "todo_done" if self.auditor is not None else "start"
        rep = vb_audit.reported_at(self.sid)
        clock = vb_flow.reach_clock(mode, started_at=self.started, todo_done_at=rep if vb_flow.signal_valid(rep, self.started) else None)
        if clock is None:
            return
        last = self.hw.last_since(clock)
        level = reach.due(now, clock, replied=last is not None, last_spoke=last)
        if level and not getattr(self, "_reach_queued", None):
            ask = level == "ask"
            base = last if ask else clock
            mins = max(1, int((now - base) // 60))
            self._reach_queued = level

            def still(b=base, ask=ask):
                # 递之前再看一眼: 找人那两级——对方这期间回了话就不递; 轻轻问那一级——对方在上一句之后又说话了就不递
                if ask:
                    return self.hw.last_since(b) in (None, b)
                return not self.hw.spoke_since(b)

            def sent(lv=level):
                reach.sent(lv, time.time())             # 真递进窗才算这一级找过, 第二级从这一刻起算
                self._reach_queued = None
                if lv == 2:
                    self._reach2_at = time.time()       # 0.2.19: 记下第二张找人纸条递进窗的时刻(核账兵交回晚于它时要再递一回)

            def drop():
                self._reach_queued = None

            def text(lv=level, b=base):
                # 0.2.10: 递出去那一刻才按真实状态写(排队时回忆可能还在写, 递的时候已经写好了)
                mm = max(1, int((time.time() - b) // 60))
                kind = "reach_ask" if lv == "ask" else "reach%d" % lv
                return vb_notes.render(kind, None, mins=mm, memo="写好了" if self.fork_ready else "还在写", ready=self.tool_cmd("ready"))

            self.outbox.put(text, still_valid=still, on_sent=sent, on_drop=drop, silent_since=base)
            if ask:
                self.log(f"找人: 对方回过话, 最后一句后 {mins} 分钟没再说话、还没放行, 第 {reach.asks + 1} 张\"轻轻问一句\"的纸条排队递给窗")
            else:
                self.log(f"找人: 对方 {mins} 分钟没在会话里说话, 第 {level} 张纸条排队递给窗(程序不发短信不打电话)")
        elif reach.stage >= 3 and not getattr(self, "_reach_logged", False) and reach.stopped_why:
            self._reach_logged = True
            self.log(f"找人到此为止: {reach.stopped_why}")

    def reach_again_after_audit(self, now):
        """0.2.19: 第二张找人纸条(先说一声再放行)递过了, 核账兵交回却比它晚: 交回那张里"对方同意了才放行、别自己放行"把它盖住了, 窗会一直干等.
        交回递进窗 60 秒后对方还是一句没说, 把第二张找人纸条再递一回(只一回)."""
        t2 = getattr(self, "_reach2_at", None)
        aud = self.auditor
        if not t2 or getattr(self, "_reach2_again", False) or aud is None or not getattr(aud, "finished", False):
            return
        ta = getattr(aud, "finished_at", None)
        if not ta or ta < t2 or now - ta < 60 or self.hw.spoke_since(t2):
            return
        self._reach2_again = True
        rep = vb_audit.reported_at(self.sid) or self.started

        def text(r=rep):
            return vb_notes.render("reach2", None, mins=max(1, int((time.time() - r) // 60)), memo="写好了" if self.fork_ready else "还在写",
                                   ready=self.tool_cmd("ready"))

        self.outbox.put(text, still_valid=lambda b=t2: not self.hw.spoke_since(b), silent_since=t2)
        self.log("核账兵交回比第二张找人纸条晚, 对方还是没说话: 第二张找人纸条再递一回(先说一声再放行)")

    def hard_line(self):
        """0.2.41: 用量到这儿就不能再等了."""
        v = self.cfg.get("fallback_hard_tokens")
        if v:
            return int(v)
        fb = int(self.cfg.get("fallback_tokens") or 0)
        window = int(self.cfg.get("window_tokens") or int(self.cfg.get("trigger_tokens") or 0) / 0.88)
        hard = fb + max(0, int((window - fb) * 0.3))
        ft = int(self.cfg.get("force_tokens") or 0)
        return min(hard, ft) if ft > fb else hard

    def late_eligible(self, use, reach):
        """0.2.41: 这一程还能不能走"过了兜底线先找一次人": 开着、一次还没找过、对方没说过话、离硬顶还远."""
        return bool(float(self.cfg.get("fallback_reach_wait_s") or 0) and reach is not None and not reach.stage
                    and not reach.replied_once and not getattr(self, "_reach_queued", None)
                    and use < self.hard_line() and self.hw.last_since(self.started) is None)

    def late_reach(self, now, use, reach):
        """0.2.41: 过了兜底线却一次还没找过人(补跑/重起常见): 先叫窗去找, 短等一会儿. 返回 True = 还在等, 兜底先不递."""
        wait = float(self.cfg.get("fallback_reach_wait_s") or 0)
        late = getattr(self, "_late", None)
        if late is None:
            if not self.late_eligible(use, reach):
                return False
            late = self._late = {"queued": now, "sent": None}
            reach.stage, reach.stopped_why = 3, "过了兜底线, 已叫窗去找"
            self.outbox.put(vb_notes.render("reach_late", None, tokens=use, mins=max(1, int(wait // 60))),
                            still_valid=lambda: self.hw.last_since(self.started) is None,
                            on_sent=lambda: late.update(sent=time.time()))
            self.log(f"用量 {use} 过了兜底线但还没找过对方: 先递纸条叫窗去找, 等 {wait:.0f} 秒(到 {self.hard_line()} 就不等了)")
            return True
        if use >= self.hard_line():
            self.log(f"用量 {use} 离硬顶太近: 不再等对方")
            return False
        since = late["sent"] or late["queued"] + wait      # 纸条一直递不进窗: 最多等两倍
        return now - since < wait

    def fallback_step(self, now, reach=None):
        fb = int(self.cfg.get("fallback_tokens") or 0)
        if not fb or self.fb_noted or now - self.fb_checked < 10:
            return
        self.fb_checked = now
        use = last_usage(self.path)
        if vb_flow.line_due(use, fb):
            if not self.cfg.get("reach_call_cmd") and reach is not None and self.late_reach(now, use, reach):
                return
            call = getattr(self, "call_her_once", None)
            if call:
                if self.call_wait(use, now):
                    return
                call()
            self.fb_noted = True
            spoke = self.hw.last_since(self.started) if getattr(self, "hw", None) else None
            if spoke is not None and not getattr(self, "_late", None):       # 0.2.47: 她回过话就别写"她还没回"
                self.outbox.put(vb_notes.render("fallback_replied", None, tokens=use, mins=max(1, int((now - spoke) // 60)), ready=self.tool_cmd("ready")))
                self.log(f"用量 {use} 到了兜底线 {fb}; 对方回过话: 递兜底纸条(照实写)")
                return
            if getattr(self, "_late", None) and self.hw.last_since(self.started) is not None:
                self.log("叫窗找人以后对方回话了: 不递兜底纸条")
                return
            self.outbox.put(vb_notes.render("fallback", None, tokens=use, ready=self.tool_cmd("ready")))
            self.log(f"用量 {use} 到了兜底线 {fb}, 还没放行: 递兜底纸条")

    def force_line(self):
        """0.2.11 强制线: force_tokens; 没配 = 跟兜底线一样; 0 = 不设(只看撞墙)."""
        ft = self.cfg.get("force_tokens")
        if ft is None:
            ft = self.cfg.get("fallback_tokens")
        return int(ft or 0)

    def pane_hit_wall(self):
        """窗里是不是出现了 CC 的 "Context limit reached"(撞墙了: 窗说不了话, 也给不了放行信号). 读不到屏就当没有."""
        try:
            r = tmux("capture-pane", "-p", "-t", self.pane)
        except Exception:
            return False
        if getattr(r, "returncode", 1) != 0:
            return False
        if not screen_shows_wall(r.stdout or ""):
            return False
        try:
            return time.time() - os.path.getmtime(self.path) >= WALL_QUIET_S
        except OSError:
            return True

    def force_due(self, now):
        """到没到强制接回: 用量到强制线, 或窗撞了墙 → (True, 缘由). 每 10 秒看一回."""
        if now - getattr(self, "_force_checked", 0.0) < 10:
            return False, ""
        self._force_checked = now
        ft = self.force_line()
        use = last_usage(self.path)
        if (ft and use and use >= ft and not getattr(self, "fb_noted", True) and int(self.cfg.get("fallback_tokens") or 0)
                and (self._late or self.late_eligible(use, getattr(self, "_reach", None)))):
            ft = max(ft, self.hard_line())       # 0.2.41: 要找人、正在短等时, 强制线让到硬顶
        if ft and use and use >= ft and getattr(self, "call_wait", None) and self.call_wait(use, now):
            ft = max(ft, self.hard_line())
        if vb_flow.line_due(use, ft):
            return True, f"用量 {use} 到了强制线 {ft}"
        if self.pane_hit_wall():
            return True, "窗里出现了 Context limit reached(撞墙了, 窗说不了话也给不了放行)"
        return False, ""

    def wait_both(self):
        """等 回忆写好 + 核账兵交回 + 放行; 期间递找人纸条、兜底纸条.
        0.2.11: 回忆写好以后, 用量到强制线(force_tokens)或窗撞了 CC 的墙, 不再等放行和核账兵, 直接往下走; 核账兵照跑, 接回后交回照递给窗."""
        reach = vb_flow.Reach(steps=(float(self.cfg["reach_text_s"]), float(self.cfg["reach_call_s"])))
        self.fork_ready, self.fb_noted, self.fb_checked = False, False, 0.0
        self._late, self._reach = None, reach
        self.forced = None
        last_note = 0.0
        while True:
            if self.window_compacted():
                raise Stop("写卷期间窗自己压过一次(出现了新的分界线), 这回不接")
            if not self.pane_alive():
                raise Stop("这个窗没了(tmux 窗格不在), 这回不接")
            hold = self.audit_hold()
            now = time.time()
            rel = self.released()
            if getattr(self, "cfg", {}).get("todo_card_cmd") and vb_flow.signal_valid(vb_audit.reported_at(self.sid), self.started):
                self.send_todo_card()
            if not self.fork_ready and self.fork_done() is not None:
                self.fork_ready = True
                if self.auditor is not None:
                    self.auditor.ready_at = now
                self.st(phase="ready", vol=self.new_vol, vol_chars=self.fork["chars"], ready_at=now)
                self.log(f"回忆写好了(卷 {self.new_vol}), 等核账兵交回和放行")
                self.notify("回忆写好", f"新卷（卷 {self.new_vol}）写好了。")
                if not rel:
                    self.outbox.put(lambda: Engine.memo_ready_text(self), still_valid=lambda: Engine.memo_ready_due(self))
            if not self.fork_ready and not getattr(self, "_wall_told", False) and now - getattr(self, "_wall_chk", 0.0) >= 15:
                self._wall_chk = now
                if self.pane_hit_wall():      # 0.2.56: 卷还没写好就撞墙: 窗收不到纸条, 先告诉对方一声, 写好立刻自己接回
                    self._wall_told = True
                    self.detour("写卷时撞墙", "回忆还没写好窗就撞到上下文的墙了, 窗说不了话也收不到纸条; 写好以后不等放行直接接回", need=True)
                    self.log("回忆还没写好, 窗撞墙了(说不了话也收不到纸条): 写好以后不等放行直接接回")
                    self.notify("撞墙", "窗撞到上下文的墙了，这会儿说不了话；回忆还在写，写好就自己接回，不用等它回话。")
            if self.fork_ready and rel and not hold:
                getattr(self, "send_todo_card", lambda: None)()
                getattr(self, "call_her_once", lambda: None)()
                self.log("回忆写好了、核账兵交回了、放行信号在, 往下走")
                return
            fd = getattr(self, "force_due", None)
            if self.fork_ready and fd is not None:
                due, why = fd(now)
                if due:
                    getattr(self, "send_todo_card", lambda: None)()
                    getattr(self, "call_her_once", lambda: None)()
                    self.forced = why
                    self.st(forced=why, forced_at=now)
                    if self.auditor is not None:
                        self.auditor.forced = why     # 0.2.19: 接回后才交回的核账兵纸条换口径
                    self.log(f"{why}: 不等放行{'和核账兵' if hold else ''}, 直接往下接回(核账兵照跑, 交回后照递给窗)")
                    return
            if not rel:
                self.reach_step(reach, now)
                ra = getattr(self, "reach_again_after_audit", None)
                if ra is not None:
                    ra(now)
                self.fallback_step(now, reach)
            if now - last_note >= 300:
                self.log(f"等着: 回忆{'写好了' if self.fork_ready else '还在写'}, 核账兵{'还没收完' if hold else '没拦着'}, 放行{'在' if rel else '还没有'}")
                last_note = now
            time.sleep(2)

    def settled(self):
        """窗空闲后的最后一道: 先等一等(graft_settle_s, 让递过去的【呼吸·接回】那一轮说完), 再看 grace_s 这几秒屏上一直空闲、会话文件也没长才算真空闲.
        只看屏幕会抢跑: 一轮刚要开始写的那几秒屏上看着也是空闲, 这时接回, 那一轮的记录会接在老链上."""
        settle = float(self.cfg.get("graft_settle_s") or 0)
        if settle > 0:
            self.log(f"接回前先等 {settle:.0f}s, 让窗里那一轮说完")
            time.sleep(settle)
        size = os.path.getsize(self.path)
        time.sleep(float(self.cfg["grace_s"]))
        ok1, _ = idle_clean(self.pane)
        time.sleep(0.5)
        ok2, _ = idle_clean(self.pane)
        grew = os.path.getsize(self.path) != size
        if grew:
            self.log("会话文件这几秒还在长, 再等")
        return ok1 and ok2 and not grew

    def graft_text(self, kind, **kw):
        bi = self.block_info
        return vb_notes.render(
            kind, None, vol=self.new_vol, chars=self.fork["chars"], active=f"{len(bi['vols'])} 卷（卷 {'、'.join(map(str, bi['vols']))}）",
            archived=(f"、归档 {len(bi['archived'])} 卷（卷 {'、'.join(map(str, bi['archived']))}）" if bi["archived"] else ""),
            block_chars=len(self.block), old=self.old_note(), head_text=self.p["head_text"], view=self.tool_cmd("todo-view"), **kw)

    def wait_and_graft(self):
        self.outbox.put(self.graft_text("graft_soon", gap=self.gap_note(False)), tries=60, retry_s=5.0)
        streak, t0, stop_sent, checked = 0, time.time(), False, 0.0
        wait_max = float(self.cfg.get("graft_wait_max_s") or 0)
        while True:
            self.audit_hold()
            if not stop_sent and time.time() - checked >= 3:
                checked = time.time()
                use = last_usage(self.path) or 0
                hard = int(self.cfg.get("graft_hard_tokens") or 0.90 * int(self.cfg.get("window_tokens") or int(self.cfg.get("trigger_tokens") or 0) / 0.88))
                if (wait_max and checked - t0 >= wait_max) or (hard and use >= hard):
                    stop_sent = True
                    self.log(f"等窗说完到顶了(等了 {checked - t0:.0f}s, 用量 {use}, 硬顶 {hard}): 叫它停一下, 这一轮一收立刻接回")
                    self.detour("接回硬顶", f"窗一直在说话, 等了 {checked - t0:.0f}s / 用量 {use}: 递了停一下", need=True)
                    self.outbox.put(vb_notes.render("graft_stop", None), tries=1)
            if self.outbox.pending():
                self.outbox.flush()
                if not stop_sent:
                    time.sleep(1.5)
                    continue
            if self.window_compacted():
                raise Stop("写卷期间窗自己压过一次(出现了新的分界线), 这回不接")
            if not self.pane_alive():
                raise Stop("这个窗没了(tmux 窗格不在), 这回不接")
            ok, s = idle_clean(self.pane)
            streak = streak + 1 if ok else 0
            if stop_sent and streak >= 2:       # 到顶了: 不再要求会话文件静很久, 屏上这一轮收了就接
                time.sleep(float(self.cfg.get("grace_s") or 0))
                if idle_clean(self.pane)[0]:
                    break
                streak = 0
                continue
            if streak >= 2:
                if self.settled():
                    break
                streak = 0
            time.sleep(1.5)
        self.graft()

    # —— 接回 ——
    def wait_resumed(self, size_after):
        t0, ok_streak = time.time(), 0
        while time.time() - t0 < 40:
            time.sleep(0.2)
            s = pane_state(self.pane)
            grew = os.path.getsize(self.path) > size_after
            if s["box"] and not s["busy"] and s["draft"] == "" and (grew or time.time() - t0 > 3):
                ok_streak += 1
                if ok_streak >= 2:
                    return time.time() - t0, grew
            else:
                ok_streak = 0
        raise Stop(f"/resume 之后 40 秒还没回到空闲输入框: {pane_state(self.pane)}")

    def read_context(self, size_after):
        t0 = time.time()
        while time.time() - t0 < 40:
            time.sleep(0.3)
            with open(self.path, "rb") as f:
                f.seek(size_after)
                data = f.read().decode("utf-8", "ignore")
            for line in data.splitlines():
                if "Context Usage" not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                m = TOKENS_RE.search(_text_of(d) or str((d.get("message") or {}).get("content")))
                if m:
                    v = float(m.group(1)) * {"k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6}.get(m.group(2), 1)
                    return int(v), time.time() - t0
        return None, time.time() - t0

    def type_cmd(self, cmd):
        """框里只许有这一行: 打之前有别的字先清掉, 打完核一眼; 正好夹进了别人敲的字就清掉重打, 三次都不对才停. 回车由调用方紧跟着按."""
        want = re.sub(r"\s", "", cmd)
        for attempt in (1, 2, 3):
            before = pane_state(self.pane)["draft"]
            if before:
                self.log(f"打 {cmd.split()[0]} 之前输入框里有 {len(before)} 个字, 先清掉")
                tmux("send-keys", "-t", self.pane, "C-u")
                time.sleep(0.2)
            tmux("send-keys", "-t", self.pane, "-l", cmd)
            for _ in range(10):
                time.sleep(0.1)
                s = pane_state(self.pane)
                if s["draft"] == want:
                    return
            tmux("send-keys", "-t", self.pane, "C-u")
            self.log(f"第 {attempt} 次打完框里不只这一行, 清掉")
            time.sleep(0.4)
        raise Stop(f"输入框里不是刚打的 {cmd!r} 而是 {s['draft'][:60]!r}, 没按回车")

    # 0.2.53: 递话口子先扣住. 装插件的人可以给一个"挂牌命令"(环境变量 VOLUME_BREATH_HOLD_CMD 或配置 hold_cmd),
    # 约定: <命令> acquire <tmux会话> <秒> 打印牌号; release <会话> <牌号>; drain <会话> 把挡下的话补送. 没给就照旧.
    def hold_cmd(self):
        c = os.environ.get("VOLUME_BREATH_HOLD_CMD")
        return shlex.split(c) if c else list(self.cfg.get("hold_cmd") or [])

    def hold(self):
        cmd = self.hold_cmd()
        if not cmd:
            return
        try:
            name = tmux("display-message", "-p", "-t", self.pane, "#S").stdout.strip()
            r = subprocess.run(cmd + ["acquire", name, "60"], capture_output=True, text=True, timeout=10)
            tok = r.stdout.strip()
            if r.returncode or not tok:
                self.log(f"递话口子没扣上(rc={r.returncode}: {r.stderr.strip()[-160:]}), 照常接回")
                return
            self._held = (cmd, name, tok)
            self.log(f"递话口子扣住了: {name}")
            time.sleep(0.5)     # 扣之前已经在打字的那一条让它落完
        except Exception as ex:
            self.log(f"扣递话口子出错 {type(ex).__name__}: {ex}(照常接回)")

    def unhold(self):
        if not getattr(self, "_held", None):
            return
        cmd, name, tok = self._held
        self._held = None
        try:
            subprocess.run(cmd + ["release", name, tok], capture_output=True, timeout=10)
            self.log(f"递话口子放开了: {name}")
            r = subprocess.run(cmd + ["drain", name], capture_output=True, text=True, timeout=90)
            if r.stdout.strip() not in ("", "[]"):
                self.log(f"挡下的话补送: {r.stdout.strip()[-200:]}")
        except Exception as ex:
            self.log(f"放递话口子出错 {type(ex).__name__}: {ex}(牌子 60 秒后自己过期)")

    def graft(self):
        try:
            self._graft()
        finally:
            self.unhold()

    def graft_live(self, info):
        """刚追加的分界线 + 回忆块还在不在现用的链上(在 = 下次读档就走它们)."""
        try:
            return Session(self.path).chain()[:2] == [info["boundary"], info["summary_uuid"]]
        except Exception as ex:
            self.log(f"读链出错 {type(ex).__name__}: {ex}")
            return False

    def commit_book(self, info):
        meta = {"block_sha256": sha256_text(self.block), "summary_uuid": info["summary_uuid"],
                "boundary_uuid": info["boundary"], "session": self.sid, "session_file": self.path,
                "active": self.block_info["vols"], "archived": self.block_info["archived"],
                "landmarks_sha256": sha256_text(self.landmarks_text) if self.landmarks_text is not None else None,
                "landmark_rule_sha256": (self.landmark_rule_sha if (self.reseeded or self.landmarks_text is None)
                                         else (self.vols.meta or {}).get("landmark_rule_sha256")),
                "time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                "run_dir": self.dir, "todo_book": self.todo_book, "todo_done": self.todo_done}
        before = os.path.join(self.dir, "vols_before")
        if os.path.isdir(self.vols.dir) and not os.path.exists(before):
            shutil.copytree(self.vols.dir, before)
        try:
            self.vols.commit(self.entries, self.staged, self.raw_lists, self.moves, self.files, meta, self.log)
            self.log(f"卷册落盘: {self.vols.dir} (现役卷 {self.block_info['vols']}, 归档 {self.block_info['archived']})")
            self.todo_gap_write()
            self.closed2_write()
            self.health_record()
        except Exception as ex:
            self.log(f"卷册落盘出错 {type(ex).__name__}: {ex}(会话已接上, 下回呼吸会因对不上而停, 暂存在 {self.dir}/staging)")

    def _graft(self):
        self.st(phase="grafting")
        mb = getattr(self, "mail", None)
        if mb is not None:        # 0.2.31: 接回前还留在待递队列里的纸条(读来是接回前的话)撤下, 接回后才递的(完成/漏记/体检)不动
            try:
                n = mb.withdraw_stale_for_graft()
                if n:
                    self.log(f"开始接回: 待递队列里还有 {n} 张接回前的纸条没递出去, 撤下不再递")
            except Exception as ex:
                self.log(f"撤待递队列出错 {type(ex).__name__}: {ex}(不拦接回)")
        blob, info, preserved = self.prepare_graft()
        self.log(f"保留名单: {info}")
        size_before = os.path.getsize(self.path)
        pre_ok, pre_sha, why = self.check_prefix(size_before)
        if not pre_ok:
            raise Stop(f"追加前核对没过: {why}; 会话文件没动")
        self.log(f"追加前核对过了: 开头 {self.result['backup_size']} 字节跟备份 sha 对上, 整份 {size_before} 字节")
        # 0.2.53: 整份重新解析(大会话要二十来秒)挪到动文件、动输入框之前, 在内存里接上两行试.
        # /resume 以前是先打进框里挂着等这二十秒, 这当口有人递话就粘在后面一起回车了.
        bad = self.verify_graft(info, preserved, size_before + len(blob), extra=blob)
        if bad:
            raise Stop("接回前试拼没过(" + "；".join(bad) + ")；会话文件没动")
        self.hold()
        if os.path.getsize(self.path) != size_before:
            raise Stop("核对完到追加之间会话文件又长了, 这回不接; 会话文件没动")
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND)
        try:
            n = os.write(fd, blob)
        finally:
            os.close(fd)
        self.grafted = True
        size_after = os.path.getsize(self.path)
        n_stub = (info.get("stub") or {}).get("records", 0) + (1 if info.get("drop") else 0)
        self.log(f"追加{'两行' if not n_stub else f'存根副本 {n_stub} 行 + 分界线 + 回忆块共 {n_stub + 2} 行'} {n} 字节 ({size_before} → {size_after})")
        try:
            with open(self.path, "rb") as f:
                f.seek(size_before)
                if size_after != size_before + len(blob) or f.read() != blob:
                    raise Stop("追加上去的内容跟试拼过的不一样")
            seen = size_after
            for attempt in (1, 2, 3):
                self.type_cmd(f"/resume {self.sid}")
                if os.path.getsize(self.path) == seen:
                    break
                tmux("send-keys", "-t", self.pane, "C-u")
                if attempt == 3 or not self.graft_live(info):
                    raise Stop("打 /resume 的当口会话文件又长了")
                self.log("打 /resume 的当口窗里又写了新记录, 接回那两行还在现用链上: 等这一轮收了再打")
                end = time.time() + 120
                while time.time() < end and not idle_clean(self.pane)[0]:
                    time.sleep(1)
                seen = os.path.getsize(self.path)
        except Stop as ex:
            if self.undo_append(size_before, size_after, pre_sha):
                raise Stop(f"{ex}；已删掉刚追加的两行, 会话文件恢复原样")
            if not self.graft_live(info):
                raise Stop(f"{ex}；追加的那两行没删(后面又有新记录), 不在现用的链上, 窗照旧用接回前的历史")
            self.commit_book(info)     # 0.2.55: 会话里已经带着这回接回, 卷册不记下回呼吸就对不上
            raise Stop(f"{ex}；追加的两行删不回, 读档会走它们, 卷册已经记上这回接回: 在这个窗敲一次 /resume {self.sid} 就生效")
        tmux("send-keys", "-t", self.pane, "Enter")
        self.log(f"追加后整份重新解析核对过了: 链 = 分界线 + 回忆块 + 保留名单 {len(preserved)} 条")
        self.commit_book(info)
        info.update(size_before=size_before, size_after_append=size_after, append_bytes=n, pre_sha=pre_sha)
        dt, grew = self.wait_resumed(size_after)
        self.resumed = True
        # 不往窗里敲 /context 量用量: 它的输出(带终端颜色码, 一份上万 token)会落进会话、留在保留段里白占地方.
        # 成没成改由钩子在下一次真请求之后按真用量核(hook.verify_graft → vb_flow.graft_verdict).
        self.log(f"/resume 读完 {dt:.1f}s (文件有新记录={grew}); 用量等下一次真请求来核")
        nv = next(e for e in self.entries if e["vol"] == self.new_vol)
        # 0.2.15: 接回时按实时用量重估: 切点那刻到接回之间窗里又长出来的(都在保留段里), 加进接回后估量; 校正用
        grown = max(0, (info["pre_tokens"] or 0) - (self.p.get("pre_total") or 0)) if info.get("pre_tokens") and self.p.get("pre_total") else 0
        oh = self.p.get("overhead_est", 0)
        # 0.2.27: 核用量、校固定量用的"估的总量"按接回这一刻算: 回忆块用真要接回去的这一块(归档、瘦身之后的), 不用开工时照窗里旧块估的那个数
        verify = {"pre": info["pre_tokens"], "est_graft": self.est_graft_now(grown), "overhead_used": oh, "est_written": self.p.get("est_written", 0), "new_vol_tokens": nv.get("est_tokens", 0),
                  "packs_removed": self.p.get("packs_removed"), "mode": self.cfg.get("graft_check", "expect"), "done": False,
                  "door": self.door_key(), "pack_est": self.p.get("pack_est"), "grown": grown, "graft_cap": self.p.get("graft_cap"), "usage_over": self.cfg.get("health_usage_over") if self.cfg.get("health_check", True) else 0}
        self.grafted_info = info
        self.result.update(graft=info, ok=True, verify=verify)
        self.save()
        bi = self.block_info
        msg = (f"【呼吸·完成】接回了。回忆现役 {len(bi['vols'])} 卷 {bi['vols']}"
               + (f"、归档 {len(bi['archived'])} 卷 {bi['archived']}" if bi["archived"] else "")
               + f"，这回新写卷 {self.new_vol}（{self.fork['chars']} 字）；留下从「{self.p['head_text']}」起的原话"
               + f"；上下文接回前约 {(info['pre_tokens'] or 0) / 10000:.1f} 万，降了多少等下一次请求按真用量核。")
        self.st(phase="done", message=msg, grafted_at=time.time(), graft=info,
                resumed=True, shown=False, quiz=None, quiz_shown=False, verify=verify)

    # —— 接回后: 背书考 ——
    def detour_lead(self):
        """0.2.32: 【呼吸·岔路】那一段(带换行结尾); 关了/一次岔路都没有/出错 → 空串."""
        try:
            if not self.cfg.get("detour_report", True):
                return ""
            rows = vb_cap.detour_rows(self.vols.dir, os.path.basename(self.dir))
            if rows:
                self.result["detours"] = len(rows)
            return vb_cap.detour_note(rows)
        except Exception as ex:
            self.log(f"岔路那一段没生成 {type(ex).__name__}: {ex}(不拦呼吸)")
            return ""

    def words_note(self):
        """0.2.22: 【呼吸·完成】最前面说一句这回写回忆用的哪版摘要词; 跟插件自带版不一样再加一句警告. 出错不拦呼吸."""
        try:
            return vb_notes.words_version_note(self.args.words, getattr(self, "words_version", None))
        except Exception as ex:
            self.log(f"摘要词版本那一句没生成 {type(ex).__name__}: {ex}(不拦呼吸)")
            return ""

    def deliver_done(self):
        """接回后递【呼吸·完成】纸条让窗自己开口, 再等它说完(最多 wait_reply_s); 之后清掉放行信号."""
        try:
            lead = vb_notes.render("forced_back", None) if getattr(self, "forced", None) else ""   # 0.2.12: 撞线直接接回的, 窗可能没来得及跟对方说要呼吸
            vnote = self.words_note()   # 0.2.22: 【呼吸·完成】最前面: 这回写回忆用的哪版摘要词(版本跟插件自带的不一样再加一句警告)
            if lead and vnote and not lead.endswith("\n"):
                lead += "\n"
            hl = getattr(self, "health_lead", None)
            health = hl() if hl is not None else ""
            dl = getattr(self, "detour_lead", None)
            health = (dl() if dl is not None else "") + health      # 0.2.32: 岔路账: 这回走过不是正路的路就先说一段      # 0.2.25: 程序自己查出不对劲的, 放在最前面点名
            self.outbox.put(health + lead + vnote + self.graft_text("done", gap=""), tries=120, retry_s=3.0, stale_at_graft=False)
            rows_note = getattr(self, "gap_rows_note", None)
            rn = rows_note().rstrip("\n") if rows_note is not None else ""
            if rn:   # 0.2.39: 进了表的单独一张, 一行一句
                self.outbox.put("【系统·呼吸核出漏记】" + rn.replace("对方", self.cfg.get("human_label") or "对方"), tries=60, retry_s=3.0, stale_at_graft=False)
            gn = self.gap_count()
            if gn:   # 0.2.19: 漏记单独一张(照 27B 门), 不塞进【呼吸·完成】
                self.outbox.put(vb_notes.render("gap", None, n=gn, where=self.gap_where()), tries=60, retry_s=3.0, stale_at_graft=False)
            t0 = time.time()
            while self.outbox.items and time.time() - t0 < 360:
                self.outbox.flush()
                time.sleep(1.0)
            if self.outbox.items:
                self.log("【呼吸·完成】纸条没递进窗(窗一直忙), 放过")
            else:
                self.log("递了【呼吸·完成】纸条, 等窗自己开口")
                size, t1, streak, seen = os.path.getsize(self.path), time.time(), 0, False
                while time.time() - t1 < float(self.cfg["wait_reply_s"]):
                    time.sleep(1.0)
                    seen = seen or os.path.getsize(self.path) > size
                    ok, _ = idle_clean(self.pane)
                    streak = streak + 1 if (ok and seen) else 0
                    if streak >= 3:
                        break
                self.log(f"窗{'说完了' if seen else '没吭声'}, 等了 {time.time() - t1:.0f}s")
                hu = getattr(self, "health_usage_check", None)
                if hu is not None and seen:
                    hu()
        except Exception as ex:
            self.log(f"递完成纸条出错 {type(ex).__name__}: {ex}(不拦呼吸)")
        vb_audit.clear_signals(self.sid)

    def est_graft_now(self, grown=0):
        """接回这一刻估的接回后总量 = 留下的原话(开工时估的 + 之后新长的) + 真要接回去的回忆块 + 新贴的开场包(含固定量).
        开工时的 p["est_graft"] 用的是窗里旧回忆块 + 一卷余量; 这回归档/瘦身了几卷, 真块会小很多, 拿旧数去核会报虚高、还会把固定量校歪."""
        p = self.p
        try:
            block = int((getattr(self, "block_info", None) or {}).get("est_tokens") or 0)
            if block > 0 and p.get("recall_est") is not None:
                now = int(p.get("est_keep", 0) + grown + block + p.get("pack_est", 0))
                self.log(f"接回后总量按这一刻重估: 留原话 {p.get('est_keep')} + 新长 {grown} + 回忆块 {block}(开工时按 {p.get('recall_est')} 估) + 开场包 {p.get('pack_est')} = {now}(开工时估 {p.get('est_graft')})")
                return now
        except Exception as ex:
            self.log(f"接回后总量重估出错 {type(ex).__name__}: {ex}(用开工时的估量)")
        return int(p.get("est_graft", 0) + grown)

    # —— 0.2.25 体检 ——
    def health_inputs(self):
        bi = getattr(self, "block_info", None) or {}
        legacy = {e["vol"] for e in getattr(self, "entries", []) if e.get("kind") == "legacy"}
        p = getattr(self, "p", None) or {}
        return {"archive": self.result.get("archive"), "active_normal": len([v for v in bi.get("vols") or [] if v not in legacy]),
                "think_share": float(p.get("think_share") or 0), "think_est": int(p.get("think_est") or 0),
                "think_counted": bool(p.get("think_counted", True))}

    def health_record(self):
        """接回落盘时往卷册目录 health.jsonl 追加一行(下回数"连续几回没归成"用). 出错只记日志."""
        try:
            h = self.health_inputs()
            ar = h["archive"]
            self._health_history = vb_health.load(self.vols.dir)       # 追加之前读: 算"连续几回"时这一回另算
            vb_health.append(self.vols.dir, {
                "time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "run_dir": self.dir, "vol": getattr(self, "new_vol", None),
                "archive_failed": vb_health.archive_failed(ar), "archive_why": (ar or {}).get("why") if isinstance(ar, dict) else None,
                "archived_now": (ar or {}).get("pick") if isinstance(ar, dict) and ar.get("ok") else [],
                "active_normal": h["active_normal"], "block_est": (getattr(self, "block_info", None) or {}).get("est_tokens"),
                "est_keep": (getattr(self, "p", None) or {}).get("est_keep"), "est_graft": (self.result.get("verify") or {}).get("est_graft") or (getattr(self, "p", None) or {}).get("est_graft"),
                "think_counted": h["think_counted"],
                "think_est": h["think_est"], "todo_missing": len(getattr(self, "archive_missing", None) or [])})
        except Exception as ex:
            self.log(f"体检记一行出错 {type(ex).__name__}: {ex}(不拦呼吸)")

    def health_lead(self):
        """【呼吸·完成】最前面的【呼吸·体检】那一段(带换行结尾); 没有不对劲的/关了/出错 → 空串."""
        try:
            if not self.cfg.get("health_check", True):
                return ""
            hist = getattr(self, "_health_history", None)
            if hist is None:
                hist = vb_health.load(self.vols.dir)
            items = vb_health.lead_items(self.cfg, history=hist, missing=getattr(self, "archive_missing", None) or (),
                                         gap_where=self.gap_where(), **self.health_inputs())
            if not items:
                return ""
            self.result["health"] = items
            self.log("体检: " + " | ".join(items))
            return vb_notes.render("health", None, n=len(items), items=vb_health.numbered(items)) + "\n"
        except Exception as ex:
            self.log(f"体检那一段没生成 {type(ex).__name__}: {ex}(不拦呼吸)")
            return ""

    def health_usage_check(self):
        """窗回了【呼吸·完成】那一句以后: 拿头一次真请求的用量跟估的比, 多出太多或超过目标上限就另递一张【呼吸·体检】. 出错只记日志."""
        try:
            if not self.cfg.get("health_check", True):
                return
            v = self.result.get("verify") or {}
            use = first_usage_after_boundary(self.path) if self.cfg.get("verify_usage") == "first" else last_usage(self.path)
            why = vb_health.usage_problem(use, v.get("est_graft"), v.get("graft_cap"), self.cfg.get("health_usage_over") or 0)
            if not why:
                return
            self.log(f"体检: 接回后头一次请求的真用量 {use}, {why}")
            self.result["health_usage"] = {"real": use, "why": why}
            getattr(self, "detour", lambda *a, **k: None)("估量差超一成", f"接回后真用量 {use}: {why}")
            self.outbox.put(vb_notes.render("health_usage", None, real=use, why=why, run_dir=self.dir), tries=40, retry_s=3.0, stale_at_graft=False)
            t0 = time.time()
            while self.outbox.items and time.time() - t0 < 120:
                self.outbox.flush()
                time.sleep(1.0)
        except Exception as ex:
            self.log(f"体检(用量)出错 {type(ex).__name__}: {ex}(不拦呼吸)")

    def drain_audit(self):
        """0.2.11: 强制接回时核账兵可能还没收工: 接回后接着等它(最多 audit_timeout), 交回/没跑成的纸条照递给窗."""
        aud = getattr(self, "auditor", None)
        if aud is None or getattr(aud, "finished", True):
            return
        limit = float(self.cfg.get("audit_timeout") or 3600) + 120
        t0 = time.time()
        if getattr(aud, "proc", None) is None and hasattr(aud, "start"):
            # 强制接回时窗可能还没报"整理好了", 兵还没起: 接回后替窗起兵, 照常查漏、交回
            try:
                if aud.start("强制接回后替窗起兵"):
                    vb_audit.mark_reported(self.sid)
            except Exception as ex:
                self.log(f"强制接回后起核账兵出错 {type(ex).__name__}: {ex}(不拦)")
                return
        self.log("接回了, 核账兵还没收工: 接着等它, 交回后递给窗")
        while time.time() - t0 < limit:
            self.audit_hold()
            if getattr(self.auditor, "finished", False) and not self.outbox.pending():
                self.log("核账兵交回已递给窗")
                return
            time.sleep(5)
        self.log("等核账兵超时, 不再等")

    def after_graft(self):
        try:
            self.cycle.end()          # 接回成功: 这个周期结束, 记号删掉(下一个周期从第 1 回算)
        except Exception:
            pass
        self.deliver_done()
        a = self.cfg
        if not a["quiz"] or os.environ.get("BREATH_QUIZ", "").lower() in ("off", "0", "no"):
            self.log("背书考: 已关")
            return
        try:
            import random
            seed = int(time.time() * 1000) % 10 ** 9
            with open(os.path.join(self.dir, "block.txt"), encoding="utf-8") as f:
                block = f.read()
            ans = bq.claude_answerer(a["claude_bin"], a["quiz_model"], os.path.join(self.dir, "calls"), effort="medium")
            os.makedirs(os.path.join(self.dir, "calls"), exist_ok=True)
            rec = bq.run_quiz(self.sid, block, self.vols.dir, ans, n=a["quiz_n"], min_ok=a["quiz_min"], rng=random.Random(seed),
                              seed=seed, model=a["quiz_model"], skip_vols=set((self.block_info or {}).get("idx_only") or []) | set((self.block_info or {}).get("weekly_vols") or []))
            with open(os.path.join(self.dir, "quiz_result.json"), "w", encoding="utf-8") as f:
                json.dump(rec, f, ensure_ascii=False, indent=1)
            q = {k: rec.get(k) for k in ("score", "n", "min", "passed", "error")}
            q["reminder"] = bq.reminder_text(rec)
            self.result["quiz"] = q
            self.save()
            self.st(quiz=q, quiz_shown=False)
            if rec.get("passed") is False:
                getattr(self, "detour", lambda *a, **k: None)("背书考没过", f"背书考 {rec['score']}/{rec['n']}(线 {rec['min']}) 没过", need=True)
            self.log(f"背书考: {rec['score']}/{rec['n']}(线 {rec['min']}) "
                     f"{'过' if rec['passed'] else ('没过' if rec['passed'] is False else '没考成')}"
                     f"{'; ' + str(rec['error']) if rec.get('error') else ''}")
        except Exception as ex:
            self.log(f"背书考出错 {type(ex).__name__}: {ex}(不拦呼吸)")


# ───────────────────────── 命令 ─────────────────────────
def cmd_run(ns):
    if not ns.pane or not in_tmux():
        print(NOT_IN_TMUX)
        return 1
    cfg = cfgmod.load(ns.cwd)
    if cfg.get("audit", True) and not cfg.get("todo_book"):
        b = vb_audit.books_for(cfg, ns.cwd)
        if b["exists"]:
            cfg["todo_book"], cfg["todo_done"] = b["todo"], b["done"] if os.path.isfile(b["done"]) else None
    apply_core_config(cfg)
    args = make_args(cfg, ns.session, ns.path, ns.cwd or "")
    eng = Engine(args, cfg, ns.pane)
    return eng.run()


def manual_breath(sid, path, cwd, pane, cfg, spawn):
    """0.2.51: 窗自己提前开一回呼吸, 走跟到点一模一样的流程. 返回 (开没开, 一句话)."""
    if not (sid and path and pane):
        return False, "没开: 认不出这个窗的会话或窗格(要在 tmux 里跑)"
    st = read_state(sid)
    if st.get("phase") in ("starting", "writing", "ready", "grafting") and pid_alive(st.get("pid")):
        return False, "没开: 这个会话正在呼吸"
    use = last_usage(path)
    low = int(cfg.get("manual_min_tokens") or 0.8 * int(cfg.get("trigger_tokens") or 0))
    if use is None or use < low:
        return False, f"没开: 现在 {use} token, 离触发线还远(至少到 {low} 才能手动开)"
    spawn(sid, path, cwd, pane)
    return True, f"开始了: 现在 {use} token, 接下来跟到点呼吸一样走(通知、待办卡、纸条)"


def cmd_breathe(ns):
    """会话外开(或窗里用工具跑): 从钩子记下的"哪个会话在哪个窗格"里取路径和配置."""
    import hook
    try:
        with open(os.path.join(seen_dir(False), re.sub(r"[^A-Za-z0-9_.-]", "_", ns.session) + ".json"), encoding="utf-8") as f:
            r = json.load(f)
    except (OSError, ValueError):
        print("没开: 钩子还没见过这个会话(在那个窗里说过一句话以后再试)")
        return 1
    if r.get("config"):
        os.environ["VOLUME_BREATH_CONFIG"] = r["config"]
    pane = r.get("pane")
    if pane:       # 从别的窗/会话外调时, 引擎要认目标窗格, 不是调用者自己的
        if not os.environ.get("TMUX"):
            try:
                os.environ["TMUX"] = tmux("display-message", "-p", "-t", pane, "#{socket_path},#{pid},0").stdout.strip()
            except Exception:
                pass
        os.environ["TMUX_PANE"] = pane
    ok, msg = manual_breath(ns.session, r.get("path"), r.get("cwd") or "", pane, cfgmod.load(r.get("cwd") or None), hook.spawn_worker)
    print(msg)
    return 0 if ok else 1


def cmd_undo(ns):
    st = read_state(ns.session)
    g = st.get("graft")
    if not g:
        print("没有可撤的接回记录")
        return 1
    path = st.get("path")
    if not path or os.path.getsize(path) != g["size_after_append"]:
        print(f"接回之后会话文件又长了(现在 {os.path.getsize(path) if path else '?'} 字节, 接回完是 {g['size_after_append']}), "
              f"不敢截断; 备份在 {st.get('run_dir')}/ 下的会话文件副本, 请手动处理")
        return 2
    os.truncate(path, g["size_before"])
    before = os.path.join(st["run_dir"], "vols_before")
    vd = st["vol_dir"]
    if os.path.isdir(before):
        shutil.rmtree(vd, ignore_errors=True)
        shutil.copytree(before, vd)
    else:
        shutil.rmtree(vd, ignore_errors=True)
    write_state(ns.session, phase="idle", graft=None, message=None)
    print(f"已撤销: 会话文件截回 {g['size_before']} 字节, 卷册恢复到呼吸前。请 /exit 后 claude --resume {ns.session}")
    return 0


def cmd_todo_done(ns):
    """窗报"整理好了": 记个时刻; 呼吸那头(核账兵的起法)看到就起兵. 没有在跑的呼吸也记着, 不报错."""
    t = vb_audit.mark_reported(ns.session)
    ph = read_state(ns.session).get("phase")
    print("记下了：整理好了。" + ("现在派兵查漏，兵收完、对方明说可以接了并放行才接回。" if ph in ("writing", "ready", "starting") else "现在没有在跑的呼吸，这一声下回呼吸时不算数。"))
    return 0


def cmd_ready(ns):
    """窗报"对方说可以接了 / 单子我捋全了": 记个时刻, 呼吸那头看到才接回(只认这回呼吸开始以后的)."""
    vb_audit.mark_ready(ns.session)
    ph = read_state(ns.session).get("phase")
    print("记下了：放行。" + ("回忆写好、核账兵交回、窗空闲就接回。" if ph in ("writing", "ready", "starting") else "现在没有在跑的呼吸，这一声下回呼吸时不算数。"))
    return 0


def cmd_status(ns):
    st = read_state(ns.session)
    print(json.dumps({k: v for k, v in st.items() if k not in ("block_info", "graft")}, ensure_ascii=False, indent=1) if st else "这个会话还没有呼吸记录")
    return 0


BUSY = ("starting", "writing", "ready", "grafting")
WALLWATCH_GAP_S = 1800      # 同一会话撞墙巡查起过一回, 半小时内不再起


def pane_wall_now(pane, path):
    """撞墙巡查用: 这个窗格屏底有 CC 原样的撞墙行, 且会话文件已安静 WALL_QUIET_S. 读不到屏 = 没有."""
    try:
        r = tmux("capture-pane", "-p", "-t", pane)
    except Exception:
        return False
    if getattr(r, "returncode", 1) != 0 or not screen_shows_wall(r.stdout or ""):
        return False
    try:
        return time.time() - os.path.getmtime(path) >= WALL_QUIET_S
    except OSError:
        return False


def wallwatch(now=None, spawn=None, wall=None, log=print):
    """0.2.19 撞墙兜底(不靠钩子): 撞了墙的窗说不了话, 钩子多半也不响. 定时(systemd timer/cron)跑一回:
    钩子最近一周见过的会话, 窗格还在、屏底是 CC 的撞墙行、没在呼吸 → 替它起一回呼吸(跟钩子到线起的是同一个引擎).
    只做检测+起呼吸, 别的不碰. 返回起了几个."""
    now = time.time() if now is None else now
    wall = wall or pane_wall_now
    if spawn is None:
        import hook
        spawn = hook.spawn_worker
    d = seen_dir(create=False)
    if not os.path.isdir(d):
        return 0
    rows = []
    for f in os.listdir(d):
        if not f.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, f), encoding="utf-8") as fh:
                rows.append(json.load(fh))
        except (OSError, ValueError):
            continue
    newest = {}
    for r in rows:                       # 同一个窗格只认最近一次见到的会话(窗格换了会话, 旧的不算)
        if now - float(r.get("at") or 0) > SEEN_TTL_S or not r.get("pane"):
            continue
        if r["pane"] not in newest or float(r.get("at") or 0) > float(newest[r["pane"]].get("at") or 0):
            newest[r["pane"]] = r
    n = 0
    for pane, r in newest.items():
        sid, path = r.get("sid"), r.get("path")
        if not sid or not path or not os.path.isfile(path):
            continue
        st = read_state(sid)
        ph = st.get("phase")
        if ph in BUSY and pid_alive(st.get("pid")):
            continue
        if ph == "failed" and now < float(st.get("retry_after") or 0):
            continue
        if now - float(st.get("wallwatch_at") or 0) < WALLWATCH_GAP_S:
            continue
        if not wall(pane, path):
            continue
        write_state(sid, wallwatch_at=now)
        log(f"撞墙巡查: {sid[:8]} 窗格 {pane} 撞墙了、没在呼吸 → 起一回呼吸")
        cfgp, old_cfg = r.get("config") or "", os.environ.get("VOLUME_BREATH_CONFIG")
        if cfgp:
            os.environ["VOLUME_BREATH_CONFIG"] = cfgp     # 0.2.25: 钩子见到这个会话时带的是哪份配置, 替它起呼吸还用那一份
        try:
            spawn(sid, path, r.get("cwd") or "", pane)
        finally:
            if cfgp:
                if old_cfg is None:
                    os.environ.pop("VOLUME_BREATH_CONFIG", None)
                else:
                    os.environ["VOLUME_BREATH_CONFIG"] = old_cfg
        n += 1
    return n


def cmd_wallwatch(ns):
    n = wallwatch()
    if ns.verbose or n:
        print(f"撞墙巡查: 起了 {n} 回呼吸")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--session", required=True)
    r.add_argument("--path", required=True)
    r.add_argument("--cwd", default="")
    r.add_argument("--pane")
    for n in ("undo", "status", "todo-done", "ready", "breathe"):
        s = sub.add_parser(n)
        s.add_argument("--session", required=True)
    w = sub.add_parser("wallwatch")
    w.add_argument("--verbose", action="store_true")
    ns = ap.parse_args(argv)
    return {"run": cmd_run, "undo": cmd_undo, "status": cmd_status, "todo-done": cmd_todo_done, "ready": cmd_ready,
            "wallwatch": cmd_wallwatch, "breathe": cmd_breathe}[ns.cmd](ns)


if __name__ == "__main__":
    sys.exit(main())
