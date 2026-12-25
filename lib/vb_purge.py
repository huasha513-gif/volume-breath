#!/usr/bin/env python3
"""0.2.45: 名单上带 "texts" 的句子, 从会话文件、回忆卷、回忆块、整份备份里一并抹掉。

做法: 原地按同样的字节数盖成 *, 不挪任何一行的位置(窗正在往会话文件末尾写也不会丢行, 存根里记的行号照样指得对);
卷、keep、目录、地标、回忆块改过字以后把指纹重封。只认一字不差的整句; 回忆里用别的话转述的不在此列。
"""
import glob
import hashlib
import json
import os

MIN_CHARS = 4           # 太短的"句子"会把不相干的地方一起盖掉
CHUNK = 1 << 24


def forms(text):
    """一句话在文件里可能的字节样子: 原样, 和 JSON 字符串里的两种转义写法."""
    out = {text, json.dumps(text, ensure_ascii=False)[1:-1], json.dumps(text)[1:-1]}
    return sorted((f.encode("utf-8") for f in out), key=len, reverse=True)


def load_texts(path):
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        got = raw.get("texts") or []
    except (OSError, ValueError, AttributeError):
        return [], []
    ok = [t for t in got if isinstance(t, str) and len(t.strip()) >= MIN_CHARS]
    return ok, [t for t in got if t not in ok]


def scrub_file(path, needles):
    """原地盖掉; 返回盖了几处. 大文件分块读, 块与块之间留够一句话的重叠."""
    keep = max(len(n) for n in needles) - 1
    hits = 0
    with open(path, "r+b") as f:
        pos, tail = 0, b""
        while True:
            f.seek(pos)
            chunk = f.read(CHUNK)
            if not chunk:
                break
            buf = tail + chunk
            base = pos - len(tail)
            for n in needles:
                i = buf.find(n)
                while i >= 0:
                    f.seek(base + i)
                    f.write(b"*" * len(n))
                    buf = buf[:i] + b"*" * len(n) + buf[i + len(n):]
                    hits += 1
                    i = buf.find(n, i + len(n))
            pos += len(chunk)
            tail = buf[-keep:] if keep else b""
    return hits


def files_under(roots):
    for r in roots:
        if os.path.isfile(r):
            yield r
        for d, _, names in os.walk(r, followlinks=True):
            for n in names:
                yield os.path.join(d, n)


def _sha(t):
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def _rewrite(path, text):
    tmp = path + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def recall_sha(session_path):
    """会话里最后一份回忆块的指纹(跟引擎开工时核的算法一样)."""
    got = None
    with open(session_path, "rb") as f:
        for line in f:
            if b'"isCompactSummary"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("isCompactSummary"):
                c = (d.get("message") or {}).get("content")
                got = _sha(c if isinstance(c, str) else json.dumps(c, ensure_ascii=False))
    return got


def reseal(vol_dir, session_path, parse_volume):
    """改过字的卷册重封指纹: 正文/keep/目录/地标/回忆块. 返回改了几项."""
    n = 0
    idx = os.path.join(vol_dir, "index.jsonl")
    if os.path.isfile(idx):
        with open(idx, encoding="utf-8") as f:
            rows = [json.loads(l) for l in f if l.strip()]
        for e in rows:
            new = {}
            if e.get("body_sha256") and os.path.isfile(os.path.join(vol_dir, e["file"])):
                with open(os.path.join(vol_dir, e["file"]), encoding="utf-8") as f:
                    new["body_sha256"] = _sha(parse_volume(f.read())[1].rstrip())
            for k in ("keep", "idx"):
                p = e.get(k + "_file")
                if p and e.get(k + "_sha256") and os.path.isfile(os.path.join(vol_dir, p)):
                    with open(os.path.join(vol_dir, p), encoding="utf-8") as f:
                        new[k + "_sha256"] = _sha(f.read())
            n += sum(1 for k, v in new.items() if e.get(k) != v)
            e.update(new)
        _rewrite(idx, "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in rows))
    last = os.path.join(vol_dir, "last_block.json")
    if os.path.isfile(last):
        with open(last, encoding="utf-8") as f:
            meta = json.load(f)
        new = {}
        lm = os.path.join(vol_dir, "landmarks.md")
        if meta.get("landmarks_sha256") and os.path.isfile(lm):
            with open(lm, encoding="utf-8") as f:
                new["landmarks_sha256"] = _sha(f.read())
        if meta.get("block_sha256"):
            got = recall_sha(session_path)
            if got:
                new["block_sha256"] = got
        n += sum(1 for k, v in new.items() if meta.get(k) != v)
        meta.update(new)
        _rewrite(last, json.dumps(meta, ensure_ascii=False, indent=1))
    return n


def purge(texts, session_path, vol_dir, roots, parse_volume):
    """roots = 卷册目录以外还要扫的(本会话各回的 runs 目录等). 返回 {"files": 动过几个, "hits": 几处, "resealed": 几项, "failed": [读写不了的]}."""
    needles = [b for t in texts for b in forms(t)]
    out = {"files": 0, "hits": 0, "resealed": 0, "failed": []}
    for p in files_under([session_path, vol_dir] + list(roots)):
        try:
            k = scrub_file(p, needles)
        except OSError:
            out["failed"].append(p)
            continue
        if k:
            out["files"] += 1
            out["hits"] += k
    out["resealed"] = reseal(vol_dir, session_path, parse_volume)
    return out


def pending(texts, done_path):
    """只扫没抹过的(整份备份很大, 不每回重扫)."""
    try:
        with open(done_path, encoding="utf-8") as f:
            done = set(json.load(f))
    except (OSError, ValueError):
        done = set()
    return [t for t in texts if _sha(t) not in done], done


def mark_done(texts, done, done_path):
    _rewrite(done_path, json.dumps(sorted(done | {_sha(t) for t in texts})))


def runs_of(runs_root, sid):
    return sorted(glob.glob(os.path.join(runs_root, f"{sid[:8]}_*")))
