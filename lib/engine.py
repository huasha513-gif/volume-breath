#!/usr/bin/env python3
"""volume-breath 引擎: 一次呼吸的完整流程(写卷 → 核对 → 归档 → 拼块 → 接回 → 背书考), 状态落在 state/<会话号>.json.

接回有两种方式:
  tmux  : 会话跑在 tmux 里. 窗空闲时自动: 在输入框打 /resume <会话号>(不回车) → 追加两行 → 回车重新读档; 成没成由钩子在下一次真请求后按真用量核(不再往窗里敲 /context).
  manual: 不在 tmux 里. 本进程写好卷后等 Stop 钩子(会话刚停下、正等你输入)来喊一声, 追加两行, 屏上提示你
          "/exit 退出, 再 claude --resume <会话号>"; 在你重新读档前, UserPromptSubmit 钩子把新的输入拦下(免得把链接岔).
用法: engine.py run --session SID --path TRANSCRIPT --cwd CWD [--mode tmux|manual] [--pane %N]
      engine.py undo --session SID | status --session SID"""
import argparse
import datetime
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config as cfgmod  # noqa: E402
import core  # noqa: E402
import quiz as bq  # noqa: E402
import vb_audit  # noqa: E402
from core import Run, Stop, tmux, pane_state, idle_clean, sha256_text, TOKENS_RE, _text_of  # noqa: E402


# ───────────────────────── 状态文件 ─────────────────────────
def state_dir():
    d = os.path.join(cfgmod.data_dir(), "state")
    os.makedirs(d, exist_ok=True)
    return d


def state_path(sid):
    return os.path.join(state_dir(), sid + ".json")


def read_state(sid):
    try:
        with open(state_path(sid), encoding="utf-8") as f:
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


def resolve_mode(cfg, env=None):
    env = env if env is not None else os.environ
    m = cfg.get("mode") or "auto"
    if m in ("tmux", "manual"):
        return m
    return "tmux" if env.get("TMUX_PANE") and shutil.which("tmux") else "manual"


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
    core.CUT_TIERS = bool(cfg.get("cut_tiers", True))
    core.IMAGE_COUNT = cfg.get("image_count") or "fixed"
    core.set_dialect(core.Dialect(stamped=bool(cfg.get("human_lines_stamped", False))))


# ───────────────────────── 引擎 ─────────────────────────
class Engine(Run):
    def __init__(self, args, cfg, mode, pane):
        super().__init__(args)
        self.cfg, self.mode, self.pane = cfg, mode, pane
        self.grafted_info = None
        self.auditor = None

    def st(self, **kw):
        return write_state(self.sid, **kw)

    # —— 总流程 ——
    def run(self):
        a = self.args
        try:
            self.st(phase="writing", pid=os.getpid(), run_dir=self.dir, mode=self.mode, pane=self.pane, path=self.path,
                    started=time.time(), go=False, error=None, vol_dir=self.vols.dir)
            self.log(f"开始呼吸 sid={self.sid} 模式={self.mode} 触发={self.cfg['trigger_tokens']} 保留原话={a.keep_raw} 摘要词={a.words}")
            self.backup()
            self.plan()
            self.start_write()
            while True:
                f = self.fork_done()
                if f is not None:
                    break
                time.sleep(2)
            self.assemble_block()
            self.st(phase="ready", vol=self.new_vol, vol_chars=self.fork["chars"], block_chars=len(self.block),
                    block_info=self.block_info, ready_at=time.time(), notified_ready=False)
            self.log(f"回忆写好了(卷 {self.new_vol}), 等接回时机(模式 {self.mode}, 需要确认={self.cfg['confirm_before_graft']})")
            self.audit_begin()
            self.wait_and_graft()
            self.after_graft()
            self.log("呼吸完成")
            return 0
        except Stop as e:
            self.fail(str(e))
            return 1
        except Exception as e:
            self.fail(f"脚本出错 {type(e).__name__}: {e}")
            raise

    def fail(self, why):
        self.log(f"呼吸停了: {why}")
        self.result.update(ok=False, error=why)
        try:
            self.save()
        except Exception:
            pass
        self.st(phase="failed", error=why, retry_after=time.time() + (3600 if self.blocked_final else 900), notified_fail=False)

    # —— 呼吸前派兵查漏 ——
    def say(self, text):
        """把一张纸条打进窗的输入框并回车; 窗忙/框里有草稿就不打, 返回 False(调用方隔一会儿再试)."""
        if self.mode != "tmux" or not self.pane:
            return False
        ok, _ = idle_clean(self.pane)
        if not ok:
            return False
        tmux("send-keys", "-t", self.pane, "-l", text)
        time.sleep(0.5)
        if pane_state(self.pane)["draft"] != re.sub(r"\s", "", text):
            tmux("send-keys", "-t", self.pane, "C-u")
            return False
        tmux("send-keys", "-t", self.pane, "Enter")
        return True

    def audit_begin(self):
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
        direct = books["auto"] or self.mode != "tmux"
        st = read_state(self.sid)
        self.auditor = vb_audit.Auditor(
            sid=self.sid, cfg=self.cfg, cwd=self.args.cwd, session_file=self.path, books=books, started_at=st.get("started"),
            ready_at=st.get("ready_at"), direct=direct, say=self.say if self.mode == "tmux" else None,
            busy=(lambda: pane_state(self.pane)["busy"]) if self.mode == "tmux" and self.pane else None, log=self.log,
            since_iso=(self.vols.meta or {}).get("time"))
        if books.get("created"):
            self.auditor.note("todo_auto", todo=books["todo"], done=books["done"])
        if not direct:
            report = f"python3 {os.path.join(os.path.dirname(HERE), 'bin', 'breath')} todo-done --session {self.sid}"
            self.auditor.note("start_audit", report=report)
        self.log(f"核账兵: 待命(待办本 {books['todo']}, {'自动建的' if books['auto'] else '自己配的'}, 起法 {'直接起' if direct else '等窗报整理好了/兜底网'})")

    def audit_hold(self):
        """True = 核账兵还没收完(或刚递的纸条窗还在读), 先别接回."""
        if self.auditor is None:
            return False
        try:
            hold = self.auditor.tick()
        except Exception as ex:
            self.log(f"核账兵这头出错 {type(ex).__name__}: {ex}(放过它, 不拦呼吸)")
            self.auditor, hold = None, False
        if hold != getattr(self, "_hold_shown", None):
            self._hold_shown = hold
            self.st(audit_hold=hold)
        return hold

    # —— 等接回时机 ——
    def confirmed(self):
        s = read_state(self.sid)
        return bool(s.get("confirmed")) or not self.cfg["confirm_before_graft"]

    def settled(self):
        """窗空闲后的最后一道: 先等一等(graft_settle_s), 再看 grace_s 这几秒屏上一直空闲、会话文件也没长才算真空闲.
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

    def wait_and_graft(self):
        deadline = time.time() + float(self.cfg["graft_wait_s"])
        if self.mode == "tmux":
            streak = 0
            while time.time() < deadline:
                if self.audit_hold():
                    streak = 0
                    time.sleep(2)
                    continue
                if not self.confirmed():
                    time.sleep(3)
                    continue
                if self.window_compacted():
                    raise Stop("写卷期间窗自己压过一次(出现了新的分界线), 这回不接")
                ok, s = idle_clean(self.pane)
                streak = streak + 1 if ok else 0
                if streak >= 2:
                    if self.settled():
                        break
                    streak = 0
                time.sleep(1.5)
            else:
                raise Stop("等了很久窗都没有空闲(或没有确认), 这回不接")
            self.graft(tmux_mode=True)
        else:
            while time.time() < deadline:
                hold = self.audit_hold()
                s = read_state(self.sid)
                if hold and s.get("go"):
                    self.st(go=False)           # 兵没收完时的"可以接了"不算数, 兵收完后等下一次会话停下再来
                elif s.get("go"):
                    break
                time.sleep(1)
            else:
                raise Stop("等了很久没有等到接回的时机(会话没有停下来过), 这回不接")
            if self.window_compacted():
                raise Stop("写卷期间窗自己压过一次(出现了新的分界线), 这回不接")
            self.graft(tmux_mode=False)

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
        tmux("send-keys", "-t", self.pane, "-l", cmd)
        time.sleep(0.5)
        s = pane_state(self.pane)
        want = re.sub(r"\s", "", cmd)
        if s["draft"] != want:
            tmux("send-keys", "-t", self.pane, "C-u")
            raise Stop(f"输入框里不是刚打的 {cmd!r} 而是 {s['draft'][:60]!r}, 没按回车")

    def graft(self, tmux_mode):
        self.st(phase="grafting")
        blob, info, preserved = self.prepare_graft()
        self.log(f"保留名单: {info}")
        size_before = os.path.getsize(self.path)
        pre_ok, pre_sha, why = self.check_prefix(size_before)
        if not pre_ok:
            raise Stop(f"追加前核对没过: {why}; 会话文件没动")
        self.log(f"追加前核对过了: 开头 {self.result['backup_size']} 字节跟备份 sha 对上, 整份 {size_before} 字节")
        if tmux_mode:
            self.type_cmd(f"/resume {self.sid}")
        if os.path.getsize(self.path) != size_before:
            if tmux_mode:
                tmux("send-keys", "-t", self.pane, "C-u")
            raise Stop("核对完到追加之间会话文件又长了, 这回不接; 会话文件没动")
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND)
        try:
            n = os.write(fd, blob)
        finally:
            os.close(fd)
        self.grafted = True
        size_after = os.path.getsize(self.path)
        self.log(f"追加两行 {n} 字节 ({size_before} → {size_after})")
        bad = self.verify_graft(info, preserved, size_after)
        if bad:
            if tmux_mode:
                tmux("send-keys", "-t", self.pane, "C-u")
            restored = self.undo_append(size_before, size_after, pre_sha)
            raise Stop("接回后整份解析没过(" + "；".join(bad) + ")；"
                       + ("已删掉刚追加的两行, 会话文件恢复原样" if restored else "没能恢复, 别重启这个窗, 等人来看"))
        self.log(f"追加后整份重新解析核对过了: 链 = 分界线 + 回忆块 + 保留名单 {len(preserved)} 条")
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
        except Exception as ex:
            self.log(f"卷册落盘出错 {type(ex).__name__}: {ex}(会话已接上, 下回呼吸会因对不上而停, 暂存在 {self.dir}/staging)")
        info.update(size_before=size_before, size_after_append=size_after, append_bytes=n, pre_sha=pre_sha)
        real = None
        if tmux_mode:
            tmux("send-keys", "-t", self.pane, "Enter")
            dt, grew = self.wait_resumed(size_after)
            self.resumed = True
            # 不往窗里敲 /context 量用量: 它的输出(带终端颜色码, 一份上万 token)会落进会话、留在保留段里白占地方.
            # 成没成改由钩子在下一次真请求之后按真用量核(hook.verify_graft → vb_flow.graft_verdict).
            self.log(f"/resume 读完 {dt:.1f}s (文件有新记录={grew}); 用量等下一次真请求来核")
        nv = next(e for e in self.entries if e["vol"] == self.new_vol)
        verify = {"pre": info["pre_tokens"], "est_written": self.p.get("est_written", 0), "new_vol_tokens": nv.get("est_tokens", 0),
                  "packs_removed": self.p.get("packs_removed"), "mode": self.cfg.get("graft_check", "expect"), "done": False}
        self.grafted_info = info
        self.result.update(graft=info, ok=True, verify=verify)
        self.save()
        bi = self.block_info
        msg = (f"【呼吸·完成】接回了。回忆现役 {len(bi['vols'])} 卷 {bi['vols']}"
               + (f"、归档 {len(bi['archived'])} 卷 {bi['archived']}" if bi["archived"] else "")
               + f"，这回新写卷 {self.new_vol}（{self.fork['chars']} 字）；留下从「{self.p['head_text']}」起的原话"
               + f"；上下文接回前约 {(info['pre_tokens'] or 0) / 10000:.1f} 万，降了多少等下一次请求按真用量核。")
        if not tmux_mode:
            msg += f"现在请输入 /exit 退出，再运行 claude --resume {self.sid} 读档（读档前新的输入会被拦下，免得把链接岔）。"
        self.st(phase="grafted" if not tmux_mode else "done", message=msg, grafted_at=time.time(), graft=info,
                resumed=tmux_mode, shown=False, quiz=None, quiz_shown=False, verify=verify)

    # —— 接回后: 背书考 ——
    def after_graft(self):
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
                              seed=seed, model=a["quiz_model"], skip_vols=set((self.block_info or {}).get("idx_only") or []))
            with open(os.path.join(self.dir, "quiz_result.json"), "w", encoding="utf-8") as f:
                json.dump(rec, f, ensure_ascii=False, indent=1)
            q = {k: rec.get(k) for k in ("score", "n", "min", "passed", "error")}
            q["reminder"] = bq.reminder_text(rec)
            self.result["quiz"] = q
            self.save()
            self.st(quiz=q, quiz_shown=False)
            self.log(f"背书考: {rec['score']}/{rec['n']}(线 {rec['min']}) "
                     f"{'过' if rec['passed'] else ('没过' if rec['passed'] is False else '没考成')}")
        except Exception as ex:
            self.log(f"背书考出错 {type(ex).__name__}: {ex}(不拦呼吸)")


# ───────────────────────── 命令 ─────────────────────────
def cmd_run(ns):
    cfg = cfgmod.load(ns.cwd)
    if cfg.get("audit", True) and not cfg.get("todo_book"):
        b = vb_audit.books_for(cfg, ns.cwd)
        if b["exists"]:
            cfg["todo_book"], cfg["todo_done"] = b["todo"], b["done"] if os.path.isfile(b["done"]) else None
    apply_core_config(cfg)
    args = make_args(cfg, ns.session, ns.path, ns.cwd or "")
    mode = ns.mode or resolve_mode(cfg)
    eng = Engine(args, cfg, mode, ns.pane)
    return eng.run()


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
    write_state(ns.session, phase="idle", graft=None, message=None, go=False, confirmed=False)
    print(f"已撤销: 会话文件截回 {g['size_before']} 字节, 卷册恢复到呼吸前。请 /exit 后 claude --resume {ns.session}")
    return 0


def cmd_todo_done(ns):
    """窗报"整理好了": 记个时刻; 呼吸那头(核账兵的起法)看到就起兵. 没有在跑的呼吸也记着, 不报错."""
    t = vb_audit.mark_reported(ns.session)
    ph = read_state(ns.session).get("phase")
    print("记下了：整理好了。" + ("回忆写好后会派兵查漏，兵收完才接回。" if ph in ("writing", "ready", "starting") else "现在没有在跑的呼吸，这一声下回呼吸时不算数。"))
    return 0


def cmd_status(ns):
    st = read_state(ns.session)
    print(json.dumps({k: v for k, v in st.items() if k not in ("block_info", "graft")}, ensure_ascii=False, indent=1) if st else "这个会话还没有呼吸记录")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--session", required=True)
    r.add_argument("--path", required=True)
    r.add_argument("--cwd", default="")
    r.add_argument("--mode", choices=("tmux", "manual"))
    r.add_argument("--pane")
    for n in ("undo", "status", "todo-done"):
        s = sub.add_parser(n)
        s.add_argument("--session", required=True)
    ns = ap.parse_args(argv)
    return {"run": cmd_run, "undo": cmd_undo, "status": cmd_status, "todo-done": cmd_todo_done}[ns.cmd](ns)


if __name__ == "__main__":
    sys.exit(main())
