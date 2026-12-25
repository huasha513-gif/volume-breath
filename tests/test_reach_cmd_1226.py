#!/usr/bin/env python3
"""0.2.45: 开始时通知 + 兜底前打电话. 假命令写文件, 不碰真短信真电话."""
import os
import sys
import tempfile
import time
import unittest

HOME = tempfile.mkdtemp(prefix="vb_t_reach_")
os.environ["VOLUME_BREATH_HOME"] = HOME
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import config  # noqa: E402
import engine  # noqa: E402


class _H:
    spoke = None

    def last_since(self, t):
        return self.spoke


class _Box:
    def __init__(self, out):
        self.out = out

    def put(self, text, **kw):
        with open(self.out, "a", encoding="utf-8") as f:
            f.write("纸条\n")


def make(sid, **cfg):
    out = os.path.join(HOME, sid + ".log")
    fake = lambda k: ["sh", "-c", f'echo "{k} $0" >> {out}', "{label}"]
    e = engine.Engine.__new__(engine.Engine)
    e.cfg = {"reach_start_cmd": fake("sms"), "reach_call_cmd": fake("call"), "reach_cmd_gap_s": 3600, "notify_label": "甲窗",
             "fallback_tokens": 900000, **cfg}
    e.sid, e.path, e.started, e.hw, e.log, e.outbox = sid, "x", time.time(), _H(), (lambda m: None), _Box(out)
    e.fb_noted, e.fb_checked, e._late = False, 0.0, None
    e.tool_cmd = lambda s: s
    return e, out


def read(p):
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return f.read().split("\n")[:-1]


class Reach(unittest.TestCase):
    def setUp(self):
        self.real = engine.last_usage
        engine.last_usage = lambda p: 901000

    def tearDown(self):
        engine.last_usage = self.real

    def test_sms_at_start_then_call_before_fallback_note(self):
        e, out = make("s1", reach_call_after_s=0)
        e.reach_start()
        for th in e._notify_threads:
            th.join()
        e.fallback_step(time.time(), object())
        e.call_her_once()
        self.assertEqual(read(out), ["sms 甲窗", "call 甲窗", "纸条"])

    def test_waits_a_little_after_start_unless_near_ceiling(self):
        e, out = make("s4", reach_call_after_s=240, trigger_tokens=880000)
        e.fallback_step(time.time(), object())
        self.assertFalse(e.fb_noted)
        self.assertEqual(read(out), [])
        e.fb_checked = 0
        e.fallback_step(e.started + 250, object())
        self.assertEqual(read(out), ["call 甲窗", "纸条"])
        e2, out2 = make("s5", reach_call_after_s=240, trigger_tokens=880000)
        engine.last_usage = lambda p: 935000
        e2.fallback_step(time.time(), object())
        self.assertEqual(read(out2), ["call 甲窗", "纸条"])

    def test_no_call_when_she_replied(self):
        e, out = make("s2")
        e.hw.spoke = time.time()
        e.call_her_once()
        self.assertEqual(read(out), [])

    def test_retry_does_not_repeat_and_default_off(self):
        e, out = make("s3")
        e.run_reach("call")
        e.run_reach("call")
        self.assertEqual(read(out), ["call 甲窗"])
        self.assertIsNone(config.DEFAULTS["reach_start_cmd"])
        self.assertIsNone(config.DEFAULTS["reach_call_cmd"])


if __name__ == "__main__":
    unittest.main()
