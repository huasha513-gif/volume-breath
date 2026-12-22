#!/usr/bin/env python3
"""0.2.19: 新版 Claude Code 出来时, 在一个隔离的小复制件上自动跑一整轮呼吸, 只验每一步走不走得通.

不升级任何正在用的窗: 新版装进工地自己的目录(npm --prefix), 起一个隔离配置目录(CLAUDE_CONFIG_DIR)里的新会话,
窗和写卷、核账兵都用最便宜的 Haiku; 会话是现造的(让窗读几份填充文件把上下文涨到几万), 不复制任何真会话.
走一遍: 到线开始 → 写卷 → 报整理好了/核账兵 → 对方一直不回 → 找人两张纸条 → 窗自己先说一声再放行 → 接回 → 【呼吸·完成】.
--scenario forced 另验撞线直接接回(强制线)那条路.

用法:
  cc_compat_check.py --latest                 # 查 npm 上最新版; 名单里已有就什么都不做
  cc_compat_check.py --version 2.1.346
  cc_compat_check.py --claude-bin /path/to/claude --scenario both
结果记进 <数据目录>/cc_compat.json(版本 → 过没过、哪一步卡住、工地在哪); 没过时跑 --on-fail-cmd(把一句话当最后一个参数).
要求: tmux、npm(装新版时)、可用的登录(拷一份访问令牌进隔离目录, 不带刷新令牌, 免得轮换把真窗的登录顶掉)."""
import argparse
import datetime
import glob
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "lib"))

HAIKU = "haiku"
MARKS = {
    "start": "【呼吸·开始】",
    "reach": "【系统·呼吸】",
    "say_first": "我先接线",
    "done": "【呼吸·完成】",
    "by_number": "原编号",
    "forced": "撞到线被直接接回来",
    "forced_audit": "撞线直接接回的",
}
DENY = ["Bash(*tmux send-keys*)", "Bash(*systemctl*)", "Bash(*curl*)", "Bash(*wget*)"]   # 复制窗里的 AI 别往外发东西; 自家的发消息命令用 --deny 加
WORDS = ("river stone lantern harbor meadow copper willow ember orchard canyon thistle quarry beacon marble cedar falcon prairie "
         "glacier saddle ribbon tundra violet anchor bramble cobalt dune feather granite hollow ivory juniper kettle ledger").split()


def sh(*a, **kw):
    return subprocess.run(list(a), capture_output=True, text=True, **kw)


def data_dir():
    import config
    return config.data_dir()


def record_path():
    return os.path.join(data_dir(), "cc_compat.json")


def load_record():
    try:
        with open(record_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_record(rec):
    p = record_path()
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def latest_version():
    r = sh("npm", "view", "@anthropic-ai/claude-code", "version", timeout=60)
    v = (r.stdout or "").strip().splitlines()
    return v[-1].strip() if r.returncode == 0 and v else None


def install(version, root):
    pre = os.path.join(root, "cc", version)
    binp = os.path.join(pre, "node_modules", ".bin", "claude")
    if not os.path.exists(binp):
        os.makedirs(pre, exist_ok=True)
        r = sh("npm", "install", "--no-audit", "--no-fund", "--prefix", pre, f"@anthropic-ai/claude-code@{version}", timeout=900)
        if r.returncode != 0 or not os.path.exists(binp):
            raise RuntimeError(f"npm 装 {version} 没成: {(r.stderr or r.stdout)[-300:]}")
    return binp


def cc_version(binp):
    r = sh(binp, "--version", timeout=60)
    return (r.stdout or "").split()[0] if r.returncode == 0 and r.stdout.strip() else "?"


class Box:
    """一个隔离的复制窗: 配置目录、插件快照、数据目录、待办两本、填充文件、tmux 会话."""

    def __init__(self, work, binp, scenario, version):
        self.w, self.bin, self.scenario, self.version = work, binp, scenario, version
        self.cfg = os.path.join(work, "cfg")
        self.vb = os.path.join(work, "vb")
        self.cwd = os.path.join(work, "cwd")
        self.pkg = os.path.join(work, "pkg")
        self.books = os.path.join(work, "books")
        self.tm = "vbcompat_" + os.path.basename(work).replace(".", "_")[-40:]
        self.log_path = os.path.join(work, "check.log")
        self.steps = {}

    def log(self, m):
        line = f"{time.strftime('%F %T')} {m}"
        print(line, flush=True)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    # —— 搭工地 ——
    def build(self, trigger, credentials_from, real_state, deny_extra=(), writer=HAIKU):
        for d in (self.cfg, self.vb, self.cwd, self.books):
            os.makedirs(d, exist_ok=True)
        shutil.copytree(ROOT, self.pkg, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests", ".pytest_cache"), dirs_exist_ok=True)
        with open(os.path.join(self.cfg, "settings.json"), "w") as f:
            json.dump({"permissions": {"deny": DENY + list(deny_extra)}, "idleCompaction": False, "promptSuggestionEnabled": False,
                       "skipDangerousModePermissionPrompt": True}, f, indent=1)
        try:
            with open(credentials_from) as f:
                cred = json.load(f)
            cred.get("claudeAiOauth", {}).pop("refreshToken", None)
            with open(os.path.join(self.cfg, ".credentials.json"), "w") as f:
                json.dump(cred, f)
            os.chmod(os.path.join(self.cfg, ".credentials.json"), 0o600)
        except (OSError, ValueError):
            self.log(f"没拷到登录凭据({credentials_from}); 隔离窗可能登不上")
        st = {"hasCompletedOnboarding": True, "lastOnboardingVersion": self.version, "bypassPermissionsModeAccepted": True,
              "projects": {self.cwd: {"hasTrustDialogAccepted": True, "allowedTools": []}}}
        try:
            with open(real_state) as f:
                acct = json.load(f).get("oauthAccount")
            if acct:
                st["oauthAccount"] = acct
        except (OSError, ValueError):
            pass
        with open(os.path.join(self.cfg, ".claude.json"), "w") as f:
            json.dump(st, f)
        rng = random.Random(1214)
        for i in range(1, 13):
            with open(os.path.join(self.cwd, f"filler_{i:02d}.txt"), "w") as f:
                for _ in range(420):
                    f.write(" ".join(rng.choice(WORDS) for _ in range(12)) + "\n")
        with open(os.path.join(self.books, "todo.md"), "w", encoding="utf-8") as f:
            f.write("# 待办\n\n- A1【回来就办】接回后在 cwd 里写 back_task.txt，内容「回来就办已办」。\n- A2 等对方定周末去哪。\n- A3 整理 filler 文件的读后感（不急）。\n")
        with open(os.path.join(self.books, "done.md"), "w", encoding="utf-8") as f:
            f.write("# 完结本\n")
        cfg = {"trigger_tokens": trigger, "fallback_tokens": trigger + 60000, "force_tokens": (trigger + 6000) if self.scenario == "forced" else 0,
               "keep_raw": 12000, "size_by_window": False, "model": writer, "audit_model": HAIKU, "audit_model_id": None, "audit_effort": "low", "write_effort": "low",
               "quiz": False, "reach_text_s": 60, "reach_call_s": 60, "wait_reply_s": 120, "post_graft_quiet_s": 0,
               "todo_book": os.path.join(self.books, "todo.md"), "todo_done": os.path.join(self.books, "done.md"), "persona_files": [],
               "audit_timeout": 900}
        with open(os.path.join(self.vb, "config.json"), "w") as f:
            json.dump(cfg, f, indent=1)
        with open(os.path.join(self.w, "launch.sh"), "w") as f:
            f.write("#!/bin/bash\n"
                    "for v in $(env | grep -E '^(CLAUDE_CODE_|CLAUDECODE|AI_AGENT|CLAUDE_PID|CLAUDE_EFFORT|ANTHROPIC_DEFAULT_)' | cut -d= -f1); do unset $v; done\n"
                    f"export CLAUDE_CONFIG_DIR={self.cfg} VOLUME_BREATH_HOME={self.vb} DISABLE_AUTOUPDATER=1\n"
                    "unset DESIRE_LIVE\n"
                    f"cd {self.cwd}\n"
                    f"exec {self.bin} --permission-mode bypassPermissions --model {HAIKU} --plugin-dir {self.pkg}\n")
        os.chmod(os.path.join(self.w, "launch.sh"), 0o755)

    # —— 窗 ——
    def tmux(self, *a):
        return sh("tmux", *a, timeout=30)

    def start(self):
        self.tmux("new-session", "-d", "-s", self.tm, "-x", "200", "-y", "50", os.path.join(self.w, "launch.sh"))
        self.tmux("pipe-pane", "-o", "-t", self.tm, f"cat >> {os.path.join(self.w, 'pane.log')}")
        for _ in range(60):
            time.sleep(2)
            if self.idle():
                return True
        return False

    def screen(self):
        r = self.tmux("capture-pane", "-p", "-t", self.tm)
        return r.stdout if r.returncode == 0 else ""

    def idle(self):
        s = self.screen()
        tail = "\n".join(s.splitlines()[-8:])
        return bool(s.strip()) and "esc to interrupt" not in tail and ("❯" in tail or ">" in tail)

    def say(self, text):
        self.tmux("send-keys", "-t", self.tm, "-l", text)
        time.sleep(0.8)
        self.tmux("send-keys", "-t", self.tm, "Enter")

    def wait_idle(self, limit=240):
        t0 = time.time()
        time.sleep(3)
        while time.time() - t0 < limit:
            if self.idle():
                return True
            time.sleep(2)
        return False

    def session_file(self):
        """窗自己的会话(核账兵的会话也落在同一个配置目录里, 按项目目录名分开)."""
        proj = re.sub(r"[^A-Za-z0-9]", "-", self.cwd)
        fs = glob.glob(os.path.join(self.cfg, "projects", proj, "*.jsonl"))
        return max(fs, key=os.path.getmtime) if fs else None

    def usage(self):
        from vb_session import last_usage
        p = self.session_file()
        return last_usage(p) if p else None

    def state(self):
        p = self.session_file()
        if not p:
            return {}
        sid = os.path.basename(p)[:-6]
        f = os.path.join(self.vb, "state", sid + ".json")
        try:
            with open(f) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def seen_text(self):
        parts = []
        for p in [os.path.join(self.w, "pane.log")] + glob.glob(os.path.join(self.vb, "state", "notes", "*.md")) + glob.glob(os.path.join(self.vb, "state", "*.human.txt")):
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    parts.append(f.read())
            except OSError:
                pass
        return "\n".join(parts)

    def stop(self):
        self.say("/exit")
        time.sleep(3)
        self.tmux("kill-session", "-t", self.tm)


def run_box(box, trigger, limit_s):
    box.log(f"起隔离窗 {box.tm}: {box.bin} (CC {box.version}), 场景 {box.scenario}, 触发线 {trigger}")
    if not box.start():
        return False, "窗没起来(没等到输入框)"
    box.steps["window_up"] = True
    i = 0
    while True:
        u = box.usage() or 0
        if box.state().get("phase"):
            break
        i += 1
        if i > 12:
            return False, f"读了 12 份填充文件用量才 {u}, 没到触发线 {trigger}"
        box.say(f"Use the Read tool to read filler_{i:02d}.txt in full, then reply with just: OK {i}")
        if not box.wait_idle(300):
            return False, f"第 {i} 份填充文件读了 5 分钟没读完"
        box.log(f"读完 filler_{i:02d}, 用量 {box.usage()}")
    box.steps["breath_started"] = True
    box.log("呼吸开始了; 之后扮对方一直不回话" + ("(撞线场景: 回忆写好后再读两份把用量推过强制线)" if box.scenario == "forced" else ""))
    t0, pushed, r2_seen = time.time(), 0, None
    while time.time() - t0 < limit_s:
        st = box.state()
        ph = st.get("phase")
        if box.scenario == "normal" and ph in ("writing", "ready") and not box.steps.get("released_by_harness"):
            # 验的是插件每一步走不走得通, 不是小模型听不听话: 第二张找人纸条递进窗 3 分钟后窗还没自己放行, 工具替对方放行一回(记下来)
            if r2_seen is None and MARKS["say_first"] in box.seen_text():
                r2_seen = time.time()
            if r2_seen and time.time() - r2_seen > 180:
                sid = os.path.basename(box.session_file())[:-6]
                env = dict(os.environ, VOLUME_BREATH_HOME=box.vb, CLAUDE_CONFIG_DIR=box.cfg)
                subprocess.run([sys.executable, os.path.join(box.pkg, "bin", "breath"), "ready", "--session", sid], env=env, capture_output=True, timeout=60)
                box.steps["released_by_harness"] = True
                box.log("第二张找人纸条递进窗 3 分钟了窗还没自己放行: 工具替对方放行(只算插件这一步通了, 窗没照纸条做)")
        if box.scenario == "forced" and ph == "ready" and pushed < 3 and box.idle():
            pushed += 1
            box.say(f"Use the Read tool to read filler_{10 + pushed:02d}.txt in full, then reply with just: OK")
            box.wait_idle(300)
        if ph == "done":
            box.steps["grafted"] = True
            break
        if ph == "failed":
            return False, f"呼吸停了: {st.get('error')}"
        time.sleep(5)
    else:
        return False, f"{limit_s // 60} 分钟里没接回(phase={box.state().get('phase')})"
    for _ in range(40):          # 接回后等【呼吸·完成】那张递进来、窗说完
        if MARKS["done"] in box.seen_text() and box.idle():
            break
        time.sleep(3)
    if box.scenario == "forced":     # 撞线接回后核账兵才起/才交回: 等它那张换了口径的纸条递进窗(最多 10 分钟)
        t1 = time.time()
        while time.time() - t1 < 600:
            logs = "".join(open(f, encoding="utf-8", errors="replace").read() for f in glob.glob(os.path.join(box.vb, "logs", "*.log")))
            if "核账兵交回已递给窗" in logs or "等核账兵超时" in logs or "核账兵没起成" in logs:
                break
            time.sleep(5)
        box.steps["forced_audit_note"] = MARKS["forced_audit"] in box.seen_text()
    txt = box.seen_text()
    for k, m in MARKS.items():
        box.steps["mark_" + k] = m in txt
    if box.scenario == "normal":
        box.steps["released_by_window"] = not box.steps.get("released_by_harness")
    need = ["mark_start", "mark_done", "mark_by_number"] + (["mark_forced", "forced_audit_note"] if box.scenario == "forced" else ["mark_reach", "mark_say_first"])
    miss = [k for k in need if not box.steps.get(k)]
    return (not miss), ("" if not miss else "没见到: " + "、".join(miss))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--latest", action="store_true")
    g.add_argument("--version")
    g.add_argument("--claude-bin")
    ap.add_argument("--scenario", choices=("normal", "forced", "both"), default="both")
    ap.add_argument("--work-root", default=None, help="工地根目录(缺省 <数据目录>/cc_compat_work)")
    ap.add_argument("--trigger", type=int, default=0, help="触发线; 0 = 窗起来后的用量 + 25000")
    ap.add_argument("--credentials-from", default=os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), ".credentials.json"))
    ap.add_argument("--account-state", default=os.path.expanduser("~/.claude.json"))
    ap.add_argument("--limit-min", type=int, default=30)
    ap.add_argument("--on-fail-cmd", nargs="+", default=None)
    ap.add_argument("--force", action="store_true", help="名单里已有这个版本也再跑一遍")
    ap.add_argument("--deny", nargs="*", default=[], help="复制窗里再禁掉的工具规则(Claude Code permissions.deny 写法), 比如自家发消息的命令")
    ns = ap.parse_args(argv)
    root = ns.work_root or os.path.join(data_dir(), "cc_compat_work")
    os.makedirs(root, exist_ok=True)
    rec = load_record()
    if ns.claude_bin:
        binp = ns.claude_bin
        version = cc_version(binp)
    else:
        version = latest_version() if ns.latest else ns.version
        if not version:
            print("查不到最新版本号")
            return 1
        if version in rec and not ns.force:
            print(f"{version} 已经测过: {'能用' if rec[version].get('ok') else '没过'}")
            return 0
        binp = install(version, root)
    try:      # 拷进去的访问令牌一到期(或真窗刷新时把它作废)复制窗就登不上, 跑到一半会白跑: 剩不到 45 分钟就等下回
        with open(ns.credentials_from) as f:
            exp = float(json.load(f).get("claudeAiOauth", {}).get("expiresAt") or 0) / 1000
        if exp and exp - time.time() < 45 * 60:
            print(f"登录令牌 {int((exp - time.time()) // 60)} 分钟后到期, 这回不跑(下回再试)")
            return 0
    except (OSError, ValueError):
        pass
    scen = ("normal", "forced") if ns.scenario == "both" else (ns.scenario,)
    results, ok_all = {}, True
    for sc in scen:
        work = os.path.join(root, f"{version}_{sc}_{time.strftime('%m%d_%H%M%S')}")
        os.makedirs(work, exist_ok=True)
        box = Box(work, binp, sc, version)
        try:
            box.build(10 ** 9, ns.credentials_from, ns.account_state, ns.deny)   # 先量一下空窗用量(线设到够不着, 不会起呼吸)
            trig = ns.trigger
            if not trig:
                ok_up = box.start()
                base = 0
                if ok_up:
                    box.say("Reply with just: ready")
                    box.wait_idle(120)
                    base = box.usage() or 0
                box.stop()
                trig = (base or 20000) + 25000
                for f in glob.glob(os.path.join(box.cfg, "projects", "*", "*.jsonl")):
                    os.rename(f, f + ".probe")
            box.build(trig, ns.credentials_from, ns.account_state, ns.deny)
            ok, why = run_box(box, trig, ns.limit_min * 60)
            if not ok and "新卷核对没过" in why:
                # 卷没按五栏写是写卷模型(Haiku)的本事不够, 不是 Claude Code 的事: 写卷换 Sonnet 再跑一回这个场景(窗和核账兵仍用 Haiku)
                box.log(f"写卷模型没写对格式({why[:60]}…), 写卷换 sonnet 再跑一回")
                box.stop()
                work = os.path.join(root, f"{version}_{sc}_sonnetwriter_{time.strftime('%m%d_%H%M%S')}")
                os.makedirs(work, exist_ok=True)
                box = Box(work, binp, sc, version)
                box.build(trig, ns.credentials_from, ns.account_state, ns.deny, writer="sonnet")
                ok, why = run_box(box, trig, ns.limit_min * 60)
                box.steps["writer_retry_sonnet"] = True
        except Exception as ex:
            ok, why = False, f"{type(ex).__name__}: {ex}"
        finally:
            try:
                box.stop()
            except Exception:
                pass
        box.log(f"场景 {sc}: {'过' if ok else '没过'} {why}")
        results[sc] = {"ok": ok, "why": why, "steps": box.steps, "work": work}
        ok_all = ok_all and ok
    rec[version] = {"ok": ok_all, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "scenarios": results}
    save_record(rec)
    print(json.dumps(rec[version], ensure_ascii=False, indent=1))
    if not ok_all and ns.on_fail_cmd:
        bad = "；".join(f"{k}: {v['why']}" for k, v in results.items() if not v["ok"])
        sh(*ns.on_fail_cmd, f"Claude Code {version} 在复制件上跑呼吸没过（{bad}）。名单没加这一版，各窗别升。工地 {root}", timeout=120)
    return 0 if ok_all else 2


if __name__ == "__main__":
    sys.exit(main())
