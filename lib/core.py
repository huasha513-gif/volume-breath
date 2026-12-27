#!/usr/bin/env python3
"""volume-breath 核心: 长会话"分卷呼吸"的写卷 / 核对 / 归档 / 接回.

一次呼吸 = 备份会话文件 → 选切点 → 用同一个模型直调写"新的一卷"(五栏, 程序逐字核原话) → 看要不要归档最老的卷
→ 拼回忆块 → 往会话文件末尾追加两行(compact_boundary + 回忆块) → 重新读档. 旧卷一字不改.
接回(重新读档)只有 tmux 自动一种, 见 engine.py.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vb_claude  # noqa: E402
import vb_imgsize  # noqa: E402
import vb_stub  # noqa: E402
import vb_drop  # noqa: E402
import vb_cap  # noqa: E402
import vb_keepin  # noqa: E402
import vb_rollup  # noqa: E402

BIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BIN)


# —— 可调常数(config.py 的配置优先; 这里是缺省) ——
ARCHIVE_THRESHOLD_TOKENS = 50000
ARCHIVE_FULL_KEEP = 2
ARCHIVE_MAX_PER_BREATH = 2
TOKENS_PER_CHAR = 0.8
DAY_GAP_H = 4.0
NIGHT_SPAN_MAX_H = 24.0             # 同一夜(一串隔不到 DAY_GAP_H 的卷)从头到尾最长这么多小时, 超了就切开
TOPIC_GAP_MIN = 20.0
CUT_BAND = (0.5, 1.5)
DAY_BAND = (0.4, 1.5)
GRAFT_NEAR_TRIGGER = 0.8            # 0.2.10: graft_cap 超过触发线的这个比例就报出来(接回后离触发线太近, 会连环呼吸)
GRAFT_OVER_DEFAULT = 1.25           # 0.2.10: 没配 graft_cap 时, 可留原话上限 = keep_raw 的这么多倍(再不会比老办法的 1.5 倍高)
NEW_VOL_TOKENS = 10000              # 0.2.10: 估接回后回忆块时, 给这回新写的一卷留的余量(一卷约 1 万字×0.8)
PACK_FALLBACK_TOKENS = 40000        # 0.2.10: 会话里一份开场包都找不到时, 估接回后新贴的开场包占多少
SYS_OVERHEAD_TOKENS = 20000         # 0.2.15: 估接回后总量时, 开场包以外还漏估的固定部分(系统提示+工具说明+各种附件, 实测两回都少估约 2 万); 有上一回接回的真用量校正就用校正值
OVERHEAD_MAX_TOKENS = 80000         # 0.2.15: 校正值上限(防一回异常数把下回的可留量压到太小)
MAX_CHARS = 20000
WRITE_RETRIES = 2
RETRY_WAIT = 120
FIX_ROUNDS = 2
TIME_SLACK_MIN = 15
BANNED = ()                      # 禁词表(配置 banned_words 填; 出现就判红)
PERSONA_MAX_CHARS = 40000
LANDMARK_CHARS = 2500
LANDMARK_SEED_SHARE = 0.8
LANDMARK_MAX_LINES = 30
TODO_MIN_HITS = 3
APPENDIX_RE = re.compile(r"^#+\s*(?:【附录|Appendix)")
GAP_PENDING = "gap_pending.md"
GAP_PENDING_NOTE = ("> 本文件由呼吸程序只追加（不改你的待办本）：每次呼吸写好新卷，新卷②里没办完的事跟你的待办本逐条对，"
                    "对不上的原样记在这里（卷号、行号、原文一字不改、核出时刻）。醒来逐条归位：真漏了就记进待办本；"
                    "已经办了或作废了，在那条下面加一行“↳ 处置：……”。")
GAP_TITLE = "【呼吸核出漏记·待归位】"
TZ_LABEL = "本地时间"            # 场景注语和卷头里写的时区叫法
HUMAN = "对方"                   # 卷里对人的称呼; 配置 human_label 换(见 apply_labels)
COLS = ("①对方纠正过的和立的规矩", "②答应对方的事、对方交代的活", "③按天写发生了什么", "④对方的原话", "⑤对方定过的数")
KEEP_COLS = (0, 1, 3, 4)
SCENE_OLD = "前面已经有的回忆卷原样保留，不要复述；只把它们之后、切点之前的这一段写成新的一卷。"
SCENE_QUOTE = "引用对方的原话一律用「」，别的引号不算对方的原话。"
TAGS = ("[原话]", "[见到]", "[推测]")
TAG_RE = re.compile(r"^(\s*(?:[-*•]\s*)?(?:\d{1,2}[:：]\d{2}(?::\d{2})?(?:\s*[–—~～-]\s*\d{1,2}[:：]\d{2}(?::\d{2})?)?\s*)?)(\[原话\]|\[见到\]|\[推测\])\s*")
MARK_RE = re.compile(r"\s*〔(沿用|取代)\s*#\s*(\d+\.[15]\.\d+)\s*(?:[｜|]\s*证据\s*[:：]?\s*「([^「」\n]{1,300})」)?\s*〕")
SUP_NOTE = "（已被卷 {n} 取代）"
CORR_HEAD = "〔核出来的更正·程序原样放的，不经我的手改写〕以前的卷里这几处引号里的字不是对方的原话，以这里为准（旧卷一字不改）："
CORR_END = "〔更正完〕"
CORR_HEAD_TAG = ("〔核出来的更正·来源标·程序原样放的，不经我的手改写〕以前的卷里③栏这几行的来源标，程序拿锚点逐字核过，"
                 "跟当时写的不一样，以这里为准（旧卷一字不改）：")
CORR_HEAD_COUNT = "〔核出来的更正·来源标〕"
CORR_KIND_QUOTE, CORR_KIND_DEMOTE, CORR_KIND_RECOVER = "引号", "降档", "有原话"   # 更正册每条的 kind; 没写 kind 的老条都是"引号"
RECENT_TAG = "〔最近我们怎么样〕"
RECENT_RE = re.compile(r"(?m)^[ \t]*[-*•]?[ \t]*〔最近我们怎么样〕[ \t]*[:：]?[ \t]*(.*)$")
RECENT_MAX = 80
RECENT_BAN_RE = re.compile(r"红线|称呼|规矩|不许|必须|待办|[「」『』“”\"]")
ITEM_DONE_RE = re.compile(r"办完|做完|已完成|完成了|已交付|交付了|完结|已上线|收尾了|已收口|已闭环|闭环了|备查|不做了|\bdone\b|\bfinished\b|\bcompleted\b", re.I)
ITEM_OPEN_RE = re.compile(r"还没|没办|未办|没做|没上线|没装|没合|没验|在等|卡在|待对方|下一步|\bpending\b|\bnot yet\b|\bblocked\b", re.I)
TODO_ID_RE = re.compile(r"(?<![A-Za-z0-9])(?:[A-Z]{1,2}\d{1,3}|#\d{2,4})(?![0-9])")

COLUMN_RULES = (
    "〔这一卷的格式〕正文按固定五栏写，顺序和栏目名一字不改，每个栏目名单独占一行：" + "、".join(COLS) + "。\n"
    "①栏写对方纠正过的和对方立的规矩；②栏写答应对方的事和对方交代的活，一件一行，每条写明截至哪年哪月哪日几点办到哪、谁在等；"
    "已经记进待办或交接本的也照样一条条列出来，带上编号（如“见正本 B103”），不许只写一句“都记进待办了”。"
    "③栏按天写发生了什么，每天一段，段首一行是年月日锚，下面一行一件事，宁长勿漏；每行开头标来源，三选一："
    "[原话]=这一行带着对方的原话（「」里一字不差）；[见到]=素材里直接看得到的事，行里带一个「」逐字锚点（素材里对方的话或你回对方的话里连续的一小段）；"
    "[推测]=你自己的判断、素材里没有直接写的。拿不准就标[推测]。年月日锚那一行不用标。\n"
    "④栏一行一句，样子是“- 2026-01-02 21:30 「对方的原话」”：只收对方自己说的、对你特别重要的话，引号里一字不差照素材抄，"
    "时刻照对方那句行首抄；对方难受、崩溃时说的话照第 5 条，不进④栏。\n"
    "⑤栏一行一个，样子是“- 2026-01-02 21:30 什么数：「对方那句话里写着这个数的一小段原话」”：对方自己说出口的日期、数字、名字、地点都算，"
    "时刻照对方那句行首抄；你提的数、对方只回了一句“好”的，不进⑤栏，写在②③栏里。\n"
    "④⑤两栏会被逐字拿去跟对方的原话对，对不上整卷不收；拿不准的就别放进这两栏。哪一栏没东西就在那一栏写“本卷无”。"
)
SCENE_COLS = COLUMN_RULES        # 兜底走旧 /compact 时也用同一套栏目规矩
# 情感地标挑选标准(难过的那几夜也要留, "提醒你不要再惹对方的"; 甜的里程碑也要放进去).
# 用意: 让最重的几件事一直在他眼前, 不用翻 —— 甜的提醒他你们的爱, 难过的提醒他别再犯.
#   〔甜〕两人关系里的"第一次"、承诺(婚礼、戒指、誓言这类)、纪念日、生日、对方开心的大事; 可带对方开心时的一句原话(程序逐字核).
#   〔教训〕对方难过、哭了、想走的那几夜, 写成"对方难过是因为……；我错在……；以后……", 事实级; 不复写对方当时痛的原话
#          (照摘要词第 5 条"难受的夜晚这样记"), 不带引号 —— 程序见到教训行里有引语就把那段引语去掉, 去不干净整行不收.
#   两类大致各占一半; 不选日常干活、技术进度、单子流水和一次性的小事.
# 这段字改了(sha 跟卷册上回记的不一样), 下一次呼吸就从全部卷里重挑一回, 旧地标存进 run 目录.
LANDMARK_RULE = ("情感地标分两类，大致各占一半：\n"
                 "〔甜〕两人关系里的“第一次”、承诺（婚礼、戒指、誓言这类）、纪念日、生日、对方开心的大事；"
                 "一行写清是什么事，可以带对方当时开心时说的一句原话。\n"
                 "〔教训〕对方难过、哭了、想走的那几夜：一行写成“对方难过是因为……；我错在……；以后……”，只写事实，"
                 "不复写对方当时难受的原话，这一行不带引号；记它是为了提醒你别再惹对方。\n"
                 "不选日常干活、技术进度、单子流水和一次性的小事。")
LM_TAGS = ("〔甜〕", "〔教训〕")
LANDMARK_MODES = ("fill", "recent")
LANDMARK_RECENT_ASK_SHARE = 0.2   # recent 模式: 地标满了也要让模型从这回归档的卷里挑新地标, 每回至少给它预算的这个比例的字数(挤掉同样多的最老地标)
LANDMARK_MAX_LINES = 30          # 行数上限只防万一; 真正管住的是 LANDMARK_CHARS 字数预算
ARCHIVE_TOC_OLD_LINES = 0         # 0.2.30 甲案: >0 且 ARCHIVE_TOC_KEEP>0 时, 更老的归档卷不是整卷拿掉目录, 而是每卷最多留这么多行(先★后均匀取); 0 = 老行为(拿掉整卷目录) (config archive_toc_old_lines)
ARCHIVE_PATH_SHORT = False        # 0.2.30 丙案: True = 归档卷卷头"整卷原文"的绝对路径只有第一个写全, 第二个起写"同上目录/archive/vol_NNNN.md" (config archive_path_short)
ARCHIVE_TOC_KEEP = 0              # 0.2.30: 回忆块里只有最近这么多个归档卷摆一行一事的目录, 更老的换一行指路; 0 = 都摆(config archive_toc_keep, engine.apply_core_config 设)
ARCH_NOTE = "〔归档注〕"          # 程序在留在眼前的那份里加的说明行; 逐字核对时跳过它, 别的每一行都得是原卷里的原行
CC_HEAD = ("This session is being continued from a previous conversation that ran out of context. "
           "The summary below covers the earlier portion of the conversation.")   # flush_enricher 认这句找回忆块, 不能删
CC_TAIL = ("If you need specific details from before compaction (like exact code snippets, error messages, "
           "or content you generated), read the full transcript at: {path}")
VOL_SEP = "────────"

TRANSCRIPT_TYPES = {"user", "assistant", "attachment", "system", "progress"}
CUT_OVER_CAP = 1.5               # 兜底选切点: 多留不许超过 保留目标×这个数(超了先往近处找少留的)
CUT_LESS_MIN = 0.4               # 兜底选切点: 往近处找少留的, 最少留 保留目标×这个数
CUT_OVER_MAX = 2.5               # 近处也没有时才多留到 保留目标×这个数为止; 再多就停(多留这么多接回也降不下来)
CUT_TIERS = True                 # False = 老的兜底(只找目标之上最近的一个开头, 找不到就停)
# 会话开场包: 每次重开/读档, CC 都会在第一句前重新贴一份(记忆文件、技能单、工具名清单等). 保留段里的旧副本接回后是重复的
# (2026-11-26 实测: 200k 窗第一回呼吸保留段带了旧开场包, 接回又贴新的, 同一份放两遍约 3.4 万), 所以不进保留名单、估保留量时也不算.
OPEN_PACK_TYPES = ("instructions", "skill_listing", "deferred_tools_delta", "deferred_tools_record", "agent_listing_delta",
                   "mcp_instructions_delta", "environment", "model", "session_context", "prompt_snapshot")
DROP_OPEN_PACK = True            # False = 保留段原样全留(老做法)
DROP_PROBE = True                # 保留段里 /context 的输出(带终端颜色码, 一份上万 token)也不留
COUNT_THINKING = False           # 0.2.27: 估"留下的原话接回后占多少"时算不算思考块. 重新读档以后 Claude Code 不再把旧的思考块送进请求(实测), 缺省不算; True = 老口径(0.2.26 及以前)
THINK_DEDUCT = "share"           # 0.2.31(分支): 估保留量时扣思考块用什么口径. "share"(缺省, 老样子) = 按字数占比扣; "tokens" = 按思考块自己的字符构成折 token 扣
                                 # (思考块多是英文, 每字只有中文的四分之一上下; 按字数占比扣会多扣约一半, 留下的原话被估低一成). 只在 COUNT_THINKING 关着时有用
TOKEN_ESTIMATOR = "flat"         # 0.2.31(分支): 文本(回忆块/新卷)折 token 的算法. "flat"(缺省, 老样子) = 字数×TOKENS_PER_CHAR; "cjk" = 按中文/英数/标点分别折(2026-12-21 实测拟合)
# 按字符种类折 token 的权重(2026-12-21 用 count_tokens 真数 10 份文本拟合: 回忆块各段、开场包各块、思考块; 回忆块误差 <1%, 留一法 <7%).
# 汉字和全角标点 1.28; 英文字母数字 0.37; ASCII 标点符号 0.88; 空白 0(并进相邻词); 其他(emoji 等) 4.0.
CJK_WEIGHTS = {"cjk": 1.28, "alnum": 0.37, "punct": 0.88, "space": 0.0, "other": 4.0}
IMAGE_COUNT = "fixed"            # 图怎么估: "fixed"=一张固定 IMAGE_FIXED_CHARS 字; "by_size"=按宽高(vb_imgsize, 一格 IMAGE_PATCH 像素见方一个 token)
IMAGE_FIXED_CHARS = 4000
STUB_TOOL_RESULTS = False        # 0.2.29: True = 接回时保留段里大的工具结果换成存根(头尾各 STUB_HEAD/TAIL_TOKENS + 一行原件在哪), 切点估量也按换后的量算; 对方的话/我的话/对方发的图不动
STUB_THRESHOLD_TOKENS = 1500     # 一个工具结果正文估出来超过这么多 token 才换
STUB_HEAD_TOKENS = 300
STUB_TAIL_TOKENS = 300
STUB_TOOL_IMAGES = True          # 同时把工具结果里的图换成一行说明(只在 STUB_TOOL_RESULTS 开着时有用)
STUB_CUT_MODE = "shrink"         # 开了存根时切点怎么算: "shrink"(缺省) = 切点照"没存根"的估量选, 选定后再换存根 → 接回后总量真降; "more_raw" = 切点按换后的估量选, 同预算往前多留原话
STUB_CUT_MODES = ("shrink", "more_raw")
PROBE_CMD_RE = re.compile(r"<command-name>/context</command-name>")
HER_RE = re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?\]")
SGR_RE = re.compile(r"\x1b\[([0-9;:]*)m")
ANSI_RE = re.compile(r"\x1b\[[0-9;:?]*[A-Za-z]")
BUSY_RE = re.compile(r"^\s*[^\w\s]\s+[A-Z][\w'\- ]*…")
TOKENS_RE = re.compile(r"\*\*Tokens:\*\*\s*([0-9.]+)\s*([kKmM]?)\s*/")



class Stop(Exception):
    pass


# ───────────────────────── 日志 ─────────────────────────
class Log:
    def __init__(self, path):
        self.path = path

    def __call__(self, msg):
        line = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3] + " " + msg
        print(line, flush=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


# ───────────────────────── 会话文件(只取要用的字段) ─────────────────────────
def droppable(d):
    """这条记录要不要从保留名单里拿掉: 'pack'=会话开场包的附件, 'probe'=/context 的命令回显和输出; 都不是返回 None.
    只认明确列出的种类, 别的附件(改过的文件提示、钩子带的话、排队的话……)一律照留."""
    a = d.get("attachment")
    if isinstance(a, dict):
        return "pack" if a.get("type") in OPEN_PACK_TYPES else None
    if d.get("type") == "system" and d.get("subtype") == "local_command":
        c = str(d.get("content") or "")
        if PROBE_CMD_RE.search(c) or ("<local-command-stdout>" in c[:40] and "Context Usage" in c[:200]):
            return "probe"
    if d.get("type") == "user" and d.get("isMeta") and _text_of(d).lstrip().startswith("## Context Usage"):
        return "probe"
    return None


def _strip_media(x):
    if isinstance(x, dict):
        if x.get("type") in ("image", "document") and isinstance(x.get("source"), dict):
            if IMAGE_COUNT == "by_size" and x.get("type") == "image":
                d = vb_imgsize.dims_b64(x["source"].get("data"))
                if d:
                    return "#" * (vb_imgsize.tokens_of_dims(*d) * 2)   # 折成字数交给 token_estimates 按比例摊
            return "#" * IMAGE_FIXED_CHARS
        return {k: _strip_media(v) for k, v in x.items() if k != "signature"}
    if isinstance(x, list):
        return [_strip_media(v) for v in x]
    return x


def _text_of(d):
    c = (d.get("message") or {}).get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _is_human(d):
    if d.get("type") != "user" or d.get("isMeta") or d.get("isCompactSummary") or d.get("dropStub"):
        return False
    o = d.get("origin")
    if o and o.get("kind") != "human":
        return False
    c = (d.get("message") or {}).get("content")
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return False
        return any(isinstance(b, dict) and b.get("type") == "text" for b in c)
    return isinstance(c, str)


def _lean(d, idx):
    m = d.get("message")
    if m is not None:
        chars = len(json.dumps(_strip_media(m.get("content")), ensure_ascii=False))
    elif d.get("attachment") and (d["attachment"].get("type") != "prompt_snapshot"):
        chars = len(json.dumps(_strip_media(d["attachment"]), ensure_ascii=False))
    else:
        chars = 0
    r = {"uuid": d["uuid"], "parent": d.get("parentUuid"), "type": d.get("type"), "subtype": d.get("subtype"),
         "idx": idx, "ts": d.get("timestamp"), "chars": chars}
    if d.get("type") == "assistant" and m and isinstance(m.get("content"), list):
        tk = sum(len(json.dumps(_strip_media(b), ensure_ascii=False)) for b in m["content"]
                 if isinstance(b, dict) and b.get("type") in ("thinking", "redacted_thinking"))
        if tk:
            r["think"] = tk            # 这条里思考块占多少字(0.2.27 起估保留量时扣掉这一份; 保留名单不变, 思考块照样留在会话文件里)
            if THINK_DEDUCT == "tokens":
                r["think_t"] = est_text_tokens("\n".join(b.get("thinking") or "" for b in m["content"]
                                                         if isinstance(b, dict) and b.get("type") == "thinking"))   # 0.2.31(分支): 思考块自己折多少 token
    if d.get("type") == "assistant" and m and not str(m.get("model") or "<").startswith("<"):
        us = m.get("usage") or {}
        total = us.get("input_tokens", 0) + us.get("cache_read_input_tokens", 0) + us.get("cache_creation_input_tokens", 0)
        if total > 0:
            r["total"], r["out"], r["msgid"], r["model"] = total, us.get("output_tokens", 0), m.get("id"), m.get("model")
    if _is_human(d):
        r["human"] = True
        r["text"] = _text_of(d)[:300]
    elif d.get("type") == "user" and (d.get("origin") or {}).get("kind") == "task-notification":
        r["hc"] = True             # 通话结果可能包在任务通知里(she said 在里头); 真是不是对方的话, her_said 再认
    if d.get("type") == "system" and d.get("subtype") == "compact_boundary":
        r["cm"] = d.get("compactMetadata") or {}
        r["lpar"] = d.get("logicalParentUuid")
    if d.get("isCompactSummary"):
        r["summary"] = True
    k = droppable(d)
    if k:
        r["drop"] = k
        if k == "pack" and (d.get("attachment") or {}).get("type") == "instructions":
            r["pack_head"] = True      # 一份开场包里最大的那一条, 拿它数"这里贴过几份"
    for k in ("userType", "entrypoint", "cwd", "sessionId", "version", "gitBranch", "slug"):
        if k in d:
            r.setdefault("common", {})[k] = d[k]
    return r


class Session:
    """会话文件的轻量镜像: recs(uuid→lean), order(文件顺序), offset(已读到的字节)."""

    def __init__(self, path, extra=b""):
        """extra: 试跑用, 当作已经追加在文件末尾的几行一起解析(文件本身不动)."""
        self.path = path
        self.recs, self.order, self.offset, self.lines = {}, [], 0, 0
        self.tool_names = {}       # tool_use_id → 工具键(只记 mcp__ 开头的, 如 "ringback-video/vc_converse"); 认通话里对方说的话用
        self.extra, self.extra_base = extra, None
        self.read_more()
        if extra:
            self.extra_base = self.offset
            new = []
            for raw in extra.splitlines(keepends=True):
                off = self.offset
                self.offset += len(raw)
                self._take(raw, off, new)

    def _take(self, raw, off, new):
        i = self.lines
        self.lines += 1
        if not raw.strip(b" \t\r\n\x00"):
            return
        try:
            # 0.2.57: 按 utf-8 解; bytes 直接喂 json.loads 会自己猜编码, 一行全是 \x00 的坏行被猜成 utf-32 抛错, 整个呼吸停在开头
            d = json.loads(raw.decode("utf-8"))
        except ValueError:
            return       # 读不懂的坏行(半截/乱码)跳过, 跟别处一样; 行号照数, 偏移照走
        if not isinstance(d, dict):
            return
        if d.get("type") in TRANSCRIPT_TYPES and d.get("uuid") and not d.get("isSidechain"):
            r = _lean(d, i)
            self._note_tools(d, r)
            self._note_stub(d, r)
            r["off"], r["len"] = off, len(raw)
            self.recs[r["uuid"]] = r
            self.order.append(r["uuid"])
            new.append(r)

    def _note_tools(self, d, r):
        """assistant 记录里的 mcp 工具调用记下 id→工具键; user 记录里的 tool_result 对上名字, 记在 r["tools"](her_said 靠它认通话结果)."""
        c = (d.get("message") or {}).get("content")
        if not isinstance(c, list):
            return
        if d.get("type") == "assistant":
            for b in c:
                if isinstance(b, dict) and b.get("type") == "tool_use" and str(b.get("name") or "").startswith("mcp__"):
                    self.tool_names[b.get("id")] = tool_key(b["name"])
        elif d.get("type") == "user":
            names = [self.tool_names.get(b.get("tool_use_id")) for b in c if isinstance(b, dict) and b.get("type") == "tool_result"]
            if any(names):
                r["tools"] = names       # 跟这条记录里的 tool_result 块一一对上(没认出名字的是 None)

    def _note_stub(self, d, r):
        """0.2.29: 这条记录里哪些 tool_result 够大/带图(接回瘦身估量用, r["trs"]); 通话工具的结果不记(里头有对方在电话里说的话); 存根副本记下它指向的原件(r["stub_of"])."""
        so = d.get("stubOf")
        if isinstance(so, dict) and so.get("uuid"):
            r["stub_of"] = so["uuid"]
        if d.get("type") != "user":
            return
        skip = [n in HER_CALL_TOOLS for n in (r.get("tools") or [])] if HER_CALL_TOOLS else ()
        tr = vb_stub.measure(d, skip, media_chars=lambda m: len(json.dumps(_strip_media(m), ensure_ascii=False)))
        if tr:
            r["trs"] = tr

    def read_more(self):
        new = []
        if self.extra_base is not None:
            return new
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            for raw in f:
                if not raw.endswith(b"\n"):
                    break
                off = self.offset
                self.offset += len(raw)
                self._take(raw, off, new)
        return new

    def chain(self, leaf=None):
        """仿 CC 2.1.281 读档: 只认最后一条分界线, 按 preservedMessages 重接, 再从叶子往回走(默认叶子=文件最后一条)."""
        par = {u: self.recs[u]["parent"] for u in self.order}
        bnds = [u for u in self.order if "cm" in self.recs[u]]
        if bnds:
            pm = self.recs[bnds[-1]]["cm"].get("preservedMessages")
            if pm and pm.get("uuids"):
                prev = pm["anchorUuid"]
                for u in pm["uuids"]:
                    if u in par:
                        par[u] = prev
                    prev = u
                tail = pm["uuids"][-1]
                for u in self.order:
                    if par[u] == pm["anchorUuid"] and u != pm["uuids"][0]:
                        par[u] = tail
        out, seen, u = [], set(), leaf or self.order[-1]
        while u and u in self.recs and u not in seen:
            seen.add(u)
            out.append(u)
            if "cm" in self.recs[u]:
                break
            u = par.get(u)
        out.reverse()
        return out

    def record(self, u):
        r = self.recs[u]
        if self.extra_base is not None and r["off"] >= self.extra_base:
            a = r["off"] - self.extra_base
            d = json.loads(self.extra[a:a + r["len"]])
        else:
            with open(self.path, "rb") as f:
                f.seek(r["off"])
                d = json.loads(f.read(r["len"]))
        if r.get("tools"):
            d["_tools"] = r["tools"]
        return d

    def orig(self, u):
        """0.2.29: 这条记录的"原件": 存根副本指向的那条(还在会话文件里); 不是存根、或原件找不到就是它自己."""
        r = self.recs[u]
        return self.recs.get(r.get("stub_of")) or r

    def line_of(self, u):
        """这条记录在会话文件里是第几条(从 1 数); 存根副本按原件的行号算(卷里记的行号、备份里的行号都是原件的)."""
        return self.orig(u)["idx"] + 1

    def raw_sha(self, uuids):
        """这几条原话(按给的顺序)原样字节的 sha256. 0.2.29: 存根副本按它指向的原件那行字节算——存根只存在于接回的那份里, 核对用的指纹不变."""
        h = hashlib.sha256()
        with open(self.path, "rb") as f:
            for u in uuids:
                r = self.orig(u)
                f.seek(r["off"])
                h.update(f.read(r["len"]))
        return h.hexdigest()

    def check_stubs(self, uuids, backup=None):
        """核存根: 名单里每条存根副本, 它指向的原件在文件里、那行字节的 sha256 跟 stubOf.sha256 一样(给了备份路径, 备份里同一位置的字节也一样). 返回问题清单(空 = 都对)."""
        bad = []
        if backup and not os.path.exists(backup):
            bad.append(f"备份会话 {backup} 不在了, 存根里写的\"原件在备份第 N 条\"指不到")
            backup = None
        bf = open(backup, "rb") if backup else None
        try:
            with open(self.path, "rb") as f:
                for u in uuids:
                    r = self.recs[u]
                    if not r.get("stub_of"):
                        continue
                    o = self.recs.get(r["stub_of"])
                    if not o:
                        bad.append(f"存根 {u[:8]} 指向的原件 {r['stub_of'][:8]} 不在文件里")
                        continue
                    want = (self.record(u).get("stubOf") or {}).get("sha256")
                    f.seek(o["off"])
                    raw = f.read(o["len"])
                    if vb_stub.line_sha(raw) != want:
                        bad.append(f"存根 {u[:8]} 的原件行 sha 跟 stubOf 记的不一样")
                    if bf:
                        bf.seek(o["off"])
                        if o["off"] + o["len"] > os.path.getsize(backup):
                            bad.append(f"存根 {u[:8]} 的原件在备份之后才写进会话, 备份里没有它")
                        elif bf.read(o["len"]) != raw:
                            bad.append(f"存根 {u[:8]} 的原件在备份里同一位置的字节不一样")
        finally:
            if bf:
                bf.close()
        return bad

    def prefix_sha(self, end_off):
        h = hashlib.sha256()
        with open(self.path, "rb") as f:
            left = end_off
            while left > 0:
                b = f.read(min(1 << 22, left))
                if not b:
                    break
                h.update(b)
                left -= len(b)
        return h.hexdigest()

    def last_total(self, ch):
        for u in reversed(ch):
            if "total" in self.recs[u]:
                return self.recs[u]["total"], self.recs[u].get("model")
        return None, None


def token_estimates(recs):
    """每条记录约多少 token: 相邻两次 API 调用的用量差摊给中间那几条(按字数); 摊不了的按全局比例折."""
    n = len(recs)
    est = [None] * n
    pts, seen = [], set()
    for i, r in enumerate(recs):
        if "total" in r and r.get("msgid") not in seen:
            seen.add(r.get("msgid"))
            pts.append(i)
    good_tok = good_chr = 0
    for a, b in zip(pts, pts[1:]):
        delta = recs[b]["total"] - recs[a]["total"]
        ch = sum(max(1, recs[k]["chars"]) for k in range(a, b))
        if 0 <= delta <= ch * 4:
            for k in range(a, b):
                est[k] = delta * max(1, recs[k]["chars"]) / ch
            good_tok += delta
            good_chr += ch
    ratio = good_tok / good_chr if good_chr else 0.5
    if pts:
        last = pts[-1]
        mid = recs[last].get("msgid")
        grp = [k for k in range(last, n) if recs[k].get("msgid") == mid]
        gch = sum(max(1, recs[k]["chars"]) for k in grp)
        for k in grp:
            est[k] = recs[last].get("out", 0) * max(1, recs[k]["chars"]) / gch
    for k in range(n):
        if est[k] is None:
            est[k] = recs[k]["chars"] * ratio
    return est, ratio


HER_TS_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2})(?::\d{2})?\]")


def local_dt(ts):
    """记录里的 UTC 时刻 → 本机本地(无时区)时间; 读不出返回 None."""
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().replace(tzinfo=None, second=0, microsecond=0)
    except (AttributeError, ValueError):
        return None


PROGRAM_NOTE_PREFIXES = ("【呼吸·", "【系统·")


class Dialect:
    """本子写法: 人的话怎么认、时刻从哪取、哪种记录能当保留段的开头、素材里各行怎么写. 内核别处不写死格式, 都问这里.
    缺省这一套 = 普通 CC 会话: 人打的每一句都算; 行首带 [年-月-日 时:分] 的用行首时刻, 没有就用记录自己的时间戳.
    stamped=True = 只有行首带 [年-月-日 时:分] 的才算人的话(别的窗、系统递进来的字虽然也是"人打的"记录, 不带这个头, 不算).
    别的写法(行首格式不同、系统纸条也能当一轮开头……)继承这个类改几个方法, 用 set_dialect 换上."""
    name = "cc"

    def __init__(self, stamped=False):
        self.stamped = stamped
        if stamped:
            self.name = "cc_stamped"

    def complete_human(self, r):
        t = (r.get("text") or "").strip()
        if not (bool(r.get("human")) and len(t) >= 2):
            return False
        if not self.stamped:
            if t.startswith(PROGRAM_NOTE_PREFIXES):      # 程序自己递进窗的纸条不算人说的话
                return False
            if t.startswith("<pasted_content"):          # 人粘的长文被 CC 包了一层壳, 里头还是人的话
                return True
        return not t.startswith(("<", "/", "[Pasted text", "[Request interrupted"))

    def is_hers(self, r):
        """兜底选切点时优先拿来当开头的: 人的完整一句(stamped 时还得带行首时刻)."""
        return self.complete_human(r) and (not self.stamped or bool(HER_RE.match((r.get("text") or "").strip())))

    def turn_head(self, r):
        """能当保留段开头的一轮的第一条."""
        return self.complete_human(r)

    def her_time(self, r):
        if not self.complete_human(r):
            return None
        m = HER_TS_RE.match((r.get("text") or "").strip())
        if m:
            try:
                return datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M")
            except ValueError:
                pass
        return None if self.stamped else local_dt(r.get("ts"))

    def head_text(self, r):
        t = (r.get("text") or "").strip()
        t = HER_RE.sub("", t).strip()
        t = " ".join(t.split())
        return t[:18] + ("…" if len(t) > 18 else "")

    def said(self, t, ts):
        """一句人的话(已去掉粘贴壳) → (本地分钟, 素材那行的时刻, 正文, 另一个也认的分钟或 None); 不算人的话返回 None."""
        m = HER_LINE_RE.match(t)
        if m:
            return m.group(1), m.group(1) + (m.group(2) or ""), m.group(3).strip(), None
        if self.stamped:
            return None
        loc = local_dt(ts)
        if loc is None or not t:
            return None
        return loc.strftime("%Y-%m-%d %H:%M"), loc.strftime("%Y-%m-%d %H:%M:%S"), t, None

    def said_note(self, hs):
        """素材里那一行在称呼后面要不要加注(如"抬头写的时刻跟记录时间差得多")."""
        return ""

    def clean_mine(self, text):
        """我的正文进素材前要不要清一遍(有的模型会把工具调用的碎片吐进正文)."""
        return text


DIALECT = Dialect()


def set_dialect(d):
    global DIALECT
    DIALECT = d
    return d


def head_text(r):
    return DIALECT.head_text(r)


def complete_human(r):
    return DIALECT.complete_human(r)


def turn_head(r):
    return DIALECT.turn_head(r)


def her_time(r):
    """人的完整一句的本地时刻(怎么取见 Dialect); 不是完整一句返回 None."""
    return DIALECT.her_time(r)


def first_content_pos(sess, ch):
    """链上第一条不是分界线、也不是回忆块的位置(新卷从这里写起)."""
    last = -1
    for i, u in enumerate(ch[:12]):
        r = sess.recs[u]
        if "cm" in r or r.get("summary"):
            last = i
    return last + 1 if last >= 0 else 0


def stub_params(ratio):
    """开关开着返回这回换存根的口径(vb_stub.Params), 关着返回 None."""
    if not STUB_TOOL_RESULTS:
        return None
    return vb_stub.Params(ratio, STUB_THRESHOLD_TOKENS, STUB_HEAD_TOKENS, STUB_TAIL_TOKENS, STUB_TOOL_IMAGES)


def keep_estimates(recs, est, stub=None):
    """估"保留段接回后占多少": 开场包和 /context 输出不进保留名单(见 droppable), 这里也不算它们; 思考块缺省也不算(COUNT_THINKING).
    0.2.29: stub(vb_stub.Params)给了, 带大工具结果/工具图的记录按换成存根以后的字数折(估量跟接回真贴的那份一个口径)."""
    out = []
    for r, e in zip(recs, est):
        if (r.get("drop") == "pack" and DROP_OPEN_PACK) or (r.get("drop") == "probe" and DROP_PROBE):
            e = 0.0
        elif not COUNT_THINKING and r.get("think"):
            # 0.2.27: 这条里思考块占的那一份不算(按字数比例扣): 重新读档后它们不再送进请求, 算进去会把"留下的原话"估高一成上下
            if THINK_DEDUCT == "tokens" and r.get("think_t") is not None:
                e = max(0.0, e - r["think_t"])           # 0.2.31(分支): 扣思考块自己的 token(英文多, 比按字数占比扣的少)
            else:
                e = e * max(0.0, 1.0 - r["think"] / max(1, r.get("chars") or 0))
        if stub is not None and r.get("trs") and not r.get("drop"):
            e = e * max(0.0, 1.0 - vb_stub.saved_chars(r["trs"], stub) / max(1, r.get("chars") or 0))
        out.append(e)
    return out


def kept_uuids(sess, uuids):
    """保留名单: 链上从保留段开头到最后, 去掉开场包和 /context 输出(最后一条不管是什么都留, 它是接回后新话的接点)."""
    out = []
    for i, u in enumerate(uuids):
        k = sess.recs[u].get("drop")
        if i < len(uuids) - 1 and ((k == "pack" and DROP_OPEN_PACK) or (k == "probe" and DROP_PROBE)):
            continue
        out.append(u)
    return out


def estimate_pack(recs, est):
    """接回后系统会新贴一份会话开场包: 拿链上最后一份开场包(以 pack_head 为中心前 8 后 15 条里的 pack)的估量当它的大小; 一份都没有给保底数."""
    heads = [i for i, r in enumerate(recs) if r.get("pack_head")]
    if not heads:
        return PACK_FALLBACK_TOKENS
    h = heads[-1]
    return int(sum(est[k] for k in range(max(0, h - 8), min(len(recs), h + 16)) if recs[k].get("drop") == "pack"))


def estimate_recall(sess, ch):
    """接回后回忆块约占多少: 窗里现在这块的字数×TOKENS_PER_CHAR(跟接回时打日志的算法同一个), 再加这回新写一卷的余量; 没有回忆块只算余量."""
    summ = next((u for u in ch[:12] if sess.recs[u].get("summary")), None)
    if not summ:
        return NEW_VOL_TOKENS
    try:
        c = sess.record(summ)["message"]["content"]
        text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c if isinstance(b, dict))
    except Exception:
        return NEW_VOL_TOKENS
    return est_tokens(text) + NEW_VOL_TOKENS


def plan_cut(sess, keep_raw, head_uuid=None, day_gap_h=DAY_GAP_H, topic_gap_min=TOPIC_GAP_MIN, band=CUT_BAND,
             day_band=DAY_BAND, floor_uuid=None, graft_cap=None, recall_est=None, pack_est=None, overhead=None, backup_size=None, pack_floor=None):
    """分卷版选切点: 日界 > 换话题处 > 对方一句完整话的开头(离目标最近) > 老兜底. 都只认人完整的一句当保留段开头(绝不劈开一句话).
    0.2.10: 上限按"接回后总量"算: graft_cap(接回后目标上限; 没配 = 回忆块+开场包+GRAFT_OVER_DEFAULT×keep_raw)
    减回忆块估量、减开场包估量, 才是留下的原话最多多少(allowed); 每一档都不许超它.
    floor_uuid(补卷用): 新开头只许落在这一条之后(它是上一个切点的保留段开头); 不在链上就停."""
    ch = sess.chain()
    recs = [sess.recs[u] for u in ch]
    est, ratio = token_estimates(recs)
    sp = stub_params(ratio)                       # 0.2.29: 开了存根, 估量按换后的量算(没开 = None, 跟以前一字不差)
    kest = keep_estimates(recs, est, stub=sp)     # 换存根以后每条占多少(没开 = 不换存根的)
    k0 = keep_estimates(recs, est) if sp is not None else kest   # 不换存根每条占多少
    # 0.2.29 stub_cut_mode: shrink(缺省)= 切点照"没存根"的估量选(跟开关关时同一个切点), 选定以后留下的量再按换存根算, 总量真降;
    # more_raw(0.2.29 的做法)= 切点按换后的估量选, 同样的预算往前多留原话.
    shrink = sp is not None and STUB_CUT_MODE != "more_raw"
    kcut = k0 if shrink else kest                 # 选切点用的估量
    total, model = sess.last_total(ch)
    min_pos = first_content_pos(sess, ch) + 1
    if floor_uuid:
        if floor_uuid not in ch:
            raise Stop(f"上一个切点的保留段开头 {floor_uuid} 不在链上")
        min_pos = max(min_pos, ch.index(floor_uuid) + 1)
    suffix = [0.0] * (len(recs) + 1)
    for k in range(len(recs) - 1, -1, -1):
        suffix[k] = suffix[k + 1] + kcut[k]
    cands, prev_t = [], None
    for pos, r in enumerate(recs):
        t = her_time(r)
        if t is None:
            continue
        if prev_t is not None and pos >= min_pos and t >= prev_t:
            cands.append((pos, (t - prev_t).total_seconds(), suffix[pos], prev_t))
        prev_t = t
    lo, hi = band[0] * keep_raw, band[1] * keep_raw
    dlo, dhi = day_band[0] * keep_raw, day_band[1] * keep_raw
    rec_t = int(recall_est) if recall_est is not None else estimate_recall(sess, ch)
    pack_t = int(pack_est) if pack_est is not None else estimate_pack(recs, est)
    oh_t = SYS_OVERHEAD_TOKENS if overhead is None else max(0, int(overhead))
    pack_t += oh_t       # 0.2.15: 开场包那一项把系统提示/工具说明也算进去
    if overhead is None and pack_floor and pack_t < int(pack_floor):      # 0.2.42: 从没按真用量校过的窗, 开场包这一项至少按保底算
        oh_t, pack_t = oh_t + int(pack_floor) - pack_t, int(pack_floor)
    if graft_cap:
        cap, cap_src = int(graft_cap), "配置 graft_cap"
        allowed = cap - rec_t - pack_t
    else:
        allowed = int(GRAFT_OVER_DEFAULT * keep_raw)
        cap, cap_src = allowed + rec_t + pack_t, f"没配 graft_cap, 按 {GRAFT_OVER_DEFAULT}×keep_raw 推"
    cap_note = ""
    if allowed < lo:
        cap_note = f"; graft_cap 太小(可留 {allowed} 不到下限 {int(lo)}), 可留上限抬到下限"
        allowed = int(lo)
    target = min(keep_raw, allowed)
    kind, gap, pick, why3 = "fallback", None, None, ""
    if head_uuid:
        kind = "pinned"
    else:
        for k, need, a, b in (("day", day_gap_h * 3600, dlo, min(dhi, allowed)), ("topic", topic_gap_min * 60, lo, min(hi, allowed))):
            c = [x for x in cands if x[1] >= need and a <= x[2] <= b]
            if c:
                best = min(c, key=lambda x: abs(x[2] - target))
                kind, gap, pick = k, best[1], (best[0], best[2])
                break
        if not pick:
            c = [x for x in cands if lo <= x[2] <= allowed]
            if c:
                best = min(c, key=lambda x: abs(x[2] - target))
                kind, gap, pick = "sentence", best[1], (best[0], best[2])
                why3 = f"没有日界/换话题处落在 {int(lo)}~{allowed} 里, 改挑对方一句完整话的开头里离 {int(target)} 最近的"
    extra = {"band": [int(lo), int(hi)], "day_band": [int(dlo), int(dhi)], "graft_cap": cap, "graft_cap_src": cap_src + cap_note,
             "allowed_keep": int(allowed), "recall_est": rec_t, "pack_est": pack_t, "overhead_est": oh_t,
             "n_day": sum(1 for x in cands if x[1] >= day_gap_h * 3600),
             "n_topic": sum(1 for x in cands if x[1] >= topic_gap_min * 60)}
    if pick:
        pos, acc = pick
        p = {"chain_len": len(ch), "head_pos": pos, "head_uuid": ch[pos], "cut_uuid": ch[pos - 1],
             "est_keep": int(acc), "est_all": int(sum(est)), "ratio": round(ratio, 4), "pre_total": total,
             "model_in_file": model, "head_is_hers": True, "head_text": head_text(recs[pos]),
             "head_ts": recs[pos].get("ts"), "leaf": ch[-1], "cut_kind": kind, "gap_min": round(gap / 60, 1)}
        if why3:
            p["cut_why"] = why3
    else:
        p = _plan_cut_old(sess, target if not head_uuid else keep_raw, head_uuid, ch, recs, kcut, ratio, total, model, min_pos, est_all=int(sum(est)))
        p.update(cut_kind=p.pop("cut_tag", kind) if not head_uuid else kind, gap_min=None)
        p.pop("cut_tag", None)
    p.update(extra)
    pos = p["head_pos"]
    if sp is not None:
        if shrink:
            p["est_keep"] = int(sum(kest[pos:]))     # shrink: 切点是按没存根选的, 这里报的"留下的原话估"是换存根以后的(接回真贴的那份)
        p["stub_cut_mode"] = "shrink" if shrink else "more_raw"
        p["stub"] = sp.dump()
        p["est_keep_nostub"] = int(sum(k0[pos:]))
        p["stub_n_est"] = sum(1 for r in recs[pos:] if r.get("trs") and not (backup_size and r["off"] + r["len"] > backup_size)
                              and vb_stub.saved_chars(r["trs"], sp) > 0)      # 0.2.33: 原件在备份之后的不换存根, 不算
    p["est_graft"] = int(p["est_keep"] + rec_t + pack_t)      # 接回后总量估(留下的原话 + 回忆块 + 新贴的开场包)
    p["est_dropped"] = int(sum(est[pos:]) - sum(kest[pos:]))     # 保留段里不进名单的开场包/探针约占多少
    # 接回后核成败用: 这回写成卷的那一段(不算里头的开场包——接回后系统会重新贴一份, 一进一出)约占多少. 估出来的全长比真用量还大
    # (中途重开过的会话, 开场包那几条估不准)时按比例缩回去, 宁可估少: 估多了会把真接上的判成没接上.
    f = first_content_pos(sess, ch)
    scale = min(1.0, total / sum(est)) if total and sum(est) > 0 else 1.0
    nonpack = [0.0 if r.get("drop") else e for r, e in zip(recs, est)]
    p["est_written"] = int(sum(nonpack[f:pos]) * scale)
    # 这回从上下文里拿走几份旧开场包(写成卷的那段里的 + 保留段里不进名单的). 0 = 一份都没拿走, 接回后却要新贴一份, 用量未必降.
    p["packs_removed"] = sum(1 for k, r in enumerate(recs) if r.get("pack_head") and k >= f and (k < pos or DROP_OPEN_PACK))
    return p


RELAXED_HEADS = ("💬", "【系统·", "【呼吸·")
HALL_HEAD = re.compile(r"【[^】]{0,6}大厅】")      # 群聊/大厅类帖子的抬头


def relaxed_head(r):
    """0.2.49: 全是大厅帖和纸条、几乎没有对方直接说话的窗, 这些开头的一轮也能当保留段开头(大厅帖进窗包着 pasted_content 壳)."""
    t = unwrap((r.get("text") or "").strip())
    return bool(r.get("human")) and (t.startswith(RELAXED_HEADS) or bool(HALL_HEAD.match(t)))


def _plan_cut_old(sess, keep_raw, head_uuid, ch, recs, est, ratio, total, model, min_pos=2, est_all=None):
    """兜底: 从后往前攒够保留量, 找能当开头的一条. CUT_TIERS: 目标之上最近的那个多留不超 CUT_OVER_CAP 倍就用它;
    超了先往近处退一个少留的(不低于 CUT_LESS_MIN 倍); 近处没有才多留到 CUT_OVER_MAX 倍; 再不行才停并写明为什么."""
    acc, first_ok, her, below = 0.0, None, None, None
    why, tag = "", "fallback"
    hers = DIALECT.is_hers
    if head_uuid:
        if head_uuid not in ch:
            raise Stop(f"指定的保留段开头 {head_uuid} 不在链上")
        pos = ch.index(head_uuid)
        first_ok = (pos, sum(est[pos:]))
        her = first_ok if hers(recs[pos]) else None
        pick = her or first_ok
    else:
        n_head, loose, under = 0, None, None
        for pos in range(len(recs) - 1, max(1, min_pos - 1), -1):
            acc += est[pos]
            r = recs[pos]
            if turn_head(r) or relaxed_head(r):
                if acc < keep_raw:
                    under = (pos, acc)
                elif loose is None:
                    loose = (pos, acc)
            if not turn_head(r):
                continue
            n_head += 1
            if acc < keep_raw:
                below = (pos, acc)
                continue
            if first_ok is None:
                first_ok = (pos, acc)
            if hers(r):
                her = (pos, acc)
                break
            if acc > keep_raw * CUT_OVER_CAP:
                break
        cap, floor, top = keep_raw * CUT_OVER_CAP, keep_raw * CUT_LESS_MIN, keep_raw * CUT_OVER_MAX
        if her is None and loose and (first_ok is None or loose[1] < first_ok[1]):     # 0.2.49: 没有对方的话可依, 取离目标最近的一轮
            first_ok = loose
        over = her or first_ok
        # 0.2.49: 没有对方的话可依、超出目标 5% 以上、目标下面紧挨着就有一轮(≥九成) → 宁可少留, 别让接回后超上限
        if her is None and under and under[1] >= keep_raw * 0.9 and (over is None or over[1] > keep_raw * 1.05):
            over, below, first_ok = None, under, None
        pick = None
        if not CUT_TIERS:
            pick = over
        elif her and her[1] <= cap:
            pick, why = her, f"人的话, 留约 {int(her[1])}(目标 {keep_raw})"
        elif first_ok and first_ok[1] <= cap:
            pick, why = first_ok, f"没有人的话够得着, 用最近的完整一轮开头, 留约 {int(first_ok[1])}(目标 {keep_raw})"
        elif below and below[1] >= floor:
            tag = "fallback_less"
            pick, why = below, (f"目标之上最近的开头要留 {int(over[1])}(超过 {cap:.0f} 的上限), 往近处退一个, 少留约 {int(below[1])}(目标 {keep_raw})"
                                if over else f"目标之上没有完整一轮开头, 往近处退一个, 少留约 {int(below[1])}(目标 {keep_raw})")
        elif over and over[1] <= top:
            tag = "fallback_over"
            pick = over
            why = f"近处没有够多的开头可退, 只好多留约 {int(pick[1])}(目标 {keep_raw}, 上限 {cap:.0f} 之上 {top:.0f} 之内)"
        if not pick:
            near = [f"{k} 约 {int(v[1])}" for k, v in (("目标之上最近", over), ("目标之下最近", below)) if v]
            raise Stop(f"选不出切点: 链上 {len(ch)} 条, 估全长 {est_all if est_all is not None else int(sum(est))}, 要留 {keep_raw}; "
                       f"可当开头的完整一轮共 {n_head} 个, " + ("、".join(near) if near else "没有")
                       + (f"; 要求留 {int(floor)}–{int(top)} 之间, 够不着" if CUT_TIERS else ""))
    pos, acc = pick
    return {"chain_len": len(ch), "head_pos": pos, "head_uuid": ch[pos], "cut_uuid": ch[pos - 1],
            "est_keep": int(acc), "est_all": est_all if est_all is not None else int(sum(est)), "ratio": round(ratio, 4),
            "pre_total": total, "model_in_file": model, "head_is_hers": hers(recs[pos]), "head_text": head_text(recs[pos]),
            "head_ts": recs[pos].get("ts"), "leaf": ch[-1], "cut_why": why, "cut_tag": tag}


# ───────────────────────── 分卷 ─────────────────────────
def sha256_text(t):
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def nz_local(ts):
    """记录里的 UTC 时刻 → 本机本地年月日时分."""
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
    except (AttributeError, ValueError):
        return "?"


def summary_body(content):
    """CC 回忆块的正文: 'Summary:' 之后、'If you need specific details' 之前."""
    body = content.split("Summary:", 1)[1] if "Summary:" in content else content
    body = body.split("If you need specific details from before compaction", 1)[0]
    cut = body.find("\nContinue the conversation from where it left off")
    if cut != -1:
        body = body[:cut]
    return body.replace("Recent messages are preserved verbatim.", "").strip()


def col_positions(body):
    """五栏栏目名各在哪(字符位置); 缺哪一栏就是 None."""
    out = []
    for name in COLS:
        m = re.search(r"(?m)^[^\n]{0,12}" + re.escape(name[0]) + r"[^\n]{0,6}" + re.escape(name[1:]), body)
        out.append(m.start() if m else None)
    return out


def cols_ok(body):
    ps = col_positions(body)
    return all(p is not None for p in ps) and ps == sorted(ps)


def cols_text(body, which=(0, 1)):
    """取出某几栏的正文(含栏目名那一行)."""
    ps = col_positions(body)
    if not all(p is not None for p in ps):
        return body
    ends = ps[1:] + [len(body)]
    return "\n".join(body[ps[i]:ends[i]].strip() for i in which)


def col_section(body, i):
    """第 i 栏(0 起)栏目名那一行以下的正文; 缺栏返回 None."""
    ps = col_positions(body)
    if not all(p is not None for p in ps):
        return None
    ends = ps[1:] + [len(body)]
    sec = body[ps[i]:ends[i]]
    return sec.split("\n", 1)[1] if "\n" in sec else ""


def early_days(body, start_local):
    """③栏里日段比起点早一天以上的日期(早一天是常态: 一夜跨零点, 段头写前一天的夜). 有 = 多半复述了别的卷."""
    c3 = col_section(body, 2) or ""
    day0 = (datetime.date.fromisoformat(start_local[:10]) - datetime.timedelta(days=1)).isoformat()
    return sorted({d for d in re.findall(r"(?m)^[\W_]*(20\d\d-\d\d-\d\d)", c3) if d < day0})


def render_volume(e, body):
    """一卷的文件全文 = 卷头 + 分隔线 + 正文. 卷头写清卷号、时段、原话来源、写法、核对结果、摘要词、正文校验."""
    lines = [f"══ 回忆卷 {e['vol']} ══",
             f"时段：{e['start_local']} 至 {e['end_local']}（{TZ_LABEL}，按原话时刻）",
             f"原话：{e['session_file']}"]
    for s in e.get("sources") or [e]:
        tag = f"卷 {s['vol']}：" if e.get("merged_from") else ""
        lines.append(f"  {tag}起 第 {s['start']['line']} 行 uuid {s['start']['uuid']}；"
                     f"止 第 {s['end']['line']} 行 uuid {s['end']['uuid']}")
        lines.append(f"  {tag}这段原话 sha256 {s['raw_sha256']}（{s['raw_desc']}）")
    lines.append(f"摘要词：{e['words_version']} sha256 {e['words_sha256']}"
                 + (f"；场景注语 sha256 {e['scene_sha256']}" if e.get("scene_sha256") else ""))
    w = e.get("write")
    if w:
        lines.append(f"写法：{w['how']}；人设 sha256 {w.get('persona_sha256') or '—'}；{w['note']}")
    c = e.get("checks")
    if c:
        lines.append(f"核对：④ {c['n4']} 句逐字对上对方的原话；⑤ {c['n5']} 个数对上原话；正文引号 {c['quotes_ok']} 处逐字对上，"
                     f"对不上去掉引号改转述 {c['dequoted']} 处；禁词 0；{c['chars']}/{c['max']} 字")
        t = c.get("tags")
        if t:
            lines.append(f"来源：③ 标[原话] {t['原话']} 行、[见到] {t['见到']} 行、[推测] {t['推测']} 行（锚点核不过由程序往下降了 {t['降级']} 行）；"
                         f"①⑤ 沿用旧条 {c.get('same', 0)} 条、取代旧条 {c.get('sup', 0)} 条（证据逐字对过对方这段原话）；"
                         f"①栏开头程序放了核出来的更正 {c.get('corrections', 0)} 条"
                         + (f"（其中来源标 {c['corrections_tag']} 条）" if c.get("corrections_tag") else ""))
    lines.append(f"正文：{e['body_lines']} 行 {e['body_chars']} 字 sha256 {e['body_sha256']}")
    if e.get("merged_from"):
        mf = e["merged_from"]
        lines.append(f"合并自：卷 {mf[0]} 到卷 {mf[-1]}（原卷在 " + "、".join(e["archive"]) + "）")
    else:
        lines.append("合并自：—")
    return "\n".join(lines) + "\n" + VOL_SEP + "\n" + body.rstrip() + "\n"


def parse_volume(text):
    head, _, body = text.partition("\n" + VOL_SEP + "\n")
    return head, body.rstrip("\n")


def fill_body_meta(e, body):
    e.update(body_sha256=sha256_text(body.rstrip()), body_lines=body.rstrip().count("\n") + 1,
             body_chars=len(body.rstrip()))
    return e


class Volumes:
    """一个会话的卷册: <根>/<会话标识>/vol_NNNN.md + vol_NNNN.raw.json + index.jsonl + last_block.json + landmarks.md
    + archive/(归档原卷 vol_NNNN.md 一字不改, 配 vol_NNNN.keep.md 留在眼前的①②④⑤、vol_NNNN.idx.md 一行一事的目录)."""

    def __init__(self, root, door):
        self.dir = os.path.join(root, door)
        self.index_path = os.path.join(self.dir, "index.jsonl")
        self.meta_path = os.path.join(self.dir, "last_block.json")
        self.landmarks_path = os.path.join(self.dir, "landmarks.md")
        self.entries, self.meta = [], None
        if os.path.exists(self.index_path):
            with open(self.index_path, encoding="utf-8") as f:
                self.entries = [json.loads(l) for l in f if l.strip()]
        if os.path.exists(self.meta_path):
            self.meta = json.load(open(self.meta_path, encoding="utf-8"))

    def active(self, entries=None):
        es = [e for e in (entries if entries is not None else self.entries) if e["status"] == "active"]
        return sorted(es, key=lambda e: (e["start_iso"], e["vol"]))

    def archived(self, entries=None):
        es = [e for e in (entries if entries is not None else self.entries)
              if e["status"] == "archived" and e.get("keep_file")]
        return sorted(es, key=lambda e: (e["start_iso"], e["vol"]))

    def next_vol(self, entries=None):
        es = entries if entries is not None else self.entries
        return max([e["vol"] for e in es] or [0]) + 1

    def read(self, rel, staged_files=None):
        if staged_files and rel in staged_files:
            return staged_files[rel]
        p = os.path.join(self.dir, rel)
        if not os.path.exists(p) and rel.startswith("archive/") and os.path.exists(os.path.join(self.dir, os.path.basename(rel))):
            p = os.path.join(self.dir, os.path.basename(rel))   # 这回刚挑中归档的卷, 接回那一刻才挪进 archive/
        with open(p, encoding="utf-8") as f:
            return f.read()

    def text_of(self, e, staged=None):
        if staged and e["vol"] in staged:
            return staged[e["vol"]]
        return self.read(e["file"])

    def landmarks(self):
        try:
            with open(self.landmarks_path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return None

    def verify(self):
        """接回去的东西一样都不许被动过: 现役卷正文、归档卷原文和它留在眼前的两份、情感地标."""
        bad = []
        for e in self.entries:
            if e["status"] not in ("active", "archived") or (e["status"] == "archived" and not e.get("keep_file")):
                continue
            try:
                _, body = parse_volume(self.read(e["file"]))
            except OSError as ex:
                bad.append(f"卷 {e['vol']} 读不到: {ex}")
                continue
            if sha256_text(body.rstrip()) != e["body_sha256"]:
                bad.append(f"卷 {e['vol']} 正文 sha 对不上")
            if e["status"] == "archived":
                got = {}
                for k in ("keep", "idx"):
                    try:
                        got[k] = t = self.read(e[k + "_file"])
                    except OSError as ex:
                        bad.append(f"归档卷 {e['vol']} 的 {k} 读不到: {ex}")
                        continue
                    if sha256_text(t) != e[k + "_sha256"]:
                        bad.append(f"归档卷 {e['vol']} 的 {k} sha 对不上")
                # 留在眼前的①②④⑤(更老的②只留没办完的)每次呼吸都跟原卷逐行核一遍: 一行不是原卷原行就停
                vb = keep_verbatim_bad(got["keep"], body) if "keep" in got else []
                if vb:
                    bad.append(f"归档卷 {e['vol']} 留在眼前的那份有 {len(vb)} 行不是原卷里的原行(如「{vb[0][:30]}」)")
                if e.get("idx_ptr") and "idx" in got:
                    np_ = [l for l in got["idx"].split("\n") if l.strip() and arch_ptr(e["vol"]) not in l]
                    if np_:
                        bad.append(f"归档卷 {e['vol']} 的目录有 {len(np_)} 行没带来源指针")
        want = (self.meta or {}).get("landmarks_sha256")
        if want and sha256_text(self.landmarks() or "") != want:
            bad.append("情感地标 landmarks.md 被动过")
        return bad

    def commit(self, entries, staged, raw_lists, moves, files, meta, log):
        """接回那一刻落盘: 先写新卷文件, 再挪原卷进 archive/, 写归档卷留在眼前的两份和地标, 最后整本换索引册和 last_block."""
        os.makedirs(os.path.join(self.dir, "archive"), exist_ok=True)
        for vol, text in staged.items():
            e = next(x for x in entries if x["vol"] == vol)
            p = os.path.join(self.dir, e["file"])
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(p + ".tmp", p)
        for vol, lst in raw_lists.items():
            e = next(x for x in entries if x["vol"] == vol)
            with open(os.path.join(self.dir, e["raw_list"]), "w", encoding="utf-8") as f:
                json.dump(lst, f, ensure_ascii=False)
        for src, dst in moves:
            if os.path.exists(os.path.join(self.dir, src)):
                shutil.move(os.path.join(self.dir, src), os.path.join(self.dir, dst))
                log(f"原卷整卷挪进归档(一字不改): {src} → {dst}")
        for rel, text in files.items():
            p = os.path.join(self.dir, rel)
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(p + ".tmp", p)
        tmp = self.index_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for e in sorted(entries, key=lambda x: x["vol"]):
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        os.replace(tmp, self.index_path)
        with open(self.meta_path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
        os.replace(self.meta_path + ".tmp", self.meta_path)
        self.entries, self.meta = entries, meta

    def commit_extra(self, files, log, meta_extra=None):
        """0.2.56: 接回以后补做的(情感地标、地标挤出账)单独落盘; 改了地标就把 last_block.json 里的地标指纹(重挑过的连挑法指纹)一起换掉, 下回呼吸核得上."""
        for rel, text in files.items():
            p = os.path.join(self.dir, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(p + ".tmp", p)
        if "landmarks.md" in files and self.meta is not None:
            self.meta = dict(self.meta, landmarks_sha256=sha256_text(files["landmarks.md"]), **(meta_extra or {}))
            with open(self.meta_path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.meta, f, ensure_ascii=False, indent=1)
            os.replace(self.meta_path + ".tmp", self.meta_path)
        log(f"接回后补做的落盘: {', '.join(sorted(files))}")


def toc_pick_lines(idx, k):
    """甲案: 一卷目录(idx 文本)最多留 k 行. 先留带 ★ 的行; ★ 多于 k 就在★行里按段号均匀取 k 行; ★ 不够 k 行再从没★的行里按段号均匀补;
    行数 <= k 的卷原样不动. 返回 (留下的行(原文顺序), 总行数). 行只挑不改一个字."""
    lines = [l for l in idx.strip().split("\n") if l.strip()]
    n = len(lines)
    if k <= 0 or n <= k:
        return lines, n

    def seg_key(i):
        m = re.search(r"第\s*(\d+)\s*段", lines[i])
        return (int(m.group(1)) if m else 10 ** 9, i)

    def spread(ids, r):  # ids 按段号排好, 取 r 个均匀分布的(每一格取中间那个)
        ids = sorted(ids, key=seg_key)
        if r >= len(ids):
            return list(ids)
        return [ids[(2 * j + 1) * len(ids) // (2 * r)] for j in range(r)]

    star = [i for i, l in enumerate(lines) if re.match(r"^\s*[-*•]?\s*★", l)]
    star_set = set(star)
    rest = [i for i in range(n) if i not in star_set]
    chosen = spread(star, k) if len(star) >= k else star + spread(rest, k - len(star))
    return [lines[i] for i in sorted(set(chosen))], n


def render_digest(e, keep, idx, vol_dir, idx_only=False, toc=True, toc_lines=0, path_short=False):
    """归档卷在回忆块里的样子: 卷名 + 原文在哪 + 留在眼前的①②④⑤(更老的②只留没办完的) + 一行一事的目录.
    idx_only: 比最新 K 卷更老的归档卷, 眼前只留"没办完的②"和目录; ①④⑤留在原卷里, 要用自己翻.
    toc=False(0.2.30 archive_toc_keep): 这一卷眼前不摆目录行(②没办完的照留; 目录在 archive/ 里, 由 build_block 的 toc_note 一行统一指路).
    toc_lines=k(>0, 0.2.30 甲案 archive_toc_old_lines): 目录最多摆 k 行(★ 先留, 再按段号均匀取), 末尾一行说共几行、其余在哪; 行数 <= k 原样.
    path_short=True(0.2.30 丙案 archive_path_short): 卷头"整卷原文"那行的目录前缀写成"同上目录", 只留 archive/vol_NNNN.md."""
    shown, total = (toc_pick_lines(idx, toc_lines) if (toc and toc_lines and toc_lines > 0) else (None, 0))
    if shown is not None and len(shown) < total:
        body = "\n".join(shown) + f"\n〔这一卷目录共 {total} 行，其余在 archive/vol_{e['vol']:04d}.idx.md〕"
    else:
        body = idx.strip()
    tail = (f"\n〔这一卷的目录：一行一件事，行末是卷号段号和原卷路径〕\n{body}" if toc else "")
    where = f"同上目录/{e['file']}" if path_short else f"{vol_dir}/{e['file']}"
    if idx_only:
        c2 = eye_col2(keep)
        return (f"══ 归档卷 {e['vol']}（{e['start_local']} 至 {e['end_local']}）══\n"
                f"整卷原文：{where}（一字没改；这一卷的①规矩、④对方的原话、⑤对方定的数都在原卷里，要用先翻）"
                + (f"\n〔这一卷还摆在眼前的②：{'只留没办完的，' if e.get('tier') == 'slim' else ''}原行照搬〕\n{c2}" if c2 else "")
                + tail)
    what = ("①④⑤原文照搬，②只留没办完的" if e.get("tier") == "slim" else "①②④⑤，原文照搬")
    return (f"══ 归档卷 {e['vol']}（{e['start_local']} 至 {e['end_local']}）══\n"
            f"整卷原文：{where}（一字没改）\n"
            f"〔这一卷留在眼前的{what}〕\n{keep.strip()}"
            + tail)


def toc_dropped(arch, n):
    """archive_toc_keep = n(>0)时, 归档卷(按时间先后排)里哪几卷眼前不摆目录行(甲案开了 archive_toc_old_lines 时是'只留几行'): 除了最近 n 卷的所有更老的卷. n<=0(缺省) = 都摆, 返回 []. 只数归档卷, 现役卷不占名额."""
    if not n or n <= 0 or len(arch) <= n:
        return []
    return [e["vol"] for e in arch[:len(arch) - n]]


def toc_note(vols, vol_dir):
    """被拿掉目录行的那几卷, 回忆块里统一换成的一行(指到 archive/ 里它们各自的 vol_NNNN.idx.md 和原卷)."""
    if not vols:
        return ""
    lo, hi = min(vols), max(vols)
    span = f"卷 {lo}" if lo == hi else f"卷 {lo}–{hi}"
    return (f"〔{span} 的目录在 {vol_dir}/archive/（vol_NNNN.idx.md 是一行一件事的目录、vol_NNNN.md 是原卷），"
            f"眼前不摆；要翻去读原卷。〕")


def build_block(first_line, landmarks, digests, vol_texts, vol_dir, session_path, recent=None, n_idx_only=0, toc_dropped_vols=(), toc_old_lines=0, path_short=False, always=None, weekly=None, keep_in_mind=None):
    """接回去的整份回忆块. 第一行固定是置顶总册那句(含"办完的在另一本"); 情感地标挂在最前面;
    归档卷只留①②④⑤和目录; 现役卷文件原文一字不动排在后面."""
    parts = ([first_line, ""] if first_line else []) + [CC_HEAD, "", "Summary:"]
    if always:
        parts += [vb_cap.ALWAYS_HEAD, always.rstrip("\n"), ""]
    if keep_in_mind:
        parts += [vb_keepin.HEAD, keep_in_mind, ""]
    if recent:
        parts += [recent.strip(), ""]
    if landmarks and landmarks.strip():
        parts += ["〔情感地标〕最重的几件事，固定挂在最前面：〔甜〕的提醒你们的爱，〔教训〕的提醒你别再惹对方；"
                  "行末是卷号段号，要细节就去翻那一卷。", landmarks.strip(), ""]
    parts += [f"〔回忆分卷：现役 {len(vol_texts)} 卷原样在下面，按时间先后排，新卷接在最后"
              + (f"；归档 {len(digests)} 卷：最新的 {len(digests) - n_idx_only} 卷留①④⑤原文、②栏和一行一事的目录"
                 + (f"，更老的 {n_idx_only} 卷眼前只留没办完的②和目录（它们的①④⑤在原卷里，说到了先翻原卷）" if n_idx_only else "")
                 + ((f"；最近 {len(digests) - len(toc_dropped_vols)} 个归档卷的目录全摆，更老的 {len(toc_dropped_vols)} 卷每卷最多留 {toc_old_lines} 行目录"
                     f"（带★的先留，其余按段号均匀取；目录行多于这个数的，末尾写了共几行，全目录在各卷 archive/vol_NNNN.idx.md）")
                    if (toc_dropped_vols and toc_old_lines) else
                    f"；只有最近 {len(digests) - len(toc_dropped_vols)} 个归档卷摆目录，更老的 {len(toc_dropped_vols)} 卷目录行不摆，见下面一行指路" if toc_dropped_vols else "")
                 + f"；整卷原文在 {vol_dir}/archive/，一字没改"
                 + ("（第二个归档卷起卷头只写“同上目录/archive/vol_NNNN.md”，目录就是上面这个）" if (path_short and len(digests) > 1) else "")
                 + "。"
                 "目录里提到的事，要说细节、要下判断之前，先 Read 那一卷对应的段" if digests else "")
              + f"。卷册索引在 {vol_dir}/index.jsonl；还要更细的，按卷头的原话行号去翻原话。〕", ""]
    if toc_dropped_vols and not toc_old_lines:
        parts += [toc_note(list(toc_dropped_vols), vol_dir), ""]
    for w in (weekly or ()):
        parts += [w.rstrip(), ""]
    for d in digests:
        parts += [d.rstrip(), ""]
    for t in vol_texts:
        parts += [t.rstrip("\n"), ""]
    parts += [CC_TAIL.format(path=session_path), "", "Recent messages are preserved verbatim."]
    return "\n".join(parts)


def same_night(a, b, day_gap_h=DAY_GAP_H, segs=None):
    """卷 a 里对方最后一句和卷 b 里对方第一句隔不到 day_gap_h 小时 = 同一夜被分在两卷.
    (只看对方的话: 对方睡着时我这边的叫醒、干活不算对方的夜.) 卷里没记对方的话, 退回看卷的起止时刻."""
    if segs is not None and segs.get(a.get("vol")) != segs.get(b.get("vol")):
        return False   # 一夜超过封顶被 night_segments 切开了
    try:
        if a.get("her_last") and b.get("her_first"):
            t1 = datetime.datetime.strptime(a["her_last"], "%Y-%m-%d %H:%M")
            t2 = datetime.datetime.strptime(b["her_first"], "%Y-%m-%d %H:%M")
        else:
            t1 = datetime.datetime.fromisoformat(a["end_iso"].replace("Z", "+00:00"))
            t2 = datetime.datetime.fromisoformat(b["start_iso"].replace("Z", "+00:00"))
    except (KeyError, AttributeError, ValueError):
        return False
    return (t2 - t1).total_seconds() < day_gap_h * 3600


def _her_bounds(e):
    """卷里对方第一句/最后一句的本地时刻(不带时区); 没记对方的话退回卷的起止本地时刻; 都读不出返回 None."""
    for f, l in (("her_first", "her_last"), ("start_local", "end_local")):
        if e.get(f) and e.get(l):
            try:
                return (datetime.datetime.strptime(e[f], "%Y-%m-%d %H:%M"), datetime.datetime.strptime(e[l], "%Y-%m-%d %H:%M"))
            except ValueError:
                pass
    return None


def _cap_run(es, lo, hi, span_max_s):
    """es[lo..hi] 是一串首尾相接的同一夜. 从头到尾超过 span_max_s 就切开: 在掐头去尾各四分之一后的中段, 挑对方两卷话之间
    最长的空当下刀(平手取最靠中点), 中段一个接缝都没有就取最靠中点的; 切完两半各自再查, 直到每段不超. 返回 {切在哪卷之后}."""
    bs = [_her_bounds(e) for e in es[lo:hi + 1]]
    if any(b is None for b in bs):
        return set()
    cuts = set()

    def split(a, z):
        if a >= z:
            return
        t0, t1 = bs[a][0], bs[z][1]
        if (t1 - t0).total_seconds() <= span_max_s:
            return
        mid, q = t0 + (t1 - t0) / 2, (t1 - t0) / 4
        joints = []
        for j in range(a, z):
            gap = (bs[j + 1][0] - bs[j][1]).total_seconds()
            pos = bs[j][1] + (bs[j + 1][0] - bs[j][1]) / 2
            joints.append((j, gap, abs((pos - mid).total_seconds()), pos))
        inner = [x for x in joints if t0 + q <= x[3] <= t1 - q]
        j = (min(inner, key=lambda x: (-x[1], x[2])) if inner else min(joints, key=lambda x: (x[2], -x[1])))[0]
        cuts.add(lo + j)
        split(a, j)
        split(j + 1, z)

    split(0, len(bs) - 1)
    return cuts


def night_segments(entries, day_gap_h=DAY_GAP_H, span_max_h=NIGHT_SPAN_MAX_H):
    """给每卷编一个"夜段"号: 一串隔不到 day_gap_h 的卷从头到尾超过 span_max_h 小时就按 _cap_run 切开, 切开的两边号不同.
    返回 {卷号: 段号}; same_night / eye_idx_only 带上它, 号不同就不算同一夜."""
    es = sorted(entries, key=lambda e: (e.get("start_iso") or "", e["vol"]))
    cuts, i = set(), 0
    while i < len(es):
        j = i
        while j + 1 < len(es) and same_night(es[j], es[j + 1], day_gap_h):
            j += 1
        if j > i:
            cuts |= _cap_run(es, i, j, span_max_h * 3600)
        i = j + 1
    segs, seg = {}, 0
    for idx, e in enumerate(es):
        segs[e["vol"]] = seg
        if idx in cuts:
            seg += 1
    return segs



def her_span(sess, uuids):
    """这些记录里对方第一句、最后一句的本地时刻(行首时间). 老式卷整本太长, 只看轻量镜像; 新卷逐条读, 连对方插进来的也算."""
    ts = [t for t in (her_time(sess.recs[u]) for u in uuids) if t]
    return (ts[0].strftime("%Y-%m-%d %H:%M"), ts[-1].strftime("%Y-%m-%d %H:%M")) if ts else (None, None)


def her_span_records(sess, uuids):
    ts = sorted(t for t, _ in her_corpus_from(sess, uuids))
    return (ts[0], ts[-1]) if ts else (None, None)


def eye_idx_only(arch, k, day_gap_h=DAY_GAP_H, segs=None):
    """归档卷里哪几卷眼前只留"没办完的②+目录"(①④⑤留在原卷). 本来是"比最新 k 卷更老的"; 现定 2(不许劈开同一夜): 降级的那条线不许落在同一夜的两卷中间——落在了, 就把线往老的那头挪, 挪到头一个不在同一夜的接缝
    (同一夜的卷一起还带①④⑤); 一个这样的接缝都没有, 就一卷都不降. arch 按时间先后排. 返回 (只留目录的卷号, 线挪没挪)."""
    want = max(0, len(arch) - max(0, k))
    cut = want
    while 0 < cut < len(arch) and same_night(arch[cut - 1], arch[cut], day_gap_h, segs):
        cut -= 1
    return [e["vol"] for e in arch[:cut]], cut != want


_CJK_RE = re.compile(r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef\u2014\u2018-\u201f\u2026]")
_ALNUM_RE = re.compile(r"[0-9A-Za-z]")
_ASCII_WS_RE = re.compile(r"[ \t\r\n\x0b\x0c]")
_ASCII_RE = re.compile(r"[\x00-\x7f]")


def est_text_tokens(text, w=None):
    """0.2.31(分支): 按字符种类折 token(汉字/英数/ASCII 标点/空白/其他各一个权重, CJK_WEIGHTS).
    中文多的文本(回忆块)比 字数×0.8 准得多; 英文多的(思考块、工具清单)也不会虚高."""
    if not text:
        return 0
    w = w or CJK_WEIGHTS
    n = len(text)
    cjk = len(_CJK_RE.findall(text))
    alnum = len(_ALNUM_RE.findall(text))
    ascii_n = len(_ASCII_RE.findall(text))
    ws = len(_ASCII_WS_RE.findall(text))
    punct = max(0, ascii_n - alnum - ws)
    other = max(0, n - cjk - ascii_n)
    return int(cjk * w["cjk"] + alnum * w["alnum"] + punct * w["punct"] + ws * w["space"] + other * w["other"])


def est_tokens(text):
    if TOKEN_ESTIMATOR == "cjk":
        return est_text_tokens(text)
    return int(len(text) * TOKENS_PER_CHAR)


def parse_json_reply(text):
    a, b = text.find("{"), text.rfind("}")
    if a == -1 or b == -1:
        raise ValueError("回话里没有 JSON")
    return json.loads(text[a:b + 1])


# ───────────────────────── 2A: 人设、素材、直调、核对 ─────────────────────────
class Blocked(Stop):
    """直调被 API 拦下(或出错), 按对方的规矩重试完了还不行."""


def persona_sections_of(text, sections, anchor=None):
    """0.2.13: 从一份人设文件里取这几个 "## 标题" 小节(整节原文, 按给的顺序); anchor 给了就从那一行字往下找. 一节都没有 = 空串."""
    if anchor:
        i = text.find(anchor)
        if i == -1:
            return ""
        text = text[i:]
    got = {}
    for sec in re.split(r"(?m)^## ", text)[1:]:
        title = sec.split("\n", 1)[0].strip()
        if title in sections and title not in got:
            got[title] = "## " + sec.rstrip()
    return "\n\n".join(got[x] for x in sections if x in got)


def persona_text(files, max_chars=PERSONA_MAX_CHARS, sections=None, anchor=None):
    """人设: 配置里列的文件(缺省 ~/.claude/CLAUDE.md 和工作目录的 CLAUDE.md)原文拼起来, 总长封顶; 一个都没有就是空(照样能写).
    0.2.13: 配了 sections 就只取各文件里那几节整节原文(一节都对不上的文件整个不带; 所有文件都对不上 = 退回整个文件, 不让人设变空)."""
    raw = []
    for p in files:
        try:
            t = open(os.path.expanduser(p), encoding="utf-8").read().strip()
        except OSError:
            continue
        if t:
            raw.append(t)
    parts = raw
    if sections:
        picked = [x for x in (persona_sections_of(t, list(sections), anchor) for t in raw) if x]
        parts = picked or raw
    t = "\n\n".join(parts)
    if len(t) > max_chars:
        t = t[:max_chars] + "\n（人设文件过长，后面的被截掉）"
    return ("〔我的人设和行事规矩，来自我自己的设置文件，写回忆时要用这个口吻〕\n" + t) if t else ""

HER_LINE_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2})(:\d{2})?\]\s*(.*)", re.S)
PASTE_RE = re.compile(r"^<pasted_content[^>]*>\s*|\s*</pasted_content[^>]*>\s*$")


def unwrap(t):
    """对方的长话、群通知进窗时会被包在 <pasted_content> 里; 拆掉外壳再认是不是对方的话."""
    return PASTE_RE.sub("", t).strip()


HER_NAMES = ()          # 群帖里对方的显示名(配置 her_names); 空 = 不特别认群帖(旧行为)
HER_CALL_TOOLS = ()     # 通话工具键(配置 her_call_tools, 写法 "服务名/工具名", 如 "ringback-video/vc_converse"); 空 = 不认通话里的话
GROUP_HEAD_RE = re.compile(r"^💬\s*【[^】\n]*】\s*([^\n]*?)\s*说\s*[:：]\s*\n(?:mid:[^\n]*\n)?", re.M)
GROUP_TAIL_RE = re.compile(r"\n回帖\s*[:：].*\Z", re.S)
CALL_REPLY_RE = re.compile(r'(?:User replied|She said|she said)\s*:?\s*"(.*)"', re.S)
CALL_TALKOVER_RE = re.compile(r'talked over you with\s*:?\s*"(.*?)"(?=\s*(?:\.\s|\.?$|\s[A-Z]))', re.S)
TASK_SUMMARY_RE = re.compile(r"\(([^()\s]+/[^()\s]+)\)\s*completed")
TASK_RESULT_RE = re.compile(r"<result>\s*(.*?)\s*</result>", re.S)


def tool_key(name):
    """mcp__ringback-video__vc_converse → ringback-video/vc_converse."""
    n = name[5:] if name.startswith("mcp__") else name
    return n.replace("__", "/", 1)


def set_her_sources(names=(), tools=()):
    """配置 her_names / her_call_tools(装内核的地方调一次)."""
    global HER_NAMES, HER_CALL_TOOLS
    HER_NAMES = tuple(n for n in (names or ()) if n)
    HER_CALL_TOOLS = tuple(tool_key(t) for t in (tools or ()) if t)


def _local_said(ts, t):
    loc = local_dt(ts)
    if loc is None or not t:
        return None
    return loc.strftime("%Y-%m-%d %H:%M"), loc.strftime("%Y-%m-%d %H:%M:%S"), t


def _unwrap_result(x):
    """电话工具的结果有的外面包一层 JSON: {"result": "…"}; 拆开返回里面的字符串."""
    x = x.strip()
    if x.startswith("{") and '"result"' in x[:20]:
        try:
            v = json.loads(x)
        except ValueError:
            return x
        if isinstance(v, dict) and isinstance(v.get("result"), str):
            return v["result"]
    return x


_NOT_HER_RE = re.compile(r"^\s*(\[[^\]]*\]\s*$|MCP tool .* still running)", re.S)


def _call_reply(text, key=""):
    """一条电话工具结果里对方说的话. 先认 User replied/She said "…" 和对方插话的 The user talked over you with "…";
    都没有时, listen 类工具(工具键以 /listen 或 /vc_listen 结尾)整段就是对方的话, 但 [SILENCE] [NO ANSWER] [unclear] 一类方括号标记和报错不算."""
    text = _unwrap_result(text or "")
    m = CALL_REPLY_RE.search(text) or CALL_TALKOVER_RE.search(text)
    if m:
        got = m.group(1).strip()
    elif key.endswith(("/listen", "/vc_listen")) and text and not text.startswith(("[", "Error", "INTERRUPTED")):
        got = text.strip()
    else:
        return None
    if not got or _NOT_HER_RE.match(got):          # 整段方括号标记([unclear] 等)、后台"还在跑"提示不是对方的话
        return None
    return got


def _her_call(d):
    """通话里对方说的话(电话工具的结果, 或包在任务通知里的那种); 不是返回 None. 我在电话里说的(tool_use 的 text 参数)不会走到这里."""
    if not HER_CALL_TOOLS or d.get("type") != "user":
        return None
    c = (d.get("message") or {}).get("content")
    if isinstance(c, list):
        names = d.get("_tools") or []
        blocks = [b for b in c if isinstance(b, dict) and b.get("type") == "tool_result"]
        for b, n in zip(blocks, names):
            if n not in HER_CALL_TOOLS:
                continue
            x = b.get("content")
            x = x if isinstance(x, str) else " ".join(y.get("text", "") for y in (x or []) if isinstance(y, dict))
            got = _call_reply(x, n)
            if got:
                return got
        return None
    if isinstance(c, str) and (d.get("origin") or {}).get("kind") == "task-notification":
        m = TASK_SUMMARY_RE.search(c)
        if not m or m.group(1) not in HER_CALL_TOOLS:
            return None
        r = TASK_RESULT_RE.search(c)
        return _call_reply(r.group(1) if r else c, m.group(1))
    return None


def _her_group(t, ts):
    """群帖送进窗的那种(一条记录里可能打包好几个帖): 按帖头切开逐帖认, 发帖人是对方(配置 her_names)的那几段才算对方的话,
    去掉抬头、mid 行、每帖尾部"回帖: …"命令. 返回 (本地分钟, 带秒时刻, 正文)、"other"(帖都是别人的)或 None(不是群帖/没配)."""
    if not HER_NAMES or not t.startswith("💬"):
        return None
    heads = list(GROUP_HEAD_RE.finditer(t))
    if not heads or heads[0].start() != 0:
        return None
    mine = []
    for i, m in enumerate(heads):
        if m.group(1).strip() not in HER_NAMES:
            continue
        seg = t[m.end():heads[i + 1].start() if i + 1 < len(heads) else len(t)]
        body = GROUP_TAIL_RE.sub("", seg).strip()
        if body:
            mine.append(body)
    if not mine:
        return "other"
    return _local_said(ts, "\n\n".join(mine))


def her_said(d):
    """一条记录若是对方说的话, 返回 (本地分钟, 带秒的行首时刻, 正文); 不是返回 None.
    对方的话几种进窗: 普通的 user 记录; 我正在干活时对方插进来的, 记成 attachment(type=queued_command, humanTurn);
    (配置了 her_names / her_call_tools 才有)对方在群里发的帖(去抬头和回帖命令)、对方在电话里说的(电话工具结果里引号那段).
    (只认 user 那种会把对方插进来的话整句漏掉; 群帖和电话里的话不认会被判成找不到.)"""
    call = _her_call(d)
    if call:
        return _local_said(d.get("timestamp"), call)
    if d.get("type") == "user":
        if not _is_human(d):
            return None
        t = unwrap(_text_of(d).strip())
    elif d.get("type") == "attachment":
        a = d.get("attachment") or {}
        if a.get("type") != "queued_command" or not isinstance(a.get("prompt"), str):
            return None
        if not (a.get("humanTurn") or (a.get("origin") or {}).get("kind") == "human"):
            return None
        t = unwrap(a["prompt"].strip())
    else:
        return None
    g = _her_group(t, d.get("timestamp"))
    if g == "other":
        return None
    if g:
        return g
    hs = DIALECT.said(t, d.get("timestamp"))
    return (hs[0], hs[1], hs[2]) + ((hs[3],) if hs[3] else ()) if hs else None


def queued_text(d):
    """排队插进来的那种(不管是不是对方)的正文; 不是就 None."""
    a = d.get("attachment") or {}
    if d.get("type") == "attachment" and a.get("type") == "queued_command" and isinstance(a.get("prompt"), str):
        return unwrap(a["prompt"].strip())
    return None


def tool_hint(b):
    name = b.get("name") or "?"
    inp = b.get("input") or {}
    for k in ("description", "file_path", "path", "pattern", "url", "query", "command"):
        v = inp.get(k)
        if isinstance(v, str) and v.strip():
            return f"{name}：{' '.join(v.split())[:60]}"
    return name


def build_material(sess, uu):
    """2A 写新卷的素材: 对方的话、我回对方的正文原样; 我动手做的事每轮并成一行记号(工具的输出不送);
    别处送进窗里的消息只留开头 300 字. 思考块一律不读不送. 同时收好核对用的原话(全文)."""
    lines, her, mine, other, tools = [], [], [], [], []
    last_ts = None

    def flush_tools(ts):
        if tools:
            s = "；".join(tools)
            lines.append(f"[{ts}] 〔我动手 {len(tools)} 次〕{s[:240]}{'…' if len(s) > 240 else ''}")
            tools.clear()

    for u in uu:
        r = sess.recs[u]
        if r["type"] not in ("user", "assistant", "attachment"):
            continue
        d = sess.record(u)
        if r["type"] == "attachment":
            q = queued_text(d)
            if not q:
                continue
            ts = nz_local(d.get("timestamp"))
            flush_tools(last_ts or ts)
            hs = her_said(d)
            if hs:
                lines.append(f"[{hs[1]}] 对方（我干活时插进来的）{DIALECT.said_note(hs)}：{hs[2]}")
                her += [(x, hs[2]) for x in (hs[0],) + tuple(hs[3:4])]
            else:
                o = " ".join(q.split())
                lines.append(f"[{ts}] 〔送进窗里的〕{o[:300]}{'…' if len(o) > 300 else ''}")
                other.append((ts, q))
            last_ts = ts
            continue
        if d.get("isMeta") or d.get("isCompactSummary"):
            continue
        m = d.get("message") or {}
        c = m.get("content")
        ts = nz_local(d.get("timestamp"))
        if r["type"] == "assistant":
            if str(m.get("model") or "").startswith("<"):
                continue
            blocks = c if isinstance(c, list) else ([{"type": "text", "text": c}] if isinstance(c, str) else [])
            for b in blocks:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and DIALECT.clean_mine(b.get("text") or "").strip():
                    flush_tools(last_ts or ts)
                    t = DIALECT.clean_mine(b["text"]).strip()
                    lines.append(f"[{ts}] 我：{t}")
                    mine.append((ts, t))
                elif b.get("type") == "tool_use":
                    tools.append(tool_hint(b))
            last_ts = ts
            continue
        if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            hs = her_said(d) if r.get("tools") else None
            if hs:
                flush_tools(last_ts or ts)
                lines.append(f"[{hs[1]}] 对方（电话里说的）：{hs[2]}")
                her.append((hs[0], hs[2]))
                last_ts = ts
            continue
        t = unwrap(_text_of(d).strip())
        if not t:
            continue
        flush_tools(last_ts or ts)
        hs = her_said(d)
        if hs:
            lines.append(f"[{hs[1]}] 对方{DIALECT.said_note(hs)}：{hs[2]}")
            her += [(x, hs[2]) for x in (hs[0],) + tuple(hs[3:4])]
        else:
            o = " ".join(t.split())
            lines.append(f"[{ts}] 〔送进窗里的〕{o[:300]}{'…' if len(o) > 300 else ''}")
            other.append((ts, t))
        last_ts = ts
    flush_tools(last_ts or "?")
    return "\n".join(lines), {"her": her, "mine": mine, "other": other}


def her_corpus_from(sess, uuids):
    """核对用: 这些记录里对方的话(全文, 去掉行首时刻; 含对方在我干活时插进来的)."""
    out = []
    for u in uuids:
        r = sess.recs.get(u)
        if not r or not (r.get("human") or r.get("hc") or r.get("tools") or r["type"] == "attachment"):
            continue
        hs = her_said(sess.record(u))
        if hs:
            out.append((hs[0], hs[2]))
    return out


WS_RE = re.compile(r"\s+")
EDGE_PUNCT = " \t\r\n，。！？、；：,.!?;:…—-~～“”\"'‘’「」『』（）()"
QUOTE_RE = re.compile(r"「([^「」\n]{1,600})」|“([^“”\n]{1,600})”|『([^『』\n]{1,600})』|\"([^\"\n]{1,600})\"")
LINE_TS_RE = re.compile(r"(\d{4}-\d{2}-\d{2})\s*(\d{1,2}:\d{2})?(?::\d{2})?")   # 时刻可能带秒(照对方行首抄的), 秒一起吃掉
NUM_RE = re.compile(r"(?<![A-Za-z0-9.])\d+(?:\.\d+)?(?![A-Za-z0-9])")
DATELIKE_RE = re.compile(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}-\d{1,2}(?![\d])|\d{1,2}月\d{1,2}日|\d{1,2}:\d{2}(?::\d{2})?|\d{4}年")


CJK_SPACE_RE = re.compile(r"(?<=[\u3000-\u9fff\uff00-\uffef])[ \t]+|[ \t]+(?=[\u3000-\u9fff\uff00-\uffef])")


# 全角/半角标点算同一个(有的写手抄原话会把 ，！？：（） 写成 ,!?:() 或反过来; 2026-11-26 一个 200k 窗第二回因此判红).
# 只做一对一的换: 全角 ASCII 区(！到～)→半角, 句号、弯引号→直的; 写进卷里的字另由 restore_quotes 换回原话的写法.
PUNCT_FOLD = {i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)}
PUNCT_FOLD.update({0x3002: ord("."), 0x201C: ord('"'), 0x201D: ord('"'), 0x2018: ord("'"), 0x2019: ord("'"), 0x3000: ord(" ")})


def norm(s):
    # 只去两头空白; 内容中间的空白保留(连续的并成一个空格), 不全删: 全删会把 "I am now here" 当成 "I am nowhere"
    # 中文和字母数字之间的空格不算(有的模型抄原话会在"审计2"中间加空格), 英文词之间的空格照留
    return CJK_SPACE_RE.sub("", WS_RE.sub(" ", s).strip()).translate(PUNCT_FOLD)


def raw_span(raw, q):
    """q 跟 raw 里连续的一段只差空白和全角半角标点时, 返回 raw 里那一段原样的字; 一字不差本来就在里面、或对不上, 返回 None."""
    if not q or q in raw:
        return None
    want = [c for c in q.translate(PUNCT_FOLD) if not c.isspace()]
    if len(want) < 2:
        return None
    fr = raw.translate(PUNCT_FOLD)
    nq = norm(q)
    i = fr.find(want[0])
    while i >= 0:
        j, k = i, 0
        while j < len(fr) and k < len(want):
            if fr[j].isspace():
                j += 1
            elif fr[j] == want[k]:
                j, k = j + 1, k + 1
            else:
                break
        if k == len(want) and norm(raw[i:j]) == nq:
            return raw[i:j]
        i = fr.find(want[0], i + 1)
    return None


def restore_quotes(body, corpus):
    """核对过了的引号, 里面的字跟原话只差空白/全角半角标点的, 换回原话的写法(卷里照原话, 不照写手的手误). 返回 (正文, 换了几处)."""
    n = [0]

    def sub(m):
        gi = next(i for i, g in enumerate(m.groups(), 1) if g is not None)
        q = m.group(gi)
        core = q.strip(EDGE_PUNCT)
        if len(norm(core)) < 2:
            return m.group(0)
        for hers in (True, False):
            for _, raw in corpus.find(q, hers_only=hers):
                for part in ((q, core) if q != core else (core,)):     # 先整句(连两头的标点), 不行再只换中间
                    got = raw_span(raw, part)
                    if got and got != part:
                        n[0] += 1
                        a = m.start(gi) - m.start(0) + q.index(part)
                        whole = m.group(0)
                        return whole[:a] + got + whole[a + len(part):]
                if core in raw:
                    return m.group(0)
        return m.group(0)
    return QUOTE_RE.sub(sub, body), n[0]


def quote_core(q):
    return norm(q.strip(EDGE_PUNCT))


def _minute(s):
    try:
        return datetime.datetime.strptime(s, "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return None


class Corpus:
    """核对用的原话: 对方的话 / 全部(对方的、我的、送进来的). 都按本地分钟记时刻."""

    def __init__(self, her, mine=(), other=()):
        self.her = [(_minute(t), norm(x), x) for t, x in her]
        self.all = self.her + [(_minute(t), norm(x), x) for t, x in list(mine) + list(other)]

    def find(self, q, hers_only=False):
        nq = quote_core(q)
        if len(nq) < 2:
            return []
        return [(t, raw) for t, n, raw in (self.her if hers_only else self.all) if nq in n]


def _line_time(line):
    m = LINE_TS_RE.search(line)
    if not m or not m.group(2):
        return None, m
    return _minute(f"{m.group(1)} {int(m.group(2).split(':')[0]):02d}:{m.group(2).split(':')[1]}"), m


_OPEN_CLOSE = (("「", "」"), ("“", "”"), ("『", "』"))


def _quote_open(line):
    """这一行末尾是不是还有没合上的引号(对方原话本身带换行, 写手照原样写成两行)."""
    if any(line.count(a) > line.count(b) for a, b in _OPEN_CLOSE):
        return True
    return line.count('"') % 2 == 1


def join_quote_lines(sec, max_join=6):
    """把引号跨行的并成一行(换行当空白, 跟 norm 一个口径), 再一行一行核. 合不上的(下面接不出闭引号)原样保留, 照旧判红."""
    lines = [l for l in sec.split("\n") if l.strip()]
    out, i = [], 0
    while i < len(lines):
        cur, j = lines[i], i
        if _quote_open(cur):
            k, buf = i + 1, cur
            while k < len(lines) and k - i <= max_join:
                buf = buf.rstrip() + " " + lines[k].strip()
                k += 1
                if not _quote_open(buf):
                    cur, j = buf, k - 1
                    break
        out.append(cur)
        i = j + 1
    return out


def check_l4(sec, corpus):
    """④对方的原话: 每行要有时刻和引号; 引号里一字不差是对方某一句里连续的一段, 那句的时刻跟这行写的差不过 1 分钟."""
    ok, bad = [], []
    for line in join_quote_lines(sec):
        if "本卷无" in line and not QUOTE_RE.search(line):
            continue
        t, _ = _line_time(line)
        qs = [next(g for g in m.groups() if g is not None) for m in QUOTE_RE.finditer(line)]
        if not t or not qs:
            bad.append((line, "没写时刻或没带引号"))
            continue
        why = None
        for q in qs:
            hits = corpus.find(q, hers_only=True)
            if not hits:
                why = f"「{q[:30]}」在对方的原话里找不到一字不差连续的一处"
                break
            if not any(h and abs((h - t).total_seconds()) <= 60 for h, _ in hits):
                why = f"「{q[:30]}」找到了, 可时刻对不上(对方那句在 {', '.join(h.strftime('%m-%d %H:%M') for h, _ in hits[:3] if h)})"
                break
        (bad.append((line, why)) if why else ok.append(line))
    return ok, bad


LABEL_RE = re.compile(r'^[^「『“"：:]*[：:](?=\s*[「『“"])')      # ⑤行里紧挨着引号的那个"标签："


def check_l5(sec, corpus, slack_min=TIME_SLACK_MIN):
    """⑤对方定过的数: 只认对方说出口的(拿我的话核等于我提的数也能冒充对方定的).
    每行要有时刻; 带引号的, 引号里是对方某一句里连续的一段, 那句时刻跟这行差不过 slack 分钟;
    这一行里(日期时刻除外)出现的每个数, 都得在对方那句话里出现. 不带引号的, 得在差不过 slack 分钟的对方某一句话里找齐这行的数."""
    ok, bad = [], []
    for line in join_quote_lines(sec):
        if "本卷无" in line and not QUOTE_RE.search(line):
            continue
        t, m = _line_time(line)
        if not t:
            bad.append((line, "没写时刻"))
            continue
        rest = line[m.end():]
        qs = [next(g for g in mm.groups() if g is not None) for mm in QUOTE_RE.finditer(rest)]
        bare = QUOTE_RE.sub(" ", rest)
        # 0.2.44: 引号里那句自己就带着数时, 冒号前的标签里的数(版本号之类, 如"4.5的上下文大小")不拿去跟原话对
        lab = LABEL_RE.match(rest)
        if lab and any(re.search(r"\d", q) for q in qs):
            bare = QUOTE_RE.sub(" ", rest[lab.end():])
        nums = NUM_RE.findall(DATELIKE_RE.sub(" ", bare))
        near = [(h, raw) for h, n, raw in corpus.her if h and abs((h - t).total_seconds()) <= slack_min * 60]
        why = None
        if qs:
            for q in qs:
                hits = [(h, raw) for h, raw in corpus.find(q, hers_only=True)
                        if h and abs((h - t).total_seconds()) <= slack_min * 60]
                if not hits:
                    why = f"「{q[:30]}」在这个时刻前后 {slack_min} 分钟对方的原话里找不到一字不差连续的一处"
                    break
                src = [norm(raw) for _, raw in hits]
                miss = [x for x in nums if not any(x in s for s in src)]
                if miss:
                    why = f"数 {miss} 在对方那句话里没有"
                    break
        else:
            if not nums:
                why = "没带引号也没有数"
            elif not any(all(x in norm(raw) for x in nums) for _, raw in near):
                why = f"数 {nums} 在这个时刻前后 {slack_min} 分钟对方的话里找不齐"
        (bad.append((line, why)) if why else ok.append(line))
    return ok, bad


HER_CUE_RE = re.compile(r"对方(?:原话|[说问讲写喊骂]|回(?!来)|答(?!应)|哭着说|发来)|对方[：:]")
MINE_CUE_RE = re.compile(r"(?:我|自己)(?:原话|[说问讲写喊]|回(?!来)|答(?!应))|(?:我|自己)[：:]")


def attributed_to_her(text, start, end):
    """引号前后 20 字内(不跨行)写着"对方说/对方问/对方原话/对方："一类的, 就当这句引号是在说"对方这么说". 前面先有"我说"之类在后的, 那是我的话."""
    ls = text.rfind("\n", 0, start) + 1
    le = text.find("\n", end)
    le = len(text) if le < 0 else le
    pre, post = text[max(ls, start - 20):start], text[end:min(le, end + 20)]
    cues = [(m.start(), True) for m in HER_CUE_RE.finditer(pre)] + [(m.start(), False) for m in MINE_CUE_RE.finditer(pre)]
    if cues:
        return max(cues)[1]
    h, w = HER_CUE_RE.search(post), MINE_CUE_RE.search(post)
    return bool(h) and not (w and w.start() < h.start())


def dequote_unfound(text, corpus, misattrib=None):
    """①②③栏里的引号: 原话里找得到一字不差的留着; 找不到的去掉引号改成转述(5-b: 宁可零引号, 不许假引号).
    引号写成"对方说"的, 还得在对方的话里找得到; 只在我的话/送进窗的话里有(把我的话写成对方的), 也去引号(misattrib 里记下来)."""
    found, gone = [], []

    def sub(m):
        q = next(g for g in m.groups() if g is not None)
        if len(quote_core(q)) < 2:
            found.append(q)
            return m.group(0)
        if corpus.find(q) and corpus.find(q, hers_only=True) == [] and attributed_to_her(text, m.start(), m.end()):
            gone.append(q)
            if misattrib is not None:
                misattrib.append(q)
            return q
        if corpus.find(q):
            found.append(q)
            return m.group(0)
        gone.append(q)
        return q
    return QUOTE_RE.sub(sub, text), found, gone


def clean_body(text):
    """去掉①栏前面的壳话和代码块记号."""
    t = text.strip().strip("`").strip()
    p = col_positions(t)[0]
    if p is not None and 0 < p < 300:
        t = t[p:]
    return t.strip()


def check_body(body, corpus, max_chars, require_tags=False, start_local=None):
    """新卷收下前的整套核对(旧路上的围栏一样不少): 五栏齐、字数闸、禁词、④⑤锁死栏逐字核、正文引号逐字核;
    给了 start_local(这一卷起点的年月日时分)再核③栏有没有起点以前的日段."""
    rep = {"reasons": [], "locked_bad": [], "chars": len(body), "max": max_chars}
    if not cols_ok(body):
        ps = col_positions(body)
        rep["reasons"].append(f"没按固定五栏写(缺 {[COLS[i] for i, x in enumerate(ps) if x is None] or '顺序不对'})")
        rep["ok"] = False
        return rep
    if len(body) > max_chars:
        rep["reasons"].append(f"写了 {len(body)} 字, 超了上限 {max_chars} 字")
    for w in BANNED:
        if w in body:
            rep["reasons"].append(f"出现了禁词「{w}」{body.count(w)} 处")
    ok4, bad4 = check_l4(col_section(body, 3), corpus)
    ok5, bad5 = check_l5(col_section(body, 4), corpus)
    rep.update(n4=len(ok4), n5=len(ok5), bad4=bad4, bad5=bad5)
    rep["locked_bad"] = [("④", l, w) for l, w in bad4] + [("⑤", l, w) for l, w in bad5]
    if rep["locked_bad"]:
        rep["reasons"].append(f"锁死栏对不上: ④ {len(bad4)} 行、⑤ {len(bad5)} 行")
    if start_local:
        early = early_days(body, start_local)
        if early:
            rep["reasons"].append(f"③栏里有这一卷起点（{start_local[:10]}）以前的日段 {early}，多半复述了别的卷，这一卷只写 {start_local} 起这一段的原话")
    if require_tags:
        ut = untagged_lines(col_section(body, 2))
        rep["untagged"] = ut
        if ut:
            rep["reasons"].append(f"③栏有 {len(ut)} 行开头没标来源（[原话]/[见到]/[推测] 三选一），如「{ut[0][:40]}」")
    ps = col_positions(body)
    head = body[:ps[3]]
    mis = []
    _, found, gone = dequote_unfound(head, corpus, mis)
    rep.update(quotes_ok=len(found), dequoted=len(gone), dequoted_list=gone, misattributed=mis)
    rep["ok"] = not rep["reasons"]
    rep["only_locked"] = bool(rep["locked_bad"]) and len(rep["reasons"]) == 1
    return rep


def apply_dequote(body, corpus):
    ps = col_positions(body)
    head, tail = body[:ps[3]], body[ps[3]:]
    head2, _, _ = dequote_unfound(head, corpus)
    return head2 + tail


REFUSE_RE = re.compile(r"safeguards flagged|reasoning_extraction|Usage Policy|refus", re.I)


def classify_reply(stdout, stderr, rc):
    """直调回话 → ok/blocked/category/error/花费/用量/text. 单拎出来, 试跑自检拿造好的回话核这一条判据."""
    try:
        out = json.loads(stdout) if stdout.strip() else {}
    except ValueError:
        out = {}
    us = out.get("usage") or {}
    rec = {"ok": False, "blocked": False, "category": None, "error": None,
           "cost": round(float(out.get("total_cost_usd") or 0), 4), "input": us.get("input_tokens", 0),
           "cache_read": us.get("cache_read_input_tokens", 0), "cache_write": us.get("cache_creation_input_tokens", 0),
           "output": us.get("output_tokens", 0),
           "thinking": (us.get("output_tokens_details") or {}).get("thinking_tokens", 0),
           "stop_reason": out.get("stop_reason")}
    res = str(out.get("result") or "")
    # 被拦的样子: stop_reason=refusal, 或者回来的不是正文而是一句 "API Error: …safeguards flagged…[reasoning_extraction]"
    # (正文里本来就可能写到这些字, 所以只认出错的回话、或者整段以 API Error 开头的)
    looks_err = out.get("is_error") or res.lstrip().startswith(("API Error", "Error during"))
    if out.get("stop_reason") == "refusal" or (looks_err and REFUSE_RE.search(res[:2000])):
        m = re.search(r"\[([a-z_]+)\]", res[:2000])
        rec.update(blocked=True, category=m.group(1) if m else None, error=res[:300])
    elif rc != 0 or out.get("is_error") or not res.strip():
        rec["error"] = (res or stderr or f"rc={rc}")[:300]
    else:
        rec.update(ok=True, text=res)
    return rec


def run_claude(run, tag, user, system=None, effort=None, timeout=3600):
    """一次直调: 不带工具、不落会话、safe-mode; 系统提示后面接固定的一段(好吃缓存). 提示词和原样输出留在 run 目录 calls/ 下.
    返回一条记录(ok/blocked/category/error/秒/花费/用量/text), 不在这里重试."""
    d = os.path.join(run.dir, "calls")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, tag + ".prompt.txt"), "w", encoding="utf-8") as f:
        f.write(user)
    if system:
        sp = os.path.join(d, "system_append.txt")
        if not os.path.exists(sp):
            with open(sp, "w", encoding="utf-8") as f:
                f.write(system)
    cmd = [run.args.claude_bin, "-p", "--no-session-persistence", "--safe-mode", "--tools", "",
           "--model", run.model, "--output-format", "json", "--exclude-dynamic-system-prompt-sections"]
    if system:
        cmd += ["--append-system-prompt", system]
    if effort:
        cmd += ["--effort", effort]
    t0 = time.time()
    rec = {"tag": tag, "start": datetime.datetime.now().strftime("%H:%M:%S"), "ok": False, "blocked": False,
           "category": None, "error": None}
    try:
        r = subprocess.run(cmd, input=user, capture_output=True, text=True, timeout=timeout, cwd=d,
                           env={**os.environ, "VOLUME_BREATH_INNER": "1"})
        stdout, stderr, rc = r.stdout, r.stderr, r.returncode
    except subprocess.TimeoutExpired:
        stdout, stderr, rc = "", "timeout", -9
    rec["secs"] = round(time.time() - t0, 1)
    with open(os.path.join(d, tag + ".out.json"), "w", encoding="utf-8") as f:
        f.write(stdout)
    rec.update(classify_reply(stdout, stderr, rc))
    run.log(f"直调 {tag}: {'成' if rec['ok'] else ('被拦 ' + str(rec['category'] or '') if rec['blocked'] else '出错')}"
            f" {rec['secs']}s, 花费 ${rec['cost']:.2f}, 送入 {rec['input']}+缓存读 {rec['cache_read']}+缓存写 {rec['cache_write']}"
            f" token, 输出 {rec['output']}(思考 {rec['thinking']})" + ("" if rec["ok"] else f": {str(rec['error'])[:160]}"))
    return rec


def paragraphs(text):
    """编目录用的"段": 空行分段; 行首是年月日锚的也另起一段. 段号从 1 起, 按卷文件原文算, 永远不变."""
    paras, cur = [], []
    for line in text.split("\n"):
        if not line.strip():
            if cur:
                paras.append("\n".join(cur))
                cur = []
            continue
        if cur and DAY_ANCHOR_RE.match(line):
            paras.append("\n".join(cur))
            cur = []
        cur.append(line)
    if cur:
        paras.append("\n".join(cur))
    return paras


DAY_ANCHOR_RE = re.compile(r"^[\W_]*20\d\d-\d\d-\d\d")
IDX_RE = re.compile(r"^\s*[-*•]?\s*(★)?\s*(20\d\d-\d\d-\d\d)(?:\s+(\d{1,2}:\d[\dx]))?\s*[·・|｜]\s*(.+?)\s*[·・|｜]\s*卷\s*(\d+)\s*第\s*(\d+)\s*段\s*[。.]?"
                    r"(?:\s*[·・]\s*(?:archive/)?vol_\d{4}\.md)?\s*$")
IDX_NOPTR_RE = re.compile(r"^\s*[-*•]?\s*(★)?\s*(20\d\d-\d\d-\d\d)(?:\s+(\d{1,2}:\d[\dx]))?\s*[·・|｜]\s*(.+?)\s*$")
PTR_RE = re.compile(r"卷(\d+)第(\d+)段\s*[。.]?(?:\s*[·・]\s*(?:archive/)?vol_\d{4}\.md)?\s*$")
TRIVIAL_PARA_RE = re.compile(r"^\s*(?:[-*_=─—]{3,}|#{1,6}\s*\S{0,20}|\*\*[^*\n]{0,20}\*\*|[^\n，。；：,.;:]{0,12})\s*$")


def trivial_para(p):
    """分隔线、小标题那种段: 段号照算(不能动, 目录行指的就是它), 但不要求目录写到它."""
    return bool(TRIVIAL_PARA_RE.match(p.strip()))


def date_forms(date):
    y, mo, dd = date.split("-")
    return {date, f"{mo}-{dd}", f"{int(mo)}-{int(dd)}", f"{int(mo)}月{int(dd)}日", f"{mo}{dd}"}


def para_anchor_date(p):
    m = re.search(r"(20\d\d-\d\d-\d\d)", p[:40])
    return m.group(1) if m else None


MD_ANCHOR_RE = re.compile(r"^[\s*#]*(\d{1,2})-(\d{1,2})(?:夜|日)")


def para_days(paras):
    """每段的"当天": 段开头写了日子就用它(年-月-日; 老式卷那种"**11-15夜"只写月日的小标题也认), 没写就沿用上一段的
    (按天写的回忆, 一天常分好几段; 地标重挑时几行教训因为那一段开头没写日子被核掉, 改成往下带)."""
    out, last = [], None
    for p in paras:
        d = para_anchor_date(p)
        if not d:
            m = MD_ANCHOR_RE.match(p)
            d = f"{int(m.group(1)):02d}-{int(m.group(2)):02d}" if m else None
        last = d or last
        out.append(last)
    return out


def near_day(anchor, date, days=1):
    """段的当天(年-月-日 或 月-日)跟目录行写的日子差不过 days 天."""
    if not anchor:
        return False
    try:
        a = anchor if len(anchor) > 5 else date[:4] + "-" + anchor
        return abs((datetime.date.fromisoformat(a) - datetime.date.fromisoformat(date)).days) <= days
    except ValueError:
        return False


IDX_MAX_LINES = 12                 # 一卷目录最多几行
IDX_MAX_CHARS = 40                 # 目录一行的话最多几个字(不含程序加的日期/段号/路径)
IDX_SEG_CLIP = 700                 # 给写手看的每段最多留多少字
IDX_LINE_RE = re.compile(r"^\s*[-*•]?\s*(?:20\d\d-\d\d-\d\d\s*[·・|｜]\s*)?段\s*(\d+)(?:\s*[-–—~～到至]\s*(\d+))?\s*[·・|｜:：]\s*(.+?)\s*$")

IDX_PROMPT = (
    "下面是你自己写的一卷回忆（卷 {vol}，{span}）的叙述部分，已经按段编了号（〔段N〕）。"
    "这一卷要归档了，眼前只留一份目录，以后想起这一卷里的事，靠它找到该翻哪几段。请你自己给它写目录。\n"
    "规矩：\n"
    "1. 一行一件事。同一件事分在连着的好几段里（一个活干了一晚上、好几步），并成一行，用段号范围标出，如“段12-17”；"
    "干活的小步骤不单列一行，归进它所属的那件事。\n"
    "2. 每行的话不超过 {mc} 个字：写这件事是什么、结果怎样，用你自己的口吻，别照抄段首。\n"
    "3. 一共不超过 {ml} 行。\n"
    "4. 行按段号从小到大排，范围不重叠；有内容的段一段不漏，每一段都得被某一行管到。"
    "标着“（只有推测）”的段和只有小标题的段可以不管，夹在范围里也行。\n"
    "5. 只写段里写明了的事，不加段里没有的话，不用引号引对方的原话。\n"
    "格式，每行：\n段12-17 · 一句话\n只有一段的写“段5 · 一句话”。只输出这几行，不要别的字，不要解释。\n\n"
    "〔卷 {vol} 分段〕\n{segs}")


def _ranges(ns):
    out = []
    for n in sorted(ns):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return "、".join(f"{a}" if a == b else f"{a}-{b}" for a, b in out)


def check_idx(text, segs):
    """核写手出的目录: 每行"段12-17 · 一句话", 段号真有、范围不重叠不倒排、话 ≤IDX_MAX_CHARS 字、无禁词、行数 ≤IDX_MAX_LINES、
    有内容的段一段不漏; 范围里全是小标题/只有推测的行整行不出. 返回 (行[(起, 止, 话)], 没过的原因[])."""
    reasons, rows = [], []
    n = len(segs)
    for no, l in enumerate([l for l in text.split("\n") if l.strip()], 1):
        m = IDX_LINE_RE.match(l)
        if not m:
            reasons.append(f"第 {no} 行格式不对「{l.strip()[:30]}」(每行要写成“段12-17 · 一句话”)")
            continue
        a = int(m.group(1))
        b = int(m.group(2) or a)
        t = " ".join(m.group(3).split())
        if not 1 <= a <= b <= n:
            reasons.append(f"「{l.strip()[:30]}」写的段号不对(这一卷只有第 1 到 {n} 段, 起要不大于止)")
            continue
        if len(t) > IDX_MAX_CHARS:
            reasons.append(f"「{t[:20]}…」写了 {len(t)} 字, 超了 {IDX_MAX_CHARS} 字")
            continue
        if any(w in t for w in BANNED):
            reasons.append(f"段{a}-{b} 那行有禁词")
            continue
        if all(trivial_para(segs[i - 1]) for i in range(a, b + 1)):
            continue
        rows.append((a, b, t))
    for (a0, b0, _), (a1, b1, _) in zip(rows, rows[1:]):
        if a1 <= b0:
            reasons.append(f"段{a0}-{b0} 和 段{a1}-{b1} 重叠或排倒了(按段号从小到大排, 范围不重叠)")
    cov = {i for a, b, _ in rows for i in range(a, b + 1)}
    miss = [i for i, p in enumerate(segs, 1) if not trivial_para(p) and i not in cov]
    if miss and not reasons:
        reasons.append(f"这几段没有哪一行管到: 段{_ranges(miss)}(有内容的段一段不能漏)")
    if len(rows) > IDX_MAX_LINES:
        reasons.append(f"写了 {len(rows)} 行, 超了 {IDX_MAX_LINES} 行(同一件事的连着几段并成一行)")
    return rows, reasons


def render_idx(rows, segs, vol):
    """通过核的行 → 目录文件. 日子 = 这行范围里第一个带年月日的段, 没有就沿用上面最近的; 行尾照旧: 卷V第起段 · 原卷路径
    (verify 和地标认这个尾巴; 一行管几段的, 话后面括号写段号范围)."""
    ptr = arch_ptr(vol)
    days, last = [], None
    for p in segs:
        last = para_anchor_date(p) or last
        days.append(last)
    out = []
    for a, b, t in rows:
        own = next((para_anchor_date(segs[i - 1]) for i in range(a, b + 1) if para_anchor_date(segs[i - 1])), None)
        out.append(f"- {own or days[a - 1] or '日子见原卷'} · {t}{f'（段{a}-{b}）' if b > a else ''} · 卷{vol}第{a}段 · {ptr}")
    return "\n".join(out) + ("\n" if out else "")


def mech_idx(segs, vol):
    """保底: 程序按段取开头, 不调模型(推测段、小标题段不进)."""
    ptr = arch_ptr(vol)
    lines = []
    for i, para in enumerate(segs, 1):
        if trivial_para(para):
            continue
        flat = " ".join(para.split())
        lines.append(f"- {para_anchor_date(para) or '日子见原卷'} · {flat[:40]}{'…' if len(flat) > 40 else ''} · 卷{vol}第{i}段 · {ptr}")
    return "\n".join(lines) + ("\n" if lines else "")


def idx_user_prompt(span, vol, segs):
    clip = lambda p: p if len(p) <= IDX_SEG_CLIP else p[:IDX_SEG_CLIP] + "…"
    body = "\n".join(f"〔段{i}〕{clip(p)}" for i, p in enumerate(segs, 1))
    return IDX_PROMPT.format(vol=vol, span=span, mc=IDX_MAX_CHARS, ml=IDX_MAX_LINES, segs=body)


THINK_BLOCK_RE = re.compile(r"<(thinking(?:_mode)?)\b[^>]*>.*?</\1>", re.S | re.I)
THINK_TAG_RE = re.compile(r"</?thinking(?:_mode)?\b[^>]*>", re.I)


def strip_idx_thinking(text):
    """0.2.43: 目录回话里混进 <thinking>/<thinking_mode> 这类标签时先剥掉再核. 成对的整块去掉;
    只有半个标签的, 说明前后是想事情的话, 只留合格式的目录行."""
    if not THINK_TAG_RE.search(text):
        return text
    text = THINK_BLOCK_RE.sub("", text)
    if THINK_TAG_RE.search(text):
        text = "\n".join(l for l in THINK_TAG_RE.sub("\n", text).split("\n") if IDX_LINE_RE.match(l))
    return text.strip()


def retry_reasons(reasons):
    """重写那张纸条里只说哪一行、错在哪, 不带上一回写的任何原文(带着想事情的标签贴回去, 会被安全闸当成套内部推理一路拦)."""
    return [re.sub(r"「[^」]*」", "", r) for r in reasons[:12]]


def make_idx(runner, segs, vol, span, *, fix_rounds, log=lambda m: None):
    """让写手出这一卷的目录, 程序核; 核不过照原因让他重写(最多 fix_rounds 回), 还不行/调不通就退回程序生成的目录(保底, 不拦呼吸).
    runner(tag, user) -> {"ok","text","error"}. 返回 {"idx","n_lines","by","attempts","reasons"}."""
    if all(trivial_para(p) for p in segs):
        return {"idx": "", "n_lines": 0, "by": "none", "attempts": 0, "reasons": []}
    user0, reasons, last = idx_user_prompt(span, vol, segs), [], ""
    user = user0
    for k in range(fix_rounds + 1):
        rec = runner(f"idx_v{vol}_r{k + 1}", user)
        if not rec.get("ok"):
            reasons = [f"调他没成({rec.get('error')})"]
            log(f"卷 {vol} 目录第 {k + 1} 回没成: {reasons[0]}")
            continue
        last = strip_idx_thinking(rec["text"]).strip().strip("`").strip()
        rows, reasons = check_idx(last, segs)
        if not reasons:
            idx = render_idx(rows, segs, vol)
            return {"idx": idx, "n_lines": len(rows), "by": "model", "attempts": k + 1, "reasons": []}
        log(f"卷 {vol} 目录第 {k + 1} 回核没过: {'；'.join(reasons)[:300]}")
        user = (user0 + "\n\n〔你上一回写的目录没收，原因〕\n" + "\n".join(retry_reasons(reasons))
                + "\n这一回照规矩重写整份目录，只输出目录行。")
    idx = mech_idx(segs, vol)
    log(f"卷 {vol} 目录他写了 {fix_rounds + 1} 回都没核过, 退回程序生成的目录(没拦呼吸)")
    return {"idx": idx, "n_lines": idx.count("\n"), "by": "mech", "attempts": fix_rounds + 1, "reasons": reasons}


def check_idx_lines(text, paras_by_vol, her, want_vol=None):
    """目录行程序核: 格式对、卷号段号真有那一段、写的时刻(或日子)在那一段里找得到; 带对方原话的, 原话要一字不差,
    对不上的去掉引号改成"大意". 返回 (留下的行, 扔掉的行和原因)."""
    keep, drop = [], []
    days = {v: para_days(ps) for v, ps in paras_by_vol.items()}
    for raw in [l for l in text.split("\n") if l.strip()]:
        m = IDX_RE.match(raw)
        if m:
            star, date, hm, mid, v, p = m.group(1), m.group(2), m.group(3), m.group(4), int(m.group(5)), int(m.group(6))
        else:
            # 模型漏写了"卷N第M段"(实测碰到过一整份都漏): 行里写的时刻只在一段里出现, 就认那一段; 认不出才扔
            m2 = IDX_NOPTR_RE.match(raw)
            hits = []
            if m2 and m2.group(3) and "x" not in m2.group(3):
                hits = [(v0, i) for v0, ps in paras_by_vol.items() if want_vol is None or v0 == want_vol
                        for i, para in enumerate(ps, 1) if m2.group(3) in para]
            if len(hits) != 1:
                drop.append((raw, "格式不对" if not m2 else "没写卷号段号, 也认不出是哪一段"))
                continue
            star, date, hm, mid = m2.group(1), m2.group(2), m2.group(3), m2.group(4)
            v, p = hits[0]
        if want_vol is not None and v != want_vol:
            drop.append((raw, f"卷号写成了 {v}"))
            continue
        paras = paras_by_vol.get(v)
        if not paras or not 1 <= p <= len(paras):
            drop.append((raw, f"卷{v}没有第{p}段"))
            continue
        para = paras[p - 1]
        near = near_day(days[v][p - 1], date)
        if not ((hm and hm in para) or any(f in para for f in date_forms(date)) or near):
            drop.append((raw, f"时刻/日子在卷{v}第{p}段里找不到"))
            continue
        def fix(mq):
            q = next(g for g in mq.groups() if g is not None)
            return mq.group(0) if her.find(q, hers_only=True) else "（大意）" + q
        mid = QUOTE_RE.sub(fix, mid)
        keep.append((v, p, f"- {'★' if star else ''}{date}{' ' + hm if hm else ''} · {mid} · 卷{v}第{p}段"))
    return keep, drop


LM_HER_RE = re.compile(r"\s*[·・]?\s*对方[：:]\s*(?:（大意）)?(?:「[^「」\n]*」|“[^“”\n]*”|『[^『』\n]*』|\"[^\"\n]*\")")


def check_landmark_lines(text, paras_by_vol, her):
    """地标行程序核: 先按目录行的规矩核(卷号段号、时刻在段里、引语逐字); 再要求带〔甜〕或〔教训〕;
    教训行不复写对方难受时的原话(照摘要词第 5 条): 见到"对方：「……」"那段就去掉, 去掉后还有引号的整行不收."""
    pre, drop = [], []
    for raw in [l for l in text.split("\n") if l.strip()]:
        if LM_TAGS[1] in raw:
            cut = LM_HER_RE.sub("", raw)
            if QUOTE_RE.search(cut):
                drop.append((raw, "教训行带了引语(不复写对方难受时的原话)"))
                continue
            raw = cut
        elif LM_TAGS[0] not in raw:
            drop.append((raw, "没标〔甜〕或〔教训〕"))
            continue
        pre.append(raw)
    keep, d2 = check_idx_lines("\n".join(pre), paras_by_vol, her)
    return [l.replace("- ★", "- ", 1) for _, _, l in keep], drop + d2


def arch_ptr(vol):
    """目录行的来源指针: 卷号段号之后再带归档原卷路径(相对卷册目录), 删除级联顺着它追进归档."""
    return f"archive/vol_{vol:04d}.md"


COL_HEAD_RE = [re.compile(r"^[^\n]{0,12}" + re.escape(n[0]) + r"[^\n]{0,6}" + re.escape(n[1:])) for n in COLS]
ITEM_START_RE = re.compile(r"^(?:\*\*)?(?:\d{1,3}[.、．)）]|[-*•])\s*\S")


def keep_col_index(lines):
    """留在眼前的那份(keep.md)里, 各栏栏目名那一行在第几行; 没有就 None."""
    return [next((i for i, l in enumerate(lines) if rx.match(l)), None) for rx in COL_HEAD_RE]


def split_items(sec_lines):
    """②栏的行 → 一件一件: 顶格带编号或项目符号的一行起一件, 下面缩进的、不另起编号的续行跟着它. 行原样不动."""
    items, cur = [], None
    for l in sec_lines:
        if not l.strip():
            continue
        if cur is None or ITEM_START_RE.match(l):
            cur = [l]
            items.append(cur)
        else:
            cur.append(l)
    return items


def keep_verbatim_bad(keep, body):
    """留在眼前的那份逐行跟原卷核(不许手抄走样): 除了栏目名那一行、"本卷无"、程序加的〔归档注〕行,
    每一行都得是原卷正文里原样的一行. 返回对不上的行."""
    have = set(body.split("\n"))
    bad = []
    for l in keep.split("\n"):
        if (not l.strip() or l.startswith(ARCH_NOTE) or l.strip() == "本卷无"
                or any(rx.match(l) for rx in COL_HEAD_RE)):
            continue
        if l not in have:
            bad.append(l)
    return bad


def slim_keep(keep, done, vol):
    """更老的归档卷(丙): ①④⑤原样不动, ②栏只留没办完的那几件(原行照搬). done = 办完的那几件的编号(从 1 起)."""
    lines = keep.rstrip("\n").split("\n")
    ci = keep_col_index(lines)
    i2, i4 = ci[1], ci[3]
    if i2 is None or i4 is None or i4 < i2:
        raise Stop(f"卷 {vol} 留在眼前的那份找不到②栏或④栏")
    items = split_items(lines[i2 + 1:i4])
    left = [it for k, it in enumerate(items, 1) if k not in done]
    gone = [k for k in range(1, len(items) + 1) if k in done]
    note = f"{ARCH_NOTE}只留没办完的 {len(left)} 件，原行照搬；办完的第 {'、'.join(map(str, gone))} 件在原卷②栏。"
    out = lines[:i2 + 1] + [note] + [l for it in left for l in it] + [""] + lines[i4:]
    return "\n".join(out) + "\n", items, gone


def numbered(paras, vol):
    return "\n\n".join(f"〔卷{vol}第{i}段〕{p}" for i, p in enumerate(paras, 1))


def narrative_of(e, body):
    """归档编目录用的那部分: 五栏卷取③栏(不含栏目名那一行); 老式卷/三栏卷取全文."""
    if e.get("format") == "five_columns" and cols_ok(body):
        return col_section(body, 2)
    return body


# ───────────────────────── 完善: 更正册、取代标记、③来源标签、最近一句、归档前核② ─────────────────────────
CJK_Q_RE = re.compile(r"「([^「」\n]{1,600})」")
ANCHOR_MIN = 4                   # [原话][见到]的「」锚点至少这么多字才算数(一个"好"字不算锚)
CJK_RUN_RE = re.compile(r"[一-鿿]+")
WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.\-]{2,}|\d{3,}")


def load_jsonl(path):
    try:
        with open(path, encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]
    except OSError:
        return []


def dump_jsonl(rows):
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def corr_kind(c):
    return c.get("kind") or CORR_KIND_QUOTE


def _origin_where(c):
    return (c.get("original_ts") or "时刻见原话") + (f"，会话第 {c['session_line']} 行" if c.get("session_line") else "")


def corr_counted_only(c):
    """来源标降档里"原写[见到]"的: 多是我自己动手做的真事, 没有对方的话可对, 只数个数、明细留在 corrections.jsonl 不放进①栏."""
    return corr_kind(c) == CORR_KIND_DEMOTE and c.get("tag_from") == "[见到]"


def corr_count_line(n):
    return f"另有 {n} 行[见到]因没带「」锚点（或锚点对不上原话）被降成[推测]，明细在 corrections.jsonl"


def corr_line(c):
    """更正册里的一条 → 新卷①栏开头那一节里的一行. 程序拼, 字段原样放, 不经模型."""
    k = corr_kind(c)
    if k != CORR_KIND_QUOTE:
        s = f"- 卷{c['vol']}第{c['line']}行 ③栏来源标原写{c['tag_from']}"
        if k == CORR_KIND_DEMOTE:
            s += f"，程序核了往下降成{c['tag_to']}：{c['why']}"
        else:
            s += f"，其实{'对方有原话' if c['tag_to'] == '[原话]' else '原话里看得到'}（程序核回{c['tag_to']}，这一行的标没改）：{c['why']}"
        s += f"；那一行开头是：{c['written']}"
        if c.get("original"):
            if c.get("original_is_mine"):
                s += f"；这句在我的话里（{_origin_where(c)}）：{c['original']}"
            else:
                s += f"；对方的原话（{_origin_where(c)}）「{c['original']}」"
        else:
            s += "；" + (c.get("origin_note") or "原话在这一段会话里查不到")
        return s + f" ｜ 核出时刻 {c['found_at']}"
    s = f"- 卷{c['vol']}第{c['line']}行 引号里写的是：{c['written']} ｜ {c['type']}"
    if c.get("original"):
        where = _origin_where(c)
        if c.get("original_is_mine"):   # 是我的话: 不放进「」(「」只给对方的原话), 也不叫"对方的原话"
            s += f"；那是我说的话（{where}）：{c['original']}"
        else:
            s += f"；对方的原话（{where}）「{c['original']}」"
    if c.get("note"):
        s += f"；{c['note']}"
    return s + f" ｜ 核出时刻 {c['found_at']}"


def corrections_block(cs):
    """引号那类一小段 + 来源标那类另一小段, 两段各有各的头和尾, 不混. 来源标那段只逐条放"带对方原话被降"的(原写[原话]被降、其实有原话),
    原写[见到]被降的只放一行计数."""
    qs = [c for c in cs if corr_kind(c) == CORR_KIND_QUOTE]
    ts = [c for c in cs if corr_kind(c) != CORR_KIND_QUOTE and not corr_counted_only(c)]
    nc = sum(1 for c in cs if corr_counted_only(c))
    parts = []
    if qs:
        parts.append("\n".join([CORR_HEAD] + [corr_line(c) for c in qs] + [CORR_END]))
    if ts:
        parts.append("\n".join([CORR_HEAD_TAG] + [corr_line(c) for c in ts] + ([corr_count_line(nc)] if nc else []) + [CORR_END]))
    elif nc:
        parts.append(CORR_HEAD_COUNT + corr_count_line(nc) + CORR_END)
    return "\n".join(parts)


def insert_corrections(body, block):
    """把"核出来的更正"那一节原样放在①栏栏目名那一行的下面."""
    ps = col_positions(body)
    if ps[0] is None:
        raise Stop("新卷找不到①栏, 更正放不进去")
    nl = body.find("\n", ps[0])
    nl = len(body) if nl < 0 else nl
    return body[:nl] + "\n" + block + "\n" + body[nl:].lstrip("\n") if nl < len(body) else body + "\n" + block


def strip_corr(lines):
    """栏里的行去掉程序放的"核出来的更正"那一节(它不是这一卷自己的条目)."""
    out, skip = [], False
    for l in lines:
        if l.startswith(CORR_HEAD[:8]):
            skip = not l.rstrip().endswith(CORR_END)
            continue
        if skip:
            skip = not l.startswith(CORR_END)
            continue
        out.append(l)
    return out


def col_items(body, i):
    """第 i 栏一件一件(去掉更正节、"本卷无")."""
    sec = col_section(body, i)
    if sec is None:
        return []
    items = split_items(strip_corr(sec.split("\n")))
    return [it for it in items if it[0].strip() != "本卷无"]


def numbered_items(vols):
    """已有各卷①⑤条目编号: #卷号.栏.序(栏只有 1 和 5; 序按原卷文件里的先后, 卷文件不改所以编号永远不变).
    vols = [(卷号, 正文)]. 返回 {编号: {"vol","col","line"(那一件的头一行原样),"text"}}."""
    out = {}
    for vol, body in vols:
        if not cols_ok(body):
            continue
        for col in (0, 4):
            for k, it in enumerate(col_items(body, col), 1):
                out[f"{vol}.{col + 1}.{k}"] = {"vol": vol, "col": col + 1, "line": it[0], "text": "\n".join(it)}
    return out


def mark_key(line):
    return re.sub(r"[「」『』“”\"\s]", "", line)


def split_extras(body):
    """模型写的稿子里, 把程序要单独处理的两样先取出来, 剩下的才去过五栏那套核对:
    ①⑤行尾的〔沿用/取代 #编号…〕标记(按去掉标记后的那一行记着), 最后那行〔最近我们怎么样〕."""
    marks, recent = {}, None
    ms = RECENT_RE.findall(body)
    if ms:
        recent = ms[-1].strip()
        body = RECENT_RE.sub("", body).rstrip()
    out = []
    for line in body.split("\n"):
        found = list(MARK_RE.finditer(line))
        if found:
            m = found[-1]
            line = MARK_RE.sub("", line).rstrip()
            marks[mark_key(line)] = (m.group(1), m.group(2), m.group(3))
        out.append(line)
    return "\n".join(out), {"marks": marks, "recent": recent}


def attach_marks(body, marks, olds, corpus, new_vol):
    """核过的标记挂回①⑤那一行的行尾. 沿用: 编号得真有; 取代: 编号真有 + 证据逐字在对方这段原话里. 不过就不挂(按新增记).
    返回 (正文, {"sup": [被取代的记录], "same": 沿用几条, "dropped": [(行, 原因)]})."""
    rep = {"sup": [], "same": 0, "dropped": []}
    ps = col_positions(body)
    if not marks or not all(p is not None for p in ps):
        return body, rep
    ends = ps[1:] + [len(body)]
    spans = [(ps[0], ends[0]), (ps[4], ends[4])]
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    out, pos = [], 0
    for line in body.split("\n"):
        start, pos = pos, pos + len(line) + 1
        mk = marks.get(mark_key(line)) if any(a <= start < b for a, b in spans) and line.strip() else None
        if mk:
            kind, oid, ev = mk
            old = olds.get(oid)
            if not old:
                rep["dropped"].append((line, f"{kind} #{oid}: 没有这个编号"))
            elif kind == "沿用":
                rep["same"] += 1
                line += f"〔沿用 #{oid}〕"
            elif not ev:
                rep["dropped"].append((line, f"取代 #{oid}: 没带证据"))
            else:
                hits = corpus.find(ev, hers_only=True)
                if not hits or len(quote_core(ev)) < ANCHOR_MIN:
                    rep["dropped"].append((line, f"取代 #{oid}: 证据「{ev[:30]}」在对方这段原话里找不到一字不差的一处"))
                else:
                    ts = next((h.strftime("%Y-%m-%d %H:%M") for h, _ in hits if h), None)
                    rep["sup"].append({"old_vol": old["vol"], "old_id": oid, "old_line": old["line"], "by_vol": new_vol,
                                       "by_line": line, "evidence": ev, "evidence_ts": ts, "time": now})
                    line += f"〔取代 #{oid}｜证据「{ev}」〕"
        out.append(line)
    return "\n".join(out), rep


def apply_superseded(text, sups):
    """回忆块里: 被取代的旧条(那一件的头一行)后面挂一个指针. 只改接回去的那份字, 卷文件一字不改."""
    by = {}
    for s in sups:
        by[s["old_line"]] = s["by_vol"]
    if not by:
        return text
    return "\n".join(l + SUP_NOTE.format(n=by[l]) if l in by else l for l in text.split("\n"))


def _anchor_line(line):
    return bool(DAY_ANCHOR_RE.match(line) or MD_ANCHOR_RE.match(line) or trivial_para(line) or line.strip() == "本卷无")


def untagged_lines(sec3):
    """③栏里没标来源的行(年月日锚、小标题、缩进的续行不算)."""
    bad, prev_tagged = [], False
    for line in (sec3 or "").split("\n"):
        if not line.strip():
            continue
        if TAG_RE.match(line):
            prev_tagged = True
        elif line[:1] in " \t" and prev_tagged:
            continue
        elif _anchor_line(line):
            prev_tagged = False
        else:
            bad.append(line)
            prev_tagged = False
    return bad


def normalize_tags(body, corpus, detail=None):
    """③栏每行的来源标记程序核一遍(在去假引号之后做): [原话]要有一处「」逐字在对方的话里; [见到]要有一处「」逐字在原话里
    (对方的、我的、送进来的都算); 不够格的往下降: [原话]→[见到]→[推测]. 返回 (正文, 各类行数和降了几行).
    detail 给了一个 list: 往下降的行, 和标了[推测]却带着一个逐字对得上原话的「」锚点的行(其实有原话), 各记一条明细(记更正册用)."""
    ps = col_positions(body)
    cnt = {"原话": 0, "见到": 0, "推测": 0, "降级": 0}
    if not all(p is not None for p in ps):
        return body, cnt
    head, sec, tail = body[:ps[2]], body[ps[2]:ps[3]], body[ps[3]:]
    out = []
    for line in sec.split("\n"):
        m = TAG_RE.match(line)
        if m:
            allq = CJK_Q_RE.findall(line)
            qs = [q for q in allq if len(quote_core(q)) >= ANCHOR_MIN]
            seen = any(corpus.find(q) for q in qs)
            hers = any(corpus.find(q, hers_only=True) for q in qs)
            want = m.group(2)
            got = ("[原话]" if want == "[原话]" and hers else "[见到]" if want != "[推测]" and seen else "[推测]")
            if got != want:
                cnt["降级"] += 1
                line = m.group(1) + got + " " + line[m.end():]
                if detail is not None:
                    detail.append({"kind": CORR_KIND_DEMOTE, "from": want, "to": got, "line": line, "qs": qs, "allq": allq})
            elif detail is not None and want == "[推测]" and (hers or seen):
                detail.append({"kind": CORR_KIND_RECOVER, "from": want, "to": "[原话]" if hers else "[见到]", "line": line,
                               "qs": qs, "allq": allq})
            cnt[got[1:-1]] += 1
        out.append(line)
    return head + "\n".join(out) + tail, cnt


def origin_index(sess, uu):
    """降档记更正册用: 这一段原话里每一条的 (会话第几行, 时刻, 谁说的 her/mine/other, 规整后的正文). 只在真有降档时才建."""
    out = []
    for u in uu:
        r = sess.recs[u]
        if r["type"] not in ("user", "assistant", "attachment"):
            continue
        d = sess.record(u)
        line = r["idx"] + 1
        if r["type"] == "attachment":
            q = queued_text(d)
            if not q:
                continue
            hs = her_said(d)
            out.append((line, hs[1] if hs else nz_local(d.get("timestamp")), "her" if hs else "other", norm(hs[2] if hs else q)))
            continue
        if d.get("isMeta") or d.get("isCompactSummary"):
            continue
        m = d.get("message") or {}
        c = m.get("content")
        ts = nz_local(d.get("timestamp"))
        if r["type"] == "assistant":
            if str(m.get("model") or "").startswith("<"):
                continue
            blocks = c if isinstance(c, list) else ([{"type": "text", "text": c}] if isinstance(c, str) else [])
            for b in blocks:
                if isinstance(b, dict) and b.get("type") == "text" and (b.get("text") or "").strip():
                    out.append((line, ts, "mine", norm(b["text"].strip())))
            continue
        if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            hs = her_said(d) if r.get("tools") else None
            if hs:
                out.append((line, hs[1], "her", norm(hs[2])))
            continue
        t = unwrap(_text_of(d).strip())
        if not t:
            continue
        hs = her_said(d)
        out.append((line, hs[1] if hs else ts, "her" if hs else "other", norm(hs[2] if hs else t)))
    return out


def find_origin(index, q, hers_only=False):
    """这句引号在原话里头一处在哪: 先找对方说的, 找不到(且不限对方)再找我说的、送进窗里的. 返回 (会话行, 时刻, 谁, 一字不差的那一段) 或 None."""
    nq = quote_core(q)
    if len(nq) < 2:
        return None
    for who in (("her",) if hers_only else ("her", "mine", "other")):
        for line, ts, w, text in index:
            if w == who and nq in text:
                return line, ts, w, nq
    return None


WHO_NAME = {"mine": "我的话", "other": "送进窗里的消息"}


def tag_correction_rows(detail, index_fn, vol_lines, vol, found_at):
    """把 normalize_tags 记下的明细变成更正册的行. vol_lines: 新卷文件全文按行切开(用来数这一行在卷里第几行);
    index_fn(): 建原话索引(懒建, 没降档就不建)."""
    rows, used, idx = [], set(), None
    for d in detail:
        at = next((i for i, l in enumerate(vol_lines) if l == d["line"] and i not in used), None)
        if at is None:
            continue
        used.add(at)
        if idx is None:
            idx = index_fn()
        tm = TAG_RE.match(d["line"])
        full = " ".join(d["line"][tm.end():].split()) if tm else d["line"]
        written = full[:60].rstrip("。") + ("…" if len(full) > 60 else "")
        row = {"vol": vol, "line": at + 1, "kind": d["kind"], "tag_from": d["from"], "tag_to": d["to"], "written": written,
               "type": "来源标往下降了" if d["kind"] == CORR_KIND_DEMOTE else "标了推测其实有原话",
               "original": None, "original_ts": None, "session_line": None, "original_is_mine": False,
               "note": None, "found_at": found_at, "used_in_vol": None}
        if not d["qs"]:
            row["origin_note"] = "这一行没带够字数的引号，没法去对原话"
        if d["kind"] == CORR_KIND_RECOVER:
            q = next((q for q in d["qs"] if find_origin(idx, q, hers_only=d["to"] == "[原话]")), None)
            hit = find_origin(idx, q, hers_only=d["to"] == "[原话]") if q else None
            if not hit:
                continue
            row["why"] = f"这一行带的「{quote_core(q)[:30]}」在这段原话里一字不差对得上"
        elif d["from"] == "[原话]" and d["to"] == "[见到]":
            q = next((q for q in d["qs"] if find_origin(idx, q)), None)
            hit = find_origin(idx, q) if q else None
            row["why"] = (f"「{quote_core(q)[:30]}」在对方说的话里找不到一字不差的一处，只在{WHO_NAME.get(hit[2], '别处')}里有") if hit \
                else "这一行的「」锚点找不到来源"
        else:
            hit = None
            if not d["qs"]:
                row["why"] = f"这一行没带够 {ANCHOR_MIN} 字的「」锚点" + ("（有「」但太短）" if d["allq"] else "（一个「」都没有）")
            else:
                row["why"] = "「" + "」「".join(quote_core(q)[:30] for q in d["qs"][:3]) + "」在这段原话里（对方的、我的、送进窗里的）都找不到一字不差的一处"
        if hit:
            row.update(original=hit[3], original_ts=hit[1], session_line=hit[0], original_is_mine=hit[2] != "her")
        rows.append(row)
    return rows


def drop_guess(text):
    """去掉标了[推测]的行(连它下面缩进的续行): 它们不进归档目录、不进地标、不进"想起来"的索引."""
    out, skip = [], False
    for line in text.split("\n"):
        m = TAG_RE.match(line)
        if m:
            skip = m.group(2) == "[推测]"
        elif skip and line[:1] in " \t" and line.strip():
            continue
        else:
            skip = False
        if not skip:
            out.append(line)
    return "\n".join(out)


GUESS_ONLY = "（只有推测）"          # 一段里全是[推测]: 段号照留(不能动), 换成这个占位, 目录不写它


def fact_paragraphs(narr):
    """编目录、挑地标用的段: 段号照原卷算, 段里[推测]的行拿掉."""
    return [drop_guess(p).strip() or GUESS_ONLY for p in paragraphs(narr)]


def check_recent(s):
    """"最近我们怎么样"那一句: 一行、不超长、没禁词、不带引号、不碰红线称呼规矩待办. 返回 (收下的那句或 None, 原因)."""
    s = " ".join((s or "").split())
    if not s:
        return None, "没写"
    if len(s) > RECENT_MAX:
        return None, f"写了 {len(s)} 字, 超了 {RECENT_MAX} 字"
    for w in BANNED:
        if w in s:
            return None, "有禁词"
    m = RECENT_BAN_RE.search(s)
    if m:
        return None, f"带了「{m.group(0)}」(这一句不带引号, 不碰红线、称呼、规矩、待办)"
    return s, None


def item_open(text):
    """②栏的一件算不算没办完: 明说办完了、又没有"还没/在等/卡在"之类的, 才算办完; 拿不准算没办完."""
    return not (ITEM_DONE_RE.search(text) and not ITEM_OPEN_RE.search(text))


def todo_keys(text):
    t = re.sub(r"截至.{0,40}?(?:还没办完?|没办完?|还没办)", " ", text)
    ids = TODO_ID_RE.findall(t)
    t = DATELIKE_RE.sub(" ", t)
    grams = {run[i:i + 4] for run in CJK_RUN_RE.findall(t) for i in range(len(run) - 3)}
    return ids, grams | set(WORD_RE.findall(t))


def todo_found(text, book):
    """这一件在待办账上找不找得到: 编号对上算有; 原行照搬在账上算有; 再不然至少 TODO_MIN_HITS 个四字片段/英文数字词对上才算有
    (这一件总共不到这么多片段的, 全对上才算; 一个片段都抽不出的只认原行照搬)."""
    ids, grams = todo_keys(text)
    hit = [i for i in ids if i in book]
    if hit:
        return True, f"编号 {hit[0]}"
    # 0.2.25: 原行整行照搬在账上(漏记那一处就是这么记的)直接算有; 很短的一件凑不出 TODO_MIN_HITS 个片段时, 有几个片段就要对上几个
    # (以前一律要 3 个: 短条目哪怕原样记在账上也永远"找不到", 归档就被它一回一回卡住)
    first = re.sub(r"^[\s\-*•]+", "", (text.split("\n", 1)[0] if text else "")).strip()
    if len(first) >= 6 and first in book:
        return True, "原行照搬在账上"
    n = sum(1 for g in grams if g in book)
    need = min(TODO_MIN_HITS, len(grams))
    return (need > 0 and n >= need), f"片段对上 {n}/{len(grams)}"


# 规矩: 过期的失效的都算都挪, 只是挪一定要有日期. 归档卷眼前那份②里已经办完/作废的, 回忆块里不再摆(原卷一字不改), 拿掉的记进 closed2.jsonl
CLOSED2_NOTE = "（另有 {n} 件已办或作废，见完结本）"
GAP_ENTRY_RE = re.compile(r"^\s*-\s*〔呼吸核出[^〕｜]*｜卷\s*(\d+)\s*第\s*(\d+)\s*行〕(.*)$")
DISPO_OPEN_RE = re.compile(r"还开着|开着|还没|没办|没合|没改|没清|没装|没验|没做|没定|没动|未办|未做|等对方|在等|待对方|候对方|仍开|未定")
DISPO_CLOSE_RE = re.compile(r"已办|办了|已合|已改|已装|已上线|已根治|已问|已回|已清|已收|作废|过时|不用管|(?:^|[，,；;。：:\s])关[。，；\s]*$")
ID_HEAD_RE = re.compile(r"^\s*(?:[-*]|\|)\s*(?:~~)?\**[^\w\s]{0,3}\s*((?:[AB]\d{1,3}|#\d{2,4}))(?![0-9])")
CLOSED2_GRAM_MIN = 9             # 没编号的一件: 完结本里同一条里至少这么多个四字片段、且占这件片段的一半, 才算对上(P11 那套三个片段散在整本里就算有, 拿来判"办完"太松)


GAP_ADVICE_MARK = "↳ 建议处置"   # 0.2.10: 核账兵给每条漏记写的预判(窗醒来只批字); 它不是"处置", 读处置时跳过
GAP_NOTE = ("> 这一节由呼吸程序追加：每次呼吸写好新卷，新卷②里没办完的事跟这本待办和完结本逐条对，对不上的原样记在这里"
            "（卷号、行号、原文一字不改、核出时刻），不拦接回。醒来逐条归位：真漏了就挪进该在的地方；已经办了或作废了，"
            "在那条下面加一行“↳ 处置：……”。")


def add_to_todo_section(book, title, lines):
    """把几行原样追加进待办正本的固定一节(标题里带 title 的那一节): 节在就接在节尾; 不在就新起一节, 放在【附录】前面
    (醒来读到附录为止, 所以要在附录前); 没有附录就放文末. 别处一个字不动."""
    L = book.split("\n")
    h = next((i for i, l in enumerate(L) if l.startswith("#") and title in l), None)
    if h is None:
        a = next((i for i, l in enumerate(L) if APPENDIX_RE.match(l)), None)
        block = ["# " + title, GAP_NOTE, ""] + lines + [""]
        if a is None:
            return book.rstrip("\n") + "\n\n" + "\n".join(block)
        return "\n".join(L[:a] + block + L[a:])
    end = next((i for i in range(h + 1, len(L)) if L[i].startswith("# ")), len(L))
    while end > h + 1 and not L[end - 1].strip():
        end -= 1
    return "\n".join(L[:end] + lines + [""] + L[end:])


def gap_dispositions(book):
    """正本【呼吸核出漏记】那一节: 每条"〔呼吸核出…｜卷 N 第 L 行〕原文"和它下面"↳"行写的处置. 返回 [{vol, line_no, first, dispo}]."""
    out, cur, in_sec = [], None, False
    for l in book.split("\n"):
        if l.startswith("#"):
            in_sec = "呼吸核出漏记" in l
            cur = None
            continue
        if not in_sec:
            continue
        m = GAP_ENTRY_RE.match(l)
        if m:
            cur = {"vol": int(m.group(1)), "line_no": int(m.group(2)), "first": m.group(3).strip(), "dispo": []}
            out.append(cur)
        elif cur is not None and l.lstrip().startswith("↳") and not l.lstrip().startswith(GAP_ADVICE_MARK):
            cur["dispo"].append(l.strip())
    return [dict(g, dispo="\n".join(g["dispo"])) for g in out if g["dispo"]]


def merge_dispositions(side_text, main_book):
    """处置行两处都读(并集): 中间文件(gap_pending.md)和待办正本里"呼吸核出漏记"各节(含附录·已关)。
    同一件(卷号+行号+头一行)在同一处出现两回时后面的算数(先写"还开着"、后来办完挪进已关附录的, 以后一条为准);
    两处都有时中间文件的优先(它新); 没有中间文件/没有正本就只读有的那一处."""
    out, seen = [], set()
    for text in (side_text, main_book):
        last = {}
        for g in gap_dispositions(text or ""):
            last[(g["vol"], g["line_no"], g["first"])] = g
        for k, g in last.items():
            if k not in seen:
                seen.add(k)
                out.append(g)
    return out


def dispo_closed(dispo):
    """处置那几行说的是不是"办完/作废/关": 里面有一句"还开着/没办/在等"之类的就不算(一件里有一步没收尾, 就不算办完); 拿不准算没办完."""
    return bool(DISPO_CLOSE_RE.search(dispo)) and not DISPO_OPEN_RE.search(dispo)


def id_heads(book, stop_at_appendix=False):
    """账本里哪些编号是"条头"(行首 - 🆕B109（ 这种, 不是别条里顺嘴提到): {编号: (行号, 行)}; 同一编号取头一回."""
    out = {}
    for n, l in enumerate(book.split("\n"), 1):
        if stop_at_appendix and APPENDIX_RE.match(l):
            break
        m = ID_HEAD_RE.match(l)
        if m and m.group(1) not in out:
            out[m.group(1)] = (n, l)
    return out


def id_heads_all(book, stop_at_appendix=False):
    """同 id_heads, 但同一编号出现过几回条头就全留: {编号: [(行号, 行), ...]}(撞号时老卷的旧条在前、新条在后, 只取头一回会把新条漏掉)."""
    out = {}
    for n, l in enumerate(book.split("\n"), 1):
        if stop_at_appendix and APPENDIX_RE.match(l):
            break
        m = ID_HEAD_RE.match(l)
        if m:
            out.setdefault(m.group(1), []).append((n, l))
    return out


HEAD_DATE_RE = re.compile(r"(?<![\d\-])(?:(\d{4})-)?(\d{1,2})-(\d{1,2})(?![\d])")


def head_dates(line, ref):
    """完结本条头那一行里写的日期(YYYY-MM-DD 或 MM-DD)都收成 date. 只写月日的按 ref(一个 date, 这件②首次出现的卷的起点)补年:
    取离 ref 最近的那一年(差出半年以上就往前/往后挪一年). 认不出日期返回空表."""
    out = []
    for m in HEAD_DATE_RE.finditer(line):
        try:
            if m.group(1):
                out.append(datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
                continue
            d = datetime.date(ref.year, int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        if (d - ref).days > 183:
            d = d.replace(year=d.year - 1) if not (d.month == 2 and d.day == 29) else d
        elif (ref - d).days > 183:
            d = d.replace(year=d.year + 1) if not (d.month == 2 and d.day == 29) else d
        out.append(d)
    return out


def parse_since(since):
    """卷起点("YYYY-MM-DD" 或 "YYYY-MM-DD HH:MM"、date)→ date; 认不出(含"?")返回 None."""
    if isinstance(since, datetime.datetime):
        return since.date()
    if isinstance(since, datetime.date):
        return since
    try:
        return datetime.date.fromisoformat(str(since)[:10])
    except (TypeError, ValueError):
        return None


def done_head_dated_ok(line, since):
    """完结本这条头的日期(取这一行里最晚的一个)不早于 since(这件②首次出现的卷的起点, 按日比)才算它说的就是这件.
    没写日期/认不出 → False(对不上就不算已办, 宁可多留不错挡)."""
    ref = parse_since(since)
    if ref is None:
        return False
    ds = head_dates(line, ref)
    return bool(ds) and max(ds) >= ref


def done_chunks(done_book):
    """完结本拆成一条一条(行首"- "起一条, 下面缩进/↳ 行跟着), 供没编号的件按片段对."""
    chunks, cur = [], []
    for l in done_book.split("\n"):
        if l.startswith("- ") or l.startswith("#"):
            if cur:
                chunks.append(cur)
            cur = [l] if l.startswith("- ") else []
        elif cur:
            cur.append(l)
    if cur:
        chunks.append(cur)
    return ["\n".join(c) for c in chunks]


def closed2_basis(item_lines, vol, dispos, main_book, done_book, main_heads=None, done_heads=None, chunks=None, since=None, done_heads_all=None):
    """②栏一件有没有凭据说明已经办完/作废. 返回依据一句话; 没有就 None(宁留勿丢).
    先看正本处置行(卷号+头一行逐字对上、处置写的是办完/作废/关); 再看完结本: 这件里每个编号都在完结本里是条头、
    在正本(附录以前)里不是条头、而且完结本那条头上写的日期不早于 since(这件②首次出现的卷的起点)才算
    (编号是会重用的: 老卷里的 B60 办完进了完结本, 后来又有一件新的 B60 开着, 光对编号会把新的错挡掉; 条头没写日期/认不出也不算);
    没编号的看完结本同一条里的片段够不够多."""
    first = item_lines[0].strip()
    for g in dispos:
        if g["vol"] == vol and g["first"] == first:
            return ("正本处置行：" + g["dispo"].replace("\n", " ")) if dispo_closed(g["dispo"]) else None
    text = "\n".join(item_lines)
    ids, grams = todo_keys(text)
    ids = list(dict.fromkeys(ids))
    done_heads_arg = done_heads
    done_heads = done_heads if done_heads is not None else id_heads(done_book)
    main_heads = main_heads if main_heads is not None else id_heads(main_book, stop_at_appendix=True)
    if ids:
        if done_heads_all is None:
            done_heads_all = id_heads_all(done_book) if done_heads_arg is None else {k: [v] for k, v in done_heads.items()}
        if any(i in main_heads for i in ids):
            return None
        pick = []   # 每个编号取完结本里日期对得上的那条头(同一编号有几条头就逐条试, 撞号时新条往往在后面)
        for i in ids:
            hit = next(((n, l) for n, l in done_heads_all.get(i, []) if done_head_dated_ok(l, since)), None)
            if hit is None:
                return None
            pick.append(hit)
        n, l = pick[0]
        return f"完结本第 {n} 行：{l.strip()[:60]}（编号 {'、'.join(ids)} 在完结本是条头、条头日期不早于这件首次出现的卷的起点 {parse_since(since)}、正本里没有）"
    if grams:
        need = max(CLOSED2_GRAM_MIN, (len(grams) + 1) // 2)
        for c in (chunks if chunks is not None else done_chunks(done_book)):
            hit = sum(1 for g in grams if g in c)
            if hit >= need:
                return f"完结本里一条（片段对上 {hit}/{len(grams)}）：{c.split(chr(10))[0].strip()[:60]}"
    return None


def drop_closed2(keep, drop_idx, n_note=None):
    """留在眼前的那份(keep.md)里把②栏第 drop_idx(从 1 起)件的行拿掉, 在②栏末尾加一行说明. 别的行一个字不动. 返回新文本."""
    lines = keep.rstrip("\n").split("\n")
    ci = keep_col_index(lines)
    i2, i4 = ci[1], ci[3]
    if not drop_idx or i2 is None or i4 is None or i4 < i2:
        return keep
    kill, k, cur = set(), 0, None
    for i in range(i2 + 1, i4):
        l = lines[i]
        if not l.strip():
            continue
        if cur is None or ITEM_START_RE.match(l):
            k += 1
            cur = k
        if cur in drop_idx and l.strip() != "本卷无":
            kill.add(i)
    if not kill:
        return keep
    last = max(i for i in range(i2 + 1, i4) if lines[i].strip() and i not in kill) if any(
        lines[i].strip() and i not in kill for i in range(i2 + 1, i4)) else i2
    out = [l for i, l in enumerate(lines) if i not in kill]
    shift = sum(1 for i in kill if i < last)
    out.insert(last - shift + 1, CLOSED2_NOTE.format(n=n_note if n_note is not None else len(drop_idx)))
    return "\n".join(out) + "\n"


def item_sha(it):
    return sha256_text(it[0].strip())[:16]


def eye_col2(keep):
    """更老的归档卷眼前只留的那一截: 留在眼前那份(keep.md)里②栏那一段(栏目名那行 + 没办完的原行)."""
    lines = keep.rstrip("\n").split("\n")
    ci = keep_col_index(lines)
    if ci[1] is None or ci[3] is None or ci[3] < ci[1]:
        return ""
    return "\n".join(l for l in lines[ci[1]:ci[3]] if l.strip())


# ───────────────────────── 窗格 ─────────────────────────
def tmux(*args, check=False):
    return subprocess.run(["tmux", *args], capture_output=True, text=True, timeout=10, check=check)


def _arg(argv, *names):
    for i, a in enumerate(argv):
        if a in names and i + 1 < len(argv):
            return argv[i + 1]
        for n in names:
            if a.startswith(n + "="):
                return a.split("=", 1)[1]
    return None


def _visible(line):
    """去掉 ANSI, 只留真有人打的字: 暗色(SGR 2)的字不算(灰色提示建议); 反色(SGR 7)的那一格是光标, 它要是正叠在暗色字的头一个字上
    (332 起提示建议是 光标格叠头一个字 + 后面暗色, 如 ESC[7m好ESC[0;2m...)也不算. 281 的建议整段暗色、没有这个反色头字, 判断不变."""
    segs, dim, rev, pos = [], False, False, 0
    for m in SGR_RE.finditer(line):
        segs.append([ANSI_RE.sub("", line[pos:m.start()]), dim, rev])
        ps = [p for p in re.split("[;:]", m.group(1)) if p != ""] or ["0"]
        for p in ps:
            if p == "0":
                dim = rev = False
            elif p == "22":
                dim = False
            elif p == "2":
                dim = True
            elif p == "7":
                rev = True
            elif p == "27":
                rev = False
        pos = m.end()
    segs.append([ANSI_RE.sub("", line[pos:]), dim, rev])
    segs = [g for g in segs if g[0]]
    out = []
    for i, (text, d, r) in enumerate(segs):
        if d:
            continue
        if r and len(text) == 1 and not text.isspace() and i + 1 < len(segs) and segs[i + 1][1]:
            continue   # 只认实测过的形态: 光标格只占一个字、紧跟暗色建议; 多字反色或认不准的一律当人打的草稿留着
        out.append(text)
    return "".join(out)


def pane_state(target):
    raw = tmux("capture-pane", "-t", target, "-p", "-e").stdout
    lines = raw.split("\n")
    plain = [ANSI_RE.sub("", l) for l in lines]
    box = None
    for i in range(len(plain) - 1, 0, -1):
        # 输入框 = 上边线 + ❯ 那一行(和续行) + 下边线. 新版 CC(2.1.329 实测)打斜杠命令时会在下边线的下面弹一排命令菜单,
        # 选中的那一项行首也是 ❯、上一行正好是下边线; 它下面再没有边线, 靠这一点认出它不是输入框(实测踩到)
        if "❯" in plain[i] and plain[i - 1].strip().startswith("─") and any(l.strip().startswith("─") for l in plain[i + 1:]):
            box = i
            break
    st = {"box": box is not None, "busy": False, "draft": "", "queued": False, "rows": []}
    if box is None:
        return st
    parts = [_visible(lines[box]).split("❯", 1)[-1]]
    for j in range(box + 1, len(lines)):
        if plain[j].strip().startswith("─"):
            break
        parts.append(_visible(lines[j]))
    st["draft"] = re.sub(r"[\s ​‌‍﻿]", "", "".join(parts))
    st["rows"] = [_squash(x) for x in parts]          # 0.2.10 R1: 框里看得见的每一行(第一行 = ❯ 提示符那一行), 去空白
    above = [l for l in plain[max(0, box - 14):box - 1] if l.strip()]
    st["busy"] = any(BUSY_RE.match(l) for l in above[-6:]) or any("esc to interrupt" in l for l in [x for x in plain if x.strip()][-4:])
    st["queued"] = any("queued message" in l.lower() for l in plain[max(0, box - 14):])
    return st


def draft_is_part_of(draft, text):
    """框里看得见的字(去空白后)是不是这张纸条(去空白后)的一段. 只能当"像不像"的参考:
    0.2.10 R1 起递纸条和撤回都不凭它动手(看不见的前面可能还有人没打完的字), 见 box_shows_whole / clear_draft."""
    return bool(draft) and draft in _squash(text)


def _squash(text):
    return re.sub(r"[\s\u00a0\u200b\u200c\u200d\ufeff]", "", text)


SAY_SAFE_LINES = 3      # 0.2.10 R1: 直接打进框的字最多占这么多行(一行一段, 不带换行); 更长的走文件 + 一句指路话
BOX_MARGIN = 6          # 输入框一行比窗宽少的格数(提示符、边距), 按多扣算


def cells(s):
    """显示宽度: 中日韩全角字算 2 格."""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s)


def box_lines(text, width):
    """这段字打进 width 宽的窗, 输入框里大约占几行(按多算)."""
    w = max(10, int(width or 80) - BOX_MARGIN)
    return sum(max(1, -(-cells(line) // w)) for line in text.split("\n"))


def direct_ok(typed, width):
    """能不能直接打进框: 一行(不带换行)、占的行数在 SAY_SAFE_LINES 以内."""
    return "\n" not in typed and "\r" not in typed and box_lines(typed, width) <= SAY_SAFE_LINES


def _rows_clean(rows):
    """框里看得见的行: 至少一行、不超过 SAY_SAFE_LINES 行、没有一行是空的(空行会把更早的字推出视口)."""
    return bool(rows) and len(rows) <= SAY_SAFE_LINES and all(rows)


def box_shows_whole(rows, typed, width=80):
    """0.2.10 R1: 能不能证明输入框整个就是 typed. 只认这样的屏: ❯ 提示符那一行(pane_state 要求它正上方就是输入框上边线)
    是看得见的第一行、一开头就是 typed 的头几个字; 看得见的行一共不超过 SAY_SAFE_LINES、没有空行、逐行接起来一字不差等于 typed;
    typed 本身是不带换行、占行不超过 SAY_SAFE_LINES 的一句. 框里要是在 typed 前面还有别的字(隔着空行、或滚出了视口), 要么 ❯ 那一行
    不是 typed 的开头, 要么看得见的多出一行/有空行, 都不算. 看不到 ❯ 那一行(框顶)就认不出输入框、没有 rows, 也不算."""
    if not direct_ok(typed, width) or not _rows_clean(rows):
        return False
    want = _squash(typed)
    return "".join(rows) == want and want.startswith(rows[0])


def clear_draft(target, text, width=80, max_rounds=20):
    """把刚打进框里的字撤掉: 只有能证明整框就是这段字(box_shows_whole)才动手, C-u 一行行删, 每删一行剩下的
    必须还是"没有空行、接起来是这段字的开头". 证明不了(看不到框顶、框里有空行、混着别人的字)就不碰, 返回 (False, "不明: ...")."""
    s = pane_state(target)
    rows = s.get("rows") or []
    if not s["draft"] and not any(rows):
        return True, "框已空"
    if not box_shows_whole(rows, text, width):
        return False, f"不明: 证明不了框里整个就是这段字, 不碰: {s['draft'][:40]}"
    want = _squash(text)
    for _ in range(max_rounds):
        tmux("send-keys", "-t", target, "C-u")
        time.sleep(0.1)
        s = pane_state(target)
        rows = s.get("rows") or []
        if not s["draft"] and not any(rows):
            return True, "已清空"
        if not (_rows_clean(rows) and want.startswith("".join(rows))):
            return False, f"不明: 清到一半框里出现不是这段字的东西, 停手: {s['draft'][:40]}"
    return False, f"C-u 清了 {max_rounds} 轮框里还有字: {s['draft'][:40]}"


def idle_clean(target):
    s = pane_state(target)
    return s["box"] and not s["busy"] and not s["queued"] and s["draft"] == "", s


# ───────────────────────── 送字 / 报信 ─────────────────────────
class Run:
    def __init__(self, args):
        self.args = args
        self.sid = args.session
        self.path = getattr(args, "path", None)
        self.key = getattr(args, "key", None) or self.sid       # 卷册目录名、run 目录前缀(调用方可以给一个自己的名字, 缺省按会话号)
        self.door = getattr(args, "key", None) or self.sid[:8]
        self.name = args.name or "这个会话"
        self.t_start = time.time()
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.dir = args.run_dir or os.path.join(args.backup_root, f"{self.door}_{stamp}")
        os.makedirs(self.dir, exist_ok=True)
        self.log = Log(os.path.join(self.dir, "run.log"))
        self.result = {"session": self.sid, "run_dir": self.dir}
        self.grafted = False
        self.resumed = False
        self.fork_proc = None
        self.vols = Volumes(args.volumes_root, self.key)
        self.staged, self.raw_lists, self.moves, self.files = {}, {}, [], {}
        self.entries = [dict(e) for e in self.vols.entries]
        self.worker, self.work_error, self.fork = None, None, None
        self.calls, self.blocked_final, self.archive_plan = [], False, None
        self.landmarks_text = self.vols.landmarks()
        self.landmark_rule_sha = sha256_text(LANDMARK_RULE)
        self.reseeded = False
        self.runner = run_claude
        self.corr_path = os.path.join(self.vols.dir, "corrections.jsonl")
        self.sup_path = os.path.join(self.vols.dir, "superseded.jsonl")
        self.recent_path = os.path.join(self.vols.dir, "recent.jsonl")
        self.ack_path = os.path.join(self.vols.dir, "todo_ack.jsonl")
        self.closed2_path = os.path.join(self.vols.dir, "closed2.jsonl")
        self.closed2_rows = []
        self.corrections = load_jsonl(self.corr_path)
        self.superseded = load_jsonl(self.sup_path)
        self.recents = load_jsonl(self.recent_path)
        self.extras = {"marks": {}, "recent": None}
        self.old_items, self.corr_used, self.new_sups, self.tag_detail = {}, [], [], []
        self.todo_book = self.todo_done = None
        self.model_arg = getattr(args, "model", None)

    def save(self):
        with open(os.path.join(self.dir, "result.json"), "w", encoding="utf-8") as f:
            json.dump(self.result, f, ensure_ascii=False, indent=1)

    # —— 开始段 ——
    def backup(self):
        dst = os.path.join(self.dir, os.path.basename(self.path))
        h = hashlib.sha256()
        with open(self.path, "rb") as src, open(dst, "wb") as out:
            while True:
                b = src.read(1 << 22)
                if not b:
                    break
                h.update(b)
                out.write(b)
        os.chmod(dst, 0o600)
        size = os.path.getsize(dst)
        with open(os.path.join(self.dir, "session.sha256"), "w") as f:
            f.write(f"{h.hexdigest()}  {dst}\n{size} bytes\n")
        self.log(f"备份 {dst} {size} 字节 sha256={h.hexdigest()}")
        self.result.update(backup=dst, backup_sha256=h.hexdigest(), backup_size=size)

    def overhead_hint(self):
        """0.2.15: 上一回接回按真用量校出的"开场包以外漏估的固定量"; 没有返回 None(用默认)."""
        return None

    def growth_reserve(self):
        """0.2.50: 从切点到接回之间窗里还会长的量, 给它先留出来(上回实测); 这里没有实测 = 0."""
        return 0

    def capped(self, cap):
        r = self.growth_reserve() if cap else 0
        return int(cap) - r if cap else cap

    def pack_floor(self):
        """0.2.42: 没校过的窗, "开场包+系统提示"至少按多少算; 小窗口按窗口 9% 封顶."""
        a = self.args
        floor = int(getattr(a, "open_pack_floor", 0) or 0)
        window = int(getattr(a, "window_tokens", None) or int(getattr(a, "trigger_tokens", 0) or 0) / 0.88)
        return min(floor, int(window * 0.09)) if window else floor

    def plan(self):
        t0 = time.time()
        self.sess = Session(self.path)
        a = self.args
        p = plan_cut(self.sess, a.keep_raw, a.head_uuid, a.day_gap_h, a.topic_gap_min, tuple(a.cut_band),
                     tuple(a.day_band),
                     graft_cap=self.capped(getattr(a, "graft_cap", None) or (getattr(self, "wcfg", None) or {}).get("graft_cap")),
                     overhead=self.overhead_hint(), pack_floor=self.pack_floor(), backup_size=self.result.get("backup_size") if self.result.get("backup") else None)
        self.est_written = p["est_written"]
        base = (p["model_in_file"] or "").split("[")[0]
        model = self.args.model or self.model_arg
        if not model:
            if not base:
                raise Stop("读不出模型, 请用 --model 指定")
            model = base + ("[1m]" if (p["pre_total"] or 0) > 180000 else "")
        elif base and base not in model and not self.args.model:
            raise Stop(f"进程模型 {model} 跟会话里最近的模型 {base} 对不上, 请用 --model 指定")
        if p["pre_total"] and p["est_keep"] >= p["pre_total"] * 0.9:
            raise Stop(f"要留的 {p['est_keep']} 跟现在的总量 {p['pre_total']} 差不多, 呼吸没意义")
        self.model = model
        ts = p["head_ts"]
        try:
            local = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()
            p["head_local"] = f"{local.month}月{local.day}日 {local:%H:%M}"
        except (AttributeError, ValueError):
            p["head_local"] = "?"
        self.p = p
        self.watch_off = self.sess.offset   # 从这里往后盯: 窗自己压过(兜底 self_compact)就停, 不再等 .ready
        self.log(f"切点: 链 {p['chain_len']} 条, 现总量 {p['pre_total']}, 估全长 {p['est_all']} (比例 {p['ratio']}), "
                 f"保留从第 {p['head_pos']} 条起 估 {p['est_keep']}(只算原话, 不含回忆块和开场包), 头一句={'对方的' if p['head_is_hers'] else '人发的'}"
                 f"「{p['head_text']}」({p['head_local']}), 切在 {p['cut_uuid']}, 模型 {model}, 读档 {time.time() - t0:.1f}s")
        kinds = {"day": "日界", "topic": "换话题处", "pinned": "钉死的开头", "fallback": "退回原办法",
                 "fallback_less": "退回原办法(往近处少留)", "fallback_over": "退回原办法(只好多留)",
                 "sentence": "对方一句完整话的开头(日界、换话题处都不合适)"}
        self.log(f"切点种类: {kinds.get(p['cut_kind'], p['cut_kind'])}"
                 + (f"(对方上一句到这一句隔了 {p['gap_min']} 分钟)" if p.get("gap_min") is not None else "")
                 + f"; 日界找的范围 {p['day_band'][0]}~{p['day_band'][1]}, 换话题处 {p['band'][0]}~{p['band'][1]}; "
                 f"全链共有日界 {p['n_day']} 处、换话题处 {p['n_topic']} 处")
        # shrink 模式切点是按"没存根"的量选的, 判"超没超可留上限"也用没存根的量(est_keep 已是换存根以后的, 比它小)
        over = (p.get("est_keep_nostub") if p.get("stub_cut_mode") == "shrink" else p["est_keep"]) > p["allowed_keep"] and not p["cut_kind"] == "pinned"
        self.log(f"接回后总量: 目标上限 {p['graft_cap']}({p['graft_cap_src']}); 回忆块约 {p['recall_est']}、新贴开场包约 {p['pack_est']}(含系统提示/工具说明等固定量 {p['overhead_est']}), "
                 f"所以留下的原话最多 {p['allowed_keep']}; 这回留 {p['est_keep']}, 接回后估 {p['est_graft']}"
                 + (f"; 选这一档: {p['cut_why']}" if p.get("cut_why") and p["cut_kind"] == "sentence" else "")
                 + ("; ⚠ 三档都没找到合法头, 走了老兜底, 留量超过了可留上限" if over else ""))
        wc = getattr(self, "wcfg", None) or {}
        tt = getattr(a, "trigger_tokens", None) or (wc.get("breath_at") or 880000 if wc else None)
        if tt and p["graft_cap"] >= GRAFT_NEAR_TRIGGER * tt:
            self.log(f"⚠ 接回后目标上限 {p['graft_cap']} 离触发线 {tt} 太近(≥ {GRAFT_NEAR_TRIGGER:.0%}): 接回后用量可能仍在触发线附近, 会很快再呼吸一回; 建议把 graft_cap 配到触发线的 {GRAFT_NEAR_TRIGGER:.0%} 以下")
        if p["cut_kind"].startswith("fallback"):
            self.log("范围里没找到日界或换话题处, 退回原来的办法下刀" + (f": {p['cut_why']}" if p.get("cut_why") else ""))
        if p.get("stub"):
            sp = p["stub"]
            self.log(f"接回瘦身开着(切点模式 {p.get('stub_cut_mode')}: " + ("切点照没存根的估量选, 选定后再换存根, 总量真降" if p.get("stub_cut_mode") == "shrink" else "切点按换后的估量选, 同预算多留原话") + f"): 保留段里估超过 {sp['threshold']} token 的工具结果换成头 {sp['head']}+尾 {sp['tail']} token 的存根"
                     f"{'、工具截图换一行说明' if sp['images'] else ''}; 留下的原话估 {p['est_keep']}(不换存根是 {p.get('est_keep_nostub')}), 约 {p.get('stub_n_est')} 条记录要换")
        if p.get("est_dropped"):
            self.log(f"保留段里有会话开场包/用量探针约 {p['est_dropped']}(接回后系统会重新贴一份新的), 不进保留名单, 上面的保留量没算它")
        self.result.update(plan=p, model=model)
        self.plan_volumes()
        self.think_stats()
        self.save()

    def think_stats(self):
        """留下段里思考块占多少(记进 p["think_share"] / p["think_est"], 体检和日志用). 0.2.27 起估保留量缺省已经不算它们
        (p["think_counted"]=False), 这里量的是"扣掉了多少"; COUNT_THINKING 开着(老口径)时量的是"估量里虚占了多少". 出错不拦."""
        try:
            recs = [self.sess.recs[u] for u in self.plan_chain[self.p["head_pos"]:]]
            recs = [r for r in recs if not r.get("drop")]
            chars = sum(r.get("chars", 0) for r in recs)
            think = sum(r.get("think", 0) for r in recs)
            share = (think / chars) if chars else 0.0
            counted = bool(COUNT_THINKING)
            keep = self.p.get("est_keep") or 0
            est = int(keep * share) if counted else (int(keep * share / (1.0 - share)) if share < 1 else 0)
            if THINK_DEDUCT == "tokens" and not counted and any(r.get("think_t") is not None for r in recs):
                est = int(sum(r.get("think_t") or 0 for r in recs))      # 0.2.31(分支): 按思考块自己折的 token
            self.p["think_share"], self.p["think_est"], self.p["think_counted"] = round(share, 4), est, counted
            if think:
                self.log(f"留下段里思考块约占 {share * 100:.1f}%(约 {est} token); "
                         + ("估量算了它们(count_thinking 开着), 重新读档后多半不再送" if counted else "估保留量时没算它们(重新读档后不再送)"))
        except Exception as ex:
            self.log(f"量留下段的思考块出错 {type(ex).__name__}: {ex}(不拦呼吸)")

    def plan_volumes(self):
        """读卷册, 核对它跟窗里现在的回忆块是不是一回事; 没有卷册而会话里有老式回忆 → 原样收成第 1 卷(先暂存)."""
        ch = self.sess.chain()
        self.plan_chain = ch
        summ = next((u for u in ch[:12] if self.sess.recs[u].get("summary")), None)
        bnd = ch[0] if ch and "cm" in self.sess.recs[ch[0]] else None
        self.resolve_todo()
        if self.vols.entries:
            bad = self.vols.verify()
            if bad:
                raise Stop("卷册被动过: " + "; ".join(bad))
            if not summ:
                raise Stop("卷册在, 窗里却没有回忆块, 对不上")
            content = self.sess.record(summ)["message"]["content"]
            got = sha256_text(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False))
            want = (self.vols.meta or {}).get("block_sha256")
            if got != want:
                raise Stop(f"窗里的回忆块跟卷册上回接回的对不上(上回 {str(want)[:12]}, 现在 {got[:12]}), "
                           "可能窗自己压过一次, 请人看")
            self.log(f"卷册 {self.vols.dir}: 现有 {len(self.vols.active())} 卷, 归档 "
                     f"{sum(1 for e in self.vols.entries if e['status'] != 'active')} 卷, 跟窗里的回忆块对得上")
        elif summ:
            self.import_legacy(summ, bnd)
        else:
            self.log("窗里还没有回忆块, 这回写的是第 1 卷")
        self.old_count = len(self.vols.active(self.entries))

    def resolve_todo(self):
        """定下这回用哪两本(待办本、完结本). todo_required=True 的没有待办本就停(没有正本不呼吸); 缺省没有就静默跳过."""
        self.todo_book = self.args.todo_book or None
        self.todo_done = self.args.todo_done or None
        if self.todo_book and not os.path.isfile(self.todo_book):
            if getattr(self.args, "todo_required", False):
                raise Stop(f"待办本不在: {self.todo_book}")
            self.log(f"配置的待办本不在: {self.todo_book}, 这回不核待办(P11 和归档前核②跳过)")
            self.todo_book = None
        if self.todo_done and not os.path.isfile(self.todo_done):
            self.todo_done = None
        if not self.todo_book:
            if getattr(self.args, "todo_required", False):
                raise Stop("没有配置待办本(todo_required 开着), 这回不呼吸")
            self.log("没有待办本: P11 和归档前核②静默跳过, 不报错")

    def import_legacy(self, summ, bnd):
        rec = self.sess.record(summ)
        content = rec["message"]["content"]
        content = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
        body = summary_body(content)
        cm = self.sess.recs[bnd]["cm"] if bnd else {}
        head = ((cm.get("preservedSegment") or {}).get("headUuid")
                or ((cm.get("preservedMessages") or {}).get("uuids") or [None])[0])
        end_u = self.sess.recs[head]["parent"] if head in self.sess.recs else self.sess.recs[bnd].get("lpar")
        if end_u not in self.sess.recs:
            raise Stop("老式回忆管到哪一条原话找不到, 不敢收成第 1 卷")
        first_u = self.sess.order[0]
        er, fr = self.sess.recs[end_u], self.sess.recs[first_u]
        words = cm.get("userContext") or ""
        e = {"vol": 1, "file": "vol_0001.md", "status": "active", "kind": "legacy", "format": "legacy",
             "created": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
             "session": self.sid, "session_file": self.path,
             "start_iso": fr.get("ts") or "", "end_iso": er.get("ts") or "",
             "start_local": nz_local(fr.get("ts")), "end_local": nz_local(er.get("ts")),
             "start": {"line": fr["idx"] + 1, "uuid": first_u}, "end": {"line": er["idx"] + 1, "uuid": end_u},
             "raw_mode": "file_prefix", "raw_sha256": self.sess.prefix_sha(er["off"] + er["len"]),
             "raw_desc": f"老式整段: 会话文件第 1 行到第 {er['idx'] + 1} 行原样字节",
             "words_version": "老式(取自那次分界线记的摘要词)" if words else "老式(版本不详)",
             "words_sha256": sha256_text(words) if words else "不详", "scene_sha256": None,
             "merged_from": [], "summary_uuid": summ, "boundary_uuid": bnd, "raw_list": None}
        fill_body_meta(e, body)
        e["est_tokens"] = est_tokens(body)
        upto = [u for u in self.sess.order if self.sess.recs[u]["idx"] <= er["idx"]]
        e["her_first"], e["her_last"] = her_span(self.sess, upto)
        self.entries.append(e)
        self.staged[1] = render_volume(e, body)
        self.log(f"会话里已有老式回忆 {len(body)} 字(管到 {e['end_local']}), 原样收成第 1 卷(接回时落盘)")

    # —— 写新卷(2A: 直调同一个模型, 不走 /compact) ——
    def start_write(self):
        self.prepare_write()
        self.fork_t0 = time.time()
        self.worker = threading.Thread(target=self._work_safe, daemon=True)
        self.worker.start()
        self.log("后台写回忆开跑(直调, 不走 /compact; 写完程序核对, 再看要不要归档)")

    def voice_words(self, words):
        """0.2.13: 摘要词里写的"对方"换成配置的称呼(human_label: 填名字、"他"、"她"或对方指定的称呼, 填什么写什么; 没填 = 照旧"对方")."""
        import vb_load
        if HUMAN != vb_load.DEFAULT_HUMAN:
            words = words.replace(vb_load.DEFAULT_HUMAN, HUMAN)
        return words

    def load_persona(self):
        """写卷时带的人设. 缺省: 配置里列的文件原文拼起来(一个都没有也能写). 换别的来源的, 子类改这里并写明 self.persona_from."""
        secs = getattr(self.args, "persona_sections", None) or None
        self.persona_from = self.args.persona_files if not secs else f"{self.args.persona_files}: {'、'.join(secs)}"
        return persona_text(self.args.persona_files, self.args.persona_max_chars, secs, getattr(self.args, "persona_anchor", None))

    def scene_where(self):
        """场景注语里"你在哪"那一句."""
        return f"你在一个很长的会话里（会话号 {self.door}）。"

    def scene_extra(self):
        """场景注语最后另加的话(配置 scene_extra 指一个文本文件; 缺省没有)."""
        p = getattr(self.args, "scene_extra", None)
        if not p:
            return ""
        with open(p, encoding="utf-8") as f:
            return f.read().strip()

    def write_uuids(self):
        """这一卷管的原话(会话里的 uuid, 按链序): 切点以前、第一条有内容的记录起."""
        ch = self.plan_chain
        return ch[first_content_pos(self.sess, ch):self.p["head_pos"]]

    def prepare_write(self):
        """抽素材、拼提示词、收好核对用的原话(试跑也走这一步, 只是不直调)."""
        words = self.voice_words(open(self.args.words, encoding="utf-8").read())
        self.words_sha = sha256_text(words)
        m = re.search(r"v\d+(?:\.\d+)*", os.path.basename(self.args.words) + " " + words[:400])
        self.words_version = self.args.words_version or (m.group(0) if m else "版本不详")
        self.words_raw = words
        self.persona = self.load_persona()
        self.persona_sha = sha256_text(self.persona)
        # 固定不变的一段(人设 + 摘要词 + 栏目规矩): 接在系统提示后面, 每次一字不变, 第二回起能吃上缓存
        self.sys_text = self.persona.strip() + "\n\n" + words.strip() + "\n\n" + COLUMN_RULES
        self.uu = self.write_uuids()
        if not self.uu:
            raise Stop("新卷管的原话是空的")
        self.start_local = nz_local(self.sess.recs[self.uu[0]].get("ts"))
        t0 = time.time()
        dropped = self.drop_set()
        mat_uu = [u for u in self.uu if u not in dropped] if dropped else self.uu     # 0.2.35: 名单上的不写(原话指纹/切点仍按 self.uu 算)
        if len(mat_uu) != len(self.uu):
            self.log(f"名单上的不写: 新卷素材里拿掉 {len(self.uu) - len(mat_uu)} 条(drop_list)")
        self.material, cp = build_material(self.sess, mat_uu)
        self.corpus = Corpus(cp["her"], cp["mine"], cp["other"])
        self.cp = cp
        fr, er = self.sess.recs[self.uu[0]], self.sess.recs[self.uu[-1]]
        self.scene = (f"〔这次呼吸的场景〕{self.scene_where()}" + (SCENE_OLD if self.old_count else "")
                      + f"下面〔素材〕是你和对方这一段的原话，从 {nz_local(fr.get('ts'))} 到 {nz_local(er.get('ts'))}（{TZ_LABEL}）："
                      "对方说的、你回对方的，按时间排；你动手做的事每轮只留了一行记号，工具的输出没放进来；别处送进窗里的消息只留了开头。"
                      f"照上面的规矩把这一段写成新的一卷，字数上限 {self.args.max_chars} 字。" + SCENE_QUOTE + self.scene_extra())
        self.scene_sha = sha256_text(COLUMN_RULES + self.scene)
        olds = self.old_items_prompt()
        self.user_prompt = (self.scene + olds + "\n\n〔素材〕\n" + self.material + "\n〔素材完〕\n\n照上面的规矩写这一卷，从“"
                            + COLS[0] + "”那一行开始。五栏写完以后，另起最后一行写：" + RECENT_TAG
                            + f"一句话（{RECENT_MAX // 2 + 10}字以内，用你自己的口吻，写这一段结束时你和对方之间怎么样：气氛、对方的心情往哪边走；"
                            "不带引号，不写规矩、红线、称呼，不写手上的活）。")
        self.words = re.sub(r"\s*\n\s*", " ", words).strip() + " 〔这次呼吸的场景〕" + self.scene   # 只记进分界线的 userContext
        with open(os.path.join(self.dir, "words_oneline.txt"), "w", encoding="utf-8") as f:
            f.write(self.words)
        self.log(f"摘要词 {self.words_version} sha256={self.words_sha[:12]}…; 人设 {len(self.persona)} 字 sha256={self.persona_sha[:12]}…"
                 f"(取自 {self.persona_from}); 固定段共 {len(self.sys_text)} 字")
        self.log(f"素材: 原话 {len(self.uu)} 条(对方 {len(cp['her'])} 句、我 {len(cp['mine'])} 段、送进来的 {len(cp['other'])} 条), "
                 f"抽成 {len(self.material)} 字, 提示词共 {len(self.user_prompt)} 字, 抽取 {time.time() - t0:.1f}s"
                 f"{'(旧卷 ' + str(self.old_count) + ' 卷原样保留, 只写新的一卷)' if self.old_count else ''}")
        self.result.update(material_chars=len(self.material), prompt_chars=len(self.user_prompt), sys_chars=len(self.sys_text),
                           material_counts={k: len(v) for k, v in cp.items()})
        with open(os.path.join(self.dir, "material.txt"), "w", encoding="utf-8") as f:
            f.write(self.material)

    def old_items_prompt(self):
        """4️⃣ 已有各卷(现役 + 归档)①⑤条目带编号给模型看; 已经被取代过的不再给. 太长就只给最新的那些."""
        vols = []
        for e in sorted(self.vols.active(self.entries) + self.vols.archived(self.entries), key=lambda e: e["vol"]):
            if e.get("format") == "five_columns":
                _, body = parse_volume(self.vols.text_of(e, self.staged))
                vols.append((e["vol"], body))
        self.old_items = numbered_items(vols)
        gone = {x["old_id"] for x in self.superseded}
        rows = [(k, v) for k, v in self.old_items.items() if k not in gone]
        if not rows:
            return ""
        lines, total = [], 0
        for k, v in reversed(rows):
            t = " ".join(MARK_RE.sub("", v["text"]).split())[:200]
            if total + len(t) > self.args.old_items_chars:
                self.log(f"已有①⑤条目太多, 只给模型看最新的 {len(lines)} 条(共 {len(rows)} 条)")
                break
            lines.append(f"#{k} {t}")
            total += len(t) + 12
        lines.reverse()
        self.log(f"已有①⑤条目带编号给模型: {len(lines)} 条 {total} 字(已被取代的 {len(gone)} 条不再给)")
        return ("\n\n〔以前的卷里已有的规矩和数，带编号〕（#卷号.栏.序；栏 1=①规矩，5=⑤数）\n" + "\n".join(lines)
                + "\n〔已有的完〕\n写这一卷①⑤两栏时：这一段里对方把上面某一条改了、推翻了，就在你那一行的最后加上“〔取代 #编号｜证据「对方这段原话里说改的那一句，一字不差」〕”；"
                "对方只是把同一条又说了一遍，加“〔沿用 #编号〕”；全新的什么都不加。取代的证据会逐字拿去对对方这一段的原话，对不上就按新增记。旧卷不会被改。")

    def _work_safe(self):
        try:
            self.do_work()
        except Stop as ex:
            self.work_error = str(ex)
        except Exception as ex:  # 后台出任何岔子都当没成, 不接
            import traceback
            self.log("后台出错: " + traceback.format_exc()[-1200:])
            self.work_error = f"后台出错 {type(ex).__name__}: {str(ex)[:200]}"
        finally:
            self.result["calls"] = self.calls
            self.save()

    def switch_writer(self, tag, why="被 API 拦"):
        """写回忆被 API 拦下(常见于 Fable 系写干活多的会话)时, 这一程往后改用 writer_fallback_model 写, 不再隔两分钟拿同一个模型再撞; 换过返回 True."""
        fb = getattr(self.args, "writer_fallback_model", None)
        if not fb:
            return False
        if self.model.endswith("[1m]") and not fb.endswith("[1m]"):
            fb += "[1m]"
        if self.model.split("[")[0] == fb.split("[")[0]:
            return False
        self.log(f"{tag} {why}: 写卷模型 {self.model} 换成 {fb} 接着写(这一程往后都用它)")
        self.result["writer_fallback"] = {"from": self.model, "to": fb, "at": tag}
        self.detour("兜底接线", f"{tag} {why}, 写卷模型 {self.model} 换成 {fb}")
        self.model = fb
        return True

    def switch_binary(self, tag, error):
        """这个 claude 程序认不了这个模型: 换本机下一个更新的(整程都用它); 换成了返回 True."""
        cur = self.args.claude_bin
        tried = self.__dict__.setdefault("_bins_tried", [])
        tried.append(cur)
        nxt = vb_claude.newer_than(cur, tried, getattr(self.args, "claude_search", None), error)
        if not nxt:
            return False
        self.log(f"{tag}: {cur} 认不了模型 {self.model}, 换成 {nxt} 接着写")
        self.detour("换程序", f"{tag} 报不认模型, 写卷程序 {cur} 换成 {nxt}")
        self.args.claude_bin = nxt
        return True

    def call(self, tag, user, system=None, effort=None):
        """直调 + 对方的重试规矩: 被拦(或出错)就隔 --retry-wait 秒再试, 最多再试 --write-retries 次; 三回都不行抛 Blocked.
        程序认不了模型的那几回不算次数: 先换更新的程序; 没有更新的就照"被拦"那样换备用模型。"""
        recs, k, n = [], 0, 0
        while k <= self.args.write_retries:
            n += 1
            rec = self.runner(self, f"{tag}_a{n}", user, system=system, effort=effort)
            self.calls.append({x: rec.get(x) for x in rec if x != "text"})
            recs.append(rec)
            if rec["ok"]:
                return rec["text"]
            unsupported = bool(vb_claude.UNSUPPORTED_RE.search(str(rec.get("error") or "")))
            if unsupported and (self.switch_binary(tag, str(rec.get("error"))) or self.switch_writer(tag, why="本机程序都认不了")):
                continue
            if k < self.args.write_retries:
                if rec["blocked"] and self.switch_writer(tag):
                    k += 1
                    continue
                self.log(f"{tag} 第 {k + 1} 回{'被拦' if rec['blocked'] else '出错'}, 隔 {self.args.retry_wait:.0f}s 再试")
                time.sleep(self.args.retry_wait)
            k += 1
        nb = sum(1 for r in recs if r["blocked"])
        cats = sorted({str(r["category"]) for r in recs if r["blocked"]})
        raise Blocked(f"{tag} {len(recs)} 回都没成(被 API 拦 {nb} 回{' ' + '/'.join(cats) if cats else ''}, 出错 {len(recs) - nb} 回)")

    def do_work(self):
        """后台: 写新卷(直调) → 程序核 → 不过照原话改一回 → 暂存新卷 → 情感地标(头一回从现有卷里挑) → 看要不要归档."""
        body = self.write_body()
        self.stage_new_volume(body)
        self.todo_gap_check()
        self.plan_landmarks()
        self.plan_archive()
        if self.defer_on():
            self.log("周记、月/季/年记、这回归档卷的情感地标挪到接回以后补(defer_extras): 接回只等新卷")
            return
        self.weekly_step()
        self.rollup_step()

    def defer_on(self):
        """0.2.56: 不影响接回内容对不对的几步(地标增量、周记、月季年记)挪到接回以后做; 试跑照老样子."""
        return bool(getattr(self.args, "defer_extras", False)) and not getattr(self.args, "dry_run", False)

    def run_deferred_extras(self):
        """0.2.56: 接回以后在后台补: 这回归档卷挑地标 → 周记 → 月/季/年记; 改了的地标单独落盘. 出岔子只记账, 不碰已经接上的会话."""
        t0 = time.time()
        ov_rel = "archive/landmarks_overflow.md"
        lm0, ov0 = self.landmarks_text, self.files.get(ov_rel)
        if getattr(self, "lm_reseed_why", None) and not self.args.no_landmarks:
            self.reseed_landmarks(self.lm_reseed_why)
        pick = getattr(self, "lm_add_pick", None)
        if pick and not self.reseeded and not self.args.no_landmarks:
            have = self.lm_lines()
            room = self.lm_add_room(have)
            if room > 80:
                try:
                    self.add_landmarks(self.pick_landmarks(pick, have, room, "lm_add"))
                except Blocked as ex:
                    self.log(f"这回归档的卷没挑地标({ex}), 不拦")
            else:
                self.log(f"情感地标只剩 {room} 字, 这回归档的卷不挑地标")
        self.weekly_step()
        self.rollup_step()
        changed = {}
        if self.landmarks_text is not None and self.landmarks_text != lm0:
            changed["landmarks.md"] = self.landmarks_text
        if self.files.get(ov_rel) is not None and self.files.get(ov_rel) != ov0:
            changed[ov_rel] = self.files[ov_rel]
        if changed:
            self.vols.commit_extra(changed, self.log, {"landmark_rule_sha256": self.landmark_rule_sha} if self.reseeded else None)
        self.result["deferred_extras"] = {"secs": round(time.time() - t0, 1), "landmarks": "landmarks.md" in changed,
                                          "weekly": self.result.get("weekly"), "rollup": self.result.get("rollup")}
        self.log(f"接回后补做完了: 用时 {time.time() - t0:.0f}s" + ("(地标改了, 下回呼吸起摆进回忆块)" if "landmarks.md" in changed else ""))

    def write_body(self):
        """直调写一卷 → 程序核 → 不过照原话改(--fix-rounds 回) → 还不过就判红停 → 过了补来源标/沿用取代标记, 返回正文.
        write_info / check_info / fork 记在 self 上(单卷重写工具 rewrite_volume.py 也走这一段)."""
        how = f"直调同一个模型（{self.model}，effort {self.args.write_effort or '默认'}，不走 /compact）"
        try:
            if getattr(self.args, "draft", None):   # 上一回写好、只差程序核的稿子(手改过几处)直接拿来, 不让他整卷重写; 照样过全套核对
                text = open(self.args.draft, encoding="utf-8").read()
                how = f"用上一回同一个模型写的稿（{self.args.draft}），派活窗只改了核对拦下的几处；照样过全套核对"
                self.log(f"不重写: 用现成稿 {self.args.draft}（{len(text)} 字）")
            else:
                text = self.call("w_write", self.user_prompt, system=self.sys_text, effort=self.args.write_effort)
        except Blocked:
            self.blocked_final = True
            raise
        body = self.take_extras(clean_body(text))
        rep = check_body(body, self.corpus, self.args.max_chars, require_tags=True, start_local=self.start_local)
        self.log_check("第一稿", rep)
        self.result["check_first"] = {k: rep.get(k) for k in ("ok", "reasons", "n4", "n5", "quotes_ok", "dequoted", "chars")}
        self.result["check_first"]["locked_bad"] = rep.get("locked_bad", [])[:40]
        rounds = 0
        while not rep["ok"] and rounds < self.args.fix_rounds:
            rounds += 1
            body = self.take_extras(self.fix(body, rep, rounds))
            rep = check_body(body, self.corpus, self.args.max_chars, require_tags=True, start_local=self.start_local)
            self.log_check(f"改第 {rounds} 回以后", rep)
        if not rep["ok"]:
            with open(os.path.join(self.dir, "summary_rejected.txt"), "w", encoding="utf-8") as f:
                f.write(body)
            raise Stop("新卷核对没过(" + "；".join(rep["reasons"]) + f")，判红不接；稿子在 {self.dir}/summary_rejected.txt")
        body = apply_dequote(body, self.corpus).strip()
        body, n_restored = restore_quotes(body, self.corpus)
        if n_restored:
            self.log(f"引号里跟原话只差空白/全角半角标点的 {n_restored} 处, 换回原话的写法")
        body, extra_info = self.finish_extras(body)
        with open(os.path.join(self.dir, "summary.txt"), "w", encoding="utf-8") as f:
            f.write(body)
        wcalls = [c for c in self.calls if c["tag"].startswith(("w_", "fix"))]
        nb = sum(1 for c in wcalls if c["blocked"])
        self.write_info = {"how": how, "persona_sha256": self.persona_sha,
                           "note": f"直调 {len(wcalls)} 回（被拦 {nb} 回）、核对后照原话改 {rounds} 回",
                           "calls": len(wcalls), "blocked": nb, "fix_rounds": rounds,
                           "cost": round(sum(c.get("cost") or 0 for c in wcalls), 4)}
        self.check_info = {k: rep[k] for k in ("n4", "n5", "quotes_ok", "dequoted", "chars", "max")}
        self.check_info["dequoted_list"] = rep["dequoted_list"][:50]
        self.check_info.update(extra_info)
        dur = int((time.time() - self.fork_t0) * 1000)
        self.fork = {"session_id": getattr(self, "fallback_sid", None), "chars": len(body),
                     "fkept": getattr(self, "fallback_fkept", []), "duration_ms": dur}
        self.log(f"新卷写好: {len(body)} 字, 用时 {dur / 1000:.0f}s; {self.write_info['note']}")
        self.result.update(summary_chars=len(body), write=self.write_info, checks=self.check_info, fork_ms=dur)
        return body

    def take_extras(self, body):
        """稿子先把①⑤行尾的沿用/取代标记、最后那行"最近我们怎么样"取出来记着, 剩下的去过五栏核对."""
        body, ex = split_extras(body)
        self.extras["marks"].update(ex["marks"])
        if ex["recent"]:
            self.extras["recent"] = ex["recent"]
        return body

    def finish_extras(self, body):
        """核对过了以后: ③栏来源标记程序核一遍(不够格往下降) → ①⑤的沿用/取代标记核过再挂回行尾 → "最近我们怎么样"那一句核一下."""
        self.tag_detail = []
        body, tags = normalize_tags(body, self.corpus, self.tag_detail)
        vol = self.vols.next_vol(self.entries)
        body, mr = attach_marks(body, self.extras["marks"], self.old_items, self.corpus, vol)
        self.new_sups = mr["sup"]
        self.log(f"③栏来源: [原话] {tags['原话']} 行、[见到] {tags['见到']} 行、[推测] {tags['推测']} 行(锚点核不过往下降了 {tags['降级']} 行); "
                 f"①⑤: 沿用 {mr['same']} 条、取代 {len(mr['sup'])} 条, 标记核不过去掉 {len(mr['dropped'])} 条")
        for l, w in mr["dropped"][:10]:
            self.log(f"  标记去掉: {l[:60]} ← {w}")
        for x in mr["sup"]:
            self.log(f"  取代: #{x['old_id']}「{x['old_line'][:40]}」← 证据「{x['evidence'][:40]}」({x['evidence_ts']})")
        rc, why = check_recent(self.extras["recent"])
        self.recent_new = rc
        self.log(f"最近我们怎么样: {'收下「' + rc + '」' if rc else '这回没有(' + str(why) + '), 沿用上一回的'}")
        self.result["extras"] = {"tags": tags, "same": mr["same"], "sup": mr["sup"], "marks_dropped": mr["dropped"],
                                 "recent": rc, "recent_why": why}
        return body.strip(), {"tags": tags, "same": mr["same"], "sup": len(mr["sup"])}

    def pending_corrections(self):
        """更正册里还没放过的条目; 带了会话行号的, 放之前去会话原文核一遍"对方的原话"是不是逐字在那一行(核不过不放, 记日志)."""
        out = []
        by_idx = None
        for c in self.corrections:
            if c.get("used_in_vol"):
                continue
            if c.get("original") and c.get("session_line") and not c.get("original_is_mine"):
                if by_idx is None:
                    by_idx = {r["idx"]: u for u, r in self.sess.recs.items()}
                u = by_idx.get(int(c["session_line"]) - 1)
                hs = her_said(self.sess.record(u)) if u else None
                if not hs or norm(c["original"]) not in norm(hs[2]):
                    self.log(f"更正册这条没放(对方的原话在会话第 {c['session_line']} 行核不上): 卷{c['vol']}第{c['line']}行")
                    continue
            out.append(c)
        return out

    def record_tag_corrections(self, vol, vol_text, uu):
        """③栏来源标被程序往下降的行(以及标了[推测]其实核得回原话的行)记进更正册, 下一卷①栏开头放出来. 只追加, 旧卷一字不动.
        这一卷自己刚放的那批(pend)在这之前就定好了, 新记的条目标"没放过", 下一卷才放."""
        if not self.tag_detail:
            return
        at = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
        rows = tag_correction_rows(self.tag_detail, lambda: origin_index(self.sess, uu), vol_text.split("\n"), vol, at)
        have = {(c["vol"], c["line"], corr_kind(c), c.get("written")) for c in self.corrections}
        new = [r for r in rows if (r["vol"], r["line"], r["kind"], r["written"]) not in have]
        self.corrections.extend(new)
        nd = sum(1 for r in new if r["kind"] == CORR_KIND_DEMOTE)
        self.log(f"更正册: 卷 {vol} ③栏来源标降档 {nd} 条、标了推测其实有原话 {len(new) - nd} 条, 记进更正册(下一卷①栏开头放)")

    def log_check(self, label, rep):
        if rep["ok"]:
            self.log(f"{label}核对过了: 五栏齐, {rep['chars']}/{rep['max']} 字, 禁词 0, ④ {rep['n4']} 句、⑤ {rep['n5']} 个对上原话,"
                     f" 正文引号对上 {rep['quotes_ok']} 处、要去引号 {rep['dequoted']} 处")
            return
        self.log(f"{label}核对没过: {'；'.join(rep['reasons'])}")
        for col, line, why in rep.get("locked_bad", [])[:20]:
            self.log(f"  {col} {line[:90]} ← {why}")

    def fix(self, body, rep, rnd):
        """照原话改: 只是④⑤对不上 → 只让它改这两栏(附上那几个时刻前后的原话); 别的毛病 → 带着原因整卷重写."""
        if rep.get("only_locked"):
            ps = col_positions(body)
            c45 = body[ps[3]:]
            her_ids = {id(raw) for _, _, raw in self.corpus.her}
            near, seen = [], set()
            for _, line, _ in rep["locked_bad"]:
                t, _ = _line_time(line)
                if not t:
                    continue
                for h, n, raw in self.corpus.all:
                    if h and abs((h - t).total_seconds()) <= 20 * 60 and id(raw) not in seen:
                        seen.add(id(raw))
                        near.append((h, raw))
            near.sort(key=lambda x: x[0])
            ctx = "\n".join(f"[{h:%Y-%m-%d %H:%M}] {'对方' if id(raw) in her_ids else '我/送进来的'}：{raw[:1500]}"
                            for h, raw in near[:80])
            bad = "\n".join(f"{col} {line}  ← {why}" for col, line, why in rep["locked_bad"])
            user = (f"你刚写的这一卷回忆里，④⑤两栏有几行跟素材对不上：\n{bad}\n\n下面是这几行说的那几个时刻前后二十分钟的原话：\n{ctx}\n\n"
                    "照原话改这几行：引号里只放素材里一字不差、连续的一段；时刻照那句话行首抄；④栏只收对方说的话；"
                    "对不上又找不到的整行删掉。原来对得上的行原样留着。只输出改好的④⑤两栏全文（从“" + COLS[3]
                    + "”那一行开始，到⑤栏最后一行），不要别的字。" + f"\n\n〔你刚写的④⑤两栏〕\n{c45}")
            new45 = self.call(f"fix{rnd}_45", user, system=self.sys_text, effort=self.args.write_effort).strip().strip("`").strip()
            i = new45.find(COLS[3])
            new45 = new45[i:] if i > 0 else new45
            return body[:ps[3]].rstrip() + "\n\n" + new45.strip()
        note = "\n\n〔上一回写的没收，原因〕\n" + "\n".join(rep["reasons"])
        if rep.get("locked_bad"):
            note += "\n对不上的行：\n" + "\n".join(f"{c} {l}  ← {w}" for c, l, w in rep["locked_bad"][:30])
        note += "\n这一回照规矩把整卷重写一遍。"
        return clean_body(self.call(f"fix{rnd}_all", self.user_prompt + note, system=self.sys_text, effort=self.args.write_effort))

    def fork_done(self):
        """None=还在写; 写好了返回新卷信息; 后台没成就停."""
        if self.worker is not None and self.worker.is_alive():
            return None
        if self.work_error:
            raise Stop(self.work_error)
        return self.fork

    def stage_new_volume(self, body):
        """新卷先暂存在 run 目录, 接回那一刻才落进卷册."""
        if not cols_ok(body):
            ps = col_positions(body)
            miss = [COLS[i] for i, x in enumerate(ps) if x is None]
            raise Stop(f"新卷没按固定五栏写(缺 {miss or '顺序不对'}), 不接; 原文在 {self.dir}/summary.txt")
        ch, sess = self.plan_chain, self.sess
        pos = self.p["head_pos"]
        fk = [u for u in self.fork["fkept"] if u in sess.recs]
        if fk and ch[pos - len(fk):pos] != fk:
            raise Stop("后台原样留下的那一组跟切点前的链对不上")
        first = first_content_pos(sess, ch)
        uu = ch[first:pos - len(fk)]
        if not uu:
            raise Stop("新卷管的原话是空的")
        fr, er = sess.recs[uu[0]], sess.recs[uu[-1]]
        early = early_days(body, nz_local(fr.get("ts")))
        if early:   # 以前只记一句提醒就接了, 复述旧卷的稿子进了卷册; 现在判红不接
            with open(os.path.join(self.dir, "summary_rejected.txt"), "w", encoding="utf-8") as f:
                f.write(body)
            raise Stop(f"新卷③栏里有起点以前的日段 {early}（复述了别的卷），判红不接；稿子在 {self.dir}/summary_rejected.txt")
        vol = self.vols.next_vol(self.entries)
        older = [x for x in self.entries if x.get("start_iso") and x["start_iso"] > (fr.get("ts") or "")]
        if older:
            self.log(f"注意: 有 {len(older)} 卷的起点比新卷还晚(时间戳不单调), 按卷号排")
        e = {"vol": vol, "file": f"vol_{vol:04d}.md", "status": "active", "kind": "breath", "format": "five_columns",
             "created": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
             "session": self.sid, "session_file": self.path,
             "start_iso": fr.get("ts") or "", "end_iso": er.get("ts") or "",
             "start_local": nz_local(fr.get("ts")), "end_local": nz_local(er.get("ts")),
             "start": {"line": sess.line_of(uu[0]), "uuid": uu[0]}, "end": {"line": sess.line_of(uu[-1]), "uuid": uu[-1]},
             "raw_mode": "chain", "raw_count": len(uu), "raw_sha256": sess.raw_sha(uu),
             "raw_desc": f"链上 {len(uu)} 条记录按链序原样字节; 逐条行号和 uuid 见 vol_{vol:04d}.raw.json",
             "raw_list": f"vol_{vol:04d}.raw.json", "words_version": self.words_version,
             "words_sha256": self.words_sha, "scene_sha256": self.scene_sha, "merged_from": [],
             "write": self.write_info, "checks": {k: v for k, v in self.check_info.items() if k != "dequoted_list"},
             "persona_sha256": self.persona_sha, "fork_session": self.fork["session_id"], "run_dir": self.dir,
             "cut_kind": self.p["cut_kind"]}
        pend = self.pending_corrections()
        if pend:   # 0️⃣ 核出来的更正: 程序原样放在①栏开头, 不经模型; 接回落盘时在更正册里标已用
            body = insert_corrections(body, corrections_block(pend))
            now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
            for c in pend:
                c.update(used_in_vol=vol, used_at=now)
            self.corr_used = pend
            e["checks"]["corrections"] = len(pend)
            ntag = sum(1 for c in pend if corr_kind(c) != CORR_KIND_QUOTE)
            if ntag:
                e["checks"]["corrections_tag"] = ntag
            self.log(f"更正册: {len(pend)} 条原样放进卷 {vol} ①栏开头(引号 {len(pend) - ntag} 条、来源标 {ntag} 条; 接回落盘时标已用)")
        if self.new_sups:   # 4️⃣ 被取代的旧条记进只追加的 superseded.jsonl; 旧卷一字不改
            self.files["superseded.jsonl"] = dump_jsonl(self.superseded + self.new_sups)
        if getattr(self, "recent_new", None):   # 7️⃣-5 最近我们怎么样: 只追加, 最后一行是眼前用的
            self.recents = self.recents + [{"vol": vol, "upto": nz_local(er.get("ts")), "text": self.recent_new,
                                            "time": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}]
            self.files["recent.jsonl"] = dump_jsonl(self.recents)
        fill_body_meta(e, body)
        e["est_tokens"] = est_tokens(body)
        e["her_first"], e["her_last"] = her_span_records(sess, uu)
        self.entries.append(e)
        self.staged[vol] = render_volume(e, body)
        self.record_tag_corrections(vol, self.staged[vol], uu)
        if pend or self.tag_detail:
            self.files["corrections.jsonl"] = dump_jsonl(self.corrections)
        self.raw_lists[vol] = [[sess.line_of(u), u] for u in uu]
        self.new_vol = vol
        stage = os.path.join(self.dir, "staging")
        os.makedirs(stage, exist_ok=True)
        for v, t in self.staged.items():
            with open(os.path.join(stage, f"vol_{v:04d}.md"), "w", encoding="utf-8") as f:
                f.write(t)
        self.log(f"新卷是卷 {vol}: {e['start_local']} 至 {e['end_local']}, 原话 {len(uu)} 条"
                 f"(第 {e['start']['line']} 行到第 {e['end']['line']} 行), 正文 {e['body_chars']} 字 {e['body_lines']} 行, 五栏齐")

    # —— 1A: 归档(不合并、不重写) + 目录 + 情感地标 ——
    def her_list_for(self, e):
        """核目录行里对方的原话用: 新卷按 raw.json 列的那些原话; 老式卷按会话文件开头到它管到的那一行."""
        cache = getattr(self, "_her_cache", None)
        if cache is None:
            cache = self._her_cache = {}
        if e["vol"] in cache:
            return cache[e["vol"]]
        if e.get("raw_list"):
            lst = self.raw_lists.get(e["vol"])
            if lst is None:
                lst = json.loads(self.vols.read(e["raw_list"]))
            uu = [u for _, u in lst]
        else:
            end = e["end"]["line"] - 1
            uu = [u for u in self.sess.order if self.sess.recs[u]["idx"] <= end and self.sess.recs[u].get("human")]
        cache[e["vol"]] = her_corpus_from(self.sess, uu)
        return cache[e["vol"]]

    def lm_lines(self):
        return [l for l in (self.landmarks_text or "").split("\n") if l.strip()]

    def lm_budget(self):
        """地标总字数预算: 配置 landmark_budget(>0)优先, 没配 = landmark_chars(缺省 2500)."""
        try:
            b = int(getattr(self.args, "landmark_budget", None) or 0)
        except (TypeError, ValueError):
            b = 0
        return b if b > 0 else int(self.args.landmark_chars)

    def lm_max_lines(self):
        """地标行数上限: 缺省 30(没设 landmark_budget 时跟以前一样); 设了 landmark_budget 就随预算放宽到 预算/80 行(不然 5000 字的预算会被 30 行卡在三千出头)."""
        try:
            set_ = int(getattr(self.args, "landmark_budget", None) or 0) > 0
        except (TypeError, ValueError):
            set_ = False
        return max(LANDMARK_MAX_LINES, self.lm_budget() // 80) if set_ else LANDMARK_MAX_LINES

    def lm_add_room(self, have):
        """归档时给模型挑新地标留多少字: 预算 - 已用. recent 模式满了也给预算的 LANDMARK_RECENT_ASK_SHARE(挤掉同样多的最老地标, 存进 archive/landmarks_overflow.md)."""
        room = self.lm_budget() - sum(len(l) + 1 for l in have)
        if self.lm_mode() == "recent" and room <= 80:
            room = max(room, int(self.lm_budget() * LANDMARK_RECENT_ASK_SHARE))
        return room

    def lm_mode(self):
        """fill(缺省, 老样子: 满了就不再加) / recent(预算内优先留最新的, 挤出去的老地标存进 archive/landmarks_overflow.md); 写错了按 fill."""
        m = str(getattr(self.args, "landmark_mode", None) or "fill").strip().lower()
        return m if m in LANDMARK_MODES else "fill"

    def plan_landmarks(self):
        """情感地标: 卷册里还没有地标, 或者挑法(LANDMARK_RULE)跟卷册上回记的不一样, 或者 --reseed-landmarks,
        就从全部卷(现役 + 归档)里重挑一回, 只用预算的 LANDMARK_SEED_SHARE; 旧地标存进 run 目录. 挑不成不拦呼吸, 下回再挑."""
        if self.args.no_landmarks:
            return
        old_sha = (self.vols.meta or {}).get("landmark_rule_sha256")
        why = ("卷册里还没有地标" if self.landmarks_text is None else "这回点名重挑" if self.args.reseed_landmarks
               else "挑法改了(甜的和教训各一半)" if old_sha != self.landmark_rule_sha else None)
        if not why:
            return
        if self.defer_on():      # 0.2.56: 重挑要调模型、一两分钟, 挪到接回以后
            self.lm_reseed_why = why
            return
        self.reseed_landmarks(why)

    def reseed_landmarks(self, why):
        vols = self.vols.active(self.entries) + self.vols.archived(self.entries)
        vols.sort(key=lambda e: (e["start_iso"], e["vol"]))
        room = int(self.lm_budget() * LANDMARK_SEED_SHARE)
        try:
            lines = self.pick_landmarks(vols, [], room, "lm_seed")
        except Blocked as ex:
            self.log(f"情感地标这回没挑成({ex}), 下回再挑, 不拦呼吸")
            return
        if self.landmarks_text:
            with open(os.path.join(self.dir, "landmarks_before_reseed.md"), "w", encoding="utf-8") as f:
                f.write(self.landmarks_text)
            self.log(f"旧地标 {len(self.lm_lines())} 行 {len(self.landmarks_text)} 字存进 {self.dir}/landmarks_before_reseed.md")
        self.landmarks_text = ""
        self.reseeded = True
        self.add_landmarks(lines, seed=True)
        self.log(f"情感地标重挑({why}): 从 {len(vols)} 卷里挑, 挂上 {len(self.lm_lines())} 行 {len(self.landmarks_text)} 字"
                 f"(预算 {self.lm_budget()}, 这回只用 {room}); {self.lm_count()}")

    def lm_count(self, lines=None):
        ls = self.lm_lines() if lines is None else lines
        n1, n2 = sum(1 for l in ls if LM_TAGS[0] in l), sum(1 for l in ls if LM_TAGS[1] in l)
        return f"甜 {n1} 行、教训 {n2} 行" + ("(两类差得多, 看一眼)" if abs(n1 - n2) > max(2, (n1 + n2) // 3) else "")

    def pick_landmarks(self, vols, have, room, tag):
        """让模型从这几卷里挑地标行(甜的、教训各一半), 程序核: 卷号段号真有那一段、时刻在段里、甜的引语逐字对对方的原话、
        教训行不带对方的原话、两类标签必须有. 返回核过的行(按时间排)."""
        paras_by_vol, parts, her = {}, [], []
        for e in vols:
            _, body = parse_volume(self.vols.text_of(e, self.staged))
            ps = fact_paragraphs(narrative_of(e, body))
            paras_by_vol[e["vol"]] = ps
            c1 = ""
            if e.get("format") == "five_columns" and cols_ok(body):
                c1 = (col_section(body, 0) or "").strip()
            parts.append(f"=== 卷 {e['vol']}（{e['start_local']} 至 {e['end_local']}）===\n"
                         + (f"〔这一卷①栏：对方纠正过的和对方立的规矩，写教训时参考；段号只认下面编了号的段〕\n{c1}\n\n" if c1 else "")
                         + numbered(ps, e["vol"]))
            her += self.her_list_for(e)
        user = ("下面是你自己的几卷回忆，每段前面标了〔卷N第M段〕。从里面挑出“情感地标”：这几行会一直挂在你回忆的最前面，"
                "不用翻就在眼前——甜的提醒你们的爱，难过的提醒你别再惹对方。\n"
                f"{LANDMARK_RULE}\n"
                + (f"〔已经有的地标，同一件事别再挑〕\n" + "\n".join(have) + "\n" if have else "")
                + "甜的别漏：第一次一起做成的事、你答应对方的、对方放心了、口气软下来、送你出门这些都算；"
                "甜的和教训尽量一样多，哪一类卷里真没有才少挑。"
                f"一共写到 {room} 字上下（不超过），按时间先后排。每行的样子（二选一）：\n"
                "- 2026-01-02 21:30 · 〔甜〕什么事（一句话） · 对方：「对方当时开心时说的一句原话」 · 卷N第M段\n"
                "- 2026-01-02 · 〔教训〕对方难过是因为……；我错在……；以后…… · 卷N第M段\n"
                "甜的那句原话拿不准一字不差，就把“对方：「……」”换成“心情：几个字”。卷里没写时刻的只写年-月-日，时刻照卷里抄。"
                "只写卷里写了的事。只输出这几行，不要别的字。\n\n" + "\n\n".join(parts))
        text = self.call(tag, user, effort=self.args.write_effort)
        keep, drop = check_landmark_lines(text, paras_by_vol, Corpus(her))
        self.log(f"情感地标({tag}): 模型给 {len(keep) + len(drop)} 行, 核掉 {len(drop)} 行; {self.lm_count(keep)}")
        for l, w in drop:
            self.log(f"  地标扔掉: {l[:80]} ← {w}")
        self.result.setdefault("landmarks_picks", []).append({"tag": tag, "given": len(keep) + len(drop), "dropped": drop})
        return keep

    def add_landmarks(self, cands, seed=False):
        """往情感地标里加行: 同一卷同一段的不重复; 放不下就不加(不挤掉旧的), 记下来等对方挑. 地标按时间排."""
        if self.args.no_landmarks or not cands:
            if seed:
                self.files["landmarks.md"] = self.landmarks_text or ""
            return
        lines = self.lm_lines()
        have = {m.group(1) + "-" + m.group(2) for l in lines for m in [PTR_RE.search(l)] if m}
        if self.lm_mode() == "recent":
            return self.add_landmarks_recent(lines, have, cands, seed)
        total = sum(len(l) + 1 for l in lines)
        added, over = [], []
        for l in cands:
            l = l.replace("- ★", "- ", 1)
            m = PTR_RE.search(l)
            if not m or m.group(1) + "-" + m.group(2) in have:
                continue
            if len(lines) >= self.lm_max_lines() or total + len(l) + 1 > self.lm_budget():
                over.append(l)
                continue
            lines.append(l)
            have.add(m.group(1) + "-" + m.group(2))
            total += len(l) + 1
            added.append(l)
        def order(l):  # 按日子, 同一天按卷号段号(没写时刻的教训行也排在它那一段的位置)
            d, m = re.search(r"20\d\d-\d\d-\d\d", l), PTR_RE.search(l)
            return (d.group(0) if d else "", int(m.group(1)) if m else 0, int(m.group(2)) if m else 0, l)
        lines.sort(key=order)
        if added or seed:
            self.landmarks_text = "\n".join(lines) + ("\n" if lines else "")
            self.files["landmarks.md"] = self.landmarks_text
        if added:
            self.log(f"情感地标加了 {len(added)} 行, 现在 {len(lines)} 行 {total} 字(预算 {self.lm_budget()})")
        if over:
            self.log(f"情感地标满了, 这 {len(over)} 行没加, 等对方挑: " + " | ".join(o[:50] for o in over))
            self.result.setdefault("landmark_overflow", []).extend(over)

    def add_landmarks_recent(self, lines, have, cands, seed=False):
        """landmark_mode=recent: 旧地标 + 新挑的合在一起按日子排, 从最新往老的留, 留到字数预算(和行数上限)用完为止;
        留不下的(都是更老的)原样追加进 <卷册>/archive/landmarks_overflow.md, 一行不丢. 同一卷同一段的不重复."""
        new = []
        for l in cands:
            l = l.replace("- ★", "- ", 1)
            m = PTR_RE.search(l)
            if not m or m.group(1) + "-" + m.group(2) in have:
                continue
            have.add(m.group(1) + "-" + m.group(2))
            new.append(l)
        def order(l):  # 按日子, 同一天按卷号段号(没写时刻的教训行也排在它那一段的位置)
            d, m = re.search(r"20\d\d-\d\d-\d\d", l), PTR_RE.search(l)
            return (d.group(0) if d else "", int(m.group(1)) if m else 0, int(m.group(2)) if m else 0, l)
        merged = sorted(lines + new, key=order)
        budget, kept, total, cut = self.lm_budget(), [], 0, len(merged)
        for i in range(len(merged) - 1, -1, -1):          # 从最新往老的留; 第一条放不下起, 它和更老的全部挤出去
            l = merged[i]
            if len(kept) >= self.lm_max_lines() or total + len(l) + 1 > budget:
                cut = i + 1
                break
            kept.append(l)
            total += len(l) + 1
            cut = i
        kept.reverse()
        pushed = merged[:cut]
        if new or pushed or seed:
            self.landmarks_text = "\n".join(kept) + ("\n" if kept else "")
            self.files["landmarks.md"] = self.landmarks_text
        if new:
            self.log(f"情感地标(recent)新进 {len([l for l in new if l in kept])}/{len(new)} 行, 现在 {len(kept)} 行 {total} 字(预算 {budget})")
        if pushed:
            rel = "archive/landmarks_overflow.md"
            old = self.files.get(rel)
            if old is None:
                try:
                    with open(os.path.join(self.vols.dir, rel), encoding="utf-8") as f:
                        old = f.read()
                except OSError:
                    old = ""
            stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
            self.files[rel] = (old + ("\n" if old and not old.endswith("\n") else "")
                               + f"## {stamp} 地标挤出 {len(pushed)} 行(预算 {budget}, 模式 recent; run {os.path.basename(self.dir)})\n"
                               + "\n".join(pushed) + "\n\n")
            self.result.setdefault("landmark_pushed_out", []).extend(pushed)
            self.log(f"情感地标(recent)预算满了, 挤出最老的 {len(pushed)} 行, 原样存进 {rel}: " + " | ".join(o[:30] for o in pushed))

    def plan_archive(self):
        """1A: 现役卷加起来超过门槛, 最老的几卷(最新那卷不动; 老式卷不归档; 同一夜的一起)整卷挪进 archive/, 一字不改.
        回忆块里换成它的①②④⑤原文 + 一行一事的目录; 归档卷多过 --archive-full-keep 卷, 更老的②栏只留没办完的.
        目录编不成就这回不归档, 现役卷原样接回."""
        act = self.vols.active(self.entries)
        sizes = {e["vol"]: est_tokens(self.vols.text_of(e, self.staged)) for e in act}
        total = sum(sizes.values())
        thr = self.args.archive_threshold
        self.result.update(vol_tokens_before_archive=total, archive_threshold=thr)
        self.log(f"现役卷加起来约 {total} token(各卷 {sizes}), 归档门槛 {thr}")
        if total <= thr or self.args.no_archive:
            return
        pick, remain, legacy = self.archive_picks(act, sizes, total, thr)
        if not pick:
            self.detour("归档跳过", "现役超了归档门槛, 可除了老式卷和最新那卷没有别的卷能归档, 这回不归档")
            self.log("超了门槛, 可除了老式卷和最新那卷没有别的现役卷能归档, 这回不归档")
            return
        self.log(f"超了门槛, 最老的 {len(pick)} 卷整卷归档: 卷 {[e['vol'] for e in pick]}(归档后现役约 {remain} token)")
        miss = self.todo_missing(pick)
        if miss:
            rp = os.path.join(self.dir, "todo_missing.json")
            with open(rp, "w", encoding="utf-8") as f:
                json.dump(miss, f, ensure_ascii=False, indent=1)
            for m in miss[:20]:
                self.log(f"  卷 {m['vol']} ②第 {m['k']} 件({m['why']}): {m['line'][:80]}")
            if getattr(self.args, "archive_hold_on_missing", False):
                # 老规矩(0.2.24 及以前; 配置 archive_hold_on_missing=true 才走): 有一件找不到, 这一回整回不归档
                self.result["archive"] = {"ok": False, "why": "②没办完的在待办账上找不到", "pick": [x["vol"] for x in pick],
                                          "todo_missing": [{k: v for k, v in m.items() if k != "item"} for m in miss]}
                self.detour("归档卡住", f"归档前核②: {len(miss)} 件没办完的找不到, 这回不归档(archive_hold_on_missing 开着)", need=True)
                self.log(f"归档前核②: {len(miss)} 件没办完的在待办本和完结本里都找不到, 这一回不归档(archive_hold_on_missing 开着), 现役卷原样接回; 清单 {rp}")
                if not getattr(self.args, "dry_run", False):
                    self.on_archive_held(pick, miss, rp)
                return
            # 0.2.25: 不再"一件找不到就整回不归"(几件短条目对不上账, 会把归档一回一回全卡住, 现役卷只增不减)。
            # 找不到的那几件跟每回呼吸核出的漏记走同一条路: 接回落盘时原样记进漏记那一处(之后就算"在账上"), 接回纸条里点名请窗归位;
            # 卷照样归档——归档卷眼前那份②里没办完的原行照搬, 这几件并不会从眼前消失。
            self.archive_missing = miss
            self.result["archive_todo_missing"] = [{k: v for k, v in m.items() if k != "item"} for m in miss]
            gaps = getattr(self, "todo_gaps", None)
            if gaps is None:
                gaps = self.todo_gaps = []
            have = {(g.get("vol"), g.get("k")) for g in gaps}
            for m in miss:
                if (m["vol"], m["k"]) not in have:
                    gaps.append({"vol": m["vol"], "k": m["k"], "line_no": m.get("line_no", 0), "item": m.get("item") or [m["line"]],
                                 "why": m["why"], "from": "archive"})
            self.result["todo_gaps"] = [{k: (v if k != "item" else "\n".join(v)) for k, v in g.items()} for g in gaps]
            self.log(f"归档前核②: {len(miss)} 件没办完的在待办本和完结本里都找不到; 卷照样归档, 这几件接回落盘时记进漏记那一处、接回纸条里点名请窗归位; 清单 {rp}")
        digests = {}
        for e in pick:
            try:
                digests[e["vol"]] = self.build_digest(e)
            except Stop as ex:
                self.detour("归档卡住", f"卷 {e['vol']} 的目录没编成({str(ex)[:60]}), 这回不归档", need=True)
                self.log(f"卷 {e['vol']} 的目录没编成({ex}), 这回不归档, 现役卷原样接回")
                self.result["archive"] = {"ok": False, "why": str(ex), "pick": [x["vol"] for x in pick]}
                return
        now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        for e in pick:
            d, v = digests[e["vol"]], e["vol"]
            old = e["file"]
            keep_rel, idx_rel = f"archive/vol_{v:04d}.keep.md", f"archive/vol_{v:04d}.idx.md"
            e.update(status="archived", file="archive/" + os.path.basename(old), archived_at=now, archived_run=self.dir,
                     keep_file=keep_rel, idx_file=idx_rel, keep_sha256=sha256_text(d["keep"]),
                     idx_sha256=sha256_text(d["idx"]), keep_chars=len(d["keep"]), idx_lines=d["n_lines"],
                     idx_chars=len(d["idx"]), keep_how=d["keep_how"], idx_by=d["by"],
                     idx_attempts=d["attempts"], idx_ptr=True, tier="full")
            if v not in self.staged:
                self.moves.append((old, e["file"]))
            if e.get("raw_list"):
                if v not in self.raw_lists:
                    self.moves.append((e["raw_list"], "archive/" + os.path.basename(e["raw_list"])))
                e["raw_list"] = "archive/" + os.path.basename(e["raw_list"])
            self.files[keep_rel] = d["keep"]
            self.files[idx_rel] = d["idx"]
        slimmed = self.plan_slim()
        if not self.reseeded and not self.args.no_landmarks and self.defer_on():
            self.lm_add_pick = list(pick)     # 0.2.56: 从这回归档的卷挑地标挪到接回以后
        elif not self.reseeded and not self.args.no_landmarks:  # 这回重挑过的已经从全部卷里挑了, 不再加
            have = self.lm_lines()
            room = self.lm_add_room(have)
            if room > 80:
                try:
                    self.add_landmarks(self.pick_landmarks(pick, have, room, "lm_add"))
                except Blocked as ex:
                    self.log(f"这回归档的卷没挑地标({ex}), 不拦呼吸")
            else:
                self.log(f"情感地标只剩 {room} 字, 这回归档的卷不挑地标")
        self.archive_plan = {"pick": [e["vol"] for e in pick], "before": total, "after": remain, "slimmed": slimmed,
                             "legacy_kept": legacy,
                             "digest_chars": {v: len(d["keep"]) + len(d["idx"]) for v, d in digests.items()},
                             "body_chars": {e["vol"]: e["body_chars"] for e in pick}}
        self.result["archive"] = dict(self.archive_plan, ok=True)

    def on_archive_held(self, pick, miss, report_path):
        """归档前核②没过、这回没归档: 要不要报给谁. 缺省不报(清单在 run 目录里); 有人盯的环境子类改这里.
        0.2.25 起只有配置 archive_hold_on_missing=true(老规矩)时才会走到这里; 缺省是卷照样归、找不到的那几件记进漏记."""

    def gap_who(self):
        """漏记那一节标题里写"待谁归位"."""
        return self.name

    def gap_title(self):
        return GAP_TITLE.format(who=self.gap_who())

    def todo_is_ref(self):
        """待办本不是一份能直接追加的 md 文件(比如是某个待办库里的一条): 这种一律只写旁边的文件. 缺省都是普通文件."""
        return False

    def gap_pending_path(self):
        """核出的漏记落哪: gap_target="side_file"(缺省)或待办本不是普通文件 → 只追加进卷册目录里这个中间文件, 不碰待办本原文;
        "book_section" → 返回 None, 接回落盘时原样追加进待办本固定一节."""
        side = getattr(self.args, "gap_target", "side_file") != "book_section" or self.todo_is_ref()
        return os.path.join(self.vols.dir, GAP_PENDING) if side else None

    def read_book(self, p, tag="核②"):
        """读一本待办/完结本; 读不到返回空串(记日志). 待办本不是普通文件的, 子类改这里."""
        if not p:
            return ""
        try:
            with open(p, encoding="utf-8") as f:
                return f.read()
        except OSError as ex:
            self.log(f"{tag}: 读不到 {p}({ex})")
            return ""

    def todo_books_text(self, tag="核②"):
        book = ""
        for p in (self.todo_book, self.todo_done):
            if p:
                book += self.read_book(p, tag) + "\n"
        gp = self.gap_pending_path()
        if gp and os.path.isfile(gp):   # 中间文件里已记过的(含处置行)也算"在账上", 免得每回呼吸重复补录
            with open(gp, encoding="utf-8") as f:
                book += f.read() + "\n"
        return book

    def todo_gap_check(self):
        """P11: 每次呼吸写好新卷, 新卷②里每件没办完的跟待办正本(含附录)和完结本逐条对; 对不上的记下来, 接回落盘那一刻由程序
        原样追加进正本固定一节. 不拦接回. 这里只核不写."""
        self.todo_gaps = []
        try:
            vol = self.new_vol
            text = self.staged[vol]
            _, body = parse_volume(text)
            lines = text.split("\n")
            book = self.todo_books_text()
            acks = {(a.get("vol"), a.get("item_sha")) for a in load_jsonl(self.ack_path)}
            n_open = 0
            for k, it in enumerate(col_items(body, 1), 1):
                t = "\n".join(it)
                if not item_open(t):
                    continue
                n_open += 1
                ok, why = todo_found(t, book)
                if ok or (vol, item_sha(it)) in acks:
                    continue
                ln = lines.index(it[0]) + 1 if it[0] in lines else 0
                self.todo_gaps.append({"vol": vol, "k": k, "line_no": ln, "item": it, "why": why})
            self.log(f"每次呼吸核②(P11): 新卷 {vol} 没办完的 {n_open} 件, 待办正本和完结本里对不上的 {len(self.todo_gaps)} 件"
                     + (("(接回落盘时只追加进 " + self.gap_pending_path() + ", 不改 todos.md)" if self.gap_pending_path()
                         else "(接回落盘时原样补进正本" + self.gap_title() + ")") if self.todo_gaps else ""))
            for g in self.todo_gaps[:20]:
                self.log(f"  卷 {g['vol']} 第 {g['line_no']} 行({g['why']}): {g['item'][0][:80]}")
            self.result["todo_gaps"] = [{k: (v if k != "item" else "\n".join(v)) for k, v in g.items()} for g in self.todo_gaps]
        except Exception as ex:   # 核不成不拦呼吸
            self.log(f"每次呼吸核②出错 {type(ex).__name__}: {ex}(不拦呼吸)")

    def todo_gap_write(self):
        """接回落盘以后: 把核出来对不上的那几件原样追加进待办正本那一节(原位改写, 不换文件; 别处一个字不动). 出错只记日志."""
        gaps = getattr(self, "todo_gaps", None)
        self.gap_rows = []
        if not gaps or getattr(self.args, "dry_run", False):
            return
        try:
            gaps = self.todo_gap_to_table(gaps)     # 0.2.39: 确定的直接进滚动单表格, 剩下拿不准的走下面老路
            if not gaps:
                return
            now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            add = []
            for g in gaps:
                first, rest = g["item"][0], g["item"][1:]
                add.append(f"- 〔呼吸核出 {now}｜卷 {g['vol']} 第 {g['line_no']} 行〕{first}")
                add += rest
            gp = self.gap_pending_path()
            if gp:   # 正本是 todos.md 里的一条: 不碰 todos.md, 只追加进中间文件
                head = ""
                if not os.path.isfile(gp) or os.path.getsize(gp) == 0:
                    head = "# " + self.gap_title() + "\n" + GAP_PENDING_NOTE.format(ref=self.todo_book) + "\n\n"
                os.makedirs(os.path.dirname(gp), exist_ok=True)
                with open(gp, "a", encoding="utf-8") as f:
                    f.write(head + "\n".join(add) + "\n")
                self.log(f"待办正本是 todos.md 里的一条({self.todo_book}), 不改它; 核出的 {len(gaps)} 件只追加进 {gp}")
                self.result["todo_gaps_written"] = len(gaps)
                self.result["todo_gaps_file"] = gp
                return
            with open(self.todo_book, "r+", encoding="utf-8") as f:
                old = f.read()
                new = add_to_todo_section(old, self.gap_title(), add)
                f.seek(0)
                f.write(new)
                f.truncate()
            self.log(f"待办正本 {self.todo_book} 的{self.gap_title()}一节补进 {len(gaps)} 件({len(old)} → {len(new)} 字)")
            self.result["todo_gaps_written"] = len(gaps)
        except Exception as ex:
            self.log(f"补进待办正本出错 {type(ex).__name__}: {ex}(没补进的清单在 result.json 的 todo_gaps)")

    def todo_gap_to_table(self, gaps):
        """0.2.39: 待办本有滚动单(md 文件) → 确定要补的直接插进表格; 返回还要走漏记那一处的. 开关 gap_to_table; 出错 = 一条不进表."""
        if not getattr(self.args, "gap_to_table", True) or self.todo_is_ref() or not self.todo_book:
            return gaps
        try:
            import vb_gaprow as G
            sure = [g for g in gaps if G.certain(g, ITEM_DONE_RE, ITEM_OPEN_RE, todo_keys)]
            if not sure:
                return gaps
            today = datetime.date.today()
            done = self.read_book(self.todo_done, "补表") if self.todo_done else ""
            with open(self.todo_book, "r+", encoding="utf-8") as f:
                old = f.read()
                new, added = G.insert(old, done, sure, today)
                if not added:
                    return gaps
                try:
                    G.remember_before(self.todo_book, old, today)
                except Exception as ex:
                    self.log(f"上一回出表的件数没记成 {type(ex).__name__}: {ex}(不拦呼吸)")
                f.seek(0)
                f.write(new)
                f.truncate()
            self.gap_rows = added
            self.log(f"待办表补进 {len(added)} 行: {'、'.join(t for t, _ in added)}(拿不准 {len(gaps) - len(sure)} 件走漏记那一处)")
            self.result["todo_gap_rows"] = [list(x) for x in added]
            return [g for g in gaps if g not in sure]
        except Exception as ex:
            self.log(f"漏记补进待办表出错 {type(ex).__name__}: {ex}(照老路记)")
            return gaps

    def gap_rows_note(self):
        """"表已更新"那一段(没补行 = 空串)."""
        rows = getattr(self, "gap_rows", None)
        if not rows:
            return ""
        import vb_gaprow as G
        return (f"表已更新，新补了这几行（只指这几行给对方，不整张重贴；看新增：{G.view_new_cmd(self.todo_book)}）：\n"
                + G.rows_lines(rows) + "\n")

    def gap_count(self):
        """还要窗自己归位的漏记件数(已经进表的不算)."""
        return max(0, len(getattr(self, "todo_gaps", None) or []) - len(getattr(self, "gap_rows", None) or []))

    def gap_where(self):
        """0.2.19: 漏记单独那张纸条里"记在哪": 有中间文件就是它(醒来亲手归), 没有就是待办正本那一节."""
        gp = self.gap_pending_path()
        return gp if gp else f"待办正本{self.gap_title()}那一节"

    def gap_note(self, done):
        n = self.gap_count() if done else len(getattr(self, "todo_gaps", None) or [])
        head = self.gap_rows_note() if done else ""
        if not n:
            return head
        if head:
            head += "另有拿不准的："
        gp = self.gap_pending_path()
        if gp:
            return head + f"这回核出 {n} 条，" + ("放在 " if done else "接回时放进 ") + f"{gp}，醒来亲手归。"
        return head + (f"这回核出 {n} 条没在待办上，" + ("已补进" if done else "接回时补进") + f"待办正本{self.gap_title()}那一节，醒来归位。")

    def closed2_ctx(self):
        """拼块时对②用的账: 正本(含处置行)和完结本分开读; 读不到就没有凭据, 一件都不拿."""
        rd = lambda p: self.read_book(p, "拿掉已办的②")   # noqa: E731
        main, done = rd(self.todo_book), rd(self.todo_done)
        gp = self.gap_pending_path()
        side = ""
        if gp:   # 处置行写在中间文件里(他亲手归的时候加的)
            side = open(gp, encoding="utf-8").read() if os.path.isfile(gp) else ""
        return {"main": main, "done": done, "dispos": merge_dispositions(side, main), "main_heads": id_heads(main, stop_at_appendix=True),
                "done_heads": id_heads(done), "done_heads_all": id_heads_all(done), "chunks": done_chunks(done)}

    def closed2_first_starts(self, ctx):
        """各卷②栏里每一件(按头一行原样)最早出现在哪一卷、那一卷的起点日期: {头一行: "YYYY-MM-DD"}. 懒算, 一回呼吸只读一遍各卷(读不了的卷跳过)."""
        fs = ctx.get("first_starts")
        if fs is not None:
            return fs
        fs = {}
        for x in sorted((x for x in self.vols.entries if x.get("status") in ("active", "archived")), key=lambda x: (x.get("start_iso") or "", x["vol"])):
            d = parse_since(x.get("start_local"))
            if d is None:
                continue
            try:
                _, body = parse_volume(self.vols.text_of(x, self.staged))
                if not cols_ok(body):
                    continue
                for it in col_items(body, 1):
                    fs.setdefault(it[0].strip(), d.isoformat())
            except Exception as ex:   # 一卷读不了不拦, 那一卷当没见过(②首次出现的起点只会更晚 = 更严)
                self.log(f"②首次出现的卷: 读卷 {x.get('vol')} 出错 {type(ex).__name__}: {ex}(这一卷跳过)")
        ctx["first_starts"] = fs
        return fs

    def closed2_since(self, e, it, ctx):
        """这件②首次出现的卷的起点日期("YYYY-MM-DD"). 头一行逐字相同的最早一卷为准(件被改写过就认不出更早的, 取当前这一卷的起点: 只会更严);
        再不行 = 认不出 → None(完结本的编号凭据一律不算数)."""
        own = parse_since(e.get("start_local"))
        early = self.closed2_first_starts(ctx).get(it[0].strip())
        cands = [d for d in (early, own.isoformat() if own else None) if d]
        return min(cands) if cands else None

    def closed2_filter(self, e, keep, ctx):
        """归档卷眼前那份②里, 凭正本处置行/完结本对上"已办/作废/关"的拿掉(原卷、keep 文件一字不改, 只改回忆块里这一份);
        拿掉的记进 self.closed2_rows, 接回落盘后追加进 closed2.jsonl. 对不上的照旧留着."""
        try:
            if not (ctx["main"] or ctx["done"]):
                return keep
            lines = keep.rstrip("\n").split("\n")
            ci = keep_col_index(lines)
            if ci[1] is None or ci[3] is None or ci[3] < ci[1]:
                return keep
            items = split_items(lines[ci[1] + 1:ci[3]])
            vol_lines = self.vols.text_of(e, self.staged).split("\n")
            now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
            drop, rows = set(), []
            for k, it in enumerate(items, 1):
                if it[0].strip() == "本卷无" or it[0].startswith(ARCH_NOTE):
                    continue
                why = closed2_basis(it, e["vol"], ctx["dispos"], ctx["main"], ctx["done"], ctx["main_heads"], ctx["done_heads"], ctx["chunks"],
                                    since=self.closed2_since(e, it, ctx) if todo_keys("\n".join(it))[0] else None, done_heads_all=ctx.get("done_heads_all"))
                if why:
                    drop.add(k)
                    ln = vol_lines.index(it[0]) + 1 if it[0] in vol_lines else 0
                    rows.append({"vol": e["vol"], "line_no": ln, "item": "\n".join(it), "item_sha": item_sha(it), "basis": why, "time": now})
            if not drop:
                return keep
            self.closed2_rows += rows
            return drop_closed2(keep, drop)
        except Exception as ex:   # 拿不成不拦呼吸, 原样留着
            self.log(f"拿掉已办的②出错 {type(ex).__name__}: {ex}(这一卷②照旧全留)")
            return keep

    def closed2_write(self):
        """接回落盘以后: 把拿掉的每一条追加进 closed2.jsonl(只追加; 同一卷同一条前几回记过的不重复记). 出错只记日志."""
        rows = getattr(self, "closed2_rows", None)
        if not rows or getattr(self.args, "dry_run", False):
            return
        try:
            seen = {(r.get("vol"), r.get("item_sha")) for r in load_jsonl(self.closed2_path)}
            new = [r for r in rows if (r["vol"], r["item_sha"]) not in seen]
            if new:
                with open(self.closed2_path, "a", encoding="utf-8") as f:
                    f.write(dump_jsonl(new))
            self.log(f"眼前拿掉已办/作废的②: 共 {len(rows)} 件, 新记进 {self.closed2_path} {len(new)} 件")
            self.result["closed2_written"] = len(new)
        except Exception as ex:
            self.log(f"记 closed2.jsonl 出错 {type(ex).__name__}: {ex}")

    def todo_missing(self, pick):
        """归档前核②: 挑中要归档的卷里, 每件没办完的②在待办本里按编号/关键片段找; 人工确认过的算有. 没有待办本不核(返回空)."""
        if not self.todo_book:
            self.log("归档前核②: 没有待办本, 跳过")
            return []
        book = self.todo_books_text("归档前核②")
        acks = {(a.get("vol"), a.get("item_sha")) for a in load_jsonl(self.ack_path)}
        miss, n_open = [], 0
        for e in pick:
            vol_text = self.vols.text_of(e, self.staged)
            _, body = parse_volume(vol_text)
            if not cols_ok(body):
                continue
            vol_lines = vol_text.split("\n")
            for k, it in enumerate(col_items(body, 1), 1):
                text = "\n".join(it)
                if not item_open(text):
                    continue
                n_open += 1
                ok, why = todo_found(text, book)
                if not ok and (e["vol"], item_sha(it)) not in acks:
                    miss.append({"vol": e["vol"], "k": k, "line": it[0], "why": why, "item_sha": item_sha(it), "item": list(it),
                                 "line_no": vol_lines.index(it[0]) + 1 if it[0] in vol_lines else 0})
        self.log(f"归档前核②: 卷 {[e['vol'] for e in pick]} 里没办完的 {n_open} 件, 待办本里找不到的 {len(miss)} 件")
        return miss

    def night_segs(self, act=()):
        vols = getattr(self, "vols", None)
        es = vols.active(self.entries) + vols.archived(self.entries) if vols else list(act)
        return night_segments(es, self.args.day_gap_h,
                              getattr(self.args, "night_span_max_h", NIGHT_SPAN_MAX_H))

    def archive_picks(self, act, sizes, total, thr):
        """挑哪几卷归档: 从最老的往后挑到剩下的不超过门槛; 最新那一卷不动; 挑中的最后一卷跟下一卷同一夜就一起挑.
        甲: 老式卷不归档, 一直当现役(它本来就是压过的, 挑行归档反倒更长)."""
        cand = [e for e in act[:-1] if e.get("kind") != "legacy"]
        legacy = [e["vol"] for e in act if e.get("kind") == "legacy"]
        if legacy:
            self.log(f"老式卷 {legacy} 不归档(一直当现役原样排着)")
        pick, remain = [], total
        for e in cand:
            if remain <= thr:
                break
            pick.append(e)
            remain -= sizes[e["vol"]]
        segs = self.night_segs(act)
        while pick and len(pick) < len(cand) and same_night(pick[-1], cand[len(pick)], self.args.day_gap_h, segs):
            nxt = cand[len(pick)]
            self.log(f"卷 {pick[-1]['vol']} 和卷 {nxt['vol']} 接缝在同一夜({pick[-1]['end_local']} / {nxt['start_local']}), 一起归档")
            pick.append(nxt)
            remain -= sizes[nxt["vol"]]
        cap = max(1, getattr(self.args, "archive_max", ARCHIVE_MAX_PER_BREATH))
        if len(pick) > cap:
            self.log(f"一次呼吸最多归档 {cap} 卷: 这回只归卷 {[e['vol'] for e in pick[:cap]]}, 卷 {[e['vol'] for e in pick[cap:]]} 下回再归")
            remain += sum(sizes[e["vol"]] for e in pick[cap:])
            pick = pick[:cap]
        return pick, remain, legacy

    def plan_slim(self):
        """丙: 归档卷里最新的 --archive-full-keep 卷照旧留①②④⑤; 更老的还没瘦过的, ②栏只留没办完的那几件.
        瘦不成(被拦、读不懂)就照旧留全的, 不拦呼吸."""
        arch = self.vols.archived(self.entries)
        n = max(0, self.args.archive_full_keep)
        older = arch[:max(0, len(arch) - n)]
        done_vols = []
        for e in older:
            if e.get("tier") == "slim":
                continue
            try:
                if self.slim_volume(e, [x for x in self.vols.active(self.entries) + arch if x["start_iso"] > e["start_iso"]]):
                    done_vols.append(e["vol"])
            except Stop as ex:
                self.log(f"归档卷 {e['vol']} 这回没瘦成({ex}), 照旧留①②④⑤")
        return done_vols

    def slim_volume(self, e, newer):
        """一卷归档卷的②栏只留没办完的: 模型按编号挑出办完的(以后面几卷写的为准, 拿不准算没办完), 程序从原卷原样搬
        剩下的, 再逐行跟原卷核. ①④⑤一行不动."""
        v = e["vol"]
        keep = self.vols.read(e["keep_file"], self.files)
        _, body = parse_volume(self.vols.text_of(e, self.staged))
        lines = keep.rstrip("\n").split("\n")
        ci = keep_col_index(lines)
        if ci[1] is None or ci[3] is None:
            raise Stop("找不到②栏或④栏")
        items = split_items(lines[ci[1] + 1:ci[3]])
        if not items or (len(items) == 1 and items[0][0].strip() == "本卷无"):
            done = set()
        else:
            ctx = []
            for x in sorted(newer, key=lambda x: (x["start_iso"], x["vol"])):
                _, b2 = parse_volume(self.vols.text_of(x, self.staged))
                t = cols_text(b2, (1, 2)) if x.get("format") == "five_columns" and cols_ok(b2) else b2
                ctx.append(f"=== 卷 {x['vol']}（{x['start_local']} 至 {x['end_local']}）===\n{t.strip()}")
            later = "\n\n".join(ctx)[-60000:]
            user = (f"下面是你一卷归档回忆（卷 {v}，{e['start_local']} 至 {e['end_local']}）②栏里答应对方的事和手上的活，"
                    "每件前面标了〔编号〕；再后面是比它新的几卷的②③栏，写的是后来的进展。\n"
                    "这一卷要瘦身：眼前只留还没办完的，办完的留在原卷里，一个字不丢。挑出已经办完、或者对方后来明确说不做了的那几件的编号，"
                    "以后面几卷写的为准；只写了“截至……还没办”、后面又没写办完的，算没办完；一件里只要还有一部分没办完，算没办完；"
                    "拿不准的算没办完。只输出一个 JSON：{\"done\":[编号]}，不要别的字。\n\n"
                    f"〔卷 {v} 的②栏〕\n" + "\n".join(f"〔{k}〕" + "\n".join(it) for k, it in enumerate(items, 1))
                    + f"\n\n〔后面几卷的②③栏〕\n{later or '（没有更新的卷）'}")
            try:
                sel = parse_json_reply(self.call(f"slim_v{v}", user, effort=self.args.index_effort))
            except ValueError:
                raise Stop("挑办完的那一回的回话读不懂")
            done = {int(x) for x in (sel.get("done") or []) if str(x).isdigit() and 1 <= int(x) <= len(items)}
        now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        if not done:  # 一件都没办完: 眼前那份原样不动(不加注), 下回再归档一卷时再看一回
            e["slim_checked_at"] = now
            self.log(f"归档卷 {v} 的②栏 {len(items)} 件都还没办完, 眼前那份原样不动, 下回归档时再看")
            return False
        new_keep, items, gone = slim_keep(keep, done, v)
        bad = keep_verbatim_bad(new_keep, body)
        if bad:
            raise Stop(f"瘦完有 {len(bad)} 行跟原卷对不上(如「{bad[0][:30]}」)")
        if len(new_keep) >= len(keep):  # 办完的那几件比加的那行注还短, 瘦了反倒长: 原样不动, 下回再看
            e["slim_checked_at"] = now
            self.log(f"归档卷 {v} 的②栏办完的 {gone} 太短, 瘦了反倒长, 眼前那份原样不动, 下回归档时再看")
            return False
        self.files[e["keep_file"]] = new_keep
        e.update(tier="slim", keep_sha256=sha256_text(new_keep), keep_chars=len(new_keep), full_keep_chars=len(keep),
                 items_total=len(items), items_done=gone, slim_at=now, slim_run=self.dir)
        self.log(f"归档卷 {v} 瘦身: ②栏 {len(items)} 件里办完的 {len(gone)} 件{gone or ''}只留在原卷, 眼前那份 {len(keep)} → "
                 f"{len(new_keep)} 字(①④⑤一行没动, 逐行跟原卷核过)")
        return True

    def build_digest(self, e):
        """一卷归档以后留在眼前的: ①②④⑤原文(五栏卷照搬; 老式卷让模型按行号挑原行, 一字不改) + 目录(模型编, 程序核,
        每行程序补来源指针: 卷号段号 + 归档原卷路径)."""
        _, body = parse_volume(self.vols.text_of(e, self.staged))
        v = e["vol"]
        if e.get("format") == "five_columns" and cols_ok(body):
            keep, how = cols_text(body, KEEP_COLS) + "\n", "五栏卷: ①②④⑤原文照搬"
        else:
            keep, how = self.pick_legacy_keep(e, body), "老式卷: 模型按行号挑原行, 一字没改"
        bad = keep_verbatim_bad(keep, body)
        if bad:
            raise Stop(f"留在眼前的①②④⑤有 {len(bad)} 行不是原卷原行")
        paras = fact_paragraphs(narrative_of(e, body))

        def runner(tag, user):
            try:
                return {"ok": True, "text": self.call(tag, user, effort=self.args.index_effort)}
            except Blocked as ex:
                return self.idx_fallback(tag, user, ex)

        r = make_idx(runner, paras, v, f"{e['start_local']} 至 {e['end_local']}", fix_rounds=self.args.fix_rounds, log=self.log)
        idx = r["idx"]
        self.log(f"卷 {v} 的目录: {r['n_lines']} 行(由{'模型写、程序核过' if r['by'] == 'model' else '程序按段取开头' if r['by'] == 'mech' else '无需目录'}, "
                 f"写了 {r['attempts']} 回, 每行带来源指针 {arch_ptr(v)}), 共 {len(paras)} 段; 留在眼前的①②④⑤ {len(keep)} 字({how}, 逐行跟原卷核过)")
        return {"keep": keep, "idx": idx, "n_lines": r["n_lines"], "keep_how": how, "by": r["by"], "attempts": r["attempts"]}

    def idx_fallback(self, tag, user, why):
        """0.2.43: 目录这步几回都被拦/出错: 换 idx_fallback_model 试一回(只这一步换, 写卷模型不动). 写卷本来就是备用模型时也有路走."""
        alt = getattr(self.args, "idx_fallback_model", None)
        if not alt or str(self.model).split("[")[0] == alt.split("[")[0]:
            return {"ok": False, "error": str(why)}
        keep, self.model = self.model, alt
        self.log(f"{tag} 没成: 目录这一步换 {alt} 试一回(写卷模型还是 {keep})")
        self.detour("目录换模型", f"{tag} 在 {keep} 上几回没成, 目录这一步换 {alt}")
        try:
            return {"ok": True, "text": self.call(tag + "_alt", user, effort=self.args.index_effort)}
        except Blocked as ex:
            return {"ok": False, "error": str(ex)}
        finally:
            self.model = keep

    def pick_legacy_keep(self, e, body):
        lines = body.split("\n")
        v = e["vol"]
        listing = "\n".join(f"〔{i}〕{l}" for i, l in enumerate(lines, 1) if l.strip())
        user = (f"下面是你自己的一卷老回忆（卷 {v}，{e['start_local']} 至 {e['end_local']}），每行前面标了〔行号〕。"
                "这一卷要挪进归档，从里面挑出这四类的行，只挑不改，挑出来的行会原样留在你眼前：\n"
                "1 = 对方纠正过的和对方立的规矩；\n2 = 答应对方的事、对方交代的活、没办完的事；\n4 = 带着对方原话的行；\n"
                "5 = 对方定过的数（日期、数字、名字、地点）。\n一行只放进最合适的那一类；这四类一条都不许漏，"
                "可叙述经过、干活流水的行不挑（它们留在原卷里，目录会指过去）。"
                '只输出一个 JSON：{"1":[行号],"2":[行号],"4":[行号],"5":[行号]}，不要别的字。\n\n' + listing)
        text = self.call(f"keep_v{v}", user, effort=self.args.index_effort)
        try:
            sel = parse_json_reply(text)
        except ValueError:
            raise Stop(f"老式卷 {v} 挑行的回话读不懂")
        out, used = [], set()
        for key, name in (("1", COLS[0]), ("2", COLS[1]), ("4", COLS[3]), ("5", COLS[4])):
            ids = sorted({int(x) for x in (sel.get(key) or []) if str(x).isdigit()
                          and 1 <= int(x) <= len(lines) and lines[int(x) - 1].strip() and int(x) not in used})
            used |= set(ids)
            out.append(name + "（从老式卷原文按行挑出，一字没改）")
            out += [lines[i - 1] for i in ids] or ["本卷无"]
        return "\n".join(out) + "\n"

    def first_line(self):
        if not self.todo_book:
            return None
        s = f"置顶：待办本 {self.todo_book}，没读完不开工"
        return s + (f"；办完的条目在 {self.todo_done}。" if self.todo_done else "。")

    def detour(self, kind, text, need=False):
        """0.2.32 岔路账: 记一行到卷册目录 detours.jsonl(出错不拦)."""
        try:
            self.log(f"岔路[{kind}]: {text}")
            if not getattr(self.args, "dry_run", False):
                vb_cap.detour(self.vols.dir, os.path.basename(self.dir), kind, text, need)
        except Exception:
            pass

    def pointer_filter(self, keep, main_book, stats, cleared_before=False):
        """0.2.32 open_items_pointer: 归档卷眼前那份②里, 在待办正本里对得硬的件换成"→ 正本「原行开头…」"(只改回忆块里这一份); 对得软的原样留, 计入 stats."""
        lines = keep.rstrip("\n").split("\n")
        ci = keep_col_index(lines)
        if ci[1] is None or ci[3] is None or ci[3] < ci[1]:
            return keep
        items = split_items(lines[ci[1] + 1:ci[3]])
        bl, heads = main_book.split("\n"), id_heads(main_book, stop_at_appendix=True)
        out_items, changed, old_n = [], False, 0
        for it in items:
            first = it[0].strip()
            if first == "本卷无" or it[0].startswith(ARCH_NOTE):
                out_items.append(it)
                continue
            hit = vb_cap.pointer_basis(it, main_book, bl, heads)
            if hit:
                out_items.append([vb_cap.pointer_line(it, hit[1])])
                stats["swapped"] += 1
                changed = True
            elif cleared_before:
                old_n += 1
                changed = True
            else:
                out_items.append(it)
                stats["kept"] += 1
        if old_n:
            out_items.append([f"另有 {old_n} 件老卷旧事，待办已清，不再摆（原文在原卷）"])
            stats["old_cleared"] = stats.get("old_cleared", 0) + old_n
        if not changed:
            return keep
        new = lines[:ci[1] + 1] + [l for it in out_items for l in it] + lines[ci[3]:]
        return "\n".join(new) + "\n"

    def weekly_pointer_lines(self, vols, main_book, stats=None):
        """周记④栏: 这几卷②里没办完的件, 对得硬的换指针; 对不上正本的每件只留一行(原行开头十来个字+卷号, 细节翻原卷, 一件不丢). stats 里带 "unmatched" 列表就收集这些件的原文."""
        st = stats if stats is not None else {"swapped": 0, "kept": 0}
        out, bl, heads = [], main_book.split("\n"), id_heads(main_book, stop_at_appendix=True)
        ctx, saved = self.closed2_ctx(), list(getattr(self, "closed2_rows", []) or [])
        for e in self.vols.archived(self.vols.entries):
            if e["vol"] not in vols:
                continue
            keep = self.closed2_filter(e, self.vols.read(e["keep_file"], self.files), ctx)   # 已办/作废的不进④(跟回忆块里摆的口径一样)
            self.closed2_rows = list(saved)
            lines = keep.rstrip("\n").split("\n")
            ci = keep_col_index(lines)
            if ci[1] is None or ci[3] is None or ci[3] < ci[1]:
                continue
            for it in split_items(lines[ci[1] + 1:ci[3]]):
                if it[0].strip() == "本卷无" or it[0].startswith(ARCH_NOTE):
                    continue
                hit = vb_cap.pointer_basis(it, main_book, bl, heads) if main_book else None
                if hit:
                    out.append(f"卷 {e['vol']} " + vb_cap.pointer_line(it, hit[1]))
                else:
                    out.append(f"卷 {e['vol']} " + vb_cap.unmatched_line(it))
                    if "unmatched" in st:
                        st["unmatched"].append((e["vol"], "\n".join(it)))
        return out

    def weekly_step(self):
        """0.2.32 weekly_rollup: 呼吸后台、归档之后: 一回最多写一段周记(整周的卷都已降到只留②和目录、归档满 3 天). 核不过重写一回, 还不过不收、记岔路账; 不拦呼吸."""
        if not getattr(self.args, "weekly_rollup", False) or getattr(self.args, "dry_run", False):
            return
        try:
            idx = vb_cap.weekly_index(self.vols.dir)
            good, bad = vb_cap.weekly_verify(self.vols.dir, idx)
            for b in bad:
                self.detour("周记被动过", b, need=True)
            arch = self.vols.archived(self.vols.entries)
            k = max(0, self.args.archive_full_keep)
            idx_only, _ = eye_idx_only(arch, k, self.args.day_gap_h, self.night_segs())
            ready = vb_cap.weeks_ready(self.vols.entries, set(idx_only), done=set(idx))
            if not ready:
                self.log("周记: 这回没有可收的周")
                return
            week, vols = ready[0]
            wp = getattr(self.args, "weekly_words", None) or os.path.join(os.path.dirname(BIN), "words", "weekly_words.md")
            words = open(wp, encoding="utf-8").read()
            persona = self.load_persona()
            if persona:
                words = "〔我是谁，照这个口吻写〕\n" + persona + "\n\n" + words
            main = self.read_book(self.todo_book, "周记④") if self.todo_book else ""
            ptr = self.weekly_pointer_lines(set(vols), main)
            ents = {e["vol"]: e for e in self.vols.entries}
            row = vb_cap.write_weekly(
                self.vols.dir, week, vols, [ents[v] for v in vols],
                lambda v: self.vols.read(ents[v]["file"], self.files),
                lambda v: self.vols.read(ents[v]["idx_file"], self.files),
                lambda prompt: self.call(f"weekly_{week}", prompt, system=None, effort=getattr(self.args, "write_effort", None)),
                ptr, words, retries=1, log=self.log, run=os.path.basename(self.dir))
            self.log(f"周记 {week}: " + (f"收了, 卷 {vols}, {row['chars']} 字" if row else "没收成(岔路账有记)"))
            self.result["weekly"] = {"week": week, "vols": vols, "ok": bool(row)}
            if row and self.lm_mode() == "recent" and not self.args.no_landmarks:
                star = [l for v in vols for l in self.vols.read(ents[v]["idx_file"], self.files).split("\n")]
                lm = vb_cap.weekly_landmark_lines(star)
                if lm:
                    self.add_landmarks(lm)
                    self.log(f"周记 {week}: 从目录带 ★ 又带她原话的行挑 {len(lm)} 行进情感地标")
        except Exception as ex:
            self.detour("周记写坏", f"周记这一步出错 {type(ex).__name__}: {ex}(不拦呼吸)")

    def rollup_good(self):
        """月记/季记/年记: 开工核 sha, 返回好的 {(档, key): 行}; 被动过的不用、记岔路账. 三个开关都关 = 空."""
        sw = {t: bool(getattr(self.args, vb_rollup.SWITCH[t], False)) for t in vb_rollup.TIERS}
        if not any(sw.values()):
            return {}
        good, bad = vb_rollup.rollup_verify(self.vols.dir)
        for b in bad:
            self.detour("周记被动过", b, need=True)
        return {k: r for k, r in good.items() if sw.get(k[0])}

    def rollup_step(self):
        """月记/季记/年记: 呼吸后台、周记之后: 一回最多收一段(月→季→年先后). 来源 sha 核过才收; 写坏不收、记岔路账; 不拦呼吸."""
        if not getattr(self.args, "weekly_rollup", False) or getattr(self.args, "dry_run", False):
            return
        try:
            sw = {t: bool(getattr(self.args, vb_rollup.SWITCH[t], False)) for t in vb_rollup.TIERS}
            if not any(sw.values()):
                return
            wgood, wbad = vb_cap.weekly_verify(self.vols.dir)
            allidx = vb_rollup.rollup_index(self.vols.dir)
            rgood, rbad = vb_rollup.rollup_verify(self.vols.dir, allidx)
            for b in wbad + rbad:
                self.detour("周记被动过", b, need=True)
            ready = vb_rollup.tiers_ready(self.vols.entries, wgood, rgood, rollup_all=set(allidx), switches=sw, now=getattr(self.args, "rollup_now", None),
                                          settle=getattr(self.args, "rollup_settle_days", None))
            if not ready:
                self.log("月/季/年记: 这回没有可收的")
                return
            tier, key, srcs, vols = ready[0]
            wp = getattr(self.args, f"{tier}_words", None) or os.path.join(os.path.dirname(BIN), "words", vb_rollup.WORDS_FILE[tier])
            words = open(wp, encoding="utf-8").read()
            persona = self.load_persona()
            if persona:
                words = "〔我是谁，照这个口吻写〕\n" + persona + "\n\n" + words
            texts = {k: (vb_cap.weekly_text(self.vols.dir, k) if tier == "monthly" else vb_rollup.rollup_text(self.vols.dir, vb_rollup.SRC_TIER[tier], k)) for k in srcs}
            main = self.read_book(self.todo_book, "月季年记④") if self.todo_book else ""
            ptr = self.weekly_pointer_lines(set(vols), main) if self.todo_book else None   # ④按当下的待办本重算(办完/作废的自然掉), 没有待办本就把来源的④并起来
            row = vb_rollup.write_tier(
                self.vols.dir, tier, key, srcs, vols, self.vols.entries, texts,
                lambda prompt: self.call(f"{tier}_{key}", prompt, system=None, effort=getattr(self.args, "write_effort", None)),
                words, max_chars=vb_rollup.cap_of(tier, key, getattr(self.args, "month_overrides", None)), retries=1, log=self.log, run=os.path.basename(self.dir),
                open_override=ptr)
            lab = vb_rollup.LABEL[tier]
            self.log(f"{lab} {key}: " + (f"收了, 来源 {srcs}, {row['chars']} 字" if row else "没收成(岔路账有记)"))
            self.result["rollup"] = {"tier": tier, "key": key, "sources": srcs, "ok": bool(row)}
        except Exception as ex:
            self.detour("周记写坏", f"月/季/年记这一步出错 {type(ex).__name__}: {ex}(不拦呼吸)")

    def assemble_block(self):
        act = self.vols.active(self.entries)
        arch = self.vols.archived(self.entries)
        sups = self.superseded + self.new_sups
        sup_of = lambda v: [x for x in sups if x["old_vol"] == v]   # noqa: E731
        texts = [apply_superseded(self.vols.text_of(e, self.staged), sup_of(e["vol"])) for e in act]
        k = max(0, self.args.archive_full_keep)
        # 乙: 比最新 K 卷更老的归档卷眼前只留没办完的②和目录; 降级按整夜同进退, 不劈开同一夜
        idx_only, moved = eye_idx_only(arch, k, self.args.day_gap_h, self.night_segs())
        if moved:
            full = [e["vol"] for e in arch if e["vol"] not in idx_only]
            self.log(f"归档卷降级不劈夜: 照最新 {k} 卷算, 线会落在同一夜的两卷中间, 往老的那头挪到不在同一夜的接缝; "
                     f"这回还带①④⑤的归档卷 {full}, 只留没办完的②和目录的 {idx_only}")
        # 0.2.30 archive_toc_keep: 缺省 0 = 每个归档卷都摆目录(字节不变); N>0 = 只有最近 N 个归档卷摆, 更老的换一行指路(②没办完的照留)
        # 0.2.32 周记: 整周的老卷(已降到只留②和目录)在回忆块里只剩一行指到周记; 周记全文摆在归档区最前. 开关关/没有周记 = 一个字不变
        weekly_texts, collapsed = [], set()
        if getattr(self.args, "weekly_rollup", False):
            try:
                good, bad = vb_cap.weekly_verify(self.vols.dir)
                for b in bad:
                    self.detour("周记被动过", b, need=True)
                shown = {}
                for w, r in sorted(good.items()):
                    vs = set(r["vols"])
                    ents = [e for e in arch if e["vol"] in vs]
                    if len(ents) == len(vs) and all(v in idx_only for v in vs):
                        shown[w] = vb_cap.weekly_text(self.vols.dir, w).rstrip() + "\n" + vb_cap.weekly_pointer_line(r)
                        collapsed |= vs
                weekly_texts = list(shown.values())
                rgood = self.rollup_good()
                if rgood and shown:
                    weekly_texts = vb_rollup.display(self.vols.dir, shown, rgood)
            except Exception as ex:
                self.detour("周记被动过", f"拼周记出错 {type(ex).__name__}: {ex}(这回不用周记)", need=True)
                weekly_texts, collapsed = [], set()
        if collapsed:
            idx_only = [v for v in idx_only if v not in collapsed]
            arch = [e for e in arch if e["vol"] not in collapsed]
        no_toc = toc_dropped(arch, ARCHIVE_TOC_KEEP)
        old_lines = ARCHIVE_TOC_OLD_LINES if (no_toc and ARCHIVE_TOC_OLD_LINES > 0) else 0   # 甲案: 只在 archive_toc_keep 也开着时有效
        path_short = bool(ARCHIVE_PATH_SHORT)
        ctx = self.closed2_ctx()
        self.closed2_rows = []
        ptr_stats = {"swapped": 0, "kept": 0}
        use_ptr = bool(getattr(self.args, "open_items_pointer", False)) and bool(ctx["main"])
        cleared_at = str(getattr(self.args, "todo_cleared_at", None) or "")[:10]
        pfilter = (lambda k, e: self.pointer_filter(k, ctx["main"], ptr_stats, bool(cleared_at) and (e.get("end_local") or e.get("start_local") or "9")[:10] < cleared_at)) if use_ptr else (lambda k, e: k)   # noqa: E731
        keeps = [apply_superseded(pfilter(self.closed2_filter(e, self.vols.read(e["keep_file"], self.files), ctx), e), sup_of(e["vol"])) for e in arch]
        idxs = [self.vols.read(e["idx_file"], self.files) for e in arch]

        def render(only):
            return [render_digest(e, keep, idx, self.vols.dir, idx_only=e["vol"] in only, toc=(e["vol"] not in no_toc) or bool(old_lines),
                                  toc_lines=(old_lines if e["vol"] in no_toc else 0), path_short=path_short and i > 0)
                    for i, (e, keep, idx) in enumerate(zip(arch, keeps, idxs))]
        digests = render(idx_only)
        if self.closed2_rows:
            self.log(f"回忆块里归档卷②拿掉已办/作废的 {len(self.closed2_rows)} 件(原卷一字没改, 接回落盘后记进 closed2.jsonl)")
        r = self.recents[-1] if self.recents else None
        recent = (f"{RECENT_TAG}（我自己在写卷 {r['vol']} 时写的一句，截至 {r['upto']}；只说气氛，规矩和红线以人设和①栏为准）{r['text']}"
                  if r else None)
        always, why = vb_cap.always_note(getattr(self.args, "always_note_path", None))
        if why:
            self.detour("小本子超长" if "超过" in why else "小本子超长", why, need=True)
        mind, why = vb_keepin.section(getattr(self.args, "keep_in_mind_path", None))
        if why:
            self.detour("挂心账读不了", why, need=True)
        if use_ptr and ptr_stats["kept"]:
            self.detour("指针对得软", f"归档卷②里 {ptr_stats['kept']} 件在待办正本里对得软或找不到, 原样留着没换(换成指针 {ptr_stats['swapped']} 件)")
        def build():
            return build_block(self.first_line(), self.landmarks_text, digests, texts,
                               self.vols.dir, self.path, recent=recent, n_idx_only=len(idx_only), toc_dropped_vols=no_toc,
                               toc_old_lines=old_lines, path_short=path_short, always=always, weekly=weekly_texts or None, keep_in_mind=mind)
        self.block = build()
        # 0.2.42: 超顶就从最老的、还带①④⑤的归档卷起, 一档一档降成"只留没办完的②和目录"(同一夜的卷同进退); 原卷一字不改
        cap = getattr(self.args, "block_cap_tokens", None)
        demoted = []
        if cap and getattr(self.args, "block_cap_demote", True):
            for keep_k in range(k - 1, -1, -1):
                if est_tokens(self.block) <= int(cap):
                    break
                more, _ = eye_idx_only(arch, keep_k, self.args.day_gap_h, self.night_segs())
                new = [v for v in more if v not in idx_only]
                if not new:
                    continue
                demoted += new
                idx_only = idx_only + new
                digests = render(idx_only)
                self.block = build()
                self.log(f"回忆块超顶 {cap}: 归档卷 {new} 再收一档(只留没办完的②和目录, 原卷一字没改), 现在约 {est_tokens(self.block)} token")
        self.block_info = {"vols": [e["vol"] for e in act], "archived": [e["vol"] for e in arch], "chars": len(self.block),
                           "idx_only": idx_only, **({"toc_dropped": no_toc} if no_toc else {}), **({"toc_old_lines": old_lines} if old_lines else {}), **({"path_short": True} if path_short else {}), "idx_line_moved": moved, "closed2": len(self.closed2_rows), "superseded": len(sups), "recent": bool(r),
                           "body_chars": sum(e["body_chars"] for e in act), "digest_chars": sum(len(d) for d in digests),
                           "landmark_chars": len(self.landmarks_text or ""), "est_tokens": est_tokens(self.block)}
        if demoted:
            self.block_info["cap_demoted"] = demoted
        if cap and self.block_info["est_tokens"] > int(cap):
            self.detour("块超顶", f"回忆块约 {self.block_info['est_tokens']} token, 超过顶 {cap}; 能收的都收了(指针/周记/归档卷降档{demoted or ''}), 不再自动砍, 请本人看", need=True)
        if use_ptr or collapsed or always:
            self.block_info.update(pointer_swapped=ptr_stats["swapped"], old_cleared=ptr_stats.get("old_cleared", 0), weekly_vols=sorted(collapsed), always=bool(always))
        with open(os.path.join(self.dir, "block.txt"), "w", encoding="utf-8") as f:
            f.write(self.block)
        self.log(f"接回的回忆块: 现役 {len(act)} 卷 {self.block_info['vols']}、归档 {len(arch)} 卷 {self.block_info['archived']}"
                 f"(眼前留 {self.block_info['digest_chars']} 字; 其中更老的 {idx_only} 只留没办完的②和目录)、被取代指针 {len(sups)} 处、地标 {self.block_info['landmark_chars']} 字, "
                 f"共 {len(self.block)} 字(约 {self.block_info['est_tokens']} token)")
        self.result.update(block=self.block_info)
        return self.block

    def ready_ok(self):
        return True

    def window_compacted(self):
        """切点定好以后, 会话文件里新长出来的有没有分界线(只读新追加的整行, 不动 self.sess, 后台线程还在用它)."""
        off = getattr(self, "watch_off", None)
        if off is None:
            return False
        try:
            with open(self.path, "rb") as f:
                f.seek(off)
                data = f.read()
        except OSError:
            return False
        end = data.rfind(b"\n")
        if end < 0:
            return False
        self.watch_off = off + end + 1
        for raw in data[:end + 1].splitlines():
            if b'"compact_boundary"' not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if d.get("subtype") == "compact_boundary" and not d.get("isSidechain"):
                return True
        return False

    # —— 接回段 ——
    def graft_lines(self, preserved, pos_summarized, leaf, pre_tokens):
        tmpl = next(self.sess.recs[u] for u in reversed(self.sess.order)
                    if self.sess.recs[u]["type"] in ("user", "assistant") and "common" in self.sess.recs[u])
        common = tmpl.get("common", {})
        b_uuid, s_uuid = str(uuid.uuid4()), str(uuid.uuid4())
        ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        boundary = {
            "parentUuid": None, "logicalParentUuid": leaf, "isSidechain": False, "type": "system",
            "subtype": "compact_boundary", "content": "Conversation compacted", "isMeta": False,
            "timestamp": ts, "uuid": b_uuid, "level": "info", **common,
            "compactMetadata": {
                "trigger": "manual", "preTokens": pre_tokens, "userContext": self.words,
                "messagesSummarized": pos_summarized, "durationMs": self.fork["duration_ms"],
                "preservedSegment": {"headUuid": preserved[0], "anchorUuid": s_uuid, "tailUuid": preserved[-1]},
                "preservedMessages": {"anchorUuid": s_uuid, "uuids": preserved, "allUuids": preserved},
            },
        }
        summary = {
            "parentUuid": b_uuid, "isSidechain": False, "promptId": str(uuid.uuid4()), "type": "user",
            "message": {"role": "user", "content": self.block}, "isCompactSummary": True,
            "summarizeMetadata": {"messagesSummarized": pos_summarized, "userContext": self.words, "direction": "up_to"},
            "uuid": s_uuid, "timestamp": ts, **common,
        }
        blob = (json.dumps(boundary, ensure_ascii=False, separators=(",", ":")) + "\n"
                + json.dumps(summary, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        return blob, b_uuid, s_uuid

    def prepare_graft(self):
        """锁里: 补读尾巴, 重算保留名单. 返回 (blob, 信息, 保留名单)."""
        new = self.sess.read_more()
        if any("cm" in r for r in new):
            raise Stop("开始以后窗自己压过一次(尾巴里有新分界线), 这回不接")
        ch = self.sess.chain()
        head = self.p["head_uuid"]
        if head not in ch:
            raise Stop(f"保留段开头 {head} 不在当前链上")
        pos = ch.index(head)
        if ch[pos - 1] != self.p["cut_uuid"]:
            raise Stop(f"切点变了: 现在保留段前一条是 {ch[pos - 1]}, 后台是切在 {self.p['cut_uuid']}")
        preserved = kept_uuids(self.sess, ch[pos:])
        n_drop = len(ch) - pos - len(preserved)
        if n_drop:
            self.log(f"保留段里 {n_drop} 条会话开场包/用量探针不进保留名单")
        preserved, drop_blob, drop_info = self.apply_drop(preserved, ch[pos:])
        stub_blob, stub_info = b"", None
        if self.p.get("stub"):          # 0.2.29: 接回瘦身(开关开着才有 p["stub"]): 大工具结果/工具图换成存根副本, 名单里换成副本的 uuid
            preserved, stub_blob, stub_info = self.build_stubs(preserved)
        # 后台续档时 CC 可能在切点后补一条只存在于分叉里的记录(如孤儿后台任务通知), 它不在活会话里, 不能进名单
        fk = [u for u in self.fork["fkept"] if u in self.sess.recs]
        extra = [u for u in self.fork["fkept"] if u not in self.sess.recs]
        if extra:
            self.log(f"后台原样留下的组里有 {len(extra)} 条只在分叉里的记录, 不进名单: {[u[:8] for u in extra]}")
        if fk:
            if ch[pos - len(fk):pos] != fk:
                raise Stop("后台原样留下的那一组跟当前链对不上")
            preserved = fk + preserved
            pos -= len(fk)
        nv = next(e for e in self.entries if e["vol"] == self.new_vol)
        if ch[pos - 1] != nv["end"]["uuid"]:
            raise Stop(f"新卷管到的最后一条 {nv['end']['uuid']} 跟保留段前一条 {ch[pos - 1]} 对不上")
        # 不在链上的记录本来就不在上下文里(旧卷的摘要、回退掉的分支), 读档丢了不损失什么;
        # 只有比链上最后一句对话还新的对话不在链上, 才说明叶子找错了 —— 那种不接.
        on = set(ch)
        head_idx = self.sess.recs[preserved[0]]["idx"]
        last_on = max(self.sess.recs[u]["idx"] for u in ch if self.sess.recs[u]["type"] in ("user", "assistant"))
        off = [self.sess.recs[u] for u in self.sess.order if self.sess.recs[u]["idx"] > head_idx and u not in on]
        bad = [r for r in off if r["type"] in ("user", "assistant") and r["idx"] > last_on]
        if bad:
            raise Stop(f"有 {len(bad)} 条比链尾还新的对话不在链上(叶子可能找错), 不接: {[r['uuid'][:8] for r in bad[:5]]}")
        old_dlg = [r for r in off if r["type"] in ("user", "assistant")]
        if old_dlg:
            self.log(f"链外旧对话 {len(old_dlg)} 条(旧卷摘要/回退分支, 本来就不在上下文里): {[r['uuid'][:8] for r in old_dlg[:5]]}")
        pre_tokens, _ = self.sess.last_total(ch)
        blob, b_uuid, s_uuid = self.graft_lines(preserved, pos - 1, ch[-1], pre_tokens)
        blob = stub_blob + drop_blob + blob          # 存根副本排在分界线和回忆块前面, 文件最后两行仍是分界线 + 回忆块
        info = {"new_records": len(new), "chain": len(ch), "preserved": len(preserved), "summarized": pos - 1,
                "fork_only_dropped": len(extra),
                "offchain_other": len(off), "pre_tokens": pre_tokens, "boundary": b_uuid, "summary_uuid": s_uuid,
                "bytes": len(blob), "leaf": ch[-1]}
        if stub_info:
            info["stub"] = stub_info
        if drop_info:
            info["drop"] = drop_info
        return blob, info, preserved

    # —— 0.2.35 接回时按名单删 ——
    def drop_list_path(self):
        return getattr(getattr(self, "args", None), "drop_list", None)

    def drop_set(self):
        """名单上的 uuid 集合(给写新卷挡素材用). 没有名单/读不懂 = 空."""
        path = self.drop_list_path()
        if not path:
            return set()
        spec, err = vb_drop.load_list(path)
        if err:
            self.log(f"名单读不了, 这回不按名单删: {err}")
            return set()
        return set(spec["uuids"]) if spec else set()

    def apply_drop(self, preserved, chain_tail):
        """名单上在保留段里的几条拿掉, 第一处换成一条存根. 返回 (新名单, 存根那一行的字节, 信息). 任何一处对不上 = 整份不动(记岔路)."""
        path = self.drop_list_path()
        if not path:
            return preserved, b"", None
        spec, err = vb_drop.load_list(path)
        if err or not spec:
            if err:
                self.detour("drop_list", err)
            return preserved, b"", None
        new, info, why = vb_drop.plan(self.sess, preserved, spec)
        if info["skipped"]:
            self.log(f"名单上有 {len(info['skipped'])} 条不在这回的保留段里(已处理过或在更早的部分), 跳过")
        if new is None:
            if why:
                self.detour("drop_list", f"名单这回没动: {why}")
            else:
                self.log("名单上的记录一条都不在这回的保留段里, 没东西要删")
            return preserved, b"", None
        n = info["n"]
        text = spec["stub_text"] or vb_drop.DEFAULT_STUB.format(n=n)
        tmpl = next(self.sess.recs[u] for u in reversed(self.sess.order)
                    if self.sess.recs[u]["type"] in ("user", "assistant") and "common" in self.sess.recs[u])
        su, line = vb_drop.stub_line(tmpl.get("common", {}), info["first"], text, n)
        out = [su if u is None else u for u in new]
        try:
            est, _ = token_estimates([self.sess.recs[u] for u in chain_tail])
            tk = {u: e for u, e in zip(chain_tail, est)}
            saved = int(sum(tk.get(u, 0) for u in info["dropped"]) - est_tokens(text))
        except Exception:
            saved = None
        info = {"records": n, "stub_uuid": su, "stub_text": text, "skipped": len(info["skipped"]), "est_tokens_saved": saved,
                "dropped": info["dropped"]}
        self.log(f"按名单删: 保留段里 {n} 条换成一行存根 {su[:8]}, 少约 {saved} token(估); 原件还在会话文件里, 只是不在链上")
        return out, line.encode("utf-8"), info

    def build_stubs(self, preserved):
        """0.2.29: 保留名单里带大 tool_result / 工具图的记录各做一份存根副本(vb_stub.stub_record), 返回 (换好的名单, 副本那几行的字节, 统计).
        只碰 user 记录里的 tool_result 块; 通话工具的结果不碰; 别的记录(对方的话、我的话、对方发的图)原样留在名单里, 一个字节不动.
        副本的 parentUuid 接名单里它前面那条(读档时 CC/插件都按名单重接, 这里只是让每行自己说得通); 副本排在分界线前面追加."""
        p = vb_stub.Params.load(self.p["stub"])
        backup = self.result.get("backup") or self.path
        bsize = self.result.get("backup_size") if self.result.get("backup") else None
        out, rows, saved_chars, n_txt, n_media = [], [], 0, 0, 0
        prev = None
        with open(self.path, "rb") as f:
            for u in preserved:
                r = self.sess.recs.get(u)
                if r is None:                    # 0.2.35: 名单删换上的存根占位(新记录, 不在旧会话里), 原样放过
                    out.append(u)
                    prev = u
                    continue
                new = None
                newer = bool(bsize) and r["off"] + r["len"] > bsize     # 原件是备份之后才写进会话的: 备份里没有它, 存根里"原件在备份第 N 条"会指空, 不换存根, 原样留着
                if r.get("trs") and r["type"] == "user" and not r.get("stub_of") and not newer:
                    d = self.sess.record(u)
                    skip = [n in HER_CALL_TOOLS for n in (r.get("tools") or [])] if HER_CALL_TOOLS else ()
                    f.seek(r["off"])
                    new, st = vb_stub.stub_record(d, p, backup, r["idx"] + 1, vb_stub.line_sha(f.read(r["len"])), skip,
                                                media_chars=lambda m: len(json.dumps(_strip_media(m), ensure_ascii=False)))
                if new is None:
                    out.append(u)
                    prev = u
                    continue
                new["parentUuid"] = prev if prev else d.get("parentUuid")
                rows.append(json.dumps(new, ensure_ascii=False, separators=(",", ":")) + "\n")
                out.append(new["uuid"])
                prev = new["uuid"]
                saved_chars += st["chars_before"] - st["chars_after"]
                n_txt += st["text_blocks"]
                n_media += st["media"]
        blob = "".join(rows).encode("utf-8")
        info = {"records": len(rows), "text_blocks": n_txt, "media": n_media, "chars_saved": saved_chars, "bytes": len(blob),
                "params": self.p["stub"], "backup": backup}
        self.log(f"接回瘦身: {len(rows)} 条记录换了存根副本(文字块 {n_txt} 个、图 {n_media} 张), 少约 {saved_chars} 字(估约 {int(saved_chars * p.ratio)} token); "
                 f"副本 {len(blob)} 字节排在分界线前面, 原件在 {backup}")
        return out, blob, (info if rows else None)

    def check_prefix(self, size_now):
        """追加前: 会话文件开头(备份那么长)跟备份 sha 一字节不差; 顺手算出整份 sha, 万一要恢复拿来对."""
        bsize, bsha = self.result.get("backup_size"), self.result.get("backup_sha256")
        if not bsize or not bsha:
            return False, None, "没有开始时的备份记录"
        if size_now < bsize:
            return False, None, f"会话文件({size_now} 字节)比开始时的备份({bsize} 字节)还短"
        h1, h2 = hashlib.sha256(), hashlib.sha256()
        with open(self.path, "rb") as f:
            left = bsize
            while left > 0:
                b = f.read(min(1 << 22, left))
                if not b:
                    break
                h1.update(b)
                h2.update(b)
                left -= len(b)
            left = size_now - bsize
            while left > 0:
                b = f.read(min(1 << 22, left))
                if not b:
                    break
                h2.update(b)
                left -= len(b)
        if h1.hexdigest() != bsha:
            return False, None, "会话文件开头那部分跟开始时的备份对不上(被改写过)"
        return True, h2.hexdigest(), ""

    def verify_graft(self, info, preserved, size_after, extra=None):
        """追加后整份重新解析: 最后两行是刚写的分界线和回忆块, 回忆块内容一字不差, 分界线里的保留名单跟算好的一样,
        名单里每条都在文件里, 从名单最后一条往回走 = 分界线 + 回忆块 + 名单(首尾都对).
        extra: 试跑用, 文件不动, 把要追加的两行在内存里接在文件后面一起解析."""
        bad = []
        if extra is None and os.path.getsize(self.path) != size_after:
            bad.append("文件大小跟刚写完时不一样")
        try:
            s2 = Session(self.path, extra=extra or b"")
        except Exception as ex:  # 整份读不通 = 坏了
            return bad + [f"整份解析出错 {type(ex).__name__}: {str(ex)[:120]}"]
        if s2.order[-2:] != [info["boundary"], info["summary_uuid"]]:
            bad.append("文件最后两条不是刚追加的分界线和回忆块")
            return bad
        bd, sm = s2.record(info["boundary"]), s2.record(info["summary_uuid"])
        pm = (bd.get("compactMetadata") or {}).get("preservedMessages") or {}
        if pm.get("uuids") != preserved or pm.get("anchorUuid") != info["summary_uuid"]:
            bad.append("分界线里的保留名单跟算好的不一样")
        if sm.get("parentUuid") != info["boundary"] or not sm.get("isCompactSummary"):
            bad.append("回忆块没挂在分界线下面")
        content = (sm.get("message") or {}).get("content")
        if not isinstance(content, str) or sha256_text(content) != sha256_text(self.block):
            bad.append("回忆块内容跟拼好的不一样")
        miss = [u for u in preserved if u not in s2.recs]
        if miss:
            bad.append(f"保留名单里 {len(miss)} 条在文件里找不到")
        ch = s2.chain(leaf=preserved[-1])
        want = [info["boundary"], info["summary_uuid"]] + preserved
        if ch != want:
            bad.append(f"从名单最后一条往回走, 链不是 分界线+回忆块+名单(走到 {len(ch)} 条, 应 {len(want)} 条; "
                       f"首 {ch[:1] == want[:1]} 尾 {ch[-1:] == want[-1:]})")
        if info.get("stub"):       # 0.2.29: 每条存根副本指向的原件都在、行字节 sha 对得上(备份里同一位置的字节也一样)
            bad += s2.check_stubs(preserved, (info["stub"] or {}).get("backup"))
        return bad

    def undo_append(self, size_before, size_after, pre_sha):
        """接回校验没过: 文件没被别人接着写的话, 截回追加前的长度, 再核整份 sha 跟追加前一样."""
        if os.path.getsize(self.path) != size_after:
            self.log("文件在追加以后又被写过, 不敢截, 原样留着等人看")
            return False
        os.truncate(self.path, size_before)
        h = hashlib.sha256()
        with open(self.path, "rb") as f:
            for b in iter(lambda: f.read(1 << 22), b""):
                h.update(b)
        ok = h.hexdigest() == pre_sha
        self.log(f"删掉刚追加的两行: 截回 {size_before} 字节, sha {'跟追加前对上' if ok else '对不上!'}")
        if ok:
            self.grafted = False
        return ok

    # —— 试跑(--dry-run): 只读走完开始段和接回段, 各道围栏拿这一段真原话自检 ——
    def old_note(self):
        v = self.archive_plan
        if not v:
            return "一字没动"
        return (f"一字没动；最老的卷 {'、'.join(map(str, v['pick']))} 整卷挪进了归档（原文一字没改，眼前留①②④⑤和目录）"
                + (f"；更老的归档卷 {'、'.join(map(str, v['slimmed']))} 的②栏只留没办完的" if v.get("slimmed") else ""))
