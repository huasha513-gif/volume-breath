"""0.2.21 背书考及格线: 线 = min(原线, 可出题数); 可出题少于 3 道跳过不判(记进 quiz.jsonl 和日志). 全在临时目录, 不调模型."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import quiz  # noqa: E402


def fake_q(it):
    return {"snippet": it["s"], "quote": None, "kind": "①", "vol": 1, "where": "现役", "ts": "2026-12-17 09:00",
            "mode": "接下句", "q": "?", "expected": it["s"]}


class QuizLine0221(unittest.TestCase):
    def run_with(self, k, right, n=8, min_ok=6):
        """卷里只出得了 k 道题, 答对 right 道."""
        d = tempfile.mkdtemp(prefix="vb_quiz_line_")
        items = [{"s": f"原话{i}"} for i in range(k)]
        calls = []

        def answerer(system, prompt):
            calls.append(prompt)
            return "答案", {}

        ok_set = set(range(right))
        with mock.patch.object(quiz, "collect_pool", return_value={"④": [], "⑤": [], "①": items}), \
                mock.patch.object(quiz, "sample_items", return_value=items), \
                mock.patch.object(quiz, "build_question", side_effect=fake_q), \
                mock.patch.object(quiz, "parse_answers", side_effect=lambda t, m: {str(i): "x" for i in range(1, m + 1)}), \
                mock.patch.object(quiz, "grade", side_effect=lambda q, got: int(q["snippet"][2:]) in ok_set):
            rec = quiz.run_quiz("door", "块", d, answerer, n=n, min_ok=min_ok)
        with open(os.path.join(d, "quiz.jsonl"), encoding="utf-8") as f:
            logged = [json.loads(x) for x in f]
        return rec, calls, logged

    def test_five_of_five_passes_line_is_five(self):
        rec, calls, _ = self.run_with(5, 5)
        self.assertEqual((rec["n"], rec["min"], rec["score"], rec["passed"]), (5, 5, 5, True))   # v3sub 那回是 5/5(线 6) 判不过

    def test_four_of_five_fails(self):
        rec, _, _ = self.run_with(5, 4)
        self.assertEqual((rec["min"], rec["passed"]), (5, False))

    def test_full_eight_keeps_original_line(self):
        rec, _, _ = self.run_with(8, 6)
        self.assertEqual((rec["n"], rec["min"], rec["passed"]), (8, 6, True))
        rec, _, _ = self.run_with(8, 5)
        self.assertEqual((rec["min"], rec["passed"]), (6, False))

    def test_three_questions_still_judged(self):
        rec, calls, _ = self.run_with(3, 3)
        self.assertEqual((rec["n"], rec["min"], rec["passed"]), (3, 3, True))
        self.assertEqual(len(calls), 1)

    def test_under_three_skipped_not_judged(self):
        for k in (1, 2):
            rec, calls, logged = self.run_with(k, k)
            self.assertIsNone(rec["passed"])
            self.assertTrue(rec.get("skipped"))
            self.assertIn("跳过不判", rec["error"])
            self.assertEqual(calls, [])                       # 不调模型
            self.assertEqual(logged[-1]["error"], rec["error"])   # 写进 quiz.jsonl
            self.assertIsNone(quiz.reminder_text(rec))         # 不送"没到线"的提醒

    def test_zero_questions_unchanged(self):
        rec, calls, _ = self.run_with(0, 0)
        self.assertIsNone(rec["passed"])
        self.assertIn("没抽到题", rec["error"])

    def test_engine_log_line_carries_error(self):
        with open(os.path.join(ROOT, "lib", "engine.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("'; ' + str(rec['error']) if rec.get('error') else ''", src)


if __name__ == "__main__":
    unittest.main()
