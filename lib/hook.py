#!/usr/bin/env python3
"""volume-breath 钩子入口: hook.py <stop|prompt|tool|start|precompact>, 从标准输入读 Claude Code 给的 JSON.

只在 tmux 里的 Claude Code 上工作: 不在 tmux 里, 钩子什么都不做(只在开窗时说一句、doctor 里说一句).
哨兵: 读会话文件尾部最近一次实际用量, 到 trigger_tokens 就在后台起一个引擎进程(写卷); 写好后由引擎自己等窗空闲接回.
输出: 官方的 systemMessage(屏上给人看) 和 decision:block(拦输入/拦自动压缩); 开窗时(SessionStart)另给一小段 additionalContext(words/intro.txt), 让模型认得呼吸纸条是自己装的插件递的; 别处不往上下文里塞东西."""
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
from core import OVERHEAD_MAX_TOKENS as OVERHEAD_MAX  # noqa: E402
PACK_TOTAL_MAX = 150000     # 门牌实测开场包的上限(防一回异常数)
import vb_audit  # noqa: E402
import vb_flow  # noqa: E402
import vb_health  # noqa: E402
import vb_mailbox  # noqa: E402
import vb_session  # noqa: E402
from vb_session import first_usage_after_boundary, last_usage  # noqa: E402

CMD_RE = re.compile(r"^\s*/volume-breath:(status|undo|doctor|breathe)\b", re.I)
BUSY_PHASES = ("starting", "writing", "ready", "grafting")


def out(**kw):
    if kw:
        sys.stdout.write(json.dumps(kw, ensure_ascii=False))
    sys.stdout.flush()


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


def spawn_worker(sid, path, cwd, pane):
    d = os.path.join(cfgmod.data_dir(), "logs")
    os.makedirs(d, exist_ok=True)
    cmd = [sys.executable, os.path.join(HERE, "engine.py"), "run", "--session", sid, "--path", path, "--cwd", cwd or "", "--pane", pane]
    log = open(os.path.join(d, f"{sid[:8]}.log"), "a")
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, env=os.environ.copy())
    eng.write_state(sid, phase="starting", pid=p.pid, pane=pane, path=path, cwd=cwd,
                    error=None, message=None, shown=True, started=time.time())
    return p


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


def verify_graft(sid, st, path, usage_mode="latest", mail=True):
    """接回后第一次真请求来了: 按真用量核这回接回成没成(不往窗里敲命令量). 返回要给人看的一句(没到时候/核过了返回 None)."""
    v = st.get("verify")
    if not v or v.get("done"):
        return None
    # 最后一条分界线之后还没有真请求 → None, 下回再看. 0.2.31(分支) verify_usage="first": 取分界线之后头一次真请求(缺省 "latest" = 当时最后一次, 老样子)
    use = first_usage_after_boundary(path) if usage_mode == "first" else last_usage(path)
    if use is None:
        return None
    verdict, why = vb_flow.graft_verdict(v.get("pre"), use, est_written=v.get("est_written") or 0, new_vol_tokens=v.get("new_vol_tokens") or 0,
                                         mode=v.get("mode") or "expect", packs_removed=v.get("packs_removed"))
    if v.get("est_graft") and "overhead_used" in v:
        # 0.2.15: 真用量 - (接回后估量 - 当时算进去的固定量) = 这个窗实际的固定量, 下回呼吸照它估(估量没记就不校)
        real = int(use) - (int(v["est_graft"]) - int(v.get("overhead_used") or 0))
        measured = dict(overhead=max(0, min(real, OVERHEAD_MAX)), real_post=int(use), est_graft=int(v["est_graft"]), calibrated_at=time.time())
        if v.get("grown") is not None:       # 0.2.50: 下回切点照它预留
            measured["grown"] = int(v["grown"])
        eng.write_calib(sid, **measured)
        if v.get("door") and v.get("pack_est") is not None:     # 0.2.42: 门牌记开场包实测总量(真用量 - 留下的原话和回忆块), 下一个会话号拿它保底
            total = int(use) - (int(v["est_graft"]) - int(v["pack_est"]))
            eng.write_calib(v["door"], pack_total=max(0, min(total, PACK_TOTAL_MAX)), real_post=int(use), calibrated_at=time.time(),
                            **({"grown": int(v["grown"])} if v.get("grown") is not None else {}))
    eng.write_state(sid, verify={**v, "done": True, "post": use, "verdict": verdict, "why": why})
    fat = vb_health.usage_problem(use, v.get("est_graft"), v.get("graft_cap"), v.get("usage_over") or 0)   # 0.2.25 体检: 屏上也说一声
    line = real_usage_line(use, v.get("est_graft"))
    if mail:
        tell_real_usage(sid, line)
    if verdict == "ok":
        return line + f"\n【呼吸·核过了】接回生效：{why}。" + (f"\n【呼吸·体检】接回后的真用量 {use}，{fat}；回忆块或留下的原话比估的胖，值得查一下。" if fat else "")
    if verdict == "fail":
        return line + f"\n【呼吸·请看一眼】接回后用量没见降（{why}），接回可能没生效；要撤回可输入 /volume-breath:undo。"
    return line + f"\n【呼吸·请看一眼】接回了，但从用量看不出生没生效（{why}）；看看开头那份回忆在不在。"


def real_usage_line(use, est):
    """0.2.34: 接回后头一次真请求的真用量(万 token, 一位小数); 开工估没记就只写真用量."""
    u = f"这回接回真用量 {int(use) / 10000:.1f} 万"
    return u + (f"（开工估 {int(est) / 10000:.1f} 万）" if est else "") + "。"


def tell_real_usage(sid, line):
    """0.2.34: 真用量要叫窗第一句告诉她. 【呼吸·完成】纸条递出时真请求还没发生, 数拿不到, 所以头一次真请求核完后补一张纸条走钩子带进窗(随下一次 提交/工具/收尾 事件). 出错不拦."""
    try:
        if not sid:
            return
        vb_mailbox.Mailbox(sid).publish(f"【呼吸·接回用量】{line}你下一句话先把这个数告诉她（一句：真用量多少、开工估多少），再接着说你原本要说的。",
                                        ttl_s=900, stale_at_graft=False)
    except Exception:
        pass


def check_stale(sid, st):
    if st.get("phase") in BUSY_PHASES and not eng.pid_alive(st.get("pid")):
        eng.write_state(sid, phase="failed", error="引擎进程没了(可能被杀或机器重启), 这回没接", retry_after=time.time() + 600, notified_fail=False)
        return eng.read_state(sid)
    return st


def start_message(use, cfg, line=None):
    return (f"【呼吸·开始】用量 {use} 到了触发线 {line or cfg['trigger_tokens']}，后台开始写回忆；写好、待办对完、对方明说可以接了并放行之后，"
            "窗空闲时才接回。")


MAIL_LEAD = "【呼吸·补递】窗忙(或框里有草稿)时没能打进输入框的纸条，插件改成现在随这一轮带给你；照纸条做就行：\n"
MAIL_EVENT = {"prompt": "UserPromptSubmit", "tool": "PostToolUse", "stop": "Stop"}


def mail_spoke_fn(ev, d):
    """给待递队列用: 对方从 t 起说过话没有. 她这一句正在提交(prompt 事件且不是呼吸自己的纸条)就算说了; 否则看会话文件尾巴(只读尾部几 MB, 钩子有超时)."""
    path = d.get("transcript_path")

    def spoke(since):
        if ev == "prompt" and vb_session.human_text({"type": "user", "message": {"content": d.get("prompt") or ""}}) is not None:
            return True
        lh = vb_session.last_human(path, windows=(300_000, 4_000_000)) if path else None
        if not lh:
            return False
        t = vb_session._ts({"timestamp": lh[1]})
        return t is not None and t >= since
    return spoke


def take_mail(ev, d, cfg, st):
    """钩子醒来时把待递队列里的纸条领走. 返回 (给模型的钩子输出字段 dict, 给她看的一句) 或 (None, None). 出任何错都当没有(不拦会话)."""
    sid = d.get("session_id")
    if not sid or not cfg.get("note_via_hook", True) or ev not in MAIL_EVENT:
        return None, None
    stop_mode = cfg.get("note_hook_stop") or "context"
    if ev == "stop" and stop_mode not in ("context", "block"):
        return None, None
    if st.get("phase") == "grafting":
        return None, None          # 引擎正在接回(要会话文件一动不动): 这几秒不带, 等接回完
    box = vb_mailbox.Mailbox(sid)
    if not box.has_pending():
        return None, None
    texts = box.take_for_hook(ev, mail_spoke_fn(ev, d), max_chars=int(cfg.get("note_hook_max_chars") or 6000))
    if not texts:
        return None, None
    body = MAIL_LEAD + "\n\n".join(texts)
    if ev == "stop" and stop_mode == "block":
        kw = {"decision": "block", "reason": body}
    else:
        kw = {"hookSpecificOutput": {"hookEventName": MAIL_EVENT[ev], "additionalContext": body}}
    head = texts[0].replace("\n", " ")[:30]
    return kw, f"【呼吸·补递】{len(texts)} 张纸条窗忙时没能打进输入框，已随这一轮带进窗：{head}…"


def sentinel(ev, d):
    sid, path, cwd = d.get("session_id"), d.get("transcript_path"), d.get("cwd")
    if not sid or not path or not eng.in_tmux():
        return
    eng.mark_seen(sid, path, cwd, os.environ.get("TMUX_PANE"))
    cfg = cfgmod.load(cwd)
    st = check_stale(sid, eng.read_state(sid))
    msgs = pop_messages(st, sid)
    ph = st.get("phase")
    if ph == "done":
        vm = verify_graft(sid, st, path, cfg.get("verify_usage") or "latest")
        if vm:
            msgs.append(vm)
    pane = os.environ.get("TMUX_PANE")
    if ph not in BUSY_PHASES:
        if not (ph == "failed" and time.time() < (st.get("retry_after") or 0)):
            use = last_usage(path)
            quiet = float(cfg.get("post_graft_quiet_s") or 0)
            if ph == "done" and quiet and time.time() - float(st.get("grafted_at") or 0) < quiet:
                use = None        # 0.2.10: 刚接回的这几分钟里不再触发同一窗(接回后用量还在触发线附近也不会连环呼吸); 过了这段才重新看
            line, why = cfg["trigger_tokens"], ""
            if use is not None and use >= eng.auto_floor(cfg):
                line, why = eng.auto_trigger(cfg, (sid, lambda: eng.door_key_of(cfg, pane, path)))
            if use is not None and use >= line and not eng.extras_busy(st):
                first_time = not os.path.exists(os.path.join(cfgmod.data_dir(), "volumes", sid, "index.jsonl"))
                n_old = legacy_compactions(path) if first_time else 0
                if n_old and not st.get("legacy_noted"):
                    eng.write_state(sid, legacy_noted=True)
                    msgs.append(f"【呼吸·首次】这个会话以前被压缩过 {n_old} 次（老式摘要）。第一次呼吸只从现在起管：老式摘要原样收成第 1 卷"
                                "不丢，新卷接着写；整个会话从头重新分卷这版没做。"
                                "不用做什么，已开始。")
                spawn_worker(sid, path, cwd, pane)
                msgs.append(start_message(use, cfg, line))
    extra = None
    try:
        extra, shown = take_mail(ev, d, cfg, st)
        if shown:
            msgs.append(shown)
    except Exception as ex:      # 待递队列出岔子不能拦会话; 记一行
        extra = None
        try:
            with open(os.path.join(cfgmod.data_dir(), "hook_errors.log"), "a") as f:
                f.write(f"{time.strftime('%F %T')} mail {ev} {type(ex).__name__}: {ex}\n")
        except OSError:
            pass
    msgs = [m for m in msgs if m]
    kw = dict(extra or {})
    if msgs:
        kw["systemMessage"] = "\n".join(msgs)
    if kw:
        out(**kw)


def run_command(name, sid, cwd, path=None):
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
        elif name == "breathe":
            print(eng.manual_breath(sid, path, cwd, os.environ.get("TMUX_PANE"), cfgmod.load(cwd), spawn_worker)[1])
        else:
            import doctor
            print(doctor.render(doctor.check(cwd)))
    return "【呼吸·" + name + "】\n" + buf.getvalue().strip()


def on_prompt(d):
    sid, path, cwd = d.get("session_id"), d.get("transcript_path"), d.get("cwd")
    prompt = (d.get("prompt") or "")
    m = CMD_RE.match(prompt)
    if m and sid:
        out(decision="block", reason=run_command(m.group(1).lower(), sid, cwd, path))
        return
    if not eng.in_tmux():
        return
    sentinel("prompt", d)


def not_in_tmux_once(sid):
    """不在 tmux 里: 每个会话只说一次(记号放在数据目录, 不碰会话文件和呼吸状态)."""
    d = os.path.join(cfgmod.data_dir(), "not_in_tmux_told")
    mark = os.path.join(d, re.sub(r"[^A-Za-z0-9_.-]", "_", sid or "nosid"))
    if os.path.exists(mark):
        return None
    os.makedirs(d, exist_ok=True)
    with open(mark, "w") as f:
        f.write(str(time.time()))
    return "【呼吸】" + eng.NOT_IN_TMUX


def intro_text():
    """开窗时给模型的一小段说明(不改项目的 CLAUDE.md): 让它认得呼吸纸条是自己装的插件递的. 读不到就不给."""
    try:
        with open(os.path.join(os.path.dirname(HERE), "words", "intro.txt"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def on_start(d):
    sid, cwd = d.get("session_id"), d.get("cwd")
    if not eng.in_tmux():
        msg = not_in_tmux_once(sid)
        if msg:
            out(systemMessage=msg)
        return
    msgs = []
    st = check_stale(sid, eng.read_state(sid)) if sid else {}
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
    kw = {}
    if msgs:
        kw["systemMessage"] = "\n".join(m for m in msgs if m)
    intro = intro_text()
    if intro:
        kw["hookSpecificOutput"] = {"hookEventName": "SessionStart", "additionalContext": intro}
    if kw:
        out(**kw)


def on_precompact(d):
    sid, cwd = d.get("session_id"), d.get("cwd")
    if not eng.in_tmux():
        return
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
