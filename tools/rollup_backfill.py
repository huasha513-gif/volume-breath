#!/usr/bin/env python3
"""月记/季记/年记追平(分支 46tech/rollup-tiers-1221): 周记都在、日子也到了的月/季/年, 一段一段收(跟呼吸里 rollup_step 同一个函数, 一直收到没有可收的为止).
直接写进 --root/--door 卷册(只追加 rollup/ rollup_index.jsonl detours.jsonl), 所以先拷一份复制件再跑.

    python3 tools/rollup_backfill.py --root <卷册根> --door <会话标识> --work-dir <工作目录> [--now ISO] [--model claude-sonnet-5-5] [--todo <待办正本>] [--max 5]"""
import argparse
import datetime
import os
import shutil
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
import config as cfgmod  # noqa: E402
import engine  # noqa: E402
import vb_cap  # noqa: E402
import vb_rollup  # noqa: E402

core = engine.core


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--door", required=True)
    ap.add_argument("--work-dir", required=True)
    ap.add_argument("--todo", default=None)
    ap.add_argument("--max", type=int, default=5)
    ap.add_argument("--now", default=None)
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--persona-file", default=None, help="人设文件(只读); 缺省按配置")
    a = ap.parse_args()

    cfg = cfgmod.load(None)
    if a.persona_file:
        cfg["persona_files"] = [a.persona_file]
    args = types.SimpleNamespace(**cfg)
    args.archive_full_keep, args.day_gap_h = cfg.get("archive_full_keep", 2), cfg.get("day_gap_h", core.DAY_GAP_H)
    args.night_span_max_h = cfg.get("night_span_max_h", core.NIGHT_SPAN_MAX_H)
    args.dry_run, args.write_retries, args.retry_wait = False, 2, 60
    args.rollup_now = datetime.datetime.fromisoformat(a.now) if a.now else None
    args.claude_bin = cfg.get("claude_bin") or shutil.which("claude")
    r = object.__new__(core.Run)
    r.args, r.vols = args, core.Volumes(a.root, a.door)
    r.entries, r.files, r.calls = [dict(e) for e in r.vols.entries], {}, []
    r.model, r.runner, r.todo_book = a.model, core.run_claude, a.todo or cfg.get("todo_book")
    r.dir = os.path.join(os.path.abspath(a.work_dir), "run")
    os.makedirs(r.dir, exist_ok=True)
    r.log = lambda m, *x, **k: print("[log]", m, flush=True)
    r.night_segs = lambda act=(): core.night_segments(r.vols.active(r.entries) + r.vols.archived(r.entries), args.day_gap_h, getattr(args, 'night_span_max_h', core.NIGHT_SPAN_MAX_H))
    r.todo_done, r.staged, r.superseded, r.new_sups, r.closed2_rows = cfg.get("todo_done"), {}, [], [], []
    r.recents, r.path, r.result = [], "/s.jsonl", {}
    r.model_ok = True
    r.writer_fallback = None
    r.detour = lambda kind, text, need=False: vb_cap.detour(r.vols.dir, "rollup_backfill", kind, text, need)
    for i in range(a.max):
        n0 = len(vb_rollup.rollup_index(r.vols.dir))
        r.result = {}
        core.Run.rollup_step(r)
        print(i + 1, r.result.get("rollup"), flush=True)
        if len(vb_rollup.rollup_index(r.vols.dir)) == n0:
            break


if __name__ == "__main__":
    main()
