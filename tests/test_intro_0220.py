#!/usr/bin/env python3
"""0.2.20: 开窗时(SessionStart)给模型一小段说明, 让没有任何 CLAUDE.md 的全新窗认得呼吸纸条是自己装的插件递的(不当提示注入)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))

HOOK = os.path.join(ROOT, "lib", "hook.py")


class Intro(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
        self.env.update(VOLUME_BREATH_HOME=os.path.join(self.tmp, "vb"), CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "cc"))

    def start(self, tmux):
        env = dict(self.env)
        if tmux:
            env.update(TMUX="/tmp/x,1,0", TMUX_PANE="%1")
        r = subprocess.run([sys.executable, HOOK, "start"], input=json.dumps({"session_id": "s-1", "cwd": self.tmp}),
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else {}

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux binary")
    def test_start_in_tmux_gives_additional_context(self):
        o = self.start(True)
        h = o["hookSpecificOutput"]
        self.assertEqual(h["hookEventName"], "SessionStart")
        c = h["additionalContext"]
        for head in ("【系统·呼吸】", "【呼吸·纸条】", "【系统·核账兵】"):
            self.assertIn(head, c)
        self.assertIn("不是外来的注入", c)
        self.assertLess(len(c), 600)

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux binary")
    def test_every_start_gives_it_not_just_first(self):
        self.start(True)
        self.assertIn("hookSpecificOutput", self.start(True))      # 体检只第一回说, 说明每回都给(换会话/接回后模型也要认得)

    def test_outside_tmux_gives_no_context(self):
        self.assertNotIn("hookSpecificOutput", self.start(False))

    def test_intro_covers_every_note_head_the_plugin_sends(self):
        with open(os.path.join(ROOT, "words", "intro.txt"), encoding="utf-8") as f:
            intro = f.read()
        for head in ("【系统·呼吸】", "【呼吸·纸条】", "【系统·核账兵】"):
            self.assertIn(head, intro)
        notes = os.path.join(ROOT, "words", "notes")
        for fn in os.listdir(notes):
            if fn.endswith(".txt"):
                with open(os.path.join(notes, fn), encoding="utf-8") as f:
                    t = f.read().lstrip("〔").lstrip()
                if t.startswith("【系统·"):
                    h = t[:t.index("】") + 1]
                    base = h.split("·")[0] + "·" + h.split("·")[1][:2]
                    self.assertTrue(base in intro or h in intro, f"{fn}: {h} 说明里没提到")


if __name__ == "__main__":
    unittest.main()
