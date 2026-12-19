#!/usr/bin/env python3
"""0.2.29 接回瘦身: 保留段里"太大的工具结果"和"工具截图"换成存根(只动工具结果, 对方的话/我的话/对方发的图一字不动).

做法(见 README "接回瘦身"一节):
  * 接回时, 保留名单里每条带大 tool_result 的记录, 在会话文件末尾(分界线之前)追加一份"存根副本": 新 uuid、其余字段照抄,
    只有 tool_result 的正文换成 头约 N token + 一行"原件在 <备份会话路径> 第 K 条" + 尾约 N token, 里头的图换成一行说明;
    保留名单里这条的 uuid 换成存根副本的 uuid. 原件还在会话文件里(只是不在链上), 备份里也有.
  * 存根副本带 stubOf = {uuid, line, sha256, file}: 指向原件. 原话指纹(vol_xxxx 的 raw_sha256)仍按原件那行字节算(Session.raw_sha),
    所以存根只存在于接回那份里, 核对用的指纹不受影响.
  * 通话工具(her_call_tools)的结果里有对方在电话里说的话, 一律不换. 对方打的字(user 文本)、对方发的图(user 记录里直接带的图)根本不在这条路上.

这里只放纯函数(不碰会话文件、不碰配置); 开关和估量在 core.py.
"""
import copy
import hashlib
import json
import uuid as _uuid

MEDIA_TYPES = ("image", "document")
TRACK_MIN_CHARS = 400          # 读会话时只记正文不短于这么多字的 tool_result(再短的不可能过阈值; 阈值不许设得比它小)
NOTE_CHARS = 140               # 存根里那一行说明(含路径)约占多少字, 估量用
MEDIA_NOTE_CHARS = 120         # 一张图换成的说明行约占多少字(含 content 块的壳), 估量用


def jlen(s):
    """一段文字放进 JSON 以后占多少字(跟 core._lean 数 chars 同一个口径)."""
    return len(json.dumps(s, ensure_ascii=False)) - 2


def blocks_of(d):
    c = (d.get("message") or {}).get("content")
    return c if isinstance(c, list) else []


def _texts_and_media(x):
    """tool_result.content(字符串或块列表) → (文字列表, 图/文档块列表)."""
    if isinstance(x, str):
        return [x], []
    texts, media = [], []
    for y in x if isinstance(x, list) else []:
        if not isinstance(y, dict):
            continue
        if y.get("type") == "text" and isinstance(y.get("text"), str):
            texts.append(y["text"])
        elif y.get("type") in MEDIA_TYPES:
            media.append(y)
    return texts, media


def measure(d, skip=(), media_chars=None):
    """读会话时用: 一条 user 记录里每个 tool_result 块(按第几个 tool_result 编号 o)的 T=文字占的字数(JSON 口径)、m=图数、mc=这些图估量时占的字数.
    skip: 跟 tool_result 一一对上的布尔表, True = 这块不动(通话工具). 只记 T 不短于 TRACK_MIN_CHARS 或带图的块. 没有可记的返回 None.
    media_chars: 给一个图块返回它估量占多少字的函数(core 的 _strip_media 口径); 缺省按固定 4002."""
    out, o = [], -1
    for b in blocks_of(d):
        if not (isinstance(b, dict) and b.get("type") == "tool_result"):
            continue
        o += 1
        if o < len(skip) and skip[o]:
            continue
        texts, media = _texts_and_media(b.get("content"))
        t = sum(jlen(x) for x in texts)
        if t >= TRACK_MIN_CHARS or media:
            mc = sum((media_chars(m) if media_chars else 4002) for m in media)
            out.append({"o": o, "T": t, "m": len(media), "mc": mc})
    return out or None


class Params:
    """换存根的口径. ratio = 这个会话每个 JSON 字约多少 token(切点估量用的那个 ratio, 接回时必须用同一个, 两边才对得上)."""
    def __init__(self, ratio, threshold=1500, head=300, tail=300, images=True):
        self.ratio = max(1e-6, float(ratio))
        self.threshold, self.head, self.tail, self.images = int(threshold), int(head), int(tail), bool(images)

    def dump(self):
        return {"ratio": self.ratio, "threshold": self.threshold, "head": self.head, "tail": self.tail, "images": self.images}

    @classmethod
    def load(cls, x):
        return cls(x["ratio"], x["threshold"], x["head"], x["tail"], x["images"])

    def head_chars(self):
        return int(self.head / self.ratio)

    def tail_chars(self):
        return int(self.tail / self.ratio)

    def big(self, t):
        """正文 T 个字(JSON 口径)要不要换: 估出来超过阈值, 且换了真能省(头尾加说明行比原文短一截)."""
        keep = self.head_chars() + self.tail_chars() + NOTE_CHARS
        return t * self.ratio > self.threshold and t > keep * 1.25


def saved_chars(trs, p):
    """估量用: trs(measure 的结果)按 p 换了以后一条记录少多少字(JSON 口径)."""
    s = 0
    for e in trs or ():
        if p.big(e["T"]):
            s += e["T"] - (p.head_chars() + p.tail_chars() + NOTE_CHARS)
        if p.images and e["m"]:
            s += max(0, e["mc"] - e["m"] * MEDIA_NOTE_CHARS)
    return max(0, s)


def stub_text(text, head_chars, tail_chars, note):
    """头 head_chars 字 + 说明行 + 尾 tail_chars 字. 头尾尽量落在行边界上(往里找 15% 范围内最近的换行), 找不到就硬切."""
    n = len(text)
    h, t = head_chars, tail_chars
    if n <= h + t:
        return None
    k = text.rfind("\n", max(0, h - int(h * 0.15)), h)
    head = text[:k] if k > 0 else text[:h]
    k = text.find("\n", n - t, n - t + int(t * 0.15) + 1)
    tail = text[k + 1:] if 0 <= k < n - 1 else text[n - t:]
    return f"{head}\n{note}\n{tail}"


def note_text(mid_tokens, mid_chars, path, line):
    return f"〔存根：工具结果太长，中间约 {mid_tokens} token（{mid_chars} 字）已略。原件在 {path} 第 {line} 条〕"


def media_note(kind, path, line):
    return f"〔存根：这里原有一{'份文档' if kind == 'document' else '张工具截图'}，已略。原件在 {path} 第 {line} 条〕"


def line_sha(raw):
    return hashlib.sha256(raw).hexdigest()


def stub_record(d, p, path, line, orig_sha, skip=(), media_chars=None):
    """给一条记录(user, 带 tool_result)做存根副本. 返回 (新记录 dict, 统计) ; 没有要换的返回 (None, None).
    path/line: 备份会话路径和原件在里面的行号(第几条, 从 1 数); orig_sha: 原件那行原样字节的 sha256.
    新记录: 新 uuid、parentUuid 照原件(调用方按名单再改)、toolUseResult 去掉(它是原结果的结构化副本, 很大, 也不送进请求)、加 stubOf."""
    new = copy.deepcopy(d)
    blocks = blocks_of(new)
    st = {"text_blocks": 0, "media": 0, "chars_before": 0, "chars_after": 0}
    o = -1
    for b in blocks:
        if not (isinstance(b, dict) and b.get("type") == "tool_result"):
            continue
        o += 1
        if o < len(skip) and skip[o]:
            continue
        x = b.get("content")
        texts, media = _texts_and_media(x)
        t = sum(jlen(s) for s in texts)
        full = "\n".join(texts)
        new_text = None
        if texts and p.big(t):
            esc = t / max(1, len(full))                 # JSON 字数 / 原文字数: 头尾按原文字数切, 折回 JSON 口径跟估量对上
            hc, tc = int(p.head_chars() / esc), int(p.tail_chars() / esc)
            mid = max(0, len(full) - hc - tc)
            note = note_text(int(mid * esc * p.ratio), mid, path, line)
            new_text = stub_text(full, hc, tc, note)
        if new_text is None and not (p.images and media):
            continue
        st["chars_before"] += t + (sum((media_chars(m) if media_chars else 4002) for m in media) if p.images else 0)
        if isinstance(x, str):
            b["content"] = new_text
            st["text_blocks"] += 1
        else:
            out, done_text = [], False
            for y in x:
                if isinstance(y, dict) and y.get("type") == "text" and new_text is not None:
                    if not done_text:
                        out.append({"type": "text", "text": new_text})
                        done_text = True
                        st["text_blocks"] += 1
                elif isinstance(y, dict) and y.get("type") in MEDIA_TYPES and p.images:
                    out.append({"type": "text", "text": media_note(y["type"], path, line)})
                    st["media"] += 1
                else:
                    out.append(y)
            b["content"] = out
        st["chars_after"] += sum(jlen(s) for s in _texts_and_media(b["content"])[0])
    if not (st["text_blocks"] or st["media"]):
        return None, None
    new.pop("toolUseResult", None)
    new["uuid"] = str(_uuid.uuid4())
    new["stubOf"] = {"uuid": d["uuid"], "line": line, "sha256": orig_sha, "file": path}
    return new, st
