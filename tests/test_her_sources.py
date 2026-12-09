#!/usr/bin/env python3
"""0.2.11: 对方的原话还有两条路进窗——群帖(发帖人是对方)、电话里说的(电话工具结果/任务通知里 User replied / She said 引号那段).
旧版只认对方直接打的字, 这两种话被判"找不到". 样本全是造的(天气、文具), 跟任何人的真话无关.
运行: python3 tests/test_her_sources.py"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import core  # noqa: E402

NAMES = ["小林"]
TOOLS = ["ringback-voice/converse", "ringback-voice/call_start", "ringback-voice/listen", "ringback-video/vc_converse"]
GROUP = ("💬 【读书群】小林 说:\nmid: gm_000000000001\n@某窗 明天图书馆下午闭馆，记得提前还书。\n第二行：橡皮在抽屉里。\n"
         "回帖: python3 reply.py '你的话'")
OTHER = "💬 【读书群】小周 说:\nmid: gm_000000000002\n铅笔我已经借走了，周五还。\n回帖: python3 -c \"x\""
CALL_VIDEO = "阳台那盆薄荷被风吹倒了两回，我先扶起来再说。"
CALL_VOICE = "周三下午去买两支蓝色水笔，顺便带一块新橡皮。"
CALL_NOTE = "明天早上天气好的话，我想把窗帘拆下来洗一洗。"
TALKOVER = "等一下，先别念了。"
LISTEN = "我刚才在阳台上看了一会儿云。"
POST_A = "第一帖：明天去借两本书。"
POST_B = "别人的帖：我把橡皮借走了。"
MINE_PHONE = "我这边先把今天的清单念一遍，好不好，第一条是整理书架。"


def rec(u, par, typ, ts, **kw):
    d = {"uuid": u, "parentUuid": par, "type": typ, "timestamp": ts, "isSidechain": False}
    d.update(kw)
    return d


def build():
    L = []
    L.append(rec("u1", None, "user", "2026-03-02T05:00:00.000Z", origin={"kind": "human"}, message={"role": "user", "content": GROUP}))
    L.append(rec("u2", "u1", "user", "2026-03-02T05:10:00.000Z", origin={"kind": "human"}, message={"role": "user", "content": OTHER}))
    L.append(rec("a1", "u2", "assistant", "2026-03-02T05:20:00.000Z", message={"role": "assistant", "model": "claude-x", "content": [
        {"type": "tool_use", "id": "t1", "name": "mcp__ringback-video__vc_converse", "input": {"text": MINE_PHONE}}]}))
    L.append(rec("u3", "a1", "user", "2026-03-02T05:21:00.000Z", message={"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": f'She said: "{CALL_VIDEO}"'}]}]}))
    L.append(rec("a2", "u3", "assistant", "2026-03-02T05:30:00.000Z", message={"role": "assistant", "model": "claude-x", "content": [
        {"type": "tool_use", "id": "t2", "name": "mcp__ringback-voice__converse", "input": {"text": "好的"}}]}))
    L.append(rec("u4", "a2", "user", "2026-03-02T05:31:00.000Z", message={"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t2", "content": json.dumps({"result": f'User replied: "{CALL_VOICE}"'}, ensure_ascii=False)}]}))
    L.append(rec("a3", "u4", "assistant", "2026-03-02T05:40:00.000Z", message={"role": "assistant", "model": "claude-x", "content": [
        {"type": "tool_use", "id": "t3", "name": "mcp__other__lookup", "input": {}}]}))
    L.append(rec("u5", "a3", "user", "2026-03-02T05:41:00.000Z", message={"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t3", "content": 'She said: "这句来自不相干的工具，不算对方的话。"'}]}))
    note = (f"<task-notification>\n<task-id>k1</task-id>\n<status>completed</status>\n<summary>MCP task k1 (ringback-video/vc_converse) completed.</summary>\n"
            f"<result>\nShe said: \"{CALL_NOTE}\"\n</result>\n</task-notification>")
    L.append(rec("u6", "u5", "user", "2026-03-02T05:50:00.000Z", origin={"kind": "task-notification"}, message={"role": "user", "content": note}))
    def call(i, par, ts, tool, name, content):
        L.append(rec(f"ca{i}", par, "assistant", ts, message={"role": "assistant", "model": "claude-x", "content": [
            {"type": "tool_use", "id": f"tc{i}", "name": name, "input": {}}]}))
        L.append(rec(f"cu{i}", f"ca{i}", "user", ts, message={"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"tc{i}", "content": content}]}))
    W = lambda x: json.dumps({"result": x}, ensure_ascii=False)
    call(1, "u6", "2026-03-02T06:00:00.000Z", "x", "mcp__ringback-voice__call_start",
         W(f'INTERRUPTED — you only got to say: "{MINE_PHONE}". You had NOT yet said: "后半句". The user talked over you with: "{TALKOVER}". Wait for her.'))
    call(2, "cu1", "2026-03-02T06:10:00.000Z", "x", "mcp__ringback-voice__listen", W(LISTEN))
    call(3, "cu2", "2026-03-02T06:20:00.000Z", "x", "mcp__ringback-voice__listen", W("[SILENCE]"))
    call(4, "cu3", "2026-03-02T06:30:00.000Z", "x", "mcp__ringback-voice__call_start", W("[NO ANSWER] — the user did not pick up."))
    call(5, "cu4", "2026-03-02T06:40:00.000Z", "x", "mcp__ringback-voice__converse", W("[SILENCE] — user said nothing; you may prompt again."))
    L.append(rec("g1", "cu5", "user", "2026-03-02T07:00:00.000Z", origin={"kind": "human"}, message={"role": "user", "content":
        f"💬 【读书群】小林 说:\nmid: gm_1\n{POST_A}\n回帖: cmd1\n💬 【读书群】小周 说:\nmid: gm_2\n{POST_B}\n回帖: cmd2"}))
    L.append(rec("g2", "g1", "user", "2026-03-02T07:10:00.000Z", origin={"kind": "human"}, message={"role": "user", "content":
        f"💬 【读书群】小周 说:\nmid: gm_3\n{POST_B}\n💬 【读书群】小林 说:\nmid: gm_4\n{POST_A}"}))
    p = tempfile.mkstemp(suffix=".jsonl")[1]
    with open(p, "w", encoding="utf-8") as f:
        for d in L:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    return p


def corpus(sess):
    uu = list(sess.order)
    mat, cp = core.build_material(sess, uu)
    return mat, cp, core.Corpus(cp["her"], cp["mine"], cp["other"]), core.her_corpus_from(sess, uu)


def hm(ts):
    return core.local_dt(ts).strftime("%Y-%m-%d %H:%M")


class HerSources(unittest.TestCase):
    def setUp(self):
        self.path = build()
        core.set_dialect(core.Dialect(stamped=True))
        core.set_her_sources((), ())
        self.sess = core.Session(self.path)

    def tearDown(self):
        core.set_her_sources((), ())
        core.set_dialect(core.Dialect())
        os.unlink(self.path)

    def sec4(self):
        return (f"- {hm('2026-03-02T05:00:00Z')} 「明天图书馆下午闭馆，记得提前还书」\n"
                f"- {hm('2026-03-02T05:21:00Z')} 「{CALL_VIDEO}」\n"
                f"- {hm('2026-03-02T05:31:00Z')} 「{CALL_VOICE}」\n"
                f"- {hm('2026-03-02T05:50:00Z')} 「{CALL_NOTE}」")

    def test_before_not_found(self):
        _, _, c, _ = corpus(self.sess)
        ok, bad = core.check_l4(self.sec4(), c)
        self.assertEqual((len(ok), len(bad)), (0, 4))

    def test_after_found(self):
        core.set_her_sources(NAMES, TOOLS)
        sess = core.Session(self.path)
        _, _, c, _ = corpus(sess)
        ok, bad = core.check_l4(self.sec4(), c)
        self.assertEqual((len(ok), bad), (4, []))

    def test_group_header_and_tail_stripped(self):
        core.set_her_sources(NAMES, TOOLS)
        hs = core.her_said(self.sess.record("u1"))
        self.assertEqual(hs[2], "@某窗 明天图书馆下午闭馆，记得提前还书。\n第二行：橡皮在抽屉里。")
        self.assertEqual(hs[0], hm("2026-03-02T05:00:00Z"))

    def test_others_group_post_not_hers(self):
        core.set_her_sources(NAMES, TOOLS)
        sess = core.Session(self.path)
        _, cp, c, her = corpus(sess)
        self.assertIsNone(core.her_said(sess.record("u2")))
        self.assertFalse(any("铅笔我已经借走" in x for _, x in cp["her"]))
        self.assertEqual(c.find("铅笔我已经借走", hers_only=True), [])
        ok, bad = core.check_l4(f"- {hm('2026-03-02T05:10:00Z')} 「铅笔我已经借走了，周五还」", c)
        self.assertEqual(len(bad), 1)

    def test_my_phone_words_not_hers(self):
        core.set_her_sources(NAMES, TOOLS)
        sess = core.Session(self.path)
        _, cp, c, _ = corpus(sess)
        self.assertEqual(c.find("先把今天的清单念一遍", hers_only=True), [])
        ok, bad = core.check_l4(f"- {hm('2026-03-02T05:20:00Z')} 「我这边先把今天的清单念一遍」", c)
        self.assertEqual(len(bad), 1)

    def test_unlisted_tool_not_hers(self):
        core.set_her_sources(NAMES, TOOLS)
        sess = core.Session(self.path)
        self.assertIsNone(core.her_said(sess.record("u5")))

    def test_empty_config_keeps_old_behaviour(self):
        core.set_dialect(core.Dialect())     # 缺省本子: 对方打的每一句都算, 群帖照旧整条算(没配 her_names 就不拆)
        hs = core.her_said(self.sess.record("u2"))
        self.assertIn("铅笔我已经借走", hs[2])
        self.assertIsNone(core.her_said(self.sess.record("u3")))

    def test_wrapped_voice_shapes(self):
        core.set_her_sources(NAMES, TOOLS)
        sess = core.Session(self.path)
        self.assertEqual(core.her_said(sess.record("u4"))[2], CALL_VOICE)         # {"result": "User replied: \"…\""}
        self.assertEqual(core.her_said(sess.record("cu1"))[2], TALKOVER)           # 对方插话
        self.assertEqual(core.her_said(sess.record("cu2"))[2], LISTEN)             # listen 整段
        for u in ("cu3", "cu4", "cu5"):                                            # 方括号标记不算
            self.assertIsNone(core.her_said(sess.record(u)), u)

    def test_talkover_excludes_my_words(self):
        core.set_her_sources(NAMES, TOOLS)
        sess = core.Session(self.path)
        _, _, c, _ = corpus(sess)
        self.assertEqual(c.find("后半句", hers_only=True), [])
        self.assertEqual(c.find(MINE_PHONE[:12], hers_only=True), [])

    def test_multi_post_split(self):
        core.set_her_sources(NAMES, TOOLS)
        sess = core.Session(self.path)
        a = core.her_said(sess.record("g1"))[2]
        self.assertIn(POST_A, a)
        self.assertNotIn("别人的帖", a)
        self.assertNotIn("回帖", a)
        b = core.her_said(sess.record("g2"))[2]            # 别人的在前、对方的在后: 对方的那段不能漏
        self.assertEqual(b, POST_A)

    def test_material_lines(self):
        core.set_her_sources(NAMES, TOOLS)
        sess = core.Session(self.path)
        mat, _, _, her = corpus(sess)
        self.assertIn("对方（电话里说的）：" + CALL_VIDEO, mat)
        self.assertGreaterEqual(len(her), 4)


if __name__ == "__main__":
    unittest.main()


class NotHerMarkersTest(unittest.TestCase):
    def test_bracket_marker_and_still_running_not_hers(self):
        from lib import core as C
        self.assertIsNone(C._call_reply('User replied: "[unclear]"', "ringback-voice/converse"))
        self.assertIsNone(C._call_reply("[unclear]", "ringback-voice/listen"))
        self.assertIsNone(C._call_reply("MCP tool vc_listen still running after 120s; continuing in background", "ringback-video/vc_listen"))
        self.assertEqual(C._call_reply('User replied: "今天风很大"', "ringback-voice/converse"), "今天风很大")
