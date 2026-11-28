#!/usr/bin/env python3
"""窗格输入框判断(pane_state): 真 tmux 窗里抓下来的带样式输入框(tests/fixtures), 2.1.281 和 2.1.332 各三种 ——
灰色提示建议 / 有人真打了字 / 空框. 不起 tmux、不调模型. 跑法: python3 tests/test_pane.py"""
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import core  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")


def state_of(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        raw = f.read()
    real = core.tmux
    core.tmux = lambda *a, **k: types.SimpleNamespace(stdout=raw)
    try:
        return core.pane_state("fake")
    finally:
        core.tmux = real


class PaneDraft(unittest.TestCase):
    def check(self, name, draft):
        s = state_of(name)
        self.assertTrue(s["box"], name)
        self.assertEqual(s["draft"], draft, name)

    def test_v281_ghost_suggestion_is_empty(self):
        self.check("pane_v281_ghost_suggestion.txt", "")

    def test_v281_typed_text_counts(self):
        self.check("pane_v281_typed.txt", "hellotypedtext")

    def test_v281_empty_box(self):
        self.check("pane_v281_empty.txt", "")

    def test_v332_ghost_suggestion_is_empty(self):
        self.check("pane_v332_ghost_suggestion.txt", "")

    def test_v332_ghost_suggestion_without_cursor_cell_is_empty(self):
        self.check("pane_v332_ghost_suggestion_nocursor.txt", "")

    def test_v332_ghost_placeholder_is_empty(self):
        self.check("pane_v332_ghost_placeholder.txt", "")

    def test_v332_typed_text_counts(self):
        self.check("pane_v332_typed.txt", "hellotypedtext")

    def test_v332_empty_box(self):
        self.check("pane_v332_empty.txt", "")

    def test_idle_clean_follows_draft(self):
        real = core.tmux
        try:
            for name, idle in [("pane_v332_ghost_suggestion.txt", True), ("pane_v332_ghost_suggestion_nocursor.txt", True), ("pane_v332_typed.txt", False),
                               ("pane_v281_ghost_suggestion.txt", True), ("pane_v281_typed.txt", False)]:
                with open(os.path.join(FIX, name), encoding="utf-8") as f:
                    raw = f.read()
                core.tmux = lambda *a, _r=raw, **k: types.SimpleNamespace(stdout=_r)
                self.assertEqual(core.idle_clean("fake")[0], idle, name)
        finally:
            core.tmux = real


class VisibleUnit(unittest.TestCase):
    def test_reverse_head_over_dim_rest_dropped(self):
        self.assertEqual(core._visible("\x1b[7m好\x1b[0;2m\x1b[39m，接着\x1b[0m"), "")

    def test_reverse_cursor_after_real_text_kept(self):
        self.assertEqual(core._visible("abc\x1b[7m \x1b[0m"), "abc ")

    def test_real_text_then_dim_tail(self):
        self.assertEqual(core._visible("abc\x1b[2mdef\x1b[0m"), "abc")

    def test_reverse_char_not_followed_by_dim_kept(self):
        self.assertEqual(core._visible("\x1b[7mX\x1b[0mabc"), "Xabc")

    def test_multi_char_reverse_before_dim_kept_as_draft(self):
        self.assertEqual(core._visible("\x1b[7m我打的\x1b[0;2m建议\x1b[0m"), "我打的")

    def test_multi_char_reverse_draft_keeps_window_busy(self):
        self.assertNotEqual(core._visible("\x1b[7mab\x1b[0;2mcd\x1b[0m").strip(), "")


if __name__ == "__main__":
    unittest.main()
