#!/usr/bin/env python3
"""同一目录多个会话各记各的账: 可选的本子名(book_key / VOLUME_BREATH_BOOK_KEY)和写入锁. 假兵、假时钟, 不碰真 claude、不碰真账本.
运行: python3 tests/test_books_key.py"""
import os
import subprocess
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import config  # noqa: E402
import doctor  # noqa: E402
import vb_audit as A  # noqa: E402
import test_audit as TA  # noqa: E402


class KeyBase(TA.Base):
    def setUp(self):
        os.environ.pop("VOLUME_BREATH_BOOK_KEY", None)
        super().setUp()
        self.addCleanup(os.environ.pop, "VOLUME_BREATH_BOOK_KEY", None)

    def auto_books(self, cfg):
        b = A.books_for(cfg, self.cwd)
        A.ensure_auto_books(self.cwd, cfg)
        return b

    def auditor_on(self, cfg, books, sid, **kw):
        if kw.pop("direct", True):
            A.mark_reported(sid, now=self.t[0])
        a = A.Auditor(sid=sid, cfg=cfg, cwd=self.cwd, session_file=self.session, books=books, started_at=self.t[0] - 10,
                      ready_at=self.t[0], say=None, now=lambda: self.t[0],
                      since_iso="2026-11-27T08:00:00+13:00", name=sid, **kw)
        return a


class KeyPaths(KeyBase):
    def test_default_unchanged_by_directory(self):
        self.assertIsNone(A.book_key(self.cfg()))
        self.assertEqual(A.auto_dir(self.cwd), os.path.join(config.data_dir(), "books", A.project_key(self.cwd)))
        self.assertEqual(A.auto_dir(self.cwd, self.cfg()), A.auto_dir(self.cwd))
        self.assertIsNone(config.DEFAULTS["book_key"])

    def test_config_key_used(self):
        c = self.cfg(book_key="agentA")
        self.assertEqual(A.auto_dir(self.cwd, c), os.path.join(config.data_dir(), "books", "agentA"))
        b = A.books_for(c, self.cwd)
        self.assertTrue(b["auto"])
        self.assertEqual(b["todo"], os.path.join(config.data_dir(), "books", "agentA", "待办.md"))

    def test_env_overrides_config_and_empty_env_falls_back(self):
        c = self.cfg(book_key="agentA")
        os.environ["VOLUME_BREATH_BOOK_KEY"] = "agentB"
        self.assertEqual(os.path.basename(A.auto_dir(self.cwd, c)), "agentB")
        os.environ["VOLUME_BREATH_BOOK_KEY"] = ""
        self.assertEqual(os.path.basename(A.auto_dir(self.cwd, c)), "agentA")
        os.environ["VOLUME_BREATH_BOOK_KEY"] = "  "
        self.assertEqual(os.path.basename(A.auto_dir(self.cwd, c)), "agentA")

    def test_env_key_without_config_key(self):
        os.environ["VOLUME_BREATH_BOOK_KEY"] = "只有环境变量"
        self.assertIn("只有环境变量", A.auto_dir(self.cwd, self.cfg()))

    def test_key_cannot_escape_the_books_dir_and_odd_keys_do_not_collide(self):
        books = os.path.join(config.data_dir(), "books")
        seen = set()
        for k in ("../evil", "/etc/x", "a/b", "a_b", "..", "...", "a b", "x\ny"):
            d = A.auto_dir(self.cwd, self.cfg(book_key=k))
            self.assertEqual(os.path.dirname(d), books, k)
            self.assertNotIn(os.path.basename(d), (".", "..", ""))
            seen.add(os.path.basename(d))
        self.assertEqual(len(seen), 8)

    def test_second_run_after_engine_fills_config_still_auto(self):
        c = self.cfg(book_key="agentA")
        b = A.books_for(c, self.cwd)
        c2 = self.cfg(book_key="agentA", todo_book=b["todo"], todo_done=b["done"])
        self.assertTrue(A.books_for(c2, self.cwd)["auto"])

    def test_configured_own_books_win_over_key(self):
        b = self.own_books()
        got = A.books_for(self.cfg(book_key="agentA", todo_book=b["todo"], todo_done=b["done"]), self.cwd)
        self.assertEqual((got["todo"], got["auto"]), (b["todo"], False))

    def test_same_dir_two_keys_two_pairs_and_ensure_makes_only_that_pair(self):
        ca, cb = self.cfg(book_key="A"), self.cfg()
        ba = self.auto_books(ca)
        self.assertTrue(os.path.isfile(ba["todo"]) and os.path.isfile(ba["done"]))
        self.assertFalse(os.path.exists(A.auto_dir(self.cwd)))
        bb = self.auto_books(cb)
        self.assertNotEqual(ba["todo"], bb["todo"])
        with open(ba["todo"], "a", encoding="utf-8") as f:
            f.write("- 只记在 A 本\n")
        self.assertNotIn("只记在 A", open(bb["todo"], encoding="utf-8").read())

    def test_permission_args_follow_the_key_path(self):
        b = self.auto_books(self.cfg(book_key="agentA"))
        args = A.audit_permission_args(self.session, b, os.path.join(self.tmp, "wd"))
        allow = [x for x in args if x.startswith(("Read(", "Edit("))]
        self.assertIn("Edit(/" + os.path.realpath(b["todo"]) + ")", allow)
        self.assertIn("Edit(/" + os.path.realpath(b["done"]) + ")", allow)
        self.assertFalse([x for x in allow if A.project_key(self.cwd) in x])

    def test_doctor_shows_where_the_books_go(self):
        os.environ["VOLUME_BREATH_BOOK_KEY"] = "agentA"
        txt = doctor.render(doctor.check(self.cwd))
        self.assertIn(os.path.join("books", "agentA"), txt)
        self.assertIn("VOLUME_BREATH_BOOK_KEY", txt)

    def test_todo_auto_note_names_the_key_path(self):
        c = self.cfg(book_key="agentA")
        b = A.books_for(c, self.cwd)
        a = self.auditor_on(c, b, "s")
        t = a.note("todo_auto", todo=b["todo"], done=b["done"])
        self.assertIn(os.path.join("books", "agentA"), t)


class Lock(KeyBase):
    def test_lock_files_sit_beside_the_real_books(self):
        b = self.auto_books(self.cfg())
        fds, err = A.try_lock(b)
        self.assertIsNotNone(fds, err)
        want = sorted(A.lock_path(t) for t in A.lock_targets(b))
        self.assertEqual(len(want), 2)
        for t, w in zip(A.lock_targets(b), want):
            self.assertEqual(os.path.dirname(w), os.path.dirname(os.path.realpath(t)))
            self.assertTrue(os.path.isfile(w))
        A.unlock(fds)

    def test_two_data_dirs_on_the_same_books_share_one_lock(self):
        b = self.auto_books(self.cfg())
        fds, err = A.try_lock(b)
        self.assertIsNotNone(fds, err)
        other = os.path.join(self.tmp, "other_home")
        os.makedirs(other, exist_ok=True)
        old = os.environ.get("VOLUME_BREATH_HOME")
        os.environ["VOLUME_BREATH_HOME"] = other
        try:
            fds2, err2 = A.try_lock({"todo": b["todo"], "done": b["done"]})
            self.assertIsNone(fds2)
            self.assertEqual(err2, "busy")
        finally:
            if old is None:
                os.environ.pop("VOLUME_BREATH_HOME", None)
            else:
                os.environ["VOLUME_BREATH_HOME"] = old
            A.unlock(fds)

    def test_lock_name_follows_realpath(self):
        b = self.auto_books(self.cfg())
        link = os.path.join(self.tmp, "alias_todo.md")
        os.symlink(b["todo"], link)
        self.assertEqual(A.lock_path(link), A.lock_path(b["todo"]))
        self.assertEqual(A.lock_targets({"todo": link, "done": b["done"]}), A.lock_targets(b))
        self.assertEqual(A.lock_targets({"todo": b["todo"], "done": b["todo"]}), [os.path.realpath(b["todo"])])
        self.assertEqual(A.lock_targets({"todo": b["todo"], "done": None}), [os.path.realpath(b["todo"])])

    def test_second_session_gives_way_then_runs_after_first_hands_back(self):
        c = self.cfg()
        b = self.auto_books(c)
        a1 = self.auditor_on(c, b, "s1")
        a2 = self.auditor_on(c, b, "s2")
        self.assertTrue(a1.tick())
        self.assertIsNotNone(a1.proc)
        self.assertTrue(a2.tick())               # 让路: 还在等(拦住接回), 没起兵
        self.assertIsNone(a2.proc)
        self.assertFalse(a2.spawned)
        for _ in range(3):
            a2.tick()
        self.assertEqual(sum("另一个会话的核账兵" in x for x in self._human("s2")), 1)   # 纸条只递一次
        self.run_to_end(a1)
        self.assertTrue(a1.result["ok"])
        self.run_to_end(a2)
        self.assertTrue(a2.result["ok"])
        self.assertEqual(open(b["todo"], encoding="utf-8").read().count("假兵补的一条"), 2)

    def _human(self, sid):
        p = os.path.join(config.data_dir(), "state", sid + ".human.txt")
        return open(p, encoding="utf-8").read().splitlines() if os.path.exists(p) else []

    def test_two_soldiers_never_overlap(self):
        c = self.cfg("SLOW")
        b = self.auto_books(c)
        a1, a2 = self.auditor_on(c, b, "s1"), self.auditor_on(c, b, "s2")
        a1.tick()
        a2.tick()
        self.assertIsNotNone(a1.proc)
        self.assertIsNone(a2.proc)
        a1.proc.kill()
        a1.proc.wait()
        self.run_to_end(a1)                         # 兵死了 → 失败交回 → 放锁
        self.assertFalse(a1.result["ok"])
        a2.tick()
        self.assertIsNotNone(a2.proc)
        a2.proc.kill()
        a2.proc.wait()
        self.run_to_end(a2)

    def test_lock_released_on_crash_empty_and_timeout(self):
        for flag in ("BOOM", "EMPTY"):
            c = self.cfg(flag)
            b = self.auto_books(c)
            a = self.auditor_on(c, b, "s_" + flag)
            self.run_to_end(a)
            self.assertFalse(a.result["ok"])
            fd, err = A.try_lock(b)
            self.assertIsNotNone(fd, f"{flag} 之后锁没放: {err}")
            A.unlock(fd)
        c = self.cfg("SLOW", audit_timeout=30)
        b = self.auto_books(c)
        a = self.auditor_on(c, b, "s_slow")
        a.tick()
        self.t[0] += 31
        for _ in range(100):
            a.tick()
            if a.finished:
                break
            self.t[0] += 20
            time.sleep(0.1)
        self.assertTrue(a.finished)
        self.assertFalse(a.result["ok"])
        fd, err = A.try_lock(b)
        self.assertIsNotNone(fd, err)
        A.unlock(fd)

    def test_different_keys_do_not_block_each_other(self):
        ca, cb = self.cfg("SLOW", book_key="A"), self.cfg("SLOW", book_key="B")
        ba, bb = self.auto_books(ca), self.auto_books(cb)
        a1, a2 = self.auditor_on(ca, ba, "s1"), self.auditor_on(cb, bb, "s2")
        a1.tick()
        a2.tick()
        self.assertIsNotNone(a1.proc)
        self.assertIsNotNone(a2.proc)
        for a in (a1, a2):
            a.proc.kill()
            a.proc.wait()
            self.run_to_end(a)

    def test_wait_for_lock_has_a_limit_and_does_not_block_breathing_forever(self):
        c = self.cfg(audit_timeout=60)
        b = self.auto_books(c)
        fd, _ = A.try_lock(b)
        a = self.auditor_on(c, b, "s2")
        self.assertTrue(a.tick())
        self.t[0] += 61
        self.assertFalse(a.tick() and not a.finished)
        self.assertTrue(a.finished)
        self.assertFalse(a.result["ok"])
        self.assertIsNone(a.proc)
        A.unlock(fd)

    def test_net_path_spawn_waits_for_lock_without_claiming_spawned(self):
        c = self.cfg(todo_net_min=5)
        b = self.auto_books(c)
        fd, _ = A.try_lock(b)
        said = []
        a = A.Auditor(sid="s2", cfg=c, cwd=self.cwd, session_file=self.session, books=b, started_at=self.t[0] - 10, ready_at=self.t[0],
                      say=lambda x: said.append(x) or True, busy=lambda: False, now=lambda: self.t[0],
                      since_iso="2026-11-27T08:00:00+13:00", name="s2")
        self.t[0] += 301
        a.tick()                                  # remind
        self.assertIsNotNone(a.reminded_at)
        self.t[0] += 301
        a.tick()                                  # spawn 被锁挡
        self.assertIsNone(a.proc)
        self.assertFalse(a.spawned)
        self.assertFalse([x for x in a.outbox if "替你起了核账" in x["text"]])
        A.unlock(fd)
        self.t[0] += 1
        a.tick()
        self.assertIsNotNone(a.proc)
        self.assertTrue(a.spawned)
        self.assertTrue([x for x in said + a.outbox if (x["text"] if isinstance(x, dict) else x).count("替你起了核账")])
        self.run_to_end(a)

    def test_process_death_releases_lock(self):
        b = self.auto_books(self.cfg())
        code = ("import sys,os; sys.path.insert(0, %r); import vb_audit as A; "
                "fd, err = A.try_lock({'todo': sys.argv[1], 'done': sys.argv[2]}); print('got' if fd is not None else err, flush=True); os._exit(0)") % os.path.join(ROOT, "lib")
        env = dict(os.environ)
        r = subprocess.run([sys.executable, "-c", code, b["todo"], b["done"]], capture_output=True, text=True, timeout=30, env=env)
        self.assertEqual(r.stdout.strip(), "got")
        fd, err = A.try_lock(b)
        self.assertIsNotNone(fd, err)
        A.unlock(fd)

    def test_unlockable_means_no_soldier_and_a_failed_note(self):
        c = self.cfg()
        b = self.auto_books(c)
        a = self.auditor_on(c, b, "s1")
        orig = A.try_lock
        A.try_lock = lambda books: (None, "error:PermissionError")
        try:
            a.tick()
        finally:
            A.try_lock = orig
        self.assertIsNone(a.proc)
        self.assertTrue(a.finished)
        self.assertFalse(a.result["ok"])
        self.assertIn("PermissionError", a.result["why"])
        self.assertTrue([x for x in self._human("s1") if "没跑成" in x or "没查" in x or "不查漏" in x], self._human("s1"))
        self.assertFalse(a.tick())

    def test_real_unlockable_dir_means_no_soldier(self):
        c = self.cfg()
        b = self.auto_books(c)
        os.makedirs(A.lock_path(b["todo"]), exist_ok=True)   # 锁文件的位置被一个同名目录占着: 开锁文件必失败
        a = self.auditor_on(c, b, "s1")
        a.tick()
        self.assertIsNone(a.proc)
        self.assertTrue(a.finished)
        self.assertFalse(a.result["ok"])

    def test_worker_holds_the_lock_fds(self):
        c = self.cfg("SLOW")
        b = self.auto_books(c)
        a1 = self.auditor_on(c, b, "s1")
        a1.tick()
        fdpath = "/proc/%d/fd" % a1.proc.pid
        held = []
        for f in os.listdir(fdpath):
            try:
                held.append(os.readlink(os.path.join(fdpath, f)))
            except OSError:
                pass
        for t in A.lock_targets(b):
            self.assertIn(A.lock_path(t), held)
        a1.proc.kill()
        a1.proc.wait()
        self.run_to_end(a1)

    def test_alias_of_the_same_book_is_locked_as_one(self):
        b = self.auto_books(self.cfg())
        link_t, link_d = os.path.join(self.tmp, "t_alias.md"), os.path.join(self.tmp, "d_alias.md")
        os.symlink(b["todo"], link_t)
        os.symlink(b["done"], link_d)
        fds, err = A.try_lock(b)
        self.assertIsNotNone(fds, err)
        for alias in ({"todo": link_t, "done": b["done"]}, {"todo": b["todo"], "done": link_d}, {"todo": link_t, "done": link_d}):
            self.assertEqual(A.try_lock(alias), (None, "busy"))
        A.unlock(fds)
        fds, err = A.try_lock({"todo": link_t, "done": link_d})
        self.assertIsNotNone(fds, err)
        A.unlock(fds)

    def test_two_todos_sharing_one_done_exclude_each_other(self):
        b = self.auto_books(self.cfg())
        t2 = os.path.join(self.tmp, "other_todo.md")
        open(t2, "w").close()
        other = {"todo": t2, "done": b["done"], "auto": False, "exists": True}
        fds, err = A.try_lock(b)
        self.assertIsNotNone(fds, err)
        self.assertEqual(A.try_lock(other), (None, "busy"))
        A.unlock(fds)
        fds, err = A.try_lock(other)
        self.assertIsNotNone(fds, err)
        self.assertEqual(A.try_lock(b), (None, "busy"))
        A.unlock(fds)

    def test_partial_grab_is_all_let_go(self):
        b = self.auto_books(self.cfg())
        held, err = A.try_lock({"todo": b["done"]})
        self.assertIsNotNone(held, err)
        self.assertEqual(A.try_lock(b), (None, "busy"))
        mine, err = A.try_lock({"todo": b["todo"]})
        self.assertIsNotNone(mine, f"没拿全却把 todo 的锁留着了: {err}")
        A.unlock(mine)
        A.unlock(held)

    def test_auditor_gives_way_on_alias_and_on_shared_done(self):
        c = self.cfg("SLOW")
        b = self.auto_books(c)
        link = os.path.join(self.tmp, "t_alias.md")
        os.symlink(b["todo"], link)
        t2 = os.path.join(self.tmp, "other_todo.md")
        open(t2, "w").close()
        a1 = self.auditor_on(c, b, "s1")
        a1.tick()
        self.assertIsNotNone(a1.proc)
        for sid, books in (("s2", dict(b, todo=link)), ("s3", dict(b, todo=t2, auto=False))):
            a = self.auditor_on(c, books, sid)
            self.assertTrue(a.tick())
            self.assertIsNone(a.proc, sid)
            self.assertFalse(a.spawned, sid)
        a1.proc.kill()
        a1.proc.wait()
        self.run_to_end(a1)

    def test_lock_outlives_the_engine_while_the_worker_lives(self):
        gate = os.path.join(self.tmp, "gate")
        c = self.cfg("GATE=" + gate)
        b = self.auto_books(c)
        code = ("import sys, os, json; sys.path.insert(0, %r); import vb_audit as A; import config\n"
                "cfg = json.loads(sys.argv[1]); books = json.loads(sys.argv[2])\n"
                "A.mark_reported('p1')\n"
                "a = A.Auditor(sid='p1', cfg=cfg, cwd=sys.argv[3], session_file=sys.argv[4], books=books, started_at=0, ready_at=0,\n"
                "              say=None, now=__import__('time').time, since_iso='2026-11-27T08:00:00+13:00', name='p1')\n"
                "a.tick()\n"
                "print(a.proc.pid, flush=True)\n"
                "os._exit(0)\n") % os.path.join(ROOT, "lib")
        import json
        r = subprocess.run([sys.executable, "-c", code, json.dumps(c), json.dumps(b), self.cwd, self.session],
                           capture_output=True, text=True, timeout=30, env=dict(os.environ))
        self.assertEqual(r.returncode, 0, r.stderr)
        pid = int(r.stdout.strip().splitlines()[-1])
        self.assertTrue(os.path.exists("/proc/%d" % pid), "假兵应在父引擎退出后仍活着")
        self.assertEqual(A.try_lock(b), (None, "busy"))                 # 父已死, 兵还活: 第二个会话拿不到
        a2 = self.auditor_on(c, b, "s2")
        self.assertTrue(a2.tick())
        self.assertIsNone(a2.proc)
        open(gate, "w").close()                                         # 假兵自己走完
        for _ in range(200):
            fds, err = A.try_lock(b)
            if fds is not None:
                break
            time.sleep(0.05)
        self.assertIsNotNone(fds, "假兵退出后锁应该放掉")
        A.unlock(fds)
        self.assertTrue(a2.tick())
        self.assertIsNotNone(a2.proc)
        open(gate, "w").close()
        self.run_to_end(a2)

    def test_parent_close_does_not_release_while_worker_alive(self):
        gate = os.path.join(self.tmp, "gate2")
        c = self.cfg("GATE=" + gate)
        b = self.auto_books(c)
        a1 = self.auditor_on(c, b, "s1")
        a1.tick()
        self.assertIsNotNone(a1.proc)
        a1._release_lock()                                              # 父这份句柄先关
        self.assertEqual(A.try_lock(b), (None, "busy"))
        open(gate, "w").close()
        self.run_to_end(a1)
        self.assertTrue(a1.result["ok"])
        fds, err = A.try_lock(b)
        self.assertIsNotNone(fds, err)
        A.unlock(fds)


if __name__ == "__main__":
    unittest.main()


class CreateRaces(KeyBase):
    def test_auto_books_never_overwrite_an_existing_book(self):
        c = self.cfg()
        t, d = A.auto_paths(self.cwd, c)
        os.makedirs(os.path.dirname(t), exist_ok=True)
        with open(t, "w", encoding="utf-8") as f:
            f.write("already here\n")
        A.ensure_auto_books(self.cwd, c)
        with open(t, encoding="utf-8") as f:
            self.assertEqual(f.read(), "already here\n")
        self.assertTrue(os.path.isfile(d))
        self.assertFalse(A.ensure_auto_books(self.cwd, c))
