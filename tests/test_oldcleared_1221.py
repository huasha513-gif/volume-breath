import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import core  # noqa: E402

KEEP = "\n".join(["## ①对方纠正过的和立的规矩", "- 红线", "## ②答应对方的事、对方交代的活", "- 还没办：B97 装周记", "- 一件对不上的旧事情啊啊", "- 另一件对不上的老事情啊", "## ③按天写发生了什么", "x", "## ④对方的原话", "y", ""])
BOOK = "# 待办\n- B97 把周记装上，等她点头\n"


class OldCleared(unittest.TestCase):
    def test_fallback_collapse(self):
        st = {"swapped": 0, "kept": 0}
        out = core.Run.pointer_filter(None, KEEP, BOOK, st, True)
        self.assertIn("另有 2 件老卷旧事，待办已清，不再摆（原文在原卷）", out)
        self.assertIn("→ 正本 B97", out)
        self.assertNotIn("一件对不上的旧事情", out)
        self.assertEqual((st["swapped"], st["kept"], st["old_cleared"]), (1, 0, 2))

    def test_default_unchanged(self):
        st = {"swapped": 0, "kept": 0}
        out = core.Run.pointer_filter(None, KEEP, BOOK, st)
        self.assertIn("一件对不上的旧事情", out)
        self.assertNotIn("老卷旧事", out)
        self.assertEqual(st["kept"], 2)


if __name__ == "__main__":
    unittest.main()
