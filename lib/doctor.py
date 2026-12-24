#!/usr/bin/env python3
"""volume-breath 体检: 装好以后(和每个新环境第一次开会话时)查一遍会跟呼吸打架的东西, 并说出来. 只读, 不改任何设置."""
import glob
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config as cfgmod  # noqa: E402
import vb_claude  # noqa: E402
import engine  # noqa: E402
import vb_notes  # noqa: E402
import vb_audit  # noqa: E402

OURS = "volume-breath"
HOOK_EVENTS = ("UserPromptSubmit", "Stop", "SessionStart", "PreCompact", "PostToolUse")


def core_near():
    import core
    return core.GRAFT_NEAR_TRIGGER


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def _json(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def hooks_in(obj, where):
    """settings 或 hooks.json 里的钩子 → [(事件, 命令摘要, 来源)]."""
    out = []
    h = obj.get("hooks") if isinstance(obj, dict) else None
    if not isinstance(h, dict):
        return out
    for ev, groups in h.items():
        if ev not in HOOK_EVENTS:
            continue
        for g in groups if isinstance(groups, list) else []:
            for hk in (g.get("hooks") or []):
                cmd = hk.get("command") or hk.get("prompt") or hk.get("url") or hk.get("type") or "?"
                out.append((ev, str(cmd)[:90], where))
    return out


def find_other_hooks(cwd):
    cd = config_dir()
    found = []
    for p, w in ((os.path.join(cd, "settings.json"), "全局设置"),
                 (os.path.join(cwd or ".", ".claude", "settings.json"), "项目设置"),
                 (os.path.join(cwd or ".", ".claude", "settings.local.json"), "项目本地设置")):
        found += hooks_in(_json(p), w)
    inst = _json(os.path.join(cd, "plugins", "installed_plugins.json")).get("plugins") or {}
    settings = _json(os.path.join(cd, "settings.json"))
    enabled = settings.get("enabledPlugins") or {}
    for key, rows in inst.items():
        if key.split("@")[0] == OURS or enabled.get(key) is False:
            continue
        for row in rows if isinstance(rows, list) else []:
            root = row.get("installPath")
            if root:
                found += hooks_in(_json(os.path.join(root, "hooks", "hooks.json")), "插件 " + key)
                found += hooks_in(_json(os.path.join(root, ".claude-plugin", "plugin.json")), "插件 " + key)
    return [f for f in found if OURS not in f[1] and "lib/hook.py" not in f[1]]


def auto_compact_state():
    """CC 自己的自动压缩: (值或 None, 来源). 没写 = 默认开."""
    cd = config_dir()
    for p in (os.path.join(cd, "settings.json"), os.path.join(cd, ".claude.json"), os.path.expanduser("~/.claude.json")):
        d = _json(p)
        for k in ("autoCompactEnabled", "autoCompact"):
            if k in d:
                return d[k], os.path.basename(p)
    return None, None


def idle_compaction_state():
    cd = config_dir()
    for p in (os.path.join(cd, "settings.json"), os.path.join(cd, ".claude.json")):
        d = _json(p)
        if "idleCompaction" in d:
            return d["idleCompaction"], os.path.basename(p)
    return None, None


def claude_version(cfg):
    try:
        r = subprocess.run([cfg["claude_bin"], "--version"], capture_output=True, text=True, timeout=15,
                           env={**os.environ, "VOLUME_BREATH_INNER": "1"})
        m = re.search(r"\d+\.\d+\.\d+", r.stdout)
        return m.group(0) if m else None
    except (OSError, subprocess.SubprocessError):
        return None


def last_model(cfg):
    """拿哪个模型去试写卷程序: 配置 model; 没配 = 最近见过的会话里最后一次回话用的模型. 都没有 = None."""
    if cfg.get("model"):
        return cfg["model"]
    seen = sorted(glob.glob(os.path.join(cfgmod.data_dir(), "seen", "*")), key=os.path.getmtime, reverse=True)
    for s in seen[:5]:
        try:
            with open(s, encoding="utf-8") as f:
                path = json.load(f).get("path")
            with open(path, "rb") as f:
                f.seek(max(0, os.path.getsize(path) - 2_000_000))
                found = re.findall(rb'"model"\s*:\s*"(claude-[a-z0-9.\[\]-]+)"', f.read())
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        if found:
            return found[-1].decode()
    return None


def probe_model(path, model):
    """让写卷程序用这个模型回一个字(花一点点额度). → (级别, 文字)."""
    try:
        r = subprocess.run([path, "-p", "--no-session-persistence", "--safe-mode", "--tools", "", "--model", model,
                            "--output-format", "json"], input="只回一个字: 好", capture_output=True, text=True, timeout=180,
                           cwd=cfgmod.data_dir(), env={**os.environ, "VOLUME_BREATH_INNER": "1"})
    except (OSError, subprocess.SubprocessError) as ex:
        return "warn", f"写卷程序认不认模型 {model}: 没试成({type(ex).__name__})"
    said = (r.stdout or "") + (r.stderr or "")
    if vb_claude.UNSUPPORTED_RE.search(said):
        return "bad", f"写卷程序认不了模型 {model}: 升级 Claude Code, 或在配置里用 claude_bin 指一个新的"
    if r.returncode == 0 and '"is_error":true' not in said.replace(" ", ""):
        return "ok", f"写卷程序认得模型 {model}"
    return "warn", f"写卷程序认不认模型 {model}: 没试成(rc={r.returncode}, {said.strip()[:120]})"


def check(cwd=None, env=None, probe=None):
    """返回 [(级别, 文字)]; 级别: ok / info / warn / bad."""
    cfg = cfgmod.load(cwd)
    out = []
    if cfg.get("_error"):
        out.append(("bad", cfg["_error"]))
    if cfg.get("_unknown"):
        out.append(("warn", f"配置里有不认识的键(已忽略): {cfg['_unknown']}"))
    cfg["claude_bin"], note = vb_claude.resolve(cfg)
    out.append(("info", note))
    model = last_model(cfg)
    if os.environ.get("VOLUME_BREATH_NO_PROBE"):
        out.append(("info", "写卷程序认不认你的模型: 按 VOLUME_BREATH_NO_PROBE 跳过"))
    elif model:
        out.append((probe or probe_model)(cfg["claude_bin"], model))
    else:
        out.append(("info", "写卷程序认不认你的模型: 还不知道你用哪个模型(跑过一轮对话或配 model 以后再查)"))
    v = claude_version(cfg)
    out.append(("ok" if v else "warn", f"claude 版本 {v or '读不出(检查 claude_bin 配置)'}; 钩子/接回在 2.1.281、2.1.329 和 2.1.332 上测过"))
    ac, src = auto_compact_state()
    if ac is False:
        out.append(("ok", f"CC 自己的自动压缩已关({src})"))
    else:
        out.append(("warn", "CC 自己的自动压缩是开着的" + (f"({src})" if src else "(没写=默认开)")
                    + "。它到自己的线(窗口九成多)会压一次老式摘要。呼吸的触发线低于它时没事: 先呼吸, 压缩就用不上; "
                      "万一撞上, 老式摘要会在下一次呼吸里原样收成一卷。想彻底只用呼吸, 在 /config 里关掉 Auto-compact。"))
    ic, src = idle_compaction_state()
    if ic is False:
        out.append(("ok", f"空闲自动压缩已关({src})"))
    else:
        out.append(("warn", "空闲自动压缩(idleCompaction)没有关。上游已知问题(anthropics/claude-code#101181): 会话隔一阵回来会被悄悄压缩一次, "
                            "跟呼吸抢。请在 settings.json 里写 \"idleCompaction\": false(本插件不替你改你的设置)。"))
    others = find_other_hooks(cwd)
    if others:
        evs = {}
        for ev, cmd, w in others:
            evs.setdefault(ev, []).append(f"{w}: {cmd}")
        lines = "；".join(f"{ev} × {len(v)}（{v[0]}" + ("…" if len(v) > 1 else "") + "）" for ev, v in evs.items())
        out.append(("warn", "发现别的钩子挂在同样的事件上: " + lines
                    + "。多个钩子会并行跑, 谁都不会被我们关掉; 要留意它们是不是也会改上下文、拦输入或自己压缩(例如记忆类插件在 UserPromptSubmit 里注入内容: "
                      "注入的内容会进会话文件, 被呼吸当成'送进窗里的消息'只留开头 300 字, 不会当对方的话)。"))
    else:
        out.append(("ok", "没发现别的钩子挂在 UserPromptSubmit/Stop/SessionStart/PreCompact/PostToolUse 上"))
    if not engine.in_tmux(env):
        out.insert(0, ("warn", engine.NOT_IN_TMUX))
    else:
        out.append(("info", f"在 tmux 里（窗 {(env or os.environ).get('TMUX_PANE')}）: 回忆写好后窗空闲时自动接回"))
    if cfg.get("_old_mode"):
        out.append(("info", "配置里的 mode 已不再使用（现在只有 tmux 一种），可以删掉"))
    tt, kr = cfg["trigger_tokens"], cfg["keep_raw"]
    if tt < kr * 1.2:
        out.append(("bad", f"trigger_tokens({tt}) 不比 keep_raw({kr}) 大多少, 呼吸压不下去; 触发线至少要比保留量高两成"))
    else:
        out.append(("ok", f"触发线 {tt} token, 保留原话 {kr} token"))
    fb = cfg.get("fallback_tokens") or 0
    ft = cfg.get("force_tokens")
    ft = fb if ft is None else (ft or 0)
    if ft and ft <= tt:
        out.append(("bad", f"强制线 force_tokens({ft}) 不比触发线 {tt} 高: 一开始呼吸就会强制接回, 回忆还没写好也接不了; 强制线要比触发线高"))
    elif ft:
        out.append(("ok", f"强制线 {ft}: 回忆写好后用量到这儿(或屏上出现 Context limit reached)直接接回, 不等放行和核账兵"))
    else:
        out.append(("info", "没设强制线: 只在屏上出现 Context limit reached 时才强制接回"))
    out.append(("info", "用量按 CC 的算法: 送入的 + 那一轮写出来的; 线要配在 CC 的墙以下(墙 ≈ 窗口 − 输出预留, 200k 窗大约 18 万上下, 以你自己窗里实际撞墙的数为准)"))
    gc = cfg.get("graft_cap")
    if gc:
        if gc >= core_near() * tt:
            out.append(("warn", f"graft_cap({gc}) 离触发线 {tt} 太近(≥ {core_near():.0%}): 接回后用量可能仍在触发线附近, 会很快再呼吸一回; 建议配到触发线的 {core_near():.0%} 以下"))
        else:
            out.append(("ok", f"graft_cap {gc}: 接回后目标上限, 离触发线 {tt} 有余量"))
    wp = os.path.expanduser(cfg["words"])
    if not os.path.isfile(wp):
        out.append(("bad", f"写回忆的摘要词文件不在: {wp}(config 的 words)"))
    else:
        wi = vb_notes.words_version_info(wp)
        out.append(("info", vb_notes.words_version_sentence(wi).replace("这回写回忆用的是", "写回忆用的是")
                    + f"；插件自带 {wi['bundled_version']}（{wi['bundled_path']}）"))
        if wi["differs"]:
            out.append(("warn", vb_notes.words_warning(wi)))
        elif wi["bundled_version"] != vb_notes.UNKNOWN_VER:
            out.append(("ok", f"摘要词版本跟插件自带的一致（{wi['version']}）"))
    pf = [os.path.expanduser(p) for p in cfg["persona_files"]]
    have = [p for p in pf if os.path.isfile(p)]
    out.append(("info", f"写卷时带上的人设文件(只读): {have or '没有(没有人设也能写, 口吻用中性的)'}"))
    if cfg["todo_book"]:
        out.append(("ok" if os.path.isfile(os.path.expanduser(cfg["todo_book"])) else "warn",
                    f"待办本: {cfg['todo_book']}" + ("" if os.path.isfile(os.path.expanduser(cfg["todo_book"])) else "(文件不在, 待办核对会跳过)")))
    else:
        out.append(("info", "没配待办本: 待办核对(P11)和归档前核②静默跳过, 不影响呼吸"))
    if cfg.get("audit", True) and not cfg["todo_book"]:
        key = vb_audit.book_key(cfg)
        t, d = vb_audit.auto_paths(cwd, cfg)
        src = ("环境变量 VOLUME_BREATH_BOOK_KEY" if os.environ.get("VOLUME_BREATH_BOOK_KEY") else "config 的 book_key") if key else "按项目目录"
        out.append(("info", f"自动建的两本放 {os.path.dirname(t)}（{src}" + (f"，本子名 {key}" if key else "")
                    + "）；同一目录开多个会话想各记各的账，给每个会话设不同的 VOLUME_BREATH_BOOK_KEY"))
    return out


def render(items):
    tag = {"ok": "[ok]  ", "info": "[info]", "warn": "[注意]", "bad": "[问题]"}
    return "\n".join(f"{tag[l]} {t}" for l, t in items)


def main():
    cwd = sys.argv[1] if len(sys.argv) > 1 else os.getcwd()
    items = check(cwd)
    print(render(items))
    return 1 if any(l == "bad" for l, _ in items) else 0


if __name__ == "__main__":
    sys.exit(main())
