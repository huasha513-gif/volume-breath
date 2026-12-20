#!/usr/bin/env python3
"""0.2.31: 纸条递不进输入框(窗忙/框里有草稿)时走待递队列 + 钩子带进模型那一轮.
全程假 tmux(say 用函数顶)、临时目录、不起 claude、不碰真账本. 跑法: python3 tests/test_note_hook_1221.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import vb_audit as A  # noqa: E402
import vb_mailbox as M  # noqa: E402
import config as cfgmod  # noqa: E402

HOOK = os.path.join(ROOT, "lib", "hook.py")
SID = "sid-1221"


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def count_files(box):
    n = 0
    for s in M.STATES:
        d = os.path.join(box.dir, s)
        if os.path.isdir(d):
            n += len([x for x in os.listdir(d) if x.endswith(".json")])
    return n


class MailboxBasics(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir=os.environ.get("TMPDIR") or None)
        self.clk = Clock(time.time())
        self.box = M.Mailbox(SID, root=self.tmp, now=self.clk)

    def test_publish_then_one_taker_only(self):
        nid = self.box.publish("【系统·呼吸兜底】到线了")
        self.assertTrue(self.box.has_pending())
        self.assertTrue(self.box.claim(nid, "tmux"))
        self.assertFalse(self.box.claim(nid, "tmux"))                       # 第二次领不到
        self.assertEqual(self.box.take_for_hook("tool", lambda t: False), [])   # 钩子也领不到
        self.assertEqual(self.box.state_of(nid), "taken_tmux")

    def test_hook_takes_then_engine_sees_it(self):
        nid = self.box.publish("甲")
        self.assertEqual(self.box.take_for_hook("tool", lambda t: False), ["甲"])
        self.assertFalse(self.box.claim(nid, "tmux"))
        self.assertEqual(self.box.state_of(nid), "taken_hook")
        self.assertEqual(self.box.take_for_hook("tool", lambda t: False), [])   # 不会带第二回

    def test_order_is_first_in_first_out(self):
        for x in ("一", "二", "三"):
            self.box.publish(x)
        self.assertEqual(self.box.take_for_hook("stop", lambda t: False), ["一", "二", "三"])

    def test_expired_not_delivered_and_kept(self):
        nid = self.box.publish("过期的", ttl_s=60)
        self.clk.t += 61
        self.assertEqual(self.box.take_for_hook("tool", lambda t: False), [])
        self.assertEqual(self.box.state_of(nid), "expired")

    def test_silent_since_withdrawn_when_she_spoke(self):
        nid = self.box.publish("她15分钟没说话", silent_since=500.0)
        self.assertEqual(self.box.take_for_hook("prompt", lambda t: t == 500.0), [])
        self.assertEqual(self.box.state_of(nid), "withdrawn")
        n2 = self.box.publish("她没说话", silent_since=500.0)
        self.assertEqual(self.box.take_for_hook("tool", lambda t: False), ["她没说话"])
        self.assertEqual(self.box.state_of(n2), "taken_hook")

    def test_spoke_check_error_means_not_spoke(self):
        self.box.publish("甲", silent_since=1.0)

        def boom(t):
            raise RuntimeError("x")
        self.assertEqual(self.box.take_for_hook("tool", boom), ["甲"])

    def test_graft_withdraws_only_stale_ones(self):
        a = self.box.publish("接回前", stale_at_graft=True)
        b = self.box.publish("接回后", stale_at_graft=False)
        self.assertEqual(self.box.withdraw_stale_for_graft(), 1)
        self.assertEqual(self.box.state_of(a), "withdrawn")
        self.assertEqual(self.box.state_of(b), "pending")

    def test_long_note_goes_to_file_with_pointer(self):
        txt = "【呼吸·完成】" + "字" * (M.INLINE_MAX + 10)
        nid = self.box.publish(txt)
        got = self.box.take_for_hook("tool", lambda t: False)
        self.assertEqual(len(got), 1)
        self.assertLess(len(got[0]), 300)
        self.assertTrue(got[0].startswith("【呼吸·完成】"))
        path = os.path.join(self.box.dir, "long", nid + ".txt")
        self.assertIn(path, got[0])
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), txt)

    def test_char_cap_leaves_rest_for_next_hook(self):
        self.box.publish("甲" * 50)
        self.box.publish("乙" * 50)
        self.assertEqual(self.box.take_for_hook("tool", lambda t: False, max_chars=60), ["甲" * 50])
        self.assertEqual(self.box.take_for_hook("tool", lambda t: False, max_chars=60), ["乙" * 50])

    def test_first_note_over_cap_still_delivered(self):
        self.box.publish("甲" * 100)
        self.assertEqual(len(self.box.take_for_hook("tool", lambda t: False, max_chars=10)), 1)

    def test_nothing_is_ever_deleted(self):
        ids = [self.box.publish(f"n{i}", ttl_s=(1 if i == 0 else 999)) for i in range(5)]
        self.clk.t += 5
        self.box.claim(ids[1], "tmux")
        self.box.withdraw(ids[2], "x")
        self.box.take_for_hook("tool", lambda t: False)
        self.assertEqual(count_files(self.box), 5)          # 5 张都还在, 只是躺在不同目录

    def test_half_written_file_is_not_read(self):
        self.box.publish("好的")
        with open(os.path.join(self.box.dir, "pending", ".x.json.tmp"), "w") as f:
            f.write("{半张")
        self.assertEqual(self.box.take_for_hook("tool", lambda t: False), ["好的"])

    def test_broken_json_is_set_aside(self):
        self.box.publish("好的")
        with open(os.path.join(self.box.dir, "pending", "00000000000000000001-bad.json"), "w") as f:
            f.write("{坏")
        self.assertEqual(self.box.take_for_hook("tool", lambda t: False), ["好的"])
        self.assertTrue(os.path.exists(os.path.join(self.box.dir, "withdrawn", "00000000000000000001-bad.json")))


class OutboxWithMail(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir=os.environ.get("TMPDIR") or None)
        self.clk = Clock(time.time())
        self.mail = M.Mailbox(SID, root=self.tmp, now=self.clk)
        self.window_free = {"v": False}
        self.said, self.logs, self.ev = [], [], []

        def say(t):
            if not self.window_free["v"]:
                return False
            self.said.append(t)
            return True
        self.box = A.Outbox(say=say, now=self.clk, log=self.logs.append, mail=self.mail)

    def tick(self, dt=61):
        self.clk.t += dt
        self.box.flush()

    def test_busy_window_first_failure_publishes(self):
        self.box.put("兜底纸条", on_sent=lambda: self.ev.append("sent"), on_drop=lambda: self.ev.append("drop"))
        self.box.flush()
        self.assertEqual(self.said, [])
        self.assertTrue(self.mail.has_pending())
        self.assertEqual(self.ev, [])           # 还没算递到

    def test_idle_window_never_touches_mail(self):
        self.window_free["v"] = True
        self.box.put("甲")
        self.box.flush()
        self.assertEqual(self.said, ["甲"])
        self.assertFalse(os.path.exists(self.mail.dir))      # 窗空闲走老路, 队列目录都不建

    def test_then_free_types_once_and_claims(self):
        self.box.put("甲", retry_s=10, tries=60, on_sent=lambda: self.ev.append("sent"))
        self.box.flush()
        self.window_free["v"] = True
        self.tick(11)
        self.assertEqual(self.said, ["甲"])
        self.assertEqual(self.ev, ["sent"])
        self.assertFalse(self.mail.has_pending())             # 钩子不会再带一回
        self.assertEqual(self.mail.take_for_hook("tool", lambda t: False), [])

    def test_exhausted_tries_leave_note_in_queue_not_dropped(self):
        self.box.put("接回纸条", tries=3, retry_s=5, on_sent=lambda: self.ev.append("sent"), on_drop=lambda: self.ev.append("drop"))
        for _ in range(3):
            self.tick(6)
        self.assertEqual(self.box.items, [])
        self.assertEqual(self.ev, ["sent"])                    # 引擎这边按交出去算, 不是放过
        self.assertTrue(any("留在待递队列" in l for l in self.logs))
        self.assertFalse(any("放过" in l for l in self.logs))
        self.assertEqual(self.mail.take_for_hook("tool", lambda t: False), ["接回纸条"])   # 钩子后来能带进去

    def test_hook_took_it_engine_notices_and_holds(self):
        self.box.put("甲", retry_s=10, tries=60, on_sent=lambda: self.ev.append("sent"))
        self.box.flush()
        self.assertEqual(self.mail.take_for_hook("tool", lambda t: False), ["甲"])
        self.window_free["v"] = True
        self.tick(11)
        self.assertEqual(self.said, [])                       # 不重复打字
        self.assertEqual(self.ev, ["sent"])
        self.assertEqual(self.box.items, [])
        self.assertTrue(self.box.pending())                   # 窗要开一轮, 几秒内不许接回

    def test_premise_gone_withdraws_queue_entry(self):
        ok = {"v": True}
        self.box.put("她没回", retry_s=10, tries=60, still_valid=lambda: ok["v"], on_drop=lambda: self.ev.append("drop"))
        self.box.flush()
        self.assertTrue(self.mail.has_pending())
        ok["v"] = False
        self.tick(11)
        self.assertFalse(self.mail.has_pending())
        self.assertEqual(self.ev, ["drop"])
        self.assertEqual(self.mail.take_for_hook("tool", lambda t: False), [])

    def test_failed_typing_after_claim_releases_back(self):
        calls = {"n": 0}

        def say(t):
            calls["n"] += 1
            return False
        box = A.Outbox(say=say, now=self.clk, log=self.logs.append, mail=self.mail)
        box.put("甲", retry_s=10, tries=60)
        box.flush()
        self.clk.t += 11
        box.flush()                                            # 领 → 打不进 → 放回
        self.assertEqual(calls["n"], 2)
        self.assertTrue(self.mail.has_pending())
        self.assertEqual(self.mail.take_for_hook("tool", lambda t: False), ["甲"])

    def test_say_raising_after_claim_also_releases(self):
        n = {"i": 0}

        def say(t):
            n["i"] += 1
            if n["i"] > 1:
                raise RuntimeError("tmux 没了")
            return False
        box = A.Outbox(say=say, now=self.clk, log=self.logs.append, mail=self.mail)
        box.put("甲", retry_s=10, tries=60)
        box.flush()
        self.clk.t += 11
        box.flush()
        self.assertTrue(self.mail.has_pending())

    def test_silent_since_and_stale_flags_are_stored(self):
        self.box.put("找人", silent_since=123.0, stale_at_graft=False)
        self.box.flush()
        name = os.listdir(os.path.join(self.mail.dir, "pending"))[0]
        with open(os.path.join(self.mail.dir, "pending", name), encoding="utf-8") as f:
            rec = json.load(f)
        self.assertEqual((rec["silent_since"], rec["stale_at_graft"]), (123.0, False))

    def test_callable_text_rendered_at_publish_time(self):
        self.box.put(lambda: "此刻写的字")
        self.box.flush()
        self.assertEqual(self.mail.take_for_hook("tool", lambda t: False), ["此刻写的字"])

    def test_no_mail_keeps_old_behaviour(self):
        box = A.Outbox(say=lambda t: False, now=self.clk, log=self.logs.append)
        box.put("甲", tries=2, retry_s=5, on_sent=lambda: self.ev.append("sent"), on_drop=lambda: self.ev.append("drop"))
        for _ in range(2):
            self.clk.t += 6
            box.flush()
        self.assertEqual(self.ev, ["drop"])
        self.assertTrue(any("放过" in l for l in self.logs))

    def test_broken_mailbox_falls_back_to_old_path(self):
        class Bad:
            def publish(self, *a, **k):
                raise OSError("盘满了")
        box = A.Outbox(say=lambda t: False, now=self.clk, log=self.logs.append, mail=Bad())
        box.put("甲", tries=2, retry_s=5, on_drop=lambda: self.ev.append("drop"))
        for _ in range(2):
            self.clk.t += 6
            box.flush()
        self.assertEqual(self.ev, ["drop"])
        self.assertTrue(any("待递队列出错" in l for l in self.logs))

    def test_replay_of_the_0116_incident(self):
        """12-21 01:08–01:16: 窗一直忙, 兜底纸条和接回纸条都递不进、60 次后放过. 现在: 两张都留在队里, 下一个工具之后的钩子按先后带进去."""
        self.box.put("【系统·呼吸兜底】用量到了 900733", tries=3, retry_s=60)
        self.box.put("【呼吸·接回】新的一卷写好了", tries=60, retry_s=5)
        for _ in range(70):
            self.tick(6)
        self.assertEqual(self.said, [])
        got = self.mail.take_for_hook("tool", lambda t: False)
        self.assertEqual(got, ["【系统·呼吸兜底】用量到了 900733", "【呼吸·接回】新的一卷写好了"])


# ───────────────────────── 钩子进程 ─────────────────────────
@unittest.skipUnless(shutil.which("tmux"), "needs tmux binary")
class HookDelivery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir=os.environ.get("TMPDIR") or None)
        self.home = os.path.join(self.tmp, "vb")
        os.makedirs(self.home)
        self.cc = os.path.join(self.tmp, "cc")
        os.makedirs(self.cc)
        self.tr = os.path.join(self.tmp, "s.jsonl")
        with open(self.tr, "w") as f:
            f.write("{}\n")
        self.env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE", "VOLUME_BREATH_CONFIG")}
        self.env.update(VOLUME_BREATH_HOME=self.home, CLAUDE_CONFIG_DIR=self.cc, TMUX="/tmp/x,1,0", TMUX_PANE="%1")
        self.old = {k: os.environ.get(k) for k in ("VOLUME_BREATH_HOME", "CLAUDE_CONFIG_DIR")}
        os.environ["VOLUME_BREATH_HOME"], os.environ["CLAUDE_CONFIG_DIR"] = self.home, self.cc
        self.box = M.Mailbox(SID)                      # 走环境变量指到的临时状态目录

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def config(self, **kw):
        p = os.path.join(self.tmp, "cfg.json")
        with open(p, "w") as f:
            json.dump(kw, f)
        self.env["VOLUME_BREATH_CONFIG"] = p

    def run_hook(self, kind, **extra):
        d = {"session_id": SID, "transcript_path": self.tr, "cwd": self.tmp}
        d.update(extra)
        r = subprocess.run([sys.executable, HOOK, kind], input=json.dumps(d), capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else {}

    def test_post_tool_use_carries_note_as_additional_context(self):
        nid = self.box.publish("【系统·呼吸兜底】用量到了 900733，先说一声再放行")
        o = self.run_hook("tool", tool_name="Bash")
        h = o["hookSpecificOutput"]
        self.assertEqual(h["hookEventName"], "PostToolUse")
        self.assertIn("【系统·呼吸兜底】用量到了 900733", h["additionalContext"])
        self.assertIn("【呼吸·补递】", o["systemMessage"])          # 她屏上也看得见
        self.assertEqual(self.box.state_of(nid), "taken_hook")
        self.assertEqual(self.run_hook("tool", tool_name="Bash"), {})    # 只带一回

    def test_nothing_pending_means_no_output(self):
        for kind in ("tool", "stop", "prompt"):
            self.assertEqual(self.run_hook(kind, prompt="早"), {}, kind)

    def test_prompt_event_carries_note_with_her_message(self):
        self.box.publish("【呼吸·接回】卷 44 写好了")
        o = self.run_hook("prompt", prompt="在吗")
        self.assertEqual(o["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertIn("卷 44", o["hookSpecificOutput"]["additionalContext"])

    def test_her_message_withdraws_note_whose_premise_was_her_silence(self):
        nid = self.box.publish("【系统·呼吸】她 15 分钟没说话了", silent_since=time.time() - 900)
        o = self.run_hook("prompt", prompt="我回来了")
        self.assertNotIn("hookSpecificOutput", o)
        self.assertEqual(self.box.state_of(nid), "withdrawn")

    def test_program_note_typed_in_is_not_her_speaking(self):
        nid = self.box.publish("【系统·呼吸】她 15 分钟没说话了", silent_since=time.time() - 900)
        o = self.run_hook("prompt", prompt="【系统·核账兵交回】查完了")
        self.assertIn("她 15 分钟没说话了", o["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.box.state_of(nid), "taken_hook")

    def test_transcript_tail_tells_whether_she_spoke(self):
        since = time.time() - 600
        ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(since + 60))
        with open(self.tr, "a") as f:
            f.write(json.dumps({"type": "user", "uuid": "u1", "timestamp": ts, "message": {"role": "user", "content": "我在"}}) + "\n")
        nid = self.box.publish("她没说话", silent_since=since)
        o = self.run_hook("tool")
        self.assertEqual(o, {})
        self.assertEqual(self.box.state_of(nid), "withdrawn")

    def test_stop_context_mode_default(self):
        self.box.publish("【系统·呼吸兜底】甲")
        o = self.run_hook("stop", stop_hook_active=False)
        self.assertEqual(o["hookSpecificOutput"]["hookEventName"], "Stop")
        self.assertIn("甲", o["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("decision", o)

    def test_stop_block_mode_for_old_cc(self):
        self.config(note_hook_stop="block")
        self.box.publish("【系统·呼吸兜底】甲")
        o = self.run_hook("stop")
        self.assertEqual(o["decision"], "block")
        self.assertIn("甲", o["reason"])

    def test_stop_off_leaves_note_for_tool_and_prompt(self):
        self.config(note_hook_stop="off")
        nid = self.box.publish("【系统·呼吸兜底】甲")
        self.assertEqual(self.run_hook("stop"), {})
        self.assertEqual(self.box.state_of(nid), "pending")
        self.assertIn("hookSpecificOutput", self.run_hook("tool"))

    def test_switch_off_means_old_behaviour(self):
        self.config(note_via_hook=False)
        nid = self.box.publish("【系统·呼吸兜底】甲")
        for kind in ("tool", "stop", "prompt"):
            self.assertEqual(self.run_hook(kind, prompt="早"), {}, kind)
        self.assertEqual(self.box.state_of(nid), "pending")

    def test_not_delivered_while_engine_is_grafting(self):
        import engine
        engine.write_state(SID, phase="grafting", pid=os.getpid())
        nid = self.box.publish("【系统·呼吸】甲")
        self.assertEqual(self.run_hook("tool"), {})
        self.assertEqual(self.box.state_of(nid), "pending")
        engine.write_state(SID, phase="done")
        self.assertIn("hookSpecificOutput", self.run_hook("tool"))

    def test_output_is_one_json_when_other_messages_also_pending(self):
        import vb_audit
        vb_audit.push_human(SID, "【呼吸·核账】已起兵查漏")
        self.box.publish("【系统·呼吸】甲")
        r = subprocess.run([sys.executable, HOOK, "tool"], input=json.dumps({"session_id": SID, "transcript_path": self.tr, "cwd": self.tmp}),
                           capture_output=True, text=True, env=self.env)
        o = json.loads(r.stdout)                                  # 整个 stdout 必须是一个 JSON
        self.assertIn("【呼吸·核账】", o["systemMessage"])
        self.assertIn("【呼吸·补递】", o["systemMessage"])
        self.assertIn("甲", o["hookSpecificOutput"]["additionalContext"])

    def test_not_in_tmux_does_nothing(self):
        self.box.publish("【系统·呼吸】甲")
        env = {k: v for k, v in self.env.items() if k not in ("TMUX", "TMUX_PANE")}
        r = subprocess.run([sys.executable, HOOK, "tool"], input=json.dumps({"session_id": SID, "transcript_path": self.tr, "cwd": self.tmp}),
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.stdout.strip(), "")

    def test_broken_queue_never_blocks_the_session(self):
        os.makedirs(os.path.join(M.Mailbox(SID).dir, "pending"))
        with open(os.path.join(self.box.dir, "pending", "1-x.json"), "w") as f:
            f.write("not json")
        r = subprocess.run([sys.executable, HOOK, "tool"], input=json.dumps({"session_id": SID, "transcript_path": self.tr, "cwd": self.tmp}),
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0)


class Config(unittest.TestCase):
    def test_defaults(self):
        d = cfgmod.DEFAULTS
        self.assertTrue(d["note_via_hook"])
        self.assertEqual(d["note_hook_stop"], "context")
        self.assertEqual(d["note_hook_ttl_s"], 1800)

    def test_hooks_json_already_covers_the_three_events(self):
        with open(os.path.join(ROOT, "hooks", "hooks.json")) as f:
            h = json.load(f)["hooks"]
        for ev in ("PostToolUse", "UserPromptSubmit", "Stop"):
            self.assertIn(ev, h)


if __name__ == "__main__":
    unittest.main()
