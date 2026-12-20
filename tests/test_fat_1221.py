#!/usr/bin/env python3
"""0.2.31(分支 46tech/fat-estimate-1221): 接回后总量估胖的三处修法——回忆块按字符种类折 token / 思考块按自己的 token 扣 / 接回后核用量取分界线后头一次真请求. 只用假数据, 全在临时目录."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import config  # noqa: E402
import core  # noqa: E402
import engine  # noqa: E402
import vb_session  # noqa: E402

CFG = dict(config.DEFAULTS)


class OldDefaults(unittest.TestCase):
    """0.2.32 起配置缺省是 cjk/tokens/first; 这里钉死 core 模块级老值(别的单测应用过配置会把全局改掉)."""
    def setUp(self):
        for k, v in (("TOKEN_ESTIMATOR", "flat"), ("THINK_DEDUCT", "share")):
            pt = mock.patch.object(core, k, v)
            pt.start()
            self.addCleanup(pt.stop)


class Estimator(OldDefaults):
    def test_config_defaults_are_new_since_0232(self):
        self.assertEqual(config.DEFAULTS["token_estimator"], "cjk")
        self.assertEqual(config.DEFAULTS["think_deduct"], "tokens")
        self.assertEqual(config.DEFAULTS["verify_usage"], "first")

    def test_core_module_defaults_unchanged(self):
        self.assertEqual(core.TOKEN_ESTIMATOR, "flat")
        self.assertEqual(core.THINK_DEDUCT, "share")
        self.assertEqual(core.est_tokens("一二三四五六七八九十"), 8)             # 老样子: 字数×0.8

    def test_class_weights(self):
        self.assertEqual(core.est_text_tokens(""), 0)
        self.assertEqual(core.est_text_tokens("汉" * 100), 128)                   # 汉字 1.28
        self.assertEqual(core.est_text_tokens("a" * 100), 37)                     # 英数 0.37
        self.assertEqual(core.est_text_tokens("." * 100), 88)                     # ASCII 标点 0.88
        self.assertEqual(core.est_text_tokens(" \n\t" * 50), 0)                   # 空白 0
        self.assertEqual(core.est_text_tokens("，。！" * 10), int(30 * 1.28))      # 全角标点算汉字档
        self.assertEqual(core.est_text_tokens("😀" * 10), 40)                     # 其他 4.0

    def test_mixed_text_between_pure_cases(self):
        t = "汉字abc, 12 个"
        v = core.est_text_tokens(t)
        self.assertGreater(v, core.est_text_tokens("abc"))
        self.assertLess(v, core.est_text_tokens("汉" * len(t)))

    def test_est_tokens_switch(self):
        txt = "中文" * 500 + "english " * 100
        flat = core.est_tokens(txt)
        with mock.patch.object(core, "TOKEN_ESTIMATOR", "cjk"):
            cjk = core.est_tokens(txt)
        self.assertEqual(flat, int(len(txt) * 0.8))
        self.assertEqual(cjk, core.est_text_tokens(txt))
        self.assertGreater(cjk, flat)          # 中文多的文本, flat 少估

    def test_recall_uses_switch(self):
        txt = "回忆" * 1000
        rec = {"message": {"content": txt}, "summary": True}
        sess = types_ns(recs={"s": {"summary": True}}, record=lambda u: rec)
        with mock.patch.object(core, "TOKEN_ESTIMATOR", "cjk"):
            got = core.estimate_recall(sess, ["s"])
        self.assertEqual(got, core.est_text_tokens(txt) + core.NEW_VOL_TOKENS)
        self.assertEqual(core.estimate_recall(sess, ["s"]), int(len(txt) * 0.8) + core.NEW_VOL_TOKENS)


def types_ns(**kw):
    import types
    return types.SimpleNamespace(**kw)


class ThinkDeduct(OldDefaults):
    RECS = [{"chars": 100}, {"chars": 200, "think": 150, "think_t": 30}, {"chars": 50, "think": 50, "think_t": 5}, {"chars": 80, "drop": "pack", "think": 10}]
    EST = [10.0, 40.0, 8.0, 30.0]

    def test_share_is_default_and_unchanged(self):
        self.assertEqual(core.keep_estimates(self.RECS, self.EST), [10.0, 10.0, 0.0, 0.0])

    def test_tokens_mode(self):
        with mock.patch.object(core, "THINK_DEDUCT", "tokens"):
            got = core.keep_estimates(self.RECS, self.EST)
        self.assertEqual(got, [10.0, 10.0, 3.0, 0.0])          # 第 2 条: 40-30; 第 3 条: 8-5; 开场包照旧 0

    def test_tokens_mode_never_negative_and_falls_back(self):
        recs = [{"chars": 10, "think": 10, "think_t": 99}, {"chars": 100, "think": 50}]    # 第二条没有 think_t(老记录) → 回到按占比
        with mock.patch.object(core, "THINK_DEDUCT", "tokens"):
            self.assertEqual(core.keep_estimates(recs, [5.0, 40.0]), [0.0, 20.0])

    def test_count_thinking_still_wins(self):
        with mock.patch.object(core, "THINK_DEDUCT", "tokens"), mock.patch.object(core, "COUNT_THINKING", True):
            self.assertEqual(core.keep_estimates(self.RECS, self.EST), [10.0, 40.0, 8.0, 0.0])

    def _asst(self, think, text="好"):
        return {"type": "assistant", "uuid": "u1", "parentUuid": None, "timestamp": "2026-12-21T00:00:00Z",
                "message": {"role": "assistant", "model": "claude-x", "id": "m1", "usage": {},
                            "content": [{"type": "thinking", "thinking": think, "signature": "S" * 50}, {"type": "text", "text": text}]}}

    def test_lean_records_think_t_only_in_tokens_mode(self):
        d = self._asst("let me think about this carefully " * 10)
        self.assertNotIn("think_t", core._lean(d, 0))
        with mock.patch.object(core, "THINK_DEDUCT", "tokens"):
            r = core._lean(d, 0)
        self.assertIn("think", r)
        self.assertEqual(r["think_t"], core.est_text_tokens("let me think about this carefully " * 10))

    def test_english_thinking_deducts_less_than_share(self):
        # 思考块全是英文: 字数占比扣法会把这条估的 token 几乎全扣掉, 按自己的 token 扣只扣一小半
        d = self._asst("english thinking " * 100, text="中" * 300)
        with mock.patch.object(core, "THINK_DEDUCT", "tokens"):
            r = core._lean(d, 0)
        est = [float(r["chars"]) * 0.54]
        share = core.keep_estimates([r], est)[0]
        with mock.patch.object(core, "THINK_DEDUCT", "tokens"):
            tok = core.keep_estimates([r], est)[0]
        self.assertGreater(tok, share)


class ConfigApply(unittest.TestCase):
    def setUp(self):
        self.keep = (core.TOKEN_ESTIMATOR, core.THINK_DEDUCT)

    def tearDown(self):
        core.TOKEN_ESTIMATOR, core.THINK_DEDUCT = self.keep

    def test_apply_and_bad_value_falls_back(self):
        engine.apply_core_config(dict(CFG, token_estimator="cjk", think_deduct="tokens"))
        self.assertEqual((core.TOKEN_ESTIMATOR, core.THINK_DEDUCT), ("cjk", "tokens"))
        engine.apply_core_config(dict(CFG, token_estimator="bogus", think_deduct="bogus"))
        self.assertEqual((core.TOKEN_ESTIMATOR, core.THINK_DEDUCT), ("flat", "share"))
        engine.apply_core_config(dict(CFG))
        self.assertEqual((core.TOKEN_ESTIMATOR, core.THINK_DEDUCT), ("cjk", "tokens"))


def _line(**kw):
    return json.dumps(kw, ensure_ascii=False)


def _asst(i, inp, cr, cc, out, model="claude-x"):
    return _line(type="assistant", uuid=f"a{i}", message={"role": "assistant", "model": model, "id": f"m{i}",
                                                           "usage": {"input_tokens": inp, "cache_read_input_tokens": cr,
                                                                     "cache_creation_input_tokens": cc, "output_tokens": out}, "content": []})


BOUNDARY = _line(type="system", subtype="compact_boundary", uuid="b1")


class FirstUsage(unittest.TestCase):
    def _file(self, lines):
        d = tempfile.mkdtemp(prefix="fat1221_")
        p = os.path.join(d, "s.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        return p

    def test_first_vs_latest(self):
        p = self._file([_asst(0, 2, 800000, 100, 50), BOUNDARY, _line(type="user", uuid="u1"),
                        _asst(1, 2, 12000, 435000, 167), _asst(2, 2, 447000, 600, 146), _asst(3, 2, 460000, 800, 95)])
        self.assertEqual(vb_session.first_usage_after_boundary(p), 2 + 12000 + 435000 + 167)
        self.assertEqual(vb_session.last_usage(p), 2 + 460000 + 800 + 95)

    def test_no_request_after_boundary(self):
        p = self._file([_asst(0, 2, 800000, 100, 50), BOUNDARY])
        self.assertIsNone(vb_session.first_usage_after_boundary(p))
        self.assertIsNone(vb_session.last_usage(p))

    def test_no_boundary_or_missing_file(self):
        p = self._file([_asst(0, 2, 800000, 100, 50)])
        self.assertIsNone(vb_session.first_usage_after_boundary(p))
        self.assertIsNone(vb_session.first_usage_after_boundary("/nonexistent/x.jsonl"))

    def test_only_last_boundary_counts_and_skips_synthetic(self):
        p = self._file([BOUNDARY, _asst(1, 2, 300000, 100, 10), BOUNDARY.replace("b1", "b2"),
                        _asst(2, 0, 0, 0, 5, model="<synthetic>"), _asst(3, 2, 150000, 100, 20)])
        self.assertEqual(vb_session.first_usage_after_boundary(p), 2 + 150000 + 100 + 20)

    def test_works_with_file_bigger_than_first_window(self):
        pad = [_line(type="user", uuid=f"p{i}", message={"role": "user", "content": "填" * 400}) for i in range(1500)]
        p = self._file([BOUNDARY] + pad[:700] + [BOUNDARY.replace("b1", "b2")] + pad[700:] + [_asst(1, 2, 1000, 10, 5), _asst(2, 2, 2000, 10, 5)])
        # 分界线在窗口之外(>300KB 之前): 要自己放大窗口去找; 头一次真请求在分界线后面、也在最后
        self.assertEqual(vb_session.first_usage_after_boundary(p), 2 + 1000 + 10 + 5)


if __name__ == "__main__":
    unittest.main()
