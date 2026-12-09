#!/usr/bin/env python3
"""0.2.12: 开始纸条叫窗别整本读待办 / 撞线直接接回后的纸条前面加一句"先自己跟对方说一声" —— 只用假窗."""
import os
import sys
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import engine  # noqa: E402
import vb_notes as N  # noqa: E402


class StartNotes(unittest.TestCase):
    def test_start_notes_say_dont_read_whole_todo_book(self):
        for k in ("start_audit", "start_plain"):
            t = N.render(k, None, head_local="t", head_text="h", ready="r", report="p")
            self.assertIn("别整本读", t, k)
            self.assertIn("最要紧的那几条", t, k)
        self.assertIn("整本给核账兵读", N.render("start_audit", None, head_local="t", head_text="h", ready="r", report="p"))


class ForcedBack(unittest.TestCase):
    def fake(self, forced):
        said = []
        e = types.SimpleNamespace(
            cfg={"wait_reply_s": 0}, path=__file__, pane="%9", sid="s", forced=forced, log=lambda *_: None,
            outbox=types.SimpleNamespace(items=[], put=lambda t, **kw: said.append(t), flush=lambda: None), said=said)
        e.graft_text = lambda kind, **kw: "【呼吸·完成】接回了"
        e.gap_note = lambda *_: ""
        return e

    def run_done(self, e):
        with mock.patch.object(time, "sleep", lambda s: None), mock.patch.object(engine, "idle_clean", lambda p: (True, "")), \
                mock.patch.object(engine.vb_audit, "clear_signals", lambda sid: None):
            engine.Engine.deliver_done(e)

    def test_forced_graft_prepends_line(self):
        e = self.fake("用量 250000 到了强制线 240000")
        self.run_done(e)
        self.assertEqual(len(e.said), 1)
        self.assertTrue(e.said[0].startswith("【系统·呼吸】刚才是撞到线被直接接回来的"))
        self.assertIn("第一句先自己跟对方说一声", e.said[0])
        self.assertTrue(e.said[0].endswith("【呼吸·完成】接回了"))

    def test_normal_graft_has_no_line(self):
        for forced in (None, ""):
            e = self.fake(forced)
            self.run_done(e)
            self.assertEqual(e.said, ["【呼吸·完成】接回了"])

    def test_forced_back_is_one_short_line(self):
        t = N.render("forced_back", None)
        self.assertEqual(N.problems("forced_back", t, N.load_limits()), [])


if __name__ == "__main__":
    unittest.main()
