#!/usr/bin/env python3
"""0.2.36 核账兵照"滚动单"干活: 提示词写明补漏只进滚动单表格、先去重、先判成立、过程进附录、交回多报一行; 没滚动单的窗行为不变.
合成数据, 不调模型. 跑法: python3 tests/test_audit_rolling_1222.py"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import vb_audit as A  # noqa: E402

TPL = open(os.path.join(ROOT, "words", "audit_prompt.md"), encoding="utf-8").read()
KW = dict(todo="/b/t.md", done="/b/d.md", session_file="/s", workdir="/w", since_iso=None, name="n", auto=False)


class RollingPrompt(unittest.TestCase):
    def test_section_has_all_rules(self):
        for k in ("滚动单", "| T-0001 |", "不许在待办本顶上或别处加散行", "🔝", "去重", "换了说法", "最近动静", "判还成不成立",
                  "已经办完", "已经答过", "说不要", "拿不准", "过程性", "附录", "挪完结", "去重并了", "判不成立没加", "编号不复用"):
            self.assertIn(k, TPL, k)

    def test_default_text_for_windows_without_rolling_list_unchanged(self):
        for k in ("一条一行：年-月-日 时:分｜原话大意｜到哪｜下一步｜等谁", "原文一字不改挪进完结本", "核账兵交回｜补 2 处｜挪完结 1 条｜拿不准 3 条",
                  "没有滚动单的窗，上面怎么写就怎么做", "没有滚动单的窗不写这一行"):
            self.assertIn(k, TPL, k)

    def test_head_line_still_first_regex_match(self):
        m = A.HEAD_RE.search(TPL)
        self.assertEqual(m.groups(), ("2", "1", "3"))

    def test_build_prompt_has_no_stray_braces(self):
        for gap in (None, "/b/g.md"):
            p = A.build_prompt(TPL, gap=gap, **KW)
            self.assertNotIn("{", p.replace("{}", ""))
            self.assertIn("滚动单", p)


class Summary(unittest.TestCase):
    def test_extra_line_reported(self):
        t = "核账兵交回｜补 2 处｜挪完结 1 条｜拿不准 3 条\n去重并了 2 条｜判不成立没加 4 条\n说明…"
        self.assertEqual(A.summarize(t), "补了 2 处、挪完结 1 条、拿不准 3 条、去重并了 2 条、判不成立没加 4 条")

    def test_no_extra_line_same_as_before(self):
        self.assertEqual(A.summarize("核账兵交回｜补 0 处｜挪完结 0 条｜拿不准 0 条\n没事"), "补了 0 处、挪完结 0 条、拿不准 0 条")
        self.assertIn("没按格式", A.summarize("乱写"))


if __name__ == "__main__":
    unittest.main()
