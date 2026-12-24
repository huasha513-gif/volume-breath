#!/usr/bin/env python3
"""0.2.42: 回忆块超顶再收一档; 开场包保底与按门牌记实测. 合成数据、临时目录, 不调模型、不碰真账本、不碰 tmux."""
import os
import sys
import tempfile
import types
import unittest

os.environ["VOLUME_BREATH_HOME"] = tempfile.mkdtemp(prefix="vb_t0242_")
os.environ.pop("VOLUME_BREATH_BOOK_KEY", None)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
import core  # noqa: E402
import engine  # noqa: E402
import test_toc_keep_1220 as toc  # noqa: E402


class Demote(toc.Assemble):
    def build(self, cap, demote=True, segs=None):
        r = self.make(6)
        r.args.block_cap_tokens, r.args.block_cap_demote = cap, demote
        r.detours = []
        r.detour = lambda k, m, **kw: r.detours.append((k, m))
        if segs:
            r.night_segs = lambda act=(): segs
        return r, r.assemble_block()

    def size(self):
        r, _ = self.build(None)
        return r.block_info["est_tokens"], r.block_info["idx_only"]

    def test_under_cap_untouched(self):
        n, only = self.size()
        r, _ = self.build(n)
        self.assertEqual(r.block_info["idx_only"], only)
        self.assertNotIn("cap_demoted", r.block_info)

    def test_oldest_full_volume_goes_first_one_step(self):
        n, only = self.size()
        r, blk = self.build(n - 1)
        self.assertEqual(only, [1, 2, 3, 4])
        self.assertEqual(r.block_info["cap_demoted"], [5])
        self.assertNotIn("卷5的规矩", blk)
        self.assertIn("卷5没办完的活", blk)
        self.assertIn("卷6的规矩", blk)
        self.assertFalse([d for d in r.detours if d[0] == "块超顶"])

    def test_keeps_going_then_reports(self):
        r, blk = self.build(10)
        self.assertEqual(r.block_info["cap_demoted"], [5, 6])
        self.assertTrue([d for d in r.detours if d[0] == "块超顶"])
        for v in range(1, 7):
            self.assertIn(f"卷{v}没办完的活", blk)

    def test_switch_off(self):
        r, _ = self.build(10, demote=False)
        self.assertNotIn("cap_demoted", r.block_info)
        self.assertTrue([d for d in r.detours if d[0] == "块超顶"])


for name in [n for n in dir(toc.Assemble) if n.startswith("test_")]:
    if name not in Demote.__dict__:
        setattr(Demote, name, None)          # 只借夹具, 不重跑原来那几条
del toc.Assemble


def eng(sid, **cfg):
    e = engine.Engine.__new__(engine.Engine)
    e.sid, e.cfg, e.pane, e.dir, e.logs = sid, cfg, None, "/d", []
    e.args = types.SimpleNamespace(open_pack_floor=90000, window_tokens=None, trigger_tokens=880000)
    e.log = e.logs.append
    return e


class Pack(unittest.TestCase):
    def test_floor_scales_with_window(self):
        e = eng("a")
        self.assertEqual(e.pack_floor(), 90000)
        e.args.trigger_tokens = 176000
        self.assertEqual(e.pack_floor(), 18000)

    def test_door_total_is_floor_for_new_session(self):
        self.assertEqual(eng("new1", book_key="door3").pack_floor(), 90000)
        engine.write_calib(eng("x", book_key="door3").door_key(), pack_total=98700)
        e = eng("new2", book_key="door3")
        self.assertIsNone(e.overhead_hint())
        self.assertEqual(e.pack_floor(), 98700)
        self.assertEqual(eng("new3", book_key="other").pack_floor(), 90000)
        engine.write_calib("new2", overhead=17072)
        self.assertEqual(e.overhead_hint(), 17072)

    def test_hook_records_door_total(self):
        import json
        import hook
        p = os.path.join(os.environ["VOLUME_BREATH_HOME"], "h.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps({"type": "system", "subtype": "compact_boundary"}) + "\n")
            f.write(json.dumps({"type": "assistant", "message": {"role": "assistant", "model": "claude-x", "usage": {"input_tokens": 453002, "output_tokens": 0}}}) + "\n")
        v = {"pre": 880000, "est_graft": 415563, "overhead_used": 20000, "pack_est": 61322, "door": "door_h", "mode": "ratio", "done": False}
        engine.write_state("sidh", verify=v)
        hook.verify_graft("sidh", engine.read_state("sidh"), p)
        self.assertEqual(engine.read_calib("door_h")["pack_total"], 453002 - (415563 - 61322))

    def test_plan_cut_uses_floor_only_without_measurement(self):
        path = os.path.join(os.environ["VOLUME_BREATH_HOME"], "s.jsonl")
        import json
        prev = None
        with open(path, "w", encoding="utf-8") as f:
            for i in range(40):
                t = "user" if i % 2 == 0 else "assistant"
                d = {"type": t, "uuid": f"u{i}", "parentUuid": prev, "timestamp": f"2026-12-{i // 8 + 1:02d}T01:{i:02d}:00Z",
                     "message": {"role": t, "content": "话" * 300, **({"model": "claude-x"} if t == "assistant" else {})}}
                prev = d["uuid"]
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
        s = core.Session(path)
        a = core.plan_cut(s, 2000, pack_floor=90000, graft_cap=400000)
        b = core.plan_cut(s, 2000, pack_floor=90000, overhead=500, graft_cap=400000)
        c = core.plan_cut(s, 2000, graft_cap=400000)
        self.assertEqual(a["pack_est"], 90000)
        self.assertLess(b["pack_est"], 90000)
        self.assertEqual(c["overhead_est"], core.SYS_OVERHEAD_TOKENS)


if __name__ == "__main__":
    unittest.main()
