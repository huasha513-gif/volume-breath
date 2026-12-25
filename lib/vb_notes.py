#!/usr/bin/env python3
"""呼吸递给窗的纸条: 哪一张叫什么名字、文案从哪取、长度怎么守, 都在这一处.

文案一张一个文件: <notes_dir>/<名字>.txt(缺省 = 插件自带 words/notes/, 都是一句话的通用版; 各家可以指到自己的一份).
文件里用 {名字} 占位, render 时填数. 守法(写进测试): ONE_LINE 里的那几张填完数必须是一行、不超过 ONE_LINE_MAX 字;
别的几张不许比 limits.json 里记的字数长(谁往纸条里加话, 测试当场红: 加一句就得减一句).
"""
import json
import os
import re

LIB = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DIR = os.path.join(os.path.dirname(LIB), "words", "notes")

# 统一的名字: 什么时候递
KINDS = {
    "start_audit": "到点、后台开始写(会派兵查漏的窗: 先整理待办、报整理好了、跟对方逐条过、对方说接吧才放行)",
    "start_plain": "到点、后台开始写(没有派兵查漏的窗: 同上, 少了报整理好了这一步)",
    "graft_soon": "放行了、马上要接(请停在空闲)",
    "done": "接回并核过了",
    "forced_back": "撞线/撞墙被直接接回的, 接回后附在【呼吸·完成】前面(提醒窗第一句先自己跟对方说一声)",
    "fail": "这回停了",
    "fallback": "过了兜底线、人还没放行",
    "graft_stop": "0.2.47 等窗说完等到顶了: 叫它停一下",
    "fallback_replied": "0.2.47 过了兜底线但对方回过话: 照实写",
    "reach_late": "0.2.41 一上来就过了兜底线、还没找过人: 先叫窗去找, 等几分钟再兜底",
    "reach1": "找人第一步(报整理好了后 15 分钟对方没说话)",
    "reach2": "找人第二步(再 15 分钟; 能打电话就打电话)",
    "reach_ask": "对方回过话但没说可以接, 对方最后一句后 15 分钟没再说话(0.2.15: 叫窗轻轻问一句能不能接, 最多再来两张; 不发短信不打电话)",
    "memo_ready": "回忆写好了且没派核账兵(派了兵的由 audit_back/audit_fail 合着说): 递「待办列给对方+问同意」那一张; 有兵的不递(0.2.17)",
    "todo_remind": "卷写好了、窗还没报整理好(兜底网·提醒, 递一次)",
    "todo_spawned": "窗仍没报、程序已替窗起了核账兵(兜底网)",
    "todo_auto": "没有待办本、程序自动建了两本",
    "todo_migrated": "0.2.38 老样子的待办本自动升成了滚动本(放在【呼吸·开始】最前面)",
    "todo_migrate_fail": "0.2.38 老样子的待办本没迁成, 原样留着(放在【呼吸·开始】最前面)",
    "books_busy": "要起核账兵时这两本被另一个会话的兵握着(写入锁), 先等(递一次)",
    "audit_back": "核账兵交回(0.2.17: 兼是「待办列给对方+说查漏结果和处置+问同意」那一张, 只说一次)",
    "audit_fail": "核账兵没起成/没跑完(0.2.17: 兼是「待办列给对方+拿不准怎么处理+问同意」那一张, 只说一次)",
    "audit_back_forced": "撞线/撞墙直接接回后核账兵才交回(0.2.19: 不问同意不放行, 改成「这回没对过待办, 现在列给对方、问有没有要补的」)",
    "audit_fail_forced": "撞线/撞墙直接接回后核账兵没跑成(0.2.19: 同上口径)",
    "gap": "接回后对账有漏记",
    "health": "0.2.25 体检: 程序自己查出不对劲的(归档连着没归成/现役卷太多/思考块虚占/归档时有②对不上账), 放在【呼吸·完成】最前面",
    "health_usage": "0.2.25 体检: 接回后头一次真请求的用量比估的多太多或超过目标上限(窗回了话才量得到, 另递一张)",
    "unverified": "接回了但没核到用量降",
}
ONE_LINE = ("forced_back", "reach_late", "graft_stop", "fallback_replied", "reach1", "reach2", "reach_ask", "fail", "todo_remind", "todo_spawned", "books_busy", "gap", "unverified", "fallback")
ONE_LINE_MAX = 120
CARD = False    # 0.2.47: 配了 todo_card_cmd(表由程序发给对方)
CARD_LINE = "（整张待办表程序会自己发到对方页面，你不用整张贴，只指要说的那几行。）"
HUMAN = None   # 0.2.13: 配置 human_label; 纸条文案里的"对方"填完数后换成它(None/"对方" = 不换)
DEFAULT_HUMAN = "对方"


class _Keep(dict):
    def __missing__(self, k):
        return "{" + k + "}"


OLD_NAMES = {"start": "start_audit"}   # 旧名: 自带文案目录里有旧名文件就用它, 没有就落到新名


def template(kind, notes_dir=None):
    if kind not in KINDS and kind not in OLD_NAMES:
        raise KeyError(f"没有这张纸条: {kind}")
    for name in ((kind, OLD_NAMES[kind]) if kind in OLD_NAMES else (kind,)):
        for d in (notes_dir, DEFAULT_DIR):
            if not d:
                continue
            p = os.path.join(d, name + ".txt")
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as f:
                    return f.read().rstrip("\n")
    raise FileNotFoundError(f"纸条 {kind} 的文案文件不在({notes_dir or DEFAULT_DIR})")


def render(kind, notes_dir=None, **kw):
    """填好数的纸条正文(没给的占位原样留着, 好一眼看出漏填). 配了称呼(HUMAN)的, 文案里的"对方"换成它."""
    raw = template(kind, notes_dir)
    text = raw.format_map(_Keep(kw))
    if CARD and "{view}" in raw:
        text += "\n" + CARD_LINE
    if HUMAN and HUMAN != DEFAULT_HUMAN:
        text = text.replace(DEFAULT_HUMAN, HUMAN)
    return text


# —— 0.2.22: 写回忆用的是哪一版摘要词, 跟插件自带的比 ——
BUNDLED_WORDS = os.path.join(os.path.dirname(LIB), "words", "summary_words.md")
WORDS_VER_RE = re.compile(r"v\d+(?:\.\d+)*")   # 跟 core.Run.prepare_write 认版本的写法一致: 文件名 + 内容前 400 字里头一个 v 几
UNKNOWN_VER = "版本不详"


def detect_words_version(path):
    """从摘要词文件名和内容前 400 字认出 v 几(同 core 写进 run.log 的那个); 认不出/读不到 = "版本不详"."""
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as f:
            head = f.read(400)
    except (OSError, TypeError):
        head = ""
    m = WORDS_VER_RE.search(os.path.basename(str(path or "")) + " " + head)
    return m.group(0) if m else UNKNOWN_VER


def _ver_key(v):
    nums = [int(x) for x in re.findall(r"\d+", v or "")]
    while nums and nums[-1] == 0:
        nums.pop()
    return tuple(nums)


def words_version_info(words_path, version=None, bundled_path=None):
    """写回忆用的摘要词 vs 插件自带的 → dict(version, path, bundled_version, bundled_path, differs).
    version 缺省 = 从文件认; 给了就用给的(core 里配置 words_version 覆盖过的). 自带版认不出 = 比不了, differs=False."""
    bundled_path = bundled_path or BUNDLED_WORDS
    ver = version or detect_words_version(words_path)
    bver = detect_words_version(bundled_path)
    differs = bver != UNKNOWN_VER and (ver == UNKNOWN_VER or _ver_key(ver) != _ver_key(bver))
    return {"version": ver, "path": str(words_path), "bundled_version": bver, "bundled_path": bundled_path, "differs": differs}


def words_warning(info):
    """版本不一样时那一句(一样/比不了 = 空串)."""
    if not info["differs"]:
        return ""
    if info["version"] == UNKNOWN_VER:
        return f"⚠️ 插件自带的是 {info['bundled_version']}，你这份认不出版本号（配置单可能没跟上），要换就改 config 的 words"
    return f"⚠️ 插件自带的是 {info['bundled_version']}，你的配置单没跟上，要换就改 config 的 words"


def words_version_sentence(info):
    return f"这回写回忆用的是 摘要词 {info['version']}（文件 {info['path']}）"


def words_version_note(words_path, version=None, bundled_path=None):
    """接回纸条(【呼吸·完成】)最前面加的一两行(带换行结尾). 头一行以【呼吸·完成】起头: 程序递的纸条靠这个头不被当成人说的话."""
    info = words_version_info(words_path, version, bundled_path)
    out = "【呼吸·完成】" + words_version_sentence(info) + "\n"
    w = words_warning(info)
    return out + (w + "\n" if w else "")


def problems(kind, text, limits=None):
    """这张纸条守不守法 → 问题列表(空 = 守法)."""
    bad = []
    if kind in ONE_LINE:
        if "\n" in text.strip():
            bad.append(f"{kind} 必须是一行")
        if len(text) > ONE_LINE_MAX:
            bad.append(f"{kind} {len(text)} 字, 超过 {ONE_LINE_MAX}")
    lim = (limits or {}).get(kind)
    if lim and len(text) > lim:
        bad.append(f"{kind} {len(text)} 字, 比记下的上限 {lim} 长(加一句就得减一句)")
    return bad


def load_limits(notes_dir=None):
    """字数上限表跟着文案走: 指了自己的文案目录就只认那个目录里的 limits.json(没有 = 不设上限), 不拿通用版的上限去量别家的文案."""
    p = os.path.join(notes_dir or DEFAULT_DIR, "limits.json")
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}
