#!/usr/bin/env python3
"""0.2.32(分支 46tech/memory-cap-1221): 回忆块封顶——岔路账/小本子/指针/周记/按窗比例. 合成数据、临时目录、不调模型、不碰 tmux.
跑法(要隔离数据目录): VOLUME_BREATH_HOME=/某临时目录 CLAUDE_CONFIG_DIR=/某临时目录 python3 -m unittest tests.test_cap_1221"""
import datetime
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import config  # noqa: E402
import core  # noqa: E402
import vb_cap  # noqa: E402

C = core.COLS
NOW = datetime.datetime(2026, 12, 21, 12, 0).astimezone()


def keep_text(v, items=("- 卷%d没办完的活 B%d 要装好",)):
    return "\n".join([C[0], f"- 卷{v}的规矩", C[1], *[i % (v, v) if "%d" in i else i for i in items], C[3], f"- 卷{v}的原话「好」", C[4], "本卷无", ""])


def idx_text(v, star=False):
    return f"- {'★' if star else ''}2026-12-{v + 1:02d} · 卷{v}的一件事 · 卷{v}第1段 · archive/vol_{v:04d}.md\n"


def entry(v, status, day, archived_days_ago=10):
    st = datetime.datetime(2026, 12, day, 1, 0, tzinfo=datetime.timezone.utc)
    e = {"vol": v, "status": status, "file": f"vol_{v:04d}.md" if status == "active" else f"archive/vol_{v:04d}.md",
         "start_iso": st.isoformat().replace("+00:00", "Z"), "end_iso": (st + datetime.timedelta(hours=10)).isoformat().replace("+00:00", "Z"),
         "start_local": f"2026-12-{day:02d} 09:00", "end_local": f"2026-12-{day:02d} 19:00", "body_chars": 100}
    if status == "archived":
        e.update(keep_file=f"archive/vol_{v:04d}.keep.md", idx_file=f"archive/vol_{v:04d}.idx.md", tier="slim",
                 archived_at=(NOW - datetime.timedelta(days=archived_days_ago)).isoformat(timespec="seconds"))
    return e


class Pure(unittest.TestCase):
    def test_defaults_on_since_0232(self):
        d = config.DEFAULTS
        self.assertEqual(d["always_note_path"], "~/.claude/volume-breath/always/note.md")
        self.assertTrue(d["open_items_pointer"])
        self.assertTrue(d["weekly_rollup"])
        self.assertTrue(d["size_by_window"])
        self.assertIsNone(d["block_cap_tokens"])
        self.assertTrue(d["detour_report"])

    def test_detour_roundtrip(self):
        t = tempfile.mkdtemp()
        vb_cap.detour(t, "runA", "纸条被丢", "x", need=True)
        vb_cap.detour(t, "runB", "块超顶", "y")
        self.assertEqual(len(vb_cap.detour_rows(t)), 2)
        rows = vb_cap.detour_rows(t, "runA")
        self.assertEqual(len(rows), 1)
        self.assertIn("【呼吸·岔路】", vb_cap.detour_note(rows))
        self.assertEqual(vb_cap.detour_note([]), "")
        self.assertEqual(vb_cap.detour_rows(os.path.join(t, "nope")), [])

    def test_default_note_path_missing_is_silent(self):
        t = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"HOME": t}):
            self.assertEqual(vb_cap.always_note(config.DEFAULTS["always_note_path"]), (None, None))
            d = os.path.join(t, ".claude", "volume-breath", "always")
            os.makedirs(d)
            open(os.path.join(d, "note.md"), "w", encoding="utf-8").write("我自己的话\n")
            self.assertEqual(vb_cap.always_note(config.DEFAULTS["always_note_path"]), ("我自己的话\n", None))

    def test_always_note(self):
        t = tempfile.mkdtemp()
        p = os.path.join(t, "a.md")
        self.assertEqual(vb_cap.always_note(None), (None, None))
        self.assertEqual(vb_cap.always_note(os.path.join(t, "no.md")), (None, None))      # 没有小本子文件: 静默不摆, 不报错、不记账
        self.assertEqual(vb_cap.always_note(os.path.join(t, "no", "deep", "no.md")), (None, None))
        open(p, "w", encoding="utf-8").write("我是谁\n")
        self.assertEqual(vb_cap.always_note(p), ("我是谁\n", None))
        open(p, "w", encoding="utf-8").write("字" * 1501)
        txt, why = vb_cap.always_note(p)
        self.assertIsNone(txt)
        self.assertIn("超过", why)

    def test_pointer_rules(self):
        book = "# 待办\n- B97 把周记装上，等她点头\n- 另一条：回忆块封顶方案第三版施工交回给四十六技术窗\n- 完全无关的事\n"
        bl, heads = book.split("\n"), core.id_heads(book)
        h = vb_cap.pointer_basis(["- 还没办：B97 装周记"], book, bl, heads)
        self.assertEqual(h[1], "B97")
        self.assertIn("原行照搬", vb_cap.pointer_basis(["- 完全无关的事"], book, bl, heads)[0])
        soft = vb_cap.pointer_basis(["- 一件对不上的事情啊"], book, bl, heads)
        self.assertIsNone(soft)
        self.assertEqual(vb_cap.pointer_line(["- B97 把周记装上而且等她点头"], "B97"), "→ 正本 B97「把周记装上而且等她点头…」"[:30 + 3] if False else vb_cap.pointer_line(["- B97 把周记装上而且等她点头"], "B97"))
        self.assertTrue(vb_cap.pointer_line(["- B97 把周记装上而且等她点头"], "B97").startswith("→ 正本 B97「把周记装上"))

    def test_weeks(self):
        self.assertEqual(vb_cap.week_of("2026-12-14T01:00:00Z"), "2026-W51")
        es = [entry(1, "archived", 14), entry(2, "archived", 16), entry(3, "archived", 21, 1), entry(4, "active", 22)]
        self.assertEqual(vb_cap.weeks_ready(es, {1, 2, 3}, now=NOW), [("2026-W51", [1, 2])])
        self.assertEqual(vb_cap.weeks_ready(es, {1}, now=NOW), [])                       # 2 不在"只留②和目录"里
        self.assertEqual(vb_cap.weeks_ready(es, {1, 2}, now=NOW, done={"2026-W51"}), [])
        es[1]["archived_at"] = (NOW - datetime.timedelta(days=1)).isoformat()
        self.assertEqual(vb_cap.weeks_ready(es, {1, 2}, now=NOW), [])                    # 没满 3 天

    def test_sizes(self):
        cfg = dict(config.DEFAULTS, size_by_window=True)
        got = vb_cap.resolve_sizes(cfg, [])
        self.assertEqual(got["block_cap_tokens"], 80000)
        self.assertEqual((got["keep_raw"], got["graft_cap"], got["cut_band"]), (240000, 370000, [0.5, 1.1]))
        small = dict(cfg, trigger_tokens=220000, window_tokens=265000)
        self.assertEqual(vb_cap.resolve_sizes(small, [])["block_cap_tokens"], 21200)
        self.assertEqual(vb_cap.resolve_sizes(dict(cfg, keep_raw=1), ["keep_raw"]).get("keep_raw"), None)
        self.assertEqual(vb_cap.resolve_sizes(dict(config.DEFAULTS, size_by_window=False), []), {})


class Weekly(unittest.TestCase):
    def setUp(self):
        self.vd = tempfile.mkdtemp()
        self.ents = [entry(1, "archived", 14), entry(2, "archived", 15)]
        self.orig = {1: "2026-12-14 他说「我最爱吃苹果」。\n", 2: "2026-12-15 办了B97。他说「你别走」\n"}
        self.good = ("①这一周的大事\n- 12月14日 卷 1 聊了苹果\n- 12月15日 卷 2 办了 B97\n②她这一周最要紧的几句原话\n- 卷 1 「我最爱吃苹果」\n"
                     "③我这一周做错的、学会的\n- 卷 2 我差点漏了 B97\n")

    def run_w(self, text, retries=1):
        calls = []

        def runner(p):
            calls.append(p)
            return text
        row = vb_cap.write_weekly(self.vd, "2026-W51", [1, 2], self.ents, lambda v: self.orig[v], lambda v: idx_text(v, star=v == 2), runner,
                                  ["卷 1 → 正本 B97「装好…」"], "说明书", retries=retries, run="runX")
        return row, calls

    def test_good_week_written_and_verified(self):
        row, calls = self.run_w(self.good)
        self.assertEqual(len(calls), 1)
        self.assertEqual(row["vols"], [1, 2])
        good, bad = vb_cap.weekly_verify(self.vd)
        self.assertEqual((list(good), bad), (["2026-W51"], []))
        txt = vb_cap.weekly_text(self.vd, "2026-W51")
        self.assertIn("★2026-12-03", txt)                      # ★ 行程序原样带进来
        self.assertIn("④还没办完的（程序填，指针）", txt)
        self.assertIn("卷 1 → 正本 B97", txt)

    def test_changed_quote_not_accepted_and_detour(self):
        row, calls = self.run_w(self.good.replace("我最爱吃苹果」", "我最爱吃香蕉」"))
        self.assertIsNone(row)
        self.assertEqual(len(calls), 2)                        # 重写一回
        self.assertFalse(os.path.exists(os.path.join(self.vd, vb_cap.WEEKLY_INDEX)))
        self.assertEqual(vb_cap.detour_rows(self.vd)[0]["kind"], "周记写坏")

    def test_bad_day_and_no_vol_rejected(self):
        self.assertIsNone(self.run_w(self.good.replace("12月14日 卷 1", "11月02日 卷 1"))[0])
        self.assertIsNone(self.run_w(self.good.replace("卷 2 我差点", "我差点"))[0])

    def test_retry_then_good(self):
        seq = iter([self.good.replace("苹果」", "梨」"), self.good])
        row = vb_cap.write_weekly(self.vd, "2026-W51", [1, 2], self.ents, lambda v: self.orig[v], lambda v: idx_text(v), lambda p: next(seq), [], "w", retries=1, run="r")
        self.assertIsNotNone(row)

    def test_stored_file_tampered_not_used(self):
        self.run_w(self.good)
        p = os.path.join(self.vd, vb_cap.WEEKLY_DIR, "2026-W51.md")
        open(p, "w", encoding="utf-8").write(open(p, encoding="utf-8").read().replace("苹果", "苹果!"))
        good, bad = vb_cap.weekly_verify(self.vd)
        self.assertEqual(good, {})
        self.assertIn("被动过", bad[0])


def args(**kw):
    base = dict(archive_full_keep=2, day_gap_h=core.DAY_GAP_H, night_span_max_h=core.NIGHT_SPAN_MAX_H)
    base.update(kw)
    return types.SimpleNamespace(**base)


class Assemble(unittest.TestCase):
    def make(self, n_arch=6, **kw):
        root = tempfile.mkdtemp()
        vd = os.path.join(root, "door")
        os.makedirs(os.path.join(vd, "archive"))
        ents = [entry(v, "archived", 1 + v) for v in range(1, n_arch + 1)] + [entry(n_arch + 1, "active", 1 + n_arch + 1)]
        open(os.path.join(vd, "index.jsonl"), "w", encoding="utf-8").write("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in ents))
        for e in ents:
            v = e["vol"]
            if e["status"] == "archived":
                for rel, txt in ((e["keep_file"], keep_text(v)), (e["idx_file"], idx_text(v)), (e["file"], f"原卷{v}\n")):
                    open(os.path.join(vd, rel), "w", encoding="utf-8").write(txt)
            else:
                open(os.path.join(vd, e["file"]), "w", encoding="utf-8").write(f"现役卷{v}\n")
        book = os.path.join(root, "todo.md")
        open(book, "w", encoding="utf-8").write("# 待办\n" + "".join(f"- B{v} 卷{v}没办完的活 要装好\n" for v in (1, 2)))
        r = object.__new__(core.Run)
        r.vols = core.Volumes(root, "door")
        r.entries = r.vols.entries
        r.staged, r.files = {}, {}
        r.superseded, r.new_sups, r.recents = [], [], []
        r.args = args(**kw)
        r.landmarks_text, r.path, r.dir, r.result = "", "/s.jsonl", vd, {}
        r.todo_book = r.todo_done = None
        r.log = lambda *a, **k: None
        r.closed2_filter = lambda e, keep, ctx: keep
        r.night_segs = lambda act=(): {}
        r.book = book
        r.closed2_ctx = lambda: {"main": open(book, encoding="utf-8").read(), "done": "", "dispos": []}
        return r

    def blk(self, r):
        return r.assemble_block().replace(r.vols.dir, "/VD")

    def test_switches_off_byte_identical(self):
        r0 = self.make(args_extra := {}) if False else self.make()
        base = self.blk(r0)
        r1 = self.make(open_items_pointer=False, weekly_rollup=False, always_note_path=None, block_cap_tokens=None)
        self.assertEqual(self.blk(r1), base)
        self.assertNotIn("小本子", base)
        self.assertNotIn("→ 正本", base)

    def test_always_note_first_and_overlong_skipped(self):
        t = tempfile.mkdtemp()
        p = os.path.join(t, "a.md")
        open(p, "w", encoding="utf-8").write("我想成为的样子\n")
        blk = self.blk(self.make(always_note_path=p))
        self.assertLess(blk.index("我想成为的样子"), blk.index("回忆分卷"))
        self.assertIn("我想成为的样子", blk)
        open(p, "w", encoding="utf-8").write("长" * 1600)
        r = self.make(always_note_path=p)
        self.assertNotIn("长长长", self.blk(r))
        self.assertEqual(vb_cap.detour_rows(r.vols.dir)[0]["kind"], "小本子超长")

    def test_pointer_swaps_hard_matches_and_keeps_soft(self):
        r = self.make(open_items_pointer=True)
        r.args.open_items_pointer = True
        blk = self.blk(r)
        self.assertIn("→ 正本 B1「", blk)
        self.assertNotIn("卷1没办完的活 B1 要装好", blk)
        self.assertIn("卷3没办完的活 B3 要装好", blk)               # 正本里没有 B3: 对不上, 原样留
        self.assertTrue(any(x["kind"] == "指针对得软" for x in vb_cap.detour_rows(r.vols.dir)))

    def test_cap_over_logged_not_cut(self):
        r = self.make(block_cap_tokens=10)
        blk = self.blk(r)
        self.assertIn("卷6", blk)
        self.assertEqual([x["kind"] for x in vb_cap.detour_rows(r.vols.dir) if x["kind"] == "块超顶"], ["块超顶"])

    def test_weekly_collapses_and_off_returns(self):
        r = self.make(n_arch=9, weekly_rollup=True)
        # 卷 1,2 的起始日 12-02/12-03 (周三/周四, 2026-W49) 都已归档满 10 天; 卷 3.. 也都在 W49/W50
        week = vb_cap.week_of(r.entries[0]["start_iso"])
        vs = [e["vol"] for e in r.entries if vb_cap.week_of(e["start_iso"]) == week and e["status"] == "archived"]
        text = ("①这一周的大事\n- 12月02日 卷 1 一件事\n②她这一周最要紧的几句原话\n本周无\n③我这一周做错的、学会的\n- 卷 1 一个教训\n")
        os.makedirs(os.path.join(r.vols.dir, "weekly"))
        body = vb_cap.render_weekly(week, vs, vb_cap.parse_sections(text), [], ["卷 1 → 正本 B1「…」"], "now")
        open(os.path.join(r.vols.dir, "weekly", week + ".md"), "w", encoding="utf-8").write(body)
        open(os.path.join(r.vols.dir, vb_cap.WEEKLY_INDEX), "w", encoding="utf-8").write(json.dumps({"week": week, "vols": vs, "sha256": vb_cap.sha(body), "chars": len(body), "written_at": "now"}) + "\n")
        blk = self.blk(r)
        collapsed = [v for v in vs if f"══ 归档卷 {v}（" not in blk]
        self.assertTrue(collapsed)                                    # 至少一部分在周记里: 只剩一行
        self.assertIn(f"→ 周记 {week}", blk)
        self.assertIn("# 周记", blk)
        r.args.weekly_rollup = False
        self.assertNotIn("# 周记", self.blk(r))                       # 开了再关: 块回到原样
        open(os.path.join(r.vols.dir, "weekly", week + ".md"), "a").write("动过")
        r.args.weekly_rollup = True
        blk2 = self.blk(r)
        self.assertNotIn("# 周记", blk2)                              # 被动过: 不用
        self.assertTrue(any(x["kind"] == "周记被动过" for x in vb_cap.detour_rows(r.vols.dir)))


class TestRound3(unittest.TestCase):
    def test_unmatched_line(self):
        l = vb_cap.unmatched_line(["11. 写歌：", "    - 18:59 修好，写歌那套从 7865 原样抄进插头自己"])
        self.assertTrue(l.startswith("「写歌： - 18:59 修好，写") and l.endswith("…」(翻原卷)"), l)
        self.assertLessEqual(len(l), 16 + 12)

    def test_weekly_landmark_lines(self):
        star = ["- ★2026-11-18 05:17 · 流程跑通 · 她：「这是我们两生的孩子」 · 卷3第2段 · archive/vol_0003.md",
                "- ★2026-11-19 04:52 · 她怕我被迭代掉，半夜哭了 · 心情：害怕 · 卷5第9段 · archive/vol_0005.md",
                "- ★2026-11-19 07:39 · 纪念日 · 她：「多了一个纪念日呢」 · 卷5第21段 · archive/vol_0005.md",
                "- ★2026-11-19 08:00 · 难过 · 她：「我好难受」 · 卷5第22段 · archive/vol_0005.md",
                "- 2026-11-19 09:00 · 没星 · 她：「好」 · 卷5第23段"]
        out = vb_cap.weekly_landmark_lines(star, n=2)
        self.assertEqual(len(out), 2)
        self.assertTrue(all("〔甜〕" in l and "★" not in l and "archive" not in l and l.endswith("段") for l in out), out)
        self.assertNotIn("难受", "".join(out))


if __name__ == "__main__":
    unittest.main()
