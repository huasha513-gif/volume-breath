#!/usr/bin/env python3
"""0.2.35 接回时按名单删: 名单上的记录(整轮)在接回改写时换成一行存根, 接回后窗里就没有了.

规矩:
  * 名单只能人工写(state/drop_list_<会话号>.json), 程序不自己猜、不自己加.
  * 名单里的 uuid 只认"这回保留段里的"; 不在保留段里的(已经处理过的、更早被收进卷的)不算错, 记一笔跳过.
  * 全删或全不删: 名单上在保留段里的这几条, 必须是"工具调用跟工具结果成对都在名单里"的完整几轮,
    不许删保留段第一条和最后一条; 有一处对不上, 整份名单这回不动, 原话原样留着, 记一笔岔路.
  * 一整份名单换成一条存根(user 记录, 带 dropStub: true), 摆在名单上第一条所在的位置, 追加在分界线前面. 原件还在会话文件里(只是不在链上).
  * 回忆卷: 同一份名单上的原话, 写新卷时不进素材("名单上的不写"); 卷的原话指纹/切点仍按原件算, 不受影响.

这里只放纯函数(不碰会话文件写入、不碰配置); 接线在 core.py.
"""
import datetime
import json
import uuid as _uuid

DEFAULT_STUB = "〔这里有 {n} 条记录，她令删，原文不留〕"
NEIGHBOR = 12      # 名单那几段两头各看这么多条没删的, 查有没有工具调用/结果跟名单里的对不上


def load_list(path):
    """读名单. 返回 (规格, 错误). 规格 = {"uuids": [...按名单顺序去重], "stub_text": 一行存根字, "meta": 原样}; 文件不在返回 (None, None)."""
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as ex:
        return None, f"名单读不懂: {path}: {ex}"
    if not isinstance(raw, dict) or not isinstance(raw.get("drop"), list):
        return None, f"名单格式不对(要 {{\"drop\": [...]}}): {path}"
    uu, seen = [], set()
    for it in raw["drop"]:
        u = it.get("uuid") if isinstance(it, dict) else it
        if not isinstance(u, str) or len(u) < 8:
            return None, f"名单里有不是 uuid 的条目: {it!r}"
        if u not in seen:
            seen.add(u)
            uu.append(u)
    text = raw.get("stub_text")
    if text is not None and (not isinstance(text, str) or not text.strip()):
        return None, "名单里 stub_text 不是非空字符串"
    return {"uuids": uu, "stub_text": text.strip() if text else None, "meta": raw.get("meta")}, None


def tool_ids(d):
    """一条记录里的 (tool_use id 集合, tool_result 的 tool_use_id 集合)."""
    c = (d.get("message") or {}).get("content")
    uses, results = set(), set()
    if isinstance(c, list):
        for b in c:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use" and b.get("id"):
                uses.add(b["id"])
            elif b.get("type") == "tool_result" and b.get("tool_use_id"):
                results.add(b["tool_use_id"])
    return uses, results


def plan(sess, preserved, spec):
    """返回 (新名单, 信息, 不能删的原因). 新名单 = 保留名单里把名单上的几条拿掉、第一处换成存根占位(PLACEHOLDER 记在信息里); 不能删时新名单是 None.
    信息: {"n": 删了几条, "skipped": 名单里不在保留段的 uuid 列表, "first": 占位前一条, "dropped": [...]}."""
    want = set(spec["uuids"])
    pos = {u: i for i, u in enumerate(preserved)}
    hit = [u for u in preserved if u in want]
    skipped = [u for u in spec["uuids"] if u not in pos]
    info = {"n": len(hit), "skipped": skipped, "dropped": hit}
    if not hit:
        return None, info, ""
    if preserved[0] in want:
        return None, info, "名单要删保留段的第一条, 这条是接回后链的开头, 不能删"
    if preserved[-1] in want:
        return None, info, "名单要删保留段的最后一条, 这条是接回后新话的接点, 不能删"
    uses, results = set(), set()
    for u in hit:
        a, b = tool_ids(sess.record(u))
        uses |= a
        results |= b
    if uses != results:
        lone = sorted((uses ^ results))[:5]
        return None, info, f"名单里工具调用跟工具结果没配成对(工具号 {lone}), 删了会留下半截, 整份不动"
    idx = sorted(pos[u] for u in hit)
    near = set()
    for i in idx:
        for k in range(max(0, i - NEIGHBOR), min(len(preserved), i + NEIGHBOR + 1)):
            if preserved[k] not in want:
                near.add(preserved[k])
    for u in near:
        a, b = tool_ids(sess.record(u))
        if (a | b) & (uses | results):
            return None, info, f"名单外的记录 {u[:8]} 还连着名单里的工具调用/结果, 删了会留下半截, 整份不动"
    out, placed = [], False
    for u in preserved:
        if u in want:
            if not placed:
                out.append(None)          # 存根占位, 接线处换成存根的 uuid
                placed = True
            continue
        out.append(u)
    info["first"] = preserved[idx[0] - 1]
    return out, info, ""


def stub_line(common, parent, text, n, ts=None):
    """存根记录那一行(字符串, 带换行). common = 会话里随手一条 user/assistant 记录的公共字段(cwd/sessionId/version…)."""
    ts = ts or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    u = str(_uuid.uuid4())
    d = {"parentUuid": parent, "isSidechain": False, "promptId": str(_uuid.uuid4()), "type": "user",
         "message": {"role": "user", "content": text}, "uuid": u, "timestamp": ts, **common,
         "dropStub": {"n": n}}
    return u, json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n"
