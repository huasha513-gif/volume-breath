#!/usr/bin/env python3
"""0.2.49: 别的窗敲进来的帖子不算对方回话; 大厅帖能当保留段开头. 合成数据."""
import json
import os
import sys
import tempfile
import unittest

os.environ["VOLUME_BREATH_HOME"] = tempfile.mkdtemp(prefix="vb_t_spoke_")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import core  # noqa: E402
import vb_session  # noqa: E402

POST = '<pasted_content id="x1"> 💬 【大厅】甲 说: 开会了'


def rec(text):
    return json.dumps({"type": "user", "timestamp": "2026-12-01T01:00:00Z", "message": {"content": text}}, ensure_ascii=False) + "\n"


class Spoke(unittest.TestCase):
    def count(self, only, texts):
        vb_session.HER_ONLY = only
        p = os.path.join(os.environ["VOLUME_BREATH_HOME"], "w.jsonl")
        open(p, "w").close()
        w = vb_session.HumanWatch(p, offset=0)
        with open(p, "a", encoding="utf-8") as f:
            f.writelines(rec(t) for t in texts)
        w.poll()
        vb_session.HER_ONLY = False
        return len(w.times)

    def test_hall_posts_are_not_her_when_stamped(self):
        self.assertEqual(self.count(True, [POST, "别的窗敲进来的话"]), 0)
        self.assertEqual(self.count(True, ["[2026-12-01 14:00] 在呢", "【她回短信】好", '<pasted_content id="y"> [2026-12-01 14:01:02] 长话']), 3)
        self.assertEqual(self.count(False, [POST, "随便一句"]), 2)

    def test_hall_post_is_a_loose_head(self):
        self.assertTrue(core.relaxed_head({"human": True, "text": POST}))
        self.assertTrue(core.relaxed_head({"human": True, "text": "【系统·呼吸】纸条"}))
        self.assertFalse(core.relaxed_head({"human": False, "text": POST}))
        self.assertFalse(core.relaxed_head({"human": True, "text": "<system-reminder>x"}))


if __name__ == "__main__":
    unittest.main()
