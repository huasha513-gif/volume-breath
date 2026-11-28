import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import core as C


def rec(text):
    return {"human": True, "text": text}


class DialectWalls(unittest.TestCase):
    def test_program_notes_are_not_human_in_plain_dialect(self):
        d = C.Dialect()
        self.assertFalse(d.complete_human(rec("【呼吸·完成】接回去了")))
        self.assertFalse(d.complete_human(rec("【系统·呼吸兜底】对方还没回")))
        self.assertTrue(d.complete_human(rec("今天下雨了")))

    def test_pasted_content_counts_as_human_in_plain_dialect(self):
        d = C.Dialect()
        self.assertTrue(d.complete_human(rec("<pasted_content id=\"x\">一大段</pasted_content>")))
        self.assertFalse(d.complete_human(rec("<command-name>/foo</command-name>")))

    def test_stamped_dialect_unchanged(self):
        d = C.Dialect(stamped=True)
        self.assertTrue(d.complete_human(rec("【呼吸·完成】接回去了")))
        self.assertFalse(d.complete_human(rec("<pasted_content id=\"x\">一大段</pasted_content>")))


if __name__ == "__main__":
    unittest.main()
