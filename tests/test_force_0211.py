#!/usr/bin/env python3
"""0.2.11: 用量算上那一轮写出来的 / 强制线(force_tokens) / 撞墙(Context limit reached)直接接 / 接回后接着等核账兵 —— 只用假窗和临时目录."""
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
import doctor  # noqa: E402
import engine  # noqa: E402
import vb_audit as A  # noqa: E402
import vb_session as S  # noqa: E402


def assistant_line(inp, out=0):
    return json.dumps({"type": "assistant", "message": {"model": "claude-x", "usage": {"input_tokens": inp, "output_tokens": out}}}) + "\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"VOLUME_BREATH_HOME": os.path.join(self.tmp, "vb"),
                                                "CLAUDE_CONFIG_DIR": os.path.join(self.tmp, "cc")})
        self.env.start()
        os.makedirs(os.environ["CLAUDE_CONFIG_DIR"])
        self.path = os.path.join(self.tmp, "s.jsonl")
        with open(self.path, "w") as f:
            f.write("{}\n")

    def tearDown(self):
        self.env.stop()

    def append(self, line):
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line)

    def fake(self, **cfg):
        c = config.load(self.tmp)
        c.update(cfg)
        said = []
        e = types.SimpleNamespace(
            cfg=c, path=self.path, pane="%9", log=lambda *_: None, started=time.time() - 5, auditor=None,
            fork_ready=False, fb_noted=False, fb_checked=0.0, said=said,
            outbox=A.Outbox(lambda t: said.append(t) or True), hw=S.HumanWatch(self.path, offset=0))
        e.force_line = types.MethodType(engine.Engine.force_line, e)
        e.pane_hit_wall = lambda: False
        e.notify = lambda *a, **k: False
        e.force_due = types.MethodType(engine.Engine.force_due, e)
        return e


class UsageCountsOutput(Base):
    def test_last_usage_adds_output_tokens(self):
        self.append(assistant_line(226000, 16600))
        self.assertEqual(S.last_usage(self.path), 242600)

    def test_no_output_field_is_input_only(self):
        self.append(json.dumps({"type": "assistant", "message": {"model": "m", "usage": {"input_tokens": 5000}}}) + "\n")
        self.assertEqual(S.last_usage(self.path), 5000)


class ForceDue(Base):
    def test_default_force_line_is_fallback(self):
        e = self.fake(fallback_tokens=230000, force_tokens=None)
        self.assertEqual(e.force_line(), 230000)
        e = self.fake(fallback_tokens=230000, force_tokens=240000)
        self.assertEqual(e.force_line(), 240000)
        e = self.fake(fallback_tokens=230000, force_tokens=0)
        self.assertEqual(e.force_line(), 0)

    def test_tokens_past_force_line(self):
        self.append(assistant_line(225000, 16000))
        e = self.fake(fallback_tokens=0, force_tokens=240000)
        due, why = e.force_due(100.0)
        self.assertTrue(due)
        self.assertIn("强制线", why)

    def test_input_only_would_miss_but_with_output_hits(self):
        self.append(assistant_line(232000, 9000))       # 只算送入的 23.2 万 < 24 万; 加上写出来的 24.1 万
        e = self.fake(fallback_tokens=0, force_tokens=240000)
        self.assertTrue(e.force_due(100.0)[0])

    def test_wall_text_forces_even_below_line(self):
        self.append(assistant_line(100000, 100))
        e = self.fake(fallback_tokens=0, force_tokens=240000)
        e.pane_hit_wall = lambda: True
        due, why = e.force_due(100.0)
        self.assertTrue(due)
        self.assertIn("Context limit reached", why)

    def test_neither_and_throttle(self):
        self.append(assistant_line(100000, 100))
        e = self.fake(fallback_tokens=0, force_tokens=240000)
        self.assertEqual(e.force_due(100.0), (False, ""))
        e.pane_hit_wall = lambda: True
        self.assertEqual(e.force_due(105.0), (False, ""))      # 10 秒内不再看
        self.assertTrue(e.force_due(111.0)[0])

    def test_pane_hit_wall_reads_screen(self):
        e = types.SimpleNamespace(pane="%9", path=os.path.join(tempfile.mkdtemp(), "none.jsonl"))   # 会话文件不在 = 当没写入
        with mock.patch.object(engine, "tmux", lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="x\n  ⎿  Context limit reached · /compact or /clear to continue\n")):
            self.assertTrue(engine.Engine.pane_hit_wall(e))
        with mock.patch.object(engine, "tmux", lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="普通的屏\n")):
            self.assertFalse(engine.Engine.pane_hit_wall(e))
        with mock.patch.object(engine, "tmux", lambda *a, **k: types.SimpleNamespace(returncode=1, stdout="")):
            self.assertFalse(engine.Engine.pane_hit_wall(e))


class WaitBothForced(Base):
    def wait_fake(self, *, hold, released, due):
        e = self.fake(reach_text_s=10 ** 6, reach_call_s=10 ** 6, fallback_tokens=0)
        e.window_compacted = lambda: False
        e.pane_alive = lambda: True
        e.audit_hold = lambda: hold
        e.fork_done = lambda: {"ok": True}
        e.fork = {"chars": 1}
        e.new_vol = 1
        e.sts = []
        e.st = lambda **kw: e.sts.append(kw)
        e.reach_step = lambda *a: None
        e.fallback_step = lambda *a: None
        e.released = lambda: released
        e.force_due = lambda now: due
        return e

    def run_wait(self, e, max_loops=50):
        n = {"i": 0}

        def sl(_):
            n["i"] += 1
            if n["i"] > max_loops:
                raise RuntimeError("还在等")
        with mock.patch.object(time, "sleep", sl):
            engine.Engine.wait_both(e)

    def test_forced_goes_on_without_release_or_audit(self):
        e = self.wait_fake(hold=True, released=False, due=(True, "用量 241000 到了强制线 240000"))
        self.run_wait(e)
        self.assertEqual(e.forced, "用量 241000 到了强制线 240000")
        self.assertTrue(any(k.get("forced") for k in e.sts))

    def test_not_forced_keeps_waiting(self):
        e = self.wait_fake(hold=True, released=False, due=(False, ""))
        with self.assertRaises(RuntimeError):
            self.run_wait(e, max_loops=5)
        self.assertIsNone(e.forced)

    def test_force_only_after_volume_written(self):
        e = self.wait_fake(hold=False, released=False, due=(True, "撞墙"))
        e.fork_done = lambda: None
        with self.assertRaises(RuntimeError):
            self.run_wait(e, max_loops=5)


class DrainAudit(Base):
    def test_waits_for_auditor_then_returns(self):
        e = self.fake()
        aud = types.SimpleNamespace(finished=False)
        ticks = {"n": 0}

        def hold():
            ticks["n"] += 1
            if ticks["n"] >= 3:
                aud.finished = True
            return not aud.finished
        e.auditor = aud
        e.audit_hold = hold
        with mock.patch.object(time, "sleep", lambda s: None):
            engine.Engine.drain_audit(e)
        self.assertTrue(aud.finished)
        self.assertGreaterEqual(ticks["n"], 3)

    def test_unstarted_auditor_is_started_after_forced_graft(self):
        e = self.fake()
        e.sid = "sidF"
        started = []
        aud = types.SimpleNamespace(finished=False, proc=None)

        def start(reason):
            started.append(reason)
            aud.proc = object()
            return True
        aud.start = start
        ticks = {"n": 0}

        def hold():
            ticks["n"] += 1
            if ticks["n"] >= 2:
                aud.finished = True
            return not aud.finished
        e.auditor = aud
        e.audit_hold = hold
        with mock.patch.object(time, "sleep", lambda s: None), mock.patch.object(engine.vb_audit, "mark_reported", lambda sid: None):
            engine.Engine.drain_audit(e)
        self.assertEqual(len(started), 1)
        self.assertTrue(aud.finished)

    def test_no_auditor_or_finished_returns_at_once(self):
        e = self.fake()
        e.audit_hold = lambda: self.fail("不该等")
        engine.Engine.drain_audit(e)
        e.auditor = types.SimpleNamespace(finished=True)
        engine.Engine.drain_audit(e)


class DoctorForceLine(Base):
    def test_doctor_text_mentions_force(self):
        src = open(os.path.join(ROOT, "lib", "doctor.py"), encoding="utf-8").read()
        self.assertIn("force_tokens", src)
        self.assertIn("Context limit reached", src)


if __name__ == "__main__":
    unittest.main()
