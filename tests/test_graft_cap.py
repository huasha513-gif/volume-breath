#!/usr/bin/env python3
"""0.2.10 切点按接回后总量算(graft_cap): 合成小会话, 不调模型、不碰 tmux。跑法: python3 tests/test_graft_cap.py"""
import datetime
import json
import os
import sys
import tempfile
import unittest
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import core  # noqa: E402


def build(path, gaps_min, per_turn=2000):
    """每一句对方的话(第 i 句离上一句 gaps_min[i] 分钟)后面跟一条我的回复, 每条回复让用量涨 per_turn."""
    rows, parent, usage = [], None, 5000
    t = datetime.datetime(2026, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc)
    for i, g in enumerate(gaps_min):
        t += datetime.timedelta(minutes=g)
        ts = t.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        u = str(uuid.uuid4())
        rows.append({"parentUuid": parent, "isSidechain": False, "type": "user", "uuid": u, "timestamp": ts, "sessionId": "s", "cwd": "/x",
                     "version": "2.1.281", "message": {"role": "user", "content": f"第{i}句，这一句写得长一点，好当一段完整的话。"}})
        parent = u
        usage += per_turn
        u = str(uuid.uuid4())
        rows.append({"parentUuid": parent, "isSidechain": False, "type": "assistant", "uuid": u, "timestamp": ts, "sessionId": "s", "cwd": "/x",
                     "version": "2.1.281", "message": {"role": "assistant", "model": "m", "id": f"m{i}",
                                                       "content": [{"type": "text", "text": "回" * (per_turn * 2)}],
                                                       "usage": {"input_tokens": usage, "output_tokens": 300}}})
        parent = u
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


class GraftCap(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="vb_cap_")
        self.p = os.path.join(self.d, "s.jsonl")
        core.set_dialect(core.Dialect())
        core.DROP_OPEN_PACK = core.DROP_PROBE = core.CUT_TIERS = True

    def plan(self, gaps, keep, **kw):
        build(self.p, gaps)
        s = core.Session(self.p)
        return s, core.plan_cut(s, keep, **kw)

    def head_is_hers(self, s, p):
        self.assertIsNotNone(core.her_time(s.recs[p["head_uuid"]]), "头必须是对方完整一句话的开头")
        self.assertTrue(p["head_is_hers"])

    def test_cap_limits_kept_amount(self):
        gaps = [5] * 100                       # 没有换话题处, 只有"对方一句完整话的开头"
        s, p = self.plan(gaps, 60000, graft_cap=90000, recall_est=10000, pack_est=10000, overhead=0)
        self.assertEqual(p["allowed_keep"], 70000)
        self.assertLessEqual(p["est_keep"], 70000)
        self.assertEqual(p["cut_kind"], "sentence")
        self.head_is_hers(s, p)
        self.assertEqual(p["est_graft"], p["est_keep"] + 20000)

    def test_without_cap_old_reach_is_unchanged_in_tier_and_derived_cap_is_logged(self):
        s, p = self.plan([5] * 100, 60000, recall_est=10000, pack_est=10000)
        self.assertEqual(p["allowed_keep"], int(core.GRAFT_OVER_DEFAULT * 60000))
        self.assertLessEqual(p["est_keep"], p["allowed_keep"])
        self.assertIn("没配 graft_cap", p["graft_cap_src"])

    def test_topic_gap_preferred_when_it_fits(self):
        gaps = [5] * 100
        gaps[70] = 60                          # 一个换话题处: 离末尾约 30 句 × 2000 = 6 万
        s, p = self.plan(gaps, 60000, graft_cap=200000, recall_est=10000, pack_est=10000)
        self.assertEqual(p["cut_kind"], "topic")
        self.head_is_hers(s, p)

    def test_topic_gap_too_big_for_cap_is_skipped(self):
        gaps = [5] * 100
        gaps[40] = 60                          # 换话题处太远(留量约 12 万), 超过可留上限 7 万
        s, p = self.plan(gaps, 60000, graft_cap=90000, recall_est=10000, pack_est=10000)
        self.assertNotEqual(p["cut_kind"], "topic")
        self.assertLessEqual(p["est_keep"], 70000)
        self.head_is_hers(s, p)

    def test_day_gap_preferred_over_topic(self):
        gaps = [5] * 100
        gaps[60] = 6 * 60                      # 日界(隔 6 小时)
        gaps[80] = 60
        s, p = self.plan(gaps, 60000, graft_cap=300000, recall_est=10000, pack_est=10000)
        self.assertEqual(p["cut_kind"], "day")

    def test_cap_too_small_lifts_to_lower_band(self):
        s, p = self.plan([5] * 100, 60000, graft_cap=30000, recall_est=10000, pack_est=10000)
        self.assertEqual(p["allowed_keep"], int(core.CUT_BAND[0] * 60000))
        self.assertIn("太小", p["graft_cap_src"])

    def test_never_splits_a_sentence_over_many_cases(self):
        for keep, cap in ((20000, 40000), (60000, 100000), (100000, 150000)):
            s, p = self.plan([3, 7, 5, 40, 5, 5, 30, 5] * 15, keep, graft_cap=cap, recall_est=8000, pack_est=8000)
            self.head_is_hers(s, p)

    def test_pinned_head_ignores_cap(self):
        build(self.p, [5] * 100)
        s = core.Session(self.p)
        ch = s.chain()
        pin = ch[100]
        p = core.plan_cut(s, 60000, head_uuid=pin, graft_cap=50000, recall_est=1, pack_est=1)
        self.assertEqual(p["head_uuid"], pin)
        self.assertEqual(p["cut_kind"], "pinned")

    def test_estimators_on_session_without_recall_or_pack(self):
        build(self.p, [5] * 10)
        s = core.Session(self.p)
        ch = s.chain()
        self.assertEqual(core.estimate_recall(s, ch), core.NEW_VOL_TOKENS)
        recs = [s.recs[u] for u in ch]
        self.assertEqual(core.estimate_pack(recs, [0] * len(recs)), core.PACK_FALLBACK_TOKENS)


if __name__ == "__main__":
    unittest.main()
