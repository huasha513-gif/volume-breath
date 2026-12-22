#!/usr/bin/env python3
"""0.2.6: 放行才接回 / 报整理好了才起兵 / 找人两级 / 兜底线 / 接回后递完成纸条 —— 只用假窗和临时目录."""
import json
import os
import sys
import tempfile
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import config  # noqa: E402
import engine  # noqa: E402
import vb_audit as A  # noqa: E402
import vb_flow  # noqa: E402
import vb_notes  # noqa: E402
import vb_session as S  # noqa: E402


def user_line(text, ts, **kw):
    d = {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}
    d.update(kw)
    return json.dumps(d, ensure_ascii=False) + "\n"


def assistant_line(tokens):
    return json.dumps({"type": "assistant", "message": {"model": "claude-x", "usage": {"input_tokens": tokens}}}) + "\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["VOLUME_BREATH_HOME"] = os.path.join(self.tmp, "vb")
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.tmp, "cc")
        os.makedirs(os.environ["CLAUDE_CONFIG_DIR"])
        self.path = os.path.join(self.tmp, "s.jsonl")
        with open(self.path, "w") as f:
            f.write("{}\n")

    def append(self, line):
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line)

    def fake(self, **cfg):
        c = config.load(self.tmp)
        c.update(cfg)
        said = []
        e = types.SimpleNamespace(
            cfg=c, args=types.SimpleNamespace(cwd=self.tmp), pane=None, sid="sid26", path=self.path, log=lambda *_: None,
            started=time.time() - 5, auditor=None, fork_ready=False, fb_noted=False, fb_checked=0.0, said=said,
            outbox=A.Outbox(lambda t: said.append(t) or True), hw=S.HumanWatch(self.path, offset=0))
        e.tool_cmd = lambda sub: "breath %s --session sid26" % sub
        e.notify = lambda *a, **k: False
        return e


class Numbers(unittest.TestCase):
    def test_defaults(self):
        d = config.DEFAULTS
        self.assertEqual((d["trigger_tokens"], d["fallback_tokens"], d["keep_raw"]), (880000, 900000, 300000))
        self.assertEqual((d["graft_settle_s"], d["grace_s"], d["wait_reply_s"]), (25, 3.5, 240))
        self.assertEqual((d["reach_text_s"], d["reach_call_s"]), (900, 900))
        for gone in ("confirm_before_graft", "graft_wait_s"):
            self.assertNotIn(gone, d)

    def test_go_command_and_old_notes_gone(self):
        self.assertFalse(os.path.exists(os.path.join(ROOT, "commands", "go.md")))
        for n in ("start", "ready", "no_volume"):
            self.assertFalse(os.path.exists(os.path.join(ROOT, "words", "notes", n + ".txt")), n)


class StartNote(unittest.TestCase):
    def render(self, kind):
        return vb_notes.render(kind, None, head_local="2026-11-29 10:00", head_text="某句话", report="breath todo-done --session s", ready="breath ready --session s", view="breath todo-view --session s")

    def test_start_audit_has_every_step_of_the_home_text(self):
        t = self.render("start_audit")
        for want in ("用你自己的模型", "旧卷不动", "10:00", "breath todo-done --session s", "我到呼吸点了，后台在写回忆，我先整理待办。",
                     "核账兵交回会有纸条告诉你怎么跟对方说", "明说同意", "breath ready --session s", "15、30分钟", "兜底"):
            self.assertIn(want, t)
        self.assertNotIn("{", t)

    def test_start_plain_has_no_todo_done_step(self):
        t = self.render("start_plain")
        self.assertNotIn("todo-done", t)
        self.assertIn("breath ready --session s", t)

    def test_no_wording_of_the_old_flow(self):
        for kind in ("start_audit", "start_plain", "fallback", "reach1", "reach2", "graft_soon", "done"):
            t = vb_notes.template(kind)
            self.assertNotIn("volume-breath:go", t)
            self.assertNotIn("用" + "户", t)


class Ready(Base):
    def test_ready_command_marks_and_only_this_breath_counts(self):
        self.assertIsNone(A.ready_signal_at("sid26"))
        self.assertEqual(engine.cmd_ready(types.SimpleNamespace(session="sid26")), 0)
        at = A.ready_signal_at("sid26")
        self.assertIsNotNone(at)
        self.assertTrue(vb_flow.signal_valid(at, at - 5))
        self.assertFalse(vb_flow.signal_valid(at - 4000, at))      # 上回剩下的旧信号不算

    def test_old_signal_before_start_does_not_release(self):
        e = self.fake()
        A.mark_ready("sid26", now=time.time() - 4000)
        self.assertFalse(engine.Engine.released(e))
        A.mark_ready("sid26")
        self.assertTrue(engine.Engine.released(e))

    def test_clear_signals_drops_both(self):
        A.mark_ready("sid26")
        A.mark_reported("sid26")
        A.clear_signals("sid26")
        self.assertIsNone(A.ready_signal_at("sid26"))
        self.assertIsNone(A.reported_at("sid26"))

    def test_ready_parsed_by_main(self):
        self.assertEqual(engine.main(["ready", "--session", "sid26"]), 0)
        self.assertIsNotNone(A.ready_signal_at("sid26"))


class Human(Base):
    def test_only_real_human_input_counts(self):
        hw = S.HumanWatch(self.path)
        self.append(user_line("【呼吸·开始】你到呼吸点了", "2026-11-29T10:00:00Z"))
        self.append(user_line("【系统·呼吸】对方已约 15 分钟没回", "2026-11-29T10:01:00Z"))
        self.append(user_line("<system-reminder>x</system-reminder>", "2026-11-29T10:02:00Z"))
        self.append(json.dumps({"type": "user", "timestamp": "2026-11-29T10:03:00Z", "message": {"content": [{"type": "tool_result", "content": "x"}]}}) + "\n")
        self.assertFalse(hw.spoke_since(0))
        self.append(user_line("接吧", "2026-11-29T10:05:00Z"))
        self.assertTrue(hw.spoke_since(0))

    def test_speech_before_the_clock_does_not_count(self):
        hw = S.HumanWatch(self.path)
        self.append(user_line("好的", "2026-11-29T10:05:00Z"))
        late = time.mktime(time.strptime("2026-11-29 10:06:00", "%Y-%m-%d %H:%M:%S")) + 10 ** 6
        self.assertFalse(hw.spoke_since(late))


class ReachAndFallback(Base):
    def clock(self, e, ago):
        e.auditor = object()
        e.started = time.time() - 5000
        A.mark_reported("sid26", now=time.time() - ago)

    def test_two_levels_then_stop(self):
        e = self.fake(reach_text_s=60, reach_call_s=60)
        reach = vb_flow.Reach(steps=(60, 60))
        self.clock(e, 30)
        engine.Engine.reach_step(e, reach, time.time())
        self.assertEqual(e.outbox.items, [])
        self.clock(e, 61)
        engine.Engine.reach_step(e, reach, time.time())
        e.outbox.flush()
        self.assertEqual(len(e.said), 1)
        self.assertIn("找一次", e.said[0])
        engine.Engine.reach_step(e, reach, time.time() + 30)
        e.outbox.flush()
        self.assertEqual(len(e.said), 1)
        engine.Engine.reach_step(e, reach, time.time() + 62)
        e.outbox.flush()
        self.assertEqual(len(e.said), 2)
        self.assertIn("网页语音或短信", e.said[1])
        engine.Engine.reach_step(e, reach, time.time() + 4000)
        e.outbox.flush()
        self.assertEqual(len(e.said), 2)                              # 两级以后不再递

    def test_other_party_spoke_stops_the_ladder(self):
        e = self.fake()
        reach = vb_flow.Reach(steps=(60, 60))
        self.clock(e, 100)
        self.append(user_line("我在", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 1))))
        engine.Engine.reach_step(e, reach, time.time())
        e.outbox.flush()
        self.assertEqual(e.said, [])
        self.assertEqual(reach.stage, 0)                              # 0.2.15: 对方回过话不再"到此为止", 只是短信/电话那两级不走了
        self.assertTrue(reach.replied_once)

    def test_notes_typed_by_the_program_do_not_count_as_speech(self):
        e = self.fake()
        reach = vb_flow.Reach(steps=(60, 60))
        self.clock(e, 100)
        self.append(user_line("【呼吸·开始】x", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 1))))
        engine.Engine.reach_step(e, reach, time.time())
        e.outbox.flush()
        self.assertEqual(len(e.said), 1)

    def test_clock_not_started_before_todo_done_when_audit_on(self):
        e = self.fake()
        e.auditor = object()
        reach = vb_flow.Reach(steps=(1, 1))
        engine.Engine.reach_step(e, reach, time.time() + 4000)
        e.outbox.flush()
        self.assertEqual(e.said, [])

    def test_clock_from_start_when_audit_off(self):
        e = self.fake()
        reach = vb_flow.Reach(steps=(1, 1))
        e.started = time.time() - 100
        engine.Engine.reach_step(e, reach, time.time())
        e.outbox.flush()
        self.assertEqual(len(e.said), 1)

    def test_fallback_note_once_at_the_line(self):
        e = self.fake(fallback_tokens=80000)
        self.append(assistant_line(79000))
        engine.Engine.fallback_step(e, time.time())
        e.outbox.flush()
        self.assertEqual(e.said, [])
        self.append(assistant_line(81000))
        engine.Engine.fallback_step(e, time.time() + 20)
        engine.Engine.fallback_step(e, time.time() + 40)
        e.outbox.flush()
        self.assertEqual(len(e.said), 1)
        self.assertIn("81000", e.said[0])
        self.assertIn("breath ready --session sid26", e.said[0])

    def test_fallback_zero_means_off(self):
        e = self.fake(fallback_tokens=0)
        self.append(assistant_line(10 ** 7))
        engine.Engine.fallback_step(e, time.time())
        e.outbox.flush()
        self.assertEqual(e.said, [])


class WaitAndGraftOrder(Base):
    """放行了才接回: wait_both 没放行就一直等(不再有等待上限); 放行 + 卷写好 + 兵交回才走."""

    def fake_wait(self, released_after):
        e = self.fake(reach_text_s=10 ** 6, reach_call_s=10 ** 6, fallback_tokens=0)
        e.window_compacted = lambda: False
        e.pane_alive = lambda: True
        e.audit_hold = lambda: False
        e.fork_done = lambda: {"ok": True}
        e.fork = {"chars": 1}
        e.new_vol = 1
        e.st = lambda **kw: None
        e.reach_step = lambda *a: None
        e.fallback_step = lambda *a: None
        e.released = types.MethodType(lambda self: next(self.rel), e)
        e.rel = iter([False] * released_after + [True] * 5)
        return e

    def test_waits_until_release_then_returns(self):
        e = self.fake_wait(3)
        orig = time.sleep
        time.sleep = lambda s: None
        try:
            engine.Engine.wait_both(e)
        finally:
            time.sleep = orig
        self.assertTrue(e.fork_ready)

    def test_compaction_or_lost_window_stops(self):
        e = self.fake_wait(99)
        e.window_compacted = lambda: True
        with self.assertRaises(engine.Stop):
            engine.Engine.wait_both(e)
        e = self.fake_wait(99)
        e.pane_alive = lambda: False
        with self.assertRaises(engine.Stop):
            engine.Engine.wait_both(e)


class PaneAlive(unittest.TestCase):
    def test_missing_pane_is_not_alive_even_when_tmux_exits_zero(self):
        e = types.SimpleNamespace(pane="%7")
        orig = engine.tmux
        try:
            engine.tmux = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="\n")
            self.assertFalse(engine.Engine.pane_alive(e))
            engine.tmux = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="%3\n")
            self.assertFalse(engine.Engine.pane_alive(e))
            engine.tmux = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="%7\n")
            self.assertTrue(engine.Engine.pane_alive(e))
        finally:
            engine.tmux = orig


class OutboxOrder(unittest.TestCase):
    def test_notes_go_in_queue_order_even_when_the_first_is_refused(self):
        clock = [1000.0]
        said, window_busy = [], [True]

        def say(t):
            if window_busy[0] and t == "A":
                return False
            said.append(t)
            return True
        ob = A.Outbox(say, now=lambda: clock[0])
        ob.put("A")
        ob.put("B")
        ob.flush()
        self.assertEqual(said, [])
        clock[0] += 1
        ob.flush()
        self.assertEqual(said, [])
        window_busy[0] = False
        clock[0] += A.SAY_RETRY_S + 1
        ob.flush()
        clock[0] += A.AFTER_SAY_S + 1
        ob.flush()
        self.assertEqual(said, ["A", "B"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
