#!/usr/bin/env python3
"""0.2.35 接回时按名单删: 名单上的整轮换成一行存根; 全删或全不删; 新卷素材不收名单上的; 没名单 = 跟以前一样.
合成小会话, 不调模型、不碰 tmux、不碰真账本. 跑法: python3 tests/test_drop_1221.py"""
import json
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import core  # noqa: E402
import vb_drop  # noqa: E402
import test_stub_0229 as ts  # noqa: E402


class Drop(ts.Base):
    def shell(self, p, sess, drop_path=None):
        r = core.Run.__new__(core.Run)
        r.sess, r.p, r.words, r.block, r.path = sess, p, "词", "回忆块正文", self.p
        r.fork = {"fkept": [], "duration_ms": 1}
        r.new_vol = 7
        r.entries = [{"vol": 7, "end": {"uuid": p["cut_uuid"]}}]
        r.result = {"backup": self.backup}
        self.logs = []
        r.log = self.logs.append
        r.detours = []
        r.detour = lambda kind, text, need=False: r.detours.append((kind, text))
        r.args = types.SimpleNamespace(drop_list=drop_path)
        return r

    def plan(self, keep=30000):
        s = core.Session(self.p)
        return s, core.plan_cut(s, keep, graft_cap=None, recall_est=1000, pack_est=1000, overhead=0)

    def turn(self, i):
        return [r["uuid"] for r in self.rows[4 * i:4 * i + 4]]

    def write_list(self, uuids, **extra):
        path = os.path.join(self.d, "drop_list.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "drop": [{"uuid": u} for u in uuids], **extra}, f, ensure_ascii=False)
        return path

    def test_no_list_is_old_behaviour(self):
        s, p = self.plan()
        blob, info, preserved = self.shell(p, s).prepare_graft()
        self.assertNotIn("drop", info)
        self.assertEqual(blob.count(b"\n"), 2)
        self.assertEqual(preserved, core.kept_uuids(s, s.chain()[p["head_pos"]:]))

    def test_missing_list_file_is_old_behaviour(self):
        s, p = self.plan()
        blob, info, preserved = self.shell(p, s, os.path.join(self.d, "不存在.json")).prepare_graft()
        self.assertNotIn("drop", info)
        self.assertEqual(blob.count(b"\n"), 2)

    def drop_turns(self, ids=(33, 35), **extra):
        s, p = self.plan()
        base = core.kept_uuids(s, s.chain()[p["head_pos"]:])
        gone = [u for i in ids for u in self.turn(i)]
        for u in gone:
            self.assertIn(u, base)
        path = self.write_list(gone, **extra)
        r = self.shell(p, s, path)
        blob, info, preserved = r.prepare_graft()
        return s, p, r, blob, info, preserved, base, gone

    def test_drop_replaces_turns_with_one_stub(self):
        s, p, r, blob, info, preserved, base, gone = self.drop_turns(stub_text="〔这里有 2 条，她令删，原文不留〕")
        self.assertEqual(info["drop"]["records"], 8)
        self.assertEqual(len(preserved), len(base) - 8 + 1)
        for u in gone:
            self.assertNotIn(u, preserved)
        lines = blob.decode().splitlines()
        self.assertEqual(len(lines), 3)
        st = json.loads(lines[0])
        self.assertEqual(st["uuid"], info["drop"]["stub_uuid"])
        self.assertEqual(st["message"]["content"], "〔这里有 2 条，她令删，原文不留〕")
        self.assertTrue(st["dropStub"])
        at = preserved.index(st["uuid"])
        self.assertEqual(preserved[at - 1], base[base.index(gone[0]) - 1])        # 摆在第一条被删的位置
        self.assertEqual(preserved[at + 1], base[base.index(gone[3]) + 1])      # 存根后面接第 34 轮(33 和 35 之间没删的那一轮)

    def test_stub_sits_at_first_dropped_position_and_rest_kept_in_order(self):
        s, p, r, blob, info, preserved, base, gone = self.drop_turns()
        kept = [u for u in base if u not in set(gone)]
        self.assertEqual([u for u in preserved if u != info["drop"]["stub_uuid"]], kept)

    def test_graft_verifies_and_chain_is_complete(self):
        s, p, r, blob, info, preserved, base, gone = self.drop_turns()
        with open(self.p, "ab") as f:
            f.write(blob)
        size = os.path.getsize(self.p)
        self.assertEqual(r.verify_graft(info, preserved, size), [])
        s2 = core.Session(self.p)
        ch = s2.chain(leaf=preserved[-1])
        self.assertEqual(ch, [info["boundary"], info["summary_uuid"]] + preserved)
        for u in gone:
            self.assertNotIn(u, ch)
            self.assertIn(u, s2.recs)          # 原件还在文件里, 只是不在链上
        self.assertFalse(s2.recs[info["drop"]["stub_uuid"]].get("human"))      # 存根不算对方的话

    def test_stub_not_human_even_unstamped(self):
        s, p, r, blob, info, preserved, base, gone = self.drop_turns()
        d = json.loads(blob.decode().splitlines()[0])
        self.assertFalse(core._is_human(d))

    def test_est_tokens_saved_positive(self):
        s, p, r, blob, info, preserved, base, gone = self.drop_turns()
        self.assertGreater(info["drop"]["est_tokens_saved"], 0)

    def test_half_pair_means_nothing_dropped(self):
        s, p = self.plan()
        t = self.turn(33)
        path = self.write_list([t[1]])       # 只删工具调用, 留下工具结果
        r = self.shell(p, s, path)
        blob, info, preserved = r.prepare_graft()
        self.assertNotIn("drop", info)
        self.assertEqual(blob.count(b"\n"), 2)
        self.assertEqual(preserved, core.kept_uuids(s, s.chain()[p["head_pos"]:]))
        self.assertTrue(r.detours and "没配成对" in r.detours[0][1])

    def test_tool_use_dropped_with_result_but_neighbour_keeps_it(self):
        s, p = self.plan()
        t = self.turn(33)
        r = self.shell(p, s, self.write_list([t[0], t[1], t[3]]))      # 留下工具结果 t[2]
        blob, info, preserved = r.prepare_graft()
        self.assertNotIn("drop", info)
        self.assertTrue(r.detours)

    def test_last_and_head_never_dropped(self):
        s, p = self.plan()
        base = core.kept_uuids(s, s.chain()[p["head_pos"]:])
        for u in (base[0], base[-1]):
            r = self.shell(p, s, self.write_list([u]))
            blob, info, preserved = r.prepare_graft()
            self.assertNotIn("drop", info)
            self.assertEqual(preserved, base)
            self.assertTrue(r.detours)

    def test_uuid_not_in_preserved_is_skipped_quietly(self):
        s, p = self.plan()
        base = core.kept_uuids(s, s.chain()[p["head_pos"]:])
        old = s.chain()[1]
        self.assertNotIn(old, base)
        gone = self.turn(33) + [old, "00000000-0000-0000-0000-000000000000"]
        r = self.shell(p, s, self.write_list(gone))
        blob, info, preserved = r.prepare_graft()
        self.assertEqual(info["drop"]["records"], 4)
        self.assertEqual(info["drop"]["skipped"], 2)
        self.assertFalse(r.detours)

    def test_nothing_in_preserved_is_old_behaviour(self):
        s, p = self.plan()
        r = self.shell(p, s, self.write_list([s.chain()[1]]))
        blob, info, preserved = r.prepare_graft()
        self.assertNotIn("drop", info)
        self.assertEqual(blob.count(b"\n"), 2)

    def test_bad_list_files_do_not_break_graft(self):
        s, p = self.plan()
        for body in ("不是json", json.dumps({"drop": "x"}), json.dumps({"drop": [1]}), json.dumps({"drop": ["abc"]}), json.dumps({"drop": [], "stub_text": ""})):
            path = os.path.join(self.d, "bad.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write(body)
            r = self.shell(p, s, path)
            blob, info, preserved = r.prepare_graft()
            self.assertNotIn("drop", info, body)
            self.assertEqual(blob.count(b"\n"), 2)

    def test_default_stub_text_counts_records(self):
        s, p, r, blob, info, preserved, base, gone = self.drop_turns()
        self.assertIn("8", info["drop"]["stub_text"])

    def test_works_together_with_tool_stubs(self):
        self.stub_on()
        s, p, r, blob, info, preserved, base, gone = self.drop_turns()
        self.assertGreater(info["stub"]["records"], 0)
        self.assertEqual(info["drop"]["records"], 8)
        with open(self.p, "ab") as f:
            f.write(blob)
        self.assertEqual(r.verify_graft(info, preserved, os.path.getsize(self.p)), [])

    def test_drop_set_and_material_skip_listed(self):
        s, p = self.plan()
        t = self.turn(5)
        r = self.shell(p, s, self.write_list(t))
        self.assertEqual(r.drop_set(), set(t))
        uu = s.chain()[:60]
        mat_all, _ = core.build_material(s, uu)
        mat_cut, _ = core.build_material(s, [u for u in uu if u not in r.drop_set()])
        self.assertIn("第5句", mat_all)
        self.assertNotIn("第5句", mat_cut)
        self.assertIn("第6句", mat_cut)
        self.assertEqual(self.shell(p, s).drop_set(), set())

    def test_load_list_forms(self):
        path = os.path.join(self.d, "l.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"drop": ["aaaaaaaa-1", {"uuid": "bbbbbbbb-2"}, "aaaaaaaa-1"], "stub_text": " 一行 "}, f)
        spec, err = vb_drop.load_list(path)
        self.assertIsNone(err)
        self.assertEqual(spec["uuids"], ["aaaaaaaa-1", "bbbbbbbb-2"])
        self.assertEqual(spec["stub_text"], "一行")
        self.assertEqual(vb_drop.load_list(os.path.join(self.d, "无"))[0:2], (None, None))


if __name__ == "__main__":
    unittest.main()
