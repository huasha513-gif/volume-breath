#!/usr/bin/env python3
"""0.2.34: 接回后头一次真请求核完，真用量那一行排最前面，并补一张【呼吸·接回用量】纸条走钩子带进窗; mail=False 不补纸条。"""
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import hook  # noqa: E402
import vb_mailbox  # noqa: E402


class RealUsage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["VOLUME_BREATH_HOME"] = os.path.join(self.tmp, "vb")

    def st(self, est=448983):
        return {"verify": {"pre": 900000, "est_graft": est, "est_written": 500000, "new_vol_tokens": 10000, "mode": "expect", "done": False}}

    def test_line_first_and_mail_queued(self):
        sid = "sid-ru1"
        with mock.patch.object(hook, "last_usage", lambda p: 456998):
            msg = hook.verify_graft(sid, self.st(), "/x")
        self.assertTrue(msg.startswith("这回接回真用量 45.7 万（开工估 44.9 万）。"))
        self.assertIn("【呼吸·核过了】", msg)
        box = vb_mailbox.Mailbox(sid)
        self.assertTrue(box.has_pending())
        texts = box.take_for_hook("tool", lambda t: False)
        self.assertEqual(len(texts), 1)
        self.assertIn("【呼吸·接回用量】这回接回真用量 45.7 万（开工估 44.9 万）", texts[0])
        self.assertIn("先把这个数告诉她", texts[0])

    def test_no_estimate_only_real(self):
        sid = "sid-ru2"
        with mock.patch.object(hook, "last_usage", lambda p: 300000):
            msg = hook.verify_graft(sid, self.st(est=None), "/x")
        self.assertTrue(msg.startswith("这回接回真用量 30.0 万。"))

    def test_door_mode_no_mail(self):
        sid = "sid-ru3"
        with mock.patch.object(hook, "last_usage", lambda p: 456998):
            msg = hook.verify_graft(sid, self.st(), "/x", mail=False)
        self.assertTrue(msg.startswith("这回接回真用量"))
        self.assertFalse(vb_mailbox.Mailbox(sid).has_pending())

    def test_done_twice_silent(self):
        sid = "sid-ru4"
        st = self.st()
        st["verify"]["done"] = True
        self.assertIsNone(hook.verify_graft(sid, st, "/x"))
        self.assertFalse(vb_mailbox.Mailbox(sid).has_pending())


if __name__ == "__main__":
    unittest.main()
