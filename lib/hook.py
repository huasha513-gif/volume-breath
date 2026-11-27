#!/usr/bin/env python3
"""volume-breath 钩子入口: hook.py <stop|prompt|tool|start|precompact>, 从标准输入读 Claude Code 给的 JSON.

哨兵: 读会话文件尾部最近一次实际用量, 到 trigger_tokens 就在后台起一个引擎进程(写卷); 写好后
  tmux 模式由引擎自己等窗空闲接回; 手动模式在会话停下(Stop)或你确认(/volume-breath:go)时喊引擎接回.
守卫: 手动模式接回后到你重新读档前, 拦下新的输入(否则新记录会挂在老链上, 接回就岔了).
输出: 只用官方的 systemMessage(屏上给人看) 和 decision:block(拦输入/拦自动压缩); 不往上下文里塞东西."""
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config as cfgmod  # noqa: E402
import engine as eng  # noqa: E402
import vb_audit  # noqa: E402
import vb_flow  # noqa: E402

GO_RE = re.compile(r"^\s*/?(?:volume-breath:)?(?:breath-)?go\s*$", re.I)
CMD_RE = re.compile(r"^\s*/volume-breath:(status|undo|doctor)\b", re.I)
BUSY_PHASES = ("starting", "writing", "ready", "grafting")


def out(**kw):
    if kw:
        sys.stdout.write(json.dumps(kw, ensure_ascii=False))
    sys.stdout.flush()


def last_usage(path):
    """会话文件尾部最近一轮实际送入的 token 数; 之后又有分界线(压过了, 还没新用量) 或读不到 → None."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    for window in (300_000, 4_000_000, 40_000_000):
        with open(path, "rb") as f:
            start = max(0, size - window)
            f.seek(start)
            data = f.read()
        lines = data.split(b"\n")
        if start > 0:
            lines = lines[1:]
        for raw in reversed(lines):
            if b'"compact_boundary"' in raw:
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                if d.get("subtype") == "compact_boundary" and not d.get("isSidechain"):
                    return None
            if b'"usage"' not in raw or b'"assistant"' not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            m = d.get("message") or {}
            if d.get("type") != "assistant" or d.get("isSidechain") or str(m.get("model") or "<").startswith("<"):
                continue
            us = m.get("usage") or {}
            tot = us.get("input_tokens", 0) + us.get("cache_read_input_tokens", 0) + us.get("cache_creation_input_tokens", 0)
            if tot > 0:
                return tot
        if start == 0:
            break
    return None


def legacy_compactions(path):
    """会话里已有的老式压缩分界线数(只在第一次呼吸前问一句时用; 整份扫一遍, 一次性的)."""
    n = 0
    try:
        with open(path, "rb") as f:
            for raw in f:
                if b'"compact_boundary"' in raw:
                    n += 1
    except OSError:
        pass
    return n


def spawn_worker(sid, path, cwd, mode, pane, confirmed=False):
    d = os.path.join(cfgmod.data_dir(), "logs")
    os.makedirs(d, exist_ok=True)
    cmd = [sys.executable, os.path.join(HERE, "engine.py"), "run", "--session", sid, "--path", path, "--cwd", cwd or "", "--mode", mode]
    if pane:
        cmd += ["--pane", pane]
    log = open(os.path.join(d, f"{sid[:8]}.log"), "a")
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, env=os.environ.copy())
    eng.write_state(sid, phase="starting", pid=p.pid, mode=mode, pane=pane, path=path, cwd=cwd, confirmed=confirmed,
                    go=False, error=None, message=None, shown=True, started=time.time())
    return p


def wait_phase_leaves(sid, phases, secs):
    t0 = time.time()
    while time.time() - t0 < secs:
        st = eng.read_state(sid)
        if st.get("phase") not in phases:
            return st
        time.sleep(0.5)
    return eng.read_state(sid)


def pop_messages(st, sid):
    """还没给人看的话(接回完成/没成、背书考成绩), 返回 [字符串]并标记已看."""
    msgs, upd = [], {}
    if st.get("phase") == "done" and st.get("message") and not st.get("shown"):
        msgs.append(st["message"])
        upd["shown"] = True
    if st.get("phase") == "failed" and not st.get("notified_fail"):
        msgs.append(f"【呼吸·停了】{st.get('error')}（日志 {st.get('run_dir') or cfgmod.data_dir()}/run.log；会话没被改动或已恢复原样；稍后会自动再试）")
        upd["notified_fail"] = True
    q = st.get("quiz")
    if q and not st.get("quiz_shown"):
        if q.get("passed") is False:
            msgs.append(f"【呼吸·背书考】{q['score']}/{q['n']}，没到 {q['min']}。" + (q.get("reminder") or ""))
        else:
            msgs.append(f"【呼吸·背书考】{q.get('score')}/{q.get('n')}" + ("，过线。" if q.get("passed") else f"（{q.get('error') or '没考成'}）。"))
        upd["quiz_shown"] = True
    if upd:
        eng.write_state(sid, **upd)
    msgs += vb_audit.pop_human(sid)
    return msgs


def verify_graft(sid, st, path):
    """接回后第一次真请求来了: 按真用量核这回接回成没成(不往窗里敲命令量). 返回要给人看的一句(没到时候/核过了返回 None)."""
    v = st.get("verify")
    if not v or v.get("done"):
        return None
    use = last_usage(path)          # 最后一条分界线之后还没有真请求 → None, 下回再看
    if use is None:
        return None
    verdict, why = vb_flow.graft_verdict(v.get("pre"), use, est_written=v.get("est_written") or 0, new_vol_tokens=v.get("new_vol_tokens") or 0,
                                         mode=v.get("mode") or "expect", packs_removed=v.get("packs_removed"))
    eng.write_state(sid, verify={**v, "done": True, "post": use, "verdict": verdict, "why": why})
    if verdict == "ok":
        return f"【呼吸·核过了】接回生效：{why}。"
    if verdict == "fail":
        return f"【呼吸·请看一眼】接回后用量没见降（{why}），接回可能没生效；要撤回可输入 /volume-breath:undo。"
    return f"【呼吸·请看一眼】接回了，但从用量看不出生没生效（{why}）；看看开头那份回忆在不在。"


def check_stale(sid, st):
    if st.get("phase") in BUSY_PHASES and not eng.pid_alive(st.get("pid")):
        eng.write_state(sid, phase="failed", error="引擎进程没了(可能被杀或机器重启), 这回没接", retry_after=time.time() + 600, notified_fail=False)
        return eng.read_state(sid)
    return st


def start_message(use, cfg, mode):
    head = f"【呼吸·开始】用量 {use} 到了触发线 {cfg['trigger_tokens']}，后台开始写回忆"
    if cfg.get("confirm_before_graft"):
        return head + "，写好后等你明说——输入 /volume-breath:go——才接回；你还在聊、还没说，就不会自己接（不替你判断聊完了没有）。"
    return head + ("，写好后窗空闲时自动接回。" if mode == "tmux" else "，写好后在会话停下时接回，再提示你 /exit 后 --resume。")


def sentinel(ev, d):
    sid, path, cwd = d.get("session_id"), d.get("transcript_path"), d.get("cwd")
    if not sid or not path:
        return
    cfg = cfgmod.load(cwd)
    st = check_stale(sid, eng.read_state(sid))
    msgs = pop_messages(st, sid)
    ph = st.get("phase")
    if ph == "done":
        vm = verify_graft(sid, st, path)
        if vm:
            msgs.append(vm)
    mode = eng.resolve_mode(cfg)
    pane = os.environ.get("TMUX_PANE")
    if ph in ("ready",) and mode == "manual" and ev == "stop" and st.get("audit_hold"):
        pass                    # 核账兵还没收完: 不喊接回、不在这里干等
    elif ph in ("ready",) and mode == "manual" and ev == "stop":
        if cfg["confirm_before_graft"] and not st.get("confirmed"):
            if not st.get("notified_ready"):
                eng.write_state(sid, notified_ready=True)
                msgs.append(f"【呼吸·回忆写好了】卷 {st.get('vol')}（{st.get('vol_chars')} 字）已写好并核对过。输入 /volume-breath:go 确认接回。")
        else:
            eng.write_state(sid, go=True)
            st = wait_phase_leaves(sid, ("ready", "grafting"), 150)
            msgs += pop_messages(st, sid)
            if st.get("phase") == "grafted":
                msgs.append(st.get("message") or "")
                eng.write_state(sid, shown=True)
    elif ph == "ready" and mode == "tmux" and cfg["confirm_before_graft"] and not st.get("confirmed") and not st.get("notified_ready"):
        eng.write_state(sid, notified_ready=True)
        msgs.append(f"【呼吸·回忆写好了】卷 {st.get('vol')}（{st.get('vol_chars')} 字）已写好并核对过。输入 /volume-breath:go 确认，窗空闲后自动接回。")
    elif ph not in BUSY_PHASES and ph != "grafted":
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        if size > cfg["size_guard_bytes"] and not st.get("size_warned"):
            eng.write_state(sid, size_warned=True)
            msgs.append(f"【呼吸·提醒】会话文件已有 {size / 1e9:.2f} GB，接近上游已知的读档卡死线(约 1.6GB, anthropics/claude-code#97229)。建议尽快呼吸一次(/volume-breath:go)。")
        if not (ph == "failed" and time.time() < (st.get("retry_after") or 0)):
            use = last_usage(path)
            if use is not None and use >= cfg["trigger_tokens"]:
                first_time = not os.path.exists(os.path.join(cfgmod.data_dir(), "volumes", sid, "index.jsonl"))
                n_old = legacy_compactions(path) if first_time else 0
                ask = n_old and cfg["first_breath"] == "ask"
                if n_old and not st.get("legacy_noted"):
                    eng.write_state(sid, legacy_noted=True)
                    msgs.append(f"【呼吸·首次】这个会话以前被压缩过 {n_old} 次（老式摘要）。第一次呼吸只从现在起管：老式摘要原样收成第 1 卷"
                                "不丢，新卷接着写；整个会话从头重新分卷这版没做。"
                                + ("先问一句：输入 /volume-breath:go 确认开始（first_breath=ask）。" if ask else "不用做什么，已开始。"))
                if ask:
                    eng.write_state(sid, phase="asking", asked=True)
                else:
                    spawn_worker(sid, path, cwd, mode, pane, confirmed=False)
                    msgs.append(start_message(use, cfg, mode))
    msgs = [m for m in msgs if m]
    if msgs:
        out(systemMessage="\n".join(msgs))


def run_command(name, sid, cwd):
    """斜杠命令由钩子直接办(不花模型一轮, 也不往会话里添记录): 结果当成拦输入的理由显示在屏上."""
    import contextlib
    import io
    import types
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        if name == "status":
            eng.cmd_status(types.SimpleNamespace(session=sid))
        elif name == "undo":
            eng.cmd_undo(types.SimpleNamespace(session=sid))
        else:
            import doctor
            print(doctor.render(doctor.check(cwd)))
    return "【呼吸·" + name + "】\n" + buf.getvalue().strip()


def on_prompt(d):
    sid, path, cwd = d.get("session_id"), d.get("transcript_path"), d.get("cwd")
    prompt = (d.get("prompt") or "")
    cfg = cfgmod.load(cwd)
    st = check_stale(sid, eng.read_state(sid)) if sid else {}
    ph = st.get("phase")
    mode = eng.resolve_mode(cfg)
    m = CMD_RE.match(prompt)
    if m and sid:
        out(decision="block", reason=run_command(m.group(1).lower(), sid, cwd))
        return
    if GO_RE.match(prompt):
        pane = os.environ.get("TMUX_PANE")
        if ph == "ready":
            eng.write_state(sid, confirmed=True)
            if mode == "manual":
                eng.write_state(sid, go=True)
                st = wait_phase_leaves(sid, ("ready", "grafting"), 150)
                out(decision="block", reason=st.get("message") or f"接回没成: {st.get('error')}")
                if st.get("phase") == "grafted":
                    eng.write_state(sid, shown=True)
            else:
                out(decision="block", reason="【呼吸】收到确认，窗空闲后自动接回。")
        elif ph == "asking" or ph in (None, "", "idle", "done", "failed"):
            spawn_worker(sid, path, cwd, mode, pane, confirmed=True)
            out(decision="block", reason="【呼吸】收到，开始写回忆（后台，几分钟）。" + (
                "写好后窗空闲时自动接回。" if mode == "tmux" else "写好后在会话下次停下时接回。"))
        else:
            out(decision="block", reason=f"【呼吸】现在的状态是 {ph}，没有可确认的。")
        return
    if ph == "grafted":
        out(decision="block", reason=(st.get("message") or "") or f"【呼吸】已接回，请 /exit 后 claude --resume {sid}")
        return
    sentinel("prompt", d)


def on_start(d):
    sid, cwd = d.get("session_id"), d.get("cwd")
    msgs = []
    st = check_stale(sid, eng.read_state(sid)) if sid else {}
    if st.get("phase") == "grafted" and d.get("source") in ("resume", "startup"):
        bi = st.get("block_info") or {}
        eng.write_state(sid, phase="done", resumed=True, shown=True,
                        message="【呼吸·读档完成】开头那份回忆现在是接回的版本" + (f"（现役 {bi.get('vols')}、归档 {bi.get('archived')}）" if bi else "") + "。")
        msgs.append("【呼吸·读档完成】接回的回忆已生效。" + (st.get("message") or "").split("接回了。")[-1].split("现在请输入")[0])
        st = eng.read_state(sid)
    msgs += pop_messages(st, sid) if sid else []
    mark = os.path.join(cfgmod.data_dir(), "doctor_seen.json")
    if not os.path.exists(mark):
        import doctor
        items = doctor.check(cwd)
        bad = [(l, t) for l, t in items if l in ("warn", "bad")]
        with open(mark, "w") as f:
            json.dump({"time": time.time(), "n": len(bad)}, f)
        if bad:
            msgs.append("【呼吸·体检】装好后第一次开会话，发现 " + str(len(bad)) + " 处要留意（完整清单跑 /volume-breath:doctor）：\n" + "\n".join(
                f"- {t[:220]}" for _, t in bad))
    if msgs:
        out(systemMessage="\n".join(m for m in msgs if m))


def on_precompact(d):
    sid, cwd = d.get("session_id"), d.get("cwd")
    cfg = cfgmod.load(cwd)
    if d.get("trigger") == "auto" and cfg.get("block_auto_compact") and sid:
        out(decision="block", reason="volume-breath: 配置里 block_auto_compact=true, 这个会话的自动压缩交给分卷呼吸管。")
        return
    if sid:
        st = eng.read_state(sid)
        eng.write_state(sid, compact_seen=(st.get("compact_seen") or []) + [{"t": time.time(), "trigger": d.get("trigger")}])


def main():
    if os.environ.get("VOLUME_BREATH_INNER"):
        return 0
    kind = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        d = json.load(sys.stdin)
    except ValueError:
        return 0
    try:
        if kind in ("stop", "tool"):
            sentinel("stop" if kind == "stop" else "tool", d)
        elif kind == "prompt":
            on_prompt(d)
        elif kind == "start":
            on_start(d)
        elif kind == "precompact":
            on_precompact(d)
    except Exception as ex:   # 钩子出任何岔子都不能拦住人的会话
        try:
            with open(os.path.join(cfgmod.data_dir(), "hook_errors.log"), "a") as f:
                f.write(f"{time.strftime('%F %T')} {kind} {type(ex).__name__}: {ex}\n")
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
