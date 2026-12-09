#!/usr/bin/env python3
"""0.2.13: notify_cmd —— 每回呼吸三步(开始 / 回忆写好 / 接回成功或没成)各通知一次, 最多三张, 不拖呼吸, 出错不拦. 只用假命令和临时目录."""
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import config  # noqa: E402
import engine  # noqa: E402


def fake(cmd, label=None):
    tmp = tempfile.mkdtemp()
    out = os.path.join(tmp, "out.txt")
    logs = []
    e = types.SimpleNamespace(cfg={"notify_cmd": [c.replace("OUT", out) for c in cmd] if cmd else None, "notify_label": label},
                              sid="abcdef12-0000", dir="/runs/x", log=logs.append)
    e.notify = types.MethodType(engine.Engine.notify, e)
    e.notify_flush = types.MethodType(engine.Engine.notify_flush, e)
    return e, out, logs


class Notify(unittest.TestCase):
    def test_default_off(self):
        self.assertIsNone(config.DEFAULTS["notify_cmd"])
        e, out, _ = fake(None)
        self.assertFalse(e.notify("开始", "x"))

    def test_three_steps_once_each(self):
        e, out, logs = fake(["sh", "-c", 'printf "%s\\n" "$0" >> OUT', "{text}"], label="测试窗")
        self.assertTrue(e.notify("开始", "开始呼吸了。"))
        self.assertFalse(e.notify("开始", "again"))
        self.assertTrue(e.notify("回忆写好", "新卷写好了。"))
        self.assertTrue(e.notify("接回成功", "接回成功了。"))
        self.assertFalse(e.notify("没成", "之后又失败"))      # 结果这一格只占一张
        e.notify_flush()
        lines = open(out, encoding="utf-8").read().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("【呼吸·开始】测试窗：开始呼吸了。run 目录 /runs/x", lines)

    def test_default_label_is_sid_prefix(self):
        e, out, _ = fake(["sh", "-c", 'printf "%s" "$0" > OUT', "{text}"])
        e.notify("开始", "x"); e.notify_flush()
        self.assertIn("abcdef12", open(out, encoding="utf-8").read())

    def test_broken_command_does_not_raise(self):
        e, out, logs = fake(["/no/such/cmd", "{text}"])
        self.assertTrue(e.notify("开始", "x")); e.notify_flush()
        self.assertTrue(any("没发出去" in l for l in logs))


if __name__ == "__main__":
    unittest.main()
