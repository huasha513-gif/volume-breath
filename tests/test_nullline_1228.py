"""0.2.57: 会话里夹了一行全是 \\x00 的坏行(进程写一半被打断留下的), 读会话不许停。
12-27 一扇窗的呼吸就停在开头: bytes 直接喂 json.loads 被猜成 utf-32-be 抛 UnicodeDecodeError。"""
import json
import os
import sys
import tempfile
import unittest
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import core  # noqa: E402


def row(kind, parent, text):
    u = str(uuid.uuid4())
    r = {"parentUuid": parent, "isSidechain": False, "type": kind, "uuid": u, "timestamp": "2026-01-01T00:00:00.000Z",
         "sessionId": "s", "cwd": "/x", "version": "2.1.281", "message": {"role": kind, "content": text}}
    if kind == "assistant":
        r["message"] = {"role": "assistant", "model": "m", "id": "m" + u[:6], "content": [{"type": "text", "text": text}],
                        "usage": {"input_tokens": 5000, "output_tokens": 30}}
    return u, (json.dumps(r, ensure_ascii=False) + "\n").encode("utf-8")


class NullLine(unittest.TestCase):
    def setUp(self):
        core.set_dialect(core.Dialect())
        self.d = tempfile.mkdtemp(prefix="vb_null_")
        self.p = os.path.join(self.d, "s.jsonl")

    def test_null_and_garbage_lines_skipped(self):
        u1, a = row("user", None, "第一句")
        u2, b = row("assistant", u1, "回第一句")
        u3, c = row("user", u2, "第二句")
        null_line = b"\x00" * 2651 + b"\n"          # 12-27 那行就是 2652 字节全 \x00
        junk = b"\x00\x00\x00{not json\n"             # 也会被猜成 utf-32 的半截行
        with open(self.p, "wb") as f:
            f.write(a + b + null_line + junk + c)
        s = core.Session(self.p)
        self.assertEqual(s.order, [u1, u2, u3])
        self.assertEqual(s.lines, 5)
        self.assertEqual(s.offset, os.path.getsize(self.p))
        self.assertEqual(s.recs[u3]["off"], len(a + b + null_line + junk))

    def test_bytes_would_have_been_guessed_utf32(self):
        with self.assertRaises(UnicodeDecodeError):
            json.loads(b"\x00" * 2651)


if __name__ == "__main__":
    unittest.main()
