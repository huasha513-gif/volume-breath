#!/usr/bin/env python3
"""0.2.15: 背书考认带秒的时刻和只有日期的①栏 / 回忆写好递纸条 / 对方回过话但没说接吧时轻轻问 / 接回后用量按真用量校正."""
import json
import os
import random
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core  # noqa: E402
import engine  # noqa: E402
import hook  # noqa: E402
import quiz  # noqa: E402
import vb_audit as A  # noqa: E402
import vb_flow  # noqa: E402
import vb_notes  # noqa: E402
from test_flow026 import Base, user_line, assistant_line  # noqa: E402

NEW_VOL = """①对方纠正过的和对方立的规矩
- 2026-10-04 对方纠正过：别在半夜提醒我做那件事，这条一直有效
- 2026-10-05 对方定：声音文件一个都不许删，只许停用
②没办完的
- 一件事
④对方的原话
- 2026-10-11 04:44:23 「把那个服务先停掉，别重启」
- 2026-10-11 05:01:07 「明天再说这件事吧」
⑤对方定过的数
- 2026-10-12 09:30:15 触发线：「触发线定在八十五万」
"""
OLD_VOL = """①对方纠正过的和对方立的规矩
- 2026-09-01 21:30 对方纠正过：不许自己放行接回，要等我说话
④对方的原话
- 2026-09-01 22:10 「老格式的这一句原话也要能抽出来」
⑤对方定过的数
- 2026-09-02 08:00 兜底线：「兜底线九十万」
"""


class QuizSeconds(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp()
        for name, text in (("v1.md", OLD_VOL), ("v2.md", NEW_VOL)):
            with open(os.path.join(self.d, name), "w", encoding="utf-8") as f:
                f.write(text)
        with open(os.path.join(self.d, "index.jsonl"), "w", encoding="utf-8") as f:
            for v in (1, 2):
                f.write(json.dumps({"vol": v, "status": "active", "file": "v%d.md" % v}) + "\n")
        self.block = OLD_VOL + NEW_VOL

    def test_new_format_lines_get_into_the_pool(self):
        pool = quiz.collect_pool(self.d)
        ts4 = {it["ts"] for it in pool["④"]}
        self.assertIn("2026-10-11 04:44:23", ts4)
        self.assertIn("2026-09-01 22:10", ts4)                       # 老格式照样进
        self.assertIn("2026-10-12 09:30:15", {it["ts"] for it in pool["⑤"]})
        self.assertIn("2026-09-02 08:00", {it["ts"] for it in pool["⑤"]})
        ts1 = {it["ts"] for it in pool["①"]}
        self.assertIn("2026-10-04", ts1)                             # 只有日期的①
        self.assertIn("2026-09-01 21:30", ts1)
        self.assertGreater(len(quiz.usable(pool, self.block)["④"]), 0)
        self.assertGreater(len(quiz.sample_items(pool, self.block, n=4, rng=random.Random(1))), 0)

    def test_date_only_stamp_question_and_grading(self):
        pool = quiz.collect_pool(self.d)
        it = next(i for i in pool["①"] if i["ts"] == "2026-10-04")
        q = quiz.build_question(it)
        self.assertIn("哪天", q["q"])
        self.assertNotIn("几点", q["q"])
        self.assertTrue(quiz.grade(q, "2026-10-04"))
        self.assertTrue(quiz.grade(q, "2026-10-04 12:00"))           # 答带了时刻也认到日子
        self.assertFalse(quiz.grade(q, "2026-10-05"))

    def test_seconds_stamp_grading_is_exact(self):
        q = quiz.build_question({"kind": "①", "vol": 1, "where": "现役", "ts": "2026-10-11 04:44:23", "snippet": "x" * 10, "line": ""})
        self.assertIn("几秒", q["q"])
        self.assertTrue(quiz.grade(q, "2026-10-11 04:44:23"))
        self.assertFalse(quiz.grade(q, "2026-10-11 04:44"))

    def test_old_minute_stamp_still_graded(self):
        q = quiz.build_question({"kind": "①", "vol": 1, "where": "现役", "ts": "2026-09-01 21:30", "snippet": "x" * 10, "line": ""})
        self.assertTrue(quiz.grade(q, "2026-09-01 21:30"))
        self.assertFalse(quiz.grade(q, "2026-09-01 21:31"))


class MemoReadyNote(unittest.TestCase):
    def test_note_is_one_line_and_has_audit_state(self):
        t = vb_notes.render("memo_ready", None, vol=7, audit="也交回了")
        self.assertEqual(vb_notes.problems("memo_ready", t), [])
        self.assertIn("回忆写好了", t)
        self.assertIn("也交回了", t)

    def test_text_follows_auditor_state_at_delivery(self):
        import types
        e = types.SimpleNamespace(new_vol=3, auditor=None)
        self.assertIn("没有要等的", engine.Engine.memo_ready_text(e))
        e.auditor = types.SimpleNamespace(finished=False, result=None)
        self.assertIn("还在查", engine.Engine.memo_ready_text(e))
        e.auditor = types.SimpleNamespace(finished=True, result={"ok": True})
        self.assertIn("也交回了", engine.Engine.memo_ready_text(e))


class AskAfterReply(Base):
    def setUp(self):
        super().setUp()
        self.e = self.fake(reach_text_s=900, reach_call_s=900)
        self.e.auditor = object()
        self.e.started = time.time() - 9000
        self.reach = vb_flow.Reach(steps=(900, 900))

    def said_at(self, secs_ago):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - secs_ago))

    def step(self, shift=0):
        engine.Engine.reach_step(self.e, self.reach, time.time() + shift)
        self.e.outbox.flush()

    def test_replied_but_quiet_15min_gets_gentle_ask_not_sms_levels(self):
        A.mark_reported("sid26", now=time.time() - 3000)
        self.append(user_line("我在，你们先弄", self.said_at(1000)))
        self.step()
        self.assertEqual(len(self.e.said), 1)
        self.assertIn("轻轻问一句", self.e.said[0])
        self.assertNotIn("能打电话", self.e.said[0])
        self.assertEqual(self.reach.stage, 0)                        # 短信/电话那两级不会再走

    def test_still_talking_no_note(self):
        A.mark_reported("sid26", now=time.time() - 3000)
        self.append(user_line("我在", self.said_at(1000)))
        self.append(user_line("再说一句", self.said_at(60)))
        self.step()
        self.assertEqual(self.e.said, [])

    def test_at_most_two_asks_spaced_15min(self):
        A.mark_reported("sid26", now=time.time() - 3000)
        self.append(user_line("我在", self.said_at(1000)))
        self.step()
        self.assertEqual(len(self.e.said), 1)
        self.step(shift=300)
        self.assertEqual(len(self.e.said), 1)                        # 间隔没到
        self.step(shift=1000)
        self.assertEqual(len(self.e.said), 2)
        self.step(shift=3000)
        self.assertEqual(len(self.e.said), 2)                        # 最多两回
        self.assertEqual(self.reach.stage, 3)

    def test_never_replied_still_walks_sms_then_call(self):
        A.mark_reported("sid26", now=time.time() - 1000)
        self.step()
        self.assertEqual(len(self.e.said), 1)
        self.assertIn("找一次", self.e.said[0])
        self.step(shift=1000)
        self.assertEqual(len(self.e.said), 2)
        self.assertIn("能打电话", self.e.said[1])

    def test_ask_dropped_if_she_spoke_again_before_delivery(self):
        A.mark_reported("sid26", now=time.time() - 3000)
        self.append(user_line("我在", self.said_at(1000)))
        engine.Engine.reach_step(self.e, self.reach, time.time())     # 排队, 还没递
        self.append(user_line("等一下", self.said_at(0)))
        self.e.outbox.flush()
        self.assertEqual(self.e.said, [])

    def test_old_call_without_last_spoke_still_stops(self):
        r = vb_flow.Reach(steps=(900, 900))
        self.assertIsNone(r.due(5000, 0, replied=True))
        self.assertEqual(r.stage, 3)


class OverheadCalibration(Base):
    def test_default_overhead_added_to_pack_estimate(self):
        from test_graft_cap import build
        build(self.path, [5] * 100)
        s = core.Session(self.path)
        a = core.plan_cut(s, 60000, graft_cap=200000, recall_est=10000, pack_est=10000)
        b = core.plan_cut(s, 60000, graft_cap=200000, recall_est=10000, pack_est=10000, overhead=0)
        self.assertEqual(a["overhead_est"], core.SYS_OVERHEAD_TOKENS)
        self.assertEqual(a["pack_est"], b["pack_est"] + core.SYS_OVERHEAD_TOKENS)
        self.assertEqual(b["allowed_keep"] - a["allowed_keep"], core.SYS_OVERHEAD_TOKENS)

    def test_calibration_from_real_usage_is_stored_and_read(self):
        with open(self.path, "a") as f:
            f.write(assistant_line(461920))
        st = {"verify": {"pre": 900000, "est_graft": 393000, "overhead_used": 20000, "est_written": 0, "new_vol_tokens": 0, "mode": "ratio", "done": False}}
        engine.write_state("sidc", **st)
        hook.verify_graft("sidc", engine.read_state("sidc"), self.path)
        c = engine.read_calib("sidc")
        self.assertEqual(c["overhead"], core.OVERHEAD_MAX_TOKENS)
        e = engine.Engine.__new__(engine.Engine)
        e.sid = "sidc"
        self.assertEqual(engine.Engine.overhead_hint(e), core.OVERHEAD_MAX_TOKENS)

    def test_no_calibration_gives_none(self):
        e = engine.Engine.__new__(engine.Engine)
        e.sid = "nosuch"
        self.assertIsNone(engine.Engine.overhead_hint(e))

    def test_small_real_overhead_stored_as_is(self):
        with open(self.path, "a") as f:
            f.write(assistant_line(400000))
        engine.write_state("sidd", verify={"pre": 900000, "est_graft": 380000, "overhead_used": 20000, "est_written": 0, "new_vol_tokens": 0, "mode": "ratio", "done": False})
        hook.verify_graft("sidd", engine.read_state("sidd"), self.path)
        self.assertEqual(engine.read_calib("sidd")["overhead"], 40000)


if __name__ == "__main__":
    unittest.main()
