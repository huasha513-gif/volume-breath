#!/usr/bin/env python3
"""0.2.35 做接回删除名单(人工挑行号, 程序不猜): 读会话文件里你指定的行范围, 把里头有 uuid 的记录写成名单, 并打一份清单(行号/时刻/种类/头二十个字)给人过目.

用法:
  python3 tools/drop_list_make.py <会话.jsonl> --lines 331503-331528 --lines 331540-331571 [--stub-text '〔…〕'] [--out state/drop_list_<会话号>.json] [--review review.md]
行范围按文件第几行(从 1 数, 含两头). 只收有 uuid 的 user/assistant/attachment/system 记录; 没写 --out 只打清单不写名单.
"""
import argparse
import datetime
import json
import sys


def label(d):
    t = d.get("type")
    m = d.get("message") or {}
    c = m.get("content")
    if t == "attachment":
        a = d.get("attachment") or {}
        p = a.get("prompt") if isinstance(a.get("prompt"), str) else json.dumps(a, ensure_ascii=False)
        return f"附件/{a.get('type')}", p
    if isinstance(c, str):
        return t, c
    if isinstance(c, list):
        kinds = [b.get("type") for b in c if isinstance(b, dict)]
        for b in c:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text":
                return t + "/" + "+".join(kinds), b.get("text", "")
            if b.get("type") == "tool_use":
                return t + "/工具调用", f"{b.get('name')} {json.dumps(b.get('input'), ensure_ascii=False)}"
            if b.get("type") == "tool_result":
                x = b.get("content")
                if isinstance(x, list):
                    x = " ".join("[图]" if y.get("type") == "image" else y.get("text", "") for y in x if isinstance(y, dict))
                return t + "/工具结果", str(x)
            if b.get("type") == "thinking":
                return t + "/思考", b.get("thinking", "")
        return t + "/" + "+".join(kinds), ""
    return t + (("/" + d["subtype"]) if d.get("subtype") else ""), str(d.get("content") or "")


def nz(ts):
    try:
        x = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")) + datetime.timedelta(hours=13)
        return x.strftime("%m-%d %H:%M:%S")
    except Exception:
        return ts or ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("session")
    ap.add_argument("--lines", action="append", required=True)
    ap.add_argument("--stub-text")
    ap.add_argument("--out")
    ap.add_argument("--review")
    a = ap.parse_args()
    rngs = []
    for r in a.lines:
        lo, _, hi = r.partition("-")
        rngs.append((int(lo), int(hi or lo)))
    rows, uuids = [], []
    with open(a.session, "rb") as f:
        for i, raw in enumerate(f, 1):
            if not any(lo <= i <= hi for lo, hi in rngs):
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if not d.get("uuid") or d.get("isSidechain") or d.get("type") not in ("user", "assistant", "attachment", "system"):
                continue
            k, txt = label(d)
            uuids.append(d["uuid"])
            rows.append((i, nz(d.get("timestamp")), k, txt.replace("\n", " ")[:20], d["uuid"]))
    lines = [f"共 {len(rows)} 条记录, 行范围 {a.lines}", "", "| 行 | 时刻(新西兰) | 种类 | 头二十字 | uuid |", "|---|---|---|---|---|"]
    lines += [f"| {i} | {t} | {k} | {h} | {u[:8]} |" for i, t, k, h, u in rows]
    out = "\n".join(lines)
    if a.review:
        with open(a.review, "w", encoding="utf-8") as f:
            f.write(out + "\n")
    print(out)
    if a.out:
        spec = {"version": 1, "drop": [{"uuid": u, "line": r[0]} for u, r in zip(uuids, rows)],
                "meta": {"made_from": a.session, "lines": a.lines}}
        if a.stub_text:
            spec["stub_text"] = a.stub_text
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False, indent=1)
        print("名单已写:", a.out, file=sys.stderr)


if __name__ == "__main__":
    main()
