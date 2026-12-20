#!/usr/bin/env python3
"""0.2.31 待递队列: 纸条从输入框递不进去(窗在忙 / 框里有人的草稿)时, 改走 Claude Code 自己的钩子——
下一次钩子醒来(PostToolUse 每个工具之后 / UserPromptSubmit 她下一句话 / Stop 一轮结束)把纸条当 additionalContext 带进模型那一轮.
窗忙也能送到, 不靠往输入框里打字; 两条路互不重复: 同一张纸条谁先"领"(原子改名)谁递, 另一边看见已被领走就不再递.

目录: <状态目录>/<会话号>.mailbox/
  pending/      等着递的(一张一个 json: text / expires / silent_since / stale_at_graft)
  taken_hook/   钩子已带进模型的       taken_tmux/  引擎已从输入框打进去的
  expired/      过了时限没人递的       withdrawn/   前提没了撤下的(对方回话了、接回过了)
  long/         太长的纸条全文(队列里只放一句指路话)
  log.txt       每次领/撤/过期记一行
一张纸条只在这几个目录之间改名, 从不删: 要查"那张纸条后来怎么了", 看它躺在哪个目录."""
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
import config as cfgmod  # noqa: E402

STATES = ("pending", "taken_hook", "taken_tmux", "expired", "withdrawn")
INLINE_MAX = 3000        # 一张纸条超过这么多字, 队列里放指路话、全文写进 long/(钩子输出太长 CC 会截)
DEFAULT_TTL_S = 1800


def state_dir():
    d = os.path.join(cfgmod.data_dir(), "state")
    os.makedirs(d, exist_ok=True)
    return d


class Mailbox:
    def __init__(self, sid, root=None, now=time.time):
        self.sid, self.now = sid, now
        safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in (sid or "nosid"))
        self.dir = os.path.join(root or state_dir(), safe + ".mailbox")

    # —— 基础 ——
    def _d(self, state):
        return os.path.join(self.dir, state)

    def _ensure(self):
        for s in STATES + ("long",):
            os.makedirs(self._d(s), exist_ok=True)

    def _log(self, text):
        try:
            os.makedirs(self.dir, exist_ok=True)
            with open(os.path.join(self.dir, "log.txt"), "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%F %T', time.localtime(self.now()))} {text}\n")
        except OSError:
            pass

    def _find(self, nid):
        """这张纸条现在躺在哪个目录 → (状态名, 文件名); 找不到 (None, None)."""
        for s in STATES:
            try:
                for n in os.listdir(self._d(s)):
                    if n.endswith(f"-{nid}.json"):
                        return s, n
            except OSError:
                continue
        return None, None

    def _move(self, src_state, name, dst_state):
        """原子改名. 成功 True; 已经被别人改走(文件不在)False."""
        try:
            os.makedirs(self._d(dst_state), exist_ok=True)
            os.rename(os.path.join(self._d(src_state), name), os.path.join(self._d(dst_state), name))
            return True
        except OSError:
            return False

    def has_pending(self):
        try:
            return any(n.endswith(".json") for n in os.listdir(self._d("pending")))
        except OSError:
            return False

    def state_of(self, nid):
        return self._find(nid)[0]

    # —— 引擎一侧 ——
    def publish(self, text, ttl_s=DEFAULT_TTL_S, silent_since=None, stale_at_graft=True):
        """递不进输入框的纸条放进待递队列, 返回纸条号.
        silent_since: 对方从这个时刻起没说过话才有效(找人纸条); 对方说了话、钩子就撤下不递.
        stale_at_graft: 接回前的纸条(接回完成后读来是错的话)——引擎开始接回时撤下; 接回后才递的(完成、漏记、体检)填 False."""
        self._ensure()
        nid = f"{time.time_ns():x}"
        body = text
        full = None
        if len(text) > INLINE_MAX:
            full = os.path.join(self._d("long"), nid + ".txt")
            with open(full, "w", encoding="utf-8") as f:
                f.write(text)
            t0 = text.strip()
            k = t0.find("】")
            head = t0[:k + 1] if t0.startswith("【") and 0 < k <= 12 else "【呼吸·纸条】"
            body = f"{head}纸条较长，全文在 {full} ，先读完再照做。"
        rec = {"id": nid, "text": body, "full": full, "created": self.now(), "expires": self.now() + float(ttl_s),
               "silent_since": silent_since, "stale_at_graft": bool(stale_at_graft)}
        name = f"{time.time_ns():020d}-{nid}.json"
        tmp = os.path.join(self._d("pending"), "." + name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        os.rename(tmp, os.path.join(self._d("pending"), name))     # 先写完再改名进队, 钩子不会读到半张
        self._log(f"进队 {nid} 前40字: {text[:40]!r}")
        return nid

    def claim(self, nid, by="tmux"):
        """引擎要往输入框打这张之前先领. True = 领到了(打进去就算递到); False = 已经被钩子带走/撤下/过期了."""
        s, n = self._find(nid)
        if s != "pending":
            return False
        return self._move("pending", n, "taken_" + by)

    def release(self, nid):
        """领了、可打字没打成 → 放回队里(钩子还能带)."""
        s, n = self._find(nid)
        if s == "taken_tmux":
            self._move("taken_tmux", n, "pending")

    def withdraw(self, nid, why):
        s, n = self._find(nid)
        if s == "pending" and self._move("pending", n, "withdrawn"):
            self._log(f"撤下 {nid}: {why}")
            return True
        return False

    def withdraw_stale_for_graft(self):
        """引擎开始接回: 队里还没递出去的"接回前"纸条撤下(接回以后读来是错话). 返回撤了几张."""
        n_out = 0
        for name, rec in self._pending():
            if rec is None or rec.get("stale_at_graft"):
                if self._move("pending", name, "withdrawn"):
                    n_out += 1
                    self._log(f"撤下 {(rec or {}).get('id')}: 开始接回了, 接回前的纸条不再递")
        return n_out

    # —— 钩子一侧 ——
    def _pending(self):
        out = []
        try:
            names = sorted(n for n in os.listdir(self._d("pending")) if n.endswith(".json") and not n.startswith("."))
        except OSError:
            return out
        for n in names:
            try:
                with open(os.path.join(self._d("pending"), n), encoding="utf-8") as f:
                    out.append((n, json.load(f)))
            except (OSError, ValueError):
                out.append((n, None))
        return out

    def take_for_hook(self, event, spoke_since, max_chars=6000):
        """钩子醒来: 把队里有效的纸条按先后领走, 返回正文列表(总字数不超 max_chars, 剩下的留给下一次钩子).
        spoke_since(t) → 对方从 t 起说过话没有(由钩子按自己拿到的东西回答); 过期的移 expired/, 前提没了的移 withdrawn/."""
        got, total = [], 0
        for name, rec in self._pending():
            if rec is None:
                self._move("pending", name, "withdrawn")
                self._log(f"撤下 {name}: 读不懂")
                continue
            if self.now() > float(rec.get("expires") or 0):
                if self._move("pending", name, "expired"):
                    self._log(f"过期 {rec['id']}: 超时没人递")
                continue
            ss = rec.get("silent_since")
            if ss is not None:
                try:
                    spoke = bool(spoke_since(float(ss)))
                except Exception:
                    spoke = False
                if spoke:
                    if self._move("pending", name, "withdrawn"):
                        self._log(f"撤下 {rec['id']}: 对方已经说话了, 这张的前提没了")
                    continue
            text = rec.get("text") or ""
            if got and total + len(text) > max_chars:
                break
            if self._move("pending", name, "taken_hook"):
                got.append(text)
                total += len(text)
                self._log(f"钩子({event})带进 {rec['id']}: {text[:40]!r}")
        return got
