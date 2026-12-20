#!/usr/bin/env python3
"""0.2.32(分支) 周记追平: 积压的整周老卷一次收成周记. 默认只出草稿(写进 --draft-dir, 不碰卷册); 加 --apply 才落进卷册(先把 weekly/ weekly_index.jsonl detours.jsonl 备份到 --backup-dir).

    python3 tools/weekly_backfill.py --root <卷册根> --door <会话标识> --todo <待办正本> --draft-dir <草稿目录> [--weeks 2026-W47,2026-W48] [--now ISO] [--model claude-sonnet-5-5]
    python3 tools/weekly_backfill.py ... --apply --backup-dir <备份目录>

周的挑法跟呼吸里 weekly_step 同一套(整周的卷都已降到只留②和目录、最晚归档满 3 天); --now 可模拟将来某个时刻. 草稿跟落盘用同一套核对(引号逐字、日子、卷号), 核不过不收、记岔路账."""
import argparse
import datetime
import json
import os
import shutil
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
import config as cfgmod  # noqa: E402
import engine  # noqa: E402
import vb_cap  # noqa: E402

core = engine.core


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--door", required=True)
    ap.add_argument("--todo", default=None)
    ap.add_argument("--draft-dir", required=True)
    ap.add_argument("--weeks", default=None, help="只做这几周(逗号分隔); 缺省 = 所有可收的")
    ap.add_argument("--now", default=None)
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--backup-dir", default=None)
    ap.add_argument("--persona-file", default=None, help="人设文件(只读); 缺省按配置")
    ap.add_argument("--words", default=None)
    a = ap.parse_args()

    cfg = cfgmod.load(None)
    if a.persona_file:
        cfg["persona_files"] = [a.persona_file]
    args = types.SimpleNamespace(**cfg)
    args.archive_full_keep, args.day_gap_h = cfg.get("archive_full_keep", 2), cfg.get("day_gap_h", core.DAY_GAP_H)
    args.night_span_max_h = cfg.get("night_span_max_h", core.NIGHT_SPAN_MAX_H)
    args.dry_run, args.write_retries, args.retry_wait = False, 2, 60
    args.claude_bin = cfg.get("claude_bin") or shutil.which("claude")
    r = object.__new__(core.Run)
    r.args, r.vols = args, core.Volumes(a.root, a.door)
    r.entries, r.files, r.calls = [dict(e) for e in r.vols.entries], {}, []
    r.model, r.runner, r.todo_book = a.model, core.run_claude, a.todo or cfg.get("todo_book")
    r.dir = os.path.join(os.path.abspath(a.draft_dir), "run")
    os.makedirs(r.dir, exist_ok=True)
    r.log = lambda m, *x, **k: print("[log]", m, flush=True)
    r.night_segs = lambda act=(): core.night_segments(r.vols.active(r.entries) + r.vols.archived(r.entries), args.day_gap_h, getattr(args, 'night_span_max_h', core.NIGHT_SPAN_MAX_H))
    r.todo_done, r.staged, r.superseded, r.new_sups, r.closed2_rows = cfg.get("todo_done"), {}, [], [], []
    r.recents, r.path, r.result = [], "/s.jsonl", {}
    r.model_ok = True
    r.writer_fallback = None

    vol_dir = r.vols.dir
    out_dir = vol_dir if a.apply else os.path.join(os.path.abspath(a.draft_dir), "volumes_draft")
    if a.apply:
        if not a.backup_dir:
            sys.exit("--apply 要 --backup-dir")
        os.makedirs(a.backup_dir, exist_ok=True)
        for n in (vb_cap.WEEKLY_DIR, vb_cap.WEEKLY_INDEX, vb_cap.DETOUR_FILE):
            s = os.path.join(vol_dir, n)
            if os.path.isdir(s):
                shutil.copytree(s, os.path.join(a.backup_dir, n), dirs_exist_ok=True)
            elif os.path.isfile(s):
                shutil.copy2(s, os.path.join(a.backup_dir, n))
    os.makedirs(out_dir, exist_ok=True)

    now = datetime.datetime.fromisoformat(a.now) if a.now else None
    wp = a.words or os.path.join(os.path.dirname(HERE), "words", "weekly_words.md")
    words = open(wp, encoding="utf-8").read()
    persona = r.load_persona()
    if persona:
        words = "〔我是谁，照这个口吻写〕\n" + persona + "\n\n" + words
    main_book = r.read_book(r.todo_book, "周记④") if r.todo_book else ""
    only = set(a.weeks.split(",")) if a.weeks else None
    ents = {e["vol"]: e for e in r.vols.entries}
    done = set(vb_cap.weekly_index(out_dir))
    arch = r.vols.archived(r.vols.entries)
    idx_only, _ = core.eye_idx_only(arch, max(0, args.archive_full_keep), args.day_gap_h, r.night_segs())
    ready = vb_cap.weeks_ready(r.vols.entries, set(idx_only), now=now, done=done)
    todo = [x for x in ready if not only or x[0] in only]
    print("要收的周:", [(w, f"{min(v)}-{max(v)}") for w, v in todo], flush=True)
    unmatched_all = []
    for week, vols in todo:
        st = {"swapped": 0, "kept": 0, "unmatched": []}
        ptr = r.weekly_pointer_lines(set(vols), main_book, st)
        unmatched_all.extend((week, v, t) for v, t in st["unmatched"])
        row = vb_cap.write_weekly(
            out_dir, week, vols, [ents[v] for v in vols],
            lambda v: r.vols.read(ents[v]["file"], r.files),
            lambda v: r.vols.read(ents[v]["idx_file"], r.files),
            lambda prompt, week=week: r.call(f"weekly_{week}", prompt, system=None, effort=cfg.get("write_effort")),
            ptr, words, retries=1, log=r.log, run="weekly_backfill")
        json.dump(unmatched_all, open(os.path.join(os.path.abspath(a.draft_dir), "unmatched.json"), "w", encoding="utf-8"), ensure_ascii=False)
        print(week, "收了" if row else "没收成(岔路账有记)", row and row["chars"], flush=True)


if __name__ == "__main__":
    main()
