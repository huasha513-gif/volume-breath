"""0.2.58: 呼吸前体检(只读). 在复制件上空跑呼吸前半段, 不写卷、不接回、不碰现役会话和卷册.

查什么(每项回 ok / warn / bad):
  会话文件  整本读一遍: 坏行(全空字节/半截/乱码/不是 JSON)几行, 最大一行多大, 读得出几条对话
  卷册      在不在、几卷; 一卷没有 = 首回呼吸(首回最容易出事, 体检不过就别开)
  切点      把会话和卷册拷进临时目录, 照真呼吸那一步算切点、留多少原话、接回后估多少(出错=真呼吸也会停在这)
  墙        窗口×0.92 是墙; 开始线到墙的余量够不够写卷期间再长的量(上回实测; 首回没实测按 3 万估)
  写卷程序  找得到哪个 claude、什么版本
  递话      窗格还在不在(纸条和接回都要往这个窗格里打)
用法: breath preflight --session SID      体检一个会话(从钩子记的"会话在哪个窗格"里取路径和配置)
      breath preflight --all [--report F]  钩子见过的(14 天内)全体检一遍, 外加配置 preflight_targets 里列的(比如别的程序自己管呼吸的窗)
退出码: 有 bad = 1, 否则 0.
"""
import argparse
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import config as cfgmod
import core
import engine
import vb_claude
from vb_session import last_usage

FIRST_GROWN_GUESS = 30000      # 首回没实测"写卷期间又长了多少"时按这么多估: 小窗(262K 窗实测 2.6~3.1 万)
FIRST_GROWN_GUESS_BIG = 20000  # 1M 窗实测 1.1~2.4 万
SMALL_WINDOW = 400000
SEEN_DAYS = 14


def scan_session(path, limit_line=8 << 20):
    """逐行读会话文件(只读): → dict(lines, records, bad, bad_kinds, max_line, size)."""
    out = {"lines": 0, "records": 0, "bad": 0, "bad_kinds": {}, "max_line": 0, "size": 0, "first_bad": None}
    try:
        out["size"] = os.path.getsize(path)
        with open(path, "rb") as f:
            for i, raw in enumerate(f):
                out["lines"] += 1
                n = len(raw)
                out["max_line"] = max(out["max_line"], n)
                if not raw.strip(b" \t\r\n"):
                    continue
                kind = None
                if not raw.strip(b" \t\r\n\x00"):
                    kind = "全空字节"
                else:
                    try:
                        d = json.loads(raw.decode("utf-8"))
                        if isinstance(d, dict):
                            out["records"] += 1
                        else:
                            kind = "不是一条记录"
                    except UnicodeDecodeError:
                        kind = "不是 utf-8"
                    except ValueError:
                        kind = "半截或读不懂"
                if kind:
                    out["bad"] += 1
                    out["bad_kinds"][kind] = out["bad_kinds"].get(kind, 0) + 1
                    if out["first_bad"] is None:
                        out["first_bad"] = i + 1
    except OSError as ex:
        out["error"] = f"{type(ex).__name__}: {ex}"
    return out


def pane_alive(pane):
    if not pane:
        return None
    try:
        r = subprocess.run(["tmux", "display-message", "-p", "-t", pane, "#{pane_id}"], capture_output=True, text=True, timeout=10)
        return r.returncode == 0 and r.stdout.strip() == pane
    except Exception:
        return False


def dry_plan(sid, path, cwd, cfg, vol_dir):
    """在临时目录里照真呼吸算一遍切点(会话和卷册都是拷的). → (ok, 一句, plan 摘要)."""
    tmp = tempfile.mkdtemp(prefix="vb_preflight_")
    try:
        sp = os.path.join(tmp, os.path.basename(path))
        shutil.copy2(path, sp)
        vroot = os.path.join(tmp, "volumes")
        os.makedirs(vroot)
        key = os.path.basename(vol_dir.rstrip("/")) if vol_dir else sid
        if vol_dir and os.path.isdir(vol_dir):
            shutil.copytree(vol_dir, os.path.join(vroot, key))
        engine.apply_core_config(cfg)
        args = engine.make_args(cfg, sid, sp, cwd or "")
        args.backup_root = os.path.join(tmp, "runs")
        args.volumes_root = vroot
        args.key = key
        run = core.Run(args)
        run.result["backup_size"] = os.path.getsize(sp)
        run.plan()
        p = run.p
        return True, (f"切在第 {p['head_pos']} 条({p.get('cut_kind')}), 留原话约 {p['est_keep']}, 接回后估 {p['est_graft']}"
                      f"(上限 {p['graft_cap']})"), {k: p.get(k) for k in ("pre_total", "est_keep", "est_graft", "graft_cap", "cut_kind")}
    except core.Stop as ex:
        return False, f"真呼吸会停在这: {ex}", {}
    except Exception as ex:
        return False, f"真呼吸会在这出错: {type(ex).__name__}: {ex}", {}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check(sid, path, cwd="", pane=None, cfg=None, vol_dir=None, window=None, trigger=None, plan=True, name=None):
    """体检一个会话. → dict(name, sid, items=[(项, ok|warn|bad, 说明)], first, bad)."""
    items = []
    cfg = dict(cfg) if cfg else cfgmod.load(cwd or None)
    name = name or (os.path.basename(cfg.get("_path", "")) if cfg.get("_path") else sid[:8])
    if not path or not os.path.isfile(path):
        items.append(("会话文件", "bad", f"找不到 {path}"))
        return {"name": name, "sid": sid, "items": items, "first": None, "bad": True}
    s = scan_session(path)
    if s.get("error"):
        items.append(("会话文件", "bad", f"读不了: {s['error']}"))
    else:
        note = f"{s['lines']} 行、{s['records']} 条、{s['size'] // 1048576} MB, 最大一行 {s['max_line'] // 1024} KB"
        if s["bad"]:
            kinds = "、".join(f"{k} {v} 行" for k, v in s["bad_kinds"].items())
            items.append(("会话文件", "warn", f"{note}; 坏行 {s['bad']}({kinds}, 第一处在第 {s['first_bad']} 行)——0.2.57 起跳过不停, 但要知道有"))
        elif s["max_line"] > (16 << 20):
            items.append(("会话文件", "warn", f"{note}; 有一行特别大, 读档会慢"))
        else:
            items.append(("会话文件", "ok", note))
        if not s["records"]:
            items.append(("会话文件", "bad", "一条对话都读不出来"))
    vdir = vol_dir or os.path.join(cfgmod.data_dir(), "volumes", sid)
    n_vol = 0
    try:
        with open(os.path.join(vdir, "index.jsonl"), encoding="utf-8") as f:
            n_vol = sum(1 for l in f if l.strip())
    except OSError:
        pass
    first = n_vol == 0
    items.append(("卷册", "warn" if first else "ok", "一卷还没有 = 首回呼吸(首回最容易出事, 体检不过就别开)" if first else f"{n_vol} 卷, {vdir}"))
    if plan:
        ok, msg, _ = dry_plan(sid, path, cwd, cfg, vdir if os.path.isdir(vdir) else None)
        items.append(("切点", "ok" if ok else "bad", msg))
    window = int(window or cfg.get("window_tokens") or int(cfg.get("trigger_tokens") or 0) / 0.88 or 0)
    trig = int(trigger or engine.auto_trigger(cfg, (sid,))[0] or cfg.get("trigger_tokens") or 0)
    if window and trig:
        wall = int(window * engine.WALL_FRACTION)
        grown = engine.read_calib(sid).get("grown") if sid else None
        guess = FIRST_GROWN_GUESS if window < SMALL_WINDOW else FIRST_GROWN_GUESS_BIG
        need = int((grown or guess) * engine.AUTO_RESERVE_X)
        room = wall - trig
        src = f"上回实测写卷期间长了 {int(grown)}" if grown else f"没实测过, 按 {guess} 估"
        use = last_usage(path)
        now = f", 现在 {use}" if use else ""
        if room < need:
            items.append(("墙", "bad" if room < need / 1.5 else "warn",
                          f"窗口 {window}, 墙约 {wall}, 开始线 {trig}, 余量 {room} < 要留 {need}({src})——写卷期间可能先撞墙{now}"))
        else:
            items.append(("墙", "ok", f"窗口 {window}, 墙约 {wall}, 开始线 {trig}, 余量 {room} ≥ {need}({src}){now}"))
    else:
        items.append(("墙", "warn", "读不出窗口或开始线, 没法算余量"))
    try:
        bin_, note = vb_claude.resolve(cfg)
        items.append(("写卷程序", "ok" if bin_ and os.path.exists(str(bin_)) else "bad", note))
    except Exception as ex:
        items.append(("写卷程序", "bad", f"找不到: {type(ex).__name__}: {ex}"))
    if pane is not None:
        alive = pane_alive(pane)
        items.append(("递话", "ok" if alive else "bad", f"窗格 {pane} 在" if alive else f"窗格 {pane} 不在了——纸条递不进、接回打不进(要先让窗里说一句, 钩子会记新窗格)"))
    bad = any(r == "bad" for _, r, _ in items)
    return {"name": name, "sid": sid, "items": items, "first": first, "bad": bad}


def seen_targets(days=SEEN_DAYS):
    out, cut = [], time.time() - days * 86400
    for p in glob.glob(os.path.join(engine.seen_dir(False), "*.json")):
        try:
            with open(p, encoding="utf-8") as f:
                r = json.load(f)
        except (OSError, ValueError):
            continue
        if float(r.get("at") or 0) < cut or not r.get("path") or not os.path.isfile(r["path"]):
            continue
        out.append(r)
    return out


def load_cfg_for(r):
    old = os.environ.get("VOLUME_BREATH_CONFIG")
    try:
        if r.get("config"):
            os.environ["VOLUME_BREATH_CONFIG"] = r["config"]
        return cfgmod.load(r.get("cwd") or None)
    finally:
        if old is None:
            os.environ.pop("VOLUME_BREATH_CONFIG", None)
        else:
            os.environ["VOLUME_BREATH_CONFIG"] = old


def label_of(r, cfg):
    c = r.get("config") or ""
    m = re.search(r"([^/]+)\.config\.json$", c)
    return cfg.get("notify_label") or (m.group(1) if m else r["sid"][:8])


def render(results, when=None):
    when = when or datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    bad = [x for x in results if x["bad"]]
    lines = [f"# 呼吸前体检 {when}", "",
             f"体检 {len(results)} 个窗, 有毛病 {len(bad)} 个" + ("" if not bad else "：" + "、".join(x["name"] for x in bad)) + "。", ""]
    for x in results:
        mark = "✗" if x["bad"] else ("△" if any(r == "warn" for _, r, _ in x["items"]) else "✓")
        lines.append(f"## {mark} {x['name']}（{x['sid'][:8]}{'，首回' if x.get('first') else ''}）")
        for k, r, note in x["items"]:
            lines.append(f"- {k}：{ {'ok': '好', 'warn': '留意', 'bad': '不过'}[r] }——{note}")
        lines.append("")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="breath preflight", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--session")
    ap.add_argument("--path")
    ap.add_argument("--cwd", default="")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--report")
    ap.add_argument("--no-plan", action="store_true", help="不算切点(只查文件、卷册、墙、程序、窗格)")
    ns = ap.parse_args(argv)
    results = []
    if ns.all:
        for r in seen_targets():
            cfg = load_cfg_for(r)
            results.append(check(r["sid"], r["path"], r.get("cwd") or "", r.get("pane"), cfg, plan=not ns.no_plan, name=label_of(r, cfg)))
        for t in cfgmod.load(None).get("preflight_targets") or []:
            if not isinstance(t, dict) or not t.get("path"):
                continue
            sid = t.get("sid") or os.path.basename(t["path"]).split(".")[0]
            results.append(check(sid, t["path"], t.get("cwd") or "", t.get("pane"), {**cfgmod.load(None), **(t.get("config") or {})},
                                 vol_dir=t.get("volumes_dir"), window=t.get("window_tokens"), trigger=t.get("trigger_tokens"),
                                 plan=bool(t.get("plan", False)) and not ns.no_plan, name=t.get("name")))
    else:
        sid = ns.session or os.environ.get("CLAUDE_SESSION_ID")
        if not sid:
            print("要 --session 或 --all")
            return 2
        r = None
        try:
            with open(os.path.join(engine.seen_dir(False), re.sub(r"[^A-Za-z0-9_.-]", "_", sid) + ".json"), encoding="utf-8") as f:
                r = json.load(f)
        except (OSError, ValueError):
            pass
        path = ns.path or (r or {}).get("path")
        cfg = load_cfg_for(r) if r else cfgmod.load(ns.cwd or None)
        results.append(check(sid, path, ns.cwd or (r or {}).get("cwd") or "", (r or {}).get("pane"), cfg, plan=not ns.no_plan,
                             name=label_of(r, cfg) if r else sid[:8]))
    text = render(results)
    if ns.report:
        with open(ns.report, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    for x in results:
        save_result(x)
    return 1 if any(x["bad"] for x in results) else 0


def result_path(sid):
    return os.path.join(engine.state_dir(), re.sub(r"[^A-Za-z0-9_.-]", "_", sid) + ".preflight.json")


def save_result(x):
    """单独一个文件(不动呼吸的状态文件, 免得跟正在跑的呼吸抢着写)."""
    try:
        p = result_path(x["sid"])
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"at": time.time(), "bad": x["bad"], "first": x.get("first"), "name": x.get("name"),
                       "items": [[k, r, n[:300]] for k, r, n in x["items"] if r != "ok"]}, f, ensure_ascii=False)
        os.replace(p + ".tmp", p)
    except OSError:
        pass


def first_gate(sid, path, cwd, pane, cfg, vol_dir=None):
    """首回呼吸开工前的门: 卷册一卷没有时现场体检一回(不算切点, 切点下一步真算); 有 bad 回一句为什么, 没事回 None."""
    x = check(sid, path, cwd, pane, cfg, plan=False, vol_dir=vol_dir)
    save_result(x)
    stop = [(k, n) for k, r, n in x["items"] if r == "bad" and k in GATE_ITEMS]
    if not x["first"] or not stop:
        return None
    return "；".join(f"{k}：{n}" for k, n in stop)


GATE_ITEMS = ("会话文件", "写卷程序")     # 墙余量不够不拦(拦了窗照样往墙上长, 更糟), 只在体检页上报; 窗格不在引擎自己会停


if __name__ == "__main__":
    sys.exit(main())
