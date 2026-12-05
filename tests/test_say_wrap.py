#!/usr/bin/env python3
"""窄窗(80x24)长纸条在输入框里折行: 屏幕上只看得到最后几行. 假 tmux 屏幕夹具, 不起 tmux、不调模型.
跑法: python3 tests/test_say_wrap.py"""
import argparse
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import core  # noqa: E402
import engine  # noqa: E402

WIDTH = 78
SHOW = 4          # 屏幕上输入框只看得到最后几行


class FakePane:
    """输入框里的字按 WIDTH 折行; 屏幕上只露出最后 SHOW 行; C-u 只删光标所在(最后)一行."""
    def __init__(self, initial=""):
        self.buf = initial
        self.keys = []
        self.enters = 0

    def lines(self):
        return [self.buf[i:i + WIDTH] for i in range(0, len(self.buf), WIDTH)] or [""]

    def screen(self):
        ls = self.lines()[-SHOW:]
        bar = "─" * 78
        out = ["some output", bar, "❯ " + ls[0]] + ["  " + l for l in ls[1:]] + [bar, "  auto mode on"]
        return "\n".join(out) + "\n"

    def tmux(self, *a, **k):
        if a[0] == "capture-pane":
            return types.SimpleNamespace(stdout=self.screen())
        if a[0] == "send-keys":
            key = a[-1]
            self.keys.append(key)
            if "-l" in a:
                self.buf += key
            elif key == "C-u":
                ls = self.lines()
                self.buf = "".join(ls[:-1])
            elif key == "Enter":
                self.enters += 1
        return types.SimpleNamespace(stdout="")


class SayWrap(unittest.TestCase):
    def setUp(self):
        self.real = (core.tmux, engine.tmux, engine.time.sleep, core.time.sleep)
        engine.time.sleep = lambda s: None
        self.tmp = tempfile.TemporaryDirectory()          # 0.2.10 R1: 长纸条全文写进状态目录, 测试里指到临时目录
        self.old_home = os.environ.get("VOLUME_BREATH_HOME")
        os.environ["VOLUME_BREATH_HOME"] = self.tmp.name

    def tearDown(self):
        core.tmux, engine.tmux, engine.time.sleep, core.time.sleep = self.real
        if self.old_home is None:
            os.environ.pop("VOLUME_BREATH_HOME", None)
        else:
            os.environ["VOLUME_BREATH_HOME"] = self.old_home
        self.tmp.cleanup()

    def run_say(self, pane, text):
        core.tmux = engine.tmux = pane.tmux
        r = engine.Engine.__new__(engine.Engine)
        r.pane, r.log = "fake", (lambda m: self.logs.append(m))
        self.logs = []
        return r.say(text)

    def test_long_wrapped_note_goes_in(self):
        pane = FakePane()
        text = "现在整理一下待办。" * 60
        self.assertGreater(len(text), WIDTH * (SHOW + 2))
        self.assertTrue(self.run_say(pane, text))
        self.assertEqual(pane.enters, 1)
        self.assertNotIn("C-u", pane.keys)
        self.assertLessEqual(core.box_lines(pane.buf, 80), core.SAY_SAFE_LINES)   # 0.2.10 R1: 框里打的是一句看得全的指路话, 全文在文件里

    def test_short_note_still_works(self):
        pane = FakePane()
        self.assertTrue(self.run_say(pane, "hello note"))
        self.assertEqual(pane.enters, 1)

    def test_human_draft_blocks_note(self):
        pane = FakePane("我正在打字")
        self.assertFalse(self.run_say(pane, "纸条" * 100))
        self.assertEqual(pane.buf, "我正在打字")
        self.assertEqual(pane.keys, [])
        self.assertEqual(pane.enters, 0)

    def test_clear_draft_wipes_whole_visible_note(self):
        pane = FakePane()
        text = "纸条内容" * 10                     # 两行以内, 整框看得全
        pane.buf = text
        core.tmux = pane.tmux
        core.time.sleep = lambda s: None
        ok, _ = core.clear_draft("fake", text)
        self.assertTrue(ok)
        self.assertEqual(pane.buf, "")

    def test_clear_draft_refuses_when_only_tail_visible(self):
        pane = FakePane()
        text = "纸条内容很长" * 80                 # 0.2.10 R1: 折了很多行、只露尾巴 → 证明不了整框都是它, 不碰
        pane.buf = text
        core.tmux = pane.tmux
        core.time.sleep = lambda s: None
        ok, why = core.clear_draft("fake", text)
        self.assertFalse(ok)
        self.assertIn("不明", why)
        self.assertEqual(pane.buf, text)
        self.assertNotIn("C-u", pane.keys)

    def test_clear_draft_leaves_foreign_text(self):
        pane = FakePane("人打的别的话")
        core.tmux = pane.tmux
        ok, why = core.clear_draft("fake", "纸条内容" * 50)
        self.assertFalse(ok)
        self.assertEqual(pane.buf, "人打的别的话")
        self.assertEqual(pane.keys, [])

    def test_note_not_landing_does_not_enter(self):
        class Dead(FakePane):
            def tmux(self, *a, **k):
                if a[0] == "send-keys" and "-l" in a:
                    return types.SimpleNamespace(stdout="")
                return super().tmux(*a, **k)
        pane = Dead()
        self.assertFalse(self.run_say(pane, "纸条" * 100))
        self.assertEqual(pane.enters, 0)


if __name__ == "__main__":
    unittest.main()
