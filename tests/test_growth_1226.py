#!/usr/bin/env python3
"""0.2.50: 按上一回切点到接回之间长了多少先留余量."""
import os
import sys
import tempfile
import unittest

os.environ["VOLUME_BREATH_HOME"] = tempfile.mkdtemp(prefix="vb_t_grow_")
os.environ.pop("VOLUME_BREATH_BOOK_KEY", None)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import engine  # noqa: E402


class Grow(unittest.TestCase):
    def eng(self, sid, **cfg):
        e = engine.Engine.__new__(engine.Engine)
        e.sid, e.cfg, e.pane = sid, {"growth_reserve_max": 40000, "book_key": "d1", **cfg}, None
        return e

    def test_reserve(self):
        self.assertEqual(self.eng("a").capped(400000), 400000)
        engine.write_calib(self.eng("a").door_key(), grown=24679)
        self.assertEqual(self.eng("a").capped(400000), 400000 - 24679)
        engine.write_calib("a", grown=90000)
        self.assertEqual(self.eng("a").capped(400000), 360000)
        self.assertEqual(self.eng("a", growth_reserve_max=0).capped(400000), 400000)
        self.assertIsNone(self.eng("a").capped(None))


if __name__ == "__main__":
    unittest.main()
