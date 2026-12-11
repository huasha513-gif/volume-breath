#!/usr/bin/env python3
"""0.2.14: 撞墙判定收紧 —— 只认屏最底部状态区里 CC 原样那一行, 并且会话文件已安静; 正文/读源码时带这几个字不算. 只用假屏和临时文件."""
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import engine  # noqa: E402

FOOTER = "\n────────\n❯ \n────────\n  ⏵⏵ bypass permissions on (shift+tab to cycle)\n"
WALL_281 = "● 好的\n\n  ⎿  Context limit reached · /compact or /clear to continue" + FOOTER + "  100% context used\n"
WALL_332 = "● 好的\n\n  ⎿  Context limit reached · 0% remaining" + FOOTER
SOURCE_CAT = ('● Read(lib/config.py)\n  ⎿  13    "force_tokens": None,  # 强制线: 窗里出现 "Context limit reached", 直接接回\n'
              '     14    "x": 1\n\n● 这段说的是撞墙判定。' + FOOTER)
PROSE = "● 屏上出现 Context limit reached · /compact or /clear to continue 才算撞墙, 我先看看。" + FOOTER
QUOTED_BURIED = ("  ⎿  Context limit reached · /compact or /clear to continue\n" + "\n".join(f"line {i}" for i in range(40)) + FOOTER)


class ScreenText(unittest.TestCase):
    def test_real_wall_both_versions(self):
        self.assertTrue(engine.screen_shows_wall(WALL_281))
        self.assertTrue(engine.screen_shows_wall(WALL_332))

    def test_mentions_do_not_count(self):
        self.assertFalse(engine.screen_shows_wall(SOURCE_CAT))
        self.assertFalse(engine.screen_shows_wall(PROSE))
        self.assertFalse(engine.screen_shows_wall(QUOTED_BURIED))      # 老提示早滚到上面去了
        self.assertFalse(engine.screen_shows_wall(""))
        self.assertFalse(engine.screen_shows_wall(None))


class PaneHit(unittest.TestCase):
    def run_pane(self, text, age):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "s.jsonl")
        open(path, "w").write("{}\n")
        os.utime(path, (time.time() - age, time.time() - age))
        e = types.SimpleNamespace(pane="%9", path=path)
        with mock.patch.object(engine, "tmux", lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=text)):
            return engine.Engine.pane_hit_wall(e)

    def test_wall_and_quiet(self):
        self.assertTrue(self.run_pane(WALL_281, 120))
        self.assertTrue(self.run_pane(WALL_332, 120))

    def test_wall_but_session_still_writing(self):
        self.assertFalse(self.run_pane(WALL_281, 2))

    def test_reading_source_quiet_or_not(self):
        self.assertFalse(self.run_pane(SOURCE_CAT, 120))
        self.assertFalse(self.run_pane(SOURCE_CAT, 2))
        self.assertFalse(self.run_pane(PROSE, 120))


if __name__ == "__main__":
    unittest.main()
