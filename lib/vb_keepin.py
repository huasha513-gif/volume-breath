"""挂在心里的事: 读一个 jsonl 小账, 挑最多 LIMIT 条摆进回忆块, 只读不写.
一行一条: {"text","kind": safety|promise|care,"status": open|released,"touched": "年-月-日","expires": "年-月-日"|null, "until": "年-月-日"|null, "her": 真假}."""
import datetime
import json
import os

LIMIT = 8
RANK = {"safety": 0, "promise": 1, "care": 2}
LABEL = {"safety": "身子安全", "promise": "约定", "care": "惦记"}
HEAD = "〔挂在心里的〕"


def live(row, today):
    if row.get("status") != "open":
        return False
    if row.get("kind") == "safety":
        return True
    return not row.get("expires") or today <= row["expires"]


def select(rows, today, limit=LIMIT):
    """返回 (摆出来的, 没摆下的). 身子安全永远摆(哪怕超过 limit); 其余按 约定>惦记; 同档先留对方叫记的(her), 再留快到日子的(until), 最后看最近动过."""
    rs = [r for r in rows if live(r, today)]
    rs.sort(key=lambda r: r.get("touched", ""), reverse=True)
    rs.sort(key=lambda r: (RANK.get(r.get("kind"), 2), not r.get("her"), r.get("until") or "9999"))
    n = max(limit, sum(1 for r in rs if r.get("kind") == "safety"))
    return rs[:n], rs[n:]


def read_rows(path):
    with open(os.path.expanduser(path), encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def lines(shown, over):
    out = [f"- 〔{LABEL.get(r.get('kind'), '惦记')}〕{' '.join(str(r.get('text', '')).split())}" for r in shown]
    if over:
        out.append(f"（还有 {len(over)} 条没摆下，账里都在）")
    return "\n".join(out)


def section(path, today=None):
    """返回 (要摆的正文或 None, 出错原因或 None). 没配 / 文件不存在 / 没有挂着的 = 不摆."""
    if not path:
        return None, None
    try:
        rows = read_rows(path)
        text = lines(*select(rows, today or datetime.date.today().isoformat()))
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError, TypeError, AttributeError) as ex:
        return None, f"挂心账读不了 {path}: {ex}"
    return text or None, None
