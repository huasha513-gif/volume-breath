#!/usr/bin/env python3
"""0.2.19: 放行前先说一声 / 回来按原编号报 / 撞线接回后核账兵纸条换口径 / 漏记单独一张 / 撞墙巡查(不靠钩子)."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import vb_notes as N  # noqa: E402

SAY_FIRST = "你没回，我先接线，十几秒回来"


class Notes0219(unittest.TestCase):
    def test_release_notes_say_first(self):
        lim = N.load_limits()
        r2 = N.render("reach2", None, mins=30, memo="写好了", ready="breath ready")
        fb = N.render("fallback", None, tokens=1, ready="breath ready")
        for k, t in (("reach2", r2), ("fallback", fb)):
            self.assertIn(SAY_FIRST, t, k)
            self.assertLess(t.index(SAY_FIRST), t.index("breath ready"), k)   # 先说, 再跑放行
            self.assertEqual(N.problems(k, t, lim), [], k)

    def test_done_reports_by_original_numbers(self):
        t = N.render("done", None, vol=3, chars=1000, head_text="h", active="2 卷", archived="", old="一字没动", gap="")
        self.assertIn("按那张单子原编号再说一遍", t)
        self.assertIn("不换说法不合并", t)
        self.assertEqual(N.problems("done", t, N.load_limits()), [])

    def test_forced_audit_notes_do_not_ask_consent(self):
        for k, kw in (("audit_back_forced", dict(summary="s", path="/p")), ("audit_fail_forced", dict(why="x", path="/p"))):
            t = N.render(k, None, **kw)
            self.assertIn("没跟对方对过待办", t, k)
            self.assertIn("有没有要补的", t, k)
            self.assertNotIn("同意吗", t, k)
            self.assertIn("不用跑放行", t, k)
            self.assertNotIn("{", t, k)

    def test_forced_back_mentions_list_after_audit(self):
        t = N.render("forced_back", None)
        self.assertIn("这回没跟对方对过待办", t)
        self.assertEqual(N.problems("forced_back", t, N.load_limits()), [])


class AuditorForced(unittest.TestCase):
    def test_finish_picks_forced_kind(self):
        import vb_audit
        a = vb_audit.Auditor.__new__(vb_audit.Auditor)
        got = []
        a.note = lambda kind, **kw: got.append(kind)
        a._release_lock = lambda: None
        a.bound, a.fell_back, a.au = None, False, {"result": "/r", "wd": "/w"}
        a.forced = None
        a.finish_ok("x")
        a.forced = "撞墙"
        a.finish_ok("x")
        a.finish_fail("y")
        self.assertEqual(got, ["audit_back", "audit_back_forced", "audit_fail_forced"])


class WallWatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"VOLUME_BREATH_HOME": self.tmp})
        self.env.start()
        import engine
        self.E = engine
        self.sess = os.path.join(self.tmp, "s.jsonl")
        open(self.sess, "w").close()

    def tearDown(self):
        self.env.stop()

    def test_spawns_once_for_walled_idle_pane(self):
        E = self.E
        E.mark_seen("sid-a", self.sess, "/c", "%5")
        spawned = []
        n = E.wallwatch(spawn=lambda *a: spawned.append(a), wall=lambda p, path: True, log=lambda *_: None)
        self.assertEqual(n, 1)
        self.assertEqual(spawned[0][0], "sid-a")
        self.assertEqual(spawned[0][3], "%5")
        # 半小时内不再起
        n2 = E.wallwatch(spawn=lambda *a: spawned.append(a), wall=lambda p, path: True, log=lambda *_: None)
        self.assertEqual(n2, 0)

    def test_no_wall_no_spawn_and_busy_skipped(self):
        E = self.E
        E.mark_seen("sid-b", self.sess, "/c", "%6")
        self.assertEqual(E.wallwatch(spawn=lambda *a: 1 / 0, wall=lambda p, path: False, log=lambda *_: None), 0)
        E.write_state("sid-b", phase="writing", pid=os.getpid())
        self.assertEqual(E.wallwatch(spawn=lambda *a: 1 / 0, wall=lambda p, path: True, log=lambda *_: None), 0)

    def test_pane_reused_by_newer_session_only_newest_counts(self):
        E = self.E
        E.mark_seen("old", self.sess, "/c", "%7", now=time.time() - 100)
        E.mark_seen("new", self.sess, "/c", "%7")
        spawned = []
        E.wallwatch(spawn=lambda *a: spawned.append(a[0]), wall=lambda p, path: True, log=lambda *_: None)
        self.assertEqual(spawned, ["new"])

    def test_screen_detector_needs_exact_line(self):
        self.assertTrue(self.E.screen_shows_wall("x\n  ⎿  Context limit reached · /compact or /clear to continue\n"))
        self.assertFalse(self.E.screen_shows_wall("我们聊到 Context limit reached 这句\n"))


if __name__ == "__main__":
    unittest.main()


class ReachAgain(unittest.TestCase):
    def _eng(self, t2, ta, spoke=False):
        import engine
        e = engine.Engine.__new__(engine.Engine)
        e._reach2_at, e.sid, e.started, e.fork_ready = t2, "s", 0.0, True
        e.auditor = type("A", (), {"finished": True, "finished_at": ta})()
        e.hw = type("H", (), {"spoke_since": lambda self, b: spoke})()
        e.tool_cmd = lambda sub: "breath " + sub
        put = []
        e.outbox = type("O", (), {"put": lambda self, t, **kw: put.append(t)})()
        e.log = lambda *_: None
        return e, put

    def test_resends_reach2_once_when_audit_came_later(self):
        e, put = self._eng(t2=100.0, ta=200.0)
        with mock.patch("vb_audit.reported_at", return_value=50.0):
            e.reach_again_after_audit(now=230.0)      # 交回后还不到 60 秒
            self.assertEqual(put, [])
            e.reach_again_after_audit(now=270.0)
            e.reach_again_after_audit(now=400.0)      # 只一回
        self.assertEqual(len(put), 1)
        self.assertIn(SAY_FIRST, put[0]())

    def test_no_resend_if_audit_before_reach2_or_she_spoke(self):
        e, put = self._eng(t2=300.0, ta=200.0)
        e.reach_again_after_audit(now=500.0)
        e2, put2 = self._eng(t2=100.0, ta=200.0, spoke=True)
        e2.reach_again_after_audit(now=500.0)
        self.assertEqual(put + put2, [])
