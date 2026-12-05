#!/usr/bin/env python3
"""0.2.10 公开审计退修三缝(R1/R2/R3)的针: 全是合成、离线(假屏幕夹具、临时目录、真 flock), 不起 tmux、不调模型.
运行: python3 tests/test_seams_0210.py"""
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import config  # noqa: E402
import core  # noqa: E402
import engine  # noqa: E402
import vb_audit  # noqa: E402
import vb_cycle  # noqa: E402
from test_say_wrap import FakePane, WIDTH  # noqa: E402


class PhysicalRows(FakePane):
    """同样 4 行视口, 但按真换行分行(空行也占一行)."""
    def lines(self):
        out = []
        for line in self.buf.split("\n"):
            out.extend([line[i:i + WIDTH] for i in range(0, len(line), WIDTH)] or [""])
        return out

NOTE = "Synthetic note with a long body. " * 80
SHORT = "short synthetic note"


def runner(pane):
    r = engine.Engine.__new__(engine.Engine)
    r.pane, r.logs = "fake", []
    r.log = r.logs.append
    return r


class R1Say(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"VOLUME_BREATH_HOME": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def say(self, pane, text):
        r = runner(pane)
        with mock.patch.object(core, "tmux", pane.tmux), mock.patch.object(engine, "tmux", pane.tmux), mock.patch.object(engine.time, "sleep"):
            return r.say(text), r

    def test_short_note_typed_whole_and_entered(self):
        pane = FakePane()
        ok, _ = self.say(pane, SHORT)
        self.assertTrue(ok)
        self.assertEqual((pane.enters, pane.buf), (1, SHORT))

    def test_long_note_goes_to_file_and_short_pointer_is_entered(self):
        pane = FakePane()
        ok, r = self.say(pane, NOTE)
        self.assertTrue(ok)
        self.assertEqual(pane.enters, 1)
        self.assertLessEqual(core.box_lines(pane.buf, 80), core.SAY_SAFE_LINES, "框里只打一句看得全的指路话")
        path = pane.buf.split("全文在 ", 1)[1].split(" ，", 1)[0]
        self.assertEqual(Path(path).read_text(encoding="utf-8").rstrip("\n"), NOTE.rstrip("\n"))
        self.assertTrue(path.startswith(self.tmp.name))

    def test_hidden_prefix_typed_before_paste_is_not_submitted(self):
        class RacePane(FakePane):
            def tmux(self, *args, **kwargs):
                if args[0] == "send-keys" and "-l" in args:
                    self.buf = "SYNTHETIC_UNSENT_HUMAN_DRAFT: " + self.buf
                return super().tmux(*args, **kwargs)
        for text in (NOTE, SHORT):
            pane = RacePane()
            ok, r = self.say(pane, text)
            self.assertFalse(ok)
            self.assertEqual(pane.enters, 0)
            self.assertNotIn("C-u", pane.keys, "证明不了删的只是自己的字就不清框")
            self.assertTrue(pane.buf.startswith("SYNTHETIC_UNSENT_HUMAN_DRAFT: "))
            self.assertTrue(r.say_unclear)
            self.assertTrue(any("不明" in m for m in r.logs))

    def test_narrow_window_with_her_text_mixed_in_neither_enters_nor_clears(self):
        """审计钉的那条: 窄窗看不全 + 框里混着对方的字 → 不按、不清、报不明."""
        class NarrowMixed(FakePane):
            def tmux(self, *args, **kwargs):
                if args[0] == "send-keys" and "-l" in args:
                    self.buf = "对方还没打完的一句话" * 30 + self.buf      # 长到折出好几行, 屏幕上只露最后几行
                return super().tmux(*args, **kwargs)
        pane = NarrowMixed()
        ok, r = self.say(pane, SHORT)
        self.assertFalse(ok)
        self.assertEqual(pane.enters, 0)
        self.assertNotIn("C-u", pane.keys)
        self.assertTrue(pane.buf.startswith("对方还没打完的一句话"))
        self.assertTrue(r.say_unclear)
        with mock.patch.object(core, "tmux", pane.tmux):
            ok2, why = core.clear_draft("fake", SHORT)
        self.assertFalse(ok2)
        self.assertIn("不明", why)
        self.assertNotIn("C-u", pane.keys)

    def test_prefix_then_blank_rows_then_short_note_is_unclear(self):
        """审计复验的屏形: 4 行视口里 "对方手写的前缀 + 6 个空行 + 短指路话", 去空白后看得见的只剩短话 —— 不按、不清、报不明."""
        class Race(PhysicalRows):
            def tmux(self, *args, **kwargs):
                if args[0] == "send-keys" and "-l" in args:
                    self.buf = "SYNTHETIC_UNSENT_HUMAN_DRAFT\n" + "\n" * 6 + self.buf
                return super().tmux(*args, **kwargs)
        pane = Race()
        ok, r = self.say(pane, SHORT)
        self.assertFalse(ok)
        self.assertEqual(pane.enters, 0)
        self.assertNotIn("C-u", pane.keys)
        self.assertTrue(pane.buf.startswith("SYNTHETIC_UNSENT_HUMAN_DRAFT"))
        self.assertTrue(r.say_unclear)
        with mock.patch.object(core, "tmux", pane.tmux):
            ok2, why = core.clear_draft("fake", SHORT)
        self.assertFalse(ok2)
        self.assertIn("不明", why)

    def test_physical_rows_plain_short_note_positive(self):
        pane = PhysicalRows()
        ok, _ = self.say(pane, SHORT)
        self.assertTrue(ok)
        self.assertEqual(pane.enters, 1)

    def test_prefix_rows_scrolled_out_with_full_note_rows_visible_is_unclear(self):
        """前缀整行滚出视口、看得见的满屏都是纸条: 纸条最多 3 行, 4 行视口里一定多出一行, 不算."""
        note = "n" * 200                                   # 3 行(78 宽)
        class Race(PhysicalRows):
            def tmux(self, *args, **kwargs):
                if args[0] == "send-keys" and "-l" in args:
                    self.buf = "P" * 78 * 3 + self.buf
                return super().tmux(*args, **kwargs)
        pane = Race()
        ok, _ = self.say(pane, note)
        self.assertFalse(ok)
        self.assertEqual(pane.enters, 0)

    def test_newline_note_goes_to_file(self):
        pane = PhysicalRows()
        ok, _ = self.say(pane, "line one\n\nline three")
        self.assertTrue(ok)
        self.assertNotIn("\n", pane.buf)
        self.assertIn("全文在", pane.buf)

    def test_visible_tail_equal_to_note_is_not_taken_as_whole_box(self):
        """看得见的尾巴正好等于打的字, 也不能当整框: 打的字长到折行露不全时一律不直打(走文件+指路)."""
        long_line = "x" * 400
        self.assertGreater(core.box_lines(long_line, 80), core.SAY_SAFE_LINES)
        self.assertFalse(core.box_shows_whole([long_line[i:i + 78] for i in range(0, 400, 78)][-4:], long_line, 80))

    def test_window_too_narrow_even_for_pointer_reports_unclear(self):
        class Tiny(FakePane):
            def tmux(self, *args, **kwargs):
                if args[0] == "display-message":
                    return types.SimpleNamespace(stdout="20\n")
                return super().tmux(*args, **kwargs)
        pane = Tiny()
        ok, r = self.say(pane, NOTE)
        self.assertFalse(ok)
        self.assertEqual(pane.keys, [])
        self.assertTrue(r.say_unclear)


def fake_engine(directory, info, path):
    cfg = config.load(directory)
    return types.SimpleNamespace(auditor=None, books=None, cyc=info, cfg=cfg, sid="synthetic", path=str(path),
                                 args=types.SimpleNamespace(cwd=directory), log=lambda *_: None, started=0.0, pane=None,
                                 outbox=vb_audit.Outbox(None), vols=types.SimpleNamespace(meta=None), say=lambda *_: False)


class R2Cycle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.now = [1000.0]
        self.cycle = vb_cycle.Cycle(os.path.join(self.d, "cycle.json"), now=lambda: self.now[0])
        self.session = Path(self.d) / "session.jsonl"
        self.session.write_text('{"type":"user","uuid":"u1","timestamp":"2026-01-01T00:00:00Z","message":{"role":"user","content":"first synthetic task"}}\n')
        self.todo = Path(self.d) / "todo.md"
        self.todo.write_text("- one item\n")

    def tearDown(self):
        self.tmp.cleanup()

    def audited_once(self):
        self.cycle.begin()
        self.cycle.mark("todo_done_at")
        self.cycle.mark("audit_back_at")
        self.cycle.cover(vb_cycle.covered_now(str(self.session), [str(self.todo)]))
        self.now[0] += 10
        return self.cycle.begin()

    def run_begin(self, info):
        obj = fake_engine(self.d, info, self.session)
        obj.cycle = self.cycle
        with mock.patch.object(vb_audit, "books_for", wraps=vb_audit.books_for) as setup:
            engine.Engine.audit_begin(obj)
        return setup.called, obj

    def test_no_change_reuses_previous_audit(self):
        info = self.audited_once()
        self.assertTrue(vb_cycle.inherited(info))
        self.assertEqual(vb_cycle.coverage_gap(info, str(self.session)), "")
        called, _ = self.run_begin(info)
        self.assertFalse(called)

    def test_new_human_line_invalidates(self):
        info = self.audited_once()
        with self.session.open("a") as f:
            f.write('{"type":"user","uuid":"u2","timestamp":"2026-01-01T00:05:00Z","message":{"role":"user","content":"NEW_SYNTHETIC_TASK"}}\n')
        called, obj = self.run_begin(info)
        self.assertTrue(called)
        self.assertTrue(obj.cyc.get("stale"))
        self.assertFalse(vb_cycle.inherited(obj.cyc))
        self.assertIsNone(self.cycle.peek()["audit_back_at"], "上回的记号作废, 这回重新记")
        self.assertIn("上回的不作数", vb_cycle.retry_line(obj.cyc, who="对方"))

    def test_program_note_is_not_new_work(self):
        info = self.audited_once()
        with self.session.open("a") as f:
            f.write('{"type":"user","uuid":"n1","timestamp":"2026-01-01T00:06:00Z","message":{"role":"user","content":"【呼吸·开始】synthetic"}}\n')
            f.write('{"type":"assistant","uuid":"a1","message":{"role":"assistant","content":"ok"}}\n')
        called, _ = self.run_begin(info)
        self.assertFalse(called)

    def test_book_change_invalidates(self):
        info = self.audited_once()
        self.todo.write_text("- one item\n- a second synthetic item\n")
        self.assertIn("待办本", vb_cycle.coverage_gap(info, str(self.session)))
        called, _ = self.run_begin(info)
        self.assertTrue(called)

    def worker_then_mark(self, extra, sealed=True):
        """兵起兵时封上界(读到 u1), 收工; extra=True 时 u2 在兵收工以后、引擎下一拍 mark_cycle 之前进来."""
        self.cycle.begin()
        self.cycle.mark("todo_done_at")
        bound = {"human": vb_cycle.human_bound(str(self.session))} if sealed else None
        if bound is not None:
            bound["books"] = vb_cycle.books_state([str(self.todo)])
        worker = types.SimpleNamespace(finished=True, result={"ok": True}, bound=bound)
        if extra:
            with self.session.open("a") as f:
                f.write('{"type":"user","uuid":"u2","timestamp":"2026-01-01T00:05:00Z","message":{"role":"user","content":"NEW_UNAUDITED_SYNTHETIC_REQUEST"}}\n')
        obj = types.SimpleNamespace(cycle=self.cycle, auditor=worker, books={"todo": str(self.todo)}, path=str(self.session),
                                    sid="synthetic", started=900.0)
        with mock.patch.object(vb_audit, "reported_at", return_value=None):
            engine.Engine.mark_cycle(obj)
        self.now[0] += 10
        return self.cycle.begin()

    def test_u2_after_worker_exit_is_not_certified(self):
        info = self.worker_then_mark(True)
        self.assertEqual(info["covered"]["human"][0], "u1")
        self.assertIn("新的话", vb_cycle.coverage_gap(info, str(self.session)))
        called, _ = self.run_begin(info)
        self.assertTrue(called, "重试要把 u2 也核进去")

    def test_worker_exit_without_new_source_positive(self):
        info = self.worker_then_mark(False)
        self.assertEqual(vb_cycle.coverage_gap(info, str(self.session)), "")
        called, _ = self.run_begin(info)
        self.assertFalse(called)

    def test_worker_without_sealed_bound_certifies_nothing(self):
        info = self.worker_then_mark(False, sealed=False)
        self.assertIsNone(info["covered"])
        called, _ = self.run_begin(info)
        self.assertTrue(called)

    def test_auditor_seals_bound_before_spawn_and_books_on_finish(self):
        books = {"todo": str(self.todo), "done": None, "gap": None, "auto": False, "exists": True}
        a = vb_audit.Auditor(sid="sidR2", cfg=config.load(self.d), cwd=self.d, session_file=str(self.session), books=books,
                             started_at=0.0, ready_at=0.0, say=None, now=lambda: self.now[0], since_iso=None, name="n")
        seen = {}
        def fake_spawn():
            seen["at_spawn"] = dict(a.bound)
            with self.session.open("a") as f:            # 兵跑的时候来的新话
                f.write('{"type":"user","uuid":"u3","timestamp":"2026-01-01T00:09:00Z","message":{"role":"user","content":"LATE"}}\n')
            a.proc = types.SimpleNamespace(poll=lambda: 0)
        with mock.patch.object(a, "_spawn", fake_spawn), mock.patch.object(vb_audit, "push_human", lambda *x, **k: None):
            a._start("test")
        self.assertEqual(seen["at_spawn"]["human"][0], "u1")
        a.finish_ok("核账兵交回｜补 0 处｜挪完结 0 条｜拿不准 0 条")
        self.assertEqual(a.bound["human"][0], "u1", "上界是起兵时封的, 不是收工时的尾巴")
        self.assertIn(os.path.realpath(str(self.todo)), a.bound["books"])

    def test_marks_without_coverage_do_not_skip(self):
        self.cycle.begin()
        self.cycle.mark("todo_done_at")
        self.cycle.mark("audit_back_at")
        self.now[0] += 10
        info = self.cycle.begin()
        called, _ = self.run_begin(info)
        self.assertTrue(called)

    def test_pure_inherited_still_needs_both_marks(self):
        self.assertTrue(vb_cycle.inherited({"n": 2, "todo_done_at": 1000, "audit_back_at": 1001}))
        self.assertFalse(vb_cycle.inherited({"n": 2, "todo_done_at": 1000}))


class R3GapLock(unittest.TestCase):
    def test_shared_gap_shares_lock(self):
        with tempfile.TemporaryDirectory() as d:
            a = {"todo": d + "/a-todo", "done": d + "/a-done", "gap": d + "/shared-gap.md"}
            b = {"todo": a["gap"], "done": d + "/b-done", "gap": d + "/b-gap"}
            for p in set(a.values()) | set(b.values()):
                Path(p).write_text("synthetic\n")
            self.assertIn(os.path.realpath(a["gap"]), vb_audit.lock_targets(a))
            fa, ea = vb_audit.try_lock(a)
            self.assertIsNone(ea)
            fb = None
            try:
                fb, eb = vb_audit.try_lock(b)
                self.assertEqual(eb, "busy")
            finally:
                vb_audit.unlock(fa)
                vb_audit.unlock(fb)

    def test_separate_resources_still_parallel(self):
        with tempfile.TemporaryDirectory() as d:
            a = {"todo": d + "/a-todo", "done": d + "/a-done", "gap": d + "/a-gap"}
            b = {"todo": d + "/b-todo", "done": d + "/b-done", "gap": d + "/b-gap"}
            fa, ea = vb_audit.try_lock(a)
            fb, eb = vb_audit.try_lock(b)
            try:
                self.assertIsNone(ea)
                self.assertIsNone(eb)
            finally:
                vb_audit.unlock(fa)
                vb_audit.unlock(fb)

    def test_prompt_lists_gap_as_writable_only_when_present(self):
        tpl = Path(ROOT, "words", "audit_prompt.md").read_text(encoding="utf-8")
        kw = dict(todo="/b/t.md", done="/b/d.md", session_file="/s", workdir="/w", since_iso=None, name="n", auto=False)
        with_gap = vb_audit.build_prompt(tpl, gap="/b/gap.md", **kw)
        first = with_gap.splitlines()[0]
        self.assertIn("只许改 /b/t.md 和 /b/d.md 这两本", first)
        self.assertIn("/b/gap.md", first)
        self.assertIn("不碰这两本和那个漏记文件之外", with_gap)
        no_gap = vb_audit.build_prompt(tpl, gap=None, **kw)
        self.assertNotIn("漏记文件 ", no_gap.splitlines()[0])
        self.assertIn("不碰这两本之外", no_gap)
        for p in (with_gap, no_gap):
            self.assertNotIn("{", p.replace("{}", ""))


if __name__ == "__main__":
    unittest.main()
