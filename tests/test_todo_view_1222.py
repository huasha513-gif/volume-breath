#!/usr/bin/env python3
"""0.2.37(未发版) breath todo-view 表格版 + todo-roll 滚法. 临时目录, 合成数据.
表: 编号｜日期｜事件｜备注｜钩子, 最新的在上, 分块 做到一半/①近一周/②近两周逾期/③三周以上/拿不准, 天数按头一回记每回重算.
滚法: 周三周六核②每回 5 件; ②不够从③里提最老的; 月底过③; mark/up 只改一格或整行挪进完结本.
跑法: python3 tests/test_todo_view_1222.py"""
import datetime
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import vb_notes  # noqa: E402
import vb_todoroll as R  # noqa: E402
import vb_todoview as V  # noqa: E402

TODAY = datetime.date(2026, 12, 22)      # 周二


def row(tid, ev, first, hook="她「原话片段在这里」（2026-12-01 10:00）", wait="她", nxt="办", extra=""):
    return f"| {tid} | {ev} | 头一回记：{first} | 最近动静：{first} | 等：{wait} | 下一步：{nxt} | 出处：x{extra} | 钩子：{hook} |"


BOOK = "\n".join([
    "# 待办", "## 〔理账〕", "- 散行不算", "",
    "## 🔁 滚动单（立）", "> 规矩…", "",
    "### 〔对账〕", "- 对账里不带编号的行不排", "",
    "### ① 做到一半 — 1 件",
    row("T-0002", "半件事", "2026-12-01 周二 10:00"), "",
    "### ② 这一周 — 5 件",
    row("T-0020", "第1天(今天)", "2026-12-22 周二 09:00"),
    row("T-0021", "第7天(12-16)", "2026-12-16 周三 08:00"),
    row("T-0022", "第8天(12-15)", "2026-12-15 周二 23:59"),
    row("T-0023", "第14天(12-09)", "2026-12-09 周三"),
    row("T-0024", "第15天(12-08)", "2026-12-08 周二 12:00"), "",
    "### ③ 一到两周 — 1 件",
    row("T-0030", "老事一", "2026-11-01 周日 07:07"), "",
    "### ④ 拿不准是否同一件", "1. **删除线**：甲 vs 乙", "2. 第二条", "",
    "## 📌 常设规矩", "| T-0777 | 滚动单之外的表格行不排 | 等：x | 下一步：y |", "",
    "# 【搁置·两周以上没动】", "> 说明",
    "> - T-0010 搁置事件｜头一回记：2026-10-11 周日 12:12｜最近动静：2026-10-12｜等：46tech/她｜下一步：再等｜出处：z｜钩子：卷45第92行",
    "> - T-0011 没记钩子的老事｜头一回记：2026-10-20 周二｜等：她｜下一步：划",
    "",
])


def book_rows(text):
    return {it["id"]: it for it in V.parse(text, 2026)}


class View(unittest.TestCase):
    def test_columns_and_one_row_per_item(self):
        out = V.render(BOOK, TODAY)
        self.assertIn("| 编号 | 日期 | 事件 | 备注 | 钩子 |", out)
        line = next(ln for ln in out.splitlines() if ln.startswith("| T-0021 "))
        cells = [c.strip() for c in line.strip("|").split("|")]
        self.assertEqual(cells[0], "T-0021")
        self.assertEqual(cells[1], "2026-12-16 周三 08:00")
        self.assertEqual(cells[2], "第7天(12-16)")
        self.assertEqual(cells[3], "等：她；下一步：办")
        self.assertEqual(cells[4], "她「原话片段在这里」（2026-12-01 10:00）")
        self.assertEqual(len(cells), 5)

    def test_weekday_computed_from_date(self):
        it = book_rows(BOOK)["T-0010"]
        self.assertEqual(V.date_cell(it), "2026-10-11 周日 12:12")
        it = book_rows(BOOK)["T-0023"]
        self.assertEqual(V.date_cell(it), "2026-12-09 周三")

    def test_block_boundaries_by_day_count(self):
        g = V.groups(V.parse(BOOK, 2026), TODAY)
        ids = lambda k: [i["id"] for i in g[k]]       # noqa: E731
        self.assertEqual(ids("half"), ["T-0002"])
        self.assertEqual(ids("1"), ["T-0020", "T-0021"])            # 第 1 和第 7 天
        self.assertEqual(ids("2"), ["T-0022", "T-0023"])            # 第 8 和第 14 天
        self.assertEqual(ids("3"), ["T-0024", "T-0030", "T-0011", "T-0010"])   # 第 15 天起, 新的在上
        self.assertEqual(len(g["unsure"]), 2)

    def test_block_titles_carry_date_ranges(self):
        out = V.render(BOOK, TODAY)
        self.assertIn("①近一周（12-16 至 12-22", out)
        self.assertIn("②近两周逾期（12-09 至 12-15", out)
        self.assertIn("③三周以上还有 4 件（不摆，月底一起过）", out)
        self.assertNotIn("【③", out)

    def test_regroup_every_time_by_today(self):
        g = V.groups(V.parse(BOOK, 2026), TODAY + datetime.timedelta(days=7))      # 一周后 12-29: 原来第 1 天的成了第 8 天, 第 7 天的成了第 14 天
        self.assertEqual(sorted(i["id"] for i in g["1"]), [])
        self.assertEqual(sorted(i["id"] for i in g["2"]), ["T-0020", "T-0021"])
        self.assertEqual(sorted(i["id"] for i in g["3"]), ["T-0010", "T-0011", "T-0022", "T-0023", "T-0024", "T-0030"])

    def test_order_half_first_unsure_last_newest_on_top(self):
        out = V.render(BOOK, TODAY)
        self.assertLess(out.index("【做到一半】"), out.index("【①近一周"))
        self.assertLess(out.index("【①近一周"), out.index("【②近两周逾期"))
        self.assertLess(out.index("【②近两周逾期"), out.index("③三周以上还有"))
        self.assertLess(out.index("| T-0020 "), out.index("| T-0021 "))
        for t in ("T-0030", "T-0010", "T-0011", "T-0024", "删除线"):
            self.assertNotIn(t, out)           # ③和拿不准不摆

    def test_missing_hook_says_so(self):
        self.assertIn("（这件还没记钩子）", V.row_md(book_rows(BOOK)["T-0011"]))

    def test_bullet_hook_and_unsure_verbatim(self):
        out = V.render(BOOK, TODAY)
        self.assertTrue(V.row_md(book_rows(BOOK)["T-0010"]).endswith("| 卷45第92行 |"))
        self.assertIn("拿不准是否同一件还有 2 件", out)
        self.assertIn("共 11 件（做到一半 1、①近一周 2、②近两周逾期 2、③三周以上 4、拿不准 2）", out)

    def test_header_counts_and_compare_with_last_time(self):
        out = V.render(BOOK, TODAY)
        self.assertIn("做到一半 1 件｜①近一周 2 件｜②近两周逾期 2 件｜③三周以上 4 件（不摆）｜拿不准 2 件（不摆）。这是头一回出表", out)
        items = V.parse(BOOK, 2026)
        prev = V.snapshot(items, TODAY)
        prev["ids"] = [i for i in prev["ids"] if i != "T-0020"] + ["T-9999", "T-9998"]      # 上回有两件现在没了、现在有一件上回没有
        out = V.render(BOOK, TODAY, prev=prev)
        self.assertIn("清掉 2 件、新加 1 件", out)

    def test_cli_saves_last_view_and_second_run_compares(self):
        d = tempfile.mkdtemp()
        os.environ["VB_TODO_ROLL_STATE"] = os.path.join(d, "st")
        try:
            b = os.path.join(d, "b.md")
            with open(b, "w", encoding="utf-8") as f:
                f.write(BOOK)
            buf = io.StringIO()
            with redirect_stdout(buf):
                V.main(["--book", b, "--today", "2026-12-22"])
            self.assertIn("头一回出表", buf.getvalue())
            with open(b, "w", encoding="utf-8") as f:
                f.write(BOOK.replace("| T-0030 |", "| T-0031 |"))
            buf = io.StringIO()
            with redirect_stdout(buf):
                V.main(["--book", b, "--today", "2026-12-22"])
            self.assertIn("清掉 1 件、新加 1 件", buf.getvalue())
            buf = io.StringIO()
            with redirect_stdout(buf):
                V.main(["--book", b, "--today", "2026-12-22", "--no-save"])
            self.assertIn("清掉 0 件、新加 0 件", buf.getvalue())
        finally:
            os.environ.pop("VB_TODO_ROLL_STATE", None)

    def test_not_picked(self):
        out = V.render(BOOK, TODAY)
        for k in ("T-0777", "散行", "不带编号"):
            self.assertNotIn(k, out)

    def test_loose_bullet_takes_date_from_its_heading(self):
        book = "## 滚动单\n### 〔2026-12-22 周二 09:4x 对账〕\n  - T-0214 小红书新帖要发\n"
        it = V.parse(book, 2026)[0]
        self.assertEqual((it["id"], it["first"], it["time"]), ("T-0214", TODAY, "09:4x"))

    def test_pipe_in_cell_does_not_break_table(self):
        self.assertEqual(V._cell("a|b\nc"), "a｜b c")

    def test_promoted_marker_overrides_days(self):
        lines = BOOK.split("\n")
        i = next(n for n, ln in enumerate(lines) if ln.startswith("| T-0030"))
        lines[i] = R.set_field(lines[i], "提到", "②（2026-12-22）")
        g = V.groups(V.parse("\n".join(lines), 2026), TODAY)
        self.assertIn("T-0030", [x["id"] for x in g["2"]])
        self.assertNotIn("T-0030", [x["id"] for x in g["3"]])

    def test_no_rolling_list_prints_nothing(self):
        self.assertEqual(V.render("# 待办\n- 2026-12-01 10:00｜a｜b｜c｜d\n", TODAY), "")

    def test_cli_with_book_and_without(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "b.md")
            q = os.path.join(d, "n.md")
            open(p, "w", encoding="utf-8").write(BOOK)
            open(q, "w", encoding="utf-8").write("# 没有\n")
            env = dict(os.environ, VB_TODO_ROLL_STATE=os.path.join(d, "st"))
            r = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "breath"), "todo-view", "--book", p, "--today", "2026-12-22"], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0)
            self.assertIn("共 11 件", r.stdout)
            r = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "breath"), "todo-view", "--book", q], capture_output=True, text=True, env=env)
            self.assertIn("没有“滚动单”", r.stdout)
            buf = io.StringIO()
            with redirect_stdout(buf):
                V.main(["--book", os.path.join(d, "不在.md")])
            self.assertIn("没有找到待办本", buf.getvalue())


class Roll(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.book = os.path.join(self.d, "b.md")
        self.done = os.path.join(self.d, "d.md")
        os.environ["VB_TODO_ROLL_STATE"] = os.path.join(self.d, "st")
        self.write(BOOK)
        open(self.done, "w", encoding="utf-8").write("# 完结\n")

    def tearDown(self):
        os.environ.pop("VB_TODO_ROLL_STATE", None)

    def write(self, t):
        open(self.book, "w", encoding="utf-8").write(t)

    def text(self):
        return open(self.book, encoding="utf-8").read()

    def run_roll(self, *a, today="2026-12-23"):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = R.main(["--book", self.book, "--done", self.done, "--today", today, *a])
        return rc, buf.getvalue()

    def test_set_field_table_and_bullet_change_only_one_cell(self):
        r0 = row("T-0001", "事", "2026-12-01 周二")
        r1 = R.set_field(r0, "期限", "2026-12-30")
        self.assertTrue(r1.endswith("| 期限：2026-12-30 |"))
        self.assertEqual(R.set_field(r1, "期限", "2027-01-02").count("期限："), 1)
        self.assertEqual(R.set_field(r1, "钩子", "X").count("钩子："), 1)
        self.assertTrue(R.set_field(r1, "钩子", "X").endswith("| 钩子：X | 期限：2026-12-30 |"))
        b = "> - T-0010 事件｜头一回记：2026-10-11｜等：她"
        self.assertEqual(R.set_field(b, "挂账", "2026-12-22"), b + "｜挂账：2026-12-22")

    def test_weekday_reminder_wed_sat_only_and_until_five_done(self):
        t = R.reminder_text(self.book, BOOK, datetime.date(2026, 12, 23), "SID")      # 周三
        self.assertIn("【滚单提醒·今天周三】", t)
        self.assertIn("todo-roll pick", t)
        self.assertIn("还差 5 件", t)
        self.assertEqual(R.reminder_text(self.book, BOOK, datetime.date(2026, 12, 22), "SID"), "")       # 周二无
        self.assertIn("今天周六", R.reminder_text(self.book, BOOK, datetime.date(2026, 12, 26), "SID"))   # 周六
        st = R.load_state(self.book)
        st["handled"] = {"2026-12-23": 5}
        R.save_state(self.book, st)
        self.assertEqual(R.reminder_text(self.book, BOOK, datetime.date(2026, 12, 23), "SID"), "")

    def test_month_end_reminder_lists_unreviewed_three_block(self):
        t = R.reminder_text(self.book, BOOK, datetime.date(2026, 12, 30), "SID")        # 周三也是月底(12 月末 3 天)
        self.assertIn("【月底整理·今天周三】", t)
        self.assertIn("还有 7 件没过", t)       # 12-30 时第 15 天起的: T-0021 T-0022 T-0023 T-0024 T-0030 T-0010 T-0011
        self.assertEqual(R.reminder_text(self.book, BOOK, datetime.date(2026, 12, 20), "SID"), "")

    def test_view_appends_reminder_only_on_roll_days(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            V.main(["--book", self.book, "--today", "2026-12-23"])
        self.assertIn("【滚单提醒·今天周三】", buf.getvalue())
        buf = io.StringIO()
        with redirect_stdout(buf):
            V.main(["--book", self.book, "--today", "2026-12-22"])
        self.assertNotIn("滚单提醒", buf.getvalue())

    def test_pick_takes_oldest_first_and_does_not_touch_book_when_enough(self):
        lines = BOOK.split("\n")
        extra = [row(f"T-01{n:02d}", f"逾期事{n}", f"2026-12-{9 + n % 6:02d} 周三") for n in range(6)]
        i = next(n for n, ln in enumerate(lines) if ln.startswith("| T-0020"))
        lines[i:i] = extra
        self.write("\n".join(lines))
        before = self.text()
        rc, out = self.run_roll("pick", today="2026-12-22")
        self.assertEqual(rc, 0)
        self.assertEqual(self.text(), before)
        picked = [ln.split("|")[1].strip() for ln in out.splitlines() if ln.startswith("| T-")]
        self.assertEqual(len(picked), 5)
        self.assertEqual(picked, sorted(picked, key=lambda t: (book_rows(before)[t]["first"], t)))

    def test_pick_promotes_oldest_from_three_when_two_has_too_few(self):
        rc, out = self.run_roll("pick", today="2026-12-22")      # ② 只有 T-0022 T-0023 两件
        self.assertEqual(rc, 0)
        self.assertIn("已从③里把最老的 3 件提到②", out)
        g = V.groups(V.parse(self.text(), 2026), TODAY)
        self.assertEqual(sorted(i["id"] for i in g["2"]), sorted(["T-0022", "T-0023", "T-0010", "T-0011", "T-0030"]))
        old = BOOK.split("\n")
        new = self.text().split("\n")
        self.assertEqual(len(old), len(new))
        self.assertEqual(sum(1 for a, b in zip(old, new) if a != b), 3)      # 只有那 3 行多了一格

    def test_park_excludes_for_14_days_and_not_counted(self):
        self.run_roll("pick", today="2026-12-22")           # 把 T-0010 T-0011 T-0030 提到了②(带标记, 过多少天都还在②)
        rc, out = self.run_roll("mark", "--id", "T-0030", "--how", "park", today="2026-12-22")
        self.assertIn("不算处理", out)
        self.assertEqual(R.load_state(self.book).get("handled", {}), {})
        self.assertEqual(book_rows(self.text())["T-0030"]["park"], TODAY)
        items = V.parse(self.text(), 2026)
        self.assertNotIn("T-0030", [i["id"] for i in R.pickable(items, TODAY)])
        self.assertNotIn("T-0030", [i["id"] for i in R.pickable(items, TODAY + datetime.timedelta(days=13))])
        self.assertIn("T-0030", [i["id"] for i in R.pickable(items, TODAY + datetime.timedelta(days=14))])

    def test_due_sets_deadline_and_hides_until_then(self):
        rc, out = self.run_roll("mark", "--id", "T-0023", "--how", "due", "--due", "2026-12-30", today="2026-12-22")
        self.assertEqual(rc, 0)
        it = book_rows(self.text())["T-0023"]
        self.assertEqual(it["due"], datetime.date(2026, 12, 30))
        self.assertNotIn("T-0023", [i["id"] for i in R.pickable(V.parse(self.text(), 2026), TODAY)])
        self.assertIn("期限：2026-12-30", V.render(self.text(), TODAY))
        self.assertEqual(R.load_state(self.book)["handled"]["2026-12-22"], 1)
        self.assertEqual(self.run_roll("mark", "--id", "T-0023", "--how", "due", today="2026-12-22")[0], 1)       # 没带 --due

    def test_void_moves_row_to_done_book_with_why_and_done_moves_too(self):
        self.assertEqual(self.run_roll("mark", "--id", "T-0030", "--how", "void", today="2026-12-22")[0], 1)       # 没说法不行
        before = self.text()
        rc, out = self.run_roll("mark", "--id", "T-0030", "--how", "void", "--why", "她说这件早没用了", today="2026-12-22")
        self.assertEqual(rc, 0)
        self.assertNotIn("T-0030", self.text())
        self.assertEqual(len(self.text().split("\n")), len(before.split("\n")) - 1)
        d = open(self.done, encoding="utf-8").read()
        self.assertIn("| T-0030 | 老事一 |", d)
        self.assertIn("↳ 她 2026-12-22 周二 作废（说法：她说这件早没用了）", d)
        self.run_roll("mark", "--id", "T-0022", "--how", "done", today="2026-12-22")
        d = open(self.done, encoding="utf-8").read()
        self.assertIn("办掉", d)
        self.assertEqual(d.count("## 〔滚单处理 2026-12-22〕"), 1)
        self.assertEqual(R.load_state(self.book)["handled"]["2026-12-22"], 2)

    def test_pick_stops_after_five_handled(self):
        st = {"handled": {"2026-12-22": 5}}
        R.save_state(self.book, st)
        rc, out = self.run_roll("pick", today="2026-12-22")
        self.assertIn("够 5 件了", out)

    def many_two(self, n=8):
        lines = BOOK.split("\n")
        extra = [row(f"T-01{k:02d}", f"逾期事{k}", f"2026-12-{9 + k % 6:02d} 周三") for k in range(n)]
        extra += [row(f"T-02{k:02d}", f"老事{k}", f"2026-10-{10 + k:02d} 周三") for k in range(3)]
        i = next(k for k, ln in enumerate(lines) if ln.startswith("| T-0020"))
        lines[i:i] = extra
        self.write("\n".join(lines))

    def test_five_handled_rolls_five_oldest_from_three_into_two_once_a_day(self):
        self.many_two(8)
        three_before = [i["id"] for i in V.groups(V.parse(self.text(), 2026), TODAY)["3"]]
        out = ""
        for k in range(5):
            rc, out = self.run_roll("mark", "--id", f"T-01{k:02d}", "--how", "done", today="2026-12-22")
            self.assertEqual(rc, 0)
            if k < 4:
                self.assertNotIn("滚进②", out)
        self.assertIn("今天处理满 5 件了，程序已从③里把最老的 5 件滚进②", out)
        g = V.groups(V.parse(self.text(), 2026), TODAY)
        oldest5 = sorted(three_before, key=lambda t: V.sort_key(book_rows(BOOK).get(t) or {"first": None, "time": "", "id": t}))
        moved = R.load_state(self.book)["rolled"]["2026-12-22"]
        self.assertEqual(len(moved), 5)
        self.assertEqual(set(moved), set(i["id"] for i in g["2"]) & set(three_before))
        for t in moved:
            self.assertEqual(book_rows(self.text())[t]["up"], "②")
        self.assertEqual(len(g["3"]), len(three_before) - 5)
        rc, out = self.run_roll("pick", today="2026-12-22")           # 已满 5 件: 不再滚第二回
        self.assertNotIn("滚进②", out)
        self.assertEqual(R.load_state(self.book)["rolled"]["2026-12-22"], moved)
        # 第二天又来一回
        rc, out = self.run_roll("mark", "--id", "T-0020", "--how", "done", today="2026-12-23")
        self.assertNotIn("滚进②", out)

    def test_hold_skipped_by_pick_and_roll_and_unhold_returns(self):
        self.many_two(8)
        items = V.parse(self.text(), 2026)
        first = R.pickable(items, TODAY)[0]["id"]
        rc, out = self.run_roll("mark", "--id", first, "--how", "hold", today="2026-12-22")
        self.assertEqual(rc, 1)                                       # 没带 --who
        rc, out = self.run_roll("mark", "--id", first, "--how", "hold", "--who", "46tech", today="2026-12-22")
        self.assertEqual(rc, 0)
        self.assertIn("不算处理", out)
        self.assertEqual(R.load_state(self.book).get("handled", {}), {})
        it = book_rows(self.text())[first]
        self.assertEqual(it["hold"], "46tech")
        self.assertIn("挂着，等：46tech", V.row_md(it))
        self.assertNotIn(first, [i["id"] for i in R.pickable(V.parse(self.text(), 2026), TODAY)])
        self.assertNotIn(first, [i["id"] for i in R.pickable(V.parse(self.text(), 2026), TODAY + datetime.timedelta(days=30))])
        rc, out = self.run_roll("pick", today="2026-12-22")
        self.assertNotIn(f"| {first} ", out)
        rc, out = self.run_roll("mark", "--id", first, "--how", "unhold", today="2026-12-22")
        self.assertEqual(rc, 0)
        self.assertEqual(book_rows(self.text())[first]["hold"], "")
        self.assertIn(first, [i["id"] for i in R.pickable(V.parse(self.text(), 2026), TODAY)])
        # 挂着的③老条不被滚进②
        lines = self.text().split("\n")
        j = next(k for k, ln in enumerate(lines) if ln.startswith("| T-0030"))
        lines[j] = R.set_field(lines[j], "挂着", "她")
        self.write("\n".join(lines))
        got = R.promote_from_3(self.book, V.parse(self.text(), 2026), TODAY, 10)
        self.assertNotIn("T-0030", [m["id"] for m in got])

    def test_remove_field_table_and_bullet(self):
        t = R.set_field(row("T-1", "x", "2026-12-01"), "挂着", "她")
        self.assertIn("挂着：她", t)
        self.assertEqual(R.remove_field(t, "挂着"), R.remove_field(row("T-1", "x", "2026-12-01"), "挂着"))
        self.assertNotIn("挂着", R.remove_field(t, "挂着"))
        b = "T-2 事｜头一回记：2026-12-01｜挂着：她｜等：谁"
        self.assertEqual(R.remove_field(b, "挂着"), "T-2 事｜头一回记：2026-12-01｜等：谁")

    def test_up_needs_why_and_marks_block_and_month_review(self):
        self.assertEqual(self.run_roll("up", "--id", "T-0030", "--to", "2", today="2026-12-28")[0], 1)
        rc, out = self.run_roll("up", "--id", "T-0030", "--to", "1", "--why", "她这周要用", today="2026-12-28")
        self.assertEqual(rc, 0)
        it = book_rows(self.text())["T-0030"]
        self.assertEqual(it["up"], "①")
        g = V.groups(V.parse(self.text(), 2026), datetime.date(2026, 12, 28))
        self.assertIn("T-0030", [i["id"] for i in g["1"]])
        self.assertIn("月核：2026-12-28 提到①：她这周要用", self.text())
        left = R.month_pending(V.parse(self.text(), 2026), datetime.date(2026, 12, 28), R.load_state(self.book))
        self.assertNotIn("T-0030", [i["id"] for i in left])

    def test_status_cli(self):
        rc, out = self.run_roll("status", today="2026-12-30")
        self.assertIn("到日子了", out)
        self.assertIn("今天是核②的日子", out)


class Notes(unittest.TestCase):
    KW = dict(head_local="t", head_text="h", report="R", ready="Y", view="VIEWCMD", vol=1, chars=1, active="a", archived="", old="o", block_chars=1, gap="")

    def test_start_notes_carry_view_and_rules(self):
        for k in ("start_audit", "start_plain"):
            t = vb_notes.render(k, None, **self.KW)
            self.assertIn("VIEWCMD", t, k)
            self.assertNotIn("{", t, k)
            for w in ("原样整段贴给对方", "不许删行、合并、改字", "→ 我的主意", "【滚单提醒】", "【月底整理】"):
                self.assertIn(w, t, k)

    def test_start_notes_open_with_self_pass_before_report_and_view(self):
        w = "先拿这一程对话自己把①②一件件过，说过做完的当场挪完结本"
        t = vb_notes.render("start_audit", None, **self.KW)
        self.assertIn(w + "，再等核账兵", t)
        self.assertLess(t.index(w), t.index("R 报“整理好了”"))
        self.assertLess(t.index("R 报“整理好了”"), t.index("VIEWCMD"))
        t = vb_notes.render("start_plain", None, **self.KW)
        self.assertLess(t.index(w), t.index("VIEWCMD"))

    def test_done_note_runs_view_but_does_not_paste_whole_table(self):
        t = vb_notes.render("done", None, **self.KW)
        self.assertIn("VIEWCMD", t)
        self.assertNotIn("{", t)
        self.assertIn("不用整张贴给对方", t)
        self.assertIn("一句话说本回各块件数", t.replace("用一句话说", "一句话说"))
        self.assertNotIn("原样整段贴", t)
        self.assertLess(t.index("VIEWCMD"), t.index("回来就办"))


if __name__ == "__main__":
    unittest.main()
