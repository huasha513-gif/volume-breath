#!/usr/bin/env python3
"""兜底网(窗忘了报"整理好了")的流程规矩: 纯函数, 不碰文件/终端/模型。跑法: python3 tests/test_todo_net.py"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import vb_flow as F  # noqa: E402
import vb_notes as N  # noqa: E402

T0 = 1_000_000.0
Q = 300.0
R = T0 + 300          # 回忆写好的时刻


def step(**kw):
    base = dict(started_at=T0, ready_at=R, todo_done_at=None, now=R, audit_on=True, reminded_at=None, spawned=False,
                quiet_s=Q, book_mtime=None, last_talk_at=None, busy=False)
    base.update(kw)
    return F.todo_net_step(**base)


class Net(unittest.TestCase):
    def test_nothing_before_volume_is_ready(self):
        self.assertIsNone(step(ready_at=None, now=T0 + 5000))

    def test_not_remind_right_at_ready(self):
        self.assertIsNone(step(now=R + 1))
        self.assertIsNone(step(now=R + Q - 1))

    def test_remind_after_quiet_since_ready(self):
        self.assertEqual(step(now=R + Q), "remind")

    def test_book_edited_resets_clock(self):
        self.assertIsNone(step(book_mtime=R + 200, now=R + Q))
        self.assertIsNone(step(book_mtime=R + 200, now=R + 200 + Q - 1))
        self.assertEqual(step(book_mtime=R + 200, now=R + 200 + Q), "remind")

    def test_old_book_mtime_before_ready_does_not_matter(self):
        self.assertEqual(step(book_mtime=T0 - 99999, now=R + Q), "remind")

    def test_window_or_her_talking_resets_clock(self):
        self.assertIsNone(step(last_talk_at=R + 250, now=R + Q))
        self.assertEqual(step(last_talk_at=R + 250, now=R + 250 + Q), "remind")

    def test_busy_window_never_acts(self):
        self.assertIsNone(step(busy=True, now=R + 99999))
        self.assertIsNone(step(busy=True, reminded_at=R + Q, now=R + 99999))

    def test_remind_only_once_then_quiet_again(self):
        self.assertIsNone(step(reminded_at=R + Q, now=R + Q + Q - 1))

    def test_spawn_after_quiet_again_since_reminder(self):
        self.assertEqual(step(reminded_at=R + Q, now=R + Q + Q), "spawn")

    def test_window_talking_after_reminder_resets_again(self):
        self.assertIsNone(step(reminded_at=R + Q, last_talk_at=R + Q + 100, now=R + Q + Q))
        self.assertEqual(step(reminded_at=R + Q, last_talk_at=R + Q + 100, now=R + Q + 100 + Q), "spawn")

    def test_book_edited_after_reminder_resets_again(self):
        self.assertIsNone(step(reminded_at=R + Q, book_mtime=R + Q + 200, now=R + Q + Q + 100))

    def test_spawn_when_reminder_never_got_through(self):
        # 提醒一直没递进去(调用方没记 reminded_at): 照"没提醒过"走, 仍是先 remind(调用方试满放过后自己记 reminded_at)
        self.assertEqual(step(reminded_at=None, now=R + 99999), "remind")

    def test_spawn_only_once(self):
        self.assertIsNone(step(reminded_at=R + Q, now=T0 + 99999, spawned=True))

    def test_reported_by_window_means_no_action(self):
        self.assertIsNone(step(todo_done_at=R + 100, now=R + 99999))
        self.assertIsNone(step(todo_done_at=R + 100, reminded_at=R + Q, now=R + 99999))

    def test_stale_signal_from_last_breath_does_not_count(self):
        self.assertEqual(step(todo_done_at=T0 - 3600, now=R + Q), "remind")
        self.assertEqual(step(todo_done_at=T0 - 3600, reminded_at=R + Q, now=R + 2 * Q), "spawn")

    def test_window_without_audit_is_left_alone(self):
        self.assertIsNone(step(audit_on=False, now=R + 99999))
        self.assertIsNone(step(audit_on=False, reminded_at=R + Q, now=R + 99999))

    def test_quiet_is_configurable(self):
        self.assertEqual(step(now=R + 60, quiet_s=60), "remind")
        self.assertIsNone(step(now=R + 60, quiet_s=120))

    def test_full_walk_remind_then_spawn_then_clock_starts(self):
        """一整程(窗/人/本子都不动): 每 30 秒问一回, 递一次提醒、再安静一段起一次兵, 之后不再动; 找人的钟从起兵那刻算。"""
        acts, reminded, spawned, done_at = [], None, False, None
        for k in range(0, 200):
            now = R + k * 30
            a = F.todo_net_step(started_at=T0, ready_at=R, todo_done_at=done_at, now=now, audit_on=True,
                                reminded_at=reminded, spawned=spawned, quiet_s=Q)
            if a == "remind":
                reminded = now
            elif a == "spawn":
                spawned, done_at = True, now
            if a:
                acts.append((a, now - R))
        self.assertEqual([a for a, _ in acts], ["remind", "spawn"])
        self.assertEqual(acts[0][1], Q)
        self.assertEqual(acts[1][1], 2 * Q)
        self.assertEqual(F.reach_clock("todo_done", started_at=T0, ready_at=R, todo_done_at=done_at), R + 2 * Q)

    def test_walk_with_activity_in_the_middle_restarts_the_count(self):
        """窗在中途改了本子、又说了话: 钟重新数, 要等最后一次动静后再安静满才提醒。"""
        reminded, first = None, None
        for k in range(0, 200):
            now = R + k * 30
            book = R + 100 if now >= R + 100 else None
            talk = R + 240 if now >= R + 240 else None
            a = step(now=now, book_mtime=book, last_talk_at=talk, reminded_at=reminded)
            if a == "remind":
                reminded, first = now, now - R
        self.assertEqual(first, 240 + Q)

    def test_window_reports_late_after_spawn_no_second_spawn(self):
        self.assertIsNone(step(todo_done_at=R + 1200, reminded_at=R + Q, spawned=True, now=R + 1300))


class Notes(unittest.TestCase):
    def test_the_two_notes_exist_and_keep_one_line(self):
        for k in ("todo_remind", "todo_spawned"):
            t = N.render(k)
            self.assertEqual(N.problems(k, t, N.load_limits()), [], k)
            self.assertTrue(t.startswith("【系统"), k)
            self.assertNotIn("{", t, k)


if __name__ == "__main__":
    unittest.main(verbosity=1)
