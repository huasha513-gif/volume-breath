#!/usr/bin/env python3
"""待办本理账盖日期: 窗报"整理好了"那一刻, 在待办本最上面(标题之后、第一条之前)插一行理账日期, 一看就知道哪件是哪天攒下来的.
只在最上面加一行, 别处一个字不动; 同一回呼吸只盖一次(调用方用 run 目录里的记号文件保证); 写法: 断言新字节 ≥ 原字节、写临时文件、原子替换."""
import datetime
import os

WEEK_ZH = "一二三四五六日"
WEEK_EN = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def stamp_line(when, vol=None, lang="zh"):
    wd, ts = when.weekday(), when.strftime("%Y-%m-%d")
    hm = when.strftime("%H:%M")
    if str(lang or "zh").lower().startswith("zh"):
        v = f"（卷 {vol}）" if vol else ""
        return f"## 〔理账·{ts} 周{WEEK_ZH[wd]} {hm} 呼吸那回理的{v}；这一行以上是之后新记的〕"
    v = f" (vol {vol})" if vol else ""
    return f"## [Tidied · {ts} {WEEK_EN[wd]} {hm} · at breath{v}; entries above this line were added after]"


def insert_stamp(text, line):
    """返回插好的新文本. 位置: 第一个 "# " 标题之后的空行之后(也就是第一条之前); 没有标题就放在开头那几行 ">" 说明和空行之后. 只加不减."""
    L = text.split("\n")
    t = next((i for i, l in enumerate(L) if l.startswith("# ")), None)
    i = (t + 1) if t is not None else 0
    while i < len(L) and (not L[i].strip() or (t is None and L[i].startswith(">"))):
        i += 1
    if i >= len(L):
        return text.rstrip("\n") + ("\n\n" if text.strip() else "") + line + "\n"
    return "\n".join(L[:i] + [line, ""] + L[i:])


def stamp_book(path, when=None, vol=None, lang="zh", tries=3):
    """给待办本盖章. 返回 True = 盖上了. 读写出错、没写成都返回 False(不抛, 不拦呼吸)."""
    when = when or datetime.datetime.now().astimezone()
    line = stamp_line(when, vol, lang)
    for _ in range(tries):
        try:
            st = os.stat(path)
            with open(path, "rb") as f:
                old = f.read()
            new = insert_stamp(old.decode("utf-8"), line).encode("utf-8")
            assert len(new) >= len(old), "新字节比原字节少, 不写"
            tmp = f"{path}.{os.getpid()}.stamp.tmp"
            with open(tmp, "wb") as f:
                f.write(new)
            os.chmod(tmp, st.st_mode & 0o7777)
            st2 = os.stat(path)
            if (st2.st_mtime_ns, st2.st_size) != (st.st_mtime_ns, st.st_size):   # 读完到换之前窗又写了: 重来
                os.unlink(tmp)
                continue
            os.replace(tmp, path)
            return True
        except (OSError, UnicodeDecodeError, AssertionError):
            return False
    return False
