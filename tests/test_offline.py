#!/usr/bin/env python3
"""离线自测: 不调模型、不碰真会话. 用法: python3 tests/test_offline.py  (全部在临时目录里做)"""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import core  # noqa: E402


def rec(uuid, parent, typ, **kw):
    d = {"uuid": uuid, "parentUuid": parent, "type": typ, "isSidechain": False, "timestamp": "2026-01-01T00:00:00.000Z"}
    d.update(kw)
    return json.dumps(d, ensure_ascii=False)


def assistant(uuid, parent, total):
    return rec(uuid, parent, "assistant", message={"role": "assistant", "model": "m1", "id": "msg_" + uuid, "content": [{"type": "text", "text": "ok"}],
                                                    "usage": {"input_tokens": 1, "cache_read_input_tokens": total - 1, "cache_creation_input_tokens": 0}})


class Offline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["VOLUME_BREATH_HOME"] = os.path.join(self.tmp, "vb")
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.tmp, "cc")
        os.makedirs(os.environ["CLAUDE_CONFIG_DIR"])

    def test_config_defaults_and_override(self):
        import config
        c = config.load("/x")
        self.assertEqual(c["banned_words"], [])
        self.assertIsNone(c["todo_book"])
        with open(os.path.join(config.data_dir(), "config.json"), "w") as f:
            json.dump({"trigger_tokens": 60000, "nonsense": 1}, f)
        c = config.load("/x")
        self.assertEqual(c["trigger_tokens"], 60000)
        self.assertEqual(c["_unknown"], ["nonsense"])

    def test_last_usage_and_legacy(self):
        import hook
        p = os.path.join(self.tmp, "s.jsonl")
        with open(p, "w") as f:
            f.write("\n".join([rec("a", None, "user", message={"role": "user", "content": "hi"}), assistant("b", "a", 12345)]) + "\n")
        self.assertEqual(hook.last_usage(p), 12345)
        self.assertEqual(hook.legacy_compactions(p), 0)
        with open(p, "a") as f:
            f.write(rec("c", "b", "system", subtype="compact_boundary", compactMetadata={}) + "\n")
        self.assertIsNone(hook.last_usage(p))
        self.assertEqual(hook.legacy_compactions(p), 1)

    def test_summary_found_after_attachments(self):
        import core
        p = os.path.join(self.tmp, "s.jsonl")
        lines = [rec("b0", None, "system", subtype="compact_boundary", compactMetadata={"trigger": "auto"}),
                 rec("t1", "b0", "attachment", attachment={"type": "x", "text": "a"}),
                 rec("t2", "t1", "attachment", attachment={"type": "x", "text": "b"}),
                 rec("s1", "t2", "user", isCompactSummary=True, message={"role": "user", "content": "This session is being continued from a previous conversation that ran out of context. The summary below covers the earlier portion of the conversation.\n\nSummary:\nx"}),
                 rec("u1", "s1", "user", message={"role": "user", "content": "[2026-01-01 10:00] hello"})]
        with open(p, "w") as f:
            f.write("\n".join(lines) + "\n")
        s = core.Session(p)
        ch = s.chain()
        self.assertEqual(core.first_content_pos(s, ch), 4)

    def test_status_command_through_hook(self):
        env = dict(os.environ)
        d = {"session_id": "sid-test", "transcript_path": os.path.join(self.tmp, "none.jsonl"), "cwd": self.tmp, "prompt": "/volume-breath:status"}
        r = subprocess.run([sys.executable, os.path.join(ROOT, "lib", "hook.py"), "prompt"], input=json.dumps(d), capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0)
        self.assertIn("block", r.stdout)

    def test_inner_calls_are_ignored(self):
        env = dict(os.environ, VOLUME_BREATH_INNER="1")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "lib", "hook.py"), "stop"], input="{}", capture_output=True, text=True, env=env)
        self.assertEqual(r.stdout, "")

    def test_quiz_importable(self):
        import quiz
        self.assertTrue(callable(quiz.run_quiz))




def five_cols(c3):
    C = core.COLS
    return f"{C[0]}\n本卷无\n\n{C[1]}\n本卷无\n\n{C[2]}\n{c3}\n\n{C[3]}\n本卷无\n\n{C[4]}\n本卷无"


class Sync1124(unittest.TestCase):
    """离线回归测试: 几处已修的问题."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["VOLUME_BREATH_HOME"] = os.path.join(self.tmp, "vb")
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.tmp, "cc")
        os.makedirs(os.environ["CLAUDE_CONFIG_DIR"], exist_ok=True)

    # 1. 中文和字母数字之间的空格不算
    def test_norm_ignores_space_between_cjk_and_alnum(self):
        self.assertEqual(core.norm("审计 2"), core.norm("审计2"))
        self.assertEqual(core.norm("做了 3 件事"), core.norm("做了3件事"))
        self.assertEqual(core.norm("用 Python 写"), core.norm("用Python写"))
        self.assertEqual(core.norm("  两头空白  "), "两头空白")

    def test_norm_keeps_space_between_english_words(self):
        self.assertNotEqual(core.norm("I am now here"), core.norm("I am nowhere"))
        self.assertEqual(core.norm("I  am   here"), "I am here")

    def test_corpus_finds_quote_that_model_spaced_out(self):
        c = core.Corpus([("2026-11-10 10:00", "今天做完审计2和迁移")])
        self.assertTrue(c.find("审计 2 和迁移", hers_only=True))
        self.assertTrue(core.Corpus([("2026-11-10 10:00", "今天做完审计 2 和迁移")]).find("审计2和迁移", hers_only=True))

    def test_l4_accepts_spaced_quote(self):
        c = core.Corpus([("2026-11-10 10:00", "审计2要先做")])
        ok, bad = core.check_l4("- 2026-11-10 10:00 「审计 2 要先做」", c)
        self.assertEqual((len(ok), len(bad)), (1, 0))

    # 3. 起点以前的日段判红
    def test_early_days(self):
        body = five_cols("2026-10-06\n- 22:00 [推测] 复述旧卷\n2026-11-09\n- 23:00 [推测] 前一天的夜\n2026-11-10\n- 00:30 [推测] 正文")
        self.assertEqual(core.early_days(body, "2026-11-10 00:10"), ["2026-10-06"])
        self.assertEqual(core.early_days(five_cols("2026-11-09\n- 23:00 [推测] x\n2026-11-10\n- 01:00 [推测] y"), "2026-11-10 00:10"), [])

    def test_check_body_reds_early_days_only_when_start_given(self):
        body = five_cols("2026-10-06\n- 22:00 [推测] 复述旧卷\n2026-11-10\n- 00:30 [推测] 正文")
        corpus = core.Corpus([])
        self.assertTrue(core.check_body(body, corpus, 20000, require_tags=True)["ok"])
        rep = core.check_body(body, corpus, 20000, require_tags=True, start_local="2026-11-10 00:10")
        self.assertFalse(rep["ok"])
        self.assertTrue(any("起点" in r and "2026-10-06" in r for r in rep["reasons"]))
        good = five_cols("2026-11-10\n- 00:30 [推测] 正文")
        self.assertTrue(core.check_body(good, corpus, 20000, require_tags=True, start_local="2026-11-10 00:10")["ok"])

    def _run_with_session(self, ts):
        path = os.path.join(self.tmp, "s.jsonl")
        lines = [rec("u1", None, "user", message={"role": "user", "content": "hi"}, timestamp=ts),
                 assistant("a1", "u1", 1000)]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        r = object.__new__(core.Run)
        r.sess = core.Session(path)
        r.plan_chain = ["u1", "a1"]
        r.p = {"head_pos": 2}
        r.fork = {"fkept": []}
        r.dir = os.path.join(self.tmp, "run")
        os.makedirs(r.dir)
        return r

    def test_stage_new_volume_stops_on_early_days(self):
        r = self._run_with_session("2026-11-10T08:00:00.000Z")
        body = five_cols("2026-10-06\n- 22:00 [推测] 复述旧卷\n2026-11-10\n- 10:00 [推测] 正文")
        with self.assertRaises(core.Stop) as cm:
            r.stage_new_volume(body)
        self.assertIn("2026-10-06", str(cm.exception))
        self.assertTrue(os.path.exists(os.path.join(r.dir, "summary_rejected.txt")))

    # 4. 照原话改的回合缺省 2
    def test_fix_rounds_default_is_two(self):
        import config
        self.assertEqual(core.FIX_ROUNDS, 2)
        self.assertEqual(config.load()["fix_rounds"], 2)

    # 2. 接线防抢跑
    def _engine(self, settle=0, grace=2.0):
        import engine
        path = os.path.join(self.tmp, "t.jsonl")
        with open(path, "w") as f:
            f.write("x\n")
        e = object.__new__(engine.Engine)
        e.cfg = {"graft_settle_s": settle, "grace_s": grace}
        e.pane, e.path, e.logs = "%0", path, []
        e.log = e.logs.append
        return engine, e, path

    def _patch(self, engine, idle=True, grow_path=None):
        sleeps = []
        old = (engine.idle_clean, engine.time.sleep)

        def fake_sleep(n):
            sleeps.append(n)
            if grow_path:
                with open(grow_path, "a") as f:
                    f.write("more\n")
        engine.idle_clean = lambda pane: (idle, {})
        engine.time.sleep = fake_sleep
        self.addCleanup(lambda: (setattr(engine, "idle_clean", old[0]), setattr(engine.time, "sleep", old[1])))
        return sleeps

    def test_settled_when_idle_and_file_still(self):
        engine, e, _ = self._engine()
        self._patch(engine)
        self.assertTrue(e.settled())

    def test_not_settled_when_file_grows_during_grace(self):
        engine, e, path = self._engine()
        self._patch(engine, grow_path=path)
        self.assertFalse(e.settled())
        self.assertTrue(any("还在长" in m for m in e.logs))

    def test_not_settled_when_screen_busy(self):
        engine, e, _ = self._engine()
        self._patch(engine, idle=False)
        self.assertFalse(e.settled())

    def test_settle_wait_comes_first_and_default_is_zero(self):
        import config
        self.assertEqual(config.load()["graft_settle_s"], 0)
        engine, e, _ = self._engine(settle=25)
        sleeps = self._patch(engine)
        self.assertTrue(e.settled())
        self.assertEqual(sleeps[0], 25.0)
        self.assertEqual(sleeps[1], 2.0)

    # 5. 【呼吸·开始】提示: 要等对方明说才接
    def test_start_message_waits_for_explicit_go_when_confirming(self):
        import hook
        cfg = {"trigger_tokens": 600000, "confirm_before_graft": True}
        m = hook.start_message(700000, cfg, "tmux")
        self.assertIn("/volume-breath:go", m)
        self.assertIn("才接回", m)
        self.assertNotIn("自动接回", m)

    def test_start_message_auto_when_not_confirming(self):
        import hook
        cfg = {"trigger_tokens": 600000, "confirm_before_graft": False}
        self.assertIn("自动接回", hook.start_message(700000, cfg, "tmux"))
        self.assertIn("--resume", hook.start_message(700000, cfg, "manual"))

    # 6. 禁词表走配置, 缺省空
    def test_banned_words_default_empty_and_configurable(self):
        import config
        self.assertEqual(core.BANNED, ())
        self.assertEqual(config.load()["banned_words"], [])
        body = five_cols("2026-11-10\n- 00:30 [推测] 这里有雷词")
        corpus = core.Corpus([])
        self.assertTrue(core.check_body(body, corpus, 20000, require_tags=True)["ok"])
        core.BANNED = ("雷词",)
        try:
            rep = core.check_body(body, corpus, 20000, require_tags=True)
        finally:
            core.BANNED = ()
        self.assertFalse(rep["ok"])
        self.assertTrue(any("禁词" in r and "雷词" in r for r in rep["reasons"]))

    def test_no_hardcoded_banned_word_anywhere_in_repo(self):
        bad = "用" + "户"
        hits = []
        for dp, dn, fn in os.walk(ROOT):
            dn[:] = [d for d in dn if d not in (".git", "__pycache__")]
            for f in fn:
                try:
                    if bad in open(os.path.join(dp, f), encoding="utf-8").read():
                        hits.append(os.path.join(dp, f))
                except (UnicodeDecodeError, OSError):
                    pass
        self.assertEqual(hits, [])


class NightSpanCap(unittest.TestCase):
    """同一夜(隔不到 DAY_GAP_H 的一串卷)从头到尾超 NIGHT_SPAN_MAX_H 小时就切开."""
    BASE = datetime.datetime(2026, 11, 10, 0, 0)

    def ents(self, spec):
        """spec: [(起始小时偏移, 结束小时偏移)] -> 卷条目, 卷号从 1 起."""
        f = lambda h: (self.BASE + datetime.timedelta(hours=h)).strftime("%Y-%m-%d %H:%M")   # noqa: E731
        return [{"vol": i, "her_first": f(a), "her_last": f(b), "start_iso": f(a), "end_iso": f(b)} for i, (a, b) in enumerate(spec, 1)]

    def chain(self, n, length, gap):
        spec, t = [], 0.0
        for _ in range(n):
            spec.append((t, t + length))
            t += length + gap
        return self.ents(spec)

    def segs_of(self, es):
        return core.night_segments(es)

    def seg_spans(self, es, segs):
        out = {}
        for e in es:
            a, b = core._her_bounds(e)
            lo, hi = out.get(segs[e["vol"]], (a, b))
            out[segs[e["vol"]]] = (min(lo, a), max(hi, b))
        return [(hi - lo).total_seconds() / 3600 for lo, hi in out.values()]

    def test_const(self):
        self.assertEqual(core.NIGHT_SPAN_MAX_H, 24.0)

    def test_chain_within_cap_is_not_cut(self):
        es = self.chain(3, 7.5, 0.5)                       # 总 23.5 小时
        self.assertEqual(set(self.segs_of(es).values()), {0})
        es = self.chain(3, 7.75, 0.5)                      # 刚好 24.25 -> 超了
        self.assertEqual(len(set(self.segs_of(es).values())), 2)

    def test_exactly_24_hours_is_not_cut(self):
        es = self.ents([(0, 11.75), (12.25, 24)])
        self.assertEqual(set(self.segs_of(es).values()), {0})

    def test_48h_chain_with_only_30min_gaps_is_cut(self):
        es = self.chain(5, 9.0, 0.5)                       # 总 47 小时, 空当都只有 30 分钟
        segs = self.segs_of(es)
        self.assertGreater(len(set(segs.values())), 1)
        for a, b in zip(es, es[1:]):                       # 原来每个接缝都算同一夜
            self.assertTrue(core.same_night(a, b))
        self.assertTrue(all(h <= 24 for h in self.seg_spans(es, segs)), self.seg_spans(es, segs))

    def test_cut_goes_to_longest_gap_in_middle_half_not_at_the_edges(self):
        # 总 0–40 小时; 掐头去尾各 10 小时, 中段 10–30. 接缝: 6|9.5(3.5h, 在头上) 15|15.5(0.5h) 24|26(2h) 32|33(1h, 在尾上)
        es = self.ents([(0, 6), (9.5, 15), (15.5, 24), (26, 32), (33, 40)])
        segs = self.segs_of(es)
        self.assertEqual(segs, {1: 0, 2: 0, 3: 0, 4: 1, 5: 1})      # 切在中段最长的 2 小时空当, 不切头上 3.5 小时那个

    def test_tie_takes_gap_closest_to_midpoint(self):
        es = self.chain(6, 7.0, 0.5)                       # 总 44.5 小时, 5 个接缝空当一样长, 正中那个在 3|4
        segs = self.segs_of(es)
        self.assertEqual([segs[v] for v in range(1, 7)], [0, 0, 0, 1, 1, 1])

    def test_recursion_until_every_piece_fits(self):
        es = self.chain(20, 5.0, 0.5)                      # 总 109.5 小时
        segs = self.segs_of(es)
        spans = self.seg_spans(es, segs)
        self.assertGreaterEqual(len(spans), 5)
        self.assertTrue(all(h <= 24 for h in spans), spans)

    def test_must_cut_even_when_no_gap_in_middle_half(self):
        # 总 30 小时, 接缝都挤在头上(1.25 / 2.25 小时处), 中段 7.5–22.5 一个接缝都没有 -> 照样得切, 切最靠中点的
        es = self.ents([(0, 1), (1.5, 2), (2.5, 30)])
        segs = self.segs_of(es)
        self.assertEqual(segs, {1: 0, 2: 0, 3: 1})

    def test_single_oversize_volume_cannot_be_cut(self):
        es = self.ents([(0, 40)])
        self.assertEqual(self.segs_of(es), {1: 0})

    def test_day_gap_still_breaks_chains_and_each_chain_is_judged_alone(self):
        es = self.ents([(0, 5), (5.5, 10), (20, 25), (25.5, 30)])     # 10|20 隔 10 小时 = 两夜, 各自只有 10 / 10 小时
        self.assertEqual(set(self.segs_of(es).values()), {0})

    def test_same_night_respects_segs(self):
        es = self.chain(6, 7.0, 0.5)
        segs = self.segs_of(es)
        self.assertTrue(core.same_night(es[2], es[3]))                   # 不带 segs 还是老行为
        self.assertFalse(core.same_night(es[2], es[3], core.DAY_GAP_H, segs))
        self.assertTrue(core.same_night(es[1], es[2], core.DAY_GAP_H, segs))

    def test_missing_times_leave_chain_alone(self):
        es = self.chain(5, 9.0, 0.5)
        del es[2]["her_first"], es[2]["start_iso"], es[2]["end_iso"]
        self.assertEqual(set(core.night_segments(es).values()), {0})

    def test_eye_idx_only_may_stop_at_cap_seam(self):
        arch = self.chain(6, 7.0, 0.5)                                  # 整串同一夜
        self.assertEqual(core.eye_idx_only(arch, 2), ([], True))         # 老行为: 一卷都不降
        segs = self.segs_of(arch)
        self.assertEqual(core.eye_idx_only(arch, 2, core.DAY_GAP_H, segs), ([1, 2, 3], True))   # 线挪到封顶的切口
        self.assertEqual(core.eye_idx_only(arch, 3, core.DAY_GAP_H, segs), ([1, 2, 3], False))  # 本来就落在切口上, 不用挪


    def idx_segs(self):
        return ["2026-03-01 夜里把备份脚本重写了一遍，先拆开再合上", "又跑了一回，通过了", "---",
                "2026-03-02 换了新的配置文件，旧的留着没删", "（只有推测）", "把路径改成相对路径，再测一回"]

    def test_check_idx_ok_and_render(self):
        import core
        segs = self.idx_segs()
        rows, why = core.check_idx("段1-2 · 重写备份脚本并跑通\n段4 · 换新配置\n段6 · 路径改相对", segs)
        self.assertEqual(why, [])
        out = core.render_idx(rows, segs, 3)
        lines = out.strip().split("\n")
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("- 2026-03-01 · 重写备份脚本并跑通（段1-2） · 卷3第1段 · archive/vol_0003.md"))
        self.assertTrue(lines[2].startswith("- 2026-03-02 · 路径改相对 · 卷3第6段"))
        self.assertTrue(all(core.arch_ptr(3) in l and core.PTR_RE.search(l) for l in lines))

    def test_check_idx_reasons(self):
        import core
        segs = self.idx_segs()
        self.assertTrue(core.check_idx("段1-9 · 越界", segs)[1])
        self.assertTrue(any("重叠" in w for w in core.check_idx("段1-2 · 甲\n段2-4 · 乙\n段6 · 丙", segs)[1]))
        self.assertTrue(any("没有哪一行管到" in w for w in core.check_idx("段1-2 · 甲\n段4 · 乙", segs)[1]))
        self.assertTrue(any("超了" in w for w in core.check_idx("段1-6 · " + "长" * 41, segs)[1]))
        self.assertTrue(core.check_idx("随便写点什么", segs)[1])
        many = [f"段{i} · 件{i}" for i in range(1, 14)]
        self.assertTrue(any("行" in w for w in core.check_idx("\n".join(many), [f"2026-03-01 第{i}件事情发生了" for i in range(1, 14)])[1]))
        core.BANNED = ("雷词",)
        try:
            self.assertTrue(any("禁词" in w for w in core.check_idx("段1-2 · 有雷词\n段4 · 乙\n段6 · 丙", segs)[1]))
        finally:
            core.BANNED = ()
        rows, why = core.check_idx("段3 · 只有分隔线\n段1-2 · 甲\n段4-6 · 乙", segs)
        self.assertEqual((len(rows), why), (2, []))

    def test_mech_idx_skips_trivial(self):
        import core
        out = core.mech_idx(self.idx_segs(), 3).strip().split("\n")
        self.assertEqual(len(out), 4)
        self.assertTrue(all("卷3第" in l and "archive/vol_0003.md" in l for l in out))
        self.assertEqual(core.mech_idx(["---"], 3), "")

    def test_make_idx_retry_then_model(self):
        import core
        segs, seen = self.idx_segs(), []
        replies = ["段1 · 只写了一段", "段1-2 · 甲\n段4 · 乙\n段6 · 丙"]

        def runner(tag, user):
            seen.append(user)
            return {"ok": True, "text": replies[len(seen) - 1]}
        r = core.make_idx(runner, segs, 3, "x 至 y", fix_rounds=2)
        self.assertEqual((r["by"], r["attempts"], r["n_lines"]), ("model", 2, 3))
        self.assertIn("你上一回写的目录没收", seen[1])

    def test_make_idx_falls_back_to_mech(self):
        import core
        segs, logs = self.idx_segs(), []
        r = core.make_idx(lambda tag, user: {"ok": True, "text": "乱写"}, segs, 3, "x 至 y", fix_rounds=2, log=logs.append)
        self.assertEqual((r["by"], r["attempts"]), ("mech", 3))
        self.assertEqual(r["idx"], core.mech_idx(segs, 3))
        r2 = core.make_idx(lambda tag, user: {"ok": False, "error": "拦了"}, segs, 3, "x 至 y", fix_rounds=1)
        self.assertEqual((r2["by"], r2["attempts"]), ("mech", 2))
        self.assertEqual(core.make_idx(lambda t, u: {"ok": True, "text": ""}, ["---"], 3, "x", fix_rounds=1)["by"], "none")


if __name__ == "__main__":
    unittest.main(verbosity=2)
