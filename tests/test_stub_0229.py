#!/usr/bin/env python3
"""0.2.29 接回瘦身(stub_tool_results): 大工具结果/工具图换存根; 切点估量按换后的量算; 原话指纹仍按原件算; 缺省关 = 跟以前一样.
合成小会话, 不调模型、不碰 tmux、不碰真账本. 跑法: python3 tests/test_stub_0229.py"""
import copy
import datetime
import hashlib
import json
import os
import sys
import tempfile
import unittest
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import config  # noqa: E402
import core  # noqa: E402
import vb_stub  # noqa: E402

PNG = "iVBORw0KGgo" + "A" * 3000          # 假图(够长; 尺寸读不出时 by_size 退回固定数)
CALL_TOOL = "mcp__phone__vc_converse"
CALL_KEY = "phone/vc_converse"


def big_text(tag, n):
    return "\n".join(f"{tag} 第{i}行: " + "x" * 60 for i in range(n))


def rec(rows, parent, typ, content, ts, **kw):
    u = str(uuid.uuid4())
    d = {"parentUuid": parent, "isSidechain": False, "type": typ, "uuid": u, "timestamp": ts, "sessionId": "s", "cwd": "/x",
         "version": "2.1.281", "message": {"role": typ, "content": content}}
    d.update(kw)
    rows.append(d)
    return u


def build(path, turns=40, big_every=2):
    """每轮: 对方一句话(隔 30 分钟) → 我调一个工具 → 工具结果(偶数轮很大, 带图; 第 3 轮是通话工具, 里头有对方的话) → 我回话. 用量按字数涨."""
    rows, parent, total = [], None, 5000
    t = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
    marks = {"her": [], "big": [], "small": [], "call": [], "img": []}
    for i in range(turns):
        t += datetime.timedelta(minutes=30)
        ts = t.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        parent = rec(rows, parent, "user", f"第{i}句，这一句是她亲口打的字，一个字都不能动。", ts)
        marks["her"].append(parent)
        tid = f"toolu_{i}"
        name = CALL_TOOL if i % 7 == 3 else "Read"
        total += 400
        parent = rec(rows, parent, "assistant", [{"type": "tool_use", "id": tid, "name": name, "input": {"file_path": f"/f{i}"}}], ts)
        rows[-1]["message"].update(model="m", id=f"m{i}a", usage={"input_tokens": total, "output_tokens": 50})
        if i % 7 == 3:
            body = [{"type": "text", "text": 'She said: "这是电话里她说的话，' + "很长" * 900 + '"'}]
        elif i % big_every == 0:
            body = [{"type": "text", "text": big_text(f"文件{i}", 120)}, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG}}]
        else:
            body = "短结果 ok"
        total += 6000 if i % big_every == 0 else 300
        parent = rec(rows, parent, "user", [{"type": "tool_result", "tool_use_id": tid, "content": body}], ts,
                     toolUseResult={"file": {"content": "结构化副本" * 500}})
        (marks["call"] if i % 7 == 3 else marks["big"] if i % big_every == 0 else marks["small"]).append(parent)
        if i % big_every == 0 and i % 7 != 3:
            marks["img"].append(parent)
        total += 300
        parent = rec(rows, parent, "assistant", [{"type": "text", "text": "回" * 300}], ts)
        rows[-1]["message"].update(model="m", id=f"m{i}b", usage={"input_tokens": total, "output_tokens": 200})
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return rows, marks


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="vb_stub_", dir=os.environ.get("TMPDIR"))
        self.p = os.path.join(self.d, "s.jsonl")
        self.backup = os.path.join(self.d, "backup.jsonl")
        core.set_dialect(core.Dialect())
        core.DROP_OPEN_PACK = core.DROP_PROBE = core.CUT_TIERS = True
        core.set_her_sources((), (CALL_KEY,))
        self.saved = (core.STUB_TOOL_RESULTS, core.STUB_THRESHOLD_TOKENS, core.STUB_HEAD_TOKENS, core.STUB_TAIL_TOKENS, core.STUB_TOOL_IMAGES, core.IMAGE_COUNT)
        core.IMAGE_COUNT = "fixed"
        self.addCleanup(self.restore)
        self.rows, self.marks = build(self.p)
        with open(self.p, "rb") as a, open(self.backup, "wb") as b:
            b.write(a.read())

    def restore(self):
        (core.STUB_TOOL_RESULTS, core.STUB_THRESHOLD_TOKENS, core.STUB_HEAD_TOKENS, core.STUB_TAIL_TOKENS, core.STUB_TOOL_IMAGES, core.IMAGE_COUNT) = self.saved
        core.set_her_sources((), ())

    def stub_on(self, **kw):
        core.STUB_TOOL_RESULTS = True
        for k, v in kw.items():
            setattr(core, "STUB_" + k.upper(), v)


class Pure(unittest.TestCase):
    def test_stub_text_head_tail_and_note(self):
        text = "\n".join(f"line{i:04d} " + "y" * 40 for i in range(500))
        note = "〔存根测试〕"
        out = vb_stub.stub_text(text, 600, 400, note)
        self.assertTrue(out.startswith("line0000"))
        self.assertTrue(out.endswith(text.splitlines()[-1]))
        self.assertIn("\n" + note + "\n", out)
        self.assertLess(len(out), 1200)
        self.assertIsNone(vb_stub.stub_text("短", 600, 400, note))

    def test_note_has_path_and_line(self):
        n = vb_stub.note_text(5000, 12000, "/b/s.jsonl", 77)
        self.assertIn("/b/s.jsonl", n)
        self.assertIn("第 77 条", n)
        self.assertEqual(n.count("\n"), 0)       # 一行

    def test_params_big(self):
        p = vb_stub.Params(0.5, 1500, 300, 300)
        self.assertFalse(p.big(2000))            # 1000 token < 1500
        self.assertTrue(p.big(4000))             # 2000 token
        self.assertFalse(vb_stub.Params(0.5, 700, 300, 300).big(1500))    # 过阈值但换了省不了多少: 不换

    def test_measure_skip_and_media(self):
        d = {"message": {"content": [{"type": "tool_result", "tool_use_id": "a", "content": "z" * 5000},
                                     {"type": "tool_result", "tool_use_id": "b", "content": "z" * 5000},
                                     {"type": "tool_result", "tool_use_id": "c", "content": [{"type": "image", "source": {"data": "xx"}}]},
                                     {"type": "tool_result", "tool_use_id": "d", "content": "短"}]}}
        m = vb_stub.measure(d, skip=[False, True, False, False])
        self.assertEqual([e["o"] for e in m], [0, 2])
        self.assertEqual(m[1]["m"], 1)


class Estimates(Base):
    def test_off_by_default(self):
        self.assertIs(core.STUB_TOOL_RESULTS, False)
        self.assertIs(config.DEFAULTS["stub_tool_results"], False)
        self.assertEqual(config.DEFAULTS["stub_threshold_tokens"], 1500)
        s = core.Session(self.p)
        p = core.plan_cut(s, 30000, graft_cap=None, recall_est=1000, pack_est=1000, overhead=0)
        self.assertNotIn("stub", p)

    def test_keep_estimates_smaller_with_stub_and_unchanged_without(self):
        s = core.Session(self.p)
        ch = s.chain()
        recs = [s.recs[u] for u in ch]
        est, ratio = core.token_estimates(recs)
        base = core.keep_estimates(recs, est)
        on = core.keep_estimates(recs, est, stub=vb_stub.Params(ratio, 1500, 300, 300))
        self.assertEqual(base, core.keep_estimates(recs, est, stub=None))
        self.assertLess(sum(on), sum(base))
        for r, a, b in zip(recs, base, on):
            if not r.get("trs"):
                self.assertEqual(a, b)         # 没有大工具结果的记录一点不变(对方的话、我的话)
            else:
                self.assertLessEqual(b, a)

    def test_plan_cut_counts_after_stub(self):
        s = core.Session(self.p)
        kw = dict(graft_cap=None, recall_est=1000, pack_est=1000, overhead=0)
        off = core.plan_cut(s, 30000, **kw)
        self.stub_on()
        on = core.plan_cut(core.Session(self.p), 30000, **kw)
        self.assertIn("stub", on)
        self.assertLess(on["est_keep_nostub"] - on["est_keep"], on["est_keep_nostub"])
        self.assertLessEqual(on["est_keep"], on["est_keep_nostub"])
        # 同一个切点, 开着算出来比关着小
        s2 = core.Session(self.p)
        pinned = core.plan_cut(s2, 30000, head_uuid=off["head_uuid"], **kw)
        self.assertLess(pinned["est_keep"], off["est_keep"])
        self.assertEqual(pinned["est_keep_nostub"], off["est_keep"])


class Graft(Base):
    def shell(self, p, sess):
        r = core.Run.__new__(core.Run)
        r.sess, r.p, r.words, r.block, r.path = sess, p, "词", "回忆块正文", self.p
        r.fork = {"fkept": [], "duration_ms": 1}
        r.new_vol = 7
        r.entries = [{"vol": 7, "end": {"uuid": p["cut_uuid"]}}]
        r.result = {"backup": self.backup}
        r.log = lambda m: None
        return r

    def plan(self, keep=30000):
        s = core.Session(self.p)
        p = core.plan_cut(s, keep, graft_cap=None, recall_est=1000, pack_est=1000, overhead=0)
        return s, p

    def test_off_graft_is_exactly_old_behaviour(self):
        s, p = self.plan()
        r = self.shell(p, s)
        blob, info, preserved = r.prepare_graft()
        self.assertNotIn("stub", info)
        self.assertEqual(blob.count(b"\n"), 2)
        self.assertEqual(preserved, core.kept_uuids(s, s.chain()[p["head_pos"]:]))

    def run_on(self, **kw):
        self.stub_on(**kw)
        s, p = self.plan()
        r = self.shell(p, s)
        blob, info, preserved = r.prepare_graft()
        return s, p, r, blob, info, preserved

    def test_stubs_made_and_file_shape(self):
        s, p, r, blob, info, preserved = self.run_on()
        n = info["stub"]["records"]
        self.assertGreater(n, 0)
        lines = blob.decode().splitlines()
        self.assertEqual(len(lines), n + 2)
        self.assertEqual(json.loads(lines[-2])["subtype"], "compact_boundary")
        self.assertTrue(json.loads(lines[-1])["isCompactSummary"])
        stubs = [json.loads(x) for x in lines[:-2]]
        for d in stubs:
            self.assertIn("stubOf", d)
            self.assertNotIn("toolUseResult", d)
            self.assertEqual(d["stubOf"]["file"], self.backup)
            self.assertIn(d["stubOf"]["uuid"], s.recs)

    def test_text_untouched_and_stub_content(self):
        s, p, r, blob, info, preserved = self.run_on()
        stubs = {json.loads(x)["stubOf"]["uuid"]: json.loads(x) for x in blob.decode().splitlines()[:-2]}
        orig_to_new = {}
        pres_orig = set(core.kept_uuids(s, s.chain()[p["head_pos"]:]))
        for u in preserved:
            if u in pres_orig:
                continue
            orig_to_new[u] = True
        # 她的话每一条都还是原件(同 uuid、同字节)
        her_in = [u for u in self.marks["her"] if u in pres_orig]
        self.assertTrue(her_in)
        for u in her_in:
            self.assertIn(u, preserved)
        # 通话工具的结果不换; 小结果不换; 大结果带图的换
        for u in self.marks["call"]:
            self.assertNotIn(u, stubs)
        for u in self.marks["small"]:
            self.assertNotIn(u, stubs)
        kept_big = [u for u in self.marks["big"] if u in pres_orig and u not in self.marks["call"]]
        self.assertTrue(kept_big)
        for u in kept_big:
            st = stubs[u]
            c = st["message"]["content"][0]["content"]
            txt = [b["text"] for b in c if b["type"] == "text"]
            self.assertTrue(any("存根：工具结果太长" in t and self.backup in t and "条〕" in t for t in txt))
            self.assertTrue(any("存根：这里原有一张工具截图" in t for t in txt))
            self.assertFalse(any(b["type"] == "image" for b in c))
            self.assertTrue(txt[0].startswith("文件"))              # 头
            self.assertTrue(txt[0].rstrip().endswith("x" * 10))       # 尾(最后一行的内容)
            full = self.rows[[x["uuid"] for x in self.rows].index(u)]["message"]["content"][0]["content"][0]["text"]
            self.assertLess(len(txt[0]), len(full) / 2)

    def test_images_switch(self):
        s, p, r, blob, info, preserved = self.run_on(tool_images=False)
        for x in blob.decode().splitlines()[:-2]:
            c = json.loads(x)["message"]["content"][0]["content"]
            self.assertTrue(any(b["type"] == "image" for b in c))        # 图开关关着: 图原样, 只换文字

    def test_raw_sha_follows_originals_and_verify_passes(self):
        s, p, r, blob, info, preserved = self.run_on()
        pres_orig = core.kept_uuids(s, s.chain()[p["head_pos"]:])
        self.assertNotEqual(preserved, pres_orig)
        want = s.raw_sha(pres_orig)
        s2 = core.Session(self.p, extra=blob)
        self.assertEqual(s2.raw_sha(preserved), want)             # 指纹按原件算, 存根不影响
        self.assertEqual([s2.line_of(u) for u in preserved], [s.line_of(u) for u in pres_orig])
        self.assertEqual(r.verify_graft(info, preserved, None, extra=blob), [])

    def test_verify_catches_tampered_original(self):
        s, p, r, blob, info, preserved = self.run_on()
        d = [json.loads(x) for x in blob.decode().splitlines()]
        d[0]["stubOf"]["sha256"] = "0" * 64
        bad = b"".join((json.dumps(x, ensure_ascii=False, separators=(",", ":")) + "\n").encode() for x in d)
        got = r.verify_graft(info, preserved, None, extra=bad)
        self.assertTrue(any("sha" in x for x in got), got)

    def test_verify_catches_backup_mismatch(self):
        s, p, r, blob, info, preserved = self.run_on()
        o = s.recs[json.loads(blob.decode().splitlines()[0])["stubOf"]["uuid"]]
        with open(self.backup, "r+b") as f:        # 备份里原件那行被改了一个字节
            f.seek(o["off"])
            f.write(b"[")
        got = r.verify_graft(info, preserved, None, extra=blob)
        self.assertTrue(any("备份" in x for x in got), got)

    def test_chain_after_graft_and_smaller_context(self):
        s, p, r, blob, info, preserved = self.run_on()
        s2 = core.Session(self.p, extra=blob)
        ch = s2.chain(leaf=preserved[-1])
        self.assertEqual(ch[0], info["boundary"])
        self.assertEqual(ch[1:2], [info["summary_uuid"]])
        self.assertEqual(ch[2:], preserved)
        before = sum(s.recs[u]["chars"] for u in core.kept_uuids(s, s.chain()[p["head_pos"]:]))
        after = sum(s2.recs[u]["chars"] for u in preserved)
        self.assertLess(after, before * 0.5)

    def test_next_breath_sees_stubs_as_small_and_not_restubbed(self):
        s, p, r, blob, info, preserved = self.run_on()
        s2 = core.Session(self.p, extra=blob)
        p2 = vb_stub.Params.load(p["stub"])
        for u in preserved:
            rr = s2.recs[u]
            if rr.get("stub_of"):
                self.assertTrue(rr["chars"] < s.recs[rr["stub_of"]]["chars"])
                self.assertEqual(vb_stub.saved_chars(rr.get("trs"), p2), 0)       # 已经是存根, 不会再换一遍

    def test_stubbed_records_not_her_words(self):
        """存根只出现在 tool_result 记录上: 对方的话(user 文本)记录没有 trs, 不可能被换."""
        s = core.Session(self.p)
        for u in self.marks["her"]:
            self.assertNotIn("trs", s.recs[u])
        for u in self.marks["call"]:
            self.assertNotIn("trs", s.recs[u])          # 通话工具的块不记

    def test_threshold_configurable(self):
        s, p, r, blob, info, preserved = self.run_on(threshold_tokens=500000)
        self.assertEqual(info["stub"]["text_blocks"], 0)       # 阈值高到没有够大的文字; 图开着, 只换图
        self.assertGreater(info["stub"]["media"], 0)
        core.STUB_TOOL_IMAGES = False
        s, p = self.plan()
        blob, info, preserved = self.shell(p, s).prepare_graft()
        self.assertNotIn("stub", info)                          # 文字、图都不换 = 一条存根没有, 跟关着一样
        self.assertEqual(blob.count(b"\n"), 2)


class CutMode(Base):
    """stub_cut_mode: shrink(缺省, 切点照没存根的估量选, 选定后再换存根 → 总量真降) / more_raw(切点按换后的估量选, 同预算多留原话)."""
    KW = dict(graft_cap=None, recall_est=1000, pack_est=1000, overhead=0)
    shell = Graft.shell
    plan = Graft.plan

    def setUp(self):
        super().setUp()
        self.saved_mode = core.STUB_CUT_MODE
        self.addCleanup(lambda: setattr(core, "STUB_CUT_MODE", self.saved_mode))

    def three(self, keep=30000, **kw):
        """(关, shrink, more_raw) 各算一回切点."""
        core.STUB_TOOL_RESULTS = False
        off = core.plan_cut(core.Session(self.p), keep, **dict(self.KW, **kw))
        core.STUB_TOOL_RESULTS = True
        core.STUB_CUT_MODE = "shrink"
        shr = core.plan_cut(core.Session(self.p), keep, **dict(self.KW, **kw))
        core.STUB_CUT_MODE = "more_raw"
        raw = core.plan_cut(core.Session(self.p), keep, **dict(self.KW, **kw))
        return off, shr, raw

    def test_defaults(self):
        self.assertEqual(core.STUB_CUT_MODE, "shrink")
        self.assertEqual(config.DEFAULTS["stub_cut_mode"], "shrink")
        self.assertEqual(core.STUB_CUT_MODES, ("shrink", "more_raw"))

    def test_engine_reads_config_and_bad_value_falls_back_to_shrink(self):
        import engine
        base = dict(config.DEFAULTS)
        for given, want in (("more_raw", "more_raw"), ("shrink", "shrink"), ("MORE_RAW", "more_raw"), ("乱写", "shrink"), (None, "shrink"), ("", "shrink")):
            cfg = dict(base, stub_cut_mode=given)
            engine.apply_core_config(cfg)
            self.assertEqual(core.STUB_CUT_MODE, want, given)
        cfg = dict(base)
        cfg.pop("stub_cut_mode")
        engine.apply_core_config(cfg)
        self.assertEqual(core.STUB_CUT_MODE, "shrink")

    def test_shrink_same_cut_as_off_and_total_drops(self):
        off, shr, raw = self.three()
        self.assertEqual(shr["stub_cut_mode"], "shrink")
        self.assertEqual(shr["head_uuid"], off["head_uuid"])          # 切点跟关着时同一条
        self.assertEqual(shr["head_pos"], off["head_pos"])
        self.assertEqual(shr["cut_kind"], off["cut_kind"])
        self.assertEqual(shr["est_keep_nostub"], off["est_keep"])     # 不换存根的量 = 关着时的量
        self.assertLess(shr["est_keep"], off["est_keep"])             # 换存根以后的量更小
        self.assertLess(shr["est_graft"], off["est_graft"])           # 接回后总量真降
        self.assertEqual(off["est_graft"] - shr["est_graft"], off["est_keep"] - shr["est_keep"])
        # 报的量 = 同一切点钉死、开着算出来的量
        core.STUB_CUT_MODE = "shrink"
        pin = core.plan_cut(core.Session(self.p), 30000, head_uuid=off["head_uuid"], **self.KW)
        self.assertEqual(shr["est_keep"], pin["est_keep"])

    def test_more_raw_keeps_older_cut_and_total_barely_drops(self):
        off, shr, raw = self.three()
        self.assertEqual(raw["stub_cut_mode"], "more_raw")
        self.assertLess(raw["head_pos"], off["head_pos"])             # 同预算往前多留原话
        self.assertGreater(raw["est_keep_nostub"], off["est_keep"])   # 不换存根的话留得比关着时多
        self.assertLessEqual(raw["est_keep"], raw["allowed_keep"])    # est_keep 是换后的量, 照样不超上限
        self.assertGreater(raw["est_graft"], shr["est_graft"])        # 总量比 shrink 高

    def test_more_raw_is_the_0229_behaviour(self):
        """more_raw 的切点 = 把"换后估量"当尺子选出来的(钉在这个切点再算, 估量一样)."""
        off, shr, raw = self.three()
        core.STUB_CUT_MODE = "more_raw"
        pin = core.plan_cut(core.Session(self.p), 30000, head_uuid=raw["head_uuid"], **self.KW)
        self.assertEqual(pin["est_keep"], raw["est_keep"])
        self.assertEqual(pin["est_keep_nostub"], raw["est_keep_nostub"])

    def test_mode_ignored_when_switch_off(self):
        core.STUB_TOOL_RESULTS = False
        outs = []
        for m in ("shrink", "more_raw"):
            core.STUB_CUT_MODE = m
            p = core.plan_cut(core.Session(self.p), 30000, **self.KW)
            self.assertNotIn("stub", p)
            self.assertNotIn("stub_cut_mode", p)
            outs.append(p)
        self.assertEqual(outs[0], outs[1])

    def test_shrink_fallback_cut_path(self):
        """没有日界/换话题处/整句可挑、走老兜底(_plan_cut_old)时, shrink 也用没存根的量选, 报换后的量."""
        s = core.Session(self.p)
        core.STUB_TOOL_RESULTS = False
        off = core.plan_cut(s, 30000, day_gap_h=10000, topic_gap_min=10000, band=(5.0, 6.0), day_band=(5.0, 6.0), **self.KW)
        core.STUB_TOOL_RESULTS = True
        core.STUB_CUT_MODE = "shrink"
        shr = core.plan_cut(core.Session(self.p), 30000, day_gap_h=10000, topic_gap_min=10000, band=(5.0, 6.0), day_band=(5.0, 6.0), **self.KW)
        self.assertTrue(off["cut_kind"].startswith("fallback"), off["cut_kind"])
        self.assertEqual(shr["head_uuid"], off["head_uuid"])
        self.assertEqual(shr["est_keep_nostub"], off["est_keep"])
        self.assertLess(shr["est_keep"], off["est_keep"])

    def graft(self, mode):
        self.stub_on()
        core.STUB_CUT_MODE = mode
        s, p = self.plan()
        r = self.shell(p, s)
        blob, info, preserved = r.prepare_graft()
        bad = r.verify_graft(info, preserved, 0, extra=blob)
        return s, p, blob, info, preserved, bad

    def test_graft_verifies_in_both_modes_and_raw_sha_same_as_off_at_same_cut(self):
        for mode in ("shrink", "more_raw"):
            s, p, blob, info, preserved, bad = self.graft(mode)
            self.assertEqual(bad, [], mode)
            self.assertGreater(info["stub"]["records"], 0, mode)
        # shrink 的保留名单对应的原件序列 = 关着时同一切点的原件序列(她的话、我的话一条不多一条不少)
        s, p, blob, info, preserved, bad = self.graft("shrink")
        core.STUB_TOOL_RESULTS = False
        s0, p0 = self.plan()
        pres0 = core.kept_uuids(s0, s0.chain()[p0["head_pos"]:])
        sess2 = core.Session(self.p, extra=blob)
        self.assertEqual([sess2.recs[u].get("stub_of") or u for u in preserved], pres0)
        self.assertEqual(sess2.raw_sha(preserved), s0.raw_sha(pres0))

    def test_shrink_real_chars_in_graft_smaller_than_off_at_same_cut(self):
        s, p, blob, info, preserved, bad = self.graft("shrink")
        sess2 = core.Session(self.p, extra=blob)
        stub_chars = sum(sess2.recs[u]["chars"] for u in preserved)
        core.STUB_TOOL_RESULTS = False
        s0, p0 = self.plan()
        pres0 = core.kept_uuids(s0, s0.chain()[p0["head_pos"]:])
        self.assertEqual(p["head_uuid"], p0["head_uuid"])
        self.assertLess(stub_chars, sum(s0.recs[u]["chars"] for u in pres0) * 0.8)


class NewerThanBackup(Graft):
    """46tech/stub-newer-than-backup-1221: 备份之后才写进会话的原件, 备份里没有它, 不换存根(否则"原件在备份第 N 条"指空, 接回核对必停)."""
    def setup_cut(self):
        self.stub_on()
        s, p = self.plan()
        pres = core.kept_uuids(s, s.chain()[p["head_pos"]:])
        big = [u for u in pres if u in self.marks["big"]]
        self.assertGreater(len(big), 1)
        size = s.recs[big[0]]["off"] + s.recs[big[0]]["len"]       # 备份只到第一个大结果(含): 其余大结果是备份之后才写的
        data = open(self.p, "rb").read()[:size]
        open(self.backup, "wb").write(data)
        return s, p, big, size

    def test_no_stub_for_originals_past_backup_and_check_passes(self):
        s, p, big, size = self.setup_cut()
        r = self.shell(p, s)
        r.result = {"backup": self.backup, "backup_size": size}
        blob, info, preserved = r.prepare_graft()
        stubbed = {json.loads(x)["stubOf"]["uuid"] for x in blob.decode().splitlines()[:-2]}
        self.assertEqual(stubbed, {big[0]})
        for u in big[1:]:
            self.assertIn(u, preserved)
        with open(self.p, "ab") as f:
            f.write(blob)
        self.assertEqual(core.Session(self.p).check_stubs(preserved, self.backup), [])

    def test_check_stubs_flags_original_missing_from_backup(self):
        s, p, big, size = self.setup_cut()
        r = self.shell(p, s)
        r.result = {"backup": self.backup}          # 老写法(不知道备份多长): 照旧给存根, 核对要明说原件不在备份里
        blob, info, preserved = r.prepare_graft()
        with open(self.p, "ab") as f:
            f.write(blob)
        bad = core.Session(self.p).check_stubs(preserved, self.backup)
        self.assertTrue(any("备份之后才写进会话" in x for x in bad))

    def test_stub_n_est_counts_only_inside_backup(self):
        """0.2.33: 切点估量 stub_n_est 也只数备份范围内的(跟 build_stubs 同口径)."""
        self.stub_on()
        s, p = self.plan()
        pres = core.kept_uuids(s, s.chain()[p["head_pos"]:])
        big = [u for u in pres if u in self.marks["big"]]
        size = s.recs[big[0]]["off"] + s.recs[big[0]]["len"]
        full = core.plan_cut(s, 30000, graft_cap=None, recall_est=1000, pack_est=1000, overhead=0)
        part = core.plan_cut(s, 30000, graft_cap=None, recall_est=1000, pack_est=1000, overhead=0, backup_size=size)
        self.assertEqual(full["stub_n_est"], len(big))
        self.assertEqual(part["stub_n_est"], 1)
        none = core.plan_cut(s, 30000, graft_cap=None, recall_est=1000, pack_est=1000, overhead=0, backup_size=None)
        self.assertEqual(none["stub_n_est"], full["stub_n_est"])


if __name__ == "__main__":
    unittest.main()
