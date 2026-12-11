#!/usr/bin/env python3
"""分卷呼吸的流程规矩: 写在这一处, 各种跑法(钩子+后台进程、常驻进程每几秒看一眼、别的壳)都问这里, 不各写各的。

这里只有判断, 不碰会话文件、不碰终端、不发任何东西: 给它"现在的事实", 它答"该不该 / 下一步是什么"。
怎么递纸条、怎么知道人回话了、怎么提醒人, 是各处"接法"的事。

一回呼吸的次序(定死的, 各处一样):
  1. 到点: 后台开始写新卷; 同时告诉窗"开始了"。
  2. 窗先自己把待办整理好(补漏、办完的挪走), 整理完报一声"整理好了"(todo_done 信号)。
  3. 这时才把整理好的单子给人看; 找人的钟从这一刻起算(reach_clock)。
  4. 配了核账兵的: 兵在"整理好了"之后起, 兜底再查一遍; 接回前等兵收完。
     窗忘了报"整理好了"的兜底网(todo_net_step, 看动静): 卷写好、待办本和窗/人都安静 N 分钟还没报 → 提醒一次; 提醒后又安静 N 分钟仍没报 → 程序替窗起兵、找人的钟从这一刻算。
  5. 放行(released): 人明说可以接了(says_go), 或窗自己判断人同意了给放行信号; 一级一级找过人都没回, 窗把单子自己捋完也可以给放行信号。
     卷写好 + 放行了 + 窗空闲 → 接回。到强制线(force)不等放行。
  6. 接回后不往窗里敲任何命令去量用量; 等下一次真请求的用量来核成败(graft_verdict)。
"""
import re

# ───────────── 人说的"可以接了" ─────────────
GO_WORDS = r"接吧|接线吧|可以接|去接|接回吧|接上吧|你接|接线去|(?:好|行|嗯|ok)[，,。！!\s]{0,3}接"
NO_WORDS = r"别接|不接|不要接|先别|等.{0,2}再接|还没|等一下|等等"
GO_RE = re.compile(GO_WORDS, re.I)
NO_RE = re.compile(NO_WORDS)


def says_go(text, go_re=None, no_re=None):
    """这句话是不是明说"可以接了": 有放行的字、且没有"别接/先别/等一下"这类字。"""
    t = text or ""
    return bool((go_re or GO_RE).search(t)) and not (no_re or NO_RE).search(t)


def signal_valid(signal_at, started_at, slack=1.0):
    """放行/整理好了的信号只认这回呼吸开始以后给的(上回剩下的旧信号不算)。"""
    return signal_at is not None and started_at is not None and signal_at >= started_at - slack


def released(*, started_at, self_at=None, go_at=None, force=False):
    """放没放行 → (bool, 缘由)。self_at: 窗自己给放行信号的时刻; go_at: 人明说可以接了的时刻; force: 到强制线了。"""
    if force:
        return True, "到强制线"
    if signal_valid(go_at, started_at):
        return True, "人明说可以接了"
    if signal_valid(self_at, started_at):
        return True, "窗给了放行信号"
    return False, ""


# ───────────── 找人: 钟从哪刻起、到哪一级 ─────────────
REACH_STEPS_S = (900.0, 900.0)       # 起算后多久第一级(第一次提醒那一步)、第一级后再多久第二级(第二次提醒那一步)
REACH_NOTE_RETRY_S = 60.0            # 纸条没递进窗隔多久再试
REACH_NOTE_TRIES = 3                 # 每一级最多试几次, 都没递进就放过这一级
REACH_ASK_MAX = 2                    # 0.2.15: 对方回过话但没说可以接: 从对方最后一句起安静这么久(同第一级间隔)就递一张"轻轻问一句"的纸条, 最多这么多张


def reach_clock(mode, *, started_at=None, ready_at=None, todo_done_at=None):
    """找人的钟从哪刻起算; 还没到起算的时候返回 None。
    "todo_done": 窗报"整理好了"那一刻(这时才把单子给人看, 所以从这里算); "ready": 卷写好那一刻; "start": 呼吸开始那一刻。"""
    return {"todo_done": todo_done_at, "ready": ready_at, "start": started_at}.get(mode, ready_at)


class Reach:
    """一级一级找人的钟。只管"现在该递第几张纸条", 递的事接法自己做, 做完回来告诉它 sent()/missed()。
    stage: 0 还没找过 / 1 第一级递过了 / 3 不再往上推(人回话了、像在睡、或两级都递过了)。"""

    def __init__(self, steps=REACH_STEPS_S, retry_s=REACH_NOTE_RETRY_S, tries=REACH_NOTE_TRIES):
        self.steps, self.retry_s, self.tries = tuple(steps), retry_s, tries
        self.stage, self.t1 = 0, None
        self._try = {"level": 0, "n": 0, "t": 0.0}
        self.stopped_why = None
        self.replied_once, self.asks, self.t_ask = False, 0, None

    def due(self, now, clock_start, *, replied=False, asleep=False, last_spoke=None):
        """返回 1 / 2 = 现在该递第几级的纸条(短信、电话那两级, 只在对方从头到尾没回过时才走); "ask" = 对方回过话、还没放行、
        从对方最后一句(last_spoke)起安静满第一级间隔, 递一张叫窗轻轻问一句能不能接的纸条(最多 REACH_ASK_MAX 张, 间隔同); None = 现在不用。
        没给 last_spoke 的(老接法)人回话了 → 停在 3, 不再推; 像在睡 → 停在 3。"""
        if self.stage >= 3 or clock_start is None:
            return None
        if replied:
            if last_spoke is None:
                self.stage, self.stopped_why = 3, "回话了"
                return None
            self.replied_once = True
            if self.asks >= REACH_ASK_MAX:
                self.stage, self.stopped_why = 3, "回过话, 轻轻问过 %d 回" % self.asks
                return None
            base = max(last_spoke, self.t_ask or 0.0)
            if now - base < self.steps[0]:
                return None
            if asleep:
                self.stage, self.stopped_why = 3, "像在睡, 不吵"
                return None
            if self._try["level"] != "ask":
                self._try = {"level": "ask", "n": 0, "t": 0.0}
            if now - self._try["t"] < self.retry_s:
                return None
            return "ask"
        if self.replied_once:
            return None
        if self.stage == 0 and now - clock_start >= self.steps[0]:
            level = 1
        elif self.stage == 1 and now - self.t1 >= self.steps[1]:
            level = 2
        else:
            return None
        if asleep:
            self.stage, self.stopped_why = 3, "像在睡, 不吵"
            return None
        if self._try["level"] != level:
            self._try = {"level": level, "n": 0, "t": 0.0}
        if now - self._try["t"] < self.retry_s:
            return None
        return level

    def sent(self, level, now):
        """这一级递进去了。"""
        if level == "ask":
            self.asks += 1
            self.t_ask = now
            self._try = {"level": 0, "n": 0, "t": 0.0}
            return
        if level == 1:
            self.stage, self.t1 = 1, now
        else:
            self.stage, self.stopped_why = 3, "两级都找过了"

    def missed(self, level, now):
        """这一级这一次没递进去(窗忙/框里有草稿)。试满次数就放过这一级。返回 True = 放过了。"""
        self._try["n"] += 1
        self._try["t"] = now
        if self._try["n"] >= self.tries:
            self.sent(level, now)
            return True
        return False

    def exhausted(self):
        """两级都找过(或放过)了、人还是没回: 窗把单子自己捋完可以自己放行。"""
        return self.stage >= 3 and self.stopped_why == "两级都找过了"


# ───────────── 兜底网: 窗忘了报"整理好了" ─────────────
TODO_NET_QUIET_S = 300.0             # 安静多久才动: 回忆写好后(或递了提醒后), 待办本、窗、人都这么久没动静(默认 5 分钟, 各处可配)


def todo_net_step(*, started_at, ready_at, todo_done_at, now, audit_on, reminded_at=None, spawned=False,
                  quiet_s=TODO_NET_QUIET_S, book_mtime=None, last_talk_at=None, busy=False):
    """窗忘了报"整理好了"时核账兵和找人的钟不能一直卡着(改成"看动静": 回忆常常比捋账先写好, 按"写好"那刻催太早)。
    每拍问一次, 答该做哪一步。只看几个时间, 不看聊天内容:
      ready_at      回忆写好的时刻;  book_mtime  窗的待办正本最后一次被改的时刻;
      last_talk_at  窗和人最后一次说话的时刻(最后一条来话/回话/会话文件最后一次长);  busy  窗这会儿正在跑一轮
      "remind" = 回忆写好了、窗没报整理好、而且 回忆写好后 + 待办本 + 窗/人 都安静满 quiet_s: 递一张提醒(调用方记 reminded_at, 只递一次);
      "spawn"  = 提醒递过以后又安静满 quiet_s 仍没报: 程序替窗起核账兵, 找人的钟从这一刻起算(todo_done_at=现在), 并递一张纸条
                 告诉窗兵已起、兵回来前先别改两本账; 起兵后调用方记 spawned, 这回不再问;
      None     = 现在不用做: 不配核账兵 / 卷没写好 / 窗已报了(上回的旧信号不算) / 兵已起过 / 窗正在跑一轮 / 还没安静够
                 (中间待办本又被改了、或窗/人又说话了, 钟自然重新数)。
    次序不变: 窗先自己整理、兵是兜底不是替窗先对。"""
    if not audit_on or spawned or ready_at is None or signal_valid(todo_done_at, started_at):
        return None
    if busy:
        return None
    since = max(t for t in (ready_at, reminded_at, book_mtime, last_talk_at) if t is not None)
    if now - since < quiet_s:
        return None
    return "spawn" if reminded_at is not None else "remind"


# ───────────── 兜底线 / 强制线 ─────────────
def line_due(tokens, line, noted=False):
    """用量到没到某条线(line 为空 = 没设这条线)。noted: 这条线的事这回做过了就不再报。"""
    return bool(line) and tokens is not None and tokens >= line and not noted


# ───────────── 接回成没成 ─────────────
def graft_verdict(pre, post, *, est_written=0, new_vol_tokens=0, mode="expect", ratio=0.9, share=0.5, min_net=20000, packs_removed=None):
    """接回后第一次真请求的用量 post, 对接回前的 pre → (结论, 说明)。结论: "ok" 接上了 / "fail" 没接上 / "unsure" 接没接上从用量看不出 /
    None 还没等到真请求。
    老尺(post 降到 pre×ratio 以下)过了就算成。没过再看预计量(mode="expect"): 写成卷的那段约 est_written、换回来的新卷约 new_vol_tokens,
    净该降 net; 实降到 net 的 share 以上算成(固定包袱重的窗真降了也到不了 pre 的九成以下, 只用老尺会错判)。
    两种情况从用量判不了, 给 "unsure"(不记失败, 请人看一眼): 净该降的本来就很小(< min_net); 或这回一份旧开场包都没拿走
    (packs_removed == 0), 接回后系统却要新贴一份, 真接上了用量也未必降。packs_removed=None = 不知道/不适用, 不看这一条。
    mode="ratio" = 只用老尺。没有估量(est_written 为空)也只用老尺。pre 量不到: 有真请求就算成(读档读上了)。"""
    if not post:
        return None, "还没有真请求"
    if not pre:
        return "ok", f"接回前的用量量不到, 接回后第一次真请求 {post}"
    if post < pre * ratio:
        return "ok", f"接回前 {pre}, 第一次真请求 {post}, 降到了 {ratio:.0%} 以下"
    if mode != "expect":
        return "fail", f"接回前 {pre}, 第一次真请求 {post}(老尺: 降到 {ratio:.0%} 以下才算)"
    if not est_written:      # 没有估量可用(老口令、手动起的): 只有老尺, 老尺没过就是没成
        return "fail", f"接回前 {pre}, 第一次真请求 {post}(没有估量可用, 老尺: 降到 {ratio:.0%} 以下才算)"
    net = (est_written or 0) - (new_vol_tokens or 0)
    say = f"接回前 {pre}, 第一次真请求 {post}, 实降 {pre - post}, 该净降约 {net}"
    if packs_removed == 0:
        return "unsure", say + "; 这回没有旧开场包可拿走、接回后却新贴了一份, 从用量看不出"
    if net < min_net:
        return "unsure", say + f"; 该降的本来就不到 {min_net}, 从用量看不出"
    return ("ok" if (pre - post) >= net * share else "fail"), say


# ───────────── 滚动补卷: 写好到接回之间新涨的补成下一卷 ─────────────
def recut_due(tokens, *, cut_tokens, est_written, new_vol_tokens, start, step, margin, next_try=0, force=False):
    """便宜预判: 比上一个切点那刻多涨了 step, 或预计接回后高过落地目标(start − margin), 就该补一卷。force: 到兜底线那一拍直接试一回。"""
    if tokens is None:
        return False
    if force:
        return True
    if tokens < next_try:
        return False
    land = tokens - est_written + new_vol_tokens
    return tokens - cut_tokens >= step or land >= start - margin


def recut_keep_target(kept_now, land, *, start, margin, keep, keep_min, shrink=False):
    """补卷这一刀留多少原话。缺省不把保留量收到定好的 keep 以下(shrink=True 才许收到 keep_min)。"""
    need = max(0, land - (start - margin))
    floor = keep_min if shrink else max(keep_min, keep)
    return int(max(floor, min(keep, kept_now - need)))


def recut_allowed(kept_now, moved, *, keep, min_move, shrink=False):
    """选好切点后再核一遍: 能当开头的地方是一格一格的, 这一格切下去留着的掉到 keep 以下(且不许收)就这回不补; 挪得太少也不补。
    返回 (bool, 缘由)。"""
    if not shrink and kept_now - moved < keep:
        return False, f"切下去只剩约 {int(kept_now - moved)}, 低于定好的保留量 {keep}"
    if moved < min_move:
        return False, f"能往后挪的只有约 {int(moved)}, 不值得补"
    return True, ""


# ───────────── 写失败以后 ─────────────
def retry_after_fail(fails, *, backoff_s, max_fails, blocked=False, blocked_backoff_s=3600.0):
    """这回没写成: 隔多久再试; 连败到 max_fails 就不再自己试(返回 None)。被接口拦下的隔久一点。"""
    if max_fails and fails >= max_fails:
        return None
    return blocked_backoff_s if blocked else backoff_s
