#!/usr/bin/env python3
"""0.2.10 在复制窗整程验出来的几处小毛病: 核账兵第一行示例带真数字、开始纸条写卷失败也照发(并补没成纸条)、
graft_cap 靠近触发线报出来、刚接回的几分钟里不再触发同一窗、找人纸条按递出那刻的状态写、核账兵可在漏记文件上写建议处置。
合成数据、临时目录, 不调模型、不碰 tmux。跑法: python3 tests/test_fork1205.py"""
import os
import re
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import config  # noqa: E402
import core  # noqa: E402
import doctor  # noqa: E402
import engine  # noqa: E402
import hook  # noqa: E402
import vb_audit as A  # noqa: E402


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


class AuditHeadExample(unittest.TestCase):
    def test_template_example_uses_real_digits_not_letters(self):
        t = read("words", "audit_prompt.md")
        self.assertNotIn("补 N 处", t)
        m = A.HEAD_RE.search(t)
        self.assertIsNotNone(m, "示例那行得能被插件的读法读出数来")
        self.assertIn("不许照抄", t)
        self.assertIn("第一行就是下面这一行，前面不许有任何别的字", t)

    def test_head_with_digits_is_summarised(self):
        self.assertEqual(A.summarize("核账兵交回｜补 2 处｜挪完结 1 条｜拿不准 3 条\n"), "补了 2 处、挪完结 1 条、拿不准 3 条")
        self.assertIn("没按格式", A.summarize("核账兵交回｜补 N 处｜挪完结 N 条｜拿不准 N 条"))


class Env(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ)       # 测试里改的环境变量(VOLUME_BREATH_HOME/CLAUDE_CONFIG_DIR/VOLUME_BREATH_CONFIG/TMUX_PANE…)结束后原样还回, 不带坏后面的测试
        p.start()
        self.addCleanup(p.stop)
        self.tmp = tempfile.mkdtemp()
        os.environ["VOLUME_BREATH_HOME"] = os.path.join(self.tmp, "vb")
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.tmp, "cc")
        os.makedirs(os.environ["CLAUDE_CONFIG_DIR"])

    def patch(self, obj, name, val):
        q = mock.patch.object(obj, name, val)
        q.start()
        self.addCleanup(q.stop)


class StartNoteAlwaysSent(Env):
    def engine_stub(self, fail_in):
        e = engine.Engine.__new__(engine.Engine)
        logs, order = [], []
        e.log = logs.append
        e.logs, e.order = logs, order
        e.args = types.SimpleNamespace(keep_raw=1, cwd=self.tmp, words="w")
        e.cfg = config.load(self.tmp)
        e.sid, e.path, e.pane, e.dir = "sidF", "/x", "%1", self.tmp
        e.vols = types.SimpleNamespace(dir=self.tmp)
        e.cycle = types.SimpleNamespace(begin=lambda: {"n": 1}, end=lambda: None)
        e.p = {"head_local": "h", "head_text": "t", "est_keep": 1, "est_graft": 2}
        e.st = lambda **kw: None
        e.save = lambda: None
        e.result = {}
        e.blocked_final = False
        e.clear_old_signals = lambda: order.append("clear")
        e.backup = lambda: order.append("backup")
        e.plan = lambda: order.append("plan")

        def start_write():
            order.append("start_write")
            if fail_in:
                raise core.Stop("写卷一开头就失败")
        e.start_write = start_write
        e.audit_begin = lambda: order.append("audit_begin")
        e.send_start_note = lambda: order.append("start_note")
        e.wait_both = lambda: order.append("wait_both")
        e.assemble_block = e.wait_and_graft = e.after_graft = lambda: None
        e.block, e.block_info = "", {}
        return e

    def test_start_note_is_queued_before_the_write_starts(self):
        e = self.engine_stub(False)
        import vb_audit
        sent = []
        self.patch(vb_audit, "Outbox", lambda say, log=None, **kw: types.SimpleNamespace(put=lambda *a, **k: None, items=[], flush=lambda: None, pending=lambda: False))
        self.patch(engine, "HumanWatch", lambda path: None)
        e.run()
        self.assertLess(e.order.index("start_note"), e.order.index("start_write"))

    def test_write_failure_still_leaves_start_note_and_sends_fail_note(self):
        e = self.engine_stub(True)
        import vb_audit
        puts = []
        self.patch(vb_audit, "Outbox", lambda say, log=None, **kw: types.SimpleNamespace(put=lambda text, **k: puts.append(text), items=[], flush=lambda: None, pending=lambda: False))
        self.patch(engine, "HumanWatch", lambda path: None)
        self.assertEqual(e.run(), 1)
        self.assertIn("start_note", e.order)
        self.assertTrue(any("没成" in t and "写卷一开头就失败" in t for t in puts), puts)


class NearTrigger(Env):
    def check(self, conf):
        import json
        p = os.path.join(self.tmp, "conf.json")
        with open(p, "w") as f:
            json.dump(conf, f)
        os.environ["VOLUME_BREATH_CONFIG"] = p
        return doctor.check(self.tmp, {"TMUX": "x", "TMUX_PANE": "%1"})

    def test_doctor_warns_when_graft_cap_close_to_trigger(self):
        out = self.check({"trigger_tokens": 200000, "graft_cap": 180000, "keep_raw": 60000})
        self.assertTrue(any(k == "warn" and "graft_cap" in m for k, m in out), out)

    def test_doctor_ok_when_cap_has_margin(self):
        out = self.check({"trigger_tokens": 880000, "graft_cap": 400000})
        self.assertTrue(any(k == "ok" and "graft_cap" in m for k, m in out), out)


class PostGraftQuiet(Env):
    def run_sentinel(self, st, use):
        spawned = []
        self.patch(hook, "spawn_worker", lambda *a, **k: spawned.append(a))
        self.patch(hook, "last_usage", lambda p: use)
        self.patch(hook.eng, "read_state", lambda sid: dict(st))
        self.patch(hook.eng, "write_state", lambda sid, **kw: None)
        self.patch(hook.eng, "in_tmux", lambda env=None: True)
        self.patch(hook, "check_stale", lambda sid, st: st)
        self.patch(hook.vb_audit, "pop_human", lambda sid: [])
        self.patch(hook, "verify_graft", lambda *a: None)
        self.patch(hook, "out", lambda **kw: None)
        os.environ["TMUX_PANE"] = "%1"
        hook.sentinel("UserPromptSubmit", {"session_id": "s1", "transcript_path": "/x", "cwd": self.tmp})
        return spawned

    def test_no_new_breath_right_after_graft(self):
        self.assertEqual(self.run_sentinel({"phase": "done", "grafted_at": time.time() - 60}, 900000), [])

    def test_breath_again_after_the_quiet_window(self):
        self.assertEqual(len(self.run_sentinel({"phase": "done", "grafted_at": time.time() - 3600}, 900000)), 1)


class ReachMemoAtDelivery(Env):
    def test_outbox_resolves_callable_text_when_delivering(self):
        said = []
        ob = A.Outbox(lambda t: said.append(t) or True)
        state = {"memo": "还在写"}
        ob.put(lambda: f"回忆{state['memo']}")
        state["memo"] = "写好了"                     # 排队以后、递出之前回忆写好了
        ob.flush()
        self.assertEqual(said, ["回忆写好了"])


class GapFileForSoldier(Env):
    def test_gap_file_is_readable_editable_and_in_prompt(self):
        gp = os.path.join(self.tmp, "gap_pending.md")
        open(gp, "w").write("x")
        argv = A.audit_permission_args("/s/a.jsonl", {"todo": "/b/t.md", "done": "/b/d.md", "gap": gp}, "/w/x")
        allow = argv[argv.index("--allowedTools") + 1:]
        self.assertIn(f"Edit(/{gp})", allow)
        p = A.build_prompt("漏记在 {GAP_FILE}", todo="/b/t.md", done="/b/d.md", session_file="/s", workdir="/w", since_iso=None, name="n", auto=True, gap=gp)
        self.assertIn(gp, p)
        p2 = A.build_prompt("漏记在 {GAP_FILE}", todo="/b/t.md", done="/b/d.md", session_file="/s", workdir="/w", since_iso=None, name="n", auto=True)
        self.assertIn("没有单独的漏记文件", p2)
        self.assertFalse([a for a in allow if a.startswith(("Write", "Bash"))])

    def test_plugin_prompt_mentions_gap_file_placeholder(self):
        self.assertIn("{GAP_FILE}", read("words", "audit_prompt.md"))


if __name__ == "__main__":
    unittest.main()
