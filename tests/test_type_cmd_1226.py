"""0.2.54: 打 /resume 时框里夹进了别的字: 清掉重打, 只有框里只剩这一行才返回."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import engine as E  # noqa: E402


class Box:
    def __init__(self, draft="", noise=0):
        self.draft, self.noise, self.keys = draft, noise, []

    def tmux(self, *a):
        self.keys.append(a[-1])
        if a[-1] == "C-u":
            self.draft = ""
        elif "-l" in a:
            self.draft += a[-1].replace(" ", "")
            if self.noise:
                self.noise -= 1
                self.draft += "人敲的字"


class TypeCmd(unittest.TestCase):
    def run_box(self, box):
        old = E.tmux, E.pane_state, E.time.sleep
        E.tmux, E.pane_state, E.time.sleep = box.tmux, lambda _p: {"draft": box.draft}, lambda _s: None
        try:
            run = E.Engine.__new__(E.Engine)
            run.pane, run.log = "%0", lambda _m: None
            run.type_cmd("/resume abc")
        finally:
            E.tmux, E.pane_state, E.time.sleep = old

    def test_clears_existing_draft(self):
        box = Box(draft="打到一半")
        self.run_box(box)
        self.assertEqual(box.draft, "/resumeabc")

    def test_retypes_after_noise(self):
        box = Box(noise=2)
        self.run_box(box)
        self.assertEqual(box.draft, "/resumeabc")

    def test_gives_up_without_enter(self):
        box = Box(noise=3)
        with self.assertRaises(E.Stop):
            self.run_box(box)
        self.assertEqual(box.draft, "")
        self.assertNotIn("Enter", box.keys)


if __name__ == "__main__":
    unittest.main()
