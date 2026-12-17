#!/usr/bin/env python3
"""呼吸前派兵 + 自动建两本: 只测规矩(假兵、假时钟、假的递纸条), 不碰真 claude、不碰真 tmux、不碰真账本.
运行: python3 tests/test_audit.py"""
import json
import os
import sys
import tempfile
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import config  # noqa: E402
import engine  # noqa: E402
import vb_audit as A  # noqa: E402

SOLDIER = r'''
import re, sys
p = sys.stdin.read()
m = re.search(r"只许改 (\S+) 和 (\S+) 这两本", p.splitlines()[0])
todo, done = m.group(1), m.group(2)
import os
for a_ in sys.argv:
    if a_.startswith("CWDFILE="):
        open(a_[8:], "w").write(os.getcwd())
if "ALWAYSUNK" in sys.argv or ("NEEDENV" in sys.argv and os.environ.get("ANTHROPIC_DEFAULT_SONNET_MODEL")):
    sys.stderr.write('"claude-sonnet-5-5" isn\'t described by this version\'s model catalog\n[claude-code:unrecognized_model] {}\n')
    sys.exit(1)
if "BOOM" in sys.argv:
    sys.exit(3)
if "SLOW" in sys.argv:
    import time; time.sleep(60)
for a in sys.argv:
    if a.startswith("GATE="):
        import os, time
        t0 = time.time()
        while not os.path.exists(a[5:]) and time.time() - t0 < 60:
            time.sleep(0.05)
if "EMPTY" in sys.argv:
    sys.exit(0)
with open(todo, "a", encoding="utf-8") as f:
    f.write("- 2026-11-27 09:00｜假兵补的一条｜到哪｜下一步｜等谁\n")
print("核账兵交回｜补 1 处｜挪完结 0 条｜拿不准 0 条")
print("补了一条。")
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["VOLUME_BREATH_HOME"] = os.path.join(self.tmp, "vb")
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.tmp, "cc")
        os.makedirs(os.environ["CLAUDE_CONFIG_DIR"])
        self.cwd = os.path.join(self.tmp, "proj")
        os.makedirs(self.cwd)
        self.soldier = os.path.join(self.tmp, "soldier.py")
        with open(self.soldier, "w") as f:
            f.write(SOLDIER)
        self.session = os.path.join(self.tmp, "s.jsonl")
        with open(self.session, "w") as f:
            f.write("{}\n")
        self.t = [time.time()]
        self.said, self.say_ok = [], [True]

    def say(self, text):
        if self.say_ok[0]:
            self.said.append(text)
        return self.say_ok[0]

    def cfg(self, *flags, **kw):
        c = config.load(self.cwd)
        c.update(audit_cmd=[sys.executable, self.soldier, *flags], audit_timeout=3600, audit_root=os.path.join(self.tmp, "audit"))
        c.update(kw)
        return c

    def auditor(self, cfg, books, direct, say=True, busy=None, ready_at=None):
        self.started = self.t[0] - 10
        if direct:                      # 窗已经报了"整理好了": 下一拍就起兵
            A.mark_reported("sid1", now=self.t[0])
        return A.Auditor(sid="sid1", cfg=cfg, cwd=self.cwd, session_file=self.session, books=books, started_at=self.started,
                         ready_at=ready_at if ready_at is not None else self.t[0], say=self.say if say else None,
                         busy=busy, now=lambda: self.t[0], since_iso="2026-11-27T08:00:00+13:00", name="测试窗")

    def own_books(self):
        t, d = os.path.join(self.tmp, "my_todo.md"), os.path.join(self.tmp, "my_done.md")
        for p in (t, d):
            with open(p, "w", encoding="utf-8") as f:
                f.write("# 我自己的格式\n- 老条目\n")
        return {"todo": t, "done": d, "auto": False, "exists": True}

    def run_to_end(self, a, limit=200):
        for _ in range(limit):
            if not a.tick():
                return True
            if a.proc is not None and a.proc.poll() is not None:
                self.t[0] += 100        # 兵收工了: 跳过"窗读纸条"的几秒
            time.sleep(0.05)
        return False


class Books(Base):
    def test_configured_books_used_as_is_nothing_created(self):
        b = self.own_books()
        c = self.cfg(todo_book=b["todo"], todo_done=b["done"])
        got = A.books_for(c, self.cwd)
        self.assertEqual((got["todo"], got["done"], got["auto"]), (b["todo"], b["done"], False))
        self.assertFalse(os.path.exists(A.auto_dir(self.cwd)))

    def test_not_configured_auto_books_created_once_and_never_overwritten(self):
        c = self.cfg()
        got = A.books_for(c, self.cwd)
        self.assertTrue(got["auto"])
        self.assertFalse(got["exists"])
        self.assertTrue(A.ensure_auto_books(self.cwd))
        with open(got["todo"], "a", encoding="utf-8") as f:
            f.write("- 我写的\n")
        self.assertFalse(A.ensure_auto_books(self.cwd))
        self.assertIn("我写的", open(got["todo"], encoding="utf-8").read())
        self.assertTrue(got["todo"].startswith(config.data_dir()))
        c2 = self.cfg(todo_book=got["todo"], todo_done=got["done"])
        self.assertTrue(A.books_for(c2, self.cwd)["auto"])       # 第二回呼吸: 引擎把自动建的两本填进配置, 仍当"自动建的"

    def test_two_projects_get_two_dirs(self):
        other = os.path.join(self.tmp, "proj2")
        os.makedirs(other)
        self.assertNotEqual(A.auto_dir(self.cwd), A.auto_dir(other))


class Prompt(Base):
    def test_prompt_pins_the_two_books_on_top_and_names_this_session(self):
        b = self.own_books()
        a = self.auditor(self.cfg(), b, direct=True)
        a.tick()
        wd = a.au["wd"]
        with open(os.path.join(wd, "prompt.txt"), encoding="utf-8") as f:
            p = f.read()
        first = p.splitlines()[0]
        self.assertIn("只许改", first)
        self.assertIn(b["todo"], first)
        self.assertIn(b["done"], first)
        self.assertIn(self.session, p)
        self.assertIn("测试窗", first)
        self.assertNotIn("{", p.replace("{}", ""), "占位没填完")
        self.assertNotIn("用" + "户", p)
        self.assertTrue(os.path.isfile(os.path.join(wd, "待办_before.md")))      # 改前备份
        self.assertIn("2026-11-26T19:00:00Z", p)
        self.run_to_end(a)

    def test_prompt_template_knows_nothing_of_any_other_window(self):
        with open(A.PROMPT_FILE, encoding="utf-8") as f:
            tpl = f.read()
        import re
        self.assertIsNone(re.search(r"/(?:data|home)/", tpl))


class Reported(Base):
    def test_reported_starts_at_once_holds_until_done_then_delivers_note(self):
        b = self.own_books()
        a = self.auditor(self.cfg(), b, direct=True)
        self.assertTrue(a.tick())
        self.assertTrue(a.spawned)
        self.assertTrue(self.run_to_end(a))
        self.assertIn("假兵补的一条", open(b["todo"], encoding="utf-8").read())
        self.assertTrue(any("核账兵交回" in s and "补了 1 处" in s for s in self.said), self.said)
        self.assertTrue(any("核账兵交回" in s for s in A.pop_human("sid1")))
        self.assertEqual(A.pop_human("sid1"), [])

    def test_soldier_runs_in_its_own_workdir_not_the_session_project(self):
        mark = os.path.join(self.tmp, "cwd.txt")
        a = self.auditor(self.cfg("CWDFILE=" + mark), self.own_books(), direct=True)
        self.assertTrue(self.run_to_end(a))
        self.assertEqual(os.path.realpath(open(mark).read()), os.path.realpath(a.au["wd"]))
        self.assertNotEqual(os.path.realpath(open(mark).read()), os.path.realpath(self.cwd))

    def test_without_say_only_human_messages(self):
        a = self.auditor(self.cfg(), self.own_books(), direct=True, say=False)
        self.run_to_end(a)
        self.assertEqual(self.said, [])
        self.assertTrue(any("核账兵交回" in s for s in A.pop_human("sid1")))

    def test_soldier_crash_empty_and_timeout_deliver_a_fail_note_and_release(self):
        for flag, want in (("BOOM", "退出码 3"), ("EMPTY", "空的")):
            self.said.clear()
            a = self.auditor(self.cfg(flag), self.own_books(), direct=True)
            self.assertTrue(self.run_to_end(a), flag)
            self.assertTrue(any("没跑成" in s and want in s for s in self.said), (flag, self.said))
        self.said.clear()
        a = self.auditor(self.cfg("SLOW", audit_timeout=0.3), self.own_books(), direct=True)
        a.tick()
        time.sleep(0.5)
        self.t[0] += 1
        for _ in range(100):
            if not a.tick():
                break
            self.t[0] += 20
            time.sleep(0.05)
        self.assertTrue(any("没跑成" in s and "没收工" in s for s in self.said), self.said)

    def test_cannot_spawn_is_a_fail_note_not_a_crash(self):
        a = self.auditor(self.cfg(audit_cmd=["/no/such/claude"]), self.own_books(), direct=True)
        self.run_to_end(a)
        self.assertTrue(any("没跑成" in s for s in self.said), self.said)

    def test_note_that_cannot_be_delivered_is_dropped_after_three_tries(self):
        self.say_ok[0] = False
        a = self.auditor(self.cfg(), self.own_books(), direct=True)
        for _ in range(400):
            if not a.tick():
                break
            self.t[0] += 61
            time.sleep(0.02)
        self.assertEqual(a.outbox, [])
        self.assertTrue(a.finished)
        self.assertEqual(self.said, [])

    def test_auto_books_note_says_where_and_tell_a_person(self):
        a = self.auditor(self.cfg(), {"todo": "/x/待办.md", "done": "/x/完结.md", "auto": True, "exists": True}, direct=True)
        a.note("todo_auto", todo="/x/待办.md", done="/x/完结.md")
        a.flush()
        s = self.said[0]
        self.assertIn("/x/待办.md", s)
        self.assertIn("/x/完结.md", s)
        self.assertIn("改一行", s)
        self.assertIn("跟你的人说一声", s)


class Net(Base):
    Q = 300

    def test_window_reports_then_soldier_starts_now(self):
        a = self.auditor(self.cfg(), self.own_books(), direct=False)
        self.assertTrue(a.tick())
        self.assertFalse(a.spawned)
        A.mark_reported("sid1", now=self.t[0] + 1)
        self.t[0] += 2
        a.tick()
        self.assertTrue(a.spawned)
        self.assertIn("报了", a.reason)
        self.run_to_end(a)

    def test_stale_report_from_before_this_breath_does_not_count(self):
        A.mark_reported("sid1", now=self.t[0] - 4000)
        a = self.auditor(self.cfg(), self.own_books(), direct=False)
        a.tick()
        self.assertFalse(a.spawned)

    def test_quiet_five_minutes_remind_once_then_five_more_spawn(self):
        a = self.auditor(self.cfg(), self.own_books(), direct=False)
        self.t[0] += self.Q - 5
        self.assertTrue(a.tick())
        self.assertEqual(self.said, [])
        self.t[0] += 10
        a.tick()
        self.assertEqual(len(self.said), 1)
        self.assertIn("接着捋", self.said[0])
        self.assertNotIn("兵", self.said[0])
        self.t[0] += 60
        a.tick(); a.tick()
        self.assertEqual(len(self.said), 1)                        # 只提醒一次
        self.assertFalse(a.spawned)
        self.t[0] += self.Q
        a.tick()
        self.assertTrue(a.spawned)
        self.assertTrue(any("兵替你起了" in s and "先别改两本账" in s for s in self.said), self.said)
        self.run_to_end(a)

    def test_book_edit_or_window_busy_or_talk_restarts_the_clock(self):
        b = self.own_books()
        busy = [False]
        a = self.auditor(self.cfg(), b, direct=False, busy=lambda: busy[0])
        self.t[0] += 250
        os.utime(b["todo"], (self.t[0], self.t[0]))                # 待办本刚被改
        self.t[0] += 100
        a.tick()
        self.assertEqual(self.said, [])
        self.t[0] += 250
        busy[0] = True                                             # 窗正在一轮里
        a.tick()
        self.assertEqual(self.said, [])
        busy[0] = False
        os.utime(self.session, (self.t[0], self.t[0]))             # 刚有人说过话
        self.t[0] += 100
        a.tick()
        self.assertEqual(self.said, [])
        self.t[0] += 300
        a.tick()
        self.assertEqual(len(self.said), 1)

    def test_minutes_are_configurable(self):
        a = self.auditor(self.cfg(todo_net_min=1), self.own_books(), direct=False)
        self.t[0] += 61
        a.tick()
        self.assertEqual(len(self.said), 1)

    def test_net_min_zero_turns_the_net_off(self):
        # 0.2.24: todo_net_min=0 真能关: 再久也不提醒、不替窗起兵; 窗自己报了照样起兵
        a = self.auditor(self.cfg(todo_net_min=0), self.own_books(), direct=False)
        self.t[0] += self.Q * 10
        a.tick()
        self.t[0] += self.Q * 10
        a.tick()
        self.assertEqual(self.said, [])
        self.assertFalse(a.spawned)
        A.mark_reported("sid1", now=self.t[0] + 1)
        self.t[0] += 2
        a.tick()
        self.assertTrue(a.spawned)
        self.run_to_end(a)

    def test_net_min_unset_defaults_to_five(self):
        c = self.cfg()
        c.pop("todo_net_min", None)
        a = self.auditor(c, self.own_books(), direct=False)
        self.t[0] += self.Q + 1
        a.tick()
        self.assertEqual(len(self.said), 1)

    def test_report_after_remind_stops_the_net(self):
        a = self.auditor(self.cfg(), self.own_books(), direct=False)
        self.t[0] += self.Q + 1
        a.tick()
        A.mark_reported("sid1", now=self.t[0] + 1)
        self.t[0] += 2
        a.tick()
        self.assertTrue(a.spawned)
        self.assertIn("报了", a.reason)
        self.assertFalse(any("兵替你起了" in s for s in self.said))
        self.run_to_end(a)


class EngineGlue(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["VOLUME_BREATH_HOME"] = os.path.join(self.tmp, "vb")
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.tmp, "cc")
        os.makedirs(os.environ["CLAUDE_CONFIG_DIR"])

    def fake(self, **cfg):
        c = config.load(self.tmp)
        c.update(cfg)
        logs = []
        return types.SimpleNamespace(cfg=c, args=types.SimpleNamespace(cwd=self.tmp), pane=None, sid="sid9", path="/x", log=logs.append,
                                     vols=types.SimpleNamespace(meta=None), auditor=None, logs=logs,
                                     outbox=A.Outbox(None))

    def test_switch_off_creates_nothing_and_starts_nothing(self):
        e = self.fake(audit=False)
        engine.Engine.audit_begin(e)
        self.assertIsNone(e.auditor)
        self.assertFalse(os.path.exists(A.auto_dir(self.tmp)))
        self.assertFalse(engine.Engine.audit_hold(e))

    def test_todo_done_command_marks_a_report(self):
        self.assertIsNone(A.reported_at("sid9"))
        self.assertEqual(engine.cmd_todo_done(types.SimpleNamespace(session="sid9")), 0)
        self.assertIsNotNone(A.reported_at("sid9"))

    def test_audit_hold_swallows_auditor_errors(self):
        class Boom:
            def tick(self):
                raise RuntimeError("x")
        e = self.fake()
        e.auditor = Boom()
        e.st = lambda **kw: None
        self.assertFalse(engine.Engine.audit_hold(e))
        self.assertIsNone(e.auditor)


class ModelFallback(Base):
    """0.2.9: 旧版 CC 不认 audit_model_id → 去掉 ANTHROPIC_DEFAULT_SONNET_MODEL 重起一回(只一回)."""

    def with_env(self, flags, env_val="claude-sonnet-5-5"):
        orig = A.audit_argv_env

        def fake(cfg, *a, **kw):
            argv, env = orig(cfg, *a, **kw)
            env = dict(env)
            env["ANTHROPIC_DEFAULT_SONNET_MODEL"] = env_val
            return argv, env
        A.audit_argv_env = fake
        self.addCleanup(setattr, A, "audit_argv_env", orig)
        return self.auditor(self.cfg(*flags), self.own_books(), direct=True)

    def test_unknown_model_retries_once_without_env(self):
        a = self.with_env(["NEEDENV"])
        self.assertTrue(self.run_to_end(a))
        self.assertTrue(a.fell_back)
        self.assertTrue(a.result["ok"], a.result)
        self.assertNotIn("ANTHROPIC_DEFAULT_SONNET_MODEL", a.env)
        self.assertTrue(any("本版自带 Sonnet" in s for s in self.said), self.said)

    def test_other_failure_is_not_retried(self):
        a = self.with_env(["BOOM"])
        self.run_to_end(a)
        self.assertFalse(a.fell_back)
        self.assertFalse(a.result["ok"])

    def test_retry_only_once(self):
        a = self.with_env(["ALWAYSUNK"])
        self.run_to_end(a)
        self.assertTrue(a.fell_back)
        self.assertFalse(a.result["ok"])
        self.assertIn("本版自带 Sonnet", a.result["why"])


class PermissionArgs(unittest.TestCase):
    def test_no_project_mcp_servers_whatever_the_project_has(self):
        cfg = dict(config.DEFAULTS, claude_bin="claude")
        argv, _ = A.audit_argv_env(cfg, {}, session_file="/s/a.jsonl", books={"todo": "/b/待办.md", "done": "/b/完结.md"}, wd="/w/x")
        self.assertIn("--strict-mcp-config", argv)
        self.assertEqual(json.loads(argv[argv.index("--mcp-config") + 1]), {"mcpServers": {}})
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "project")

    def test_no_bypass_no_bash_only_two_books_writable(self):
        cfg = dict(config.DEFAULTS, claude_bin="claude")
        argv, _ = A.audit_argv_env(cfg, {}, session_file="/s/a.jsonl", books={"todo": "/b/待办.md", "done": "/b/完结.md"}, wd="/w/x")
        self.assertNotIn("bypassPermissions", argv)
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        tools = argv[argv.index("--tools") + 1].split(",")
        self.assertEqual(sorted(tools), ["Edit", "Glob", "Grep", "Read", "Write"])
        allow = argv[argv.index("--allowedTools") + 1:]
        edits = [a for a in allow if a.startswith("Edit(")]
        self.assertEqual(sorted(edits), ["Edit(//b/完结.md)", "Edit(//b/待办.md)"])
        self.assertIn("Read(//s/a.jsonl)", allow)
        self.assertIn("Read(//w/x/**)", allow)
        self.assertFalse([a for a in allow if a.startswith(("Write", "Bash"))])


class ReadBookNone(unittest.TestCase):
    def test_no_book_configured_reads_empty(self):
        import core
        r = types.SimpleNamespace(log=lambda *a, **k: None)
        self.assertEqual(core.Run.read_book(r, None, "t"), "")
        self.assertEqual(core.Run.read_book(r, "/nonexistent/x.md", "t"), "")


if __name__ == "__main__":
    unittest.main(verbosity=1)


class GlobPathRefused(unittest.TestCase):
    """路径(或软链真身)带放行规则认不准的字符: 不放行、不起兵."""
    def test_glob_chars_refused(self):
        import tempfile
        d = tempfile.mkdtemp()
        for bad in ("todo*.md", "todo?.md", "todo[1].md", "todo{a}.md", "to\\do.md", "todo\r.md", "todo\n.md", "todo.md ", " todo.md"):
            with self.assertRaises(ValueError):
                A.audit_permission_args(None, {"todo": os.path.join(d, bad), "done": None}, None)
        ok = A.audit_permission_args(None, {"todo": os.path.join(d, "todo.md"), "done": None}, None)
        self.assertIn("--allowedTools", ok)
