#!/usr/bin/env python3
"""写卷(和核账兵、背书考)用哪个 claude 程序。

配置里写了 claude_bin(或环境变量 VOLUME_BREATH_CLAUDE)就用它; 没写就在本机找版本最新的那个。
新模型常常要求更新的 Claude Code: 旧程序直调会回 "does not support this model", 这时按版本换下一个更新的。
"""
import glob
import os
import re
import shutil
import subprocess

UNSUPPORTED_RE = re.compile(r"does not support this model|version \S+ or (?:newer|later) is required", re.I)
REQUIRED_RE = re.compile(r"version\s+(\d+\.\d+\.\d+)\s+or\s+(?:newer|later)\s+is\s+required", re.I)
VER_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def version_of(path):
    try:
        r = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=20,
                           env={**os.environ, "VOLUME_BREATH_INNER": "1"})
    except (OSError, subprocess.SubprocessError):
        return None
    m = VER_RE.search(r.stdout or "")
    return tuple(map(int, m.groups())) if m else None


def ver_text(v):
    return ".".join(map(str, v)) if v else "读不出"


def candidates(patterns=(), extra=()):
    """本机能找到的 claude: extra(点名的几个) + PATH 里每一个 + patterns(通配路径, 支持 ~)。
    同一个真文件只留一份; 读不出版本号的不要。返回 [(版本, 路径)], 版本高的在前(同版本保持找到的先后)。"""
    paths = [p for p in extra if p]
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if d:
            paths.append(os.path.join(d, "claude"))
    for pat in patterns or ():
        paths += sorted(glob.glob(os.path.expanduser(pat)))
    seen, out = set(), []
    for p in paths:
        full = p if os.path.dirname(p) else shutil.which(p)
        if not full or not os.path.isfile(full) or not os.access(full, os.X_OK):
            continue
        real = os.path.realpath(full)
        if real in seen:
            continue
        seen.add(real)
        v = version_of(full)
        if v:
            out.append((v, full))
    out.sort(key=lambda x: x[0], reverse=True)
    return out


def pinned(cfg):
    """人自己指定的那一个(配置文件里写了 claude_bin, 或环境变量); 没指定 = None。"""
    if "claude_bin" in (cfg.get("_user_keys") or []) and cfg.get("claude_bin"):
        return cfg["claude_bin"]
    return os.environ.get("VOLUME_BREATH_CLAUDE") or None


def resolve(cfg):
    """→ (路径, 一句说明)。什么都找不到就退回 cfg 里原来那个。"""
    p = pinned(cfg)
    if p:
        return p, f"写卷程序: {p}(配置指定, 版本 {ver_text(version_of(p))})"
    found = candidates(cfg.get("claude_search"), extra=(cfg.get("claude_bin"),))
    if not found:
        return cfg.get("claude_bin") or "claude", "写卷程序: 本机没找到能读出版本号的 claude, 照旧用 " + str(cfg.get("claude_bin"))
    v, path = found[0]
    more = "、".join(ver_text(x) for x, _ in found[1:])
    return path, f"写卷程序: {path}(版本 {ver_text(v)}, 本机找到的最新{'; 另有 ' + more if more else ''})"


def newer_than(current, tried, patterns=(), error=""):
    """current 认不了模型时换谁: 没试过、比它新、且够得上报错里要的版本; 版本高的先。没有 = None。"""
    cur = version_of(current) or (0, 0, 0)
    m = REQUIRED_RE.search(error or "")
    need = tuple(map(int, m.group(1).split("."))) if m else (0, 0, 0)
    done = {os.path.realpath(t) for t in list(tried) + [current] if t}
    for v, p in candidates(patterns):
        if v > cur and v >= need and os.path.realpath(p) not in done:
            return p
    return None
