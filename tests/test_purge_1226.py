#!/usr/bin/env python3
"""0.2.45: 按句子抹除: 会话文件(原样和转义写法)、卷、备份都搜不到, 行位置不动, 指纹重封. 合成数据."""
import json
import os
import sys
import tempfile
import unittest

os.environ["VOLUME_BREATH_HOME"] = tempfile.mkdtemp(prefix="vb_t_purge_")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import core  # noqa: E402
import vb_purge as P  # noqa: E402

SAY = '我把"钥匙"放在门口第三块砖下面'


class Purge(unittest.TestCase):
    def setUp(self):
        d = self.d = tempfile.mkdtemp(prefix="vb_purge_")
        self.sess = os.path.join(d, "s.jsonl")
        rows = [{"type": "user", "uuid": "u1", "message": {"content": "记一下 " + SAY}},
                {"type": "user", "uuid": "u2", "isCompactSummary": True, "message": {"content": "回忆: " + SAY}}]
        with open(self.sess, "w", encoding="utf-8") as f:
            f.write(json.dumps(rows[0], ensure_ascii=False) + "\n" + json.dumps(rows[1]) + "\n")
        self.vol = os.path.join(d, "vol")
        os.makedirs(self.vol)
        os.makedirs(os.path.join(d, "runs"))
        with open(os.path.join(d, "runs", "backup.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps(rows[0]) + "\n")
        body = "正文\n她说「" + SAY + "」\n"
        with open(os.path.join(self.vol, "v.md"), "w", encoding="utf-8") as f:
            f.write(body)
        self.parse = lambda t: ({}, t)
        with open(os.path.join(self.vol, "index.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"vol": 1, "file": "v.md", "body_sha256": core.sha256_text(body.rstrip())}) + "\n")
        with open(os.path.join(self.vol, "last_block.json"), "w") as f:
            json.dump({"block_sha256": P.recall_sha(self.sess)}, f)

    def test_gone_everywhere_and_resealed(self):
        size = os.path.getsize(self.sess)
        P.CHUNK = 37                                   # 跨块边界也要抹到
        r = P.purge([SAY], self.sess, self.vol, [os.path.join(self.d, "runs")], self.parse)
        self.assertEqual(os.path.getsize(self.sess), size)
        for p in P.files_under([self.d]):
            with open(p, "rb") as f:
                b = f.read()
            for n in P.forms(SAY):
                self.assertNotIn(n, b, p)
        with open(self.sess, encoding="utf-8") as f:
            self.assertEqual(len([json.loads(l) for l in f]), 2)
        with open(os.path.join(self.vol, "index.jsonl"), encoding="utf-8") as f:
            sha = json.loads(f.readline())["body_sha256"]
        with open(os.path.join(self.vol, "v.md"), encoding="utf-8") as f:
            self.assertEqual(sha, core.sha256_text(f.read().rstrip()))
        with open(os.path.join(self.vol, "last_block.json")) as f:
            self.assertEqual(json.load(f)["block_sha256"], P.recall_sha(self.sess))
        self.assertEqual((r["hits"], r["failed"]), (4, []))

    def test_short_and_done_are_skipped(self):
        p = os.path.join(self.d, "drop.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"drop": [], "texts": ["好", SAY]}, f, ensure_ascii=False)
        texts, short = P.load_texts(p)
        self.assertEqual((texts, short), ([SAY], ["好"]))
        done_p = os.path.join(self.d, "done.json")
        P.mark_done([SAY], set(), done_p)
        self.assertEqual(P.pending([SAY], done_p)[0], [])


if __name__ == "__main__":
    unittest.main()
