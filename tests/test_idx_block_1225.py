#!/usr/bin/env python3
"""0.2.43: 目录那步: 剥想事情的标签、重写纸条不带原输出、被拦换模型. 不调模型、不碰真账本."""
import argparse
import os
import sys
import tempfile
import unittest

os.environ["VOLUME_BREATH_HOME"] = tempfile.mkdtemp(prefix="vb_t_idx_")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import config  # noqa: E402
import core  # noqa: E402

SEGS = ["2026-12-01 第一件事, 讲了很多经过和结果。", "2026-12-01 第二件事, 也讲了经过。"]
GOOD = "段1 · 第一件事办成了\n段2 · 第二件事还在办"


class Strip(unittest.TestCase):
    def test_closed_block_and_unclosed_tag(self):
        self.assertEqual(core.strip_idx_thinking("<thinking>想一想\n段9 · 草稿</thinking>\n" + GOOD), GOOD)
        self.assertEqual(core.strip_idx_thinking("<thinking_mode>\nI'm being asked to write\n" + GOOD), GOOD)
        self.assertEqual(core.strip_idx_thinking(GOOD), GOOD)

    def test_tagged_reply_passes_first_time(self):
        seen = []

        def runner(tag, user):
            seen.append(user)
            return {"ok": True, "text": "<thinking_mode>\nlet me think\n" + GOOD}
        r = core.make_idx(runner, SEGS, 5, "x", fix_rounds=2)
        self.assertEqual((r["by"], r["attempts"]), ("model", 1))

    def test_retry_note_has_no_raw_output(self):
        seen = []

        def runner(tag, user):
            seen.append(user)
            return {"ok": True, "text": "SECRETWORDS 这不是目录" if len(seen) == 1 else GOOD}
        r = core.make_idx(runner, SEGS, 5, "x", fix_rounds=2)
        self.assertEqual(r["attempts"], 2)
        self.assertIn("第 1 行格式不对", seen[1])
        self.assertNotIn("SECRETWORDS", seen[1])


class Fallback(unittest.TestCase):
    def make(self, model, alt):
        r = core.Run.__new__(core.Run)
        r.args = argparse.Namespace(write_retries=1, retry_wait=0, writer_fallback_model="claude-opus-5-5", idx_fallback_model=alt, index_effort="medium", claude_bin="claude")
        r.model, r.calls, r.result, used = model, [], {}, []
        r.log = lambda m: None
        r.detour = lambda *a, **k: None

        def runner(run, tag, user, system=None, effort=None):
            used.append(run.model)
            ok = run.model == "claude-sonnet-5-5"
            return {"tag": tag, "ok": ok, "blocked": not ok, "text": "好", "error": None if ok else "reasoning_extraction", "category": "reasoning_extraction"}
        r.runner = runner
        return r, used

    def test_switches_only_for_this_step(self):
        r, used = self.make("claude-opus-5-5[1m]", "claude-sonnet-5-5")
        self.assertEqual(r.idx_fallback("idx_v5_r1", "x", "blocked"), {"ok": True, "text": "好"})
        self.assertEqual((used, r.model), (["claude-sonnet-5-5"], "claude-opus-5-5[1m]"))

    def test_off(self):
        r, used = self.make("claude-opus-5-5", None)
        self.assertFalse(r.idx_fallback("t", "x", "blocked")["ok"])
        self.assertEqual(used, [])
        self.assertEqual(config.DEFAULTS["idx_fallback_model"], "claude-sonnet-5-5")


if __name__ == "__main__":
    unittest.main()
