import os, re, unittest
SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib", "engine.py"), encoding="utf-8").read()


class QuizSkip(unittest.TestCase):
    def test_skip_vols_include_weekly(self):
        m = re.search(r"skip_vols=([^\n]*)", SRC)
        self.assertIn('"idx_only"', m.group(1))
        self.assertIn('"weekly_vols"', m.group(1))


if __name__ == "__main__":
    unittest.main()
