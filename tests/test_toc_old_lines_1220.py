#!/usr/bin/env python3
"""0.2.30 第二单: 甲案 archive_toc_old_lines / 丙案 archive_path_short / 情感地标 landmark_budget + landmark_mode.
合成数据、临时目录, 不调模型、不碰真账本、不碰 tmux。跑法: python3 -m pytest tests/test_toc_old_lines_1220.py"""
import datetime
import json
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import test_toc_keep_1220 as T  # noqa: E402
from test_toc_keep_1220 import entry, keep_text, norm, old_render_digest  # noqa: E402
# 跟 test_toc_keep_1220 用同一份内核(engine 装称呼时会另装一份, 两份混用会栏目名对不上)
config, core, engine = T.config, T.core, T.engine


def idx_n(v, n, stars=()):
    """卷 v 的 n 行目录, 第 i 段一行; stars 里的段号带 ★."""
    return "".join(f"- {'★' if i in stars else ''}2026-12-{v % 28 + 1:02d} 10:{i % 60:02d} · 卷{v}事{i} · 卷{v}第{i}段 · archive/vol_{v:04d}.md\n"
                   for i in range(1, n + 1))


class Pick(unittest.TestCase):
    def test_not_more_than_k_unchanged(self):
        t = idx_n(3, 3)
        lines, n = core.toc_pick_lines(t, 3)
        self.assertEqual((lines, n), (t.strip().split("\n"), 3))
        self.assertEqual(core.toc_pick_lines(t, 9)[0], t.strip().split("\n"))
        self.assertEqual(core.toc_pick_lines(t, 0)[0], t.strip().split("\n"))

    def test_stars_first_then_even(self):
        t = idx_n(7, 36, stars={10, 11})
        lines, n = core.toc_pick_lines(t, 4)
        self.assertEqual(n, 36)
        self.assertEqual(len(lines), 4)
        self.assertEqual(sum(1 for l in lines if "★" in l), 2)        # ★ 两行都在
        segs = [int(l.split("第")[-1].split("段")[0]) for l in lines]
        self.assertEqual(segs, sorted(segs))                          # 原顺序
        rest = [s for s in segs if s not in (10, 11)]
        self.assertEqual(len(rest), 2)
        self.assertLess(rest[0], 18)                                  # 其余两行分在两半
        self.assertGreater(rest[1], 18)

    def test_more_stars_than_k_spread_stars(self):
        t = idx_n(12, 92, stars=set(range(10, 50)))                   # 40 个★
        lines, _ = core.toc_pick_lines(t, 3)
        self.assertEqual(len(lines), 3)
        self.assertTrue(all("★" in l for l in lines))
        segs = [int(l.split("第")[-1].split("段")[0]) for l in lines]
        self.assertLess(segs[0], 25)
        self.assertGreater(segs[2], 35)

    def test_no_stars_even_and_deterministic(self):
        t = idx_n(7, 36)
        a = core.toc_pick_lines(t, 3)
        self.assertEqual(a, core.toc_pick_lines(t, 3))
        segs = [int(l.split("第")[-1].split("段")[0]) for l in a[0]]
        self.assertEqual(len(segs), 3)
        self.assertLess(segs[0], 13)
        self.assertGreater(segs[2], 24)

    def test_lines_verbatim(self):
        t = idx_n(7, 20, stars={5})
        src = set(t.strip().split("\n"))
        for l in core.toc_pick_lines(t, 4)[0]:
            self.assertIn(l, src)

    def test_stars_equal_k(self):
        t = idx_n(7, 20, stars={3, 9, 15})
        lines, _ = core.toc_pick_lines(t, 3)
        self.assertEqual([("★" in l) for l in lines], [True] * 3)

    def test_unnumbered_lines_ok(self):
        t = "- 2026-12-01 · 没写段号的一行\n" * 6
        self.assertEqual(len(core.toc_pick_lines(t, 2)[0]), 2)


class Digest(unittest.TestCase):
    def test_default_args_bytes_unchanged(self):
        for v, only, tier in ((5, False, "slim"), (5, True, "slim"), (6, False, "full"), (6, True, "full")):
            e = entry(v, "archived", tier)
            idx = idx_n(v, 30)
            new = core.render_digest(e, keep_text(v), idx, "/vd", idx_only=only)
            self.assertEqual(norm(new), norm(old_render_digest(e, keep_text(v), idx, "/vd", idx_only=only)))
            self.assertEqual(new, core.render_digest(e, keep_text(v), idx, "/vd", idx_only=only, toc_lines=0, path_short=False))

    def test_trim_adds_note_and_cuts(self):
        e = entry(12, "archived")
        out = core.render_digest(e, keep_text(12), idx_n(12, 92, stars={9, 10}), "/vd", toc_lines=3)
        self.assertIn("这一卷目录共 92 行，其余在 archive/vol_0012.idx.md", out)
        self.assertEqual(sum(1 for l in out.split("\n") if l.startswith("- ") and "卷12事" in l), 3)
        self.assertIn("卷12没办完的活 X12", out)               # ②照留
        self.assertTrue(out.rstrip().endswith("vol_0012.idx.md〕"))

    def test_trim_not_needed_is_byte_same(self):
        e = entry(5, "archived")
        for only in (False, True):
            self.assertEqual(core.render_digest(e, keep_text(5), idx_n(5, 3), "/vd", idx_only=only, toc_lines=3),
                             core.render_digest(e, keep_text(5), idx_n(5, 3), "/vd", idx_only=only))

    def test_path_short(self):
        e = entry(5, "archived")
        for only in (False, True):
            a = core.render_digest(e, keep_text(5), idx_n(5, 2), "/vd", idx_only=only, path_short=True)
            self.assertIn("整卷原文：同上目录/archive/vol_0005.md", a)
            self.assertNotIn("/vd/", a)
            b = core.render_digest(e, keep_text(5), idx_n(5, 2), "/vd", idx_only=only)
            self.assertIn("整卷原文：/vd/archive/vol_0005.md", b)
            self.assertEqual(a.replace("同上目录", "/vd"), b)     # 只是路径前缀不同


class Cfg(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(config.DEFAULTS["archive_toc_old_lines"], 0)
        self.assertIs(config.DEFAULTS["archive_path_short"], False)
        self.assertIsNone(config.DEFAULTS["landmark_budget"])
        self.assertEqual(config.DEFAULTS["landmark_mode"], "fill")
        self.assertEqual(config.DEFAULTS["landmark_chars"], 2500)
        self.assertEqual((core.ARCHIVE_TOC_OLD_LINES, core.ARCHIVE_PATH_SHORT), (0, False))

    def test_engine_reads(self):
        ec = engine.core
        saved = (ec.ARCHIVE_TOC_OLD_LINES, ec.ARCHIVE_PATH_SHORT)
        self.addCleanup(lambda: (setattr(ec, "ARCHIVE_TOC_OLD_LINES", saved[0]), setattr(ec, "ARCHIVE_PATH_SHORT", saved[1])))
        base = dict(config.DEFAULTS)
        for given, want in ((3, 3), ("3", 3), (0, 0), (None, 0), (-1, 0), ("乱写", 0)):
            engine.apply_core_config(dict(base, archive_toc_old_lines=given))
            self.assertEqual(ec.ARCHIVE_TOC_OLD_LINES, want, given)
        engine.apply_core_config(dict(base, archive_path_short=True))
        self.assertIs(ec.ARCHIVE_PATH_SHORT, True)
        cfg = dict(base)
        cfg.pop("archive_toc_old_lines"), cfg.pop("archive_path_short")
        engine.apply_core_config(cfg)
        self.assertEqual((ec.ARCHIVE_TOC_OLD_LINES, ec.ARCHIVE_PATH_SHORT), (0, False))


class Assemble(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="vb_old_", dir=os.environ.get("TMPDIR"))
        self.saved = (core.ARCHIVE_TOC_KEEP, core.ARCHIVE_TOC_OLD_LINES, core.ARCHIVE_PATH_SHORT)
        self.addCleanup(lambda: (setattr(core, "ARCHIVE_TOC_KEEP", self.saved[0]), setattr(core, "ARCHIVE_TOC_OLD_LINES", self.saved[1]),
                                 setattr(core, "ARCHIVE_PATH_SHORT", self.saved[2])))
        self.n = 0

    def make(self, n_arch, fat=()):
        """卷 1..n_arch 归档(fat 里的卷目录 12 行、其余 2 行), 其后 2 个现役卷."""
        self.n += 1
        root = os.path.join(self.d, f"r{self.n}")
        vd = os.path.join(root, "door")
        os.makedirs(os.path.join(vd, "archive"))
        ents = [entry(v, "archived") for v in range(1, n_arch + 1)] + [entry(v, "active") for v in (n_arch + 1, n_arch + 2)]
        with open(os.path.join(vd, "index.jsonl"), "w", encoding="utf-8") as f:
            for e in ents:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        for e in ents:
            v = e["vol"]
            if e["status"] == "archived":
                for rel, txt in ((e["keep_file"], keep_text(v)), (e["idx_file"], idx_n(v, 12 if v in fat else 2, {4} if v in fat else ())),
                                 (e["file"], f"原卷{v}\n")):
                    open(os.path.join(vd, rel), "w", encoding="utf-8").write(txt)
            else:
                open(os.path.join(vd, e["file"]), "w", encoding="utf-8").write(f"现役卷{v}正文\n")
        r = object.__new__(core.Run)
        r.vols = core.Volumes(root, "door")
        r.entries = r.vols.entries
        r.staged, r.files = {}, {}
        r.superseded, r.new_sups, r.recents = [], [], []
        r.args = types.SimpleNamespace(archive_full_keep=2, day_gap_h=core.DAY_GAP_H, night_span_max_h=core.NIGHT_SPAN_MAX_H)
        r.landmarks_text, r.path, r.dir, r.result = "", "/s.jsonl", vd, {}
        r.todo_book = r.todo_done = None
        r.log = lambda *a, **k: None
        r.closed2_ctx = lambda: {}
        r.closed2_filter = lambda e, keep, ctx: keep
        r.night_segs = lambda act=(): {}
        return r

    def blk(self, keep=0, old=0, short=False, n_arch=20, fat=()):
        core.ARCHIVE_TOC_KEEP, core.ARCHIVE_TOC_OLD_LINES, core.ARCHIVE_PATH_SHORT = keep, old, short
        r = self.make(n_arch, fat)
        return r, r.assemble_block().replace(r.vols.dir, "/VD")

    def test_zero_zero_is_previous_behavior(self):
        """新两项缺省 = 只开 archive_toc_keep 时的老样子, 字节一样."""
        for keep in (0, 6):
            _, a = self.blk(keep=keep)
            _, b = self.blk(keep=keep, old=0, short=False)
            self.assertEqual(a, b)

    def test_old_lines_needs_keep(self):
        _, a = self.blk(keep=0, old=3, fat=(2, 3))
        _, b = self.blk(keep=0, old=0, fat=(2, 3))
        self.assertEqual(a, b)                                         # keep=0 时 old_lines 不起作用

    def test_old_lines_trims_old_only(self):
        r, blk = self.blk(keep=6, old=3, n_arch=20, fat=(2, 3, 18))
        self.assertEqual(blk.count("这一卷的目录："), 20)               # 每卷都还有目录(没整卷拿掉)
        self.assertEqual(blk.count("这一卷目录共 12 行"), 2)            # 老卷里 12 行的 2、3 卷被收窄
        self.assertEqual(blk.count("目录共"), 2)
        self.assertNotIn("目录在 /VD/archive/", blk)                    # 没有"整卷拿掉"的那行指路
        for v in range(1, 15):                                         # 更老的 14 卷: 两行的卷原样两行
            if v not in (2, 3):
                self.assertIn(f"卷{v}事1 ", blk)
                self.assertIn(f"卷{v}事2 ", blk)
        for v in (2, 3):
            self.assertEqual(sum(1 for l in blk.split("\n") if l.startswith("- ") and f"卷{v}事" in l), 3)
            self.assertIn(f"- ★2026-12-{v + 1:02d} 10:04 · 卷{v}事4", blk)  # ★ 的行留了
        self.assertEqual(sum(1 for l in blk.split("\n") if l.startswith("- ") and "卷18事" in l), 12)   # 最近 6 卷里的 18 全摆
        self.assertIn("更老的 14 卷每卷最多留 3 行目录", blk)
        self.assertEqual(r.block_info["toc_old_lines"], 3)
        self.assertLess(len(blk), len(self.blk(keep=0, fat=(2, 3, 18))[1]))

    def test_idx_files_untouched(self):
        r, _ = self.blk(keep=6, old=3, fat=(2,))
        self.assertEqual(r.vols.read("archive/vol_0002.idx.md"), idx_n(2, 12, {4}))

    def test_path_short_first_full_rest_short(self):
        _, blk = self.blk(keep=0, old=0, short=True, n_arch=5)
        self.assertEqual(blk.count("整卷原文：/VD/archive/vol_0001.md"), 1)
        self.assertEqual(blk.count("整卷原文：同上目录/archive/vol_"), 4)
        self.assertIn("第二个归档卷起卷头只写“同上目录/archive/vol_NNNN.md”", blk)
        _, base = self.blk(keep=0, old=0, short=False, n_arch=5)
        long = lambda t: t.replace("/VD", "/" + "x" * 100)   # 真路径很长(百来字), 工地里的短
        self.assertLess(len(long(blk)), len(long(base)))
        _, one = self.blk(keep=0, old=0, short=True, n_arch=1)
        self.assertNotIn("同上目录", one)

    def test_back_to_off_is_same(self):
        _, a = self.blk(keep=6, old=3, short=True, fat=(2,))
        _, b = self.blk(keep=0, old=0, short=False, fat=(2,))
        _, c = self.blk(keep=0, old=0, short=False, fat=(2,))
        self.assertNotEqual(a, b)
        self.assertEqual(b, c)


def lm(day, vol, seg, kind="甜", pad=40):
    return f"- 2026-{day} 10:00 · 〔{kind}〕{'事' * pad} · 卷{vol}第{seg}段"


class Landmarks(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="vb_lm_", dir=os.environ.get("TMPDIR"))
        self.n = 0

    def run_(self, lines, **args):
        self.n += 1
        vd = os.path.join(self.d, f"r{self.n}", "door")
        os.makedirs(os.path.join(vd, "archive"))
        open(os.path.join(vd, "index.jsonl"), "w").close()
        r = object.__new__(core.Run)
        r.vols = core.Volumes(os.path.join(self.d, f"r{self.n}"), "door")
        r.args = types.SimpleNamespace(no_landmarks=False, landmark_chars=args.pop("landmark_chars", 600), **args)
        r.files, r.result, r.dir = {}, {}, os.path.join(self.d, "run_x")
        r.log = lambda *a, **k: None
        r.landmarks_text = "\n".join(lines) + "\n" if lines else ""
        return r

    OLD = [lm("11-16", 1, 1), lm("11-17", 2, 1, "教训"), lm("11-18", 3, 1), lm("11-19", 4, 1, "教训"), lm("11-20", 5, 1)]   # 每行约 70 字, 共 ~355

    def test_defaults_budget_is_landmark_chars(self):
        r = self.run_([], landmark_chars=2500)
        self.assertEqual((r.lm_budget(), r.lm_mode(), r.lm_max_lines()), (2500, "fill", 30))
        for given in (None, 0, -5, "乱写"):
            r2 = self.run_([], landmark_chars=2500, landmark_budget=given)
            self.assertEqual(r2.lm_budget(), 2500, given)
            self.assertEqual(r2.lm_max_lines(), 30, given)
        r3 = self.run_([], landmark_chars=2500, landmark_budget=5000)
        self.assertEqual((r3.lm_budget(), r3.lm_max_lines()), (5000, 62))
        self.assertEqual(self.run_([], landmark_mode="Recent").lm_mode(), "recent")
        self.assertEqual(self.run_([], landmark_mode="乱写").lm_mode(), "fill")

    def test_fill_full_means_nothing_added(self):
        """缺省 fill: 满了不再加, 新的不挤老的, 不写 overflow 文件(原样)."""
        r = self.run_(self.OLD, landmark_chars=380)
        new = [lm("12-05", 9, 1), lm("12-06", 9, 2, "教训")]
        r.add_landmarks(new)
        self.assertEqual(r.lm_lines(), self.OLD)
        self.assertNotIn("archive/landmarks_overflow.md", r.files)
        self.assertEqual(r.result["landmark_overflow"], new)

    def test_recent_pushes_oldest_out_and_keeps_them(self):
        r = self.run_(self.OLD, landmark_chars=380, landmark_mode="recent")
        new = [lm("12-05", 9, 1), lm("12-06", 9, 2, "教训")]
        r.add_landmarks(new)
        got = r.lm_lines()
        self.assertEqual(got, self.OLD[2:] + new)                      # 最老的两行出去, 新的两行进来, 按时间排
        self.assertLessEqual(sum(len(l) + 1 for l in got), 380)
        ov = r.files["archive/landmarks_overflow.md"]
        self.assertIn(self.OLD[0], ov)
        self.assertIn(self.OLD[1], ov)
        self.assertEqual(r.files["landmarks.md"], r.landmarks_text)
        self.assertEqual(len(r.result["landmark_pushed_out"]), 2)
        # 一行不丢: 留下的 + 挤出去的 = 原来的 + 新的
        self.assertEqual(sorted(got + r.result["landmark_pushed_out"]), sorted(self.OLD + new))

    def test_recent_fits_without_pushing_when_room(self):
        r = self.run_(self.OLD, landmark_chars=2500, landmark_mode="recent")
        r.add_landmarks([lm("12-05", 9, 1)])
        self.assertEqual(len(r.lm_lines()), 6)
        self.assertNotIn("archive/landmarks_overflow.md", r.files)
        self.assertNotIn("landmark_pushed_out", r.result)

    def test_recent_overflow_file_appends_not_overwrites(self):
        r = self.run_(self.OLD, landmark_chars=380, landmark_mode="recent")
        p = os.path.join(r.vols.dir, "archive", "landmarks_overflow.md")
        open(p, "w", encoding="utf-8").write("## 以前挤出去的\n- 以前的一行 · 卷0第1段\n\n")
        r.add_landmarks([lm("12-05", 9, 1)])
        ov = r.files["archive/landmarks_overflow.md"]
        self.assertTrue(ov.startswith("## 以前挤出去的\n- 以前的一行 · 卷0第1段\n"))
        self.assertIn(self.OLD[0], ov)
        r.add_landmarks([lm("12-07", 10, 1)])                          # 同一回再挤一次: 追加在 self.files 里已有的上面
        ov2 = r.files["archive/landmarks_overflow.md"]
        self.assertTrue(ov2.startswith(ov))

    def test_recent_dedup_same_vol_seg(self):
        r = self.run_(self.OLD, landmark_chars=2500, landmark_mode="recent")
        r.add_landmarks([lm("11-16", 1, 1)])
        self.assertEqual(r.lm_lines(), self.OLD)

    def test_recent_candidates_older_than_all_go_to_overflow(self):
        r = self.run_(self.OLD, landmark_chars=380, landmark_mode="recent")
        old = lm("10-01", 0, 1)
        r.add_landmarks([old])
        self.assertEqual(r.lm_lines(), self.OLD)
        self.assertIn(old, r.files["archive/landmarks_overflow.md"])

    def test_recent_seed_sets_file_even_if_nothing_new(self):
        r = self.run_([], landmark_chars=380, landmark_mode="recent")
        r.landmarks_text = ""
        r.add_landmarks(["没有指针的一行"], seed=True)
        self.assertEqual(r.files["landmarks.md"], "")

    def test_recent_line_cap(self):
        r = self.run_([], landmark_chars=100000, landmark_mode="recent")
        cands = [lm(f"11-{d:02d}", d, 1, pad=5) for d in range(1, 29)] + [lm(f"12-{d:02d}", 40 + d, 1, pad=5) for d in range(1, 11)]
        r.add_landmarks(cands)
        self.assertEqual(len(r.lm_lines()), 30)
        self.assertTrue(r.lm_lines()[-1].startswith("- 2026-12-10"))
        self.assertEqual(len(r.result["landmark_pushed_out"]), 8)

    def test_add_room(self):
        r = self.run_(self.OLD, landmark_chars=380)
        self.assertEqual(r.lm_add_room(self.OLD), 380 - sum(len(l) + 1 for l in self.OLD))   # fill: 老算法
        r = self.run_(self.OLD, landmark_chars=380, landmark_mode="recent")
        self.assertEqual(r.lm_add_room(self.OLD), 76)                  # 满了: 给预算的 2 成
        self.assertEqual(r.lm_add_room([]), 380)                       # 没满: 照旧给剩的
        r = self.run_(self.OLD, landmark_chars=2500, landmark_mode="recent", landmark_budget=5000)
        self.assertEqual(r.lm_add_room(self.OLD), 5000 - sum(len(l) + 1 for l in self.OLD))

    def test_commit_writes_overflow_file(self):
        r = self.run_(self.OLD, landmark_chars=380, landmark_mode="recent")
        r.add_landmarks([lm("12-05", 9, 1)])
        os.makedirs(os.path.join(r.vols.dir, "archive"), exist_ok=True)
        r.vols.commit([], {}, {}, [], r.files, {}, lambda *a, **k: None)
        with open(os.path.join(r.vols.dir, "archive", "landmarks_overflow.md"), encoding="utf-8") as f:
            self.assertIn(self.OLD[0], f.read())
        with open(os.path.join(r.vols.dir, "landmarks.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), r.landmarks_text)


if __name__ == "__main__":
    unittest.main()
