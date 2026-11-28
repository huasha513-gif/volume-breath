#!/usr/bin/env python3
"""0.2.5: 只留 tmux. 不在 tmux 里: 到线不呼吸、不写呼吸状态, 开窗和 doctor 说一句(每个会话一次)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import engine  # noqa: E402

HOOK = os.path.join(ROOT, "lib", "hook.py")
SAY = "只在 tmux 里运行"


def session_file(path, total):
    rec = {"uuid": "a1", "parentUuid": None, "type": "assistant", "isSidechain": False, "timestamp": "2026-01-01T00:00:00.000Z",
           "message": {"role": "assistant", "model": "m1", "id": "msg_a1", "content": [{"type": "text", "text": "ok"}],
                       "usage": {"input_tokens": 1, "cache_read_input_tokens": total - 1, "cache_creation_input_tokens": 0}}}
    with open(path, "w") as f:
        f.write(json.dumps(rec) + "\n")


class TmuxOnly(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "vb")
        self.env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
        self.env.update(VOLUME_BREATH_HOME=self.home, CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "cc"))
        self.path = os.path.join(self.tmp, "s.jsonl")
        session_file(self.path, 900000)

    def hook(self, kind, extra=None, env=None):
        d = {"session_id": "sid-x", "transcript_path": self.path, "cwd": self.tmp}
        d.update(extra or {})
        r = subprocess.run([sys.executable, HOOK, kind], input=json.dumps(d), capture_output=True, text=True, env=env or self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_in_tmux_needs_both_vars_and_tmux_binary(self):
        import shutil
        have = bool(shutil.which("tmux"))
        self.assertFalse(engine.in_tmux({}))
        self.assertFalse(engine.in_tmux({"TMUX_PANE": "%1"}))
        self.assertFalse(engine.in_tmux({"TMUX": "/tmp/x,1,0"}))
        self.assertEqual(engine.in_tmux({"TMUX": "/tmp/x,1,0", "TMUX_PANE": "%1"}), have)

    def test_over_the_line_outside_tmux_does_not_breathe_or_write_anything(self):
        for kind in ("stop", "tool", "prompt"):
            self.assertEqual(self.hook(kind, {"prompt": "hello"}), "", kind)
        self.assertFalse(os.path.isdir(os.path.join(self.home, "state")) and os.listdir(os.path.join(self.home, "state")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "logs")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "volumes")))
        self.assertEqual(os.path.getsize(self.path), len(open(self.path).read().encode()))

    def test_session_start_says_it_once_per_session(self):
        first = self.hook("start", {"source": "startup"})
        self.assertIn(SAY, json.loads(first)["systemMessage"])
        self.assertEqual(self.hook("start", {"source": "resume"}), "")
        other = self.hook("start", {"session_id": "sid-y"})
        self.assertIn(SAY, other)
        self.assertFalse(os.path.exists(os.path.join(self.home, "doctor_seen.json")))

    def test_go_outside_tmux_is_refused_with_the_sentence(self):
        out = json.loads(self.hook("prompt", {"prompt": "/volume-breath:go"}))
        self.assertEqual(out["decision"], "block")
        self.assertIn(SAY, out["reason"])
        self.assertFalse(os.path.isdir(os.path.join(self.home, "state")) and os.listdir(os.path.join(self.home, "state")))

    def test_doctor_command_says_it_every_time(self):
        for _ in range(2):
            out = json.loads(self.hook("prompt", {"prompt": "/volume-breath:doctor"}))
            self.assertIn(SAY, out["reason"])

    def test_precompact_untouched_outside_tmux(self):
        os.makedirs(os.path.join(self.tmp, "cc", "volume-breath"), exist_ok=True)
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"block_auto_compact": True}, f)
        self.assertEqual(self.hook("precompact", {"trigger": "auto"}), "")

    def test_engine_run_refuses_outside_tmux(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "lib", "engine.py"), "run", "--session", "sid-x", "--path", self.path, "--cwd", self.tmp,
                            "--pane", "%1"], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn(SAY, r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.home, "state", "sid-x.json")))

    def test_no_mode_key_and_old_mode_in_config_is_tolerated(self):
        import config
        self.assertNotIn("mode", config.DEFAULTS)
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"mode": "manual"}, f)
        old = dict(os.environ)
        os.environ.update(self.env)
        try:
            cfg = config.load(self.tmp)
        finally:
            os.environ.clear()
            os.environ.update(old)
        self.assertEqual(cfg["_unknown"], [])
        self.assertTrue(cfg["_old_mode"])

    def test_commands_are_user_only_with_the_new_fallback_text(self):
        for n in ("go", "undo", "doctor", "status"):
            with open(os.path.join(ROOT, "commands", n + ".md"), encoding="utf-8") as f:
                t = f.read()
            self.assertIn("disable-model-invocation: true", t, n)
            self.assertIn("这个命令要你自己在输入框里敲，模型替你调看不到结果", t, n)

    def test_no_manual_mode_left(self):
        for rel in ("lib/engine.py", "lib/hook.py", "lib/doctor.py", "lib/config.py", "lib/vb_audit.py"):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                t = f.read()
            self.assertNotIn('"manual"', t, rel)
            self.assertNotIn("手动模式", t, rel)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            t = f.read()
        self.assertNotIn("手动模式", t)
        self.assertIn("tmux new -s work", t)


if __name__ == "__main__":
    unittest.main(verbosity=2)
