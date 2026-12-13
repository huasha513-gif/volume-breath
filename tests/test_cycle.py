#!/usr/bin/env python3
"""0.2.10 周期记号(第几回/待办账对过没有/核账兵跑过没有)、预告留原话、核账兵单子里的"倾向+为什么"和"建议处置"。
合成数据、临时目录, 不调模型、不碰 tmux。跑法: python3 tests/test_cycle.py"""
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import core  # noqa: E402
import engine  # noqa: E402
import vb_audit as A  # noqa: E402
import vb_cycle as V  # noqa: E402

P = {"est_keep": 239538, "est_graft": 411504}


class CycleFile(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="vb_cycle_")
        self.t = [1_000_000.0]
        self.c = V.Cycle(os.path.join(self.d, "x.cycle.json"), now=lambda: self.t[0])

    def test_first_run_is_run_one_and_counts_up(self):
        self.assertEqual(self.c.peek()["n"], 1)
        self.assertEqual(self.c.begin()["n"], 1)
        self.assertEqual(self.c.peek()["n"], 2)
        self.assertEqual(self.c.begin()["n"], 2)

    def test_marks_are_first_write_wins_and_survive_next_run(self):
        self.c.begin()
        self.assertTrue(self.c.mark("todo_done_at", 11.0))
        self.assertFalse(self.c.mark("todo_done_at", 99.0))
        self.c.mark("audit_back_at", 22.0)
        info = self.c.peek()
        self.assertEqual((info["n"], info["todo_done_at"], info["audit_back_at"]), (2, 11.0, 22.0))

    def test_end_clears_cycle(self):
        self.c.begin()
        self.c.mark("todo_done_at", 1.0)
        self.c.end()
        self.assertEqual(self.c.peek(), {"n": 1, "todo_done_at": None, "audit_back_at": None, "since": None, "covered": None})
        self.c.end()                            # 没有也不报错

    def test_stale_cycle_is_ignored(self):
        self.c.begin()
        self.c.mark("todo_done_at", 1.0)
        self.t[0] += V.MAX_AGE_S + 1
        self.assertEqual(self.c.peek()["n"], 1)
        self.assertIsNone(self.c.peek()["todo_done_at"])

    def test_broken_file_is_a_fresh_cycle(self):
        with open(self.c.path, "w") as f:
            f.write("{not json")
        self.assertEqual(self.c.peek()["n"], 1)


class Lines(unittest.TestCase):
    def test_first_run_has_no_retry_line(self):
        self.assertEqual(V.retry_line({"n": 1}), "")
        self.assertEqual(V.retry_line(None), "")

    def test_retry_both_marks_says_no_need_to_redo(self):
        s = V.retry_line({"n": 2, "todo_done_at": 1.7e9, "audit_back_at": 1.7e9})
        self.assertIn("第 2 回", s)
        self.assertIn("待办账已经对过", s)
        self.assertIn("核账兵已跑过", s)
        self.assertIn("不必重对", s)
        self.assertLessEqual(len(s), V.RETRY_MAX)
        self.assertNotIn("用" + "户", s)

    def test_retry_only_todo_done_says_auditor_will_rerun(self):
        s = V.retry_line({"n": 3, "todo_done_at": 1.7e9, "audit_back_at": None})
        self.assertIn("核账兵上回没交回", s)
        self.assertNotIn("不再起核账兵", s)
        self.assertLessEqual(len(s), V.RETRY_MAX)

    def test_retry_no_marks_does_not_claim_anything(self):
        s = V.retry_line({"n": 2, "todo_done_at": None, "audit_back_at": None})
        self.assertNotIn("已经对过", s)
        self.assertNotIn("已跑过", s)

    def test_who_is_parametrised(self):
        s = V.retry_line({"n": 2, "todo_done_at": 1.7e9, "audit_back_at": 1.7e9}, True, "甲")
        self.assertIn("甲", s)
        self.assertNotIn("对方", s)

    def test_inherited_needs_both_marks_and_a_retry(self):
        self.assertTrue(V.inherited({"n": 2, "todo_done_at": 1, "audit_back_at": 2}))
        self.assertFalse(V.inherited({"n": 1, "todo_done_at": 1, "audit_back_at": 2}))
        self.assertFalse(V.inherited({"n": 2, "todo_done_at": 1, "audit_back_at": None}))

    def test_forecast_says_only_raw_and_gives_post_graft(self):
        s = V.forecast_line(P)
        self.assertIn("24.0 万", s)
        self.assertIn("只算原话", s)
        self.assertIn("不含回忆块和开场包", s)
        self.assertIn("接回后估约 41.2 万", s)
        self.assertLessEqual(len(s), V.FORECAST_MAX)
        self.assertEqual(V.forecast_line({}), "")


class EngineGlue(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ)       # 结束后环境变量原样还回
        p.start()
        self.addCleanup(p.stop)
        self.tmp = tempfile.mkdtemp()
        os.environ["VOLUME_BREATH_HOME"] = os.path.join(self.tmp, "vb")
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.tmp, "cc")
        os.makedirs(os.environ["CLAUDE_CONFIG_DIR"])

    def fake(self, cyc, **cfg):
        import config
        c = config.load(self.tmp)
        c.update(cfg)
        logs = []
        e = types.SimpleNamespace(cfg=c, args=types.SimpleNamespace(cwd=self.tmp), pane=None, sid="sid9", path="/x", log=logs.append,
                                  vols=types.SimpleNamespace(meta=None), auditor=None, logs=logs, outbox=A.Outbox(None), cyc=cyc,
                                  p={"head_local": "12月5日 11:00", "head_text": "在吗", **P}, books=None)
        e.tool_cmd = lambda sub: f"breath {sub}"
        return e

    def test_inherited_cycle_does_not_spawn_auditor(self):
        # 0.2.10 R2: 除了两个记号, 还要上回记下的范围此刻没变(这里会话文件和本子都没有, 范围也是空的 = 没变)
        e = self.fake({"n": 2, "todo_done_at": 1.0, "audit_back_at": 2.0, "covered": {"human": None, "books": {}}})
        engine.Engine.audit_begin(e)
        self.assertIsNone(e.auditor)
        self.assertTrue(any("不再起" in l for l in e.logs), e.logs)

    def test_start_note_carries_retry_and_forecast(self):
        e = self.fake({"n": 2, "todo_done_at": 1.0, "audit_back_at": 2.0})
        sent = []
        e.outbox = types.SimpleNamespace(put=lambda text, **kw: sent.append(text))
        engine.Engine.send_start_note(e)
        self.assertEqual(len(sent), 1)
        self.assertIn("第 2 回", sent[0])
        self.assertIn("只算原话", sent[0])
        self.assertIn("【呼吸·开始】", sent[0])
        self.assertLess(sent[0].index("第 2 回"), sent[0].index("【呼吸·开始】"))

    def test_first_run_note_has_forecast_but_no_retry(self):
        e = self.fake({"n": 1, "todo_done_at": None, "audit_back_at": None})
        sent = []
        e.outbox = types.SimpleNamespace(put=lambda text, **kw: sent.append(text))
        engine.Engine.send_start_note(e)
        self.assertNotIn("第 1 回", sent[0])
        self.assertIn("接回后估约", sent[0])

    def test_mark_cycle_records_report_and_auditor_back(self):
        e = self.fake({"n": 1})
        e.started = 100.0
        e.cycle = V.Cycle(os.path.join(self.tmp, "c.json"))
        e.auditor = types.SimpleNamespace(finished=False, result=None)
        A.mark_reported("sid9", now=200.0)
        engine.Engine.mark_cycle(e)
        info = e.cycle.peek()
        self.assertIsNotNone(info["todo_done_at"])
        self.assertIsNone(info["audit_back_at"])
        e.auditor = types.SimpleNamespace(finished=True, result={"ok": False, "why": "x"})
        engine.Engine.mark_cycle(e)
        self.assertIsNone(e.cycle.peek()["audit_back_at"])          # 失败的交回不算"跑过"
        e.auditor = types.SimpleNamespace(finished=True, result={"ok": True, "text": "t"})
        engine.Engine.mark_cycle(e)
        self.assertIsNotNone(e.cycle.peek()["audit_back_at"])


class PromptsAndGapAdvice(unittest.TestCase):
    def test_advice_line_is_not_a_disposition(self):
        book = ("# 【呼吸核出漏记·待 X 归位】\n- 〔呼吸核出 12-05 10:00｜卷 26 第 62 行〕某件事\n"
                "  ↳ 建议处置（核账兵 12-05 10:10 预判，待 X 批）：已办可挪｜完结本有\n"
                "- 〔呼吸核出 12-05 10:00｜卷 26 第 78 行〕另一件\n  ↳ X核账兵 12-05 10:11 处置：已办·验过\n")
        got = core.gap_dispositions(book)
        self.assertEqual([g["line_no"] for g in got], [78])         # 只有真处置算数; 预判行不会把条目误关

    def test_plugin_prompt_has_fixed_unsure_format_and_advice(self):
        t = open(os.path.join(ROOT, "words", "audit_prompt.md"), encoding="utf-8").read()
        for k in ("倾向：", "为什么：", "↳ 建议处置", "已办可挪", "并到", "真漏·建议登", "拿不准", "不算“处置”"):
            self.assertIn(k, t, k)


    def test_closed2_dispos_only_side_file(self):
        side = ("# 【呼吸核出漏记·待 X 归位】\n- 〔呼吸核出 12-05 10:00｜卷 26 第 78 行〕另一件\n  ↳ X 处置：已办·验过\n")
        got = core.merge_dispositions(side, "")
        self.assertEqual([(g["vol"], g["line_no"]) for g in got], [(26, 78)])
        self.assertTrue(core.dispo_closed(got[0]["dispo"]))

    def test_closed2_dispos_union_of_side_file_and_main_book(self):
        side = ("# 【呼吸核出漏记·待 X 归位】\n- 〔呼吸核出 12-05 10:00｜卷 26 第 78 行〕另一件\n  ↳ X 处置：还开着\n")
        main = ("# 【附录·呼吸核出漏记·已关】\n"
                "- 〔呼吸核出 12-05 10:00｜卷 26 第 78 行〕另一件\n  ↳ 旧处置：作废·被取代\n"
                "- 〔呼吸核出 12-05 10:00｜卷 4 第 54 行〕往日回声\n  ↳ 处置：作废·并到正本第 282 行\n")
        got = core.merge_dispositions(side, main)
        self.assertEqual([(g["vol"], g["line_no"]) for g in got], [(26, 78), (4, 54)])   # 并集去重, 同件取中间文件那条
        self.assertFalse(core.dispo_closed(got[0]["dispo"]))
        self.assertTrue(core.dispo_closed(got[1]["dispo"]))


    def test_closed2_dispos_later_entry_in_same_book_wins(self):
        main = ("# 【呼吸核出漏记·待 X 归位】\n- 〔呼吸核出 12-05 10:00｜卷 6 第 3 行〕看门\n  ↳ X 处置：还开着\n"
                "# 【附录·呼吸核出漏记·已关】\n- 〔呼吸核出 12-05 10:00｜卷 6 第 3 行〕看门\n  ↳ X 处置：已办·已落地\n")
        got = core.merge_dispositions("", main)
        self.assertEqual(len(got), 1)
        self.assertTrue(core.dispo_closed(got[0]["dispo"]))


if __name__ == "__main__":
    unittest.main()
