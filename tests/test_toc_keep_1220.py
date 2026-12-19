#!/usr/bin/env python3
"""archive_toc_keep(0.2.30): 回忆块里只有最近 N 个归档卷摆"一行一事的目录", 更老的换一行指路; ②没办完的照留.
合成数据、临时目录, 不调模型、不碰真账本、不碰 tmux。跑法: python3 -m pytest tests/test_toc_keep_1220.py"""
import json
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import config  # noqa: E402
import core  # noqa: E402
import engine  # noqa: E402

C = core.COLS


def norm(t):
    """别的测试(test_unify)会把 sys.modules 里的内核换成"称呼=她"的那份装法, 句子里的"对方"变"她"; 比字节前先归一, 免得测试顺序影响."""
    return t.replace("她", "对方")


def old_render_digest(e, keep, idx, vol_dir, idx_only=False):
    """0.2.29 的 render_digest 原文(逐字抄来), 用来钉"缺省字节不变"."""
    if idx_only:
        c2 = core.eye_col2(keep)
        return (f"══ 归档卷 {e['vol']}（{e['start_local']} 至 {e['end_local']}）══\n"
                f"整卷原文：{vol_dir}/{e['file']}（一字没改；这一卷的①规矩、④对方的原话、⑤对方定的数都在原卷里，要用先翻）\n"
                + (f"〔这一卷还摆在眼前的②：{'只留没办完的，' if e.get('tier') == 'slim' else ''}原行照搬〕\n{c2}\n" if c2 else "")
                + f"〔这一卷的目录：一行一件事，行末是卷号段号和原卷路径〕\n{idx.strip()}")
    what = ("①④⑤原文照搬，②只留没办完的" if e.get("tier") == "slim" else "①②④⑤，原文照搬")
    return (f"══ 归档卷 {e['vol']}（{e['start_local']} 至 {e['end_local']}）══\n"
            f"整卷原文：{vol_dir}/{e['file']}（一字没改）\n"
            f"〔这一卷留在眼前的{what}〕\n{keep.strip()}\n"
            f"〔这一卷的目录：一行一件事，行末是卷号段号和原卷路径〕\n{idx.strip()}")


def keep_text(v):
    return "\n".join([C[0], f"- 卷{v}的规矩", C[1], f"- 卷{v}没办完的活 X{v}", C[3], f"- 卷{v}的原话「好」", C[4], "本卷无", ""])


def idx_text(v):
    return f"- 2026-12-{v % 28 + 1:02d} · 卷{v}的一件事 · 卷{v}第1段 · archive/vol_{v:04d}.md\n"


def entry(v, status, tier="slim"):
    e = {"vol": v, "status": status, "file": f"vol_{v:04d}.md" if status == "active" else f"archive/vol_{v:04d}.md",
         "start_iso": f"2026-12-{v:02d}T01:00:00Z", "end_iso": f"2026-12-{v:02d}T02:00:00Z",
         "start_local": f"2026-12-{v:02d} 09:00", "end_local": f"2026-12-{v:02d} 10:00", "body_chars": 100}
    if status == "archived":
        e.update(keep_file=f"archive/vol_{v:04d}.keep.md", idx_file=f"archive/vol_{v:04d}.idx.md", tier=tier)
    return e


class Pure(unittest.TestCase):
    def test_default_off(self):
        self.assertEqual(core.ARCHIVE_TOC_KEEP, 0)
        self.assertEqual(config.DEFAULTS["archive_toc_keep"], 0)

    def test_toc_dropped(self):
        arch = [entry(v, "archived") for v in range(2, 12)]            # 10 卷
        self.assertEqual(core.toc_dropped(arch, 0), [])
        self.assertEqual(core.toc_dropped(arch, -3), [])
        self.assertEqual(core.toc_dropped(arch, 10), [])
        self.assertEqual(core.toc_dropped(arch, 99), [])
        self.assertEqual(core.toc_dropped(arch, 6), [2, 3, 4, 5])
        self.assertEqual(core.toc_dropped(arch, 1), list(range(2, 11)))

    def test_default_digest_bytes_unchanged(self):
        for v, only, tier in ((5, False, "slim"), (5, True, "slim"), (6, False, "full"), (6, True, "full")):
            e = entry(v, "archived", tier)
            for keep in (keep_text(v), "没有五栏的老式卷\n"):
                new = core.render_digest(e, keep, idx_text(v), "/vd", idx_only=only)
                self.assertEqual(norm(new), norm(old_render_digest(e, keep, idx_text(v), "/vd", idx_only=only)), (v, only, tier))
                self.assertEqual(new, core.render_digest(e, keep, idx_text(v), "/vd", idx_only=only, toc=True))

    def test_digest_without_toc_keeps_open_items_drops_only_toc(self):
        for only in (False, True):
            e = entry(5, "archived")
            out = core.render_digest(e, keep_text(5), idx_text(5), "/vd", idx_only=only, toc=False)
            self.assertIn("卷5没办完的活 X5", out)
            self.assertNotIn("这一卷的目录", out)
            self.assertNotIn("卷5的一件事", out)
            self.assertFalse(out.endswith("\n"))
        # idx_only 且②为空: 只剩两行头, 不留空段
        e = entry(5, "archived")
        out = core.render_digest(e, "无五栏\n", idx_text(5), "/vd", idx_only=True, toc=False)
        self.assertEqual(out.count("\n"), 1)

    def test_toc_note(self):
        self.assertEqual(core.toc_note([], "/vd"), "")
        n = core.toc_note([2, 3, 4, 5], "/vd")
        self.assertEqual(n.count("\n"), 0)       # 一行
        self.assertIn("卷 2–5", n)
        self.assertIn("/vd/archive/", n)
        self.assertIn("读原卷", n)
        self.assertIn("卷 7 的目录", core.toc_note([7], "/vd"))

    def test_build_block_default_has_no_note(self):
        digs = [old_render_digest(entry(v, "archived"), keep_text(v), idx_text(v), "/vd") for v in (2, 3)]
        a = core.build_block("置顶", "", digs, ["现役卷\n"], "/vd", "/s.jsonl", n_idx_only=1)
        b = core.build_block("置顶", "", digs, ["现役卷\n"], "/vd", "/s.jsonl", n_idx_only=1, toc_dropped_vols=())
        self.assertEqual(a, b)
        self.assertNotIn("目录在", a)

    def test_engine_reads_config(self):
        ec = engine.core      # engine 用的内核(配了称呼/内核常数时是另装的一份, 不一定是本文件 import 的那个)
        saved = ec.ARCHIVE_TOC_KEEP
        self.addCleanup(lambda: setattr(ec, "ARCHIVE_TOC_KEEP", saved))
        base = dict(config.DEFAULTS)
        for given, want in ((6, 6), ("6", 6), (0, 0), (None, 0), (-2, 0), ("乱写", 0), ([], 0)):
            engine.apply_core_config(dict(base, archive_toc_keep=given))
            self.assertEqual(ec.ARCHIVE_TOC_KEEP, want, given)
        cfg = dict(base)
        cfg.pop("archive_toc_keep")
        engine.apply_core_config(cfg)
        self.assertEqual(ec.ARCHIVE_TOC_KEEP, 0)


class Assemble(unittest.TestCase):
    """真走 Run.assemble_block(桩掉账和日志), 数 N=0/6 的回忆块."""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="vb_toc_", dir=os.environ.get("TMPDIR"))
        self.saved = core.ARCHIVE_TOC_KEEP
        self.addCleanup(lambda: setattr(core, "ARCHIVE_TOC_KEEP", self.saved))

    def make(self, n_arch, n_act=2, first_act=None):
        """卷 1..n_arch 归档, 其后 n_act 个现役卷(first_act 覆盖现役起号, 测"刚归档/还现役"的边界)."""
        self.n = getattr(self, "n", 0) + 1
        root = os.path.join(self.d, f"r{self.n}")
        vd = os.path.join(root, "door")
        os.makedirs(os.path.join(vd, "archive"))
        ents = [entry(v, "archived") for v in range(1, n_arch + 1)]
        start = first_act or n_arch + 1
        ents += [entry(v, "active") for v in range(start, start + n_act)]
        with open(os.path.join(vd, "index.jsonl"), "w", encoding="utf-8") as f:
            for e in ents:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        for e in ents:
            v = e["vol"]
            if e["status"] == "archived":
                for rel, txt in ((e["keep_file"], keep_text(v)), (e["idx_file"], idx_text(v)), (e["file"], f"原卷{v}\n")):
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

    def run_n(self, n_toc, n_arch=40, **kw):
        core.ARCHIVE_TOC_KEEP = n_toc
        r = self.make(n_arch, **kw)
        return r, r.assemble_block().replace(r.vols.dir, "/VD")     # 每回工地目录不同, 路径归一再比

    def test_zero_is_same_as_old_assembly(self):
        r, blk = self.run_n(0, n_arch=12)
        arch = r.vols.archived()
        idx_only, _ = core.eye_idx_only(arch, 2, core.DAY_GAP_H, {})
        digs = [old_render_digest(e, keep_text(e["vol"]), idx_text(e["vol"]), r.vols.dir, idx_only=e["vol"] in idx_only) for e in arch]
        want = core.build_block(None, "", digs, [r.vols.text_of(e) for e in r.vols.active()], r.vols.dir, "/s.jsonl", n_idx_only=len(idx_only))
        self.assertEqual(norm(blk), norm(want.replace(r.vols.dir, "/VD")))
        self.assertEqual(blk.count("这一卷的目录："), 12)
        self.assertNotIn("toc_dropped", r.block_info)

    def test_n6_only_latest_6_archived_keep_toc(self):
        r, blk = self.run_n(6, n_arch=40)
        self.assertEqual(blk.count("这一卷的目录："), 6)
        for v in range(35, 41):
            self.assertIn(f"卷{v}的一件事", blk)
        for v in range(1, 35):
            self.assertNotIn(f"卷{v}的一件事", blk)
            self.assertIn(f"卷{v}没办完的活 X{v}", blk)          # ②没办完的照留
            self.assertIn(f"══ 归档卷 {v}（", blk)              # 卷头(原文路径)照留
        self.assertEqual(r.block_info["toc_dropped"], list(range(1, 35)))
        self.assertEqual(blk.count("目录在 "), 1)
        self.assertIn("卷 1–34 的目录在", blk)
        self.assertLess(len(blk), len(self.run_n(0, n_arch=40)[1]))

    def test_fewer_archived_than_n_is_unchanged(self):
        _, a = self.run_n(0, n_arch=5)
        _, b = self.run_n(6, n_arch=5)
        _, c = self.run_n(5, n_arch=5)
        self.assertEqual(a, b)
        self.assertEqual(a, c)

    def test_active_volumes_not_counted_and_text_untouched(self):
        """现役卷不占名额, 正文原样; 现役卷多少都不改归档卷里谁留目录."""
        _, a = self.run_n(3, n_arch=8, n_act=1)
        _, b = self.run_n(3, n_arch=8, n_act=5)
        for blk in (a, b):
            self.assertEqual(blk.count("这一卷的目录："), 3)
            for v in (6, 7, 8):
                self.assertIn(f"卷{v}的一件事", blk)
            self.assertNotIn("卷5的一件事", blk)
        self.assertIn("现役卷9正文", a)
        for v in range(9, 14):
            self.assertIn(f"现役卷{v}正文", b)

    def test_boundary_archiving_one_more_moves_window(self):
        """跨 active/archived 边界: 一卷刚从现役归档(8 → 9 个归档卷), 窗口跟着往后滑一卷, 老的一卷目录行被拿掉(②照留)."""
        _, before = self.run_n(3, n_arch=8, n_act=2)
        _, after = self.run_n(3, n_arch=9, n_act=1)
        self.assertIn("卷6的一件事", before)
        self.assertNotIn("卷6的一件事", after)
        self.assertIn("卷6没办完的活 X6", after)
        self.assertIn("卷9的一件事", after)       # 刚归档的卷自己摆目录

    def test_off_again_returns_to_old(self):
        _, a = self.run_n(0, n_arch=10)
        _, b = self.run_n(4, n_arch=10)
        _, c = self.run_n(0, n_arch=10)
        self.assertEqual(a, c)
        self.assertNotEqual(a, b)

    def test_header_line_says_so(self):
        _, blk = self.run_n(6, n_arch=40)
        self.assertIn("只有最近 6 个归档卷摆目录，更老的 34 卷目录行不摆", blk)


if __name__ == "__main__":
    unittest.main()
