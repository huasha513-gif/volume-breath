"""0.2.58: 呼吸前体检(只读) breath preflight 和首回呼吸开工前的门。
12-21~12-27 一周里: 首回呼吸的窗停在开头(坏行)、写卷程序版本不认模型、小窗开始线离墙只剩几千——都是真呼吸那一刻才炸。"""
import json
import os
import sys
import tempfile
import unittest
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
TMP_HOME = tempfile.mkdtemp(prefix="vb_pf_home_")
os.environ["VOLUME_BREATH_HOME"] = TMP_HOME
import core  # noqa: E402
import vb_preflight  # noqa: E402


def row(kind, parent, text):
    u = str(uuid.uuid4())
    r = {"parentUuid": parent, "isSidechain": False, "type": kind, "uuid": u, "timestamp": "2026-01-01T00:00:00.000Z",
         "sessionId": "s", "cwd": "/x", "version": "2.1.281", "message": {"role": kind, "content": text}}
    if kind == "assistant":
        r["message"] = {"role": "assistant", "model": "m", "id": "m" + u[:6], "content": [{"type": "text", "text": text}],
                        "usage": {"input_tokens": 5000, "output_tokens": 30}}
    return u, (json.dumps(r, ensure_ascii=False) + "\n").encode("utf-8")


class Preflight(unittest.TestCase):
    def setUp(self):
        core.set_dialect(core.Dialect())
        self.d = tempfile.mkdtemp(prefix="vb_pf_")
        self.p = os.path.join(self.d, "s.jsonl")
        u1, a = row("user", None, "第一句")
        _, b = row("assistant", u1, "回第一句")
        with open(self.p, "wb") as f:
            f.write(a + b"\x00" * 300 + b"\n" + b"{half\n" + b)
        self.before = open(self.p, "rb").read()

    def test_scan_counts_bad_lines_read_only(self):
        s = vb_preflight.scan_session(self.p)
        self.assertEqual(s["records"], 2)
        self.assertEqual(s["bad"], 2)
        self.assertEqual(s["bad_kinds"].get("全空字节"), 1)
        self.assertEqual(open(self.p, "rb").read(), self.before)

    def test_small_window_wall_room_is_bad(self):
        cfg = {"trigger_tokens": 170000, "window_tokens": 193181, "trigger_auto_reserve": True}
        x = vb_preflight.check("sid-small", self.p, cfg=cfg, plan=False, vol_dir=os.path.join(self.d, "novol"))
        wall = [i for i in x["items"] if i[0] == "墙"][0]
        self.assertEqual(wall[1], "bad")
        self.assertTrue(x["first"])

    def test_big_window_wall_room_ok(self):
        cfg = {"trigger_tokens": 880000, "window_tokens": 1000000, "trigger_auto_reserve": True}
        x = vb_preflight.check("sid-big", self.p, cfg=cfg, plan=False, vol_dir=os.path.join(self.d, "novol"))
        self.assertEqual([i for i in x["items"] if i[0] == "墙"][0][1], "ok")

    def test_first_gate_stops_unreadable_first_breath_only(self):
        empty = os.path.join(self.d, "empty.jsonl")
        with open(empty, "wb") as f:
            f.write(b"\x00" * 50 + b"\n")
        cfg = {"trigger_tokens": 880000, "window_tokens": 1000000, "claude_bin": sys.executable}
        why = vb_preflight.first_gate("sid-empty", empty, "", None, cfg, os.path.join(self.d, "novol"))
        self.assertIn("会话文件", why or "")
        vol = os.path.join(self.d, "vol-has")
        os.makedirs(vol, exist_ok=True)
        with open(os.path.join(vol, "index.jsonl"), "w") as f:
            f.write("{}\n")
        self.assertIsNone(vb_preflight.first_gate("sid-has", empty, "", None, cfg, vol))

    def test_missing_pane_is_bad(self):
        x = vb_preflight.check("sid-pane", self.p, pane="%999999", cfg={"trigger_tokens": 880000}, plan=False)
        self.assertEqual([i for i in x["items"] if i[0] == "递话"][0][1], "bad")


if __name__ == "__main__":
    unittest.main()
