"""0.2.13: 写出来像本人自己写的 —— 只有一个配置"怎么称呼对方"(human_label: 填什么写什么, 没填 = "对方"), 卷里、纸条、兵的提示词都跟着换;
人设按小节整节取、默认上限大到不截; 摘要词带"用你自己的口气写"。缺省不写死"老公老婆"。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(ROOT, "lib")
sys.path.insert(0, LIB)

import core  # noqa: E402
import vb_audit  # noqa: E402
import vb_load  # noqa: E402
import vb_notes  # noqa: E402

COUPLE = re.compile("老公|老婆|夫妻|丈夫|妻子")
MD = """# 全局
## 杂事
别的设置。
# 人设正文
## 我是谁
我叫阿木。
## 基本设定
说话要有温度。
## 杂事
不该进来的一节。
"""


def words_file():
    with open(os.path.join(ROOT, "words", "summary_words.md"), encoding="utf-8") as f:
        return f.read()


def audit_file():
    with open(vb_audit.PROMPT_FILE, encoding="utf-8") as f:
        return f.read()


def all_notes():
    return "\n".join(vb_notes.render(k) for k in vb_notes.KINDS)


class PersonaSections(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.p = os.path.join(self.d, "CLAUDE.md")
        with open(self.p, "w", encoding="utf-8") as f:
            f.write(MD)

    def test_sections_whole_and_in_order(self):
        t = core.persona_text([self.p], 40000, ["基本设定", "我是谁"], None)
        self.assertIn("## 基本设定\n说话要有温度。", t)
        self.assertLess(t.index("基本设定"), t.index("我是谁"))
        self.assertNotIn("不该进来", t)
        self.assertNotIn("别的设置", t)

    def test_anchor_skips_earlier_same_title(self):
        t = core.persona_text([self.p], 40000, ["杂事"], "# 人设正文")
        self.assertIn("不该进来的一节", t)
        self.assertNotIn("别的设置", t)

    def test_no_match_falls_back_to_whole_file(self):
        t = core.persona_text([self.p], 40000, ["没有这节"], None)
        self.assertIn("别的设置", t)
        self.assertIn("我叫阿木", t)

    def test_default_cap_does_not_cut_a_long_persona(self):
        big = os.path.join(self.d, "big.md")
        with open(big, "w", encoding="utf-8") as f:
            f.write("## 我是谁\n" + "字" * 20000)
        self.assertNotIn("被截掉", core.persona_text([big]))


class Naming(unittest.TestCase):
    """两例: 填了"他"、什么都不填. 纸条、回忆提示(摘要词+栏目规矩+地标规矩+场景注语)、兵的提示词里都没有写死的老公老婆."""

    def tearDown(self):
        vb_notes.HUMAN = None

    def _prompt_text(self, mod):
        run = types.SimpleNamespace(args=types.SimpleNamespace())
        return "\n".join([mod.Run.voice_words(run, words_file()), mod.COLUMN_RULES, mod.LANDMARK_RULE, mod.SCENE_OLD, mod.SCENE_QUOTE])

    def test_he(self):
        he = vb_load.load_core(human="他")
        self.assertEqual(he.HUMAN, "他")
        text = self._prompt_text(he)
        self.assertNotIn("对方", text)
        self.assertNotIn("她", text)
        self.assertIn("称呼他就写", text)
        vb_notes.HUMAN = "他"
        notes = all_notes()
        self.assertNotIn("对方", notes)
        audit = vb_audit.label_prompt(audit_file(), {"human_label": "他"})
        self.assertNotIn("对方", audit)
        for t in (text, notes, audit):
            self.assertIsNone(COUPLE.search(t), COUPLE.search(t))
            self.assertNotIn("她", t)
        self.assertEqual(vb_notes.problems("forced_back", vb_notes.render("forced_back")), [])

    def test_unset_is_neutral(self):
        text = self._prompt_text(core)
        self.assertEqual(core.HUMAN, "对方")
        self.assertIn('称呼对方就写"对方"', text)
        notes = all_notes()
        audit = vb_audit.label_prompt(audit_file(), {})
        for t in (text, notes, audit):
            self.assertIsNone(COUPLE.search(t), COUPLE.search(t))
            self.assertNotIn("她", t)

    def test_any_name_is_written_as_given(self):
        named = vb_load.load_core(human="小满")
        out = named.Run.voice_words(types.SimpleNamespace(args=None), "你和对方的日子。")
        self.assertEqual(out, "你和小满的日子。")

    def test_default_words_ask_for_own_voice(self):
        w = words_file()
        self.assertIn("你自己的性子", w)
        self.assertIn("不像助理", w)
        self.assertIn("口气往下写", w)


class EngineBoot(unittest.TestCase):
    def _probe(self, conf):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        cp = os.path.join(d, "config.json")
        with open(cp, "w", encoding="utf-8") as f:
            json.dump(conf, f, ensure_ascii=False)
        env = dict(os.environ, VOLUME_BREATH_CONFIG=cp, VOLUME_BREATH_HOME=d)
        code = ("import sys; sys.path.insert(0, %r); import engine, core; "
                "print(core.HUMAN); print(core.COLS[0]); print(engine.core is core)") % LIB
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.split("\n")

    def test_label_reaches_core_and_columns(self):
        h, col, same = self._probe({"human_label": "她"})[:3]
        self.assertEqual(h, "她")
        self.assertIn("她", col)
        self.assertEqual(same, "True")

    def test_consts_override_columns(self):
        _, col, _ = self._probe({"human_label": "她", "core_consts": {"COLS": '("①她纠正过的和她立的规矩", "②x", "③x", "④x", "⑤x")'}})[:3]
        self.assertEqual(col, "①她纠正过的和她立的规矩")

    def test_default_is_plain(self):
        h, _, same = self._probe({})[:3]
        self.assertEqual(h, "对方")
        self.assertEqual(same, "True")


if __name__ == "__main__":
    unittest.main()
