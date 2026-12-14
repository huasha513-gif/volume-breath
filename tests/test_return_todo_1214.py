#!/usr/bin/env python3
"""0.2.18(未发版): 列待办时标"回来就办" / 接回那张叫窗翻待办、办完、再说一遍, 不许只说"回来了"就停."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import vb_notes as N  # noqa: E402

KW = dict(vol=3, chars=1000, head_text="h", active="2 卷", archived="", old="一字没动", gap="", audit="也交回了", summary="s", path="/p", why="x")


class ReturnTodo(unittest.TestCase):
    def test_step3_notes_ask_to_mark_come_back_and_do(self):
        for k in ("audit_back", "audit_fail", "memo_ready"):
            self.assertIn("“回来就办”的标出来", N.render(k, None, **KW), k)

    def test_done_note_keeps_old_points_and_adds_followup(self):
        t = N.render("done", None, **KW)
        for must in ("我回来了。", "留了从「h」起的原话", "这回新写的是卷 3", "再看一眼开头那份回忆是不是你自己的",
                     "翻呼吸前跟对方对过的那份待办", "回来就办", "当场去办或派出去", "按那张单子原编号再说一遍", "办了/派出去了/在等谁、等什么", "不换说法不合并", "不许只说“回来了”就停"):
            self.assertIn(must, t)
        self.assertEqual(N.problems("done", t, N.load_limits()), [])

    def test_done_note_goes_through_long_note_file(self):
        import core
        self.assertFalse(core.direct_ok(N.render("done", None, **KW), 200))


if __name__ == "__main__":
    unittest.main()
