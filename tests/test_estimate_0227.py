#!/usr/bin/env python3
"""0.2.27: 估"留下的原话"不算思考块(重新读档后不再送) / 接回那一刻按真要接回去的回忆块重估总量 / 体检那条只在老口径下报。只用假数据。"""
import os
import sys
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import config  # noqa: E402
import core  # noqa: E402
import engine  # noqa: E402
import vb_health as H  # noqa: E402

CFG = dict(config.DEFAULTS)


class KeepEstimates(unittest.TestCase):
    RECS = [{"chars": 100}, {"chars": 200, "think": 150}, {"chars": 50, "think": 50}, {"chars": 80, "drop": "pack", "think": 10}, {"chars": 0, "think": 5}]
    EST = [10.0, 40.0, 8.0, 30.0, 2.0]

    def test_default_excludes_thinking_share(self):
        self.assertIs(config.DEFAULTS["count_thinking"], False)
        self.assertIs(core.COUNT_THINKING, False)
        got = core.keep_estimates(self.RECS, self.EST)
        self.assertEqual(got, [10.0, 10.0, 0.0, 0.0, 0.0])      # 第 2 条四分之三是思考; 第 3 条全是思考; 开场包照旧不算; 字数为 0 的不出负数

    def test_old_behaviour_by_switch(self):
        with mock.patch.object(core, "COUNT_THINKING", True):
            self.assertEqual(core.keep_estimates(self.RECS, self.EST), [10.0, 40.0, 8.0, 0.0, 2.0])

    def test_engine_applies_config(self):
        keep = core.COUNT_THINKING
        try:
            engine.apply_core_config(dict(CFG, count_thinking=True))
            self.assertIs(core.COUNT_THINKING, True)
            engine.apply_core_config(dict(CFG))
            self.assertIs(core.COUNT_THINKING, False)
        finally:
            core.COUNT_THINKING = keep

    def test_no_thinking_means_no_change(self):
        recs = [{"chars": 10}, {"chars": 20}]
        self.assertEqual(core.keep_estimates(recs, [1.0, 2.0]), [1.0, 2.0])


class ThinkStats(unittest.TestCase):
    def run_stats(self, counted):
        run = core.Run.__new__(core.Run)
        run.logs = []
        run.log = run.logs.append
        run.sess = types.SimpleNamespace(recs={"u": {"chars": 100}, "a": {"chars": 100, "think": 50}})
        run.plan_chain = ["x", "u", "a"]
        run.p = {"head_pos": 1, "est_keep": 3000}
        with mock.patch.object(core, "COUNT_THINKING", counted):
            run.think_stats()
        return run

    def test_not_counted_reports_what_was_left_out(self):
        r = self.run_stats(False)
        self.assertEqual((r.p["think_share"], r.p["think_counted"]), (0.25, False))
        self.assertEqual(r.p["think_est"], 1000)                 # est_keep 3000 是扣掉以后的; 扣掉的 = 3000×0.25/0.75
        self.assertIn("没算它们", r.logs[0])

    def test_counted_reports_what_is_inflated(self):
        r = self.run_stats(True)
        self.assertEqual((r.p["think_est"], r.p["think_counted"]), (750, True))
        self.assertIn("估量算了它们", r.logs[0])


class Health(unittest.TestCase):
    def test_thinking_item_only_when_counted(self):
        self.assertEqual(H.lead_items(CFG, think_share=0.13, think_est=20091, think_counted=False), [])
        self.assertEqual(len(H.lead_items(CFG, think_share=0.13, think_est=20091, think_counted=True)), 1)

    def test_engine_passes_flag(self):
        e = types.SimpleNamespace(result={}, block_info={"vols": [1, 2]}, entries=[], p={"think_share": 0.13, "think_est": 5, "think_counted": False})
        h = engine.Engine.health_inputs(e)
        self.assertIs(h["think_counted"], False)
        self.assertEqual(H.lead_items(CFG, **h), [])


class EstGraftNow(unittest.TestCase):
    def fake(self, p, block):
        e = types.SimpleNamespace(p=p, block_info={"est_tokens": block} if block is not None else None, logs=[])
        e.log = e.logs.append
        return e

    def test_uses_real_block_not_plan_time_guess(self):
        # 12-19 那回的数: 开工时照旧块估 195112, 真接回去的块 110250
        p = {"est_keep": 156606, "recall_est": 195112, "pack_est": 90478, "est_graft": 442196}
        e = self.fake(p, 110250)
        self.assertEqual(engine.Engine.est_graft_now(e, 7665), 156606 + 7665 + 110250 + 90478)
        self.assertIn("重估", e.logs[0])

    def test_falls_back_to_plan_estimate(self):
        p = {"est_keep": 10, "recall_est": 5, "pack_est": 3, "est_graft": 18}
        self.assertEqual(engine.Engine.est_graft_now(self.fake(p, None), 2), 20)
        self.assertEqual(engine.Engine.est_graft_now(self.fake({"est_graft": 18}, 7), 2), 20)     # 老的 plan 里没有 recall_est


if __name__ == "__main__":
    unittest.main()
