#!/usr/bin/env python3
"""0.2.56 撞墙那一类: 地标增量/周记/月记挪到接回以后补(defer_extras); 开始线按窗口和实测增长自动往前挪(trigger_auto_reserve);
卷还没写好就撞墙先告诉对方一声. 合成数据、临时目录, 不调模型、不碰 tmux. 跑法: python3 tests/test_wall_defer_1227.py"""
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
import vb_audit as A  # noqa: E402
import vb_session as S  # noqa: E402


class Home(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vb_wall_")
        self.env = mock.patch.dict(os.environ, {"VOLUME_BREATH_HOME": os.path.join(self.tmp, "vb")})
        self.env.start()

    def tearDown(self):
        self.env.stop()


class AutoTrigger(Home):
    def test_defaults_on(self):
        c = config.load(self.tmp)
        self.assertTrue(c["defer_extras"])
        self.assertTrue(c["trigger_auto_reserve"])

    def test_no_measurement_keeps_configured_line(self):
        self.assertEqual(engine.auto_trigger({"trigger_tokens": 210000, "window_tokens": 242000, "trigger_auto_reserve": True}, ("s1",)), (210000, ""))

    def test_small_window_moves_line_forward(self):
        engine.write_calib("s1", grown=28789)
        line, why = engine.auto_trigger({"trigger_tokens": 210000, "window_tokens": 242000, "trigger_auto_reserve": True}, ("s1",))
        self.assertEqual(line, int(242000 * 0.92) - int(28789 * 1.5))
        self.assertIn("往前挪", why)

    def test_big_window_unchanged(self):
        engine.write_calib("s2", grown=24150)
        self.assertEqual(engine.auto_trigger({"trigger_tokens": 880000, "trigger_auto_reserve": True}, ("s2",))[0], 880000)

    def test_reserve_capped_at_thirty_percent(self):
        engine.write_calib("s3", grown=500000)
        self.assertEqual(engine.auto_trigger({"trigger_tokens": 176000, "window_tokens": 200000, "trigger_auto_reserve": True}, ("s3",))[0], 184000 - 60000)

    def test_switch_off(self):
        engine.write_calib("s4", grown=60000)
        self.assertEqual(engine.auto_trigger({"trigger_tokens": 176000, "window_tokens": 200000, "trigger_auto_reserve": False}, ("s4",))[0], 176000)

    def test_door_key_used_when_session_unmeasured(self):
        engine.write_calib("door_x", grown=40000)
        line, _ = engine.auto_trigger({"trigger_tokens": 176000, "window_tokens": 200000, "trigger_auto_reserve": True}, ("new_sid", lambda: "door_x"))
        self.assertEqual(line, 184000 - 60000)

    def test_floor(self):
        self.assertEqual(engine.auto_floor({"trigger_tokens": 176000, "window_tokens": 200000}), 124000)
        self.assertEqual(engine.auto_floor({"trigger_tokens": 880000}), 620000)

    def test_lite_like_config_moves_earlier_after_one_measure(self):
        engine.write_calib("lite", grown=20000)
        line, _ = engine.auto_trigger({"trigger_tokens": 170000, "trigger_auto_reserve": True}, ("lite",))
        self.assertEqual(line, int(int(170000 / 0.88) * 0.92) - 30000)
        self.assertLess(line, 170000)


class ExtrasBusy(Home):
    def test_alive_pid_is_busy(self):
        self.assertTrue(engine.extras_busy({"extras_pid": os.getpid()}))
        self.assertFalse(engine.extras_busy({"extras_pid": None}))
        self.assertFalse(engine.extras_busy({}))


class DoWorkOrder(unittest.TestCase):
    def run_work(self, defer):
        r = core.Run.__new__(core.Run)
        r.args = types.SimpleNamespace(defer_extras=defer, dry_run=False)
        calls = []
        for n in ("stage_new_volume", "todo_gap_check", "plan_landmarks", "plan_archive", "weekly_step", "rollup_step"):
            setattr(r, n, (lambda n: lambda *a: calls.append(n))(n))
        r.write_body = lambda: calls.append("write_body") or "body"
        r.log = lambda *_: None
        core.Run.do_work(r)
        return calls

    def test_defer_skips_weekly_and_rollup(self):
        self.assertEqual(self.run_work(True), ["write_body", "stage_new_volume", "todo_gap_check", "plan_landmarks", "plan_archive"])

    def test_old_order_when_off(self):
        self.assertEqual(self.run_work(False)[-2:], ["weekly_step", "rollup_step"])


class DeferredExtras(unittest.TestCase):
    def test_landmarks_committed_and_fingerprint_updated(self):
        root = tempfile.mkdtemp(prefix="vb_wall_vols_")
        vols = core.Volumes(root, "door")
        os.makedirs(vols.dir, exist_ok=True)
        with open(vols.landmarks_path, "w", encoding="utf-8") as f:
            f.write("- 旧的一行 · 卷1第1段\n")
        meta = {"landmarks_sha256": core.sha256_text("- 旧的一行 · 卷1第1段\n")}
        with open(vols.meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f)
        vols = core.Volumes(root, "door")
        r = core.Run.__new__(core.Run)
        r.args = types.SimpleNamespace(defer_extras=True, dry_run=False, no_landmarks=False)
        r.vols, r.files, r.result = vols, {}, {}
        r.landmarks_text = "- 旧的一行 · 卷1第1段\n"
        r.lm_add_pick = [{"vol": 2}]
        r.reseeded = False
        r.log = lambda *_: None
        r.lm_lines = lambda: ["- 旧的一行 · 卷1第1段"]
        r.lm_add_room = lambda have: 500
        r.pick_landmarks = lambda pick, have, room, tag: ["- 新的一行 · 卷2第3段"]

        def add(lines):
            r.landmarks_text = "- 旧的一行 · 卷1第1段\n" + "\n".join(lines) + "\n"
            r.files["landmarks.md"] = r.landmarks_text
        r.add_landmarks = add
        seen = []
        r.weekly_step = lambda: seen.append("weekly")
        r.rollup_step = lambda: seen.append("rollup")
        core.Run.run_deferred_extras(r)
        self.assertEqual(seen, ["weekly", "rollup"])
        with open(vols.landmarks_path, encoding="utf-8") as f:
            self.assertIn("新的一行", f.read())
        with open(vols.meta_path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["landmarks_sha256"], core.sha256_text(r.landmarks_text))
        self.assertNotIn("情感地标 landmarks.md 被动过", core.Volumes(root, "door").verify())
        self.assertTrue(r.result["deferred_extras"]["landmarks"])

    def test_nothing_changed_writes_nothing(self):
        root = tempfile.mkdtemp(prefix="vb_wall_vols_")
        vols = core.Volumes(root, "door")
        r = core.Run.__new__(core.Run)
        r.args = types.SimpleNamespace(defer_extras=True, dry_run=False, no_landmarks=False)
        r.vols, r.files, r.result, r.landmarks_text = vols, {}, {}, None
        r.reseeded = False
        r.log = lambda *_: None
        r.weekly_step = r.rollup_step = lambda: None
        core.Run.run_deferred_extras(r)
        self.assertFalse(os.path.exists(vols.landmarks_path))


    def test_deferred_reseed_runs_after_graft_and_records_rule(self):
        root = tempfile.mkdtemp(prefix="vb_wall_vols_")
        vols = core.Volumes(root, "door")
        os.makedirs(vols.dir, exist_ok=True)
        with open(vols.meta_path, "w", encoding="utf-8") as f:
            json.dump({"landmarks_sha256": None, "landmark_rule_sha256": "old"}, f)
        vols = core.Volumes(root, "door")
        r = core.Run.__new__(core.Run)
        r.args = types.SimpleNamespace(defer_extras=True, dry_run=False, no_landmarks=False, reseed_landmarks=False)
        r.vols, r.files, r.result, r.landmarks_text, r.reseeded = vols, {}, {}, None, False
        r.landmark_rule_sha = "newrule"
        r.log = lambda *_: None
        core.Run.plan_landmarks(r)
        self.assertEqual(r.lm_reseed_why, "卷册里还没有地标")
        self.assertFalse(r.reseeded)

        def reseed(why):
            r.reseeded = True
            r.landmarks_text = "- 挑出来的 · 卷1第2段\n"
            r.files["landmarks.md"] = r.landmarks_text
        r.reseed_landmarks = reseed
        r.lm_add_pick = [{"vol": 1}]
        r.pick_landmarks = lambda *a: self.fail("重挑过就不再从归档卷加")
        r.weekly_step = r.rollup_step = lambda: None
        core.Run.run_deferred_extras(r)
        with open(vols.meta_path, encoding="utf-8") as f:
            m = json.load(f)
        self.assertEqual(m["landmark_rule_sha256"], "newrule")
        self.assertEqual(m["landmarks_sha256"], core.sha256_text("- 挑出来的 · 卷1第2段\n"))


class WallBeforeReady(Home):
    def test_tells_her_once_and_keeps_waiting(self):
        path = os.path.join(self.tmp, "s.jsonl")
        with open(path, "w") as f:
            f.write("{}\n")
        c = config.load(self.tmp)
        c.update(reach_text_s=10 ** 6, reach_call_s=10 ** 6, fallback_tokens=0)
        told, dets = [], []
        e = types.SimpleNamespace(cfg=c, path=path, pane="%9", log=lambda *_: None, started=time.time() - 5, auditor=None,
                                  outbox=A.Outbox(lambda t: True), hw=S.HumanWatch(path, offset=0))
        e.window_compacted = lambda: False
        e.pane_alive = lambda: True
        e.audit_hold = lambda: False
        e.fork_done = lambda: None
        e.released = lambda: False
        e.reach_step = e.fallback_step = lambda *a: None
        e.pane_hit_wall = lambda: True
        e.notify = lambda step, extra="": told.append(step)
        e.detour = lambda kind, text, need=False: dets.append(kind)
        e.st = lambda **kw: None
        n = {"i": 0}
        t = [1000.0]

        def sl(_):
            n["i"] += 1
            t[0] += 20
            if n["i"] > 6:
                raise RuntimeError("还在等")
        with mock.patch.object(time, "sleep", sl), mock.patch.object(time, "time", lambda: t[0]):
            with self.assertRaises(RuntimeError):
                engine.Engine.wait_both(e)
        self.assertEqual(told, ["撞墙"])
        self.assertEqual(dets, ["写卷时撞墙"])


if __name__ == "__main__":
    unittest.main()
