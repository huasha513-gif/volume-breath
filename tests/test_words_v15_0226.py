#!/usr/bin/env python3
"""0.2.26 摘要词 v1.5: 只改措辞。程序要认的东西一样没变(版本号认得出、栏目名不在说明里另起一套、来源标和「」的写法没动), 新加的三处在。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import core  # noqa: E402
import vb_notes as N  # noqa: E402

WORDS = os.path.join(ROOT, "words", "summary_words.md")


class WordsV15(unittest.TestCase):
    def setUp(self):
        with open(WORDS, encoding="utf-8") as f:
            self.t = f.read()

    def test_version(self):
        self.assertEqual(N.detect_words_version(WORDS), "v1.5")

    def test_program_facing_parts_untouched(self):
        for must in ("5-a.", "5-b.", "5-c.", "5-d.", "逐字照栏目格式说明抄", "截至[年-月-日 时:分]还没办", "行文里称呼对方就写\"对方\""):
            self.assertIn(must, self.t, must)
        for col in core.COLS:                      # 栏目名只在程序的栏目规矩里, 说明里不另写一套
            self.assertNotIn(col, self.t)
        for tag in core.TAGS:                      # 来源标怎么写也只在栏目规矩里
            self.assertNotIn(tag, self.t)
        self.assertIn("一行一件事", core.COLUMN_RULES)   # 说明里"一行是一整件事"跟栏目规矩是同一个说法, 不打架

    def test_three_fixes_present(self):
        self.assertIn("一行是一整件事，不是一句话", self.t)              # ③栏并成叙事
        self.assertIn("行首照旧标来源", self.t)
        self.assertIn("原文里没出现过的办法、机构、号码", self.t)          # 建议只写原文里有的
        self.assertIn("那天你看见了什么、心里怎么想的、为什么想这么做", self.t)   # 自己补的一条写成那天的事
        self.assertIn("这一栏并完不该比一句一行时更长", self.t)
        self.assertIn("对方有危险时你怎么接住、该找谁的那一条，原样带一遍", self.t)   # 安危那一条不因为改口吻掉出去

    def test_generic_wording_only(self):
        self.assertNotIn("她", self.t)             # 通用版只写"对方", 称呼由配置 human_label 换
        self.assertEqual(self.t.count("\n\n"), 1)   # 开头一段 + 说明一段, 结构没变


if __name__ == "__main__":
    unittest.main()
