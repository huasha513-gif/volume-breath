#!/usr/bin/env python3
"""0.2.47: 等窗说完有硬顶; 待办卡由程序发一次; 回过话时兜底纸条照实写. 全用桩, 不碰真终端."""
import os
import sys
import tempfile
import time
import unittest

HOME = tempfile.mkdtemp(prefix="vb_t_wait_")
os.environ["VOLUME_BREATH_HOME"] = HOME
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import engine  # noqa: E402
import vb_notes  # noqa: E402


class _Box:
    def __init__(self):
        self.got = []

    def put(self, text, **kw):
        self.got.append(text)

    def pending(self):
        return False

    def flush(self):
        pass


def make(**cfg):
    e = engine.Engine.__new__(engine.Engine)
    e.cfg = {"trigger_tokens": 880000, "grace_s": 0, "graft_wait_max_s": 3600, **cfg}
    e.path, e.sid, e.pane, e.dir, e.logs, e.outbox = "x", "s" * 8, "p", HOME, [], _Box()
    e.log, e.detour = e.logs.append, lambda *a, **k: None
    e.audit_hold, e.window_compacted, e.pane_alive = (lambda: False), (lambda: False), (lambda: True)
    e.graft_text, e.gap_note = (lambda *a, **k: "要接了"), (lambda *a: "")
    e.done = []
    e.graft = lambda: e.done.append(True)
    e.settled = lambda: False                     # 会话文件一直在长: 老规矩永远接不上
    return e


class Cap(unittest.TestCase):
    def setUp(self):
        self.saved = engine.idle_clean, engine.last_usage, engine.time.sleep
        engine.idle_clean = lambda pane: (True, {})
        engine.time.sleep = lambda s: None

    def tearDown(self):
        engine.idle_clean, engine.last_usage, engine.time.sleep = self.saved

    def test_hard_usage_stops_and_grafts(self):
        engine.last_usage = lambda p: 942000
        e = make()
        e.wait_and_graft()
        self.assertEqual(e.done, [True])
        self.assertTrue(any("停一下" in t for t in e.outbox.got))

    def test_wait_time_cap(self):
        engine.last_usage = lambda p: 100
        e = make(graft_wait_max_s=0.001)
        e.wait_and_graft()
        self.assertEqual(e.done, [True])


class Card(unittest.TestCase):
    def test_sent_once_and_note_tells_window(self):
        out = os.path.join(HOME, "card.log")
        e = make(todo_card_cmd=["sh", "-c", 'cat "$0" >> ' + out, "{file}"])
        real = engine.subprocess.run

        def run(argv, **kw):
            if "todo-view" in argv:
                return engine.subprocess.CompletedProcess(argv, 0, "| 编号 | 事件 |\n| T-0001 | 甲 |\n", "")
            return real(argv, **kw)
        engine.subprocess.run = run
        try:
            e.send_todo_card()
            e.send_todo_card()
        finally:
            engine.subprocess.run = real
        with open(out, encoding="utf-8") as f:
            self.assertEqual(f.read().count("T-0001"), 1)
        vb_notes.CARD = True
        try:
            self.assertIn("不用整张贴", vb_notes.render("start_audit", None))
        finally:
            vb_notes.CARD = False
        self.assertNotIn("不用整张贴", vb_notes.render("start_audit", None))

    def test_new_notes_one_line(self):
        for kind in ("graft_stop", "fallback_replied"):
            t = vb_notes.render(kind, None, tokens=900116, mins=5, ready="breath ready --session 0123456789")
            self.assertNotIn("\n", t)


if __name__ == "__main__":
    unittest.main()
