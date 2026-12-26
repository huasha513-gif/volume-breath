#!/usr/bin/env python3
"""0.2.51: 手动开呼吸: 够高才开, 在呼吸中不重开."""
import os
import sys
import tempfile
import unittest

os.environ["VOLUME_BREATH_HOME"] = tempfile.mkdtemp(prefix="vb_t_manual_")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import engine  # noqa: E402
import hook  # noqa: E402

CFG = {"trigger_tokens": 880000}


class Manual(unittest.TestCase):
    def run_at(self, use, sid="m1"):
        got, real = [], engine.last_usage
        engine.last_usage = lambda p: use
        try:
            r = engine.manual_breath(sid, "p", "/c", "%1", CFG, lambda *a: got.append(a))
        finally:
            engine.last_usage = real
        return r, got

    def test_far_is_refused_near_starts(self):
        (ok, _), got = self.run_at(650000)
        self.assertEqual((ok, got), (False, []))
        (ok, msg), got = self.run_at(750000)
        self.assertEqual((ok, len(got)), (True, 1), msg)

    def test_busy_is_refused(self):
        engine.write_state("m2", phase="writing", pid=os.getpid())
        (ok, _), got = self.run_at(850000, "m2")
        self.assertEqual((ok, got), (False, []))

    def test_slash_command_recognised(self):
        self.assertEqual(hook.CMD_RE.match("/volume-breath:breathe").group(1), "breathe")


if __name__ == "__main__":
    unittest.main()
