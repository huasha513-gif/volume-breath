#!/usr/bin/env python3
"""0.2.41: 挑 claude 程序 / 不认模型换程序 / 过兜底线先找一次 / 没成通知. 全用假程序和临时目录, 不碰真账本."""
import argparse
import os
import sys
import tempfile
import time
import unittest

HOME = tempfile.mkdtemp(prefix="vb_t0241_")
os.environ["VOLUME_BREATH_HOME"] = HOME
os.environ.pop("VOLUME_BREATH_CLAUDE", None)
LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib")
sys.path.insert(0, LIB)
import core  # noqa: E402
import engine  # noqa: E402
import vb_claude  # noqa: E402
import vb_flow  # noqa: E402
import vb_notes  # noqa: E402


def fake_claude(root, name, ver):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "claude")
    with open(p, "w") as f:
        f.write(f"#!/bin/sh\necho '{ver} (Claude Code)'\n")
    os.chmod(p, 0o755)
    return p


class Pick(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="vb_bins_")
        self.old = fake_claude(self.root, "old", "2.1.281")
        self.mid = fake_claude(self.root, "mid", "2.1.290")
        self.new = fake_claude(self.root, "new", "2.1.347")
        self.path = os.environ["PATH"]
        os.environ["PATH"] = os.path.dirname(self.old)
        self.pat = [os.path.join(self.root, "*", "claude")]

    def tearDown(self):
        os.environ["PATH"] = self.path

    def test_newest_when_not_pinned(self):
        p, note = vb_claude.resolve({"claude_bin": self.old, "claude_search": self.pat, "_user_keys": []})
        self.assertEqual(p, self.new)
        self.assertIn("2.1.347", note)

    def test_config_wins(self):
        p, _ = vb_claude.resolve({"claude_bin": self.old, "claude_search": self.pat, "_user_keys": ["claude_bin"]})
        self.assertEqual(p, self.old)

    def test_newer_than_respects_required(self):
        err = "does not support this model; version 2.1.300 or newer is required"
        self.assertEqual(vb_claude.newer_than(self.old, [], self.pat, err), self.new)
        self.assertIsNone(vb_claude.newer_than(self.new, [], self.pat, err))


ERR = "API Error: 400 Claude Code 2.1.281 does not support this model; version 2.1.290 or newer is required."


def make_run(bin_, search, ok_bins, fallback="claude-opus-5-5"):
    r = core.Run.__new__(core.Run)
    r.args = argparse.Namespace(write_retries=2, retry_wait=0, writer_fallback_model=fallback, claude_bin=bin_, claude_search=search)
    r.model, r.calls, r.result, used = "claude-fable-5-2[1m]", [], {}, []
    r.log = lambda m: None
    r.detour = lambda *a, **k: None

    def runner(run, tag, user, system=None, effort=None):
        used.append((run.args.claude_bin, run.model))
        ok = (run.args.claude_bin, run.model.split("[")[0]) in ok_bins or (None, run.model.split("[")[0]) in ok_bins
        return {"tag": tag, "ok": ok, "blocked": False, "text": "稿", "error": None if ok else ERR, "category": None}
    r.runner = runner
    return r, used


class Switch(Pick):
    def test_old_program_switches_to_new(self):
        r, used = make_run(self.old, self.pat, {(self.new, "claude-fable-5-2")})
        self.assertEqual(r.call("w_write", "x"), "稿")
        self.assertEqual([u[0] for u in used], [self.old, self.new])

    def test_no_program_knows_model_falls_back_to_other_model(self):
        r, used = make_run(self.old, self.pat, {(None, "claude-opus-5-5")})
        self.assertEqual(r.call("w_write", "x"), "稿")
        self.assertEqual(used[-1], (self.new, "claude-opus-5-5[1m]"))

    def test_all_fail_still_stops(self):
        r, used = make_run(self.old, self.pat, set(), fallback=None)
        with self.assertRaises(core.Blocked):
            r.call("w_write", "x")
        self.assertEqual(len(used), 4)          # 换程序那一回不算次数: 1 + 3


class _Box:
    def __init__(self):
        self.put_list = []

    def put(self, text, still_valid=None, on_sent=None, **kw):
        self.put_list.append(text() if callable(text) else text)
        if on_sent:
            on_sent()


class _Human:
    spoke = None

    def last_since(self, t):
        return self.spoke


def make_engine(use, **cfg):
    e = engine.Engine.__new__(engine.Engine)
    e.cfg = {"fallback_tokens": 900000, "trigger_tokens": 880000, "force_tokens": None, "fallback_reach_wait_s": 300, **cfg}
    e.path, e.sid, e.started, e.dir = "x", "s" * 8, time.time(), "/tmp/run"
    e.outbox, e.hw, e.logs = _Box(), _Human(), []
    e.log = e.logs.append
    e.tool_cmd = lambda s: "breath " + s
    e.fb_noted, e.fb_checked, e._late = False, 0.0, None
    e._use = use
    return e


class Late(unittest.TestCase):
    def setUp(self):
        self.real = engine.last_usage
        engine.last_usage = lambda p: self.use
        self.use = 909000
        self.reach = vb_flow.Reach()

    def tearDown(self):
        engine.last_usage = self.real

    def test_reach_first_then_fallback(self):
        e, now = make_engine(self.use), time.time()
        e.fallback_step(now, self.reach)
        self.assertEqual(len(e.outbox.put_list), 1)
        self.assertIn("找对方一次", e.outbox.put_list[0])
        self.assertFalse(e.fb_noted)
        e.fallback_step(now + 60, self.reach)
        self.assertFalse(e.fb_noted)
        self.assertFalse(e.force_due(now + 70)[0])          # 短等里强制线让到硬顶
        e.fallback_step(now + 400, self.reach)
        self.assertTrue(e.fb_noted)
        self.assertIn("兜底", e.outbox.put_list[-1])
        self.assertIsNone(self.reach.due(now + 5000, now))   # 不再叠找人纸条

    def test_force_line_does_not_jump_over_reach(self):
        e = make_engine(self.use)
        e._reach = self.reach
        self.assertFalse(e.force_due(time.time())[0])        # 回忆已写好、强制线=兜底线, 也要先找人

    def test_near_hard_line_goes_straight(self):
        self.use = 935000
        e = make_engine(self.use)
        e.fallback_step(time.time(), self.reach)
        self.assertTrue(e.fb_noted)
        self.assertEqual(len(e.outbox.put_list), 1)

    def test_already_reached_or_disabled_is_old_behaviour(self):
        self.reach.stage = 1
        e = make_engine(self.use)
        e.fallback_step(time.time(), self.reach)
        self.assertTrue(e.fb_noted)
        e = make_engine(self.use, fallback_reach_wait_s=0)
        e.fallback_step(time.time(), vb_flow.Reach())
        self.assertTrue(e.fb_noted)

    def test_hard_line(self):
        self.assertEqual(make_engine(0).hard_line(), 930000)
        self.assertEqual(make_engine(0, force_tokens=920000).hard_line(), 920000)

    def test_note_is_one_line(self):
        t = vb_notes.render("reach_late", None, tokens=909705, mins=5)
        self.assertEqual(vb_notes.problems("reach_late", t), [])


class Tell(unittest.TestCase):
    def test_fail_cmd_runs_once_and_default_off(self):
        out = os.path.join(HOME, "told.txt")
        e = engine.Engine.__new__(engine.Engine)
        e.sid, e.dir, e.log = "abcdef123456", "/tmp/r", lambda m: None
        e.cfg = {"fail_cmd": None}
        e.tell_fail("x")
        self.assertFalse(os.path.exists(out))
        e.cfg = {"fail_cmd": ["sh", "-c", 'echo "$0|$1" >> ' + out, "{label}", "{why}"], "fail_cmd_gap_s": 3600, "notify_label": "评测窗"}
        e.tell_fail("写卷 3 回都没成")
        e.tell_fail("写卷 3 回都没成")
        with open(out, encoding="utf-8") as f:
            self.assertEqual(f.read(), "评测窗|写卷 3 回都没成\n")


if __name__ == "__main__":
    unittest.main()
