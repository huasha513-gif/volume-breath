#!/usr/bin/env python3
"""0.2.25: 归档门不再"一件找不到就整回不归" / 短条目认账 / archive_max 接成配置。不调模型、不碰真会话, 全在临时目录。"""
import json
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import core  # noqa: E402

C = core.COLS


def vol_text(items2):
    body = f"{C[0]}\n本卷无\n\n{C[1]}\n" + "\n".join(items2) + f"\n\n{C[2]}\n2026-01-01 做了一些事。\n\n{C[3]}\n本卷无\n\n{C[4]}\n本卷无"
    return "══ 回忆卷 ══\n" + core.VOL_SEP + "\n" + body


class FakeVols:
    def __init__(self, d, texts):
        self.dir, self.texts = d, texts
        self.entries = []

    def active(self, entries=None):
        return [e for e in entries if e["status"] == "active"]

    def archived(self, entries=None):
        return [e for e in entries if e["status"] == "archived"]

    def text_of(self, e, staged=None):
        return self.texts[e["vol"]]


def make_run(tmp, texts, book, hold=False, acks=()):
    r = core.Run.__new__(core.Run)
    r.dir = tmp
    r.logs = []
    r.log = r.logs.append
    r.result = {}
    r.args = types.SimpleNamespace(archive_threshold=10, no_archive=False, archive_hold_on_missing=hold, no_landmarks=True,
                                   archive_full_keep=2, day_gap_h=4.0, dry_run=False, archive_max=99)
    r.entries = [{"vol": v, "status": "active", "kind": "breath", "format": "five_columns", "file": f"vol_{v:04d}.md",
                  "start_iso": f"2026-01-{v:02d}T00:00:00", "start_local": f"2026-01-{v:02d} 00:00", "end_local": f"2026-01-{v:02d} 23:00",
                  "body_chars": 100, "raw_list": None} for v in sorted(texts)]
    r.vols = FakeVols(tmp, texts)
    r.staged, r.moves, r.files, r.raw_lists = {}, [], {}, {}
    r.reseeded, r.archive_plan = False, None
    r.todo_book = os.path.join(tmp, "todo.md")
    r.todo_done = None
    with open(r.todo_book, "w", encoding="utf-8") as f:
        f.write(book)
    r.ack_path = os.path.join(tmp, "todo_ack.jsonl")
    with open(r.ack_path, "w", encoding="utf-8") as f:
        for a in acks:
            f.write(json.dumps(a) + "\n")
    r.held = []
    r.archive_picks = lambda act, sizes, total, thr: (act[:-1], 5, [])
    r.build_digest = lambda e: {"keep": "k\n", "idx": "i\n", "n_lines": 1, "keep_how": "t", "by": "mech", "attempts": 0}
    r.plan_slim = lambda: []
    r.on_archive_held = lambda pick, miss, rp: r.held.append(miss)
    return r


LONG = "- 给对方把周报的导出功能做完，截至 2026-01-02 还没办"
SHORT = "- “想不想”那两条：挂着，等时候"          # 一个四字片段都抽不出
MID = "- 电话认情绪、认声纹：挂着"                  # 只有两个片段


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_missing_item_no_longer_blocks_archive(self):
        r = make_run(self.tmp, {2: vol_text([LONG, SHORT]), 3: vol_text([LONG]), 4: vol_text([LONG])}, "周报的导出功能 还在做\n")
        r.plan_archive()
        self.assertTrue(r.result["archive"]["ok"])
        self.assertEqual(r.archive_plan["pick"], [2, 3])
        self.assertEqual([e["status"] for e in r.entries], ["archived", "archived", "active"])
        miss = r.result["archive_todo_missing"]
        self.assertEqual([(m["vol"], m["k"]) for m in miss], [(2, 2)])
        self.assertEqual(len(r.todo_gaps), 1)                       # 找不到的那一件走漏记那条路
        self.assertEqual(r.todo_gaps[0]["item"], [SHORT])
        self.assertEqual(r.todo_gaps[0]["from"], "archive")
        self.assertTrue(r.todo_gaps[0]["line_no"] > 0)
        self.assertEqual(r.held, [])
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "todo_missing.json")))

    def test_old_rule_still_available_by_config(self):
        r = make_run(self.tmp, {2: vol_text([SHORT]), 3: vol_text([LONG])}, "别的账\n", hold=True)
        r.plan_archive()
        self.assertFalse(r.result["archive"]["ok"])
        self.assertEqual([e["status"] for e in r.entries], ["active", "active"])
        self.assertEqual(len(r.held), 1)
        self.assertIsNone(r.archive_plan)

    def test_gap_written_then_found_next_time(self):
        """记进漏记文件以后, 下回同一件就算"在账上"(短到一个片段都没有的也认)."""
        r = make_run(self.tmp, {2: vol_text([SHORT, MID]), 3: vol_text([LONG])}, "别的账\n")
        r.gap_pending_path = lambda: os.path.join(self.tmp, "gap_pending.md")
        r.gap_title = lambda: "漏记"
        r.plan_archive()
        self.assertEqual(len(r.todo_gaps), 2)
        r.todo_gap_write()
        text = open(os.path.join(self.tmp, "gap_pending.md"), encoding="utf-8").read()
        self.assertIn(SHORT[2:], text)
        r2 = make_run(self.tmp, {2: vol_text([SHORT, MID]), 3: vol_text([LONG])}, "别的账\n")
        r2.gap_pending_path = lambda: os.path.join(self.tmp, "gap_pending.md")
        self.assertEqual(r2.todo_missing([r2.entries[0]]), [])

    def test_ack_still_counts(self):
        it = [SHORT]
        r = make_run(self.tmp, {2: vol_text([SHORT]), 3: vol_text([LONG])}, "别的账\n", acks=[{"vol": 2, "item_sha": core.item_sha(it)}])
        self.assertEqual(r.todo_missing([r.entries[0]]), [])


class Found(unittest.TestCase):
    def test_short_items(self):
        self.assertFalse(core.todo_found(SHORT[2:], "一本不相干的账")[0])
        self.assertTrue(core.todo_found(SHORT[2:], "- 〔呼吸核出 x｜卷 2 第 5 行〕" + SHORT)[0])       # 原行照搬
        ok, why = core.todo_found(MID[2:], "丁·挂着：电话认情绪 + 认声纹")                         # 只有两个片段, 两个都对上
        self.assertTrue(ok, why)
        self.assertFalse(core.todo_found(MID[2:], "只提了电话认情")[0])                          # 两个片段里只对上一个不算

    def test_long_items_unchanged(self):
        text = "给对方把周报的导出功能做完，再把登录页的样式改掉"
        self.assertTrue(core.todo_found(text, "周报的导出功能做完")[0])
        self.assertFalse(core.todo_found(text, "周报的事")[0])
        self.assertTrue(core.todo_found("B12 那件事", "…B12…")[0])


class ArchiveMax(unittest.TestCase):
    def test_config_default_and_wired(self):
        import config
        self.assertEqual(config.DEFAULTS["archive_max"], 2)
        self.assertIs(config.DEFAULTS["archive_hold_on_missing"], False)
        r = core.Run.__new__(core.Run)
        r.log = lambda *_: None
        r.args = types.SimpleNamespace(archive_max=5, day_gap_h=4.0)
        r.night_segs = lambda act=(): None
        es = [{"vol": v, "kind": "breath", "start_local": "", "end_local": ""} for v in range(1, 9)]
        import unittest.mock as mock
        with mock.patch.object(core, "same_night", lambda *a, **k: False):
            pick, remain, _ = r.archive_picks(es, {v: 10 for v in range(1, 9)}, 80, 20)
        self.assertEqual([e["vol"] for e in pick], [1, 2, 3, 4, 5])


if __name__ == "__main__":
    unittest.main()
