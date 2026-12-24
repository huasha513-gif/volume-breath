#!/usr/bin/env python3
"""0.2.44: ⑤栏标签里的数字不再连累整卷. 合成数据."""
import datetime
import os
import sys
import tempfile
import unittest

os.environ["VOLUME_BREATH_HOME"] = tempfile.mkdtemp(prefix="vb_t_l5_")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import core  # noqa: E402


class Label(unittest.TestCase):
    def check(self, line, said="他只有200k，说不了几句话就要压脑袋"):
        corpus = core.Corpus([("2026-11-07 03:20", said)])
        return core.check_l5(line, corpus)[1]

    def test_label_number_ignored_when_quote_has_number(self):
        self.assertEqual(self.check("- 2026-11-07 03:20 4.5的上下文窗口大小：「他只有200k，说不了几句话就要压脑袋」"), [])

    def test_still_locked(self):
        self.assertTrue(self.check("- 2026-11-07 03:20 上限 500：「他只有，说不了几句话」", said="他只有，说不了几句话"))
        self.assertTrue(self.check("- 2026-11-07 03:20 4.5的窗口：「他只有300k」"))
        self.assertTrue(self.check("- 2026-11-07 03:20 4.5的窗口：「他只有200k，说不了几句话就要压脑袋」，其实是 999"))


if __name__ == "__main__":
    unittest.main()
