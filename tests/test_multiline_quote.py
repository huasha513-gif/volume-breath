#!/usr/bin/env python3
"""0.2.9: ④⑤栏引号跨行(对方原话本身带换行, 写手照原样写成两行)也要能逐字对上; 改了字照旧判红.
样本全是造的(天气、文具), 跟任何人的真话无关.
运行: python3 tests/test_multiline_quote.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import core  # noqa: E402

LINE1 = "今天下午风很大，阳台上那盆薄荷被吹倒了两回，铅笔也滚到柜子底下去了？"
LINE2 = "明天记得买一块新橡皮和两支蓝色水笔"
SAID = LINE1 + "\n" + LINE2


def corpus():
    return core.Corpus([("2026-01-10 20:07", SAID), ("2026-01-11 10:36", "图书馆周三下午闭馆")])


class MultiLine(unittest.TestCase):
    def test_join_keeps_normal_lines(self):
        sec = "- 2026-01-10 20:07 「甲」\n- 2026-01-11 10:00 「乙」\n"
        self.assertEqual(core.join_quote_lines(sec), ["- 2026-01-10 20:07 「甲」", "- 2026-01-11 10:00 「乙」"])

    def test_two_line_quote_passes_l4(self):
        sec = f"- 2026-01-10 20:07 「{LINE1}\n{LINE2}」\n- 2026-01-11 10:36 「图书馆周三下午闭馆」"
        ok, bad = core.check_l4(sec, corpus())
        self.assertEqual(bad, [])
        self.assertEqual(len(ok), 2)

    def test_three_line_and_ascii_quote(self):
        said = "第一行\n第二行\n第三行"
        c = core.Corpus([("2026-01-10 20:07", said)])
        ok, bad = core.check_l4('- 2026-01-10 20:07 "第一行\n第二行\n第三行"', c)
        self.assertEqual((len(ok), bad), (1, []))

    def test_changed_word_still_red(self):
        sec = f"- 2026-01-10 20:07 「{LINE1}\n{LINE2.replace('蓝色', '红色')}」"
        ok, bad = core.check_l4(sec, corpus())
        self.assertEqual(len(bad), 1)

    def test_unclosed_quote_still_red(self):
        sec = "- 2026-01-10 20:07 「今天下午风很大\n- 2026-01-11 10:36 「图书馆周三下午闭馆」"
        ok, bad = core.check_l4(sec, corpus())
        self.assertTrue(bad)

    def test_l5_multiline(self):
        said = "买三本\n不加了"
        c = core.Corpus([("2026-01-10 20:07", said)])
        ok, bad = core.check_l5("- 2026-01-10 20:07 本子数：「买三本\n不加了」", c)
        self.assertEqual((len(ok), bad), (1, []))


if __name__ == "__main__":
    unittest.main()
