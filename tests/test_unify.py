#!/usr/bin/env python3
"""合一以后新加的规矩(都是纯函数 + 合成小会话, 临时目录, 不调模型、不碰 tmux)。跑法: python3 tests/test_unify.py"""
import json
import os
import sys
import tempfile
import unittest
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import core  # noqa: E402
import vb_flow as F  # noqa: E402
import vb_load  # noqa: E402
import vb_notes as N  # noqa: E402


def rec(kind, parent, ts, **kw):
    u = str(uuid.uuid4())
    d = {"parentUuid": parent, "isSidechain": False, "type": kind, "uuid": u, "timestamp": ts, "sessionId": "s", "cwd": "/x", "version": "2.1.281"}
    d.update(kw)
    return u, d


def session_with_pack(pack_at=8, turns=12):
    rows, parent, usage = [], None, 10000
    for i in range(turns):
        ts = f"2026-01-0{1 + i // 6}T0{i % 6}:00:00.000Z"
        u, d = rec("user", parent, ts, message={"role": "user", "content": f"[2026-01-0{1 + i // 6} 1{i % 6}:00] 第{i}句，这一句写得长一点，好当一段完整的话。"})
        rows.append(d)
        parent = u
        if i == pack_at:
            for t, big in (("instructions", 60000), ("skill_listing", 8000), ("deferred_tools_delta", 9000)):
                u, d = rec("attachment", parent, ts, attachment={"type": t, "content": "x" * big})
                rows.append(d)
                parent = u
            u, d = rec("attachment", parent, ts, attachment={"type": "edited_text_file", "filename": "a.md", "snippet": "changed"})
            rows.append(d)
            parent = u
        usage += 1500 + (40000 if i == pack_at else 0)
        u, d = rec("assistant", parent, ts, message={"role": "assistant", "model": "m", "id": f"m{i}", "content": [{"type": "text", "text": f"回第{i}句" * 400}],
                                                       "usage": {"input_tokens": usage, "output_tokens": 300}})
        rows.append(d)
        parent = u
    return rows


def write(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


class OpenPack(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="vb_unify_")
        self.p = os.path.join(self.d, "s.jsonl")
        core.set_dialect(core.Dialect())
        core.DROP_OPEN_PACK = core.DROP_PROBE = core.CUT_TIERS = True

    def test_pack_marked_not_counted_not_preserved(self):
        write(self.p, session_with_pack())
        s = core.Session(self.p)
        ch = s.chain()
        self.assertEqual(sum(1 for u in ch if s.recs[u].get("drop") == "pack"), 3)
        kept = core.kept_uuids(s, ch)
        self.assertEqual((len(kept), kept[-1]), (len(ch) - 3, ch[-1]))
        a = core.plan_cut(s, 6000)
        core.DROP_OPEN_PACK = False
        b = core.plan_cut(s, 6000)
        self.assertLessEqual(a["head_pos"], b["head_pos"])
        self.assertGreater(a["est_dropped"], 30000)
        self.assertEqual(b["est_dropped"], 0)

    def test_context_probe_output_is_dropped(self):
        rows = session_with_pack(pack_at=99)
        par = rows[-1]["uuid"]
        u1, a = rec("system", par, "2026-01-03T00:00:00.000Z", subtype="local_command", content="<command-name>/context</command-name>")
        u2, b = rec("system", u1, "2026-01-03T00:00:00.000Z", subtype="local_command", content="<local-command-stdout> \x1b[1mContext Usage\x1b[22m ...")
        u3, c = rec("user", u2, "2026-01-03T00:00:00.000Z", isMeta=True, message={"role": "user", "content": "## Context Usage\n\n**Tokens:** 84k / 200k"})
        u4, d = rec("user", u3, "2026-01-03T00:01:00.000Z", message={"role": "user", "content": "[2026-01-03 13:01] 接着说刚才那件事"})
        write(self.p, rows + [a, b, c, d])
        s = core.Session(self.p)
        self.assertEqual([s.recs[u].get("drop") for u in (u1, u2, u3, u4)], ["probe", "probe", "probe", None])
        kept = core.kept_uuids(s, s.chain())
        self.assertTrue(u4 in kept and u1 not in kept and u3 not in kept)

    def test_written_estimate_never_counts_packs_and_reports_how_many_left(self):
        write(self.p, session_with_pack(pack_at=2))
        s = core.Session(self.p)
        p = core.plan_cut(s, 6000)
        self.assertGreaterEqual(p["packs_removed"], 1)
        self.assertLess(p["est_written"], p["pre_total"])


class Cut(unittest.TestCase):
    def setUp(self):
        core.set_dialect(core.Dialect())
        core.DROP_OPEN_PACK = core.DROP_PROBE = core.CUT_TIERS = True
        self.d = tempfile.mkdtemp(prefix="vb_unify_")
        self.p = os.path.join(self.d, "s.jsonl")

    def test_floor_uuid_only_moves_forward(self):
        write(self.p, session_with_pack(pack_at=99, turns=18))
        s = core.Session(self.p)
        a = core.plan_cut(s, 9000)
        b = core.plan_cut(s, 3000, floor_uuid=a["head_uuid"])
        self.assertGreater(b["head_pos"], a["head_pos"])
        with self.assertRaises(core.Stop):
            core.plan_cut(s, 3000, floor_uuid="not-in-chain")

    def test_stamped_dialect_ignores_unstamped_human_lines(self):
        d = core.Dialect(stamped=True)
        self.assertIsNone(d.her_time({"human": True, "text": "别的进程递进来的一句话", "ts": "2026-01-01T00:00:00Z"}))
        self.assertIsNotNone(core.Dialect().her_time({"human": True, "text": "没带时刻的一句话", "ts": "2026-01-01T00:00:00Z"}))
        self.assertIsNone(d.said("没带时刻的一句话", "2026-01-01T00:00:00Z"))
        self.assertEqual(d.said("[2026-01-01 13:00] 带时刻的", "x")[2], "带时刻的")


class Punct(unittest.TestCase):
    def test_full_half_width_same_in_checks_original_kept_in_volume(self):
        c = core.Corpus([("2026-01-01 05:00", "你看（这个）：行不行？要 3 个！")])
        ok, bad = core.check_l4("- 2026-01-01 05:00 「你看(这个):行不行?要3个!」", c)
        self.assertEqual((len(ok), bad), (1, []))
        body, n = core.restore_quotes("- 2026-01-01 05:00 「你看(这个):行不行?要3个!」", c)
        self.assertEqual((body, n), ("- 2026-01-01 05:00 「你看（这个）：行不行？要 3 个！」", 1))

    def test_english_spacing_still_matters(self):
        c = core.Corpus([("2026-01-01 05:00", "I am nowhere")])
        self.assertEqual(c.find("I am now here", hers_only=True), [])
        self.assertIsNone(core.raw_span("I am nowhere", "I am now here"))


class Flow(unittest.TestCase):
    def test_release(self):
        self.assertEqual(F.released(started_at=100, self_at=90)[0], False)
        self.assertEqual(F.released(started_at=100, self_at=101)[0], True)
        self.assertEqual(F.released(started_at=100, go_at=150)[0], True)
        self.assertEqual(F.released(started_at=100, force=True)[0], True)
        self.assertTrue(F.says_go("好，接吧"))
        self.assertFalse(F.says_go("先别接，等一下"))

    def test_reach_ladder(self):
        r = F.Reach(steps=(900, 900))
        self.assertIsNone(r.due(1000, None))                      # 钟还没起算
        self.assertIsNone(r.due(800, 0))
        self.assertEqual(r.due(900, 0), 1)
        r.sent(1, 900)
        self.assertIsNone(r.due(1700, 0))
        self.assertEqual(r.due(1800, 0), 2)
        r.sent(2, 1800)
        self.assertTrue(r.exhausted())
        r2 = F.Reach()
        self.assertIsNone(r2.due(5000, 0, replied=True))
        self.assertFalse(r2.exhausted())
        r3 = F.Reach(retry_s=60, tries=3)
        self.assertEqual(r3.due(900, 0), 1)
        self.assertFalse(r3.missed(1, 900))
        self.assertIsNone(r3.due(930, 0))                         # 60 秒内不重试
        self.assertEqual(r3.due(961, 0), 1)
        self.assertFalse(r3.missed(1, 961))
        self.assertTrue(r3.missed(1, 1030))                       # 第三次还没递进, 放过这一级
        self.assertEqual(r3.stage, 1)

    def test_reach_clock(self):
        self.assertIsNone(F.reach_clock("todo_done", started_at=1, ready_at=2, todo_done_at=None))
        self.assertEqual(F.reach_clock("todo_done", started_at=1, ready_at=2, todo_done_at=9), 9)
        self.assertEqual(F.reach_clock("ready", started_at=1, ready_at=2, todo_done_at=9), 2)

    def test_graft_verdict(self):
        self.assertEqual(F.graft_verdict(850943, 448145)[0], "ok")
        self.assertEqual(F.graft_verdict(189653, 172688, est_written=30000, new_vol_tokens=9000)[0], "ok")
        self.assertEqual(F.graft_verdict(189653, 189000, est_written=30000, new_vol_tokens=9000)[0], "fail")
        self.assertEqual(F.graft_verdict(189653, 172688, mode="ratio")[0], "fail")
        self.assertEqual(F.graft_verdict(140214, 138676, est_written=22782, new_vol_tokens=1715, packs_removed=0)[0], "unsure")
        self.assertEqual(F.graft_verdict(140214, 138676, est_written=9000, new_vol_tokens=1715)[0], "unsure")
        self.assertIsNone(F.graft_verdict(140214, None)[0])
        self.assertEqual(F.graft_verdict(200000, 210000)[0], "fail")          # 没有估量: 老尺没过就是没成, 不报"看不出"

    def test_recut_never_shrinks_below_keep_by_default(self):
        self.assertEqual(F.recut_keep_target(70000, 200000, start=180000, margin=30000, keep=60000, keep_min=20000), 60000)
        self.assertEqual(F.recut_keep_target(70000, 200000, start=180000, margin=30000, keep=60000, keep_min=20000, shrink=True), 20000)
        self.assertFalse(F.recut_allowed(60000, 2723, keep=60000, min_move=2000)[0])
        self.assertTrue(F.recut_allowed(90000, 20000, keep=60000, min_move=8000)[0])


class Notes(unittest.TestCase):
    def test_every_note_has_a_template_and_keeps_its_length(self):
        lim = N.load_limits()
        for k in N.KINDS:
            t = N.render(k, mins=15, memo="写好了", vol=3, chars=1000, why="x", state="y", run_dir="/r", tokens=1, summary="s", path="/p", n=1,
                         where="/w", detail="d", head_text="h", head_local="t", gap="", todo="/t", done="/d", report="breath todo-done", ready="breath ready", view="breath todo-view", active="2 卷", archived="", old="一字没动", block_chars=12345, audit="也交回了", items="①一处；", real=450000)
            self.assertEqual(N.problems(k, t, lim), [], k)
            self.assertNotIn("{", t, k)

    def test_long_one_liner_is_caught(self):
        self.assertTrue(N.problems("reach1", "x" * 121))
        self.assertTrue(N.problems("reach1", "a\nb"))


class Load(unittest.TestCase):
    def test_label_and_consts_swap_at_source_level(self):
        m = vb_load.load_core(human="TA", consts={"BANNED": "('某词',)", "COLS": "('①甲', '②乙', '③丙', '④丁', '⑤戊')"}, name="vb_core_test_ta")
        self.assertEqual(m.BANNED, ("某词",))
        self.assertIn("①甲", m.COLUMN_RULES)                       # 由它算出来的常数也跟着变
        self.assertNotIn("对方", m.SCENE_QUOTE)
        self.assertIn("TA", m.SCENE_QUOTE)
        self.assertIn("对方", core.SCENE_QUOTE)                    # 原样的那一份不受影响
        with self.assertRaises(KeyError):
            vb_load.core_source(consts={"NO_SUCH_CONST": "1"})


if __name__ == "__main__":
    unittest.main(verbosity=1)
