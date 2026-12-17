#!/usr/bin/env python3
"""0.2.22: 接回纸条(【呼吸·完成】)和 breath doctor 说"这回写回忆用的哪版摘要词", 跟插件自带的不一样就警告.
全在临时目录和假窗里, 不调模型、不碰真配置/真账本."""
import json
import os
import re
import shutil
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import core  # noqa: E402
import doctor  # noqa: E402
import engine  # noqa: E402
import vb_notes as N  # noqa: E402

BUNDLED = os.path.join(ROOT, "words", "summary_words.md")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wv0222_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bver = N.detect_words_version(BUNDLED)

    def words(self, name, text):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def old_words(self):
        # 内容前 400 字里写着 v0.9, 跟自带的版本一定不同
        return self.words("my_words.md", "下面这段是你自己的经历……（摘要词 v0.9-旧版）\n正文")


class Detect(Base):
    def test_bundled_version_is_found_and_matches_core_rule(self):
        self.assertRegex(self.bver, r"^v\d+(\.\d+)*$")
        with open(BUNDLED, encoding="utf-8") as f:
            txt = f.read()
        m = re.search(r"v\d+(?:\.\d+)*", "summary_words.md " + txt[:400])   # core.Run.prepare_write 同一条正则
        self.assertEqual(self.bver, m.group(0))

    def test_version_from_filename_wins_like_core(self):
        p = self.words("breath_words_v1.3.1.txt", "没有版本号的内容")
        self.assertEqual(N.detect_words_version(p), "v1.3.1")

    def test_unreadable_or_no_version(self):
        self.assertEqual(N.detect_words_version(os.path.join(self.tmp, "nope.md")), N.UNKNOWN_VER)
        self.assertEqual(N.detect_words_version(self.words("plain.md", "没有")), N.UNKNOWN_VER)


class NoteText(Base):
    def test_old_words_warn(self):
        t = N.words_version_note(self.old_words())
        lines = t.rstrip("\n").split("\n")
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith("【呼吸·完成】这回写回忆用的是 摘要词 v0.9（文件 "), lines[0])
        self.assertIn("my_words.md", lines[0])
        self.assertEqual(lines[1], f"⚠️ 插件自带的是 {self.bver}，你的配置单没跟上，要换就改 config 的 words")

    def test_bundled_words_report_only(self):
        t = N.words_version_note(BUNDLED)
        self.assertEqual(t.count("\n"), 1, t)
        self.assertIn(f"摘要词 {self.bver}（文件 {BUNDLED}）", t)
        self.assertNotIn("⚠️", t)

    def test_same_version_in_other_file_no_warning(self):
        with open(BUNDLED, encoding="utf-8") as f:
            p = self.words("copy_of_bundled.md", f.read())
        self.assertNotIn("⚠️", N.words_version_note(p))

    def test_trailing_zero_is_same_version(self):
        a = self.words("a_v1.4.md", "x")
        b = self.words("b_v1.4.0.md", "x")
        self.assertFalse(N.words_version_info(a, bundled_path=b)["differs"])

    def test_unknown_version_warns_with_own_wording(self):
        t = N.words_version_note(self.words("plain.md", "没有版本号"))
        self.assertIn(f"摘要词 {N.UNKNOWN_VER}", t)
        self.assertIn(f"⚠️ 插件自带的是 {self.bver}，你这份认不出版本号", t)

    def test_bundled_unreadable_means_no_comparison(self):
        t = N.words_version_note(self.old_words(), bundled_path=os.path.join(self.tmp, "nope.md"))
        self.assertNotIn("⚠️", t)

    def test_given_version_overrides_detection(self):
        t = N.words_version_note(BUNDLED, version="v9.9")
        self.assertIn("摘要词 v9.9（", t)
        self.assertIn("⚠️ 插件自带的是", t)

    def test_head_keeps_program_note_prefix_so_not_taken_for_human_words(self):
        for p in (BUNDLED, self.old_words()):
            t = N.words_version_note(p) + "【呼吸·完成】先对对方说“我回来了。”"
            self.assertFalse(core.Dialect().complete_human({"human": True, "text": t}))

    def test_done_template_limit_untouched(self):
        self.assertEqual(N.problems("done", N.render("done", None, head_text="h", active="a", archived="", vol=1, chars=1, old="o"), N.load_limits()), [])


class EngineDone(Base):
    def fake(self, words, version=None, forced=None):
        said = []
        e = types.SimpleNamespace(
            cfg={"wait_reply_s": 0}, path=__file__, pane="%9", sid="s", forced=forced, log=lambda *_: None,
            args=types.SimpleNamespace(words=words), outbox=types.SimpleNamespace(items=[], put=lambda t, **kw: said.append(t), flush=lambda: None), said=said)
        if version:
            e.words_version = version
        e.graft_text = lambda kind, **kw: "【呼吸·完成】先对对方说“我回来了。”"
        e.gap_note = lambda *_: ""
        e.gap_count = lambda: 0
        e.words_note = lambda: engine.Engine.words_note(e)
        return e

    def run_done(self, e):
        with mock.patch.object(time, "sleep", lambda s: None), mock.patch.object(engine, "idle_clean", lambda p: (True, "")), \
                mock.patch.object(engine.vb_audit, "clear_signals", lambda sid: None):
            engine.Engine.deliver_done(e)

    def test_done_note_first_line_is_version_old_words_warns(self):
        e = self.fake(self.old_words(), version="v0.9")
        self.run_done(e)
        self.assertEqual(len(e.said), 1)
        lines = e.said[0].split("\n")
        self.assertTrue(lines[0].startswith("【呼吸·完成】这回写回忆用的是 摘要词 v0.9（文件 "), lines[0])
        self.assertTrue(lines[1].startswith("⚠️ 插件自带的是 "), lines[1])
        self.assertEqual(lines[2], "【呼吸·完成】先对对方说“我回来了。”")

    def test_done_note_bundled_words_no_warning(self):
        e = self.fake(BUNDLED, version=self.bver)
        self.run_done(e)
        lines = e.said[0].split("\n")
        self.assertIn(f"摘要词 {self.bver}", lines[0])
        self.assertNotIn("⚠️", e.said[0])
        self.assertEqual(lines[1], "【呼吸·完成】先对对方说“我回来了。”")

    def test_forced_lead_stays_first_then_version_line(self):
        e = self.fake(BUNDLED, forced="用量到了强制线")
        self.run_done(e)
        self.assertTrue(e.said[0].startswith("【系统·呼吸】刚才是撞到线被直接接回来的"))
        self.assertIn("\n【呼吸·完成】这回写回忆用的是 摘要词 ", e.said[0])

    def test_failure_to_build_line_does_not_block_done_note(self):
        e = self.fake(BUNDLED)
        e.args = None   # 取不到配置的 words → 异常
        self.run_done(e)
        self.assertEqual(e.said, ["【呼吸·完成】先对对方说“我回来了。”"])


class Doctor(Base):
    def check(self, conf):
        cfgp = os.path.join(self.tmp, "conf.json")
        with open(cfgp, "w") as f:
            json.dump(conf, f)
        env = {"VOLUME_BREATH_CONFIG": cfgp, "CLAUDE_CONFIG_DIR": os.path.join(self.tmp, "cc")}
        with mock.patch.dict(os.environ, env), mock.patch.object(doctor, "claude_version", lambda cfg: "2.1.332"):
            return doctor.check(self.tmp, {"TMUX": "x", "TMUX_PANE": "%1"})

    def test_old_words_warns(self):
        out = self.check({"words": self.old_words()})
        self.assertTrue(any(k == "info" and "写回忆用的是 摘要词 v0.9" in m and f"插件自带 {self.bver}" in m for k, m in out), out)
        self.assertTrue(any(k == "warn" and m.startswith(f"⚠️ 插件自带的是 {self.bver}，你的配置单没跟上") for k, m in out), out)

    def test_bundled_words_reports_version_no_warning(self):
        for conf in ({}, {"words": BUNDLED}):
            out = self.check(conf)
            self.assertTrue(any(k == "info" and f"摘要词 {self.bver}" in m for k, m in out), out)
            self.assertFalse(any("⚠️" in m for k, m in out), out)
            self.assertTrue(any(k == "ok" and "跟插件自带的一致" in m for k, m in out), out)

    def test_missing_words_file_is_a_problem(self):
        out = self.check({"words": os.path.join(self.tmp, "nope.md")})
        self.assertTrue(any(k == "bad" and "摘要词文件不在" in m for k, m in out), out)


if __name__ == "__main__":
    unittest.main()
