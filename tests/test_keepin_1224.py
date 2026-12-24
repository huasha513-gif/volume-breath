#!/usr/bin/env python3
"""挂在心里的事: 挑选规则和回忆块位置. 不调模型, 只用临时目录."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import config  # noqa: E402
import core  # noqa: E402
import vb_keepin  # noqa: E402


def row(text, kind, touched="2026-12-01", expires=None, status="open"):
    return {"text": text, "kind": kind, "touched": touched, "expires": expires, "status": status}


class KeepIn(unittest.TestCase):
    def test_safety_never_fades_or_squeezed(self):
        rows = [row("伤口", "safety", "2026-01-01", "2026-01-08")] + [row(f"约{i}", "promise", "2026-12-20") for i in range(10)]
        shown, over = vb_keepin.select(rows, "2026-12-24")
        self.assertEqual(shown[0]["text"], "伤口")
        self.assertEqual((len(shown), len(over)), (8, 3))
        shown, over = vb_keepin.select([row(f"s{i}", "safety") for i in range(9)] + [row("c", "care")], "2026-12-24")
        self.assertEqual((len(shown), len(over)), (9, 1))

    def test_order_and_expiry(self):
        rows = [row("惦", "care", "2026-12-23"), row("旧约", "promise", "2026-12-01"), row("新约", "promise", "2026-12-22"),
                row("过期", "care", expires="2026-12-23"), row("当天", "care", "2026-12-02", "2026-12-24"),
                row("放下", "safety", status="released")]
        shown, _ = vb_keepin.select(rows, "2026-12-24")
        self.assertEqual([r["text"] for r in shown], ["新约", "旧约", "惦", "当天"])

    def test_not_squeezed_by_age(self):
        rows = [dict(row("她叫记的老约定", "promise", "2026-12-01"), her=True), dict(row("快到日子", "promise", "2026-12-02"), until="2026-12-25"),
                row("新的", "promise", "2026-12-23")]
        shown, over = vb_keepin.select(rows, "2026-12-24", limit=2)
        self.assertEqual([r["text"] for r in shown], ["她叫记的老约定", "快到日子"])

    def test_off_missing_broken(self):
        self.assertIsNone(config.DEFAULTS["keep_in_mind_path"])
        self.assertEqual(vb_keepin.section(None), (None, None))
        self.assertEqual(vb_keepin.section("/nonexistent/x.jsonl"), (None, None))
        p = os.path.join(tempfile.mkdtemp(), "bad.jsonl")
        with open(p, "w") as f:
            f.write("{oops\n")
        text, why = vb_keepin.section(p)
        self.assertIsNone(text)
        self.assertIn("读不了", why)

    def test_block_position_and_unchanged_when_off(self):
        base = core.build_block("首行", "", [], [], "/v", "/s", always="本子")
        self.assertEqual(base, core.build_block("首行", "", [], [], "/v", "/s", always="本子", keep_in_mind=None))
        b = core.build_block("首行", "", [], [], "/v", "/s", always="本子", keep_in_mind="- 一件", recent="近况")
        self.assertLess(b.index("本子"), b.index(vb_keepin.HEAD))
        self.assertLess(b.index(vb_keepin.HEAD), b.index("近况"))


if __name__ == "__main__":
    unittest.main()
