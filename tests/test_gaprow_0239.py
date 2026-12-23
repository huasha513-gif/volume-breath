"""0.2.39: 接回核出的漏记确定的直接进滚动单表格; todo-view --new / --narrow."""
import argparse
import datetime
import os
import sys
import tempfile
import unittest

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib")
sys.path.insert(0, LIB)

import core as C                 # noqa: E402
import vb_gaprow as G            # noqa: E402
import vb_todoroll as R          # noqa: E402
import vb_todoview as V          # noqa: E402

TODAY = datetime.date(2026, 12, 23)
BOOK = """# 待办本

## 🔁 滚动单

### ② 这一周

| 编号 | 事件 | 头一回记 | 最近动静 | 等谁 | 下一步 | 出处 | 钩子 |
|---|---|---|---|---|---|---|---|
| T-0007 | 修示例轨道 | 头一回记：2026-12-22 | 最近动静：2026-12-22 | 等：没写 | 下一步：买螺丝 | 出处：x | 钩子：原话「轨道掉了」 |

### ⑤ 拿不准

（眼下没有）

# 【附录】
老原文
"""
OPEN = "- 演示网站的横幅图重新画一版：2026-12-20 定的，截至今天还没做，等对方挑。"
DONE = "- 打印机驱动装好了，已完成，下一步没有。"
VAGUE = "- 下一期课程明年开课到时候再一起备。"


def gap(line, **kw):
    return dict({"vol": 3, "k": 1, "line_no": 61, "item": [line]}, **kw)


class Process(unittest.TestCase):
    def test_breath_process_lines_are_not_sure(self):
        g = gap("- 等她放行：开始纸条我回了等放行，截至现在还没来，停在空闲等着。")
        self.assertFalse(G.certain(g, C.ITEM_DONE_RE, C.ITEM_OPEN_RE, C.todo_keys))


class NoneLine(unittest.TestCase):
    def test_nothing_left_line_is_not_sure(self):
        for line in ("- 其他没办完的活：本卷无。", "- 没办完的事：无"):
            self.assertFalse(G.certain(gap(line), C.ITEM_DONE_RE, C.ITEM_OPEN_RE, C.todo_keys))


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.environ["VB_TODO_ROLL_STATE"] = os.path.join(self.d, "st")
        self.book = os.path.join(self.d, "book.md")
        self.put(BOOK)

    def tearDown(self):
        os.environ.pop("VB_TODO_ROLL_STATE", None)

    def put(self, text):
        with open(self.book, "w", encoding="utf-8") as f:
            f.write(text)

    def get(self, p=None):
        with open(p or self.book, encoding="utf-8") as f:
            return f.read()

    def run_(self, gaps, book_section=True, **args):
        case = self

        class Run(C.Run):
            def __init__(self):
                self.args = argparse.Namespace(gap_target="book_section" if book_section else "side_file", **args)
                self.todo_book, self.todo_done = case.book, None
                self.todo_gaps = gaps
                self.result = {}
                self.name = "试验窗"
                self.vols = argparse.Namespace(dir=os.path.join(case.d, "vols"))

            def log(self, *_):
                pass

        r = Run()
        r.todo_gap_write()
        return r


class GapToTable(Base):
    def test_sure_goes_into_table_unsure_stays(self):
        r = self.run_([gap(OPEN), gap(DONE, k=2), gap(VAGUE, k=3), gap(OPEN.replace("横幅图", "封面图"), k=4, **{"from": "archive"})])
        self.assertEqual([t for t, _ in r.gap_rows], ["T-0008"])
        text = self.get()
        ids = [it["id"] for it in V.parse(text, 2026)]
        self.assertEqual(ids, ["T-0007", "T-0008"])
        section = text.split("【呼吸核出漏记")[1]
        self.assertIn("打印机", section)
        self.assertIn("下一期课程", section)
        self.assertNotIn("横幅图", section)
        for ln in BOOK.split("\n"):
            self.assertIn(ln, text.split("\n"))
        self.assertEqual(r.gap_count(), 3)
        note = r.gap_note(True)
        self.assertIn("表已更新", note)
        self.assertIn("\nT-0008 演示网站的横幅图", note)
        self.assertIn("--new", note)
        self.assertIn("3 条", note)

    def test_new_rows_show_only_the_added(self):
        self.run_([gap(OPEN)])
        prev = R.load_state(self.book)["last_view"]
        out = V.render_new(self.get(), TODAY, prev)
        self.assertIn("T-0008", out)
        self.assertNotIn("T-0007", out)

    def test_side_file_keeps_unsure_only(self):
        r = self.run_([gap(OPEN), gap(VAGUE, k=2)], book_section=False)
        side = self.get(r.gap_pending_path())
        self.assertIn("下一期课程", side)
        self.assertNotIn("横幅图", side)

    def test_switch_off_and_no_roll_keep_old_way(self):
        r = self.run_([gap(OPEN)], gap_to_table=False)
        self.assertEqual(r.gap_rows, [])
        self.assertIn("横幅图", self.get().split("【呼吸核出漏记")[1])
        self.put("# 待办本\n- 别的事\n")
        r = self.run_([gap(OPEN)])
        self.assertEqual(r.gap_rows, [])
        self.assertIn("呼吸核出漏记", self.get())

    def test_header_without_hook_column_and_missing_table(self):
        six = BOOK.replace(" 出处 | 钩子 |", " 出处 |").replace("|---|---|---|---|---|---|---|---|", "|---|---|---|---|---|---|---|")
        new, added = G.insert(six, "| T-0100 | 旧事 |", [gap(OPEN)], TODAY)
        self.assertEqual(added[0][0], "T-0101")
        self.assertNotIn("钩子：呼吸", new)
        empty = "# 本\n\n## 滚动单\n\n### ② 这一周\n\n（眼下没有）\n\n# 【附录】\n"
        new, added = G.insert(empty, "", [gap(OPEN)], TODAY)
        self.assertEqual([it["id"] for it in V.parse(new, 2026)], [added[0][0]])
        self.assertLess(new.index(added[0][0]), new.index("【附录】"))


class Narrow(Base):
    def test_narrow_cuts_event_and_indents_note(self):
        long = BOOK.replace("修示例轨道", "修示例轨道" + "很长" * 40)
        out = V.render(long, TODAY, style="narrow")
        head = next(ln for ln in out.split("\n") if ln.startswith("T-0007"))
        self.assertNotIn("|", out)
        self.assertLess(len(head), 60)
        self.assertIn("\n    备注：等：没写；下一步：买螺丝", out)
        self.assertIn("\n    钩子：原话", out)
        self.assertIn("| T-0007 |", V.render(BOOK, TODAY))


if __name__ == "__main__":
    unittest.main()
