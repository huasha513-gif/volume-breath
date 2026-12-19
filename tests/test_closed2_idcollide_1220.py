#!/usr/bin/env python3
"""②栏"办完了"判定的老编号撞号(12-20): 完结本里的条头光对上编号不够, 条头日期还得不早于这件②首次出现的卷的起点。
合成数据、临时目录, 不调模型、不碰真账本、不碰 tmux。跑法: python3 -m pytest tests/test_closed2_idcollide_1220.py"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import core  # noqa: E402

C = core.COLS
OLD_B60 = "- B60（11-05 提，11-08 办完）旧事：把旧的灯换了"      # 11 月老卷的 B60, 办完进了完结本
NEW_B60 = "- B60 新事：把门口的新灯接上，还没办"                # 12 月新开的件又用了 B60


def basis(item, done, since, main="", **kw):
    return core.closed2_basis(item, 9, [], main, done, since=since, **kw)


class IdCollision(unittest.TestCase):
    def test_b60_collision_not_closed(self):
        """撞号复现: 完结本里是 11-08 办完的老 B60, 现在开着的 B60 是 12-10 那卷起头的 → 不算已办."""
        self.assertIsNone(basis([NEW_B60], OLD_B60 + "\n", "2026-12-10"))

    def test_same_id_really_done_after_start_is_closed(self):
        done = "- B60（12-15 办完）新事：门口的新灯接好了\n"
        got = basis([NEW_B60], done, "2026-12-10")
        self.assertIsNotNone(got)
        self.assertIn("完结本第 1 行", got)

    def test_old_head_first_new_head_later_picks_the_new_one(self):
        done = "# 完结本\n" + OLD_B60 + "\n- B60（12-15 办完）新事：门口的新灯接好了\n"
        got = basis([NEW_B60], done, "2026-12-10")
        self.assertIsNotNone(got)
        self.assertIn("完结本第 3 行", got)       # 不是只取头一回的第 2 行(老的)
        self.assertIsNone(basis([NEW_B60], "# 完结本\n" + OLD_B60 + "\n", "2026-12-10"))

    def test_o60_head_is_not_a_head_at_all(self):
        """O 打头的编号现行条头正则不认(只认 A/B/#NNN): 不会被判已办, 撞不撞号都留着. 这里钉住, 免得有人悄悄放宽."""
        done = "- O60（11-05 办完）旧事\n"
        self.assertEqual(core.id_heads(done), {})
        self.assertIsNone(basis(["- O60 新事 还没办"], done, "2026-12-10"))
        self.assertIsNone(basis(["- O60 新事 还没办"], done, "2020-01-01"))

    def test_head_without_date_not_closed(self):
        self.assertIsNone(basis([NEW_B60], "- B60 新事：门口的新灯接好了\n", "2026-12-10"))

    def test_since_unknown_not_closed(self):
        done = "- B60（12-15 办完）新事\n"
        for s in (None, "?", "", "不是日期"):
            self.assertIsNone(basis([NEW_B60], done, s), s)

    def test_full_date_forms(self):
        self.assertIsNone(basis([NEW_B60], "- B60（2026-11-08 办完）旧\n", "2026-12-10"))
        self.assertIsNotNone(basis([NEW_B60], "- B60（2026-12-15 办完）新\n", "2026-12-10 08:30"))
        self.assertIsNone(basis([NEW_B60], "- B60（2025-12-15 办完）去年的\n", "2026-12-10"))   # 带了年就按年, 不往今年套

    def test_same_day_counts(self):
        self.assertIsNotNone(basis([NEW_B60], "- B60（12-10 办完）\n", "2026-12-10"))
        self.assertIsNone(basis([NEW_B60], "- B60（12-09 办完）\n", "2026-12-10"))

    def test_year_rollover(self):
        self.assertIsNotNone(basis([NEW_B60], "- B60（01-05 办完）\n", "2026-12-20"))   # 是明年 1 月
        self.assertIsNone(basis([NEW_B60], "- B60（12-30 办完）\n", "2027-01-02"))      # 是去年 12 月
        self.assertIsNone(basis([NEW_B60], "- B60（11-08 办完）\n", "2026-12-20"))

    def test_time_of_day_is_not_a_date(self):
        self.assertIsNone(basis([NEW_B60], "- B60（办完，晚上 23:50 到 12:30）\n", "2026-12-10"))

    def test_latest_date_in_head_counts(self):
        self.assertIsNotNone(basis([NEW_B60], "- B60（11-05 提，12-18 办完）\n", "2026-12-10"))

    def test_all_ids_must_pass(self):
        done = "- B60（11-08 办完）老\n- B61（12-15 办完）新\n"
        two = ["- B60 B61 两件一起的事 还没办"]
        self.assertIsNone(basis(two, done, "2026-12-10"))
        self.assertIsNotNone(basis(two, "- B60（12-14 办完）\n- B61（12-15 办完）\n", "2026-12-10"))

    def test_main_book_head_still_blocks(self):
        done = "- B60（12-15 办完）新\n"
        self.assertIsNone(basis([NEW_B60], done, "2026-12-10", main="- B60 还开着的正本条\n"))

    def test_explicit_done_heads_arg_still_works(self):
        done = "- B60（12-15 办完）新\n"
        got = basis([NEW_B60], done, "2026-12-10", done_heads=core.id_heads(done), main_heads={})
        self.assertIsNotNone(got)
        self.assertIsNone(basis([NEW_B60], OLD_B60 + "\n", "2026-12-10", done_heads=core.id_heads(OLD_B60), main_heads={}))

    def test_dispositions_and_no_id_paths_unchanged(self):
        disp = [{"vol": 9, "first": NEW_B60, "dispo": "↳ 处置：已办·验过"}]
        self.assertIn("正本处置行", core.closed2_basis([NEW_B60], 9, disp, "", "", since=None))
        txt = "把门口的新灯接上再核对一遍电线和开关的位置然后拍照留底发给对方确认一下"
        done = "- 门口的新灯接上再核对一遍电线和开关的位置然后拍照留底发给对方确认一下已经办完\n"
        self.assertIsNotNone(core.closed2_basis(["- " + txt], 9, [], "", done, since=None))   # 没编号的走片段, 不看日期


class FakeVols:
    def __init__(self, texts):
        self.texts, self.entries = texts, []

    def text_of(self, e, staged=None):
        return self.texts[e["vol"]]


def vol_text(items2):
    body = f"{C[0]}\n本卷无\n\n{C[1]}\n" + "\n".join(items2) + f"\n\n{C[2]}\n2026-01-01 做了一些事。\n\n{C[3]}\n本卷无\n\n{C[4]}\n本卷无"
    return "══ 回忆卷 ══\n" + core.VOL_SEP + "\n" + body


def keep_of(items2):
    return f"{C[0]}\n本卷无\n\n{C[1]}\n" + "\n".join(items2) + f"\n\n{C[3]}\n本卷无\n\n{C[4]}\n本卷无\n"


class FilterEndToEnd(unittest.TestCase):
    """走一遍 Run.closed2_filter(合成的几卷 + 合成的完结本), 看回忆块里那一份②拿没拿掉."""
    OLD = "- B60 旧事：换灯 还没办"
    NEW = "- B60 新事：门口的新灯接上 还没办"
    CARRY = "- B61 一直拖着的事：整理相册 还没办"
    REWR = "- B61 拖着的事：相册整理（改了写法）还没办"
    DONE = ("# 完结本\n- B60（11-08 办完）旧事：换灯\n- B61（11-20 办完）一直拖着的事：整理相册\n")

    def setUp(self):
        texts = {1: vol_text([self.OLD, self.CARRY]),
                 2: vol_text([self.NEW, self.CARRY]),            # 12-10 起, B61 原样带着
                 3: vol_text([self.REWR])}                       # 12-15 起, B61 改写了头一行
        self.texts = texts
        r = core.Run.__new__(core.Run)
        r.logs = []
        r.log = r.logs.append
        r.staged, r.closed2_rows = {}, []
        r.vols = FakeVols(texts)
        starts = {1: "2026-11-05", 2: "2026-12-10", 3: "2026-12-15"}
        r.vols.entries = [{"vol": v, "status": "archived", "file": f"vol_{v:04d}.md", "start_iso": f"{d}T00:00:00", "start_local": f"{d} 08:00"}
                          for v, d in starts.items()]
        self.r = r
        self.ctx = {"main": "# 正本\n", "done": self.DONE, "dispos": [], "main_heads": {}, "done_heads": core.id_heads(self.DONE),
                    "done_heads_all": core.id_heads_all(self.DONE), "chunks": core.done_chunks(self.DONE)}

    def run_vol(self, v, items):
        e = next(x for x in self.r.vols.entries if x["vol"] == v)
        return self.r.closed2_filter(e, keep_of(items), self.ctx)

    def test_collision_new_b60_kept(self):
        out = self.run_vol(2, [self.NEW])
        self.assertIn(self.NEW, out)
        self.assertEqual(self.r.closed2_rows, [])

    def test_old_b60_in_its_own_volume_still_closed(self):
        out = self.run_vol(1, [self.OLD])
        self.assertNotIn(self.OLD, out)
        self.assertEqual(len(self.r.closed2_rows), 1)
        self.assertIn("完结本第 2 行", self.r.closed2_rows[0]["basis"])

    def test_item_carried_verbatim_uses_first_volume_start(self):
        out = self.run_vol(2, [self.CARRY])           # 头一回出现在卷 1(11-05), 完结本 11-20 办完 → 对得上
        self.assertNotIn(self.CARRY, out)

    def test_item_rewritten_uses_this_volume_start(self):
        out = self.run_vol(3, [self.REWR])            # 头一行改过, 认不出更早 → 按本卷 12-15, 完结本 11-20 早于它 → 留着
        self.assertIn(self.REWR, out)

    def test_unreadable_volume_is_skipped_not_fatal(self):
        del self.r.vols.texts[1]
        out = self.run_vol(2, [self.CARRY])           # 卷 1 读不了 → 首次出现算卷 2(12-10) → 11-20 太早 → 留着
        self.assertIn(self.CARRY, out)
        self.assertTrue(any("读卷 1 出错" in l for l in self.r.logs))


if __name__ == "__main__":
    unittest.main()
