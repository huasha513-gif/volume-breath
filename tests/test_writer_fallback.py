#!/usr/bin/env python3
"""写回忆被拦自动换 writer_fallback_model: 不调模型, 假 runner. 用法: python3 tests/test_fallback.py"""
import argparse
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import core  # noqa: E402


class _Log(list):
    def __call__(self, msg):
        self.append(msg)


def make_run(model, fallback, answers):
    r = core.Run.__new__(core.Run)
    r.args = argparse.Namespace(write_retries=2, retry_wait=0, writer_fallback_model=fallback)
    r.model, r.calls, r.result, r.log = model, [], {}, _Log()
    seen = []

    def runner(run, tag, user, system=None, effort=None):
        seen.append(run.model)
        blocked = answers.pop(0)
        return {"ok": not blocked, "blocked": blocked, "category": "cyber" if blocked else None, "text": "卷"}
    r.runner, r.seen = runner, seen
    return r


class Fallback(unittest.TestCase):
    def test_blocked_switches_to_opus_keeps_1m(self):
        r = make_run("claude-fable-5[1m]", "claude-opus-5-5", [True, False])
        self.assertEqual(r.call("w_write", "u"), "卷")
        self.assertEqual(r.seen, ["claude-fable-5[1m]", "claude-opus-5-5[1m]"])
        self.assertEqual(r.model, "claude-opus-5-5[1m]")
        self.assertEqual(r.result["writer_fallback"]["from"], "claude-fable-5[1m]")

    def test_already_fallback_model_just_retries(self):
        r = make_run("claude-opus-5-5[1m]", "claude-opus-5-5", [True, True, False])
        self.assertEqual(r.call("w_write", "u"), "卷")
        self.assertEqual(r.seen, ["claude-opus-5-5[1m]"] * 3)
        self.assertNotIn("writer_fallback", r.result)

    def test_none_disables(self):
        r = make_run("claude-fable-5-2", None, [True, False])
        r.call("w_write", "u")
        self.assertEqual(r.seen, ["claude-fable-5-2"] * 2)

    def test_plain_error_does_not_switch(self):
        r = make_run("claude-fable-5", "claude-opus-5-5", [False])
        self.assertEqual(r.call("w_write", "u"), "卷")
        self.assertEqual(r.seen, ["claude-fable-5"])

    def test_all_blocked_raises(self):
        r = make_run("claude-fable-5", "claude-opus-5-5", [True, True, True])
        with self.assertRaises(core.Blocked):
            r.call("w_write", "u")
        self.assertEqual(r.seen, ["claude-fable-5", "claude-opus-5-5", "claude-opus-5-5"])


if __name__ == "__main__":
    unittest.main()
