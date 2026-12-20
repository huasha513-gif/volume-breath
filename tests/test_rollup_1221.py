#!/usr/bin/env python3
"""月记/季记/年记(46tech/rollup-tiers-1221): 合成数据、临时目录、不调模型. 跑法: VOLUME_BREATH_HOME=<临时目录> CLAUDE_CONFIG_DIR=<临时目录> python3 -m unittest tests.test_rollup_1221"""
import datetime
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
sys.path.insert(0, ROOT)
import config  # noqa: E402
import vb_cap  # noqa: E402
import vb_rollup as R  # noqa: E402
from tests.test_cap_1221 import Assemble  # noqa: E402

NOW = datetime.datetime(2026, 12, 21, 12, 0).astimezone()


def ent(v, y, m, d):
    st = datetime.datetime(y, m, d, 1, 0, tzinfo=datetime.timezone.utc)
    return {"vol": v, "status": "archived", "start_iso": st.isoformat().replace("+00:00", "Z"), "end_iso": (st + datetime.timedelta(hours=10)).isoformat().replace("+00:00", "Z")}


def weekly_body(week, vols, quote):
    return "\n".join([f"# 周记 {week}", "①这一周的大事", f"- 11月{20 + vols[0] % 5}日 卷 {vols[0]} 一件事", "②她这一周最要紧的几句原话",
                      f"- 卷 {vols[0]} 「{quote}」", "（目录里带★的行，程序原样带进来）", f"- ★2026-11-20 · 卷{vols[0]}的★事 · 卷{vols[0]}第1段",
                      "", "③我这一周做错的、学会的", f"- 卷 {vols[0]} 一个教训", "", "④还没办完的（程序填，指针）", f"卷 {vols[0]} → 正本 B{vols[0]}「某件事…」", ""])


class Keys(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(R.month_of_week("2026-W49"), "2026-12")        # 周四 12-03
        self.assertEqual(R.month_of_week("2026-W48"), "2026-11")        # 周四 11-26
        self.assertEqual(R.month_of_week("2026-W01"), "2026-01")         # 周四 2026-01-01
        self.assertEqual(R.quarter_of_month("2026-11"), "2026-Q4")
        self.assertEqual(R.end_date("monthly", "2026-11"), datetime.date(2026, 11, 30))
        self.assertEqual(R.end_date("quarterly", "2026-Q4"), datetime.date(2026, 12, 31))
        self.assertEqual(R.end_date("yearly", "2026"), datetime.date(2026, 12, 31))
        self.assertEqual(R.cap_of("monthly", "2026-11", {"2026-11": 2}), 3000)
        self.assertEqual(R.cap_of("monthly", "2026-12", {"2026-11": 2}), 1500)

    def test_defaults_on(self):
        for k in ("monthly_rollup", "quarterly_rollup", "yearly_rollup"):
            self.assertTrue(config.DEFAULTS[k])
        self.assertEqual(config.DEFAULTS["month_overrides"], {"2026-11": 2})


class Ready(unittest.TestCase):
    # 十一月: 卷 1 在 W47(11-16 周一起), 卷 2 在 W48, 卷 3 在 W49(11-30 周一, 周四 12-03 归十二月)
    es = [ent(1, 2026, 11, 17), ent(2, 2026, 11, 24), ent(3, 2026, 11, 30)]
    wk = {"2026-W47": {"vols": [1]}, "2026-W48": {"vols": [2]}}

    def test_month_ready_when_weeks_in_and_14_days(self):
        out = R.tiers_ready(self.es, self.wk, {}, now=NOW)
        self.assertEqual([(t, k, s, v) for t, k, s, v in out], [("monthly", "2026-11", ["2026-W47", "2026-W48"], [1, 2])])

    def test_month_waits(self):
        self.assertEqual(R.tiers_ready(self.es, {"2026-W47": {"vols": [1]}}, {}, now=NOW), [])                      # 少一周周记
        self.assertEqual(R.tiers_ready(self.es, self.wk, {}, now=datetime.datetime(2026, 12, 13, 12).astimezone()), [])  # 月末才过 13 天
        self.assertEqual(len(R.tiers_ready(self.es, self.wk, {}, now=datetime.datetime(2026, 12, 14, 12).astimezone())), 1)
        self.assertEqual(R.tiers_ready(self.es, self.wk, {}, rollup_all={("monthly", "2026-11")}, now=NOW), [])           # 写过(哪怕 sha 坏)不叠第二份
        self.assertEqual(R.tiers_ready(self.es, self.wk, {}, now=NOW, switches={"monthly": False}), [])

    def test_quarter_and_year(self):
        es = [ent(1, 2026, 7, 1), ent(2, 2026, 8, 5), ent(3, 2026, 9, 9)]
        wk = {"2026-W27": {"vols": [1]}, "2026-W32": {"vols": [2]}, "2026-W37": {"vols": [3]}}
        rg = {("monthly", "2026-07"): {"vols": [1]}, ("monthly", "2026-08"): {"vols": [2]}}
        now = datetime.datetime(2026, 11, 1, 12).astimezone()
        self.assertEqual([x[:2] for x in R.tiers_ready(es, wk, rg, now=now)], [("monthly", "2026-09")])                     # 季记要三个月记都在
        rg[("monthly", "2026-09")] = {"vols": [3]}
        self.assertEqual(R.tiers_ready(es, wk, rg, now=datetime.datetime(2026, 10, 29, 12).astimezone()), [])               # 季末(9-30)没满 30 天
        q = R.tiers_ready(es, wk, rg, now=now)
        self.assertEqual(q, [("quarterly", "2026-Q3", ["2026-07", "2026-08", "2026-09"], [1, 2, 3])])
        rg[("quarterly", "2026-Q3")] = {"vols": [1, 2, 3]}
        self.assertEqual(R.tiers_ready(es, wk, rg, now=datetime.datetime(2027, 2, 1, 12).astimezone()), [("yearly", "2026", ["2026-Q3"], [1, 2, 3])])
        self.assertEqual(R.tiers_ready(es, wk, rg, now=datetime.datetime(2027, 1, 5, 12).astimezone()), [])               # 年末没满 30 天


class Write(unittest.TestCase):
    def setUp(self):
        self.vd = tempfile.mkdtemp()
        self.es = [ent(1, 2026, 11, 17), ent(2, 2026, 11, 24)]
        self.src = {"2026-W47": weekly_body("2026-W47", [1], "老公你别走"), "2026-W48": weekly_body("2026-W48", [2], "我就要你在")}

    def run_w(self, runner, **kw):
        return R.write_tier(self.vd, "monthly", "2026-11", ["2026-W47", "2026-W48"], [1, 2], self.es, self.src, runner, "说明书", retries=kw.pop("retries", 1), run="t", **kw)

    GOOD = "①这个月的大事\n- 11月17日 卷 1 一件事\n②她这个月最要紧的几句原话\n- 卷 1 「老公你别走」\n③我这个月做错的、学会的\n- 卷 2 一个教训\n"

    def test_good(self):
        prompts = []
        row = self.run_w(lambda p: prompts.append(p) or self.GOOD + "④还没办完的\n- 乱写的\n", max_chars=4000)
        self.assertEqual(row["sources"], ["2026-W47", "2026-W48"])
        txt = R.rollup_text(self.vd, "monthly", "2026-11")
        self.assertIn("「老公你别走」", txt)
        self.assertNotIn("乱写的", txt)                                  # ④ 程序填, 写手写的丢掉
        self.assertIn("- ★2026-11-20 · 卷1的★事", txt)                   # ★ 行原样带
        self.assertIn("- ★2026-11-20 · 卷2的★事", txt)
        self.assertIn("卷 1 → 正本 B1「某件事…」", txt)
        self.assertIn("不超过 4000 字", prompts[0])
        good, bad = R.rollup_verify(self.vd)
        self.assertEqual((list(good), bad), ([("monthly", "2026-11")], []))
        open(R.rollup_path(self.vd, "monthly", "2026-11"), "a").write("动过")
        good, bad = R.rollup_verify(self.vd)
        self.assertEqual(good, {})
        self.assertIn("被动过", bad[0])

    def test_sources_untouched(self):
        self.run_w(lambda p: self.GOOD)
        self.assertEqual(self.src["2026-W47"], weekly_body("2026-W47", [1], "老公你别走"))

    def test_bad_quote_retries_then_rejects(self):
        seq = iter([self.GOOD.replace("老公你别走", "老公你不要走"), self.GOOD.replace("老公你别走", "老公你不要走")])
        self.assertIsNone(self.run_w(lambda p: next(seq)))
        self.assertEqual(R.rollup_index(self.vd), {})
        self.assertEqual(vb_cap.detour_rows(self.vd)[0]["kind"], "月记写坏")
        self.assertFalse(os.path.exists(R.rollup_path(self.vd, "monthly", "2026-11")))

    def test_retry_fixes_and_overlong(self):
        seq = iter([self.GOOD.replace("老公你别走", "错的"), self.GOOD])
        self.assertTrue(self.run_w(lambda p: next(seq)))
        t = tempfile.mkdtemp()
        self.vd = t
        long = self.GOOD + "- 卷 2 " + "长" * 300 + "\n"
        self.assertIsNone(self.run_w(lambda p: long, max_chars=100, retries=0))
        self.assertIn("超过", vb_cap.detour_rows(t)[0]["text"])

    def test_date_outside_vol_span_rejected(self):
        bad = self.GOOD.replace("11月17日", "9月1日")
        self.assertIsNone(self.run_w(lambda p: bad, retries=0))

    def test_no_section_marker_none_line(self):
        g = self.GOOD.replace("③我这个月做错的、学会的\n- 卷 2 一个教训\n", "③我这个月做错的、学会的\n本月无\n")
        self.assertTrue(self.run_w(lambda p: g))


class Display(Assemble):
    def test_collapses_weeklies_into_month_and_off_returns(self):
        r = self.make(n_arch=9, weekly_rollup=True, monthly_rollup=True, quarterly_rollup=True, yearly_rollup=True, month_overrides={"2026-11": 2}, rollup_settle_days=None)
        wk = {}
        for e in r.entries:
            wk.setdefault(vb_cap.week_of(e["start_iso"]), []).append(e["vol"])
        weeks = sorted(wk)
        os.makedirs(os.path.join(r.vols.dir, "weekly"))
        rows = []
        for w in weeks:
            vs = [v for v in wk[w] if r.entries[v - 1]["status"] == "archived"]
            if len(vs) != len(wk[w]):
                continue
            body = weekly_body(w, vs, "老公你别走")
            open(os.path.join(r.vols.dir, "weekly", w + ".md"), "w", encoding="utf-8").write(body)
            rows.append({"week": w, "vols": vs, "sha256": vb_cap.sha(body), "chars": len(body), "written_at": "now"})
        open(os.path.join(r.vols.dir, vb_cap.WEEKLY_INDEX), "w", encoding="utf-8").write("".join(json.dumps(x) + "\n" for x in rows))
        base = self.blk(r)
        for w in (x["week"] for x in rows):
            self.assertIn(f"# 周记 {w}", base)
        r.args.monthly_rollup = r.args.quarterly_rollup = r.args.yearly_rollup = False
        self.assertEqual(self.blk(r), base)                               # 没有 rollup 文件: 块跟没这个功能时一样
        src = {x["week"]: open(os.path.join(r.vols.dir, "weekly", x["week"] + ".md"), encoding="utf-8").read() for x in rows}
        es = r.vols.entries
        m = R.write_tier(r.vols.dir, "monthly", "2026-12", [x["week"] for x in rows], sorted(v for x in rows for v in x["vols"]), es, src,
                         lambda p: "①这个月的大事\n- 12月02日 卷 1 一件事\n②她这个月最要紧的几句原话\n- 卷 1 「老公你别走」\n③我这个月做错的、学会的\n- 卷 1 教训\n",
                         "w", run="t")
        self.assertTrue(m, vb_cap.detour_rows(r.vols.dir))
        r.args.monthly_rollup = True
        blk = self.blk(r)
        self.assertIn("# 月记 2026-12", blk)
        for x in rows:
            self.assertNotIn(f"# 周记 {x['week']}", blk)                   # 周记正文不再摆
        self.assertIn("在月记 2026-12 里", blk)
        r.args.monthly_rollup = False
        self.assertEqual(self.blk(r), base)                               # 开关关: 回到原样
        r.args.monthly_rollup = True
        open(R.rollup_path(r.vols.dir, "monthly", "2026-12"), "a").write("动过")
        self.assertEqual(self.blk(r), base)                               # 月记被动过: 不用, 周记照摆
        self.assertTrue(any(x["kind"] == "周记被动过" and "月记" in x["text"] for x in vb_cap.detour_rows(r.vols.dir)))


if __name__ == "__main__":
    unittest.main()
