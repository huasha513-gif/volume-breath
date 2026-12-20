#!/usr/bin/env python3
"""0.2.25 体检: 四样不对劲各自报不报 / 记一行、数连续几回 / 接回纸条最前面那一段 / 用量那一张 / 撞墙巡查带上会话的配置。只用假窗和临时目录。"""
import json
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import config  # noqa: E402
import core  # noqa: E402
import engine  # noqa: E402
import hook  # noqa: E402
import vb_health as H  # noqa: E402
import vb_notes as N  # noqa: E402

CFG = {k: config.DEFAULTS[k] for k in config.DEFAULTS}
CFG["verify_usage"] = "latest"      # 0.2.32 起缺省 first; 这些单测桩的是 last_usage


class Pure(unittest.TestCase):
    def test_defaults(self):
        self.assertIs(CFG["health_check"], True)
        self.assertEqual((CFG["health_archive_fail_runs"], CFG["health_usage_over"], CFG["health_think_share"]), (2, 0.10, 0.10))
        self.assertEqual(H.active_limit(CFG), CFG["archive_full_keep"] + 3)
        self.assertEqual(H.active_limit({**CFG, "health_active_max": 9}), 9)

    def test_nothing_wrong_is_silent(self):
        self.assertEqual(H.lead_items(CFG, history=[], archive={"ok": True, "pick": [3]}, active_normal=4, think_share=0.02), [])
        self.assertEqual(H.lead_items(CFG, history=[], archive=None, active_normal=0), [])

    def test_archive_fail_streak(self):
        fail = {"ok": False, "why": "目录没编成"}
        self.assertEqual(H.lead_items(CFG, history=[], archive=fail, active_normal=3), [])                       # 头一回不报
        got = H.lead_items(CFG, history=[{"archive_failed": False}, {"archive_failed": True}], archive=fail, active_normal=3)
        self.assertEqual(len(got), 1)
        self.assertIn("连续 2 回没归成", got[0])
        self.assertIn("目录没编成", got[0])
        self.assertEqual(H.fail_streak([{"archive_failed": True}] * 6, True), 7)
        self.assertEqual(H.fail_streak([{"archive_failed": True}], False), 0)                                    # 这回归成了就清零
        self.assertEqual(H.lead_items({**CFG, "health_archive_fail_runs": 0}, history=[{"archive_failed": True}], archive=fail), [])

    def test_too_many_active(self):
        got = H.lead_items(CFG, active_normal=CFG["archive_full_keep"] + 4)
        self.assertEqual(len(got), 1)
        self.assertIn("现役卷有", got[0])
        self.assertEqual(H.lead_items(CFG, active_normal=CFG["archive_full_keep"] + 3), [])

    def test_thinking_share(self):
        got = H.lead_items(CFG, think_share=0.12, think_est=21000)
        self.assertEqual(len(got), 1)
        self.assertIn("12%", got[0])
        self.assertIn("21000", got[0])
        self.assertEqual(H.lead_items(CFG, think_share=0.09), [])

    def test_missing_named(self):
        got = H.lead_items(CFG, missing=[{"vol": 34, "k": 2}, {"vol": 36, "k": 20}], gap_where="/x/gap_pending.md")
        self.assertIn("卷 34 第 2 件、卷 36 第 20 件", got[0])
        self.assertIn("卷照样归档了", got[0])
        self.assertIn("/x/gap_pending.md", got[0])

    def test_usage_problem(self):
        self.assertEqual(H.usage_problem(430000, 420000, 500000, 0.10), "")
        self.assertIn("多出 14%", H.usage_problem(480000, 420000, None, 0.10))
        self.assertIn("目标上限 400000", H.usage_problem(456998, 448983, 400000, 0.10))
        self.assertEqual(H.usage_problem(None, 1, 1), "")
        self.assertEqual(H.usage_problem(500, 0, None, 0.1), "")

    def test_file_roundtrip(self):
        d = tempfile.mkdtemp()
        self.assertEqual(H.load(d), [])
        H.append(d, {"archive_failed": True, "n": 1})
        with open(os.path.join(d, H.FILE), "a") as f:
            f.write("坏行\n")
        H.append(d, {"archive_failed": False, "n": 2})
        self.assertEqual([r["n"] for r in H.load(d)], [1, 2])

    def test_notes_render_start_with_program_prefix(self):
        t = N.render("health", None, n=2, items=H.numbered(["甲", "乙"]))
        self.assertTrue(t.startswith("【呼吸·体检】"))
        self.assertIn("①甲；\n②乙；", t)
        u = N.render("health_usage", None, real=1, why="w", run_dir="/r")
        self.assertTrue(u.startswith("【呼吸·体检】"))
        self.assertNotIn("{", t + u)


class Thinking(unittest.TestCase):
    def setUp(self):
        for k, v in (("TOKEN_ESTIMATOR", "flat"), ("THINK_DEDUCT", "share")):
            pt = mock.patch.object(core, k, v)
            pt.start()
            self.addCleanup(pt.stop)

    def test_lean_counts_thinking_and_stats(self):
        d = {"uuid": "a", "type": "assistant", "message": {"model": "m", "content": [
            {"type": "thinking", "thinking": "想" * 50, "signature": "s" * 50}, {"type": "text", "text": "好"}], "usage": {}}}
        r = core._lean(d, 0)
        self.assertTrue(0 < r["think"] < r["chars"])
        self.assertNotIn("think", core._lean({"uuid": "b", "type": "assistant", "message": {"model": "m", "content": [{"type": "text", "text": "好"}]}}, 1))
        run = core.Run.__new__(core.Run)
        run.log = lambda *_: None
        run.sess = types.SimpleNamespace(recs={"u": {"chars": 100}, "a": r, "p": {"chars": 9999, "think": 9999, "drop": "pack"}})
        run.plan_chain = ["x", "u", "a", "p"]
        run.p = {"head_pos": 1, "est_keep": 1000}
        run.think_stats()
        want = r["think"] / (100 + r["chars"])
        self.assertAlmostEqual(run.p["think_share"], round(want, 4))
        self.assertEqual(run.p["think_est"], int(1000 * want / (1.0 - want)))     # 0.2.27: 估量缺省不算思考块, 这里量的是扣掉了多少
        self.assertIs(run.p["think_counted"], False)


class InEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["VOLUME_BREATH_HOME"] = os.path.join(self.tmp, "vb")

    def fake(self, **kw):
        said = []
        e = types.SimpleNamespace(
            cfg=dict(CFG, wait_reply_s=0), path=__file__, pane="%9", sid="s", forced=None, logs=[], dir=self.tmp, new_vol=7,
            result={"archive": None}, vols=types.SimpleNamespace(dir=os.path.join(self.tmp, "vols")), entries=[{"vol": 1, "kind": "legacy"}],
            block_info={"vols": [1, 5, 6, 7], "est_tokens": 100}, p={"think_share": 0.0, "think_est": 0, "est_keep": 10, "est_graft": 20},
            outbox=types.SimpleNamespace(items=[], put=lambda t, **k: said.append(t), flush=lambda: None), said=said)
        e.log = e.logs.append
        e.graft_text = lambda kind, **k: "【呼吸·完成】接回了"
        e.words_note = lambda: ""
        e.gap_where = lambda: "/g/gap_pending.md"
        for name in ("health_inputs", "health_record", "health_lead", "health_usage_check"):
            setattr(e, name, types.MethodType(getattr(engine.Engine, name), e))
        for k, v in kw.items():
            setattr(e, k, v)
        return e

    def run_done(self, e):
        with mock.patch.object(time, "sleep", lambda s: None), mock.patch.object(engine, "idle_clean", lambda p: (True, "")), \
                mock.patch.object(engine.vb_audit, "clear_signals", lambda sid: None):
            engine.Engine.deliver_done(e)

    def test_healthy_breath_note_unchanged(self):
        e = self.fake()
        e.health_record()
        self.run_done(e)
        self.assertEqual(e.said, ["【呼吸·完成】接回了"])
        self.assertEqual(len(H.load(e.vols.dir)), 1)

    def test_second_failed_archive_puts_health_first(self):
        e = self.fake(result={"archive": {"ok": False, "why": "卡住了"}})
        e.health_record()
        self.run_done(e)
        self.assertEqual(e.said, ["【呼吸·完成】接回了"])          # 头一回没归成: 记一行, 不报
        e2 = self.fake(result={"archive": {"ok": False, "why": "卡住了"}})
        e2.health_record()
        self.run_done(e2)
        self.assertTrue(e2.said[0].startswith("【呼吸·体检】"))
        self.assertIn("连续 2 回没归成", e2.said[0])
        self.assertTrue(e2.said[0].endswith("【呼吸·完成】接回了"))
        self.assertEqual([r["archive_failed"] for r in H.load(e2.vols.dir)], [True, True])
        e3 = self.fake(result={"archive": {"ok": True, "pick": [5]}})
        e3.health_record()
        self.run_done(e3)
        self.assertEqual(e3.said, ["【呼吸·完成】接回了"])          # 归成了: 不再报

    def test_missing_and_thinking_and_switch_off(self):
        e = self.fake(archive_missing=[{"vol": 5, "k": 3}], p={"think_share": 0.2, "think_est": 2, "est_keep": 10, "est_graft": 20})
        e.health_record()
        self.run_done(e)
        self.assertIn("这回程序自己查出 2 处不对劲", e.said[0])
        self.assertIn("卷 5 第 3 件", e.said[0])
        e = self.fake(archive_missing=[{"vol": 5, "k": 3}], cfg=dict(CFG, wait_reply_s=0, health_check=False))
        self.run_done(e)
        self.assertEqual(e.said, ["【呼吸·完成】接回了"])

    def test_usage_note_after_reply(self):
        e = self.fake(result={"archive": None, "verify": {"est_graft": 448983, "graft_cap": 400000}})
        with mock.patch.object(engine, "last_usage", lambda p: 456998), mock.patch.object(time, "sleep", lambda s: None):
            e.health_usage_check()
        self.assertEqual(len(e.said), 1)
        self.assertTrue(e.said[0].startswith("【呼吸·体检】接回后头一次请求的真用量是 456998"))
        e = self.fake(result={"archive": None, "verify": {"est_graft": 448983, "graft_cap": 500000}})
        with mock.patch.object(engine, "last_usage", lambda p: 456998):
            e.health_usage_check()
        self.assertEqual(e.said, [])

    def test_hook_verify_mentions_fat_graft(self):
        sid = "sid-h"
        st = {"verify": {"pre": 900000, "est_graft": 300000, "est_written": 500000, "new_vol_tokens": 10000, "mode": "expect", "done": False,
                         "graft_cap": 350000, "usage_over": 0.10}}
        with mock.patch.object(hook, "last_usage", lambda p: 380000):
            msg = hook.verify_graft(sid, st, "/x")
        self.assertIn("【呼吸·核过了】", msg)
        self.assertIn("【呼吸·体检】", msg)
        st["verify"]["graft_cap"] = None
        st["verify"]["est_graft"] = 375000
        with mock.patch.object(hook, "last_usage", lambda p: 380000):
            self.assertNotIn("体检", hook.verify_graft(sid, st, "/x"))


class WallwatchConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["VOLUME_BREATH_HOME"] = os.path.join(self.tmp, "vb")
        self.keep = os.environ.pop("VOLUME_BREATH_CONFIG", None)
        self.path = os.path.join(self.tmp, "s.jsonl")
        open(self.path, "w").close()

    def tearDown(self):
        os.environ.pop("VOLUME_BREATH_CONFIG", None)
        if self.keep is not None:
            os.environ["VOLUME_BREATH_CONFIG"] = self.keep

    def test_seen_records_config_and_wallwatch_uses_it(self):
        os.environ["VOLUME_BREATH_CONFIG"] = "/cfg/door_a.json"
        engine.mark_seen("sid-a", self.path, "/cwd", "%1")
        os.environ.pop("VOLUME_BREATH_CONFIG")
        engine.mark_seen("sid-b", self.path, "/cwd", "%2")
        rec = json.load(open(os.path.join(engine.seen_dir(), "sid-a.json")))
        self.assertEqual(rec["config"], "/cfg/door_a.json")
        got = {}
        os.environ["VOLUME_BREATH_CONFIG"] = "/cfg/global.json"
        n = engine.wallwatch(spawn=lambda sid, path, cwd, pane: got.__setitem__(sid, os.environ.get("VOLUME_BREATH_CONFIG")),
                             wall=lambda pane, path: True, log=lambda *_: None)
        self.assertEqual(n, 2)
        self.assertEqual(got, {"sid-a": "/cfg/door_a.json", "sid-b": "/cfg/global.json"})
        self.assertEqual(os.environ.get("VOLUME_BREATH_CONFIG"), "/cfg/global.json")       # 起完还原

    def test_seen_refreshes_when_config_changes(self):
        engine.mark_seen("sid-c", self.path, "/cwd", "%3", now=1000.0)
        os.environ["VOLUME_BREATH_CONFIG"] = "/cfg/new.json"
        engine.mark_seen("sid-c", self.path, "/cwd", "%3", now=1001.0)
        self.assertEqual(json.load(open(os.path.join(engine.seen_dir(), "sid-c.json")))["config"], "/cfg/new.json")


if __name__ == "__main__":
    unittest.main()
