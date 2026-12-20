import datetime, os, sys, tempfile, unittest, types
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import vb_stamp  # noqa: E402

W = datetime.datetime(2026, 12, 21, 9, 15)   # 周一


class StampTest(unittest.TestCase):
    def test_line_zh_en(self):
        self.assertEqual(vb_stamp.stamp_line(W, 44, "zh"), "## 〔理账·2026-12-21 周一 09:15 呼吸那回理的（卷 44）；这一行以上是之后新记的〕")
        self.assertIn("2026-12-21 Mon 09:15", vb_stamp.stamp_line(W, 44, "en"))
        self.assertNotIn("卷", vb_stamp.stamp_line(W, None, "zh"))
        self.assertEqual(vb_stamp.stamp_line(datetime.datetime(2026, 12, 20, 0, 47), 1, "zh").split()[2], "周日")

    def test_insert_after_title_before_first_entry(self):
        old = "> 说明\n\n# 标题\n\n\n- 条一\n- 条二\n"
        new = vb_stamp.insert_stamp(old, "## S")
        self.assertEqual(new, "> 说明\n\n# 标题\n\n\n## S\n\n- 条一\n- 条二\n")

    def test_newest_stamp_on_top_of_older_stamp(self):
        old = "# T\n\n## 旧章\n\n- a\n"
        self.assertEqual(vb_stamp.insert_stamp(old, "## 新"), "# T\n\n## 新\n\n## 旧章\n\n- a\n")

    def test_no_title_skips_quote_head(self):
        self.assertEqual(vb_stamp.insert_stamp("> q\n\n- a\n", "## S"), "> q\n\n## S\n\n- a\n")

    def test_title_only_and_empty(self):
        self.assertEqual(vb_stamp.insert_stamp("# T\n", "## S"), "# T\n\n## S\n")
        self.assertEqual(vb_stamp.insert_stamp("", "## S"), "## S\n")

    def test_only_adds(self):
        old = "# T\n\n- a\n- b\n"
        new = vb_stamp.insert_stamp(old, "## S")
        self.assertEqual(new.replace("## S\n\n", "", 1), old)

    def test_stamp_book_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.md")
            open(p, "w", encoding="utf-8").write("# T\n\n- 条\n")
            os.chmod(p, 0o640)
            self.assertTrue(vb_stamp.stamp_book(p, W, 3, "zh"))
            s = open(p, encoding="utf-8").read()
            self.assertEqual(s, "# T\n\n## 〔理账·2026-12-21 周一 09:15 呼吸那回理的（卷 3）；这一行以上是之后新记的〕\n\n- 条\n")
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o640)
            self.assertEqual([f for f in os.listdir(d)], ["t.md"])

    def test_missing_or_bad_file_returns_false(self):
        self.assertFalse(vb_stamp.stamp_book("/nonexistent/x.md", W))
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "b.md")
            open(p, "wb").write(b"\xff\xfe\x00bad")
            self.assertFalse(vb_stamp.stamp_book(p, W))
            self.assertEqual(open(p, "rb").read(), b"\xff\xfe\x00bad")


class EngineStampTest(unittest.TestCase):
    def make(self, d, cfg=None, book=True):
        import engine, vb_audit
        e = engine.Engine.__new__(engine.Engine)
        e.cfg = dict(cfg or {})
        e.args = types.SimpleNamespace(dry_run=False)
        e.dir = d
        e.sid = "sid-stamp-test"
        e.started = 100.0
        e.new_vol = 7
        e.books = None
        e.logs = []
        e.log = e.logs.append
        e.cfg["todo_book"] = os.path.join(d, "todo.md") if book else None
        if book:
            open(e.cfg["todo_book"], "w", encoding="utf-8").write("# T\n\n- 条\n")
        return e

    def test_once_per_breath_and_needs_report(self):
        import engine, vb_audit
        with tempfile.TemporaryDirectory() as d:
            os.environ["VOLUME_BREATH_HOME"] = d
            e = self.make(d)
            e.stamp_todo()
            self.assertEqual(open(e.cfg["todo_book"], encoding="utf-8").read(), "# T\n\n- 条\n")   # 没报整理好 → 不盖
            vb_audit.mark_reported(e.sid, now=200.0)
            e.stamp_todo()
            e.stamp_todo()
            s = open(e.cfg["todo_book"], encoding="utf-8").read()
            self.assertEqual(s.count("理账·"), 1)
            self.assertIn("（卷 7）", s)
            self.assertTrue(os.path.exists(os.path.join(d, "todo_stamped")))

    def test_old_report_not_counted(self):
        import vb_audit
        with tempfile.TemporaryDirectory() as d:
            os.environ["VOLUME_BREATH_HOME"] = d
            e = self.make(d)
            vb_audit.mark_reported(e.sid, now=50.0)   # 这回开始(100)之前报的
            e.stamp_todo()
            self.assertNotIn("理账·", open(e.cfg["todo_book"], encoding="utf-8").read())

    def test_switch_off_and_no_book(self):
        import vb_audit
        with tempfile.TemporaryDirectory() as d:
            os.environ["VOLUME_BREATH_HOME"] = d
            e = self.make(d, {"todo_stamp": False})
            vb_audit.mark_reported(e.sid, now=200.0)
            e.stamp_todo()
            self.assertNotIn("理账·", open(e.cfg["todo_book"], encoding="utf-8").read())
            e2 = self.make(d, book=False)
            e2.stamp_todo()   # 不抛


if __name__ == "__main__":
    unittest.main()
