#!/usr/bin/env python3
"""0.2.38 呼吸开工自动把老样子待办本升成滚动本 + --session 门牌名解析. 临时目录, 合成数据.
跑法: python3 tests/test_todo_automigrate_1223.py"""
import datetime
import json
import os
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import engine  # noqa: E402
import vb_todomigrate as M  # noqa: E402
import vb_todoview as V  # noqa: E402

TODAY = datetime.date(2026, 12, 23)

OUTSIDER = """# TODO

## this week
- [ ] renew the domain before 2026-12-30
- [x] send invoice
- fix login bug
  - reproduce on Safari
- [/] write the report, 2026-12-20 started

## someday
1. learn piano
2. ~~sell the bike~~

| thing | status |
|---|---|
| book dentist | open |
"""

HOME_LIKE = """# 窗待办
## 随身非待办
- 随身的话
### 〔补〕
3za. 子编号的事 等谁：她｜下一步：回一句 「原话在这儿」
## 增账(旧写法见 #跟进表-过程-x)
- 1201 10:54 她说的事
# 【附录·过程记录原文】
## 别的
- 过程流水
# 【呼吸核出漏记·待 窗 归位】
- 〔呼吸核出 2026-12-01｜卷 1 第 2 行〕漏了的事
"""


class Build(unittest.TestCase):
    def test_outsider_nothing_lost_and_cards_read_back(self):
        new, info = M.build(OUTSIDER, TODAY)
        self.assertTrue(new.endswith(OUTSIDER))
        self.assertEqual((len(info["cards"]), len(info["skipped"])), (5, 2))
        self.assertEqual(len(V.parse(new, 2026)), 5)
        for it, _ in info["cards"] + info["skipped"]:
            self.assertEqual(new.split("\n")[it["line"] - 1 + info["shift"]], OUTSIDER.split("\n")[it["line"] - 1])
        out = V.render(new, TODAY)
        self.assertIn("做到一半 1 件｜①近一周 4 件", out)

    def test_home_like_sections(self):
        new, info = M.build(HOME_LIKE, TODAY)
        ev = [c["event"] for _, c in info["cards"]]
        self.assertTrue(any(e.startswith("子编号的事") for e in ev), ev)
        self.assertTrue(any("她说的事" in e for e in ev), ev)
        self.assertFalse(any("过程流水" in e or "随身的话" in e for e in ev), ev)
        c = next(c for _, c in info["cards"] if c["event"].startswith("子编号"))
        self.assertEqual((c["wait"], c["next"], c["quote"]), ("她", "回一句 「原话在这儿」", "原话在这儿"))
        self.assertLess(new.index("# 【呼吸核出漏记"), new.index("# 【附录·迁卡前"))

    def test_existing_ids_not_reused(self):
        new, info = M.build("# t\n- 旧编号 T-0041 的事\n", TODAY)
        self.assertEqual(info["cards"][0][1]["id"], "T-0042")


class Followup(unittest.TestCase):
    def test_yearless_date_picks_nearest_year_within_60_days(self):
        got = lambda s, t=TODAY: [d for d, _ in M.find_dates(s, t)]
        self.assertEqual(got("12-24 15:00 清理勾单"), [datetime.date(2026, 12, 24)])
        self.assertEqual(got("02-10 交"), [datetime.date(2027, 2, 10)])
        self.assertEqual(got("03-01 记"), [datetime.date(2026, 3, 1)])
        self.assertEqual(got("12-20 她说", datetime.date(2027, 1, 5)), [datetime.date(2026, 12, 20)])

    def test_future_date_is_due_not_activity(self):
        new, info = M.build("# t\n- 1216 22:40 她说的事, 12-24 15:00 清理\n- 只有将来 12-30 交\n", TODAY)
        by = {c["event"][:2]: c for _, c in info["cards"]}
        a, b = by["12"], by["只有"]
        self.assertEqual((a["first"][0], a["last"][0], a["due"]), (datetime.date(2026, 12, 16), datetime.date(2026, 12, 16), datetime.date(2026, 12, 24)))
        self.assertEqual((b["first"][0], b["dated"], b["due"]), (TODAY, False, datetime.date(2026, 12, 30)))
        self.assertEqual(sorted(x["due"] for x in V.parse(new, 2026)), [datetime.date(2026, 12, 24), datetime.date(2026, 12, 30)])

    def test_now_line_and_rules_stay_above_appendix(self):
        t = ("# 本子\n> 记账规矩：当场登记\n> **做到哪/下一步（1220）**：装插件\n## A. 在途\n- 一件事\n"
             "## E. 规矩速查（详见 memory）\n- 不报时\n### 细则\n- 细的\n## F. 旧账\n- 二件事\n# 【附录·过程】\n> 做到哪：旧的\n## 规矩\n- 旧规矩\n")
        new, _ = M.build(t, TODAY)
        head = new[:new.index("# 【附录·迁卡前")]
        for want in ("> 记账规矩：当场登记", "做到哪/下一步（1220）", "## E. 规矩速查", "- 不报时", "- 细的"):
            self.assertIn(want, head)
        self.assertNotIn("旧的", head)
        self.assertNotIn("旧规矩", head)
        self.assertLess(head.index("做到哪/下一步"), head.index("滚动单（2026"))
        self.assertTrue(new.endswith(t))
        self.assertEqual(len(V.parse(new, 2026)), 3)

    def test_now_heading_on_first_line(self):
        new, _ = M.build("## 做到哪/下一步(呼吸前): 等她回\n\n# 本子\n- 一件事\n", TODAY)
        self.assertLess(new.index("## 做到哪/下一步"), new.index("滚动单（2026"))

    def test_source_anchor_survives_inserted_lines(self):
        t = "# t\n- 同样开头的很长很长很长很长很长很长的事甲\n- 同样开头的很长很长很长很长很长很长的事乙\n| 事 | 状态 |\n|---|---|\n| 订牙医 | open |\n"
        new, info = M.build(t, TODAY)
        self.assertNotIn("附录第", new)
        anchors = re.findall(r"出处：附录里搜⟦(.*?)⟧", new)
        self.assertEqual(len(anchors), len(info["cards"]))
        src = t.split("\n")
        for a in anchors:
            self.assertEqual(sum(a in ln for ln in src), 1, a)


class File(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def book(self, text, name="t.md"):
        p = os.path.join(self.d, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def read(self, p):
        with open(p, encoding="utf-8") as f:
            return f.read()

    def test_migrate_backup_table_then_idempotent(self):
        p = self.book(OUTSIDER)
        r = M.migrate_book(p, TODAY)
        self.assertEqual(r["status"], "ok", r)
        self.assertEqual(self.read(r["backup"]), OUTSIDER)
        self.assertIn("漏对 0", self.read(r["table"]))
        after = self.read(p)
        self.assertEqual(M.migrate_book(p, TODAY)["status"], "new")
        self.assertEqual(self.read(p), after)

    def test_already_rolling_untouched(self):
        t = "# t\n## 滚动单\n| T-0001 | x | 头一回记：2026-12-01 |\n"
        p = self.book(t)
        self.assertEqual(M.migrate_book(p, TODAY)["status"], "new")
        self.assertEqual(self.read(p), t)
        self.assertEqual(os.listdir(self.d), ["t.md"])

    def test_unreadable_book_left_alone(self):
        t = "# t\n买菜\n交房租\n"
        p = self.book(t)
        r = M.migrate_book(p, TODAY)
        self.assertEqual(r["status"], "failed")
        self.assertIn("认不出", r["why"])
        self.assertEqual(self.read(p), t)
        self.assertEqual([x for x in os.listdir(self.d) if not x.startswith(".")], ["t.md"])

    def test_reconcile_failure_keeps_book(self):
        p = self.book(OUTSIDER)
        with mock.patch.object(M.V, "parse", return_value=[]):
            r = M.migrate_book(p, TODAY)
        self.assertEqual(r["status"], "failed", r)
        self.assertEqual(self.read(p), OUTSIDER)

    def test_header_only_book_gets_empty_rolling_section(self):
        import vb_audit
        p = self.book(vb_audit.TODO_HEAD)
        self.assertEqual(M.migrate_book(p, TODAY)["status"], "ok")        # 0.2.47: 空本也升
        new = self.read(p)
        self.assertTrue(new.startswith(vb_audit.TODO_HEAD.rstrip("\n")))     # 原文一字不动
        self.assertIn("滚动单", new)
        self.assertEqual(M.migrate_book(p, TODAY)["status"], "new")
        self.assertEqual(M.migrate_book(self.book(""), TODAY)["status"], "empty")

    def engine(self, book, **cfg):
        e = engine.Engine.__new__(engine.Engine)
        e.cfg = dict({"todo_book": book, "todo_done": None, "todo_automigrate": True}, **cfg)
        e.args = types.SimpleNamespace(cwd=self.d, dry_run=False)
        e.books, e.log = {"todo": book}, lambda m: None
        return e

    def test_engine_note_and_switch(self):
        p = self.book(OUTSIDER)
        e = self.engine(p, todo_automigrate=False)
        e.todo_automigrate()
        self.assertEqual((e.migrate_note, self.read(p)), ("", OUTSIDER))
        e = self.engine(p)
        e.todo_automigrate()
        self.assertTrue(e.migrate_note.startswith("【呼吸·待办本】你的待办升成滚动本了"), e.migrate_note)
        self.assertIn("对照表在", e.migrate_note)

    def test_engine_note_on_failure(self):
        p = self.book("买菜\n")
        e = self.engine(p)
        e.todo_automigrate()
        self.assertIn("本子没迁成，原因", e.migrate_note)


class Door(unittest.TestCase):
    def test_door_name_maps_to_latest_session_of_that_window(self):
        d = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"VOLUME_BREATH_HOME": d}):
            seen = engine.seen_dir()
            for sid, pane, at in (("old", "%3", 1), ("new", "%3", 2), ("other", "%1", 9)):
                with open(os.path.join(seen, sid + ".json"), "w") as f:
                    json.dump({"sid": sid, "pane": pane, "at": at}, f)
            panes = {"%3": "win_a", "%1": "win_b"}
            self.assertEqual(V.session_of("win_a", panes), "new")
            self.assertEqual(V.session_of("old", panes), "old")
            self.assertIsNone(V.session_of("nobody", panes))
            u = "4ef88f35-a16a-46bc-b865-67f5b71a9c12"
            self.assertEqual(V.session_of(u, panes), u)
            with mock.patch.object(V, "tmux_panes", return_value=panes):
                self.assertEqual(V.resolve_books("nobody"), (None, None))


if __name__ == "__main__":
    unittest.main()
